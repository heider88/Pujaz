"""Inicializa exclusivamente un namespace nuevo y efímero para las pruebas."""
import json
import secrets
import subprocess
from pathlib import Path

NS = "pujaz-security-lab"
CERT = Path(__file__).resolve().parents[2]/"Pz_waf_fw/certs"


def create(kind, name, **fields):
    item = dict(apiVersion="v1", kind=kind, metadata=dict(name=name), **fields)
    subprocess.run(["kubectl", "-n", NS, "create", "-f", "-"],
                   input=json.dumps(item).encode(), check=True)


if __name__ == "__main__":
    cert = (CERT/"server.crt").read_text()
    key = (CERT/"server.key").read_text()
    create("Namespace", NS)
    create("Secret", "pz-tls", stringData={"server.crt": cert, "server.key": key})
    create("Secret", "pz-jwt", stringData={"JWT_SECRET": secrets.token_hex(48)})
    password = secrets.token_hex(24)
    create("Secret", "pz-broker", stringData={"RABBITMQ_DEFAULT_USER": "pujaz",
           "RABBITMQ_DEFAULT_PASS": password})
    create("Secret", "pz-amqp", stringData={"RABBITMQ_URL": f"amqp://pujaz:{password}@pz-eventos-mq:5672/"})
    create("Secret", "pz-users-db", stringData={"POSTGRES_USER": "pujaz",
           "POSTGRES_PASSWORD": secrets.token_hex(24),
           "SPRING_DATASOURCE_URL": "jdbc:postgresql://pz-usuarios-db:5432/pujaz_usuarios"})
