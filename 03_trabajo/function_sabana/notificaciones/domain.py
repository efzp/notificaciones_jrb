import hashlib
import os
from uuid import UUID


def enabled():
    return os.getenv("NOTIF_AUTOMATION_ENABLED", "0") == "1"


def setting(name, default, minimum, maximum):
    value = int(os.getenv(name, str(default)))
    if not minimum <= value <= maximum:
        raise ValueError("NOTIF_CONFIGURACION_INVALIDA")
    return value


def execution(value):
    if not isinstance(value, dict):
        raise ValueError("NOTIF_RESERVA_INVALIDA")
    try:
        token = str(UUID(value["id_ejecucion"]))
        count = value["solicitudes"]
        complete = value["completa"]
        load = value.get("id_carga_canopus")
        if (type(count) is not int or not 1 <= count <= 1000 or type(complete) is not bool
                or (complete and load is not None)
                or (not complete and (type(load) is not int or not 1 <= load <= 2147483647))):
            raise ValueError()
        return token, count, load
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ValueError("NOTIF_RESERVA_INVALIDA") from None


def job_id(origin, revision):
    if origin not in {"CONSOLIDADO", "CANOPUS", "TERCEROS", "RECUPERACION"}:
        raise ValueError("NOTIF_ORIGEN_INVALIDO")
    if not isinstance(revision, str) or not revision or len(revision) > 256:
        raise ValueError("NOTIF_REVISION_INVALIDA")
    return "esperadas-" + hashlib.sha256(("v1:" + origin + ":" + revision).encode()).hexdigest()
