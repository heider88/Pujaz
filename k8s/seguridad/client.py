"""Cliente de prueba externo al namespace. verify.py proporciona ns y ca."""
import http.client
import json
import socket
import ssl

host = "pz-waf-fw."+ns


def request(port, version, path):
    context = ssl.create_default_context(cadata=ca)
    context.minimum_version = context.maximum_version = version
    with socket.create_connection((host, port), timeout=6) as raw:
        with context.wrap_socket(raw, server_hostname="localhost") as sock:
            sock.sendall(f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
            response = http.client.HTTPResponse(sock)
            response.begin()
            return response.status, response.read()


for port in (8080, 8081):
    for version in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
        status, body = request(port, version, "/graphql?query=%7B__typename%7D")
        if status != 200 or json.loads(body)["data"]["__typename"] != "Query":
            raise RuntimeError((port, version.name, status))
        print("OK", port, version.name, "GraphQL")

if request(8081, ssl.TLSVersion.TLSv1_3, "/")[0] != 404:
    raise RuntimeError("El proxy movil debe rechazar la raiz")
print("OK proxy movil rechaza /")
for service, port in [("pz-api-ag", 4000), ("pz-web-rp", 80), ("pz-usuarios-db", 5432)]:
    try:
        with socket.create_connection((service+"."+ns, port), timeout=3):
            raise RuntimeError("Acceso directo permitido a "+service)
    except (TimeoutError, ConnectionRefusedError):
        print("OK acceso directo bloqueado", service)
