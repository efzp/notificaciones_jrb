"""Generar y completar avisos en una transaccion; salida solo con conteos."""
import logging

from sabana.database import SESSION_OPTIONS
from terceros.database import connect
from . import control
from .domain import enabled, execution

COUNTS = {"obligaciones", "contactos", "obligaciones_revision", "sin_correo", "casos_independientes_excluidos"}


def generate(reservation):
    _, _, load = execution(reservation)
    connection = connect("JRB", write=True)
    try:
        cursor = connection.cursor()
        cursor.execute(SESSION_OPTIONS + " SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION;")
        # Adquirir antes de leer el token: una ejecucion vieja no publica despues de una nueva.
        locked = cursor.execute("DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource=N'notif:actualizar',"
            "@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000; SELECT @r;").fetchone()[0]
        if locked < 0:
            raise RuntimeError("NOTIF_GENERADOR_OCUPADO")
        control.assert_reserved(cursor, reservation)
        cursor.execute("EXEC notif.actualizar_esperadas @id_carga_canopus=?,@simular=0;", load)
        row = cursor.fetchone()
        result = dict(zip([c[0] for c in cursor.description], row)) if row else {}
        while cursor.nextset():pass
        if (result.get("simulacion") not in {False, 0} or
                not COUNTS.issubset(result) or any(type(result[k]) is not int or result[k] < 0 for k in COUNTS)):
            raise RuntimeError("NOTIF_RESULTADO_INVALIDO")
        cut = result.get("id_carga_terceros")
        if cut is not None and (type(cut) is not int or cut <= 0):
            raise RuntimeError("NOTIF_RESULTADO_INVALIDO")
        safe = {k: result[k] for k in COUNTS}
        safe["id_carga_terceros"] = cut
        control.complete(cursor, reservation, safe)
        cursor.execute("COMMIT TRANSACTION;")
        return dict(estado="COMPLETADA", solicitudes=reservation["solicitudes"],
                    completa=reservation["completa"], id_carga_canopus=load, **safe)
    except Exception:
        try:connection.cursor().execute("IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;")
        except Exception:pass
        raise
    finally:
        connection.close()


def process(_):
    if not enabled():
        return {"estado": "DESHABILITADA"}
    reservation = control.claim()
    if reservation["estado"] != "RESERVADA":
        return reservation
    try:
        return generate(reservation)
    except Exception as error:
        logging.error("Esperadas generar fallo tipo=%s", type(error).__name__)
        try:control.fail(reservation)
        except Exception as marking:
            logging.error("Esperadas registrar fallo tipo=%s", type(marking).__name__)
        return {"estado": "ESPERANDO", "espera_segundos": 60, "codigo": "NOTIF_GENERACION_FALLIDA"}
