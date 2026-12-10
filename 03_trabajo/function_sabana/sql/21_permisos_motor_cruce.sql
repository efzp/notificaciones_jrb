-- Permisos SQL para el motor de la Function existente. No cambia IAM ni crea tablas.
SET NOCOUNT ON;
SET XACT_ABORT ON;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 52100,N'Base incorrecta.',1;
IF OBJECT_ID(N'notif.resultado_cruce_notificacion',N'U') IS NULL THROW 52101,N'Falta DDL20.',1;
IF DATABASE_PRINCIPAL_ID(N'func-jrb-sabana-dev') IS NULL THROW 52102,N'Falta usuario de la identidad de sistema.',1;
BEGIN TRANSACTION;
IF DATABASE_PRINCIPAL_ID(N'rol_cruce_notificaciones') IS NULL CREATE ROLE rol_cruce_notificaciones AUTHORIZATION dbo;
GRANT SELECT ON OBJECT::notif.esperada TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::core.caso TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::rep.vw_notificaciones_esperadas TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::rep.vw_destinatarios_esperados TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::rep.vw_eventos_recibos_pst TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::mail.mensaje TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::mail.mensaje_origen TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::mail.direccion TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::mail.destinatario TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::mail.referencia_mensaje TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::mail.cuerpo_mensaje TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::ing.pst_contenido TO rol_cruce_notificaciones;
GRANT SELECT ON OBJECT::ing.pst_carga TO rol_cruce_notificaciones;
GRANT SELECT,INSERT,UPDATE ON OBJECT::notif.resultado_cruce_notificacion TO rol_cruce_notificaciones;
IF NOT EXISTS(SELECT 1 FROM sys.database_role_members m WHERE m.role_principal_id=DATABASE_PRINCIPAL_ID(N'rol_cruce_notificaciones')
 AND m.member_principal_id=DATABASE_PRINCIPAL_ID(N'func-jrb-sabana-dev'))
 ALTER ROLE rol_cruce_notificaciones ADD MEMBER [func-jrb-sabana-dev];
COMMIT TRANSACTION;
