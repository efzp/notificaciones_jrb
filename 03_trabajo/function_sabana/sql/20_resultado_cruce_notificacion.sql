/* Ejecutar exclusivamente en JRB. Persistencia de resultados, no ejecuta cruces.
   notif.esperada sigue siendo el universo de obligaciones.
   Un resultado vigente por esperada; versiones anteriores permanecen inactivas.
   Los cuerpos PST permanecen en Blob; JSON solo contiene explicaciones e IDs.
   Sin cascadas, sin copias de esperadas y sin inferir entrega certificada. */
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET NUMERIC_ROUNDABORT OFF;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 52000,N'Base incorrecta.',1;
IF OBJECT_ID(N'notif.esperada',N'U') IS NULL OR OBJECT_ID(N'mail.mensaje',N'U') IS NULL
 OR OBJECT_ID(N'mail.reporte_destinatario',N'U') IS NULL
 THROW 52001,N'Faltan las tablas de esperadas o de evidencia PST.',1;

BEGIN TRANSACTION;
IF OBJECT_ID(N'notif.resultado_cruce_notificacion') IS NOT NULL
 AND OBJECT_ID(N'notif.resultado_cruce_notificacion',N'U') IS NULL
 THROW 52002,N'El nombre de resultado ya pertenece a otro objeto.',1;

IF OBJECT_ID(N'notif.resultado_cruce_notificacion',N'U') IS NULL
BEGIN
 CREATE TABLE notif.resultado_cruce_notificacion(
  id_resultado_cruce bigint IDENTITY(1,1) NOT NULL
   CONSTRAINT PK_notif_resultado_cruce PRIMARY KEY,
  id_esperada bigint NOT NULL,
  id_ejecucion uniqueidentifier NOT NULL,
  estado_revision_notificacion varchar(40) NOT NULL,
  canal varchar(24) NOT NULL,
  descripcion_revision nvarchar(2000) NULL,
  metodo_validacion varchar(24) NOT NULL,
  version_regla_cruce varchar(64) NOT NULL,
  version_indice_evidencia varchar(32) NULL,
  huella_esperada binary(32) NULL,
  huella_evidencia binary(32) NULL,
  -- NULL: no evaluado; 0: no localizado; 1: evidencia localizada/reportada.
  envio_localizado bit NULL,
  entrega_reportada bit NULL,
  lectura_reportada bit NULL,
  devolucion_reportada bit NULL,
  no_lectura_reportada bit NULL,
  evidencia_contradictoria bit NOT NULL CONSTRAINT DF_notif_cruce_contradiccion DEFAULT(0),
  coincide_documento bit NULL,
  coincide_asunto bit NULL,
  coincide_evento bit NULL,
  coincide_correo bit NULL,
  id_mensaje_envio int NULL,
  id_mensaje_entrega int NULL,
  id_mensaje_lectura int NULL,
  id_reporte_entrega int NULL,
  id_reporte_lectura int NULL,
  id_direccion_esperada int NULL,
  id_direccion_destino int NULL,
  fecha_audiencia date NULL,
  fecha_envio_utc datetime2(3) NULL,
  fecha_entrega_utc datetime2(3) NULL,
  fecha_lectura_utc datetime2(3) NULL,
  referencia_plataforma nvarchar(1024) NULL,
  radicado_plataforma nvarchar(128) NULL,
  -- Solo IDs/referencias/explicacion breve. Nunca copiar texto completo del correo.
  detalle_revision_json nvarchar(4000) NULL,
  fecha_revision_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_cruce_revision DEFAULT SYSUTCDATETIME(),
  activo bit NOT NULL CONSTRAINT DF_notif_cruce_activo DEFAULT(1),
  creado_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_cruce_creado DEFAULT SYSUTCDATETIME(),
  actualizado_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_cruce_actualizado DEFAULT SYSUTCDATETIME(),
  CONSTRAINT FK_notif_cruce_esperada FOREIGN KEY(id_esperada) REFERENCES notif.esperada(id_esperada),
  CONSTRAINT FK_notif_cruce_envio FOREIGN KEY(id_mensaje_envio) REFERENCES mail.mensaje(id_mensaje),
  CONSTRAINT FK_notif_cruce_mensaje_entrega FOREIGN KEY(id_mensaje_entrega) REFERENCES mail.mensaje(id_mensaje),
  CONSTRAINT FK_notif_cruce_mensaje_lectura FOREIGN KEY(id_mensaje_lectura) REFERENCES mail.mensaje(id_mensaje),
  CONSTRAINT FK_notif_cruce_entrega FOREIGN KEY(id_reporte_entrega) REFERENCES mail.reporte_destinatario(id_reporte),
  CONSTRAINT FK_notif_cruce_lectura FOREIGN KEY(id_reporte_lectura) REFERENCES mail.reporte_destinatario(id_reporte),
  CONSTRAINT FK_notif_cruce_correo_esperado FOREIGN KEY(id_direccion_esperada) REFERENCES mail.direccion(id_direccion),
  CONSTRAINT FK_notif_cruce_correo_destino FOREIGN KEY(id_direccion_destino) REFERENCES mail.direccion(id_direccion),
  CONSTRAINT CK_notif_cruce_estado CHECK(estado_revision_notificacion IN(
   'ENVIO_LOCALIZADO','ENTREGA_REPORTADA','LECTURA_REPORTADA','SIN_EVIDENCIA_LOCALIZADA',
   'COINCIDENCIA_AMBIGUA','REQUIERE_VALIDACION_PLATAFORMA')),
  CONSTRAINT CK_notif_cruce_canal CHECK(canal IN('CORREO','PLATAFORMA_PROPIA')),
  CONSTRAINT CK_notif_cruce_metodo CHECK(metodo_validacion IN('REGLAS','IA_CONTROLADA','REVISION_MANUAL')),
  CONSTRAINT CK_notif_cruce_version CHECK(LEN(LTRIM(RTRIM(version_regla_cruce)))>0),
  CONSTRAINT CK_notif_cruce_json CHECK(detalle_revision_json IS NULL OR ISJSON(detalle_revision_json)=1),
  CONSTRAINT CK_notif_cruce_plataforma CHECK(
   (canal='PLATAFORMA_PROPIA' AND estado_revision_notificacion='REQUIERE_VALIDACION_PLATAFORMA'
    AND id_mensaje_envio IS NULL AND id_mensaje_entrega IS NULL AND id_mensaje_lectura IS NULL
    AND id_reporte_entrega IS NULL AND id_reporte_lectura IS NULL
    AND COALESCE(envio_localizado,0)=0 AND COALESCE(entrega_reportada,0)=0 AND COALESCE(lectura_reportada,0)=0)
   OR (canal='CORREO' AND estado_revision_notificacion<>'REQUIERE_VALIDACION_PLATAFORMA')),
  CONSTRAINT CK_notif_cruce_indicadores CHECK(
   (envio_localizado IS NULL OR envio_localizado=0 OR id_mensaje_envio IS NOT NULL)
   AND (entrega_reportada IS NULL OR entrega_reportada=0 OR id_reporte_entrega IS NOT NULL OR id_mensaje_entrega IS NOT NULL)
   AND (lectura_reportada IS NULL OR lectura_reportada=0 OR id_reporte_lectura IS NOT NULL OR id_mensaje_lectura IS NOT NULL)),
  CONSTRAINT CK_notif_cruce_soporte_estado CHECK(
   (estado_revision_notificacion<>'ENVIO_LOCALIZADO' OR COALESCE(envio_localizado,0)=1)
   AND (estado_revision_notificacion<>'ENTREGA_REPORTADA' OR COALESCE(entrega_reportada,0)=1)
   AND (estado_revision_notificacion<>'LECTURA_REPORTADA' OR COALESCE(lectura_reportada,0)=1)
   AND (estado_revision_notificacion<>'SIN_EVIDENCIA_LOCALIZADA' OR
    (id_mensaje_envio IS NULL AND id_mensaje_entrega IS NULL AND id_mensaje_lectura IS NULL
     AND id_reporte_entrega IS NULL AND id_reporte_lectura IS NULL
     AND COALESCE(envio_localizado,0)=0 AND COALESCE(entrega_reportada,0)=0 AND COALESCE(lectura_reportada,0)=0)))
 );
END;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID(N'notif.resultado_cruce_notificacion')
 AND name=N'UX_notif_cruce_vigente')
 CREATE UNIQUE INDEX UX_notif_cruce_vigente ON notif.resultado_cruce_notificacion(id_esperada) WHERE activo=1;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID(N'notif.resultado_cruce_notificacion')
 AND name=N'IX_notif_cruce_historia')
 CREATE INDEX IX_notif_cruce_historia ON notif.resultado_cruce_notificacion(id_esperada,fecha_revision_utc DESC)
 INCLUDE(estado_revision_notificacion,activo,version_regla_cruce);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID(N'notif.resultado_cruce_notificacion')
 AND name=N'IX_notif_cruce_ejecucion')
 CREATE INDEX IX_notif_cruce_ejecucion ON notif.resultado_cruce_notificacion(id_ejecucion)
 INCLUDE(id_esperada,estado_revision_notificacion,activo);
COMMIT TRANSACTION;
