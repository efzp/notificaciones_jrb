"""Construir instalador de un solo lote para el editor de Azure SQL."""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build():
    source = ROOT / 'sql/16_notificaciones_esperadas.sql'
    destination = ROOT / 'sql/16_instalar_notificaciones_esperadas.sql'
    content = source.read_text(encoding='utf-8')
    batches = [b.strip() for b in re.split(r'(?im)^GO\s*$', content) if b.strip()]
    header = """/* Instalador completo, un solo lote, sin GO.
   Ejecutar en sqldb-jrb-sabana-dev como administrador de la base.
   Fuente: 16_notificaciones_esperadas.sql; SHA256: SOURCE_HASH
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
"""
    result = header.replace('SOURCE_HASH', hashlib.sha256(content.encode()).hexdigest())
    for batch in batches:
        result += "\n EXEC sys.sp_executesql N'" + batch.replace("'", "''") + "';\n"
    result += """
 COMMIT TRANSACTION;
END TRY
BEGIN CATCH
 IF XACT_STATE()<>0 ROLLBACK TRANSACTION;
 THROW;
END CATCH;
"""
    destination.write_text(result, encoding='utf-8', newline='\n')
    return destination


if __name__ == '__main__':
    print(build())
