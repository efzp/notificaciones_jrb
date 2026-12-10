# Resumen de notificaciones por paciente y caso

Procedimiento de consulta `rep.consultar_resumen_notificaciones_paciente`, en `sqldb-jrb-sabana-dev`. Consolida al momento de consultar; no requiere refrescar una tabla. Usa `core.caso`, las esperadas activas, sus resultados vigentes y `rep.vw_cobertura_notificaciones`. Los nombres se obtienen de las filas de sábana publicadas vigentes. No cruza nuevamente los PST, ni modifica los datos.

## Consultas

Junio y julio de 2026, una fila por caso:

```sql
EXEC rep.consultar_resumen_notificaciones_paciente
    @desde = '20260601',
    @hasta = '20260801';
```

Solo casos con pendientes, sin la columna de detalle JSON poblada:

```sql
EXEC rep.consultar_resumen_notificaciones_paciente
    @desde = '20260601',
    @hasta = '20260801',
    @solo_pendientes = 1,
    @incluir_detalle = 0;
```

Todos los casos de una cédula, conservando separadas sus audiencias y repartos:

```sql
EXEC rep.consultar_resumen_notificaciones_paciente
    @cedula = N'93349342';
```

También acepta `@id_caso` y `@sala`. Los filtros se combinan mediante AND. `@desde` y `@hasta` deben indicarse juntos; el límite superior es exclusivo. Sin filtros devuelve todos los casos con esperadas activas o filas de sábana publicadas vigentes. Usar fechas para reducir el volumen.

## Lectura del resultado

`id_caso`, `cedula`, `reparto_paciente`, `fecha_audiencia`, `sala` y `nombre_paciente` identifican la fila. Varios nombres vigentes para un caso se muestran concatenados; no se elige arbitrariamente uno histórico.

`paciente`, `eps`, `afp`, `arl`, `aseguradoras` y `empleador` muestran **solo el estatus de la parte**, sin repetir los nombres de las entidades. Si todas sus obligaciones tienen el mismo estado se muestra ese estado. Si todas tienen evidencia positiva con distintos niveles, se muestra el nivel común mínimo (envío, entrega o lectura). Si mezclan obligaciones resueltas y pendientes, o distintos estados pendientes, se muestra `PARCIAL`.

`detalle_entidades_json` conserva cada `id_esperada`, nombre de entidad, aplicabilidad, estado, motivo, indicadores, IDs de evidencia, fecha y versión del cruce. Por tanto, una aseguradora con evidencia nunca oculta a otra pendiente. `entidades_pendientes` también se devuelve solo cuando `@incluir_detalle=1`.

| Campo | Interpretación |
|---|---|
| `total_esperadas` | Obligaciones activas del caso. |
| `total_cruzadas` | Obligaciones con un resultado vigente, cualquiera sea su estado. |
| `total_con_evidencia_atribuible` | Estados envío localizado, entrega reportada o lectura reportada. |
| `total_solo_envio` | Estado final envío localizado. No incluye las filas cuyo estado final es entrega o lectura. |
| `total_entrega_reportada`, `total_lectura_reportada` | Recuentos por estado final, no acumulativos de los indicadores. |
| `total_sin_evidencia`, `total_ambiguas`, `total_plataforma` | Obligaciones en cada estado del motor. Plataforma sigue pendiente. |
| `total_sin_cruzar` | Existe esperada activa, pero todavía no tiene resultado vigente. |
| `total_obligaciones_pendientes` | Esperadas con estado ambiguo, sin evidencia, plataforma o sin cruzar. |
| `total_roles_sin_generar` | Tipos de tercero identificados como pendientes de generación por la cobertura. No se cuentan como obligaciones ya existentes. |
| `total_roles_revision_aplicabilidad` | Tipos sin obligación y sin una exclusión explícita confirmada por cobertura. |
| `total_roles_no_aplica` | Tipos excluidos expresamente o por condición de independiente, según cobertura. No inventa envíos ni presume exclusión por ausencia de esperadas. |
| `no_cumplimiento_revision_manual` | Lista compacta de partes pendientes, comparable al resumen de JNC. Una parte completamente cubierta pero tardía aparece en `partes_extemporaneas`, no en esta lista. |
| `resumen_no_cumplimiento` | Parte y estatus pendiente; agrega una observación cuando la temporalidad necesita revisión. |
| `partes_extemporaneas` | Partes cuyas obligaciones tienen evidencia completa, con al menos un envío tardío. |
| `entidades_pendientes` | Detalle nominal opcional de entidades y estados que requieren atención. |
| `primera_revision_utc`, `ultima_revision_utc` | Rango de fechas de revisión de los resultados incluidos. |

`evidencia_para_todas_las_obligaciones = 1` exige al menos una obligación, evidencia atribuible para todas las esperadas y ausencia de roles por generar o revisar. No certifica entrega, lectura ni cumplimiento legal. Las contradicciones del motor mantienen su estado ambiguo aunque conserven indicadores positivos.

## Oportunidad y extemporaneidad: regla confirmada el 10 de diciembre de 2026

El plazo es **3 días hábiles desde la audiencia**, excluyendo el día de audiencia. Se evalúa la **fecha de envío**, convertida de UTC a fecha de Bogotá. Se usa el calendario publicado del perfil de las filas vigentes de cada caso; puede indicarse `@id_calendario` para seleccionar explícitamente un calendario publicado. `fecha_limite_notificacion` es el tercer día hábil posterior y es inclusivo hasta el final de ese día local. La fecha de una respuesta o acuse tardío no vuelve extemporáneo un envío oportuno. Los 90 días del motor son solamente la ventana de búsqueda.

Para cada parte se devuelven `condicion_pacientes`, `condicion_eps`, `condicion_afp`, `condicion_arl`, `condicion_aseguradoras`, `condicion_empleador`, y sus correspondientes columnas con sufijo `_extemporaneo`:

| Condición oportuna | Condición extemporánea | Interpretación |
|---:|---:|---|
| 1 | 0 | Todas sus obligaciones tienen envío oportuno, o la parte está excluida expresamente como no aplicable. |
| 0 | 1 | Todas tienen evidencia de envío y al menos una fue enviada después del plazo. |
| 0 | 0 | Hay obligaciones sin evidencia atribuible, ambiguas, sin cruzar o pendientes de plataforma, o falta definir/generar la parte. |
| NULL | NULL, o combinación con 0 | No se puede concluir la temporalidad de toda la parte: calendario no validado, fecha faltante/inconsistente o lista de envíos incompleta. Requiere revisión. |

`cumplimiento_total=1` exige todas las partes resueltas oportunamente. `cumplimiento_extemporaneo=1` exige todas las partes resueltas y alguna extemporánea; son excluyentes. Ambos corresponden al criterio operativo de evidencia y plazo, sin equivaler a certificación legal. Si no hay ninguna obligación aplicable, estos indicadores generales son NULL. Una parte no aplicable no crea un envío ni una obligación adicional.

`total_oportunas`, `total_extemporaneas` y `total_revision_temporalidad` clasifican las obligaciones con evidencia positiva, mientras los contadores anteriores conservan los estados originales del motor. La temporalidad individual, la primera fecha de envío localizada, la completitud de la lista y los días hábiles están disponibles en el JSON.

Se usa la primera fecha entre los envíos atribuidos registrados en el resultado (incluido su campo de fecha). El JSON del motor puede limitar la lista a 12 IDs: si existe un envío oportuno visible se acredita oportunidad; si todos los visibles son tardíos pero faltan IDs, se marca revisión en lugar de concluir extemporaneidad. No se incorporan correos candidatos no atribuidos ni las fechas de la sábana como sustitutos del envío PST.

El calendario actual es `COMPAT_SCRIPT_SABANA_2026`, con fines de semana y festivos de 2026. Por ejemplo, audiencia del 4 de junio de 2026 vence el 10 de junio, porque se excluyen el fin de semana y el festivo del 8. Sus fechas de otros años no tienen todos los festivos configurados; para ese calendario el procedimiento deja la temporalidad sin evaluar fuera de 2026.

El estado general se asigna en este orden:

1. `REVISION_APLICABILIDAD_O_GENERACION`: hay tipos por generar o cuya aplicabilidad debe revisarse.
2. `SIN_OBLIGACIONES_APLICABLES`: no existen esperadas y todos los tipos están excluidos expresamente.
3. `PENDIENTE_CRUCE`: ninguna esperada tiene resultado.
4. `CRUCE_PARCIAL`: algunas esperadas aún no tienen resultado.
5. `CON_PENDIENTES`: hay ambiguas o sin evidencia.
6. `PENDIENTE_PLATAFORMA`: las pendientes restantes corresponden a plataformas propias.
7. `REVISION_TEMPORALIDAD`: la evidencia está completa, pero falta resolver el calendario o las fechas.
8. `EVIDENCIA_COMPLETA_CON_EXTEMPORANEIDAD`: todas las obligaciones tienen evidencia, con algún envío tardío.
9. `EVIDENCIA_LOCALIZADA_PARA_TODAS`: todas tienen evidencia y envíos oportunos.

Los contadores conservan las distintas causas aunque el estado general muestre una sola. `@solo_pendientes=1` incluye obligaciones pendientes, tipos por generar/revisar, extemporaneidad y revisión de temporalidad.

## Instalación y validación

SQL: `sql/22_resumen_notificaciones_paciente.sql`, lotes separados por `GO`. Requiere los objetos existentes de esperadas, cobertura y cruce. No asigna permisos adicionales ni modifica JNC. El consumidor debe tener permiso de ejecución del procedimiento.

Consulta las fuentes en una instantánea consistente y utiliza únicamente tablas temporales. En una conexión normal administra su transacción de lectura. Si se llama dentro de una transacción externa, esta debe haberse iniciado con aislamiento SNAPSHOT; no finaliza la transacción del llamador.

Validación real con rollback: repetibilidad del DDL, correspondencia individual de todas las esperadas de junio/julio, una fila por caso, entidades múltiples, ausencia de duplicados, estados de plataforma, no aplica, sin cruzar, filtros y separación de dos audiencias de una misma cédula. Además se comprueban festivos y fines de semana, los dos lados del límite a medianoche de Bogotá, entidades oportunas y tardías en una misma parte, indicadores generales excluyentes, acuses tardíos y listas de evidencia limitadas. Los datos sintéticos y el DDL de prueba se revierten antes de instalar. Informe actualizado: `resultados/VALIDACION_RESUMEN_NOTIFICACIONES_20261210.json`; el informe del 9 de diciembre conserva la primera versión.

## Vista filtrada de 100 pacientes prioritarios

`rep.vw_100_pacientes_prioritarios_junio_julio_2026` conserva la selección fija realizada el 10 de diciembre de 2026 sobre el resumen de junio/julio. Contiene 100 cédulas distintas y los 103 casos del período asociados a ellas. La pertenencia y el orden de selección son fijos; los estados y las condiciones se calculan al consultar la vista.

La prioridad se determina por el peor caso de cada paciente: primero notificación al paciente sin resolver, después menor cantidad de partes cumplidas oportunamente, después menor cantidad resuelta aun extemporáneamente, después mayor cantidad pendiente. Los desempates usan audiencia más antigua, cédula e ID de caso. Las partes `NO_APLICA` no aumentan el puntaje de condiciones cumplidas. Las partes pendientes de definir aplicabilidad sí permanecen entre las condiciones por revisar.

En los 100 casos que determinaron la selección hay cero partes oportunas y cero partes completamente resueltas. El estatus de paciente es `SIN_EVIDENCIA_LOCALIZADA` para 95 y `COINCIDENCIA_AMBIGUA` para 5. Esto describe el caso prioritario; la vista conserva los otros casos del mismo paciente para no ocultar sus resultados.

Una fila por paciente, mostrando el caso que determinó su prioridad:

```sql
SELECT orden_seleccion, cedula, nombre_paciente,
       id_caso, reparto_paciente, fecha_audiencia, sala,
       paciente, eps, afp, arl, aseguradoras, empleador,
       condiciones_cumplidas, condiciones_resueltas,
       condiciones_pendientes, no_cumplimiento_revision_manual,
       resumen_no_cumplimiento
FROM rep.vw_100_pacientes_prioritarios_junio_julio_2026
WHERE id_caso = id_caso_priorizado
ORDER BY orden_seleccion;
```

Para ver los 103 casos completos de esos mismos 100 pacientes:

```sql
SELECT *
FROM rep.vw_100_pacientes_prioritarios_junio_julio_2026
ORDER BY orden_seleccion, fecha_audiencia, id_caso;
```

`condiciones_cumplidas` cuenta partes oportunas aplicables; `condiciones_resueltas` cuenta partes completamente cubiertas, incluyendo las extemporáneas; `condiciones_pendientes` conserva también los tipos por generar o cuya aplicabilidad debe definirse. No cuentan simplemente envíos individuales: todas las entidades de una parte deben superar su condición. `fecha_corte_seleccion_utc` identifica cuándo se obtuvo la selección, y `orden_seleccion` no es un ranking recalculado automáticamente.

Fuente: `sql/23_vista_100_pacientes_prioritarios.sql`. Su lógica se genera a partir de las expresiones del procedimiento validado, conservando la selección en `resultados/prioritarios100_20261210/seleccion.json`. Si cambia la regla del procedimiento, regenerar y validar la vista con `tools/crear_vista_prioritarios100.py`; no asumir que una vista puede ejecutar un procedimiento almacenado.

Listado local: `resultados/prioritarios100_20261210/LISTADO_100_PACIENTES.txt`. Validación: `VALIDACION_VISTA.json` en esa misma carpeta, con 100 cédulas, 103 casos y cero diferencias contra el resumen por procedimiento. No se crearon tablas ni se modificaron resultados de cruce.
