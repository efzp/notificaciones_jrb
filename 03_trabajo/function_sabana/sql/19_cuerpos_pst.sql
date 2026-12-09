-- Indice solamente: cuerpos y adjuntos no se almacenan en SQL.
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 51400,'BASE_INCORRECTA',1;
IF OBJECT_ID(N'mail.cuerpo_mensaje',N'U') IS NULL
BEGIN
 CREATE TABLE mail.cuerpo_mensaje(
  id_mensaje int NOT NULL CONSTRAINT PK_cuerpo_mensaje PRIMARY KEY,
  version varchar(32) NOT NULL,
  estado varchar(24) NOT NULL,
  formato varchar(8) NULL,
  contenedor varchar(63) NULL,
  blob nvarchar(512) NULL,
  blob_etag varchar(128) NULL,
  sha256_texto binary(32) NULL,
  sha256_blob binary(32) NULL,
  caracteres int NULL,
  bytes_utf8 int NULL,
  bytes_originales int NULL,
  bytes_gzip int NULL,
  actualizado_utc datetime2(7) NOT NULL CONSTRAINT DF_cuerpo_actualizado DEFAULT SYSUTCDATETIME(),
  CONSTRAINT FK_cuerpo_mensaje FOREIGN KEY(id_mensaje) REFERENCES mail.mensaje(id_mensaje),
  CONSTRAINT CK_cuerpo_estado CHECK(estado IN('GUARDADO','SIN_CUERPO','ERROR_LECTURA','LIMITE_EXCEDIDO')),
  CONSTRAINT CK_cuerpo_referencia CHECK(
   (estado='GUARDADO' AND formato IS NOT NULL AND contenedor IS NOT NULL AND blob IS NOT NULL
    AND blob_etag IS NOT NULL AND sha256_texto IS NOT NULL AND sha256_blob IS NOT NULL
    AND caracteres>0 AND bytes_utf8>0 AND bytes_originales>0 AND bytes_gzip>0)
   OR (estado<>'GUARDADO' AND blob IS NULL AND contenedor IS NULL))
 );
END;
GRANT SELECT,INSERT,UPDATE ON OBJECT::mail.cuerpo_mensaje TO rol_carga_pst;
COMMIT TRANSACTION;
