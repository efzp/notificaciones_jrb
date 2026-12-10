/* Resumen de solo lectura. Sin tabla de resumen ni refresco materializado.
   Una fila por id_caso; no fusiona audiencias de una misma cedula.
   Las entidades multiples se conservan individualmente. No evalua cumplimiento legal.
   Ejecutar los lotes separados por GO exclusivamente en JRB. */
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 52200,N'Base incorrecta.',1;
IF OBJECT_ID(N'notif.resultado_cruce_notificacion',N'U') IS NULL
 OR OBJECT_ID(N'rep.vw_cobertura_notificaciones',N'V') IS NULL
 THROW 52201,N'Faltan los resultados de cruce o la cobertura de obligaciones.',1;
GO
CREATE OR ALTER PROCEDURE rep.consultar_resumen_notificaciones_paciente
 @desde date=NULL,
 @hasta date=NULL,
 @cedula nvarchar(50)=NULL,
 @id_caso bigint=NULL,
 @sala tinyint=NULL,
 @solo_pendientes bit=0,
 @incluir_detalle bit=1,
 @id_calendario smallint=NULL
AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 52200,N'Base incorrecta.',1;
 IF (@desde IS NULL AND @hasta IS NOT NULL) OR (@desde IS NOT NULL AND @hasta IS NULL)
  OR @desde>=@hasta THROW 52202,N'Indique desde y hasta juntos; hasta es exclusivo.',1;
 IF @solo_pendientes IS NULL OR @incluir_detalle IS NULL
  OR @id_caso<=0 OR @sala=0 OR NULLIF(LTRIM(RTRIM(@cedula)),N'') IS NULL AND @cedula IS NOT NULL
  THROW 52203,N'Filtros invalidos.',1;
 SET @cedula=LTRIM(RTRIM(@cedula));
 IF @id_calendario IS NOT NULL AND NOT EXISTS(SELECT 1 FROM cfg.calendario WHERE id_calendario=@id_calendario AND publicado=1)
  THROW 52205,N'El calendario indicado no esta publicado.',1;

 -- Las fuentes se consultan en una misma instantanea. Nunca finalizar transacciones del llamador.
 DECLARE @propia bit=CASE WHEN @@TRANCOUNT=0 THEN 1 ELSE 0 END;
 IF @propia=0 AND (SELECT transaction_isolation_level FROM sys.dm_exec_sessions WHERE session_id=@@SPID)<>5
  THROW 52204,N'Una transaccion externa debe iniciarse con aislamiento SNAPSHOT.',1;
 IF @propia=1 BEGIN SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION; END;
 BEGIN TRY
  SELECT c.id_caso,c.identificacion_paciente AS cedula,c.fecha_audiencia,c.sala,c.reparto_paciente
  INTO #casos
  FROM core.caso c
  WHERE (@desde IS NULL OR (c.fecha_audiencia>=@desde AND c.fecha_audiencia<@hasta))
   AND (@cedula IS NULL OR c.identificacion_paciente=@cedula COLLATE Latin1_General_100_BIN2)
   AND (@id_caso IS NULL OR c.id_caso=@id_caso) AND (@sala IS NULL OR c.sala=@sala)
   AND (EXISTS(SELECT 1 FROM notif.esperada e WHERE e.id_caso=c.id_caso AND e.activo=1)
    OR EXISTS(SELECT 1 FROM ing.fila_origen f JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
     JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga WHERE f.id_caso=c.id_caso))
  OPTION(RECOMPILE);

  SELECT DISTINCT f.id_caso,cd.nombre_paciente
  INTO #nombres
  FROM #casos c JOIN ing.fila_origen f ON f.id_caso=c.id_caso
  JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
  JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga
  JOIN core.caso_dato cd ON cd.id_caso_dato=f.id_caso_dato
  WHERE NULLIF(LTRIM(RTRIM(cd.nombre_paciente)),N'') IS NOT NULL;

  SELECT c.id_caso,COALESCE(@id_calendario,CASE WHEN COUNT(DISTINCT pe.id_calendario)=1 THEN MIN(pe.id_calendario) END) AS id_calendario
  INTO #calendarios FROM #casos c
  LEFT JOIN ing.fila_origen f ON f.id_caso=c.id_caso
  LEFT JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
  LEFT JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga
  LEFT JOIN cfg.perfil_entrada pe ON pe.id_perfil=f.id_perfil AND a.id_archivo IS NOT NULL
  GROUP BY c.id_caso;

  SELECT c.id_caso,cal.id_calendario,cal.nombre AS calendario,cal.version AS version_calendario,
   CASE WHEN cal.nombre=N'COMPAT_SCRIPT_SABANA_2026' AND YEAR(c.fecha_audiencia)<>2026 THEN NULL
    ELSE limite.fecha END AS fecha_limite_notificacion
  INTO #plazos FROM #casos c JOIN #calendarios cc ON cc.id_caso=c.id_caso
  LEFT JOIN cfg.calendario cal ON cal.id_calendario=cc.id_calendario AND cal.publicado=1
  LEFT JOIN cfg.dia_calendario inicio ON inicio.id_calendario=cal.id_calendario AND inicio.fecha=c.fecha_audiencia
  OUTER APPLY(SELECT MIN(d.fecha) AS fecha FROM cfg.dia_calendario d
   WHERE d.id_calendario=cal.id_calendario AND d.es_habil=1 AND d.fecha>c.fecha_audiencia
    AND d.acumulado_habil=inicio.acumulado_habil+3) limite;

  SELECT v.id_caso,v.tipo_parte,v.estado_aplicabilidad
  INTO #cobertura FROM rep.vw_cobertura_notificaciones v JOIN #casos c ON c.id_caso=v.id_caso;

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
  INTO #detalle
  FROM #casos c CROSS JOIN(VALUES('paciente'),('eps'),('afp'),('arl'),('aseguradora'),('ultimoempleador'))t(tipo_parte)
  LEFT JOIN notif.esperada e ON e.id_caso=c.id_caso AND e.tipo_parte=t.tipo_parte AND e.activo=1
  LEFT JOIN core.entidad n ON n.id_entidad=e.id_entidad
  LEFT JOIN notif.resultado_cruce_notificacion r ON r.id_esperada=e.id_esperada AND r.activo=1
  LEFT JOIN #cobertura v ON v.id_caso=c.id_caso AND v.tipo_parte=t.tipo_parte
  OUTER APPLY(SELECT MIN(z.fecha_utc) AS primera_fecha_utc FROM (
   SELECT r.fecha_envio_utc AS fecha_utc
   UNION ALL SELECT m.envio_utc FROM OPENJSON(r.detalle_revision_json,'$.envios') j
    JOIN mail.mensaje m ON m.id_mensaje=TRY_CONVERT(int,j.value)
  ) z) fechas;

  SELECT d.id_caso,d.id_esperada,d.tipo_parte,
   CASE WHEN d.estado IN('NO_APLICA_DECLARADO','NO_APLICA_INDEPENDIENTE') THEN 'NO_APLICA'
    WHEN d.evidencia_atribuible=0 THEN 'SIN_EVIDENCIA_ATRIBUIBLE'
    WHEN p.fecha_limite_notificacion IS NULL THEN 'SIN_CALENDARIO_VALIDADO'
    WHEN d.fecha_primer_envio_local IS NULL THEN 'SIN_FECHA_ENVIO'
    WHEN d.fecha_primer_envio_local<c.fecha_audiencia THEN 'FECHA_ENVIO_INCONSISTENTE'
    WHEN d.fecha_primer_envio_local<=p.fecha_limite_notificacion THEN 'OPORTUNA'
    WHEN d.lista_envios_completa=0 THEN 'REVISION_DETALLE_ENVIO_LIMITADO'
    ELSE 'EXTEMPORANEA' END AS temporalidad_envio
  INTO #temporalidad FROM #detalle d JOIN #casos c ON c.id_caso=d.id_caso JOIN #plazos p ON p.id_caso=d.id_caso;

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
  INTO #roles FROM #detalle GROUP BY id_caso,tipo_parte;

  SELECT id_caso,tipo_parte,
   CONVERT(bit,CASE WHEN SUM(CASE WHEN temporalidad_envio IN('SIN_EVIDENCIA_ATRIBUIBLE','EXTEMPORANEA') THEN 1 ELSE 0 END)>0 THEN 0
    WHEN SUM(CASE WHEN temporalidad_envio NOT IN('OPORTUNA','NO_APLICA') THEN 1 ELSE 0 END)>0 THEN NULL ELSE 1 END) AS condicion,
   CONVERT(bit,CASE WHEN SUM(CASE WHEN temporalidad_envio='SIN_EVIDENCIA_ATRIBUIBLE' THEN 1 ELSE 0 END)>0 THEN 0
    WHEN SUM(CASE WHEN temporalidad_envio NOT IN('OPORTUNA','EXTEMPORANEA','NO_APLICA') THEN 1 ELSE 0 END)>0 THEN NULL
    WHEN SUM(CASE WHEN temporalidad_envio='EXTEMPORANEA' THEN 1 ELSE 0 END)>0 THEN 1 ELSE 0 END) AS condicion_extemporaneo
  INTO #condiciones FROM #temporalidad GROUP BY id_caso,tipo_parte;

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
  INTO #condiciones_caso FROM #condiciones co JOIN #roles ro ON ro.id_caso=co.id_caso AND ro.tipo_parte=co.tipo_parte
  GROUP BY co.id_caso;

  SELECT id_caso,
   MAX(CASE WHEN tipo_parte='paciente' THEN resumen END) AS paciente,
   MAX(CASE WHEN tipo_parte='eps' THEN resumen END) AS eps,
   MAX(CASE WHEN tipo_parte='afp' THEN resumen END) AS afp,
   MAX(CASE WHEN tipo_parte='arl' THEN resumen END) AS arl,
   MAX(CASE WHEN tipo_parte='aseguradora' THEN resumen END) AS aseguradoras,
   MAX(CASE WHEN tipo_parte='ultimoempleador' THEN resumen END) AS empleador,
   STRING_AGG(CASE WHEN obligaciones_pendientes>0 OR roles_pendientes>0 THEN CONVERT(nvarchar(max),tipo_parte) END COLLATE DATABASE_DEFAULT,N', ')
    WITHIN GROUP(ORDER BY tipo_parte COLLATE DATABASE_DEFAULT) AS tipos_pendientes
  INTO #columnas FROM #roles GROUP BY id_caso;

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
  INTO #totales FROM #detalle GROUP BY id_caso;

  SELECT id_caso,
   SUM(CASE WHEN temporalidad_envio='OPORTUNA' THEN 1 ELSE 0 END) AS total_oportunas,
   SUM(CASE WHEN temporalidad_envio='EXTEMPORANEA' THEN 1 ELSE 0 END) AS total_extemporaneas,
   SUM(CASE WHEN temporalidad_envio NOT IN('OPORTUNA','EXTEMPORANEA','NO_APLICA','SIN_EVIDENCIA_ATRIBUIBLE') THEN 1 ELSE 0 END) AS total_revision_temporalidad
  INTO #totales_temporales FROM #temporalidad GROUP BY id_caso;

  SELECT c.id_caso,c.cedula,c.reparto_paciente,c.fecha_audiencia,c.sala,
   (SELECT STRING_AGG(CONVERT(nvarchar(max),n.nombre_paciente) COLLATE DATABASE_DEFAULT,N'; ') WITHIN GROUP(ORDER BY n.nombre_paciente COLLATE DATABASE_DEFAULT)
    FROM #nombres n WHERE n.id_caso=c.id_caso) AS nombre_paciente,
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
   CASE WHEN @incluir_detalle=1 THEN t.entidades_pendientes END AS entidades_pendientes,
   t.primera_revision_utc,t.ultima_revision_utc,
   CASE WHEN @incluir_detalle=1 THEN (SELECT d.id_esperada,d.tipo_parte,d.id_entidad,d.entidad,d.estado_aplicabilidad,d.estado,
    d.motivo_revision,d.id_resultado_cruce,d.descripcion_revision,d.canal,d.evidencia_atribuible,
    d.envio_localizado,d.entrega_reportada,d.lectura_reportada,d.devolucion_reportada,d.evidencia_contradictoria,
    d.id_mensaje_envio,d.id_mensaje_entrega,d.id_mensaje_lectura,d.fecha_revision_utc,d.version_regla_cruce,
    d.fecha_primer_envio_local,d.lista_envios_completa,te.temporalidad_envio,
    dh.dias_habiles AS dias_habiles_a_envio
    FROM #detalle d JOIN #temporalidad te ON te.id_caso=d.id_caso AND te.tipo_parte=d.tipo_parte
     AND (te.id_esperada=d.id_esperada OR (te.id_esperada IS NULL AND d.id_esperada IS NULL))
    OUTER APPLY cfg.fn_dias_habiles(pl.id_calendario,c.fecha_audiencia,d.fecha_primer_envio_local) dh
    WHERE d.id_caso=c.id_caso ORDER BY d.tipo_parte,d.id_esperada FOR JSON PATH,INCLUDE_NULL_VALUES)
    END AS detalle_entidades_json
  FROM #casos c JOIN #columnas p ON p.id_caso=c.id_caso JOIN #totales t ON t.id_caso=c.id_caso
  JOIN #condiciones_caso co ON co.id_caso=c.id_caso JOIN #plazos pl ON pl.id_caso=c.id_caso
  JOIN #totales_temporales tt ON tt.id_caso=c.id_caso
  WHERE @solo_pendientes=0 OR t.total_obligaciones_pendientes>0 OR t.total_roles_sin_generar>0 OR t.total_roles_revision_aplicabilidad>0
   OR tt.total_extemporaneas>0 OR tt.total_revision_temporalidad>0
  ORDER BY c.fecha_audiencia,c.sala,c.cedula,c.id_caso;

  IF @propia=1 COMMIT TRANSACTION;
 END TRY
 BEGIN CATCH
  IF @propia=1 AND XACT_STATE()<>0 ROLLBACK TRANSACTION;
  THROW;
 END CATCH;
END;
