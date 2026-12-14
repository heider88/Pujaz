"""Pruebas de integración en un namespace de ensayo con datos desechables."""
import json
import argparse
import re
import secrets
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("namespace")
parser.add_argument("client_namespace")
parser.add_argument("--restart-lab", action="store_true")
args = parser.parse_args()
ns, client_ns = args.namespace, args.client_namespace
if ns == client_ns or any(not re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?", n)
                         for n in (ns, client_ns)):
    parser.error("Usa dos namespaces validos y distintos.")
if args.restart_lab and ns != "pujaz-security-lab":
    parser.error("El reinicio solo se permite en pujaz-security-lab.")


def kubectl(*args, data=None, namespace=ns):
    return subprocess.run(["kubectl", "-n", namespace, *args], input=data,
                          stdout=subprocess.PIPE, check=True, text=True).stdout.strip()


def replicas(app):
    pods = json.loads(kubectl("get", "pods", "-l", "app=pz-"+app, "-o", "json"))["items"]
    ready = [(p["metadata"]["name"], p["status"]["podIP"]) for p in pods
             if not p["metadata"].get("deletionTimestamp") and any(
                 c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", []))]
    if len(ready) < 2:
        raise RuntimeError("Faltan dos replicas listas de "+app)
    print(app, ready[:2], flush=True)
    return ready[:2]


def check(ok, label):
    if not ok:
        raise RuntimeError(label)
    print("OK", label, flush=True)


def node(pod, script, payload):
    source = "const input = "+json.dumps(payload)+";\n"+script
    return json.loads(kubectl("exec", "-i", pod, "--", "node", "--input-type=module", data=source))


def post(pod, url, body, token=""):
    return node(pod, """
const [url,body,token] = input;
const headers = {'content-type':'application/json'};
if(token) headers.authorization = 'Bearer '+token;
const r = await fetch(url,{method:'POST', headers, body:JSON.stringify(body),
                          signal:AbortSignal.timeout(10000)});
console.log(JSON.stringify([r.status, await r.json()]));
""", [url, body, token])


def auth():
    (a, _), (b, _) = replicas("api-ag")
    (_, u1), (_, u2) = replicas("usuarios-cl")
    credentials = dict(email=secrets.token_hex(8)+"@example.org", password="Prueba9"+secrets.token_hex(8))
    status, user = post(a, f"http://{u1}:8080/users", dict(credentials, name="Prueba", role="comprador"))
    check(status == 201, "registro en Usuarios A")
    if ns == "pujaz-security-lab":
        sql = "SELECT left(password_hash,4) FROM users WHERE email='"+credentials["email"]+"';"
        prefix = kubectl("exec", "-i", "deployment/pz-usuarios-db", "--",
                         "psql", "-U", "pujaz", "-d", "pujaz_usuarios", "-At", data=sql)
        check(prefix in ("$2a$", "$2b$", "$2y$"), "hash BCrypt en PostgreSQL")
    url = f"http://{u2}:8080/users/verify-credentials"
    status, other = post(a, url, credentials)
    check(status == 200 and other["id"] == user["id"], "credenciales aceptadas en Usuarios B")
    status, _ = post(a, url, dict(credentials, password="Incorrecta99"))
    check(status == 401, "clave incorrecta rechazada")
    graphql = "http://127.0.0.1:4000/graphql"
    login = "mutation($email:String!,$password:String!){login(email:$email,password:$password){token}}"
    _, result = post(a, graphql, dict(query=login, variables=credentials))
    token = result["data"]["login"]["token"]
    me = dict(query="{me{id}}")
    _, result = post(b, graphql, me, token)
    check(result["data"]["me"]["id"] == user["id"], "JWT de Gateway A aceptado en B")
    _, result = post(b, graphql, me, token+"xx")
    check(result["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED", "JWT alterado rechazado")
    if args.restart_lab:
        kubectl("rollout", "restart", "deployment/pz-api-ag")
        kubectl("rollout", "status", "deployment/pz-api-ag", "--timeout=150s")
        (new, _), (second, _) = replicas("api-ag")
        check(not {a, b}.intersection({new, second}), "pods del Gateway reemplazados")
        a = new
        _, result = post(a, graphql, me, token)
        check(result["data"]["me"]["id"] == user["id"], "JWT vigente tras reinicio")
    for host, port, allowed in [("pz-usuarios-cl", 8080, True), ("pz-usuarios-db", 5432, False)]:
        connected = node(a, """
import net from 'node:net';
const [host,port]=input;
const s=net.connect(port,host);
s.setTimeout(3000);
s.once('connect',()=>{console.log(true);s.destroy()});
s.once('timeout',()=>{console.log(false);s.destroy()});
s.once('error',err=>{if(err.code!=='ECONNREFUSED') throw err; console.log(false)});
""", [host, port])
        check(connected == allowed, "Gateway -> "+host+" permitido="+str(allowed))


def external():
    ca = (Path(__file__).resolve().parents[2]/"Pz_waf_fw/certs/ca.crt").read_text()
    name = "pz-check-"+secrets.token_hex(4)
    kubectl("run", name, "--image=python:3.12-alpine", "--image-pull-policy=IfNotPresent",
            "--restart=Never", "--command", "--", "sleep", "180", namespace=client_ns)
    try:
        kubectl("wait", "--for=condition=Ready", "pod/"+name, "--timeout=90s", namespace=client_ns)
        source = "ns,ca="+repr((ns, ca))+"\n"+Path(__file__).with_name("client.py").read_text()
        print(kubectl("exec", "-i", name, "--", "python", "-", data=source, namespace=client_ns))
        tests = (Path(__file__).resolve().parents[2]/"Pz_waf_fw/tests/test_tls.py").read_text(encoding="utf8")
        setup = (f"import os\nos.environ.update(TLS_TEST_CA={ca!r}, "
                 f"TLS_TEST_HOST='pz-waf-fw.{ns}', TLS_TEST_PORTS='8080,8081')\n")
        cases = ["SecureChannel.test_"+case for case in (
            "tls12_and_tls13", "untrusted_ca_and_wrong_hostname_rejected",
            "legacy_tls_rejected", "plain_http_cannot_reach_application", "websocket_handshake_and_frame")]
        kubectl("exec", "-i", name, "--", "python", "-", *cases,
                data=setup+tests, namespace=client_ns)
    finally:
        kubectl("delete", "pod", name, "--wait=false", namespace=client_ns)


if __name__ == "__main__":
    external()
    auth()
