"""Iniciar trabajo Durable: nunca consultar SQL en el aviso HTTP."""
import asyncio
import logging

from .domain import enabled, job_id


async def schedule(client, origin, revision):
    if not enabled():
        return {"estado": "DESHABILITADA"}
    job = None
    try:
        job = job_id(origin, revision)
        current = await asyncio.wait_for(client.get_status(job), timeout=5)
        if not current:
            await asyncio.wait_for(client.start_new("OrquestarNotificacionesEsperadas",
                instance_id=job, client_input={}), timeout=5)
        return {"estado": "PROGRAMADA" if not current else current.runtime_status.name,
                "id_seguimiento": job}
    except Exception as error:
        logging.error("Esperadas programar fallo tipo=%s", type(error).__name__)
        # La cola transaccional permanece pendiente y la recuperacion diaria la recoge.
        result = {"estado": "AVISO_PENDIENTE", "codigo": "NOTIF_PROGRAMACION_NO_DISPONIBLE"}
        if job:
            result["id_seguimiento"] = job
        return result
