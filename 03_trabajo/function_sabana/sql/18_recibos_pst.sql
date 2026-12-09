/* Enriquecimiento aditivo. Ejecutar los lotes GO en la misma conexion;
   ante cualquier fallo, ROLLBACK de toda la migracion. No reprocesa PST. */
SET XACT_ABORT ON;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 52000,N'Base incorrecta.',1;
BEGIN TRANSACTION;
IF COL_LENGTH('mail.mensaje','solicita_lectura') IS NULL
 ALTER TABLE mail.mensaje ADD solicita_lectura bit NULL,solicita_entrega bit NULL,
 fuente_solicitud_lectura varchar(16) NULL,fuente_solicitud_entrega varchar(16) NULL,
 version_recibos varchar(32) NULL,recibos_actualizado_utc datetime2(7) NULL;
IF COL_LENGTH('mail.reporte_destinatario','evento') IS NULL
 ALTER TABLE mail.reporte_destinatario ADD evento varchar(24) NULL,fuente varchar(32) NULL,
 destinatario_confirmado bit NULL,codigo_razon_mapi int NULL,codigo_diagnostico_mapi int NULL,
 version_extraccion varchar(32) NULL;
GO
CREATE OR ALTER FUNCTION mail.normalizar_correo_recibo(@valor nvarchar(1024))
RETURNS nvarchar(1024) AS
BEGIN
 SET @valor=LTRIM(RTRIM(@valor));
 IF LOWER(LEFT(@valor,7))=N'rfc822;' SET @valor=LTRIM(SUBSTRING(@valor,8,1024));
 IF LEN(@valor)>=2 AND ((LEFT(@valor,1)=N'''' AND RIGHT(@valor,1)=N'''') OR (LEFT(@valor,1)=N'"' AND RIGHT(@valor,1)=N'"'))
  SET @valor=SUBSTRING(@valor,2,LEN(@valor)-2);
 RETURN NULLIF(LOWER(LTRIM(RTRIM(@valor))),N'');
END;
GO
CREATE OR ALTER VIEW rep.vw_eventos_recibos_pst AS
WITH activos AS (
 SELECT DISTINCT o.id_mensaje FROM mail.mensaje_origen o
 JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga
 JOIN ing.pst_carga c ON c.id_carga=o.id_carga AND c.estado='COMPLETA'
), referencias AS (
 SELECT DISTINCT r.id_mensaje AS id_aviso,m.id_mensaje AS id_original,
 CASE r.tipo WHEN 2 THEN 1 WHEN 1 THEN 2 ELSE 3 END AS prioridad
 FROM mail.referencia_mensaje r JOIN activos a ON a.id_mensaje=r.id_mensaje
 JOIN mail.mensaje m ON m.hash_message_id=r.hash_valor AND m.message_id=r.valor_texto
 JOIN activos b ON b.id_mensaje=m.id_mensaje
 WHERE r.tipo IN(1,2,3) AND m.clase_mapi LIKE 'IPM.Note%' AND r.id_mensaje<>m.id_mensaje
 UNION
 SELECT r.id_mensaje,t.id_mensaje,4 FROM mail.referencia_mensaje r
 JOIN activos a ON a.id_mensaje=r.id_mensaje
 JOIN mail.referencia_mensaje t ON t.tipo=4 AND t.hash_valor=r.hash_valor AND t.valor_binario=r.valor_binario
 JOIN activos b ON b.id_mensaje=t.id_mensaje JOIN mail.mensaje m ON m.id_mensaje=t.id_mensaje
 WHERE r.tipo=4 AND r.id_mensaje<>t.id_mensaje AND m.clase_mapi LIKE 'IPM.Note%'
), prioridades AS (
 SELECT *,MIN(prioridad) OVER(PARTITION BY id_aviso) AS preferida FROM referencias
), vinculos AS (
 SELECT id_aviso,COUNT(DISTINCT id_original) AS candidatos,MIN(id_original) AS id_original
 FROM prioridades WHERE prioridad=preferida GROUP BY id_aviso
)
SELECT r.id_reporte,r.id_mensaje AS id_aviso,
 CASE WHEN v.candidatos=1 THEN v.id_original END AS id_mensaje_original,
 COALESCE(v.candidatos,0) AS mensajes_candidatos,
 CASE WHEN v.candidatos>1 THEN 'AMBIGUA' WHEN v.candidatos=1 THEN 'VINCULADA' ELSE 'SIN_REFERENCIA' END AS estado_vinculo,
 r.tipo,r.evento,r.fuente,r.destinatario_original,r.destinatario_final,
 mail.normalizar_correo_recibo(COALESCE(r.destinatario_final,r.destinatario_original)) AS correo_afectado,
 r.accion,r.estado,r.disposicion,r.diagnostico,r.fecha_reporte_utc,r.destinatario_confirmado,
 CASE WHEN v.candidatos=1 AND r.destinatario_confirmado=1 AND EXISTS(
  SELECT 1 FROM mail.destinatario d LEFT JOIN mail.direccion x ON x.id_direccion=d.id_direccion
  LEFT JOIN mail.direccion s ON s.id_direccion=d.id_smtp_resuelto
  WHERE d.id_mensaje=v.id_original AND d.tipo IN(1,2,3)
   AND mail.normalizar_correo_recibo(COALESCE(s.direccion,CASE WHEN x.tipo='SMTP' THEN x.direccion END))
    =mail.normalizar_correo_recibo(COALESCE(r.destinatario_final,r.destinatario_original))) THEN CONVERT(bit,1)
  ELSE CONVERT(bit,0) END AS coincide_destinatario
FROM mail.reporte_destinatario r JOIN activos a ON a.id_mensaje=r.id_mensaje
JOIN mail.mensaje aviso ON aviso.id_mensaje=r.id_mensaje AND aviso.clase_mapi LIKE 'REPORT.%'
LEFT JOIN vinculos v ON v.id_aviso=r.id_mensaje
WHERE r.version_extraccion=aviso.version_recibos;
GO
CREATE OR ALTER VIEW rep.vw_estado_recibos_pst AS
WITH destinatarios AS (
 SELECT DISTINCT m.id_mensaje,m.solicita_lectura,m.solicita_entrega,m.version_recibos,d.tipo AS tipo_destinatario,
 mail.normalizar_correo_recibo(COALESCE(s.direccion,CASE WHEN x.tipo='SMTP' THEN x.direccion END)) AS correo_destinatario
 FROM mail.mensaje m JOIN mail.destinatario d ON d.id_mensaje=m.id_mensaje AND d.tipo IN(1,2,3)
 LEFT JOIN mail.direccion x ON x.id_direccion=d.id_direccion LEFT JOIN mail.direccion s ON s.id_direccion=d.id_smtp_resuelto
 WHERE m.clase_mapi LIKE 'IPM.Note%' AND EXISTS(SELECT 1 FROM mail.mensaje_origen o
 JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga JOIN ing.pst_carga c ON c.id_carga=o.id_carga AND c.estado='COMPLETA' WHERE o.id_mensaje=m.id_mensaje)
), estados AS (
 SELECT d.*,COALESCE(e.entrega,0) AS entrega_reportada,COALESCE(e.lectura,0) AS lectura_reportada,
 COALESCE(e.devolucion,0) AS devolucion_reportada,COALESCE(e.no_lectura,0) AS no_lectura_reportada
 FROM destinatarios d OUTER APPLY(SELECT
 MAX(CASE WHEN e.evento='ENTREGA' THEN 1 ELSE 0 END) AS entrega,
 MAX(CASE WHEN e.evento='LECTURA' THEN 1 ELSE 0 END) AS lectura,
 MAX(CASE WHEN e.evento='DEVOLUCION' THEN 1 ELSE 0 END) AS devolucion,
 MAX(CASE WHEN e.evento='NO_LECTURA' THEN 1 ELSE 0 END) AS no_lectura
 FROM rep.vw_eventos_recibos_pst e WHERE e.id_mensaje_original=d.id_mensaje
 AND e.coincide_destinatario=1 AND e.correo_afectado=d.correo_destinatario)e
 WHERE d.correo_destinatario IS NOT NULL
)
SELECT *,CASE WHEN entrega_reportada=1 AND devolucion_reportada=1 THEN 'EVIDENCIA_CONTRADICTORIA'
 WHEN entrega_reportada=1 THEN 'ENTREGA_REPORTADA' WHEN devolucion_reportada=1 THEN 'DEVOLUCION_REPORTADA'
 WHEN solicita_entrega=1 THEN 'SOLICITADA_SIN_CONFIRMACION' WHEN solicita_entrega=0 THEN 'NO_SOLICITADA_SIN_REPORTE'
 ELSE 'SOLICITUD_DESCONOCIDA' END AS estado_entrega,
 CASE WHEN lectura_reportada=1 AND no_lectura_reportada=1 THEN 'EVIDENCIA_CONTRADICTORIA'
 WHEN lectura_reportada=1 THEN 'LECTURA_REPORTADA' WHEN no_lectura_reportada=1 THEN 'NO_LECTURA_REPORTADA'
 WHEN solicita_lectura=1 THEN 'SOLICITADA_SIN_CONFIRMACION' WHEN solicita_lectura=0 THEN 'NO_SOLICITADA_SIN_REPORTE'
 ELSE 'SOLICITUD_DESCONOCIDA' END AS estado_lectura
FROM estados;
GO
GRANT UPDATE(solicita_lectura,solicita_entrega,fuente_solicitud_lectura,fuente_solicitud_entrega,version_recibos,recibos_actualizado_utc)
 ON OBJECT::mail.mensaje TO rol_carga_pst;
GRANT UPDATE ON OBJECT::mail.reporte_destinatario TO rol_carga_pst;
GRANT SELECT ON OBJECT::rep.vw_eventos_recibos_pst TO rol_carga_pst;
GRANT SELECT ON OBJECT::rep.vw_estado_recibos_pst TO rol_carga_pst;
COMMIT TRANSACTION;
