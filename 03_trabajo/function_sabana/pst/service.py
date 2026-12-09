from __future__ import annotations

import json
import os
import time

from .cloud import Graph, identity, open_pst, stage_file, staging, evidence
from .bodies import store_body
from .domain import PstFailure, PstRequest, integer_setting
from .extract import extract_message, folder_at, inventory
from .repository import repository


def request_from(value):
    return PstRequest.parse(value, os.environ.get("PST_DRIVE_ID", ""))


def prepare(document):
    request = request_from(document)
    with identity() as credential:
        graph = Graph(credential)
        try:
            metadata = graph.metadata(request)
            with repository() as repo:
                known = repo.known(request)
                if known and known["estado"] == "COMPLETA":
                    progress = repo.receipt_progress(known["id_carga"])
                    bodies = repo.body_progress(known["id_carga"])
                    if progress["recibos_pendientes"] == 0 and bodies["cuerpos_pendientes"] == 0:
                        return {"id_carga": known["id_carga"], "completa": True}
                    aliases = repo.all("SELECT drive_id,item_id,version_origen FROM ing.pst_archivo "
                        "WHERE id_contenido=(SELECT id_contenido FROM ing.pst_carga WHERE id_carga=?);",(known["id_carga"],))
                else:
                    aliases = []
            if aliases:
                from azure.core.exceptions import ResourceNotFoundError
                candidates = [request]+[PstRequest(**a) for a in aliases]
                with staging(credential) as container:
                    for name in dict.fromkeys(n+".pst" for r in candidates for n in (r.job_id,r.receipts_job_id,r.legacy_job_id)):
                        try:
                            prop = container.get_blob_client(name).get_blob_properties()
                        except ResourceNotFoundError:
                            continue
                        if prop.size!=known["tamano_bytes"] or prop.metadata.get("sha256","").lower()!=known["sha256"].lower():
                            raise PstFailure("PST_RECIBOS_CONTENIDO_NO_COINCIDE")
                        return {"id_carga":known["id_carga"],"completa":False,"recibos":True,
                                "blob":name,"blob_etag":prop.etag,"bytes":prop.size}
                raise PstFailure("PST_RECIBOS_BLOB_NO_DISPONIBLE")
            # No mantener la conexion SQL abierta durante la copia de varios GB.
            with staging(credential) as container:
                reference = stage_file(container, graph, request, metadata)
            with repository() as repo:
                load = repo.register(request, metadata, reference)
                enrich = load["estado"] == "COMPLETA" and (
                    repo.receipt_progress(load["id_carga"])["recibos_pendientes"] > 0 or
                    repo.body_progress(load["id_carga"])["cuerpos_pendientes"] > 0)
            return dict(reference, id_carga=load["id_carga"], completa=load["estado"] == "COMPLETA" and not enrich, recibos=enrich)
        finally:
            graph.close()


def build_inventory(reference):
    with repository() as repo:
        row = repo.one("SELECT inventario_completo FROM ing.pst_carga WHERE id_carga=?;", (reference["id_carga"],))
        if row["inventario_completo"]:
            return {"id_carga": reference["id_carga"]}
    with identity() as credential, staging(credential) as container, open_pst(container, reference) as file:
        folders = inventory(file)
    with repository() as repo:
        repo.inventory(reference["id_carga"], folders)
    return {"id_carga": reference["id_carga"]}


def process_batch(reference):
    if reference.get("recibos"):
        return process_receipts(reference)
    with repository() as repo:
        repo.resume_failed(reference["id_carga"])
        folder = repo.next_folder(reference["id_carga"])
    if not folder:
        return {"terminado": True}
    start = folder["siguiente_indice"]
    count = integer_setting("PST_BATCH_MESSAGES", 50, 1, 500)
    deadline = time.monotonic()+integer_setting("PST_BATCH_SECONDS", 180, 10, 600)
    entries = []
    with identity() as credential, staging(credential) as container, open_pst(container, reference) as file, evidence(credential) as bodies:
        native_folder = folder_at(file, json.loads(folder["ruta_indices"]))
        for index in range(start, min(start+count, folder["elementos_reportados"])):
            if entries and time.monotonic() >= deadline:
                break
            identifier = None
            try:
                message = native_folder.get_sub_message(index)
                identifier = int(message.identifier)
                value = extract_message(message)
                if value:
                    value["cuerpo"] = store_body(bodies,message,reference["id_carga"],identifier)
                entries.append({"mensaje": value, "identificador": identifier,
                                "estado": "EXTRAIDO" if value else "OMITIDO"})
            except PstFailure as error:
                if error.code == "PST_RANGO_NO_DISPONIBLE" or error.code.startswith(("PST_CUERPO_", "PST_EVIDENCIA_")):
                    raise  # Fallo de infraestructura: no declarar corrupto el elemento.
                entries.append({"estado": "ERROR", "identificador": identifier, "codigo": error.code})
            except (OSError, ValueError, UnicodeError, AttributeError, OverflowError):
                entries.append({"estado": "ERROR", "identificador": identifier, "codigo": "PST_LECTURA_ELEMENTO"})
    if not entries:
        raise PstFailure("PST_LOTE_SIN_AVANCE")
    with repository() as repo:
        progress = repo.batch(reference["id_carga"], folder, start, entries)
    return dict(progress, terminado=False)


def finish(reference):
    with repository() as repo:
        result = repo.finish(reference["id_carga"])
        if reference.get("recibos"):
            result.update(repo.receipt_progress(reference["id_carga"]))
        result.update(repo.body_progress(reference["id_carga"]))
        return result


def fail(reference):
    with repository() as repo:
        if reference.get("recibos"):
            return dict(repo.receipt_progress(reference["id_carga"]),codigo="PST_RECIBOS_FALLO")
        repo.fail(reference["id_carga"], "PST_ACTIVIDAD_FALLIDA")
    return {"id_carga": reference["id_carga"], "estado": "ERROR"}


def process_receipts(reference):
    count = integer_setting("PST_BODIES_BATCH_MESSAGES",50,1,200)
    with repository() as repo:
        rows = repo.receipt_rows(reference["id_carga"],count)
        if not rows:
            return dict(repo.receipt_progress(reference["id_carga"]),**repo.body_progress(reference["id_carga"]),terminado=True)
    values, folders = [], {}
    deadline = time.monotonic()+integer_setting("PST_BATCH_SECONDS",180,10,600)
    with identity() as credential, staging(credential) as container, open_pst(container,reference) as file, evidence(credential) as bodies:
        for row in rows:
            if values and time.monotonic()>=deadline:
                break
            path = row["ruta_indices"]
            if path not in folders:
                folders[path] = folder_at(file,json.loads(path))
            native = folders[path].get_sub_message(row["indice_en_carpeta"])
            value = extract_message(native)
            if not value or value["identificador"]!=row["identificador_pst"] or (
                value["message_id"],value["clase"],value["asunto"])!=(row["message_id"],row["clase_mapi"],row["asunto"]):
                raise PstFailure("PST_RECIBOS_ELEMENTO_NO_COINCIDE")
            value["cuerpo"] = store_body(bodies,native,reference["id_carga"],value["identificador"])
            values.append((row["id_mensaje"],value))
    with repository() as repo:
        with repo.transaction():
            repo.lock(reference["id_carga"])
            repo.receipt_batch(values)
            repo.body_batch([(mid,value["cuerpo"]) for mid,value in values])
        progress = repo.receipt_progress(reference["id_carga"])
        bodies_progress = repo.body_progress(reference["id_carga"])
    return dict(progress,**bodies_progress,terminado=progress["recibos_pendientes"]==0 and bodies_progress["cuerpos_pendientes"]==0)
