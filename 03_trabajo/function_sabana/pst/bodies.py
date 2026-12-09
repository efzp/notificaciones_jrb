"""Texto de un mensaje por vez. Solo el indice pequeno sale hacia SQL/Durable."""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import re
from html.parser import HTMLParser

from .domain import PstFailure, integer_setting
from .extract import record_values

BODY_VERSION = "pst-text-v1"


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.hidden.append(tag)
        if not self.hidden and tag in ("br", "p", "div", "tr", "li", "table", "hr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in ("p", "div", "tr", "li", "table"):
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append("\t")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def decode(raw, codepage):
    if isinstance(raw, str):
        return raw
    encodings = ["utf-8-sig"]
    if codepage and codepage != 65001:
        encodings.append("cp"+str(codepage))
    encodings.extend(("cp1252", "latin-1"))
    for encoding in encodings:
        try:
            return raw.decode(encoding, errors="strict")
        except (UnicodeError, LookupError):
            continue
    raise ValueError("CUERPO_CODIFICACION")


def extract_body(message):
    raw_limit = integer_setting("PST_BODY_MAX_RAW_BYTES", 16*1024**2, 1024, 64*1024**2)
    text_limit = integer_setting("PST_BODY_MAX_TEXT_BYTES", 4*1024**2, 1024, 16*1024**2)
    result = {"version": BODY_VERSION, "estado": "SIN_CUERPO"}
    failed, oversized = False, False
    props = record_values(message.get_record_set(0), {0x3fde, 0x3ffd})
    for fmt, attribute in (("TEXTO", "plain_text_body"), ("HTML", "html_body"), ("RTF", "rtf_body")):
        try:
            # pypff materializa un cuerpo completo. El limite evita conversiones/copias
            # posteriores, pero no limita la primera asignacion de la biblioteca nativa.
            raw = getattr(message, attribute, None)
            if not raw:
                continue
            size = len(raw.encode("utf-8") if isinstance(raw, str) else raw)
            if size > raw_limit:
                oversized = True
                continue
            if fmt == "RTF":
                from striprtf.striprtf import rtf_to_text
                body = rtf_to_text(raw.decode("latin-1") if isinstance(raw, bytes) else raw, errors="strict")
            else:
                body = decode(raw, props.get(0x3fde) or props.get(0x3ffd))
            del raw
            if fmt == "HTML":
                parser = VisibleText()
                parser.feed(body)
                parser.close()
                body = "".join(parser.parts)
            body = body.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
            body = re.sub(r"[ \t]+\n", "\n", body)
            body = re.sub(r"\n[\t ]*\n(?:[\t ]*\n)+", "\n\n", body).strip()
            if not body:
                continue
            encoded = body.encode("utf-8")
            if len(encoded) > text_limit:
                oversized = True
                continue
            return dict(result, estado="GUARDADO", formato=fmt, texto=body,
                        caracteres=len(body), bytes_utf8=len(encoded), bytes_originales=size,
                        sha256_texto=hashlib.sha256(encoded).hexdigest())
        except (OSError, ValueError, UnicodeError, AttributeError, OverflowError):
            failed = True
    return dict(result, estado="LIMITE_EXCEDIDO" if oversized else "ERROR_LECTURA" if failed else "SIN_CUERPO")


def store_body(container, message, load_id, identifier):
    """Subir antes de SQL: reintentos usan una ruta inmutable, nunca sobreescriben."""
    from azure.core.exceptions import ResourceExistsError
    from azure.storage.blob import ContentSettings

    result = extract_body(message)
    if result["estado"] != "GUARDADO":
        return result
    body = result.pop("texto")
    document = json.dumps(dict(version=BODY_VERSION, id_carga=load_id, identificador_pst=identifier,
                               formato=result["formato"], texto=body), ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8")
    del body
    # GzipFile fija cabecera/fecha/OS para el mismo resultado en Windows y Linux.
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", filename="", compresslevel=6, mtime=0) as stream:
        stream.write(document)
    compressed = output.getvalue()
    digest = hashlib.sha256(compressed).hexdigest()
    name = f"pst-text/{BODY_VERSION}/carga-{int(load_id)}/{int(identifier)}/{digest}.json.gz"
    blob = container.get_blob_client(name)
    metadata = {"version": BODY_VERSION, "sha256": digest, "sha256_texto": result["sha256_texto"]}
    try:
        try:
            uploaded = blob.upload_blob(compressed, overwrite=False, validate_content=True,
                max_concurrency=1, metadata=metadata,
                content_settings=ContentSettings(content_type="application/json; charset=utf-8", content_encoding="gzip"))
            etag = uploaded["etag"]
        except ResourceExistsError:
            prop = blob.get_blob_properties()
            if prop.size != len(compressed) or any(prop.metadata.get(k) != v for k, v in metadata.items()):
                raise PstFailure("PST_CUERPO_BLOB_CONFLICTO")
            etag = prop.etag
    except PstFailure:
        raise
    except Exception:
        # Infraestructura: reintentar actividad sin avanzar cursor ni declarar correo corrupto.
        raise PstFailure("PST_CUERPO_STORAGE_NO_DISPONIBLE") from None
    return dict(result, contenedor=container.container_name, blob=name, blob_etag=etag,
                sha256_blob=digest, bytes_gzip=len(compressed))
