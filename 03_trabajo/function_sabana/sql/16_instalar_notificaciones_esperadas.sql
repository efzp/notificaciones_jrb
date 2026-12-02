/* Instalador completo, un solo lote, sin GO.
   Ejecutar en sqldb-jrb-sabana-dev como administrador de la base.
   Fuente: 16_notificaciones_esperadas.sql; SHA256: 862412afa192fd3de7edf77bd1db0b777c648d3acf73dcf14dc03a2ac7ac69c2
   Crea objetos y permisos. NO ejecuta la generacion de obligaciones. */
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET NUMERIC_ROUNDABORT OFF;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 51900,N'Base incorrecta.',1;
BEGIN TRY
 BEGIN TRANSACTION;
 DECLARE @r int;
 EXEC @r=sys.sp_getapplock @Resource=N'notif:migracion',
  @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000;
 IF @r<0 THROW 51908,N'Otra migracion esta en ejecucion.',1;

 EXEC sys.sp_executesql N'/* Ejecutar en sqldb-jrb-sabana-dev. Cada GO separa un lote.
   No envia correos ni cruza PST. Requiere DDL 15 y catalogo 09/10.
   Los originales no se modifican. INDEPENDIENTE no genera empleador.
   JNC aporta referencias; JRB_PST solo aporta contactos aceptados por revision.
   Una parte sin entidad permanece pendiente; Canopus no crea casos nuevos. */
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET NUMERIC_ROUNDABORT OFF;
IF DB_NAME()<>N''sqldb-jrb-sabana-dev'' THROW 51900,N''Base incorrecta.'',1;
IF OBJECT_ID(N''rep.vw_contactos_caso'',N''V'') IS NULL
 OR OBJECT_ID(N''ref.entidad_correo_revision'',N''U'') IS NULL
 THROW 51901,N''Faltan DDL 15 o catalogo de terceros.'',1;
IF (SELECT snapshot_isolation_state FROM sys.databases WHERE name=DB_NAME())<>1
 THROW 51902,N''Se requiere ALLOW_SNAPSHOT_ISOLATION ON.'',1;
IF SCHEMA_ID(N''notif'') IS NULL EXEC(N''CREATE SCHEMA notif AUTHORIZATION dbo;'');

IF OBJECT_ID(N''notif.esperada'',N''U'') IS NULL
BEGIN
 CREATE TABLE notif.esperada(
  id_esperada bigint IDENTITY NOT NULL CONSTRAINT PK_notif_esperada PRIMARY KEY,
  id_caso bigint NOT NULL REFERENCES core.caso(id_caso),
  tipo_parte varchar(20) NOT NULL,
  id_entidad int NULL REFERENCES core.entidad(id_entidad),
  id_parte_sin_entidad bigint NULL REFERENCES core.caso_parte(id_caso_parte),
  id_fila_canopus_base bigint NULL REFERENCES ing.canopus_fila(id_fila_canopus),
  clave_parte AS COALESCE(CONVERT(bigint,id_entidad),-id_parte_sin_entidad,CONVERT(bigint,0)) PERSISTED,
  motivo_revision varchar(40) NULL,
  id_carga_terceros int NULL REFERENCES ing.terceros_carga(id_carga_terceros),
  version_regla smallint NOT NULL CONSTRAINT DF_notif_regla DEFAULT(1),
  activo bit NOT NULL CONSTRAINT DF_notif_activo DEFAULT(1),
  creado_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_creado DEFAULT SYSUTCDATETIME(),
  actualizado_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_actualizado DEFAULT SYSUTCDATETIME(),
  CONSTRAINT UQ_notif_esperada UNIQUE(id_caso,tipo_parte,clave_parte),
  CONSTRAINT CK_notif_rol CHECK(tipo_parte IN(''paciente'',''arl'',''afp'',''eps'',''aseguradora'',''ultimoempleador'')),
  CONSTRAINT CK_notif_identidad CHECK(
   (tipo_parte=''paciente'' AND id_entidad IS NULL AND id_parte_sin_entidad IS NULL) OR
   (tipo_parte<>''paciente'' AND ((id_entidad IS NOT NULL AND id_entidad>0 AND id_parte_sin_entidad IS NULL) OR
    (id_entidad IS NULL AND (id_parte_sin_entidad IS NOT NULL OR id_fila_canopus_base IS NOT NULL))))),
  CONSTRAINT FK_notif_parte_anonima FOREIGN KEY(id_caso,id_parte_sin_entidad,tipo_parte)
   REFERENCES core.caso_parte(id_caso,id_caso_parte,tipo_parte)
 );
END;
IF OBJECT_ID(N''notif.esperada_correo'',N''U'') IS NULL
BEGIN
 CREATE TABLE notif.esperada_correo(
  id_esperada bigint NOT NULL REFERENCES notif.esperada(id_esperada),
  id_direccion int NOT NULL REFERENCES mail.direccion(id_direccion),
  origen varchar(12) NOT NULL,
  id_contacto_reportado bigint NULL REFERENCES ref.contacto_reportado(id_contacto_reportado),
  id_entidad_correo int NULL REFERENCES ref.entidad_correo(id_entidad_correo),
  id_carga_terceros int NULL REFERENCES ing.terceros_carga(id_carga_terceros),
  id_revision bigint NULL REFERENCES ref.entidad_correo_revision(id_revision),
  activo bit NOT NULL CONSTRAINT DF_notif_correo_activo DEFAULT(1),
  actualizado_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_correo_fecha DEFAULT SYSUTCDATETIME(),
  CONSTRAINT PK_notif_esperada_correo PRIMARY KEY(id_esperada,id_direccion),
  CONSTRAINT CK_notif_correo_origen CHECK(
   (origen IN(''CONSOLIDADO'',''CANOPUS'') AND id_contacto_reportado IS NOT NULL
    AND id_entidad_correo IS NULL AND id_revision IS NULL) OR
   (origen IN(''JNC'',''JRB_PST'') AND id_contacto_reportado IS NULL
    AND id_entidad_correo IS NOT NULL AND id_carga_terceros IS NOT NULL)),
  CONSTRAINT CK_notif_correo_pst CHECK(origen<>''JRB_PST'' OR id_revision IS NOT NULL)
 );
END;';

 EXEC sys.sp_executesql N'CREATE OR ALTER PROCEDURE notif.actualizar_esperadas
 @id_carga_canopus int=NULL,
 @id_caso bigint=NULL,
 @simular bit=1
AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 SET ANSI_WARNINGS ON;
 SET ANSI_PADDING ON;
 SET ARITHABORT ON;
 SET CONCAT_NULL_YIELDS_NULL ON;
 SET NUMERIC_ROUNDABORT OFF;
 IF DB_NAME()<>N''sqldb-jrb-sabana-dev'' THROW 51903,N''Base incorrecta.'',1;
 IF @simular IS NULL OR (@id_carga_canopus IS NOT NULL AND @id_caso IS NOT NULL)
  THROW 51904,N''Indique un solo filtro y @simular=0 o 1.'',1;
 DECLARE @externa bit=CASE WHEN @@TRANCOUNT>0 THEN 1 ELSE 0 END,
  @bloqueo int,@corte int,@ahora datetime2(3)=SYSUTCDATETIME();
 SET TRANSACTION ISOLATION LEVEL SNAPSHOT;
 BEGIN TRY
  IF @externa=0 BEGIN TRANSACTION;
  ELSE SAVE TRANSACTION notif_actualizar;
  EXEC @bloqueo=sys.sp_getapplock @Resource=N''notif:actualizar'',
   @LockMode=''Exclusive'',@LockOwner=''Transaction'',@LockTimeout=10000;
  IF @bloqueo<0 THROW 51905,N''Otra generacion esta en ejecucion.'',1;
  IF @id_carga_canopus IS NOT NULL AND NOT EXISTS(
   SELECT 1 FROM ing.canopus_carga WHERE id_carga_canopus=@id_carga_canopus)
   THROW 51906,N''La carga Canopus no existe.'',1;
  IF @id_caso IS NOT NULL AND NOT EXISTS(SELECT 1 FROM core.caso WHERE id_caso=@id_caso)
   THROW 51907,N''El caso no existe.'',1;
  SELECT @corte=id_carga_terceros FROM ing.terceros_publicacion WHERE id=1;

  -- Incluye casos historicos del ambito para poder inactivar lo que dejo de aplicar.
  CREATE TABLE #ambito(id_caso bigint NOT NULL PRIMARY KEY,cedula nvarchar(50) COLLATE Latin1_General_100_BIN2 NOT NULL,
   fecha_audiencia date NOT NULL,INDEX IX_ambito_cedula NONCLUSTERED(cedula));
  INSERT #ambito SELECT c.id_caso,c.identificacion_paciente,c.fecha_audiencia FROM core.caso c
  WHERE (@id_caso IS NULL OR c.id_caso=@id_caso) AND
   (@id_carga_canopus IS NULL OR EXISTS(SELECT 1 FROM ing.canopus_fila cf
    WHERE cf.id_carga_canopus=@id_carga_canopus AND cf.cedula=c.identificacion_paciente)) OPTION(RECOMPILE);

  CREATE TABLE #filas(id_fila bigint NOT NULL PRIMARY KEY,id_caso bigint NOT NULL);
  INSERT #filas SELECT f.id_fila,f.id_caso
  FROM ing.archivo a JOIN ing.carga ca ON ca.id_carga=a.id_carga_vigente AND ca.estado=''PUBLICADA''
  JOIN ing.fila_origen f ON f.id_carga=ca.id_carga JOIN #ambito s ON s.id_caso=f.id_caso;

  SELECT NULLIF(cp.id_caso_parte,0) AS id_caso_parte,cp.id_caso,cp.tipo_parte,cp.id_entidad AS entidad_original,
   COALESCE(eq.id_entidad_representante,cp.id_entidad) AS id_entidad,
   CONVERT(bigint,NULL) AS id_fila_canopus_base,CONVERT(varchar(40),NULL) AS revision_canopus,
   MAX(CASE WHEN (pf.mascara_no_aplica&1)=1 THEN 1 ELSE 0 END) AS tiene_no_aplica,
   MIN(CASE WHEN (pf.mascara_no_aplica&1)=1 THEN 1 ELSE 0 END) AS todos_no_aplica,
   CONVERT(bit,CASE WHEN cp.tipo_parte=''ultimoempleador'' AND
    LTRIM(RTRIM(e.nombre)) COLLATE Latin1_General_100_CI_AI=N''INDEPENDIENTE'' THEN 1 ELSE 0 END) AS independiente
  INTO #partes
  FROM #filas f JOIN ing.parte_fila pf ON pf.id_fila=f.id_fila
  JOIN core.caso_parte cp ON cp.id_caso_parte=pf.id_caso_parte
  LEFT JOIN core.entidad e ON e.id_entidad=cp.id_entidad
  LEFT JOIN ref.entidad_equivalencia eq ON eq.id_carga_terceros=@corte
   AND eq.origen=''JRB'' AND eq.tipo_parte=cp.tipo_parte AND eq.id_entidad_origen=cp.id_entidad
  GROUP BY cp.id_caso_parte,cp.id_caso,cp.tipo_parte,cp.id_entidad,
   eq.id_entidad_representante,e.nombre OPTION(RECOMPILE);

  -- Canopus completa un empleador faltante, solo si existe una entidad unica.
  SELECT cf.cedula,MIN(cf.id_fila_canopus) AS id_fila_canopus_base,
   MAX(CASE WHEN LTRIM(RTRIM(cf.empleador_reportado)) COLLATE Latin1_General_100_CI_AI=N''INDEPENDIENTE'' THEN 1 ELSE 0 END) AS independiente,
   COUNT(DISTINCT CASE WHEN cf.estado_empleador=''ASOCIADO'' AND
    LTRIM(RTRIM(cf.empleador_reportado)) COLLATE Latin1_General_100_CI_AI<>N''INDEPENDIENTE''
    THEN COALESCE(eq.id_entidad_representante,cf.id_entidad_empleador) END) AS entidades,
   MAX(CASE WHEN LTRIM(RTRIM(cf.empleador_reportado)) COLLATE Latin1_General_100_CI_AI<>N''INDEPENDIENTE''
    THEN COALESCE(eq.id_entidad_representante,cf.id_entidad_empleador) END) AS entidad,
   MAX(CASE WHEN cf.id_entidad_empleador IS NULL AND
    LTRIM(RTRIM(cf.empleador_reportado)) COLLATE Latin1_General_100_CI_AI<>N''INDEPENDIENTE'' THEN 1 ELSE 0 END) AS sin_resolver,
   MAX(CASE WHEN LTRIM(RTRIM(cf.empleador_reportado)) COLLATE Latin1_General_100_CI_AI<>N''INDEPENDIENTE'' THEN 1 ELSE 0 END) AS tiene_empresa
  INTO #can_empleador FROM ing.canopus_fila cf
  JOIN ing.canopus_carga cc ON cc.id_carga_canopus=cf.id_carga_canopus AND cc.estado=''PUBLICADA'' AND cc.vigente=1
  LEFT JOIN ref.entidad_equivalencia eq ON eq.id_carga_terceros=@corte AND eq.origen=''JRB''
   AND eq.tipo_parte=''ultimoempleador'' AND eq.id_entidad_origen=cf.id_entidad_empleador
  WHERE NULLIF(LTRIM(RTRIM(cf.empleador_reportado)),N'''') IS NOT NULL
   AND LTRIM(RTRIM(cf.empleador_reportado)) COLLATE Latin1_General_100_CI_AI NOT IN(N''NO APLICA'',N''N/A'',N''NULL'')
  GROUP BY cf.cedula;
  UPDATE p SET id_entidad=CASE WHEN ce.independiente=0 AND ce.entidades=1 AND ce.sin_resolver=0 THEN ce.entidad END,
   id_fila_canopus_base=ce.id_fila_canopus_base,
   independiente=CASE WHEN ce.independiente=1 AND ce.tiene_empresa=0 THEN 1 ELSE 0 END,
   revision_canopus=CASE WHEN ce.independiente=1 AND ce.tiene_empresa=1 THEN ''CONFLICTO_EMPLEADOR''
    WHEN ce.entidades>1 THEN ''EMPLEADOR_CANOPUS_AMBIGUO'' END
  FROM #partes p JOIN #ambito a ON a.id_caso=p.id_caso JOIN #can_empleador ce ON ce.cedula=a.cedula
  WHERE p.tipo_parte=''ultimoempleador'' AND p.entidad_original IS NULL AND p.todos_no_aplica=0;
  INSERT #partes
  SELECT NULL,a.id_caso,''ultimoempleador'',NULL,
   CASE WHEN ce.independiente=0 AND ce.entidades=1 AND ce.sin_resolver=0 THEN ce.entidad END,
   ce.id_fila_canopus_base,CASE WHEN ce.independiente=1 AND ce.tiene_empresa=1 THEN ''CONFLICTO_EMPLEADOR''
    WHEN ce.entidades>1 THEN ''EMPLEADOR_CANOPUS_AMBIGUO'' END,0,0,
   CASE WHEN ce.independiente=1 AND ce.tiene_empresa=0 THEN 1 ELSE 0 END
  FROM #ambito a JOIN #can_empleador ce ON ce.cedula=a.cedula
  WHERE EXISTS(SELECT 1 FROM #filas f WHERE f.id_caso=a.id_caso)
   AND NOT EXISTS(SELECT 1 FROM #filas f JOIN ing.parte_fila pf ON pf.id_fila=f.id_fila
    WHERE f.id_caso=a.id_caso AND pf.tipo_parte=''ultimoempleador'');

  -- INDEPENDIENTE y NO APLICA se excluyen antes de buscar cualquier correo.
  -- Blancos con datos de notificacion conservan la parte anonima para revision.
  CREATE TABLE #independientes(id_caso bigint NOT NULL PRIMARY KEY);
  INSERT #independientes SELECT id_caso FROM #partes WHERE independiente=1
  UNION SELECT a.id_caso FROM #ambito a JOIN #can_empleador ce ON ce.cedula=a.cedula WHERE ce.independiente=1;
  CREATE TABLE #deseadas(id_caso bigint NOT NULL,tipo_parte varchar(20) NOT NULL,id_entidad int NULL,
   id_parte_sin_entidad bigint NULL,id_fila_canopus_base bigint NULL,clave_parte bigint NOT NULL,motivo_revision varchar(40) NULL,
   PRIMARY KEY(id_caso,tipo_parte,clave_parte));
  INSERT #deseadas SELECT p.id_caso,p.tipo_parte,p.id_entidad,
   CASE WHEN p.tipo_parte<>''paciente'' AND p.id_entidad IS NULL THEN p.id_caso_parte END AS id_parte_sin_entidad,
   MIN(p.id_fila_canopus_base) AS id_fila_canopus_base,
   COALESCE(CONVERT(bigint,p.id_entidad),
    CASE WHEN p.tipo_parte<>''paciente'' THEN -p.id_caso_parte END,CONVERT(bigint,0)) AS clave_parte,
   MAX(CASE
    WHEN p.tipo_parte=''ultimoempleador'' AND EXISTS_INDEP=1 THEN ''CONFLICTO_EMPLEADOR''
    WHEN p.tipo_parte<>''paciente'' AND p.tiene_no_aplica=1 THEN ''CONFLICTO_APLICABILIDAD''
    ELSE p.revision_canopus END) AS motivo_revision
  FROM (
   SELECT p.*,CASE WHEN i.id_caso IS NOT NULL THEN 1 ELSE 0 END AS EXISTS_INDEP
   FROM #partes p LEFT JOIN #independientes i ON i.id_caso=p.id_caso
  ) p
  WHERE p.independiente=0 AND (p.tipo_parte=''paciente'' OR p.todos_no_aplica=0 OR p.entidad_original IS NOT NULL)
  GROUP BY p.id_caso,p.tipo_parte,p.id_entidad,
   CASE WHEN p.tipo_parte<>''paciente'' AND p.id_entidad IS NULL THEN p.id_caso_parte END,
   COALESCE(CONVERT(bigint,p.id_entidad),CASE WHEN p.tipo_parte<>''paciente'' THEN -p.id_caso_parte END,CONVERT(bigint,0));

  -- Contactos declarados vigentes, enlazados por cedula. La entidad debe coincidir.
   SELECT r.id_contacto_reportado,r.tipo_parte,r.id_direccion,r.origen,
    COALESCE(cf.cedula,c.identificacion_paciente) AS cedula,
    COALESCE(eq.id_entidad_representante,
     CASE WHEN r.origen=''CANOPUS'' THEN cf.id_entidad_empleador ELSE cp.id_entidad END) AS id_entidad
   INTO #declarados
   FROM ref.contacto_reportado r JOIN mail.direccion md ON md.id_direccion=r.id_direccion AND md.tipo=''SMTP''
   LEFT JOIN ing.canopus_fila cf ON cf.id_fila_canopus=r.id_fila_canopus
   LEFT JOIN ing.canopus_carga cc ON cc.id_carga_canopus=cf.id_carga_canopus
   LEFT JOIN ing.fila_origen f ON f.id_fila=r.id_fila_consolidado
   LEFT JOIN ing.carga ca ON ca.id_carga=f.id_carga
   LEFT JOIN ing.archivo ar ON ar.id_archivo=ca.id_archivo
   LEFT JOIN core.caso c ON c.id_caso=f.id_caso
   LEFT JOIN ing.parte_fila pf ON pf.id_fila=f.id_fila AND pf.tipo_parte=r.tipo_parte
   LEFT JOIN core.caso_parte cp ON cp.id_caso_parte=pf.id_caso_parte
   LEFT JOIN ref.entidad_equivalencia eq ON eq.id_carga_terceros=@corte AND eq.origen=''JRB''
    AND eq.tipo_parte=r.tipo_parte
    AND eq.id_entidad_origen=CASE WHEN r.origen=''CANOPUS'' THEN cf.id_entidad_empleador ELSE cp.id_entidad END
   WHERE r.estado=''UTILIZABLE'' AND r.tipo_parte<>''por_definir'' AND
    ((r.origen=''CANOPUS'' AND cc.vigente=1 AND cc.estado=''PUBLICADA'') OR
     (r.origen=''CONSOLIDADO'' AND ca.estado=''PUBLICADA'' AND ar.id_carga_vigente=ca.id_carga)) OPTION(RECOMPILE);
  SELECT t.id_caso,t.tipo_parte,t.clave_parte,d.id_direccion,d.origen,NULLIF(d.id_contacto_reportado,0) AS id_contacto_reportado,
   CONVERT(int,NULL) AS id_entidad_correo,CONVERT(bigint,NULL) AS id_revision,
   CASE WHEN d.origen=''CONSOLIDADO'' THEN 10 ELSE 20 END AS prioridad
  INTO #candidatos
  FROM #deseadas t JOIN #ambito a ON a.id_caso=t.id_caso
  JOIN #declarados d ON d.cedula=a.cedula AND d.tipo_parte=t.tipo_parte
   AND (t.tipo_parte=''paciente'' OR (t.id_entidad IS NOT NULL AND t.id_entidad=d.id_entidad)) OPTION(RECOMPILE);

  -- JNC es referencia. JRB_PST requiere aceptacion explicita para evitar circularidad.
  INSERT #candidatos
  SELECT t.id_caso,t.tipo_parte,t.clave_parte,m.id_direccion,mf.origen,NULL,m.id_entidad_correo,
   CASE WHEN rv.decision=''ACEPTADA'' THEN rv.id_revision END,
   CASE WHEN mf.origen=''JNC'' THEN 30 ELSE 40 END
  FROM #deseadas t JOIN #ambito a ON a.id_caso=t.id_caso
  JOIN ref.entidad_correo m ON m.id_entidad=t.id_entidad AND m.tipo_parte=t.tipo_parte
  JOIN ref.entidad_correo_fuente mf ON mf.id_carga_terceros=@corte AND mf.id_entidad_correo=m.id_entidad_correo
  JOIN mail.direccion md ON md.id_direccion=m.id_direccion AND md.tipo=''SMTP''
  OUTER APPLY(SELECT TOP(1) r.id_revision,r.decision FROM ref.entidad_correo_revision r
   WHERE r.id_entidad_correo=m.id_entidad_correo AND r.origen_soporte=mf.origen
    AND r.aplica_desde<=a.fecha_audiencia AND (r.aplica_hasta IS NULL OR r.aplica_hasta>=a.fecha_audiencia)
   ORDER BY r.id_revision DESC)rv
  WHERE t.tipo_parte<>''paciente'' AND
   ((mf.origen=''JNC'' AND COALESCE(rv.decision,''ACEPTADA'')=''ACEPTADA'') OR
    (mf.origen=''JRB_PST'' AND rv.decision=''ACEPTADA'')) OPTION(RECOMPILE);

  ;WITH priorizados AS(
   SELECT *,MIN(prioridad) OVER(PARTITION BY id_caso,tipo_parte,clave_parte) AS preferida FROM #candidatos
  ), unicos AS(
   SELECT *,ROW_NUMBER() OVER(PARTITION BY id_caso,tipo_parte,clave_parte,id_direccion
    ORDER BY id_contacto_reportado,id_entidad_correo,id_revision) AS n
   FROM priorizados WHERE prioridad=preferida
  )
  SELECT * INTO #seleccionados FROM unicos WHERE n=1;

  IF @simular=0
  BEGIN
   UPDATE e SET activo=0,actualizado_utc=@ahora FROM notif.esperada e JOIN #ambito a ON a.id_caso=e.id_caso
   WHERE e.activo=1 AND NOT EXISTS(SELECT 1 FROM #deseadas t
    WHERE t.id_caso=e.id_caso AND t.tipo_parte=e.tipo_parte AND t.clave_parte=e.clave_parte);
   INSERT notif.esperada(id_caso,tipo_parte,id_entidad,id_parte_sin_entidad,id_fila_canopus_base,motivo_revision,id_carga_terceros)
   SELECT t.id_caso,t.tipo_parte,t.id_entidad,t.id_parte_sin_entidad,t.id_fila_canopus_base,t.motivo_revision,@corte FROM #deseadas t
   WHERE NOT EXISTS(SELECT 1 FROM notif.esperada e WHERE e.id_caso=t.id_caso AND e.tipo_parte=t.tipo_parte AND e.clave_parte=t.clave_parte);
   UPDATE e SET activo=1,motivo_revision=t.motivo_revision,id_fila_canopus_base=t.id_fila_canopus_base,
    id_carga_terceros=@corte,version_regla=1,actualizado_utc=@ahora
   FROM notif.esperada e JOIN #deseadas t ON t.id_caso=e.id_caso AND t.tipo_parte=e.tipo_parte AND t.clave_parte=e.clave_parte
   WHERE e.activo=0 OR ISNULL(e.motivo_revision,'''')<>ISNULL(t.motivo_revision,'''')
    OR ISNULL(e.id_carga_terceros,0)<>ISNULL(@corte,0) OR e.version_regla<>1
    OR ISNULL(e.id_fila_canopus_base,0)<>ISNULL(t.id_fila_canopus_base,0);
   SELECT e.id_esperada,s.id_direccion,s.origen,s.id_contacto_reportado,s.id_entidad_correo,s.id_revision
   INTO #correos FROM #seleccionados s JOIN notif.esperada e
    ON e.id_caso=s.id_caso AND e.tipo_parte=s.tipo_parte AND e.clave_parte=s.clave_parte AND e.activo=1;
   UPDATE r SET activo=0,actualizado_utc=@ahora FROM notif.esperada_correo r
   JOIN notif.esperada e ON e.id_esperada=r.id_esperada JOIN #ambito a ON a.id_caso=e.id_caso
   WHERE r.activo=1 AND NOT EXISTS(SELECT 1 FROM #correos s WHERE s.id_esperada=r.id_esperada AND s.id_direccion=r.id_direccion);
   INSERT notif.esperada_correo(id_esperada,id_direccion,origen,id_contacto_reportado,id_entidad_correo,id_carga_terceros,id_revision)
   SELECT s.id_esperada,s.id_direccion,s.origen,s.id_contacto_reportado,s.id_entidad_correo,
    CASE WHEN s.id_entidad_correo IS NOT NULL THEN @corte END,s.id_revision
   FROM #correos s WHERE NOT EXISTS(SELECT 1 FROM notif.esperada_correo r
    WHERE r.id_esperada=s.id_esperada AND r.id_direccion=s.id_direccion);
   UPDATE r SET activo=1,origen=s.origen,id_contacto_reportado=s.id_contacto_reportado,
    id_entidad_correo=s.id_entidad_correo,id_carga_terceros=CASE WHEN s.id_entidad_correo IS NOT NULL THEN @corte END,
    id_revision=s.id_revision,actualizado_utc=@ahora
   FROM notif.esperada_correo r JOIN #correos s ON s.id_esperada=r.id_esperada AND s.id_direccion=r.id_direccion
   WHERE r.activo=0 OR r.origen<>s.origen OR ISNULL(r.id_contacto_reportado,0)<>ISNULL(s.id_contacto_reportado,0)
    OR ISNULL(r.id_entidad_correo,0)<>ISNULL(s.id_entidad_correo,0) OR ISNULL(r.id_revision,0)<>ISNULL(s.id_revision,0)
    OR ISNULL(r.id_carga_terceros,0)<>ISNULL(CASE WHEN s.id_entidad_correo IS NOT NULL THEN @corte END,0);
  END;
  IF @externa=0 COMMIT TRANSACTION;
  SELECT @simular AS simulacion,@corte AS id_carga_terceros,
   (SELECT COUNT_BIG(*) FROM #deseadas) AS obligaciones,
   (SELECT COUNT_BIG(*) FROM #seleccionados) AS contactos,
   (SELECT COUNT_BIG(*) FROM #deseadas WHERE motivo_revision IS NOT NULL) AS obligaciones_revision,
   (SELECT COUNT_BIG(*) FROM #deseadas t WHERE NOT EXISTS(SELECT 1 FROM #seleccionados s
    WHERE s.id_caso=t.id_caso AND s.tipo_parte=t.tipo_parte AND s.clave_parte=t.clave_parte)) AS sin_correo,
   (SELECT COUNT(DISTINCT id_caso) FROM #partes WHERE independiente=1) AS casos_independientes_excluidos;
 END TRY
 BEGIN CATCH
  IF XACT_STATE()=-1 OR (@externa=0 AND XACT_STATE()<>0) ROLLBACK TRANSACTION;
  ELSE IF XACT_STATE()=1 ROLLBACK TRANSACTION notif_actualizar;
  THROW;
 END CATCH;
END;';

 EXEC sys.sp_executesql N'CREATE OR ALTER VIEW rep.vw_notificaciones_esperadas AS
SELECT e.id_esperada,e.id_caso,c.sala,c.fecha_audiencia,c.reparto_paciente,
 c.identificacion_paciente AS cedula,e.tipo_parte,e.id_entidad,n.nombre AS entidad,
 e.activo,e.motivo_revision,e.id_carga_terceros,e.version_regla,e.actualizado_utc,
 x.correos AS correos_candidatos,
 CASE WHEN e.activo=0 THEN ''INACTIVA''
  WHEN e.motivo_revision IS NOT NULL THEN ''REVISION''
  WHEN e.tipo_parte<>''paciente'' AND e.id_entidad IS NULL THEN ''SIN_ENTIDAD''
  WHEN x.correos=0 THEN ''SIN_CORREO'' ELSE ''LISTA_PARA_CRUCE'' END AS estado_preparacion
FROM notif.esperada e JOIN core.caso c ON c.id_caso=e.id_caso
LEFT JOIN core.entidad n ON n.id_entidad=e.id_entidad
OUTER APPLY(SELECT COUNT_BIG(*) AS correos FROM notif.esperada_correo r
 WHERE r.id_esperada=e.id_esperada AND r.activo=1)x;';

 EXEC sys.sp_executesql N'CREATE OR ALTER VIEW rep.vw_destinatarios_esperados AS
SELECT e.id_esperada,e.id_caso,e.tipo_parte,e.id_entidad,r.id_direccion,d.direccion AS correo,
 r.origen,r.id_contacto_reportado,r.id_entidad_correo,r.id_carga_terceros,r.id_revision,
 CONVERT(bit,CASE WHEN r.origen=''JNC'' AND r.id_revision IS NULL THEN 1 ELSE 0 END) AS referencia_jnc_sin_validacion_historica
FROM notif.esperada e JOIN notif.esperada_correo r ON r.id_esperada=e.id_esperada AND r.activo=1
JOIN mail.direccion d ON d.id_direccion=r.id_direccion AND d.tipo=''SMTP'' WHERE e.activo=1;';

 EXEC sys.sp_executesql N'CREATE OR ALTER VIEW rep.vw_cobertura_notificaciones AS
WITH filas AS(
 SELECT f.id_fila,f.id_caso FROM ing.archivo a
 JOIN ing.carga ca ON ca.id_carga=a.id_carga_vigente AND ca.estado=''PUBLICADA''
 JOIN ing.fila_origen f ON f.id_carga=ca.id_carga
), partes AS(
 SELECT f.id_caso,p.tipo_parte,
  MAX(CASE WHEN LTRIM(RTRIM(e.nombre)) COLLATE Latin1_General_100_CI_AI=N''INDEPENDIENTE'' THEN 1 ELSE 0 END) AS independiente,
  MAX(CASE WHEN (p.mascara_no_aplica&1)=1 THEN 1 ELSE 0 END) AS no_aplica,
  COUNT(p.id_caso_parte) AS partes,
  MAX(CASE WHEN cp.id_entidad IS NOT NULL AND
   LTRIM(RTRIM(e.nombre)) COLLATE Latin1_General_100_CI_AI<>N''INDEPENDIENTE'' THEN 1 ELSE 0 END) AS empresa_consolidado
 FROM filas f JOIN ing.parte_fila p ON p.id_fila=f.id_fila
 LEFT JOIN core.caso_parte cp ON cp.id_caso_parte=p.id_caso_parte
 LEFT JOIN core.entidad e ON e.id_entidad=cp.id_entidad GROUP BY f.id_caso,p.tipo_parte
), canopus AS(
 SELECT cf.cedula,
  MAX(CASE WHEN LTRIM(RTRIM(cf.empleador_reportado)) COLLATE Latin1_General_100_CI_AI=N''INDEPENDIENTE'' THEN 1 ELSE 0 END) AS independiente,
  MAX(CASE WHEN NULLIF(LTRIM(RTRIM(cf.empleador_reportado)),N'''') IS NOT NULL AND
   LTRIM(RTRIM(cf.empleador_reportado)) COLLATE Latin1_General_100_CI_AI NOT IN(N''INDEPENDIENTE'',N''NO APLICA'',N''N/A'',N''NULL'') THEN 1 ELSE 0 END) AS empresa
 FROM ing.canopus_fila cf JOIN ing.canopus_carga cc ON cc.id_carga_canopus=cf.id_carga_canopus
 WHERE cc.vigente=1 AND cc.estado=''PUBLICADA'' GROUP BY cf.cedula
), generadas AS(
 SELECT id_caso,tipo_parte,COUNT_BIG(*) AS obligaciones,
  MAX(CASE WHEN motivo_revision IS NOT NULL THEN 1 ELSE 0 END) AS revision
 FROM notif.esperada WHERE activo=1 GROUP BY id_caso,tipo_parte
)
SELECT c.id_caso,c.identificacion_paciente AS cedula,r.tipo_parte,
 COALESCE(g.obligaciones,0) AS obligaciones,
 CASE WHEN g.obligaciones>0 THEN CASE WHEN g.revision=1 THEN ''REVISION'' ELSE ''APLICA'' END
  WHEN r.tipo_parte=''ultimoempleador'' AND p.independiente=1 THEN ''NO_APLICA_INDEPENDIENTE''
  WHEN p.no_aplica=1 THEN ''NO_APLICA_DECLARADO''
  WHEN r.tipo_parte=''ultimoempleador'' AND ca.independiente=1 AND ca.empresa=0
   AND COALESCE(p.empresa_consolidado,0)=0 THEN ''NO_APLICA_INDEPENDIENTE''
  WHEN p.partes>0 OR (r.tipo_parte=''ultimoempleador'' AND ca.empresa=1) THEN ''SIN_GENERAR''
  ELSE ''REVISION_APLICABILIDAD'' END AS estado_aplicabilidad
FROM (SELECT DISTINCT id_caso FROM filas) f JOIN core.caso c ON c.id_caso=f.id_caso
CROSS JOIN(VALUES(''paciente''),(''arl''),(''afp''),(''eps''),(''aseguradora''),(''ultimoempleador''))r(tipo_parte)
LEFT JOIN partes p ON p.id_caso=c.id_caso AND p.tipo_parte=r.tipo_parte
LEFT JOIN canopus ca ON ca.cedula=c.identificacion_paciente
LEFT JOIN generadas g ON g.id_caso=c.id_caso AND g.tipo_parte=r.tipo_parte;';

 EXEC sys.sp_executesql N'IF DATABASE_PRINCIPAL_ID(N''rol_carga_terceros'') IS NOT NULL
BEGIN
 GRANT EXECUTE ON OBJECT::notif.actualizar_esperadas TO rol_carga_terceros;
 GRANT SELECT ON OBJECT::rep.vw_notificaciones_esperadas TO rol_carga_terceros;
 GRANT SELECT ON OBJECT::rep.vw_destinatarios_esperados TO rol_carga_terceros;
 GRANT SELECT ON OBJECT::rep.vw_cobertura_notificaciones TO rol_carga_terceros;
END;';

 COMMIT TRANSACTION;
END TRY
BEGIN CATCH
 IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
 THROW;
END CATCH;
