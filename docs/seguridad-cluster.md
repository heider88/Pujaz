# P4 · Revalidación de la seguridad de Pujaz en Kubernetes

El 14 de diciembre de 2026 se desplegó el camino de autenticación en k3d, con un nodo K3s v1.31.5+k3s1. Los nueve pods estuvieron listos en `pujaz-security-lab`. Se usaron el WAF, los dos proxies, dos Gateway, dos Usuarios, PostgreSQL y RabbitMQ. El cliente de transporte se ejecutó en otro namespace. La ejecución terminó correctamente.

[Despliegue, matriz de comunicaciones y reproducción](../k8s/seguridad/README.md) · [Verificador](../k8s/seguridad/verify.py) · [Manifiestos](../k8s/seguridad/manifest.py)

## Escenarios

| Ticket y escenario | Fuente y estímulo | Entorno y componente | Respuesta, táctica y patrón | Medida observada |
|---|---|---|---|---|
| KAN-120 · Canal seguro | Cliente inicia una sesión web o móvil | WAF en el clúster | Secure Channel. Autenticar el servidor y cifrar hasta el WAF | GraphQL respondió en las cuatro combinaciones de dos entradas y TLS 1.2/1.3. WSS completó el intercambio y recibió connection_ack en ambas. HTTP recibió 400. TLS 1.0/1.1, CA no confiable y nombre incorrecto se rechazaron. |
| KAN-120 · Proxy inverso | Cliente móvil solicita la raíz web | Proxy móvil detrás del WAF | Reverse Proxy. Restringir las rutas públicas | La raíz móvil respondió 404 y GraphQL siguió disponible en ambos puertos. |
| KAN-121 · Segmentación | Cliente externo al namespace o Gateway intenta conexión directa | Services con NetworkPolicies activas | Network Segmentation. Limitar comunicaciones por identidad del pod y puerto | Se bloquearon los tres accesos externos a Gateway, proxy web y PostgreSQL. Gateway alcanzó Usuarios y no pudo abrir conexión con PostgreSQL. |
| KAN-122 · Autenticación | Usuario presenta su sesión ante otra réplica | Gateway replicado y en renovación | Autenticación por token. Verificar JWT HS256 con clave compartida | B recuperó la misma identidad que A. Un token modificado produjo UNAUTHENTICATED. El JWT original funcionó después de reemplazar ambos pods. |
| KAN-122 · Credenciales | Usuario se registra y luego inicia sesión en otra réplica | Usuarios con PostgreSQL compartido | Verificar credenciales mediante BCrypt con sal individual | Registro 201 en A. Se confirmó el prefijo BCrypt en la base. B devolvió 200 para la misma identidad y 401 para una clave incorrecta. |

## Evidencia de la última ejecución

El verificador dirigió las solicitudes de Usuarios a las IP de pods concretos desde el Gateway. Para JWT ejecutó cada consulta en el Gateway indicado mediante su interfaz local. Esto permite distinguir las réplicas sin depender de la distribución aleatoria de conexiones.

| Función | Réplica A | Réplica B |
|---|---|---|
| Usuarios | pz-usuarios-cl-759cfb64fd-2gmz2 | pz-usuarios-cl-759cfb64fd-fqqjn |
| Gateway inicial | pz-api-ag-659d9cdd58-dwqs4 | pz-api-ag-659d9cdd58-tsvlg |
| Gateway renovado | pz-api-ag-b89cfcf96-btsx5 | pz-api-ag-b89cfcf96-ctr4k |

Los cinco casos de transporte reutilizados de [test_tls.py](../Pz_waf_fw/tests/test_tls.py) pasaron en 0,144 s. El cliente adicional verificó las respuestas GraphQL, el rechazo de la raíz móvil y el aislamiento. La compilación de Usuarios ejecutó 11 pruebas sin fallos. No se incluyen contraseñas, claves ni tokens en la evidencia.

## Alcance y límites

El cifrado termina en el WAF. El tráfico interno usa HTTP/WS restringido por políticas. La prueba no mide disponibilidad continua durante el reinicio ni certifica tolerancia a la caída de un nodo. La instancia temporal no incluyó el frontend ni los demás servicios de negocio. Sus flujos se definieron en la matriz de políticas y quedan por probar con el despliegue completo y el balanceador del equipo.

En este equipo, la inspección TLS de Avast requirió usar la CA pública local durante la construcción de Maven y npm. Se importaron las imágenes locales en K3s y se utilizó kubectl dentro del nodo. No se desactivó la validación de certificados ni se incorporó esa CA a las imágenes finales.
