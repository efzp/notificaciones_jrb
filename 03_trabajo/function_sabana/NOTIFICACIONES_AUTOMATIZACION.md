# Actualizacion automatica de esperadas

La Function App existente incorpora ProgramarNotificacionesEsperadas, OrquestarNotificacionesEsperadas y ActualizarNotificacionesEsperadas. Los flujos Power Automate conservan las mismas rutas y cuerpos.

## Activacion

1. Instalar sql/16_instalar_notificaciones_esperadas.sql si falta.
2. Ejecutar completo sql/17_automatizacion_esperadas.sql en sqldb-jrb-sabana-dev como administrador. Es un lote sin GO. Crea la cola notif.actualizacion, tres triggers de aviso y los permisos SELECT/UPDATE para rol_carga_terceros. La instalacion agrega una solicitud MANUAL de reconstruccion inicial, una sola vez.
3. Hacer commit/push a main y confirmar que el workflow de pruebas y despliegue termine correctamente.
4. En la Function App, agregar NOTIF_AUTOMATION_ENABLED=1. La configuracion predeterminada en codigo es deshabilitada hasta instalar SQL.

No requiere otro flujo Power Automate, cuenta de almacenamiento, contenedor, cola Azure ni identidad. Se utiliza la identidad de ejecucion ya configurada mediante TERCEROS_MANAGED_IDENTITY_CLIENT_ID. SQL17 requiere tambien los permisos 09/13 y el control de terceros 12 existentes.

| Variable | Predeterminado |
|---|---|
| NOTIF_AUTOMATION_ENABLED | 0 |
| NOTIF_DEBOUNCE_SECONDS | 120 |
| NOTIF_LEASE_SECONDS | 1200 |
| NOTIF_BATCH_REQUESTS | 1000 |
| NOTIF_RECOVERY_SCHEDULE | 0 15 8 * * * |

El cron usa UTC: el respaldo predeterminado es a las 03:15 de Bogota, todos los dias. No consulta SQL cada minuto cuando no hay trabajo. Los avisos normales programan el procesamiento inmediatamente; los temporizadores Durable esperan el periodo de agrupacion. El respaldo diario recupera avisos de publicaciones externas o de solicitudes cuyo despacho fallo.

## Integracion con los publicadores

- ConsolidarSabana publica el Excel y luego programa la actualizacion en segundo plano. La ruta sigue devolviendo 200 PUBLICADA para la carga completada. La llamada breve a Durable tiene esperas acotadas; no ejecuta el procedimiento en la solicitud HTTP.
- OrquestarCargaCanopusV2 programa despues de CanopusProcesar=PUBLICADA. La recepcion POST sigue respondiendo 202 y el contenido nunca se copia al historial de esperadas.
- OrquestarActualizacionTercerosV2 programa despues de completar el refresco del maestro, incluida la recuperacion diaria. Las nuevas solicitudes usan V2; se mantienen los orquestadores originales para los historiales existentes.
- Los triggers registran el aviso dentro de la transaccion que mueve la publicacion vigente. Si la publicacion revierte, el aviso tambien revierte. Una escritura repetida del mismo puntero no genera otro aviso.
- El aviso de codigo y la cola tienen funciones distintas: el codigo despierta el trabajo Durable y la cola conserva la obligacion de procesar aunque ese despacho falle. El trabajo obtiene su alcance de SQL, no confia en datos personales recibidos por HTTP.

Una publicacion existente antes de habilitar la migracion se cubre con el aviso MANUAL inicial y el respaldo diario. Para iniciar inmediatamente esa reconstruccion se puede volver a enviar un Excel al endpoint de consolidacion: la carga se reutiliza y programa la lectura de la cola. Los jobs Canopus/terceros ya completados no se reinician al repetir la misma solicitud.

## Agrupacion y resultados

Se agrupan avisos tras 120 segundos de silencio. Un lote con una sola carga Canopus actualiza las cedulas de esa carga. Cuando hay varias cargas Canopus (incluida una version retirada y su reemplazo), consolidado, maestro o solicitud MANUAL, se realiza una generacion completa para cubrir las cedulas retiradas.

Si un lote contiene consolidado y ya hay un refresco de terceros solicitado, espera su resolucion antes de generar. AGOTADA del maestro no se interpreta como actualizacion exitosa: la generacion utiliza el corte realmente vigente, visible en sus resultados.

Cada reserva tiene token y vencimiento. El procedimiento y la confirmacion de sus avisos comparten una transaccion. Un fallo revierte ambos; otro aviso insertado durante el procesamiento permanece pendiente. Se permiten cinco intentos con espera creciente; despues queda AGOTADA para revision.

La respuesta de los publicadores agrega esperadas con estado PROGRAMADA, el estado Durable existente, DESHABILITADA o AVISO_PENDIENTE y un id_seguimiento tecnico. PUBLICADA sigue refiriendose al archivo o maestro; la finalizacion del generador se confirma en notif.actualizacion. Un fallo de despacho conserva la publicacion y se recupera desde la cola.

## Consultas de seguimiento

~~~sql
SELECT TOP(30) id_actualizacion,fuente,id_carga_origen,estado,intentos,
 creado_utc,finalizado_utc,codigo_ultimo_error,completa,
 id_carga_canopus_generada,id_carga_terceros_resultado,obligaciones,contactos
FROM notif.actualizacion ORDER BY id_actualizacion DESC;

SELECT tipo_parte,estado_preparacion,COUNT_BIG(*) AS obligaciones
FROM rep.vw_notificaciones_esperadas WHERE activo=1
GROUP BY tipo_parte,estado_preparacion;
~~~

Para reintentar avisos AGOTADA, una vez resuelta su causa:

~~~sql
-- Indicar solo el aviso que se reviso.
DECLARE @id_actualizacion bigint = 123;
UPDATE notif.actualizacion SET estado='PENDIENTE',intentos=0,id_ejecucion=NULL,
 reserva_hasta_utc=NULL,finalizado_utc=NULL,codigo_ultimo_error=NULL,
 disponible_utc=SYSUTCDATETIME(),actualizado_utc=SYSUTCDATETIME()
WHERE id_actualizacion=@id_actualizacion AND estado='AGOTADA';
~~~

El siguiente aviso o respaldo diario lo recogera. No se crean envios de correo ni cruces PST en este modulo.

## Validacion

Las pruebas locales cubren el despacho, compatibilidad Durable, errores y conservacion del resultado del Excel. Las pruebas SQL usan transacciones revertidas, compilan los triggers reales en una transaccion breve y ejercitan su logica con tablas de publicacion ficticias; las fuentes clinicas no se modifican.

~~~powershell
python -m unittest discover -s tests -v
$env:NOTIF_AUTOMATION_SQL_VALIDAR='1'
python -m unittest discover -s tests -p test_notificaciones_automation_sql.py -v
Remove-Item Env:NOTIF_AUTOMATION_SQL_VALIDAR
~~~

Referencia: https://learn.microsoft.com/en-us/azure/durable-task/durable-functions/durable-functions-versioning
