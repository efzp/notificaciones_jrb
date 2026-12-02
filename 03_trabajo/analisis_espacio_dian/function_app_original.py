import json
import logging
import os

import azure.functions as func

from dian.errors import (
    DianConfigurationError,
    DianDocumentNotFoundError,
    DianServiceError,
)
from dian.service import run_dian_get_xml
from dian_ingestion.errors import (
    IngestionConfigurationError,
    IngestionPersistenceError,
    SpreadsheetValidationError,
)
from dian_ingestion.service import accept_upload, process_queued_load
from dian_ingestion.document_service import process_queued_document
from dian_ingestion.xml_extraction_service import (
    enqueue_pending_extractions,
    process_xml_extraction,
)
from contabilidad_ingestion.service import (
    accept_accounting_upload,
    process_accounting_load,
)
from ml_dataset.config import DatasetConfigurationError
from ml_dataset.message import DatasetMessage
from ml_dataset.service import enqueue as enqueue_ml_dataset, generate_dataset


app = func.FunctionApp()


@app.function_name(name="SolicitarDatasetEntrenamiento")
@app.route(
    route="ml/datasets/{cliente_id}",
    methods=["POST"],
    auth_level=func.AuthLevel.FUNCTION,
)
def request_training_dataset(req: func.HttpRequest) -> func.HttpResponse:
    """Agenda un snapshot del dataset; no ejecuta el matching en HTTP."""
    try:
        payload = req.get_json()
        if not isinstance(payload, dict):
            raise ValueError("Se requiere un objeto JSON.")
        message = DatasetMessage.create(
            int(req.route_params.get("cliente_id", "")),
            payload.get("fuenteContable"),
        )
    except (TypeError, ValueError) as error:
        return _json_response({"status": "REJECTED", "message": str(error)}, 400)
    try:
        enqueue_ml_dataset(message)
        return _json_response(
            {
                "status": "ACCEPTED",
                "correlationId": message.correlation_id,
                "clienteId": message.client_id,
                "fuenteContable": message.accounting_source,
            },
            202,
        )
    except DatasetConfigurationError:
        logging.exception("La generacion del dataset ML no esta configurada.")
        return _json_response(
            {"status": "NOT_CONFIGURED", "message": "Falta configurar el dataset ML."},
            503,
        )
    except Exception:
        logging.exception("No fue posible encolar el dataset ML.")
        return _json_response(
            {"status": "ERROR", "message": "No fue posible agendar el dataset."},
            500,
        )


@app.function_name(name="ProgramarDatasetEntrenamiento")
@app.timer_trigger(schedule="0 0 3 * * *", arg_name="timer", run_on_startup=False)
def schedule_training_dataset(timer: func.TimerRequest) -> None:
    """Programa un snapshot diario cuando ML_DATASET_ENABLED=true."""
    if os.environ.get("ML_DATASET_ENABLED", "false").strip().lower() != "true":
        return
    message = DatasetMessage.create(
        int(os.environ["ML_DATASET_CLIENTE_ID"]),
        os.environ["ML_DATASET_FUENTE_CONTABLE"],
    )
    enqueue_ml_dataset(message)
    logging.info("Dataset ML encolado. correlationId=%s", message.correlation_id)


@app.function_name(name="GenerarDatasetEntrenamiento")
@app.queue_trigger(
    arg_name="message",
    queue_name="%ML_DATASET_QUEUE_NAME%",
    connection="DianStorage",
)
def process_training_dataset(message: func.QueueMessage) -> None:
    """Ejecuta el matching historico y publica una version en Azure SQL."""
    try:
        result = generate_dataset(message.get_body().decode("utf-8"))
        logging.info(
            "Dataset ML. correlationId=%s datasetVersionId=%s resultado=%s "
            "facturas=%s movimientos=%s aceptadas=%s codigoSha256=%s "
            "facturasSha256=%s movimientosSha256=%s",
            result.correlation_id, result.dataset_version_id, result.result,
            result.invoices, result.movements, result.accepted,
            result.code_hash, result.invoices_hash, result.movements_hash,
        )
    except Exception:
        logging.exception("Fallo la generacion del dataset ML.")
        raise


@app.function_name(name="RecibirCargaContable")
@app.route(
    route="contabilidad/cargas/{cliente_id}",
    methods=["POST"],
    auth_level=func.AuthLevel.FUNCTION,
)
def receive_accounting_load(req: func.HttpRequest) -> func.HttpResponse:
    """Recibe un XLSX contable binario y agenda su procesamiento."""
    try:
        client_id = int(req.route_params.get("cliente_id", ""))
    except (TypeError, ValueError):
        return _json_response(
            {"status": "REJECTED", "message": "ClienteID debe ser positivo."}, 400
        )

    try:
        queued = accept_accounting_upload(
            client_id=client_id,
            source=req.params.get("fuenteContable", ""),
            file_name=req.params.get("nombreArchivo", ""),
            content=req.get_body(),
            preferred_sheet=req.params.get("nombreHoja"),
            sharepoint_item_id=req.params.get("sharePointItemId"),
            sharepoint_url=req.params.get("sharePointUrl"),
            etag=req.params.get("etag"),
            uploaded_by=req.params.get("cargadoPor"),
        )
        return _json_response(
            {
                "status": "ACCEPTED",
                "correlationId": queued.correlation_id,
                "clienteId": queued.client_id,
                "message": "Archivo almacenado y pendiente de procesamiento.",
            },
            202,
        )
    except SpreadsheetValidationError as error:
        return _json_response({"status": "REJECTED", "message": str(error)}, 400)
    except IngestionConfigurationError:
        logging.exception("La ingesta contable no esta configurada.")
        return _json_response(
            {"status": "NOT_CONFIGURED", "message": "Falta configurar la ingesta contable."},
            503,
        )
    except Exception:
        logging.exception("No fue posible recibir el XLSX contable.")
        return _json_response(
            {"status": "ERROR", "message": "No fue posible almacenar y agendar el XLSX."},
            500,
        )


@app.function_name(name="ProcesarCargaContable")
@app.queue_trigger(
    arg_name="message",
    queue_name="%CONTABILIDAD_LOAD_QUEUE_NAME%",
    connection="DianStorage",
)
def process_accounting_queue(message: func.QueueMessage) -> None:
    """Registra cada fila del XLSX en los procedimientos contables."""
    try:
        summary = process_accounting_load(message.get_body().decode("utf-8"))
        logging.info(
            "Carga contable procesada. correlationId=%s cargaArchivoId=%s "
            "estado=%s total=%s nuevas=%s duplicadas=%s conflictos=%s rechazadas=%s",
            summary.correlation_id,
            summary.load_id,
            summary.status,
            summary.total_rows,
            summary.new_rows,
            summary.duplicate_rows,
            summary.conflict_rows,
            summary.rejected_rows,
        )
    except Exception:
        logging.exception("Fallo el procesamiento de una carga contable.")
        raise


@app.function_name(name="RecibirCargaDian")
@app.route(
    route="dian/cargas/{cliente_id}",
    methods=["POST"],
    auth_level=func.AuthLevel.FUNCTION,
)
def receive_dian_load(req: func.HttpRequest) -> func.HttpResponse:
    """Recibe un XLSX, lo almacena en Blob y agenda su procesamiento."""
    try:
        client_id = int(req.route_params.get("cliente_id", ""))
    except (TypeError, ValueError):
        return _json_response(
            {
                "status": "REJECTED",
                "message": "El ClienteID de la ruta debe ser un entero positivo.",
            },
            status_code=400,
        )

    try:
        queued_load = accept_upload(
            client_id=client_id,
            file_name=req.headers.get("x-file-name", ""),
            content=req.get_body(),
            sharepoint_item_id=req.headers.get("x-sharepoint-item-id"),
            sharepoint_url=req.headers.get("x-sharepoint-url"),
            etag=req.headers.get("x-sharepoint-etag"),
            preferred_table_name=req.headers.get("x-table-name"),
            uploaded_by=req.headers.get("x-uploaded-by"),
        )
        return _json_response(
            {
                "status": "ACCEPTED",
                "correlationId": queued_load.correlation_id,
                "clienteId": queued_load.client_id,
                "fileName": queued_load.file_name,
                "message": "El archivo fue almacenado y quedó pendiente de procesamiento.",
            },
            status_code=202,
        )
    except SpreadsheetValidationError as error:
        return _json_response(
            {"status": "REJECTED", "message": str(error)},
            status_code=400,
        )
    except IngestionConfigurationError:
        logging.exception("La ingestión DIAN no está configurada correctamente.")
        return _json_response(
            {
                "status": "NOT_CONFIGURED",
                "message": "Falta configurar almacenamiento o Azure SQL.",
            },
            status_code=503,
        )
    except Exception:
        logging.exception("No fue posible recibir el listado DIAN.")
        return _json_response(
            {
                "status": "ERROR",
                "message": "No fue posible almacenar y agendar el archivo.",
            },
            status_code=500,
        )


@app.function_name(name="ProcesarCargaDian")
@app.queue_trigger(
    arg_name="message",
    queue_name="%DIAN_LOAD_QUEUE_NAME%",
    connection="DianStorage",
)
def process_dian_load(message: func.QueueMessage) -> None:
    """Procesa un XLSX encolado y registra su trazabilidad en Azure SQL."""
    try:
        summary = process_queued_load(message.get_body().decode("utf-8"))
        logging.info(
            "Carga DIAN procesada. correlationId=%s cargaArchivoId=%s "
            "estado=%s totalProcesable=%s omitidos=%s errores=%s encolados=%s",
            summary.correlation_id,
            summary.load_id,
            summary.status,
            summary.total_rows,
            summary.ignored_rows,
            summary.error_rows,
            summary.queued_documents,
        )
    except (
        SpreadsheetValidationError,
        IngestionConfigurationError,
        IngestionPersistenceError,
    ):
        logging.exception("Falló el procesamiento controlado de una carga DIAN.")
        raise
    except Exception:
        logging.exception("Falló inesperadamente el procesamiento de una carga DIAN.")
        raise


@app.function_name(name="ProcesarDocumentoDian")
@app.queue_trigger(
    arg_name="message",
    queue_name="%DIAN_QUEUE_NAME%",
    connection="DianStorage",
)
def process_dian_document(message: func.QueueMessage) -> None:
    """Consulta el XML de un documento encolado y registra su resultado."""
    try:
        summary = process_queued_document(message.get_body().decode("utf-8"))
        logging.info(
            "Documento DIAN procesado. documentoId=%s consultaDianId=%s "
            "resultado=%s reintentoEncolado=%s",
            summary.document_id,
            summary.consultation_id,
            summary.result,
            summary.retry_queued,
        )
    except Exception:
        logging.exception("Fallo el procesamiento de un documento DIAN encolado.")
        raise


@app.function_name(name="ProgramarExtraccionXmlDian")
@app.timer_trigger(schedule="0 */5 * * * *", arg_name="timer", run_on_startup=False)
def schedule_xml_extraction(timer: func.TimerRequest) -> None:
    """Recupera XML históricos y nuevos que aún no tienen extracción v1."""
    count = enqueue_pending_extractions()
    logging.info("XML DIAN pendientes encolados: %s", count)


@app.function_name(name="ExtraerXmlDian")
@app.queue_trigger(
    arg_name="message",
    queue_name="%DIAN_XML_EXTRACTION_QUEUE_NAME%",
    connection="DianStorage",
)
def extract_dian_xml(message: func.QueueMessage) -> None:
    summary = process_xml_extraction(message.get_body().decode("utf-8"))
    logging.info("Extracción XML DIAN. documentoXmlId=%s resultado=%s",
                 summary["DocumentoXmlID"], summary["Resultado"])


@app.function_name(name="DianGetXmlPoc")
@app.route(
    route="dian/xml/consultar",
    methods=["POST"],
    auth_level=func.AuthLevel.FUNCTION,
)
def dian_get_xml_poc(req: func.HttpRequest) -> func.HttpResponse:
    """Consulta un XML por CUFE sin persistir datos (prueba de concepto)."""
    try:
        payload = req.get_json()
    except ValueError:
        payload = None

    cufe = payload.get("cufe") if isinstance(payload, dict) else None
    if not isinstance(cufe, str) or not _is_valid_cufe(cufe):
        return _json_response(
            {
                "status": "REJECTED",
                "mode": "POC_NO_PERSISTENCE",
                "message": "Se requiere un CUFE SHA-384 de 96 caracteres hexadecimales.",
            },
            status_code=400,
        )

    normalized_cufe = cufe.strip().lower()
    try:
        result = run_dian_get_xml(normalized_cufe)
        return _json_response(result, status_code=200)
    except DianDocumentNotFoundError as error:
        logging.warning("La DIAN no devolvió XML para el CUFE solicitado.")
        return _json_response(
            {
                "status": "NOT_FOUND",
                "mode": "POC_NO_PERSISTENCE",
                "dianCode": error.code,
                "message": error.public_message,
            },
            status_code=404,
        )
    except DianConfigurationError:
        logging.exception("La prueba DIAN no está configurada correctamente.")
        return _json_response(
            {
                "status": "NOT_CONFIGURED",
                "mode": "POC_NO_PERSISTENCE",
                "message": "Falta configurar el certificado o los parámetros DIAN.",
            },
            status_code=503,
        )
    except DianServiceError:
        logging.exception("Falló la consulta SOAP a la DIAN.")
        return _json_response(
            {
                "status": "ERROR",
                "mode": "POC_NO_PERSISTENCE",
                "message": "No fue posible consultar el documento en la DIAN.",
            },
            status_code=502,
        )
    except Exception:
        logging.exception("Falló inesperadamente la prueba de consulta DIAN.")
        return _json_response(
            {
                "status": "ERROR",
                "mode": "POC_NO_PERSISTENCE",
                "message": "No fue posible completar la prueba DIAN.",
            },
            status_code=500,
        )


def _is_valid_cufe(value: str) -> bool:
    normalized = value.strip()
    return len(normalized) == 96 and all(
        character in "0123456789abcdefABCDEF" for character in normalized
    )


def _json_response(payload: dict, status_code: int) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps(payload, ensure_ascii=False),
        status_code=status_code,
        mimetype="application/json",
    )

