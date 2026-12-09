"""Observaciones de recibos; nunca inferir lectura de las banderas locales."""
from __future__ import annotations

import re

RECEIPTS_VERSION = "pst-recibos-v1"
MAPI_REPORT_TYPES = {
    "REPORT.IPM.NOTE.DR": ("ENTREGA", "delivered"),
    "REPORT.IPM.NOTE.NDR": ("DEVOLUCION", "failed"),
    "REPORT.IPM.NOTE.IPNRN": ("LECTURA", None),
    "REPORT.IPM.NOTE.IPNNRN": ("NO_LECTURA", None),
}


def requests(props, headers):
    result = {}
    for name, tag, fields in (
        ("lectura", 0x0029, ("Disposition-Notification-To",)),
        ("entrega", 0x0023, ("Return-Receipt-To", "Delivery-Receipt-To")),
    ):
        value = props.get(tag)
        if isinstance(value, bool):
            source = "MAPI"
        elif any(headers.get(f) for f in fields):
            value, source = True, "CABECERA"
        else:
            value, source = None, None
        result["solicita_" + name] = value
        result["fuente_solicitud_" + name] = source
    return result


def structured_event(kind, action, disposition):
    if kind == 1:
        return {"delivered": "ENTREGA", "failed": "DEVOLUCION",
                "delayed": "DEMORA"}.get((action or "").strip().lower(), "OTRO")
    tokens = re.split(r"[;/,\s]+", (disposition or "").lower())
    if "displayed" in tokens:
        return "LECTURA"
    if "deleted" in tokens:
        return "NO_LECTURA"
    return "OTRO"


def mapi_reports(cls, props, recipients):
    event, action = MAPI_REPORT_TYPES.get((cls or "").upper(), (None, None))
    if not event:
        return []
    result = []
    for row in recipients:
        # Un destinatario del aviso, sin propiedades especificas de reporte,
        # no es evidencia del destinatario afectado del mensaje original.
        if not any(row.get(tag) is not None for tag in (0x0032, 0x0c1b, 0x0c20, 0x0c04, 0x0c05)):
            continue
        smtp = row.get(0x39fe)
        if not smtp and (row.get(0x3002) or "").upper() == "SMTP":
            smtp = row.get(0x3003)
        if not smtp or "@" not in smtp:
            continue
        status = row.get(0x0c20)
        diagnostic = row.get(0x0c1b)
        status = (f"{status // 100}.{status // 10 % 10}.{status % 10}"
                  if isinstance(status, int) and 200 <= status <= 599 else None)
        if not status:
            match = re.search(r"(?<!\d)([245]\.\d{1,3}\.\d{1,3})(?!\d)", diagnostic or "")
            status = match[1] if match else None
        observed_event = event
        if event in {"LECTURA", "NO_LECTURA"} and props.get(0x0080):
            if structured_event(2, None, props[0x0080]) != event:
                observed_event = "OTRO"
        if status and ((event == "ENTREGA" and not status.startswith("2."))
                       or (event == "DEVOLUCION" and not status.startswith("5."))):
            observed_event = "OTRO"  # Conservar contradiccion, no confirmar entrega.
        result.append(dict(tipo=3, destinatario_original=None, destinatario_final=smtp,
            accion=action, estado=status, disposicion=props.get(0x0080), diagnostico=diagnostic,
            fecha_reporte_utc=row.get(0x0032), evento=observed_event,
            fuente="MAPI_DESTINATARIO", destinatario_confirmado=True,
            codigo_razon_mapi=row.get(0x0c04), codigo_diagnostico_mapi=row.get(0x0c05)))
    if not result:
        result.append(dict(tipo=3, destinatario_original=None, destinatario_final=None,
            accion=action, estado=None, disposicion=props.get(0x0080), diagnostico=None,
            fecha_reporte_utc=props.get(0x0032), evento=event,
            fuente="MAPI_CLASE", destinatario_confirmado=False,
            codigo_razon_mapi=None, codigo_diagnostico_mapi=None))
    return result
