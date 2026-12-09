from __future__ import annotations

import copy
import json
import unittest
from datetime import date

from terceros.contact_rules import find_rule
from terceros.domain import Catalog, digest, validate_snapshot


ENTITIES = [
    {"id_entidad": 33, "nombre": "SEGUROS DE VIDA SURAMERICANA S.A."},
    {"id_entidad": 34, "nombre": "ASULADO SEGUROS DE VIDA S A"},
    {"id_entidad": 362, "nombre": "PREVISORA COMPAÑIA DE SEGUROS"},
]


def observation(name, role="ASEGURADORAS", **changes):
    row = dict(entidad=name, rol=role, correo="contacto@example.invalid", fuente="ESPERADA",
               id_origen=1, cedula="123456789", radicado="R1", audiencia="2026-06-01",
               fecha="2026-06-02", certificado_exacto=True)
    return dict(row, **changes)


class ContactRulesTests(unittest.TestCase):
    def test_authorized_aliases_and_role_transfers_preserve_evidence(self):
        examples = [("Suramericana", "ASEGURADORAS", 33, "aseguradora"),
                    ("SURAMERICANA CIA", "ASEGURADORAS", 33, "aseguradora"),
                    ("PREVISORA SEGUROS", "EMPLEADOR", 362, "ultimoempleador"),
                    ("LA PREVISORA COMPAÑÍA DE SEGUROS-CIA", "ASEGURADORAS", 362, "ultimoempleador"),
                    ("PREVISORA COMPAÑÍA DE SEGUROS", "ASEGURADORAS", 362, "ultimoempleador"),
                    ("PREVISORA DE SEGUROS", "ASEGURADORAS", 362, "ultimoempleador"),
                    ("ASULADO SEGUROS DE VIDA SA", "EMPLEADOR", 34, "aseguradora")]
        for name, role, eid, destination_role in examples:
            with self.subTest(name=name):
                c = Catalog(ENTITIES, date(2026, 12, 2))
                c.jnc([observation(name, role)])
                p = c.payload()
                a, = p["asociaciones"]
                self.assertEqual((a["id_entidad"], a["tipo_parte"]), (eid, destination_role))
                source, = a["fuentes"]
                self.assertIn("REGLA:", source)
                self.assertIn("|N:", source)
                # A certificate in a different role does not certify the destination obligation.
                self.assertEqual(a["casos_certificado_exacto"], int(role != "ASEGURADORAS" or eid != 362)
                                 if eid != 34 else 0)
                roundtrip = json.loads(json.dumps({"datos": p, "sha256": digest(p)}))
                validate_snapshot(roundtrip)

    def test_compound_names_specific_business_lines_and_other_roles_are_not_overridden(self):
        for name in ("SURAMERICANA CIA - ALFA CIA", "SURAMERICANA CIA // LA PREVISORA VIDA CIA",
                     "SEGUROS GENERALES SURAMERICANA", "LA PREVISORA VIDA CIA", "ASULADO OTRA EMPRESA"):
            self.assertIsNone(find_rule(name, "aseguradora"))
        self.assertIsNone(find_rule("SURAMERICANA", "arl"))
        self.assertIsNone(find_rule("PREVISORA DE SEGUROS", "remitente"))

    def test_missing_or_reused_target_id_fails_closed(self):
        for entities in ([], [dict(ENTITIES[0], nombre="OTRA SOCIEDAD")]):
            c = Catalog(entities, date(2026, 12, 2))
            c.jnc([observation("SURAMERICANA")])
            p = c.payload()
            self.assertFalse(p["asociaciones"])
            self.assertEqual(p["pendientes"][0]["codigo"], "REGLA_DESTINO_NO_COINCIDE")

    def test_rules_do_not_bypass_email_or_source_case_validation(self):
        for changes, code in (({"correo": "invalido"}, "CORREO_INVALIDO"),
                              ({"cedula": None}, "CASO_JNC_SIN_IDENTIDAD")):
            c = Catalog(ENTITIES, date(2026, 12, 2))
            c.jnc([observation("SURAMERICANA", **changes)])
            self.assertFalse(c.payload()["asociaciones"])
            self.assertIn(code, {p["codigo"] for p in c.payload()["pendientes"]})

    def test_shared_email_deduplicates_aliases_and_keeps_original_sources(self):
        c = Catalog(ENTITIES, date(2026, 12, 2))
        c.jnc([observation("SURAMERICANA"), observation("SURAMERICANA CIA", id_origen=2)])
        a, = c.payload()["asociaciones"]
        self.assertEqual((a["casos_distintos"], a["observaciones"]), (1, 2))
        self.assertEqual(len(a["fuentes"]), 2)
        self.assertLessEqual(len(json.dumps(a["fuentes"])), 1000)

    def test_policy_change_cannot_be_rehashed_as_current_version(self):
        c = Catalog(ENTITIES, date(2026, 12, 2))
        p = copy.deepcopy(c.payload())
        p["reglas_contactos"]["rules"][0]["target_id"] = 34
        with self.assertRaisesRegex(ValueError, "REGLAS_CONTACTOS_NO_COINCIDEN"):
            validate_snapshot({"datos": p, "sha256": digest(p)})


if __name__ == "__main__":
    unittest.main()
