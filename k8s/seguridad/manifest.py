"""Renderiza una List de Kubernetes. Los secretos se crean por separado."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
items = []
WAF, WEB, MOV, FE, API, MQ = "waf-fw web-rp movil-rp web-fe api-ag eventos-mq".split()
services = dict(usuarios=8080, catalogo=8000, subastas=8081, billetera=8082,
                postpuja=8000, notificaciones=8000)
databases = dict(usuarios=5432, catalogo=27017, subastas=5432, billetera=5432,
                 postpuja=27017, notificaciones=6379)
ports = {WEB: 80, MOV: 80, FE: 3000, API: 4000, MQ: 5672,
         **{k+"-cl": v for k, v in services.items()},
         **{k+"-db": v for k, v in databases.items()}}
flows = {WAF: [WEB, MOV], WEB: [API, FE], MOV: [API, FE], FE: [API],
         API: [k+"-cl" for k in services] + [MQ], "cierre-cl": ["subastas-cl"]}
for name in services:
    flows[name+"-cl"] = [name+"-db"] + ([] if name == "catalogo" else [MQ])


def add(kind, name, version="v1", **fields):
    items.append(dict(apiVersion=version, kind=kind, metadata=dict(name="pz-"+name), **fields))


def selector(name):
    return {"matchLabels": {"app": "pz-"+name}}


def policies():
    def policy(name, **spec):
        add("NetworkPolicy", name, "networking.k8s.io/v1", spec=spec)

    policy("isolation", podSelector={}, policyTypes=["Ingress", "Egress"],
           ingress=[], egress=[{"to": [{
               "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
               "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}],
               "ports": [dict(protocol=p, port=53) for p in ("UDP", "TCP")]}])
    for app in sorted(set(flows) | set(ports)):
        ingress = [{"from": [{"podSelector": selector(src)}], "ports": [{"port": ports[app]}]}
                   for src, targets in flows.items() if app in targets]
        if app == WAF:
            ingress = [{"ports": [{"port": 8080}, {"port": 8081}]}]
        egress = [{"to": [{"podSelector": selector(dst)}], "ports": [{"port": ports[dst]}]}
                  for dst in flows.get(app, [])]
        policy(app, podSelector=selector(app), policyTypes=["Ingress", "Egress"],
               ingress=ingress, egress=egress)


def deploy(name, image, env=None, secrets=(), mounts=(), replicas=1, probe=None):
    labels = selector(name)
    numbers = [8080, 8081] if name == WAF else [ports[name]]
    add("Service", name, spec=dict(selector=labels["matchLabels"],
        ports=[dict(name="tcp-"+str(p), port=p, targetPort=p) for p in numbers]))
    variables = [dict(name=k, value=v) for k, v in (env or {}).items()]
    for key, secret in secrets:
        variables.append(dict(name=key, valueFrom=dict(secretKeyRef=dict(name=secret, key=key))))
    volumes, paths = [], []
    for source, path, file in mounts:
        ref = {"secret": {"secretName": source}} if source == "pz-tls" else {"configMap": {"name": source}}
        volumes.append(dict(name=source, **ref))
        paths.append(dict(name=source, mountPath=path, readOnly=True,
                          **({"subPath": file} if file else {})))
    container = dict(name="pz-"+name, image=image, imagePullPolicy="IfNotPresent",
                     env=variables, volumeMounts=paths,
                     readinessProbe=probe or {"tcpSocket": {"port": numbers[0]}})
    pod = dict(automountServiceAccountToken=False, enableServiceLinks=False,
               containers=[container], volumes=volumes)
    add("Deployment", name, "apps/v1", spec=dict(replicas=replicas, selector=labels,
        template=dict(metadata=dict(labels=labels["matchLabels"]), spec=pod)))


def edge(image):
    # Los Services tienen IP estable. Nginx resuelve sus nombres al iniciar.
    config = (ROOT/"Pz_waf_fw/nginx.conf").read_text(encoding="utf8")
    start = config.index("# DNS interno de Docker")
    end = config.index("\n", config.index("resolver_timeout", start))
    config = config[:start] + config[end:]
    for proxy, template in [(WEB, "default"), (MOV, "movil")]:
        config = config.replace(f"set $destino http://pz-{proxy}:80;",
                                f"include /etc/nginx/waf/{proxy}.conf;")
        rules = (ROOT/"Pz_waf_fw/waf/reglas.conf").read_text(encoding="utf8")
        add("ConfigMap", proxy+"-rules", data={"rules": rules.replace("$destino", "http://pz-"+proxy)})
        text = (ROOT/f"docker/nginx/{template}.conf.template").read_text(encoding="utf8")
        add("ConfigMap", proxy, data={"default.conf": text.replace("${GATEWAY_PORT}", "4000")})
        deploy(proxy, "nginx:stable-alpine", mounts=[("pz-"+proxy, "/etc/nginx/conf.d", None)],
               probe={"httpGet": {"port": 80, "path": "/healthz"}})
    config = config.replace("include /etc/nginx/waf/reglas.conf;", "")
    add("ConfigMap", WAF, data={"nginx.conf": config})
    deploy(WAF, image, mounts=[("pz-tls", "/etc/nginx/tls", None),
           ("pz-waf-fw", "/etc/nginx/nginx.conf", "nginx.conf"),
           *[("pz-"+p+"-rules", "/etc/nginx/waf/"+p+".conf", "rules") for p in (WEB, MOV)]],
           probe={"exec": {"command": ["wget", "-qO-", "http://127.0.0.1:8090/healthz"]}})


def auth(api, users):
    mq = ("RABBITMQ_URL", "pz-amqp")
    deploy(API, api, env={"PORT": "4000", "USE_MOCKS": "false",
           **{f"MS_{k.upper()}_URL": f"http://pz-{k}-cl:{v}" for k, v in services.items()}},
           secrets=[mq, ("JWT_SECRET", "pz-jwt")], replicas=2)
    deploy("usuarios-cl", users, secrets=[mq, *[(k, "pz-users-db") for k in
           ("POSTGRES_USER", "POSTGRES_PASSWORD", "SPRING_DATASOURCE_URL")]],
           replicas=2, probe={"httpGet": {"port": 8080, "path": "/health"}})


def lab():
    sql = (ROOT/"Pz_usuarios_cl/migrations/000001_init_schema.up.sql").read_text()
    add("ConfigMap", "schema", data={"init.sql": sql})
    deploy("usuarios-db", "postgres:15", env={"POSTGRES_DB": "pujaz_usuarios"},
           secrets=[(k, "pz-users-db") for k in ("POSTGRES_USER", "POSTGRES_PASSWORD")],
           mounts=[("pz-schema", "/docker-entrypoint-initdb.d", None)])
    deploy(MQ, "rabbitmq:3-management-alpine", secrets=[(k, "pz-broker") for k in
           ("RABBITMQ_DEFAULT_USER", "RABBITMQ_DEFAULT_PASS")])
    # Solo reserva el nombre DNS del frontend. No simula respuestas.
    add("Service", FE, spec=dict(selector=selector(FE)["matchLabels"], ports=[dict(port=3000)]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("parts", nargs="+", choices=["edge", "auth", "policies", "lab"])
    for name in ["waf", "api", "users"]:
        parser.add_argument("--"+name)
    args = parser.parse_args()
    if "policies" in args.parts:
        policies()
    if "lab" in args.parts:
        lab()
    if "auth" in args.parts:
        auth(args.api or "pujaz-pz-api-ag:latest", args.users or "pujaz-pz-usuarios-cl:latest")
    if "edge" in args.parts:
        edge(args.waf or "pujaz-pz-waf-fw:latest")
    print(json.dumps(dict(apiVersion="v1", kind="List", items=items)))
