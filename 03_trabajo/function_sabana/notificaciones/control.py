"""Cola de publicaciones, agrupacion y reservas SQL con token por intento."""
from contextlib import contextmanager
from uuid import uuid4

from sabana.database import SESSION_OPTIONS
from terceros.database import connect
from .domain import execution, setting


@contextmanager
def transaction():
    connection = connect("JRB", write=True)
    try:
        cursor = connection.cursor()
        cursor.execute(SESSION_OPTIONS + " BEGIN TRANSACTION;")
        result = cursor.execute("DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource=N'notif:cola',"
            "@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000; SELECT @r;").fetchone()[0]
        if result < 0:
            raise RuntimeError("NOTIF_COLA_OCUPADA")
        yield cursor
        cursor.execute("COMMIT TRANSACTION;")
    except Exception:
        try:connection.cursor().execute("IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;")
        except Exception:pass
        raise
    finally:
        connection.close()


def claim():
    quiet = setting("NOTIF_DEBOUNCE_SECONDS", 120, 0, 3600)
    lease = setting("NOTIF_LEASE_SECONDS", 1200, 300, 3600)
    batch = setting("NOTIF_BATCH_REQUESTS", 1000, 1, 1000)
    with transaction() as cursor:
        cursor.execute("""UPDATE notif.actualizacion SET
            estado=CASE WHEN intentos>=max_intentos THEN 'AGOTADA' ELSE 'REINTENTO' END,
            reserva_hasta_utc=NULL,disponible_utc=SYSUTCDATETIME(),actualizado_utc=SYSUTCDATETIME(),
            finalizado_utc=CASE WHEN intentos>=max_intentos THEN SYSUTCDATETIME() ELSE NULL END,
            codigo_ultimo_error='NOTIF_RESERVA_EXPIRADA'
            WHERE estado='EN_PROCESO' AND reserva_hasta_utc<=SYSUTCDATETIME();""")
        busy = cursor.execute("""SELECT MAX(DATEDIFF(SECOND,SYSUTCDATETIME(),reserva_hasta_utc))
            FROM notif.actualizacion WHERE estado='EN_PROCESO';""").fetchone()[0]
        if busy is not None:
            return {"estado": "ESPERANDO", "espera_segundos": max(5, min(3600, busy + 1))}
        # La ventana de silencio se calcula sin actualizar filas de otros avisos.
        # Los publicadores solo insertan: no quedan esperando la generacion larga.
        timing = cursor.execute("""SELECT COUNT(*),
            DATEDIFF(SECOND,SYSUTCDATETIME(),DATEADD(SECOND,?,MAX(creado_utc))),
            DATEDIFF(SECOND,SYSUTCDATETIME(),MIN(disponible_utc))
            FROM notif.actualizacion WHERE estado IN('PENDIENTE','REINTENTO');""", quiet).fetchone()
        if not timing[0]:
            exhausted = cursor.execute("SELECT COUNT_BIG(*) FROM notif.actualizacion WHERE estado='AGOTADA';").fetchone()[0]
            return {"estado": "REQUIERE_REVISION" if exhausted else "SIN_PENDIENTES", "agotadas": exhausted}
        # Un lote Excel espera el refresco de terceros que ya este solicitado.
        # Asi se evita generar primero con el corte viejo y repetir inmediatamente.
        awaiting_master = cursor.execute("""SELECT CASE WHEN
            EXISTS(SELECT 1 FROM notif.actualizacion WHERE estado IN('PENDIENTE','REINTENTO') AND fuente='CONSOLIDADO')
            AND EXISTS(SELECT 1 FROM ing.terceros_actualizacion WHERE estado IN('PENDIENTE','REINTENTO','EN_PROCESO'))
            THEN 1 ELSE 0 END;""").fetchone()[0]
        if awaiting_master:
            return {"estado": "ESPERANDO", "espera_segundos": 60}
        wait = max(timing[1] or 0, timing[2] or 0)
        if wait > 0:
            return {"estado": "ESPERANDO", "espera_segundos": max(5, min(3600, wait + 1))}
        token = str(uuid4())
        rows = cursor.execute(""";WITH candidatas AS(
            SELECT TOP(?) * FROM notif.actualizacion WITH(UPDLOCK,HOLDLOCK)
            WHERE estado IN('PENDIENTE','REINTENTO') AND intentos<max_intentos
             AND disponible_utc<=SYSUTCDATETIME()
            ORDER BY disponible_utc,id_actualizacion)
            UPDATE candidatas SET estado='EN_PROCESO',intentos=intentos+1,id_ejecucion=?,
             reserva_hasta_utc=DATEADD(SECOND,?,SYSUTCDATETIME()),actualizado_utc=SYSUTCDATETIME(),
             codigo_ultimo_error=NULL
            OUTPUT inserted.fuente,inserted.id_carga_origen;""", batch, token, lease).fetchall()
        if not rows:
            return {"estado": "ESPERANDO", "espera_segundos": 30}
        loads = {r[1] for r in rows if r[0] == "CANOPUS"}
        complete = any(r[0] != "CANOPUS" for r in rows) or len(loads) != 1
        return {"estado": "RESERVADA", "id_ejecucion": token, "solicitudes": len(rows),
                "completa": complete, "id_carga_canopus": None if complete else next(iter(loads))}


def assert_reserved(cursor, reservation):
    token, count, _ = execution(reservation)
    actual = cursor.execute("""SELECT COUNT(*) FROM notif.actualizacion WITH(UPDLOCK,HOLDLOCK)
        WHERE id_ejecucion=? AND estado='EN_PROCESO' AND reserva_hasta_utc>SYSUTCDATETIME();""", token).fetchone()[0]
    if actual != count:
        raise RuntimeError("NOTIF_RESERVA_PERDIDA")


def complete(cursor, reservation, result):
    assert_reserved(cursor, reservation)
    token, _, load = execution(reservation)
    cursor.execute("""UPDATE notif.actualizacion SET estado='COMPLETADA',reserva_hasta_utc=NULL,
        finalizado_utc=SYSUTCDATETIME(),actualizado_utc=SYSUTCDATETIME(),codigo_ultimo_error=NULL,
        completa=?,id_carga_canopus_generada=?,id_carga_terceros_resultado=?,obligaciones=?,contactos=?
        WHERE id_ejecucion=? AND estado='EN_PROCESO';""",
        reservation["completa"], load, result["id_carga_terceros"], result["obligaciones"], result["contactos"], token)


def fail(reservation):
    token, _, _ = execution(reservation)
    with transaction() as cursor:
        cursor.execute("""UPDATE notif.actualizacion SET
            estado=CASE WHEN intentos>=max_intentos THEN 'AGOTADA' ELSE 'REINTENTO' END,
            reserva_hasta_utc=NULL,actualizado_utc=SYSUTCDATETIME(),
            finalizado_utc=CASE WHEN intentos>=max_intentos THEN SYSUTCDATETIME() ELSE NULL END,
            disponible_utc=DATEADD(SECOND,CASE WHEN intentos<5 THEN 60*POWER(2,intentos-1) ELSE 900 END,SYSUTCDATETIME()),
            codigo_ultimo_error='NOTIF_GENERACION_FALLIDA'
            WHERE id_ejecucion=? AND estado='EN_PROCESO';""", token)
