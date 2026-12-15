# Pujaz · Casa de subastas en línea

<p align="center"><img src="docs/logo.png" alt="Logo de Pujaz" width="160"></p>

Pujaz es una casa de subastas en línea con aplicación web y aplicación móvil. Cualquier persona puede ver el catálogo de piezas; quien se registra como comprador recarga su billetera y puja, y quien se registra como vendedor publica piezas. Mientras una subasta está abierta, todos los que la miran ven el precio nuevo en el momento en que se acepta una puja, sin recargar la página. Al cerrar, se le cobra al ganador, se crea la entrega de la pieza y cada participante recibe su aviso.

Proyecto del curso Arquitectura de Software, Universidad Nacional de Colombia, 2026-II. Equipo **1C**. El sistema se construyó en cuatro entregas; cada una agregó atributos de calidad y obligó a cambiar la arquitectura.

El documento de la entrega final es [p4_1c.pdf](p4_1c.pdf) y el de la primera, [p1_1c.md](p1_1c.md).

## Arquitectura

![Vista de componentes y conectores de Pujaz](docs/vistas/cc/vista-cc-p4.png)

Microservicios con una base de datos por servicio, un API Gateway GraphQL como única puerta de entrada, eventos por un broker (publicar-suscribir) y un perímetro de seguridad delante de todo. En producción corre en un clúster Kubernetes en AWS (Amazon EKS) con dos nodos de aplicación (activo-activo) y dos de datos (activo-pasivo).

<details>
<summary>Vista de despliegue en AWS</summary>

![Vista de despliegue de Pujaz en AWS](docs/vistas/despliegue/vista-despliegue-p4-aws.png)

</details>

| Zona | Componentes | Tecnología |
| --- | --- | --- |
| Presentación | `Pz_web_fe` (web con SSR), `Pz_movil_fe` (app móvil) | Next.js, Flutter |
| Frontera | `Pz_waf_fw` (firewall de aplicación, termina TLS), `Pz_web_rp` y `Pz_movil_rp` (proxies inversos) | Nginx + ModSecurity con OWASP CRS |
| Entrada al backend | `Pz_api_ag` (API Gateway: JWT, orquestación, saga de la puja, precio en vivo por WebSocket) | Node.js, TypeScript, GraphQL |
| Distribución | `Pz_balanceador_lb` (balanceador de carga), `Pz_registro_sd` (registro de servicios), `Pz_latido_sc` (latido de cada réplica) | Go |
| Lógica | `Pz_usuarios_cl`, `Pz_subastas_cl`, `Pz_billetera_cl`, `Pz_catalogo_cl`, `Pz_postpuja_cl`, `Pz_notificaciones_cl`, `Pz_cierre_cl` | Java (Spring Boot), Go, Python (FastAPI) |
| Mensajería | `Pz_eventos_mq` | RabbitMQ |
| Datos | `Pz_usuarios_db`, `Pz_subastas_db`, `Pz_billetera_db`, `Pz_catalogo_db`, `Pz_postpuja_db`, `Pz_notificaciones_db` | PostgreSQL, MongoDB, Redis |

**Patrones y tácticas:** API Gateway, base de datos por servicio, saga orquestada con compensación (puja), coreografía por eventos, consumidor idempotente, contrato primero, canal seguro (TLS), segmentación de red por zonas, balanceo de carga, *service discovery*, *health endpoint monitoring*, autoescalado horizontal (HPA), réplica en caliente de las bases (*hot spare*), puerto y adaptadores para la pasarela de pagos.

## Cómo evolucionó

| Entrega | Qué pedía | Cómo cambió la arquitectura | Componentes |
| --- | --- | --- | --- |
| P1 | Estructura base | Cliente-servidor con una SPA (SOFEA), un gateway, un servicio de catálogo y uno "transaccional" que agrupaba usuarios, subastas y billetera. | 6 |
| P2 | Estructura avanzada | El servicio transaccional se partió en usuarios, subastas y billetera; llegaron el cierre automático, las entregas, las notificaciones, el broker de eventos, la web con SSR y la app móvil. La puja pasó a ser una saga con compensación. | 17 |
| P3 | Seguridad y rendimiento | Perímetro por capas: WAF con TLS como única entrada, un proxy inverso por canal y la red interna segmentada por zonas. Primera medición de rendimiento. | 20 |
| P4 | Escalabilidad, confiabilidad e interoperabilidad | De Docker Compose a Kubernetes en AWS: balanceador y registro de servicios propios, HPA, copia en caliente de cada base con conmutación automática, WAF con OWASP CRS, CI/CD y recarga de la billetera con la pasarela de pagos Rapyd. | 23 |

## Resultados medidos

| Escenario | Resultado |
| --- | --- |
| Rendimiento (búsqueda de la rodilla con k6) | P3, en un solo equipo: **510** usuarios concurrentes. P4, en AWS con el balanceador: **3109** usuarios concurrentes (~410 peticiones/s) sin errores |
| Autoescalado con 2000 usuarios | El catálogo pasó de 2 a 4 réplicas en ~40 s, con 0–0,02 % de errores |
| Cae una réplica de un servicio en plena carga | Sin la táctica se pierde el 14 % de las peticiones; con ella, **0** |
| Cae un nodo de aplicación | 0 fallos en 555 peticiones |
| Cae el nodo de datos activo (ordenado o de golpe) | **0** recargas confirmadas perdidas en las 4 pruebas |

Detalle y evidencia en [rendimiento en EKS](docs/entrega-p4/rendimiento/analisis-eks.md), el [informe de confiabilidad](docs/entrega-p4/confiabilidad/informe.md) y [la entrega del P4](docs/entrega-p4/entrega-p4.md).

## Cómo ejecutarlo

Requisitos: Git, Docker con Docker Compose v2 y Python 3.

```bash
git clone https://github.com/heider88/Pujaz.git
cd Pujaz
cp .env.example .env                           # da valor a POSTGRES_PASSWORD y JWT_SECRET (openssl rand -hex 32)
python3 Pz_waf_fw/generate_certificates.py     # certificados de desarrollo para el TLS del WAF
docker compose up --build
```

Abre <https://localhost:8080> (la app móvil entra por el `8081`). Para detenerlo: `docker compose down` (con `-v` se borran los datos y se vuelve a las semillas). La guía paso a paso está en el [instructivo de despliegue](docs/despliegue/Instructivo%20para%20desplegar%20PUJAZ.md).

Otras formas de correrlo:

- **Clúster local** con réplicas, balanceador y registro: `infra/local.sh arriba`.
- **AWS (EKS)** con Terraform: `infra/aws.sh arriba` lo levanta y `infra/aws.sh abajo-todo` lo borra todo. Ver [despliegue en AWS](docs/despliegue/despliegue.md).

**Datos de prueba:** usuario `ana@correo.com`, contraseña `12345678`, código de recarga `PROMO2026`. Más en [credenciales de prueba](docs/pruebas/credenciales_prueba.md).

## Pruebas

```bash
cd Pz_api_ag && npm install && npm test
cd Pz_web_fe && npm ci && npm test
cd Pz_billetera_cl && go test ./...
cd Pz_balanceador_lb && go test -race ./...
cd Pz_postpuja_cl && pip install -r requirements.txt && python -m pytest
```

Las pruebas de extremo a extremo (Playwright) están en `tests/e2e/` y su plan en [plan-pruebas-e2e.md](docs/pruebas/plan-pruebas-e2e.md). El CI de GitHub Actions corre las pruebas de cada componente en cada pull request.

## Documentación

- [Documento de la entrega 4](p4_1c.pdf)
- [Índice de la documentación](docs/README.md)
- [Vistas de arquitectura](docs/vistas/README.md): componentes y conectores, despliegue, capas y descomposición
- [Estilos arquitectónicos](docs/arquitectura/estilos_arquitectonicos.md) y [subarquitectura del gateway](docs/arquitectura/subarquitectura-gateway.md)
- [Contrato GraphQL](docs/contrato/schema.graphql), [contrato REST](docs/contrato/rest.md) y [contrato de eventos](docs/contrato/eventos.md)
- [Escenarios de calidad](docs/escenarios/README.md) y [seguridad](docs/seguridad/resumen_seguridad.md)
- [Interoperabilidad: recarga con pasarela de pagos](docs/entrega-p4/interoperabilidad-pagos.md)

## Equipo

| Integrante | Arquilíder |
| --- | --- |
| María Catalina Rodríguez Cardona | Entrega 1 |
| Heider Hailober Navarro Quintero | Entrega 2 |
| David Alejandro Sepúlveda Amaya | Entregas 3 y 4 |
| Frank Kenner Olmos Prada | |
| Yeiner Arwawingumu Zapata Vallejo | |
| Adrián Alberto Diosa Benavides | |
