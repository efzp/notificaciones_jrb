# Generador SQL de notificaciones esperadas

Instalar el contenido completo de sql/16_instalar_notificaciones_esperadas.sql en sqldb-jrb-sabana-dev. Es un solo lote sin GO y publica tablas, procedimiento, vistas y permisos en una transaccion. Requiere los modelos anteriores y SNAPSHOT habilitado. No ejecuta la generacion ni modifica los procesadores desplegados.

sql/16_notificaciones_esperadas.sql es la fuente legible por lotes GO. Para reconstruir el instalador: python tools/preparar_sql_esperadas.py. No ejecutar ambos formatos: contienen las mismas definiciones. El script es repetible para esta version; no transforma tablas incompatibles de otra version.

## Probar y generar

~~~sql
-- Vista previa: no escribe obligaciones ni correos.
EXEC notif.actualizar_esperadas @id_carga_canopus=12,@simular=1;

-- Publicar las obligaciones de los casos con cedulas presentes en esa carga.
EXEC notif.actualizar_esperadas @id_carga_canopus=12,@simular=0;

-- Alternativas: un caso o reconstruccion completa.
-- EXEC notif.actualizar_esperadas @id_caso=123,@simular=0;
-- EXEC notif.actualizar_esperadas @simular=0;
~~~

El ID Canopus filtra cedulas, no obliga a usar una version antigua: los contactos se toman de las publicaciones actualmente vigentes. Se puede usar una carga retirada para actualizar los casos que esa carga afectaba. No combinar ambos filtros. Sin filtro se incluyen todos los casos para retirar obligaciones que dejaron de estar respaldadas por el consolidado vigente.

La simulacion es el valor predeterminado. La publicacion usa SNAPSHOT, bloqueo transaccional contra generadores concurrentes y una transaccion por ejecucion. Los reintentos conservan IDs y no modifican filas sin cambios. Las obligaciones y correos retirados se inactivan. El esquema materializa la seleccion actual y mantiene las referencias de origen; no almacena una copia historica de cada ejecucion ni acredita vigencia historica de un correo.

## Reglas

- Una obligacion por caso, rol y entidad canonica. Paciente: una por caso. Las partes anonimas del consolidado se conservan separadas hasta resolverlas. Dos aseguradoras distintas siguen siendo dos obligaciones.
- Se usan casos del consolidado vigente, aunque no tengan fechas de envio o notificacion.
- INDEPENDIENTE no genera empleador. Los originales, entidades y filas Canopus se conservan intactos.
- Si consolidado y Canopus discrepan sobre independiente/empresa, la empresa informada queda en REVISION, sin concluir cumplimiento. Un NO APLICA explicito no se rellena automaticamente desde Canopus.
- Canopus completa un empleador faltante cuando hay una sola entidad identificada por cedula y ninguna observacion incompatible. Si hay multiples candidatos o no se identifica la empresa, conserva una obligacion pendiente de revision/entidad cuando existe un empleador informado. No crea nuevos casos ni entidades.
- Contactos: CONSOLIDADO > CANOPUS (paciente/empleador) > JNC > JRB_PST con aceptacion manual aplicable. Se preservan todos los correos de la fuente preferida y se deduplican por id_direccion.
- JNC se lee del corte ya importado, no del servidor remoto. Los contactos JNC sin aceptacion historica quedan identificados como referencias. La fuente exclusiva JRB_PST requiere revision ACEPTADA para evitar usar el mismo PST como unica prueba del destinatario correcto.
- Las revisiones manuales del maestro se aplican por fuente de soporte y fecha de audiencia del caso. RECHAZADA o PENDIENTE excluyen ese soporte. Una decision sobre una fuente del maestro no elimina un contacto explicitamente declarado en el caso.
- No se utilizan contactos en REVISION/DESCARTADO ni correo_electronicofe por_definir.

## Objetos

notif.esperada: IDs de caso/entidad/parte o fila Canopus base, motivo de revision, corte del maestro, version y vigencia. No copia cedula, nombres ni fechas del caso.

notif.esperada_correo: relacion obligacion/direccion con procedencia, corte y revision. No copia el texto del correo.

rep.vw_notificaciones_esperadas: estado calculado INACTIVA, REVISION, SIN_ENTIDAD, SIN_CORREO o LISTA_PARA_CRUCE. Tener contacto no demuestra envio, entrega, lectura ni respuesta.

rep.vw_destinatarios_esperados: contactos activos y procedencia. La marca referencia_jnc_sin_validacion_historica evita confundir una referencia posterior con una autorizacion historica.

rep.vw_cobertura_notificaciones: seis roles por caso vigente, incluyendo NO_APLICA, SIN_GENERAR y REVISION_APLICABILIDAD. Un rol en blanco no se interpreta como NO APLICA. Las partes sin aplicabilidad definida permanecen aqui hasta aclararlas.

~~~sql
SELECT tipo_parte,estado_preparacion,COUNT_BIG(*) AS obligaciones
FROM rep.vw_notificaciones_esperadas WHERE activo=1
GROUP BY tipo_parte,estado_preparacion;

SELECT TOP(20) * FROM rep.vw_notificaciones_esperadas
WHERE activo=1 ORDER BY id_caso,tipo_parte,id_esperada;

SELECT TOP(50) * FROM rep.vw_destinatarios_esperados
ORDER BY id_caso,tipo_parte,id_esperada,id_direccion;

SELECT tipo_parte,estado_aplicabilidad,COUNT_BIG(*) AS casos
FROM rep.vw_cobertura_notificaciones GROUP BY tipo_parte,estado_aplicabilidad;
~~~

El rol existente rol_carga_terceros recibe EXECUTE sobre el procedimiento y SELECT en las tres vistas. No requiere permisos directos de escritura sobre las tablas nuevas. Se mantiene la cadena de propiedad dbo.

La generacion tambien puede automatizarse desde las publicaciones de Excel/Canopus/terceros. La configuracion de SQL17 y de las Functions esta en NOTIFICACIONES_AUTOMATIZACION.md. El cruce PST sigue siendo un paso posterior.

## Pruebas SQL

~~~powershell
$env:NOTIF_SQL_VALIDAR='1'
python -m unittest discover -s tests -p test_notificaciones_esperadas_sql.py -v
Remove-Item Env:NOTIF_SQL_VALIDAR
~~~

Las pruebas crean el modelo dentro de una transaccion exterior y revierten todo al terminar. Se omiten si existen tablas reales de esperadas. No ejecutarlas sobre un modelo con datos publicados: usar una copia.
