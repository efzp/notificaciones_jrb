"""Despacho y actividad compartidos por las publicaciones. Recuperacion diaria."""
import logging
import os
from datetime import datetime, timedelta, timezone

import azure.functions as func
import azure.durable_functions as df

from . import dispatch, worker
from .domain import enabled

bp = df.Blueprint()


@bp.function_name(name="ProgramarNotificacionesEsperadas")
@bp.activity_trigger(input_name="value")
@bp.durable_client_input(client_name="client")
async def schedule_activity(value, client):
    try:
        return await dispatch.schedule(client, value["origen"], value["revision"])
    except Exception as error:
        logging.error("Esperadas aviso fallo tipo=%s", type(error).__name__)
        return {"estado": "AVISO_PENDIENTE", "codigo": "NOTIF_PROGRAMACION_NO_DISPONIBLE"}


@bp.function_name(name="OrquestarNotificacionesEsperadas")
@bp.orchestration_trigger(context_name="context")
def orchestrate(context):
    return (yield from run_orchestration(context))


def run_orchestration(context):
    value = context.get_input() or {}
    last = value.get("ultimo_lote")
    retry = df.RetryOptions(10000, 3)
    for _ in range(50):
        result = yield context.call_activity_with_retry("ActualizarNotificacionesEsperadas", retry, {})
        state = result["estado"]
        context.set_custom_status({"fase": state})
        if state in {"SIN_PENDIENTES", "REQUIERE_REVISION", "DESHABILITADA"}:
            return {"estado": "ACTUALIZADA" if state == "SIN_PENDIENTES" else state,
                    "ultimo_lote": last, "agotadas": result.get("agotadas", 0)}
        if state == "COMPLETADA":
            last = result
        elif state == "ESPERANDO":
            delay = max(5, min(3600, int(result["espera_segundos"])))
            yield context.create_timer(context.current_utc_datetime + timedelta(seconds=delay))
        else:
            raise RuntimeError("NOTIF_ESTADO_INVALIDO")
    context.continue_as_new({"ultimo_lote": last})


@bp.function_name(name="ActualizarNotificacionesEsperadas")
@bp.activity_trigger(input_name="value")
def update_activity(value):
    try:
        return worker.process(value)
    except Exception as error:
        logging.error("Esperadas actividad fallo tipo=%s", type(error).__name__)
        raise RuntimeError("NOTIF_ACTIVIDAD_NO_DISPONIBLE") from None


@bp.function_name(name="RecuperarNotificacionesEsperadas")
@bp.timer_trigger(arg_name="timer", schedule=os.getenv("NOTIF_RECOVERY_SCHEDULE", "0 15 8 * * *"),
                  run_on_startup=False, use_monitor=True)
@bp.durable_client_input(client_name="client")
async def recovery(timer: func.TimerRequest, client):
    if enabled():
        await dispatch.schedule(client, "RECUPERACION",
                                datetime.now(timezone.utc).strftime("%Y%m%d%H%M"))
