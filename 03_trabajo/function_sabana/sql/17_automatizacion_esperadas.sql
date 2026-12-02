/* Ejecutar DESPUES del instalador 16, en sqldb-jrb-sabana-dev.
   Avisos atomicos con la publicacion. No ejecuta la generacion. Sin GO. */
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 51920,N'Base incorrecta.',1;
IF OBJECT_ID(N'notif.actualizar_esperadas',N'P') IS NULL
 THROW 51921,N'Instalar primero el script 16.',1;
IF OBJECT_ID(N'ing.terceros_actualizacion',N'U') IS NULL
 THROW 51923,N'Falta el control de terceros del script 12.',1;
BEGIN TRY
 BEGIN TRANSACTION;
 DECLARE @r int;
 EXEC @r=sys.sp_getapplock @Resource=N'notif:migracion',@LockMode='Exclusive',
  @LockOwner='Transaction',@LockTimeout=10000;
 IF @r<0 THROW 51922,N'Otra migracion esta en ejecucion.',1;
 IF OBJECT_ID(N'notif.actualizacion',N'U') IS NULL
 BEGIN
  CREATE TABLE notif.actualizacion(
   id_actualizacion bigint IDENTITY NOT NULL CONSTRAINT PK_notif_actualizacion PRIMARY KEY,
   fuente varchar(12) NOT NULL,
   id_carga_origen bigint NULL,
   estado varchar(12) NOT NULL CONSTRAINT DF_notif_actualizacion_estado DEFAULT('PENDIENTE'),
   intentos smallint NOT NULL CONSTRAINT DF_notif_actualizacion_intentos DEFAULT(0),
   max_intentos smallint NOT NULL CONSTRAINT DF_notif_actualizacion_max DEFAULT(5),
   creado_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_actualizacion_creado DEFAULT SYSUTCDATETIME(),
   disponible_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_actualizacion_disponible DEFAULT SYSUTCDATETIME(),
   actualizado_utc datetime2(3) NOT NULL CONSTRAINT DF_notif_actualizacion_fecha DEFAULT SYSUTCDATETIME(),
   id_ejecucion uniqueidentifier NULL,
   reserva_hasta_utc datetime2(3) NULL,
   finalizado_utc datetime2(3) NULL,
   codigo_ultimo_error varchar(64) NULL,
   completa bit NULL,
   id_carga_canopus_generada int NULL REFERENCES ing.canopus_carga(id_carga_canopus),
   id_carga_terceros_resultado int NULL REFERENCES ing.terceros_carga(id_carga_terceros),
   obligaciones bigint NULL,
   contactos bigint NULL,
   CONSTRAINT CK_notif_actualizacion_fuente CHECK(
    (fuente='MANUAL' AND id_carga_origen IS NULL) OR
    (fuente IN('CONSOLIDADO','CANOPUS','TERCEROS') AND id_carga_origen IS NOT NULL AND id_carga_origen>0)),
   CONSTRAINT CK_notif_actualizacion_estado CHECK(estado IN('PENDIENTE','EN_PROCESO','REINTENTO','COMPLETADA','AGOTADA')),
   CONSTRAINT CK_notif_actualizacion_intentos CHECK(intentos BETWEEN 0 AND max_intentos AND max_intentos BETWEEN 1 AND 20),
   CONSTRAINT CK_notif_actualizacion_reserva CHECK(
    (estado='EN_PROCESO' AND id_ejecucion IS NOT NULL AND reserva_hasta_utc IS NOT NULL) OR
    (estado<>'EN_PROCESO' AND reserva_hasta_utc IS NULL)),
   CONSTRAINT CK_notif_actualizacion_resultado CHECK(estado<>'COMPLETADA' OR
    (finalizado_utc IS NOT NULL AND completa IS NOT NULL AND obligaciones IS NOT NULL AND contactos IS NOT NULL)),
   INDEX IX_notif_actualizacion_trabajo NONCLUSTERED(estado,disponible_utc,id_actualizacion)
    INCLUDE(fuente,id_carga_origen,creado_utc),
   INDEX IX_notif_actualizacion_ejecucion NONCLUSTERED(id_ejecucion,estado)
    INCLUDE(reserva_hasta_utc,intentos,max_intentos)
  );
  -- Una unica reconstruccion inicial para los datos publicados antes de esta migracion.
  INSERT notif.actualizacion(fuente) VALUES('MANUAL');
 END;
 EXEC(N'CREATE OR ALTER TRIGGER ing.tr_archivo_avisar_esperadas ON ing.archivo AFTER INSERT,UPDATE AS
 BEGIN
  SET NOCOUNT ON;
  INSERT notif.actualizacion(fuente,id_carga_origen)
  SELECT ''CONSOLIDADO'',i.id_carga_vigente FROM inserted i
  LEFT JOIN deleted d ON d.id_archivo=i.id_archivo
  WHERE i.id_carga_vigente IS NOT NULL AND
   (d.id_carga_vigente IS NULL OR d.id_carga_vigente<>i.id_carga_vigente);
  -- Retirar una publicacion tambien debe retirar sus obligaciones.
  INSERT notif.actualizacion(fuente,id_carga_origen)
  SELECT ''CONSOLIDADO'',d.id_carga_vigente FROM inserted i JOIN deleted d ON d.id_archivo=i.id_archivo
  WHERE i.id_carga_vigente IS NULL AND d.id_carga_vigente IS NOT NULL;
 END;');
 EXEC(N'CREATE OR ALTER TRIGGER ing.tr_canopus_avisar_esperadas ON ing.canopus_carga AFTER INSERT,UPDATE AS
 BEGIN
  SET NOCOUNT ON;
  INSERT notif.actualizacion(fuente,id_carga_origen)
  SELECT ''CANOPUS'',i.id_carga_canopus FROM inserted i
  LEFT JOIN deleted d ON d.id_carga_canopus=i.id_carga_canopus
  WHERE (i.vigente=1 AND i.estado=''PUBLICADA'' AND
   (d.id_carga_canopus IS NULL OR d.vigente=0 OR d.estado<>''PUBLICADA'')) OR
   (d.vigente=1 AND (i.vigente=0 OR i.estado<>''PUBLICADA''));
 END;');
 EXEC(N'CREATE OR ALTER TRIGGER ing.tr_terceros_avisar_esperadas ON ing.terceros_publicacion AFTER INSERT,UPDATE AS
 BEGIN
  SET NOCOUNT ON;
  INSERT notif.actualizacion(fuente,id_carga_origen)
  SELECT ''TERCEROS'',i.id_carga_terceros FROM inserted i LEFT JOIN deleted d ON d.id=i.id
  WHERE d.id_carga_terceros IS NULL OR i.id_carga_terceros<>d.id_carga_terceros;
 END;');
 IF DATABASE_PRINCIPAL_ID(N'rol_carga_terceros') IS NOT NULL
  GRANT SELECT,UPDATE ON OBJECT::notif.actualizacion TO rol_carga_terceros;
 COMMIT TRANSACTION;
END TRY
BEGIN CATCH
 IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
 THROW;
END CATCH;
