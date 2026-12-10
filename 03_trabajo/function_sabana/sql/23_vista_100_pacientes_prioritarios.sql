/* Cohorte FIJA de100cedulas seleccionada el10dic2026 para junio/julio2026.
   Prioridad: paciente pendiente, menos partes oportunas, menos resueltas,
   mas pendientes; desempate audiencia/cedula/id_caso. NO_APLICA no aumenta cumplidas.
   Incluye TODOS sus casos del periodo; estados y condiciones se consultan en vivo.
   Sin nuevas tablas ni cambios en datos. No vuelve a seleccionar otros pacientes.
   Expresiones derivadas del procedimiento de resumen; conservar su equivalencia.
*/
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 52300,N'Base incorrecta.',1;
GO
CREATE OR ALTER VIEW rep.vw_100_pacientes_prioritarios_junio_julio_2026
AS
WITH v_seleccion AS (SELECT x.orden_seleccion,x.id_caso_priorizado FROM (VALUES
 (1,3737),
 (2,7247),
 (3,7208),
 (4,7207),
 (5,7249),
 (6,7251),
 (7,7242),
 (8,7245),
 (9,7211),
 (10,7246),
 (11,7252),
 (12,7250),
 (13,7228),
 (14,7217),
 (15,7225),
 (16,7206),
 (17,7227),
 (18,7248),
 (19,2745),
 (20,7212),
 (21,7220),
 (22,7221),
 (23,7234),
 (24,7257),
 (25,7265),
 (26,7273),
 (27,7290),
 (28,7256),
 (29,7263),
 (30,7262),
 (31,7291),
 (32,7254),
 (33,7293),
 (34,7266),
 (35,7288),
 (36,7268),
 (37,7259),
 (38,7264),
 (39,7253),
 (40,7267),
 (41,7292),
 (42,7258),
 (43,6962),
 (44,6964),
 (45,6942),
 (46,6959),
 (47,6948),
 (48,6946),
 (49,6939),
 (50,6950),
 (51,6933),
 (52,6958),
 (53,7296),
 (54,7300),
 (55,7315),
 (56,7314),
 (57,7297),
 (58,7294),
 (59,7308),
 (60,7313),
 (61,7309),
 (62,7347),
 (63,7329),
 (64,7341),
 (65,7353),
 (66,7333),
 (67,7321),
 (68,7319),
 (69,7337),
 (70,7318),
 (71,7346),
 (72,7327),
 (73,7338),
 (74,7317),
 (75,7320),
 (76,7335),
 (77,7344),
 (78,7339),
 (79,7343),
 (80,7350),
 (81,7340),
 (82,7324),
 (83,7342),
 (84,7364),
 (85,7378),
 (86,2038),
 (87,7374),
 (88,7379),
 (89,7369),
 (90,7375),
 (91,2040),
 (92,7376),
 (93,2026),
 (94,7366),
 (95,2116),
 (96,2114),
 (97,2110),
 (98,2112),
 (99,2120),
 (100,5912)
 )x(orden_seleccion,id_caso_priorizado)),
v_casos AS (
SELECT s.orden_seleccion,s.id_caso_priorizado,c.id_caso,c.identificacion_paciente AS cedula,c.fecha_audiencia,c.sala,c.reparto_paciente
 FROM v_seleccion s JOIN core.caso base ON base.id_caso=s.id_caso_priorizado
 JOIN core.caso c ON c.identificacion_paciente=base.identificacion_paciente
 WHERE c.fecha_audiencia>='20260601' AND c.fecha_audiencia<'20260801'
 AND (EXISTS(SELECT 1 FROM notif.esperada e WHERE e.id_caso=c.id_caso AND e.activo=1)
  OR EXISTS(SELECT 1 FROM ing.fila_origen f JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
   JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga WHERE f.id_caso=c.id_caso))
),
v_nombres AS (
SELECT DISTINCT f.id_caso,cd.nombre_paciente
  
  FROM v_casos c JOIN ing.fila_origen f ON f.id_caso=c.id_caso
  JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
  JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga
  JOIN core.caso_dato cd ON cd.id_caso_dato=f.id_caso_dato
  WHERE NULLIF(LTRIM(RTRIM(cd.nombre_paciente)),N'') IS NOT NULL
),
v_calendarios AS (
SELECT c.id_caso,COALESCE(NULL,CASE WHEN COUNT(DISTINCT pe.id_calendario)=1 THEN MIN(pe.id_calendario) END) AS id_calendario
   FROM v_casos c
  LEFT JOIN ing.fila_origen f ON f.id_caso=c.id_caso
  LEFT JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
  LEFT JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga
  LEFT JOIN cfg.perfil_entrada pe ON pe.id_perfil=f.id_perfil AND a.id_archivo IS NOT NULL
  GROUP BY c.id_caso
),
v_plazos AS (
SELECT c.id_caso,cal.id_calendario,cal.nombre AS calendario,cal.version AS version_calendario,
   CASE WHEN cal.nombre=N'COMPAT_SCRIPT_SABANA_2026' AND YEAR(c.fecha_audiencia)<>2026 THEN NULL
    ELSE limite.fecha END AS fecha_limite_notificacion
   FROM v_casos c JOIN v_calendarios cc ON cc.id_caso=c.id_caso
  LEFT JOIN cfg.calendario cal ON cal.id_calendario=cc.id_calendario AND cal.publicado=1
  LEFT JOIN cfg.dia_calendario inicio ON inicio.id_calendario=cal.id_calendario AND inicio.fecha=c.fecha_audiencia
  OUTER APPLY(SELECT MIN(d.fecha) AS fecha FROM cfg.dia_calendario d
   WHERE d.id_calendario=cal.id_calendario AND d.es_habil=1 AND d.fecha>c.fecha_audiencia
    AND d.acumulado_habil=inicio.acumulado_habil+3) limite
),
v_cobertura AS (
SELECT v.id_caso,v.tipo_parte,v.estado_aplicabilidad
   FROM rep.vw_cobertura_notificaciones v JOIN v_casos c ON c.id_caso=v.id_caso
),
v_detalle AS (
SELECT c.id_caso,t.tipo_parte,e.id_esperada,e.id_entidad,
   CASE WHEN t.tipo_parte='paciente' THEN N'PACIENTE'
    WHEN e.id_esperada IS NOT NULL THEN COALESCE(n.nombre,N'SIN_ENTIDAD') END AS entidad,
   COALESCE(v.estado_aplicabilidad,CASE WHEN e.id_esperada IS NOT NULL THEN 'APLICA' ELSE 'REVISION_APLICABILIDAD' END) AS estado_aplicabilidad,
   CASE WHEN e.id_esperada IS NOT NULL THEN COALESCE(r.estado_revision_notificacion,'SIN_CRUZAR')
    WHEN v.estado_aplicabilidad IN('NO_APLICA_DECLARADO','NO_APLICA_INDEPENDIENTE') THEN v.estado_aplicabilidad
    WHEN v.estado_aplicabilidad='SIN_GENERAR' THEN 'SIN_GENERAR'
    ELSE 'REVISION_APLICABILIDAD' END AS estado,
   e.motivo_revision,r.id_resultado_cruce,r.descripcion_revision,r.canal,
   r.envio_localizado,r.entrega_reportada,r.lectura_reportada,r.devolucion_reportada,r.evidencia_contradictoria,
   r.id_mensaje_envio,r.id_mensaje_entrega,r.id_mensaje_lectura,r.fecha_revision_utc,r.version_regla_cruce,
   CONVERT(date,DATEADD(hour,-5,fechas.primera_fecha_utc)) AS fecha_primer_envio_local,
   CONVERT(bit,CASE WHEN COALESCE(TRY_CONVERT(int,JSON_VALUE(r.detalle_revision_json,'$.envios_total')),0)>
    (SELECT COUNT(*) FROM OPENJSON(r.detalle_revision_json,'$.envios')) THEN 0 ELSE 1 END) AS lista_envios_completa,
   CONVERT(bit,CASE WHEN r.estado_revision_notificacion IN('ENVIO_LOCALIZADO','ENTREGA_REPORTADA','LECTURA_REPORTADA') THEN 1 ELSE 0 END) AS evidencia_atribuible
  
  FROM v_casos c CROSS JOIN(VALUES('paciente'),('eps'),('afp'),('arl'),('aseguradora'),('ultimoempleador'))t(tipo_parte)
  LEFT JOIN notif.esperada e ON e.id_caso=c.id_caso AND e.tipo_parte=t.tipo_parte AND e.activo=1
  LEFT JOIN core.entidad n ON n.id_entidad=e.id_entidad
  LEFT JOIN notif.resultado_cruce_notificacion r ON r.id_esperada=e.id_esperada AND r.activo=1
  LEFT JOIN v_cobertura v ON v.id_caso=c.id_caso AND v.tipo_parte=t.tipo_parte
  OUTER APPLY(SELECT MIN(z.fecha_utc) AS primera_fecha_utc FROM (
   SELECT r.fecha_envio_utc AS fecha_utc
   UNION ALL SELECT m.envio_utc FROM OPENJSON(r.detalle_revision_json,'$.envios') j
    JOIN mail.mensaje m ON m.id_mensaje=TRY_CONVERT(int,j.value)
  ) z) fechas
),
v_temporalidad AS (
SELECT d.id_caso,d.id_esperada,d.tipo_parte,
   CASE WHEN d.estado IN('NO_APLICA_DECLARADO','NO_APLICA_INDEPENDIENTE') THEN 'NO_APLICA'
    WHEN d.evidencia_atribuible=0 THEN 'SIN_EVIDENCIA_ATRIBUIBLE'
    WHEN p.fecha_limite_notificacion IS NULL THEN 'SIN_CALENDARIO_VALIDADO'
    WHEN d.fecha_primer_envio_local IS NULL THEN 'SIN_FECHA_ENVIO'
    WHEN d.fecha_primer_envio_local<c.fecha_audiencia THEN 'FECHA_ENVIO_INCONSISTENTE'
    WHEN d.fecha_primer_envio_local<=p.fecha_limite_notificacion THEN 'OPORTUNA'
    WHEN d.lista_envios_completa=0 THEN 'REVISION_DETALLE_ENVIO_LIMITADO'
    ELSE 'EXTEMPORANEA' END AS temporalidad_envio
   FROM v_detalle d JOIN v_casos c ON c.id_caso=d.id_caso JOIN v_plazos p ON p.id_caso=d.id_caso
),
v_roles AS (
SELECT id_caso,tipo_parte,
   CASE WHEN MIN(estado)=MAX(estado) THEN MIN(estado)
    WHEN MIN(CONVERT(int,evidencia_atribuible))=1 THEN
     CASE WHEN SUM(CASE WHEN estado='ENVIO_LOCALIZADO' THEN 1 ELSE 0 END)>0 THEN 'ENVIO_LOCALIZADO'
      WHEN SUM(CASE WHEN estado='ENTREGA_REPORTADA' THEN 1 ELSE 0 END)>0 THEN 'ENTREGA_REPORTADA' ELSE 'LECTURA_REPORTADA' END
    ELSE 'PARCIAL' END AS resumen,
   SUM(CASE WHEN id_esperada IS NOT NULL THEN 1 ELSE 0 END) AS esperadas,
   SUM(CONVERT(int,evidencia_atribuible)) AS con_evidencia,
   SUM(CASE WHEN id_esperada IS NOT NULL AND evidencia_atribuible=0 THEN 1 ELSE 0 END) AS obligaciones_pendientes,
   SUM(CASE WHEN id_esperada IS NULL AND estado IN('SIN_GENERAR','REVISION_APLICABILIDAD') THEN 1 ELSE 0 END) AS roles_pendientes
   FROM v_detalle GROUP BY id_caso,tipo_parte
),
v_condiciones AS (
SELECT id_caso,tipo_parte,
   CONVERT(bit,CASE WHEN SUM(CASE WHEN temporalidad_envio IN('SIN_EVIDENCIA_ATRIBUIBLE','EXTEMPORANEA') THEN 1 ELSE 0 END)>0 THEN 0
    WHEN SUM(CASE WHEN temporalidad_envio NOT IN('OPORTUNA','NO_APLICA') THEN 1 ELSE 0 END)>0 THEN NULL ELSE 1 END) AS condicion,
   CONVERT(bit,CASE WHEN SUM(CASE WHEN temporalidad_envio='SIN_EVIDENCIA_ATRIBUIBLE' THEN 1 ELSE 0 END)>0 THEN 0
    WHEN SUM(CASE WHEN temporalidad_envio NOT IN('OPORTUNA','EXTEMPORANEA','NO_APLICA') THEN 1 ELSE 0 END)>0 THEN NULL
    WHEN SUM(CASE WHEN temporalidad_envio='EXTEMPORANEA' THEN 1 ELSE 0 END)>0 THEN 1 ELSE 0 END) AS condicion_extemporaneo
   FROM v_temporalidad GROUP BY id_caso,tipo_parte
),
v_condiciones_caso AS (
SELECT co.id_caso,
   MAX(CASE WHEN co.tipo_parte='paciente' THEN CONVERT(int,condicion) END) AS condicion_pacientes,
   MAX(CASE WHEN co.tipo_parte='eps' THEN CONVERT(int,condicion) END) AS condicion_eps,
   MAX(CASE WHEN co.tipo_parte='afp' THEN CONVERT(int,condicion) END) AS condicion_afp,
   MAX(CASE WHEN co.tipo_parte='arl' THEN CONVERT(int,condicion) END) AS condicion_arl,
   MAX(CASE WHEN co.tipo_parte='aseguradora' THEN CONVERT(int,condicion) END) AS condicion_aseguradoras,
   MAX(CASE WHEN co.tipo_parte='ultimoempleador' THEN CONVERT(int,condicion) END) AS condicion_empleador,
   MAX(CASE WHEN co.tipo_parte='paciente' THEN CONVERT(int,condicion_extemporaneo) END) AS condicion_pacientes_extemporaneo,
   MAX(CASE WHEN co.tipo_parte='eps' THEN CONVERT(int,condicion_extemporaneo) END) AS condicion_eps_extemporaneo,
   MAX(CASE WHEN co.tipo_parte='afp' THEN CONVERT(int,condicion_extemporaneo) END) AS condicion_afp_extemporaneo,
   MAX(CASE WHEN co.tipo_parte='arl' THEN CONVERT(int,condicion_extemporaneo) END) AS condicion_arl_extemporaneo,
   MAX(CASE WHEN co.tipo_parte='aseguradora' THEN CONVERT(int,condicion_extemporaneo) END) AS condicion_aseguradoras_extemporaneo,
   MAX(CASE WHEN co.tipo_parte='ultimoempleador' THEN CONVERT(int,condicion_extemporaneo) END) AS condicion_empleador_extemporaneo,
   CONVERT(bit,CASE WHEN MIN(CONVERT(int,condicion))=0 THEN 0 WHEN COUNT(condicion)<6 THEN NULL ELSE 1 END) AS cumplimiento_total,
   CONVERT(bit,CASE WHEN SUM(CASE WHEN condicion=0 AND condicion_extemporaneo=0 THEN 1 ELSE 0 END)>0 THEN 0
    WHEN COUNT(condicion_extemporaneo)<6 THEN NULL WHEN MAX(CONVERT(int,condicion_extemporaneo))=1 THEN 1 ELSE 0 END) AS cumplimiento_extemporaneo,
   STRING_AGG(CASE WHEN COALESCE(CONVERT(int,condicion),0)=0 AND COALESCE(CONVERT(int,condicion_extemporaneo),0)=0
    THEN CONVERT(nvarchar(max),CASE co.tipo_parte WHEN 'paciente' THEN 'PACIENTES' WHEN 'ultimoempleador' THEN 'EMPLEADOR'
     WHEN 'aseguradora' THEN 'ASEGURADORAS' ELSE UPPER(co.tipo_parte) END) END COLLATE DATABASE_DEFAULT,N', ')
    WITHIN GROUP(ORDER BY co.tipo_parte COLLATE DATABASE_DEFAULT) AS no_cumplimiento_revision_manual,
   STRING_AGG(CASE WHEN condicion_extemporaneo=1 THEN CONVERT(nvarchar(max),UPPER(co.tipo_parte)) END COLLATE DATABASE_DEFAULT,N', ')
    WITHIN GROUP(ORDER BY co.tipo_parte COLLATE DATABASE_DEFAULT) AS partes_extemporaneas,
   STRING_AGG(CASE WHEN COALESCE(CONVERT(int,condicion),0)=0 AND COALESCE(CONVERT(int,condicion_extemporaneo),0)=0
    THEN CONVERT(nvarchar(max),CONCAT(UPPER(co.tipo_parte),N': ',ro.resumen,
     CASE WHEN condicion IS NULL OR condicion_extemporaneo IS NULL THEN N' / REVISAR TEMPORALIDAD' ELSE N'' END)) END COLLATE DATABASE_DEFAULT,N'; ')
    WITHIN GROUP(ORDER BY co.tipo_parte COLLATE DATABASE_DEFAULT) AS resumen_no_cumplimiento
   FROM v_condiciones co JOIN v_roles ro ON ro.id_caso=co.id_caso AND ro.tipo_parte=co.tipo_parte
  GROUP BY co.id_caso
),
v_columnas AS (
SELECT id_caso,
   MAX(CASE WHEN tipo_parte='paciente' THEN resumen END) AS paciente,
   MAX(CASE WHEN tipo_parte='eps' THEN resumen END) AS eps,
   MAX(CASE WHEN tipo_parte='afp' THEN resumen END) AS afp,
   MAX(CASE WHEN tipo_parte='arl' THEN resumen END) AS arl,
   MAX(CASE WHEN tipo_parte='aseguradora' THEN resumen END) AS aseguradoras,
   MAX(CASE WHEN tipo_parte='ultimoempleador' THEN resumen END) AS empleador,
   STRING_AGG(CASE WHEN obligaciones_pendientes>0 OR roles_pendientes>0 THEN CONVERT(nvarchar(max),tipo_parte) END COLLATE DATABASE_DEFAULT,N', ')
    WITHIN GROUP(ORDER BY tipo_parte COLLATE DATABASE_DEFAULT) AS tipos_pendientes
   FROM v_roles GROUP BY id_caso
),
v_totales AS (
SELECT id_caso,
   COUNT(id_esperada) AS total_esperadas,COUNT(id_resultado_cruce) AS total_cruzadas,
   SUM(CONVERT(int,evidencia_atribuible)) AS total_con_evidencia_atribuible,
   SUM(CASE WHEN estado='ENVIO_LOCALIZADO' THEN 1 ELSE 0 END) AS total_solo_envio,
   SUM(CASE WHEN estado='ENTREGA_REPORTADA' THEN 1 ELSE 0 END) AS total_entrega_reportada,
   SUM(CASE WHEN estado='LECTURA_REPORTADA' THEN 1 ELSE 0 END) AS total_lectura_reportada,
   SUM(CASE WHEN estado='SIN_EVIDENCIA_LOCALIZADA' THEN 1 ELSE 0 END) AS total_sin_evidencia,
   SUM(CASE WHEN estado='COINCIDENCIA_AMBIGUA' THEN 1 ELSE 0 END) AS total_ambiguas,
   SUM(CASE WHEN estado='REQUIERE_VALIDACION_PLATAFORMA' THEN 1 ELSE 0 END) AS total_plataforma,
   SUM(CASE WHEN estado='SIN_CRUZAR' THEN 1 ELSE 0 END) AS total_sin_cruzar,
   SUM(CASE WHEN id_esperada IS NOT NULL AND evidencia_atribuible=0 THEN 1 ELSE 0 END) AS total_obligaciones_pendientes,
   SUM(CASE WHEN estado='SIN_GENERAR' THEN 1 ELSE 0 END) AS total_roles_sin_generar,
   SUM(CASE WHEN estado='REVISION_APLICABILIDAD' THEN 1 ELSE 0 END) AS total_roles_revision_aplicabilidad,
   SUM(CASE WHEN estado IN('NO_APLICA_DECLARADO','NO_APLICA_INDEPENDIENTE') THEN 1 ELSE 0 END) AS total_roles_no_aplica,
   MIN(fecha_revision_utc) AS primera_revision_utc,MAX(fecha_revision_utc) AS ultima_revision_utc,
   STRING_AGG(CASE WHEN evidencia_atribuible=0 AND estado NOT IN('NO_APLICA_DECLARADO','NO_APLICA_INDEPENDIENTE')
    THEN CONVERT(nvarchar(max),CONCAT(tipo_parte,N' | ',COALESCE(entidad,N'SIN ENTIDAD/OBLIGACION'),N' | ',estado)) END COLLATE DATABASE_DEFAULT,N'; ')
    WITHIN GROUP(ORDER BY tipo_parte COLLATE DATABASE_DEFAULT,id_esperada) AS entidades_pendientes
   FROM v_detalle GROUP BY id_caso
),
v_totales_temporales AS (
SELECT id_caso,
   SUM(CASE WHEN temporalidad_envio='OPORTUNA' THEN 1 ELSE 0 END) AS total_oportunas,
   SUM(CASE WHEN temporalidad_envio='EXTEMPORANEA' THEN 1 ELSE 0 END) AS total_extemporaneas,
   SUM(CASE WHEN temporalidad_envio NOT IN('OPORTUNA','EXTEMPORANEA','NO_APLICA','SIN_EVIDENCIA_ATRIBUIBLE') THEN 1 ELSE 0 END) AS total_revision_temporalidad
   FROM v_temporalidad GROUP BY id_caso
),
v_salida AS (
SELECT c.orden_seleccion,c.id_caso_priorizado,c.id_caso,c.cedula,c.reparto_paciente,c.fecha_audiencia,c.sala,
   (SELECT STRING_AGG(CONVERT(nvarchar(max),n.nombre_paciente) COLLATE DATABASE_DEFAULT,N'; ') WITHIN GROUP(ORDER BY n.nombre_paciente COLLATE DATABASE_DEFAULT)
    FROM v_nombres n WHERE n.id_caso=c.id_caso) AS nombre_paciente,
   p.paciente,p.eps,p.afp,p.arl,p.aseguradoras,p.empleador,
   pl.fecha_limite_notificacion,CONVERT(int,3) AS plazo_dias_habiles,pl.id_calendario,pl.calendario,pl.version_calendario,
   CONVERT(bit,co.condicion_pacientes) AS condicion_pacientes,CONVERT(bit,co.condicion_eps) AS condicion_eps,
   CONVERT(bit,co.condicion_afp) AS condicion_afp,CONVERT(bit,co.condicion_arl) AS condicion_arl,
   CONVERT(bit,co.condicion_aseguradoras) AS condicion_aseguradoras,CONVERT(bit,co.condicion_empleador) AS condicion_empleador,
   CONVERT(bit,co.condicion_pacientes_extemporaneo) AS condicion_pacientes_extemporaneo,
   CONVERT(bit,co.condicion_eps_extemporaneo) AS condicion_eps_extemporaneo,
   CONVERT(bit,co.condicion_afp_extemporaneo) AS condicion_afp_extemporaneo,
   CONVERT(bit,co.condicion_arl_extemporaneo) AS condicion_arl_extemporaneo,
   CONVERT(bit,co.condicion_aseguradoras_extemporaneo) AS condicion_aseguradoras_extemporaneo,
   CONVERT(bit,co.condicion_empleador_extemporaneo) AS condicion_empleador_extemporaneo,
   CASE WHEN t.total_esperadas>0 THEN co.cumplimiento_total END AS cumplimiento_total,
   CASE WHEN t.total_esperadas>0 THEN co.cumplimiento_extemporaneo END AS cumplimiento_extemporaneo,
   co.no_cumplimiento_revision_manual,co.resumen_no_cumplimiento,co.partes_extemporaneas,
   tt.total_oportunas,tt.total_extemporaneas,tt.total_revision_temporalidad,
   t.total_esperadas,t.total_cruzadas,t.total_con_evidencia_atribuible,t.total_solo_envio,
   t.total_entrega_reportada,t.total_lectura_reportada,t.total_sin_evidencia,t.total_ambiguas,t.total_plataforma,t.total_sin_cruzar,
   t.total_obligaciones_pendientes,t.total_roles_sin_generar,t.total_roles_revision_aplicabilidad,t.total_roles_no_aplica,
   CONVERT(bit,CASE WHEN t.total_esperadas>0 AND t.total_obligaciones_pendientes=0
    AND t.total_roles_sin_generar=0 AND t.total_roles_revision_aplicabilidad=0 THEN 1 ELSE 0 END) AS evidencia_para_todas_las_obligaciones,
   CASE WHEN t.total_roles_sin_generar>0 OR t.total_roles_revision_aplicabilidad>0 THEN 'REVISION_APLICABILIDAD_O_GENERACION'
    WHEN t.total_esperadas=0 THEN 'SIN_OBLIGACIONES_APLICABLES'
    WHEN t.total_cruzadas=0 THEN 'PENDIENTE_CRUCE'
    WHEN t.total_sin_cruzar>0 THEN 'CRUCE_PARCIAL'
    WHEN t.total_ambiguas>0 OR t.total_sin_evidencia>0 THEN 'CON_PENDIENTES'
    WHEN t.total_plataforma>0 THEN 'PENDIENTE_PLATAFORMA'
    WHEN tt.total_revision_temporalidad>0 THEN 'REVISION_TEMPORALIDAD'
    WHEN tt.total_extemporaneas>0 THEN 'EVIDENCIA_COMPLETA_CON_EXTEMPORANEIDAD'
    ELSE 'EVIDENCIA_LOCALIZADA_PARA_TODAS' END AS estado_resumen,
   CASE WHEN 0=1 THEN t.entidades_pendientes END AS entidades_pendientes,
   t.primera_revision_utc,t.ultima_revision_utc,
   CONVERT(nvarchar(max),NULL) AS detalle_entidades_json
  FROM v_casos c JOIN v_columnas p ON p.id_caso=c.id_caso JOIN v_totales t ON t.id_caso=c.id_caso
  JOIN v_condiciones_caso co ON co.id_caso=c.id_caso JOIN v_plazos pl ON pl.id_caso=c.id_caso
  JOIN v_totales_temporales tt ON tt.id_caso=c.id_caso
  WHERE 0=0 OR t.total_obligaciones_pendientes>0 OR t.total_roles_sin_generar>0 OR t.total_roles_revision_aplicabilidad>0
   OR tt.total_extemporaneas>0 OR tt.total_revision_temporalidad>0
)
SELECT r.*,
 a.condiciones_aplicables,a.condiciones_cumplidas,a.condiciones_resueltas,
 a.condiciones_aplicables-a.condiciones_resueltas AS condiciones_pendientes,
 CONVERT(datetime2(3),'2026-12-10T18:16:03.719478') AS fecha_corte_seleccion_utc
FROM v_salida r
CROSS APPLY(SELECT
 SUM(CASE WHEN x.estado NOT LIKE 'NO_APLICA%' THEN 1 ELSE 0 END) AS condiciones_aplicables,
 SUM(CASE WHEN x.estado NOT LIKE 'NO_APLICA%' AND x.condicion=1 THEN 1 ELSE 0 END) AS condiciones_cumplidas,
 SUM(CASE WHEN x.estado NOT LIKE 'NO_APLICA%' AND (x.condicion=1 OR x.extemporanea=1) THEN 1 ELSE 0 END) AS condiciones_resueltas
 FROM (VALUES(r.paciente,r.condicion_pacientes,r.condicion_pacientes_extemporaneo),
  (r.eps,r.condicion_eps,r.condicion_eps_extemporaneo),(r.afp,r.condicion_afp,r.condicion_afp_extemporaneo),
  (r.arl,r.condicion_arl,r.condicion_arl_extemporaneo),(r.aseguradoras,r.condicion_aseguradoras,r.condicion_aseguradoras_extemporaneo),
  (r.empleador,r.condicion_empleador,r.condicion_empleador_extemporaneo))x(estado,condicion,extemporanea)
)a;
