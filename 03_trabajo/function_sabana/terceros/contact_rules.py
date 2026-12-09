"""Excepciones de contacto autorizadas el 2026-12-02, por nombre y rol exactos.

No son equivalencias juridicas generales ni autorizaciones historicas de envio.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .matching import plain

VERSION = "contactos-autorizados-20261202-v1"


@dataclass(frozen=True)
class ContactRule:
    rule_id: str
    source_role: str
    aliases: tuple[str, ...]
    target_id: int
    target_name: str
    target_role: str

    def target_matches(self, entities):
        return plain(entities.get(self.target_id)) == plain(self.target_name)

    def source_label(self, source, name):
        return f"{source}|REGLA:{self.rule_id}|ROL:{self.source_role}|N:{plain(name)}"


RULES = (
    ContactRule("sura-generica-v1", "aseguradora", ("SURAMERICANA", "SURAMERICANA CIA"),
                33, "SEGUROS DE VIDA SURAMERICANA S.A.", "aseguradora"),
    ContactRule("previsora-empleador-v1", "ultimoempleador", ("PREVISORA SEGUROS",),
                362, "PREVISORA COMPAÑIA DE SEGUROS", "ultimoempleador"),
    ContactRule("previsora-uso-empleador-v1", "aseguradora",
                ("LA PREVISORA COMPAÑÍA DE SEGUROS-CIA", "PREVISORA COMPAÑÍA DE SEGUROS",
                 "PREVISORA DE SEGUROS"),
                362, "PREVISORA COMPAÑIA DE SEGUROS", "ultimoempleador"),
    ContactRule("asulado-uso-aseguradora-v1", "ultimoempleador",
                ("ASULADO SEGUROS DE VIDA SA", "ASULADO SEGUROS DE VIDA S A"),
                34, "ASULADO SEGUROS DE VIDA S A", "aseguradora"),
)


def find_rule(name, role):
    name = plain(name)
    return next((r for r in RULES if r.source_role == role
                 and name in {plain(a) for a in r.aliases}), None)


def export():
    # JSON-canonical lists permit validating a snapshot after a file round trip.
    return {"version": VERSION, "rules": [dict(asdict(r), aliases=list(r.aliases)) for r in RULES]}
