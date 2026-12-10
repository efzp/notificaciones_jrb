# Motor de cruce JRB

La Function existente incorpora `IniciarCruceNotificaciones` y una orquestación Durable. La fuente de obligaciones sigue siendo `notif.esperada`; el resultado e historial se guardan en `notif.resultado_cruce_notificacion`, relacionados por `id_esperada`. No genera otra tabla de obligaciones.

## Ejecución

Enviar `POST /api/notificaciones/cruces` con la clave de Function en el encabezado `x-functions-key`. El cuerpo por defecto para cruzar todas las esperadas activas es:

```json
{"modo":"COMPLETO"}
```

Para una prueba sin escribir resultados SQL:

```json
{"modo":"COMPLETO","ids_esperadas":[159284],"simular":true}
```

`ids_esperadas` acepta hasta 500 identificadores únicos. Sin esa lista se seleccionan todas las activas. Se puede restringir por `desde` y `hasta`, fechas ISO de audiencia, con límite superior exclusivo; ambos campos deben enviarse juntos. `id_solicitud` admite un UUID para evitar inicios duplicados de la misma solicitud.

El HTTP 202 indica aceptación. Consultar la URL `consulta_estado` devuelta, con el mismo encabezado de autenticación, hasta `Completed` o `Failed`. Solo `Completed` con resultado `COMPLETA` acredita que terminó el alcance solicitado. `COMPLETA_CON_CAMBIOS_DE_FUENTE` requiere revisar las omitidas.

`POST /api/notificaciones/cruces/{id_seguimiento}/reanudar` reinicia una ejecución fallida o terminada conservando su solicitud y referencias. Los resultados iguales no generan historia duplicada. Si cambió la versión del motor, iniciar una solicitud nueva.

`{"modo":"INCREMENTAL"}` selecciona las activas y evita reevaluar las que conservan las huellas de obligación, contactos, evidencia y versiones. Un cambio en la evidencia global provoca reevaluación conservadora del alcance. La integración que invoque este endpoint desde Power Automate se configura por separado.

## Contrato

Versión `jrb-reglas-90d-sin-reparto-v1`. Busca identidad en asunto y cuerpo, prioriza asuntos de notificación, valida destinatario y tipo de tercero, y usa una ventana desde la audiencia hasta 90 días calendario después, inclusivos, en hora de Bogotá. El reparto no es obligatorio. Un correo alternativo o una contradicción de identidad, audiencia o destinatario no se acepta automáticamente.

Estados: `ENVIO_LOCALIZADO`, `ENTREGA_REPORTADA`, `LECTURA_REPORTADA`, `SIN_EVIDENCIA_LOCALIZADA`, `COINCIDENCIA_AMBIGUA`, `REQUIERE_VALIDACION_PLATAFORMA`. ARL Sura y ARL Colmena se clasifican para plataforma propia. Entrega y lectura reportadas requieren evidencia atribuible al destinatario; no equivalen a correo certificado. La lectura no inventa una entrega reportada. Esta versión no invoca IA.

## Almacenamiento y operación

Lee metadatos SQL y textos comprimidos ya enriquecidos en `pst-evidencia`, usando la identidad de sistema de la Function. Los cuerpos permanecen en Blob. Crea objetos técnicos inmutables bajo `cruce/`: selección de IDs y evidencia, índices compactos reutilizables y resumen de ejecución. Verifica huellas y ETag; una evidencia faltante o dañada detiene la ejecución en lugar de producir un falso estado sin evidencia.

Indexa por lotes de 100 mensajes y cruza por lotes de hasta 100 obligaciones. Durable conserva cursores, referencias y contadores; renueva el historial mediante `continue_as_new`. Cada escritura SQL valida nuevamente la obligación, bloquea su resultado y mantiene una sola fila activa. Los resultados anteriores quedan inactivos como historia. Una ejecución antigua no reemplaza una más reciente.

Prerequisitos SQL: migración `20_resultado_cruce_notificacion.sql` y permisos acotados `21_permisos_motor_cruce.sql`. La Function requiere lectura/escritura en el contenedor privado existente; no requiere claves de Storage ni cambios en el extractor PST.

## Consulta del resultado vigente

```sql
SELECT e.id_esperada, e.id_caso,
       r.estado_revision_notificacion, r.descripcion_revision,
       r.id_mensaje_envio, r.id_mensaje_entrega, r.id_mensaje_lectura,
       r.fecha_revision_utc, r.version_regla_cruce
FROM notif.esperada AS e
LEFT JOIN notif.resultado_cruce_notificacion AS r
  ON r.id_esperada=e.id_esperada AND r.activo=1
WHERE e.activo=1
ORDER BY e.id_esperada;
```

Pruebas locales: `python -m unittest discover -s tests -q` y `python tools/validar_motor_cruce_piloto.py`. La regresión de hechos del piloto no sustituye la simulación en Azure que lee los cuerpos reales.

Referencia de operación Durable: https://learn.microsoft.com/azure/azure-functions/durable/durable-functions-http-api

## Validación en Azure, 9 de diciembre de 2026

Despliegue activo `83398839-3f99-499f-b80f-0e8761ed1c35` en `func-jrb-sabana-dev`: 37 funciones, incluidas las 28 anteriores. Endpoint base:

```text
https://func-jrb-sabana-dev-cjbufggmhqf3ane9.westus2-01.azurewebsites.net/api/notificaciones/cruces
```

Se verificaron los cuerpos reales de 9.143 mensajes (9.140 con texto y 3 sin cuerpo) y se simularon las 155 esperadas de las primeras 40 cédulas de junio/julio del piloto. La simulación no escribió resultados SQL. Después se persistieron únicamente esas 155 esperadas y se comparó cada estado contra el piloto: cero diferencias y todas las fechas de evidencia dentro de la ventana.

| Estado | Cantidad |
|---|---:|
| Envío localizado | 40 |
| Entrega reportada | 7 |
| Lectura reportada | 0 |
| Coincidencia ambigua | 30 |
| Sin evidencia localizada | 67 |
| Requiere validación en plataforma | 11 |

Simulación: `cruce-5aa7e4e7bd044fdcb292973f58ad7acf`. Guardado: `cruce-6c914b3d0cf3416881384b759bb5f25a`. Incremental: `cruce-d562e9e72be44e2ebd80e49c54c49679`, finalizado con 155 sin cambios y cero inserciones. Informes locales en `resultados/VALIDACION_AZURE_CRUCE_*.json` y `VALIDACION_RESULTADOS_CRUCE_SQL_20261209.json`.

Suite local: 203 pruebas ejecutadas, 27 omitidas. El primer intento de simulación detectó descompresión automática del SDK; se corrigió con descarga binaria `decompress=False` antes de verificar SHA-256 y descomprimir.

El endpoint admite las 62.790 esperadas activas; el cruce masivo todavía no se ejecutó. No se modificaron los flujos Power Automate ni se añadió IA. Los permisos SQL acotados fueron autorizados expresamente y aplicados a la identidad de sistema.
