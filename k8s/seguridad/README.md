# Seguridad de Pujaz en Kubernetes

[Escenarios y resultados para P4](../../docs/seguridad-cluster.md)

Ejecuta los comandos desde la raíz. Se necesita Python 3.10+, kubectl, Docker Compose y un clúster de ensayo con políticas de entrada y salida activas. El laboratorio usa un namespace nuevo, una base efímera y un broker efímero. Solo cubre el camino de autenticación. La reserva DNS del frontend no sirve páginas.

## Reproducir el laboratorio

Comprueba el contexto antes de crear recursos. Si ya tienes un clúster de ensayo omite la creación con k3d y carga las imágenes en sus nodos. Los nombres locales suponen el proyecto Compose `pujaz`.

```powershell
docker compose -p pujaz build pz-waf-fw pz-api-ag pz-usuarios-cl
k3d cluster create pujaz-test --api-port 127.0.0.1:16543 --k3s-arg "--disable=traefik@server:0"
kubectl config current-context
k3d image import -c pujaz-test pujaz-pz-waf-fw:latest pujaz-pz-api-ag:latest pujaz-pz-usuarios-cl:latest
if (!(Test-Path Pz_waf_fw/certs/server.crt)) { python Pz_waf_fw/generate_certificates.py }
python k8s/seguridad/lab.py
```

Continúa solo si se crearon el namespace y los cinco Secrets. El script falla si el namespace existe para proteger sus datos. La clave de la CA permanece local.

```powershell
$ns = 'pujaz-security-lab'
python k8s/seguridad/manifest.py policies lab auth edge | kubectl -n $ns apply -f -
kubectl -n $ns wait --for=condition=Available deployment --all --timeout=300s
kubectl -n $ns get pods,svc,networkpolicy
python -X utf8 k8s/seguridad/verify.py $ns default --restart-lab
```

La prueba crea un usuario desechable y un cliente temporal en otro namespace con salida permitida. Requiere permisos para ejecutar comandos en pods. El parámetro opcional `--restart-lab` reemplaza las réplicas del Gateway únicamente en el laboratorio. El cliente se retira al terminar. Si la prueba falla, revisa los eventos, las etiquetas de CoreDNS y el soporte del CNI. No compartas tokens, claves ni volcados de Secrets.

Para probar desde el equipo, usa `kubectl -n pujaz-security-lab port-forward svc/pz-waf-fw 18080:8080 18081:8081`. Usa localhost y la CA de pruebas. El reenvío de puertos sirve para depurar y no comprueba NetworkPolicies. Al finalizar, si creaste el clúster desechable de este ejemplo, retíralo con `k3d cluster delete pujaz-test`.

## Integración con el despliegue del equipo

1. Genera solo los módulos necesarios. `python k8s/seguridad/manifest.py edge policies` genera una lista JSON aceptada por kubectl. El módulo `auth` añade Gateway y Usuarios con dos réplicas. Si ya existen, integra en los manifiestos base sus referencias a Secrets, etiquetas, puertos y réplicas. Evita duplicar Deployments. Omite siempre `lab` y `lab.py` fuera del laboratorio.
2. Usa un namespace dedicado. Los pods llevan `app=pz-<nombre>` y los Services usan los nombres y puertos internos de Compose. Confirma que el DNS lleva `k8s-app=kube-dns` en kube-system. Adapta la regla para NodeLocal DNS si corresponde. Revisa otras políticas aditivas y las conexiones de replicación, monitoreo o descubrimiento adicionales antes de activar la denegación por defecto.
3. Proporciona imágenes versionadas accesibles por los nodos con `--waf`, `--api` y `--users`. El frontend real debe responder en pz-web-fe:3000. Los seis microservicios, sus bases y el broker deben existir para el sistema completo.
4. Provisiona los Secrets mediante el gestor del equipo. Usa `pz-tls` con server.crt y server.key, `pz-jwt` con JWT_SECRET aleatorio de al menos 32 caracteres, `pz-amqp` con RABBITMQ_URL y `pz-users-db` con POSTGRES_USER, POSTGRES_PASSWORD y SPRING_DATASOURCE_URL. Todas las réplicas deben usar la misma clave JWT y la misma base de Usuarios. Restringe lectura y creación de pods mediante RBAC.
5. Los Services son ClusterIP. Conecta solo pz-waf-fw al balanceador TCP del equipo, con paso de TLS a 8080 y 8081. Usa un certificado con los dominios reales. Recrea los pods afectados tras modificar ConfigMaps, Secrets o IP de Services. Rotar la clave HS256 invalida tokens anteriores.
6. Antes de aplicar, revisa `python k8s/seguridad/manifest.py edge policies | kubectl -n $ns diff -f -` con el namespace de ensayo del equipo. Repite las pruebas con datos desechables. El cliente incluido verifica el nombre localhost y la CA local. Ajusta ambos si cambia la identidad TLS.

## Matriz de comunicaciones

El módulo policies genera 20 políticas. Una aísla el namespace y permite DNS TCP/UDP 53. Las otras 19 limitan ambos sentidos por etiqueta y puerto TCP. El tráfico de respuesta a conexiones autorizadas se conserva.

| Origen | Destino permitido |
|---|---|
| Clientes | WAF 8080 y 8081 |
| WAF | Proxies web y móvil 80 |
| Ambos proxies | Gateway 4000 y frontend 3000, usado también para /lotes/ |
| Frontend | Gateway 4000 |
| Gateway | Usuarios 8080, Subastas 8081, Billetera 8082, Catálogo, Postpuja y Notificaciones 8000, RabbitMQ 5672 |
| Cierre | Subastas 8081 |
| Usuarios, Subastas y Billetera | Cada uno a su PostgreSQL 5432 y RabbitMQ 5672 |
| Catálogo | Su MongoDB 27017 |
| Postpuja | Su MongoDB 27017 y RabbitMQ 5672 |
| Notificaciones | Su Redis 6379 y RabbitMQ 5672 |

Los permisos de red entre proxies y frontend son de capa de transporte. Las rutas HTTP se restringen en Nginx. El generador reutiliza los archivos de Compose, sustituye el resolvedor Docker por resolución de Services al iniciar Nginx y monta las configuraciones con ConfigMaps.
