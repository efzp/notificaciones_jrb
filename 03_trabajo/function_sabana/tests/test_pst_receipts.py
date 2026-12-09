import unittest
from datetime import datetime, timezone
from email import policy
from email.parser import Parser
from types import SimpleNamespace
from unittest.mock import Mock

from pst.extract import parse_report, record_values
from pst.receipts import mapi_reports, requests, RECEIPTS_VERSION
from pst.repository import PstRepository


class ReceiptsTests(unittest.TestCase):
    def test_request_unknown_false_true_and_header_fallback(self):
        headers = Parser(policy=policy.default).parsestr('Disposition-Notification-To: sender@example.invalid\n')
        self.assertTrue(requests({}, headers)['solicita_lectura'])
        self.assertIsNone(requests({}, headers)['solicita_entrega'])
        self.assertFalse(requests({0x0029: False}, headers)['solicita_lectura'])
        self.assertEqual(requests({0x0023: True}, headers)['fuente_solicitud_entrega'], 'MAPI')

    def test_real_ndr_shape_identifies_affected_recipient_and_smtp_status(self):
        row = {0x39fe: 'rejected@example.invalid', 0x0032: datetime(2026,6,18,tzinfo=timezone.utc),
               0x0c20: 577, 0x0c04: 0, 0x0c05: 46, 0x0c1b: '<mx.example.invalid #5.7.7 smtp;554 5.7.7 Email policy violation detected>'}
        r, = mapi_reports('REPORT.IPM.Note.NDR', {}, [row])
        self.assertEqual((r['evento'],r['estado'],r['destinatario_final']), ('DEVOLUCION','5.7.7','rejected@example.invalid'))
        self.assertTrue(r['destinatario_confirmado'])
        self.assertEqual(r['codigo_diagnostico_mapi'],46)

    def test_plain_report_recipient_without_report_properties_is_not_affected_recipient(self):
        r, = mapi_reports('REPORT.IPM.Note.DR', {}, [{0x39fe:'sender@example.invalid'}])
        self.assertFalse(r['destinatario_confirmado'])
        self.assertIsNone(r['destinatario_final'])

    def test_delivery_only_credits_internal_copy_that_has_report_properties(self):
        r, = mapi_reports('REPORT.IPM.Note.DR', {}, [
            {0x39fe:'external@example.invalid'},
            {0x39fe:'internal@example.invalid',0x0c1b:'< #2.0.0 smtp;250 2.0.0 OK>'}])
        self.assertEqual((r['destinatario_final'],r['evento']),('internal@example.invalid','ENTREGA'))

    def test_read_nonread_and_contradictory_delivery(self):
        row = {0x39fe:'reader@example.invalid',0x0032:datetime(2026,6,18,tzinfo=timezone.utc)}
        self.assertEqual(mapi_reports('REPORT.IPM.Note.IPNRN',{},[row])[0]['evento'],'LECTURA')
        self.assertEqual(mapi_reports('REPORT.IPM.Note.IPNNRN',{},[row])[0]['evento'],'NO_LECTURA')
        self.assertEqual(mapi_reports('REPORT.IPM.Note.DR',{},[dict(row, **{}) | {0x0c20:577}])[0]['evento'],'OTRO')

    def test_filetime_is_utc_and_invalid_time_is_unknown(self):
        value = datetime(2026,6,18,13,49,34,tzinfo=timezone.utc)
        epoch = datetime(1601,1,1,tzinfo=timezone.utc)
        raw = (int((value-epoch).total_seconds())*10000000).to_bytes(8,'little')
        entry = SimpleNamespace(entry_type=0x0032,value_type=0x40,data=raw)
        record = SimpleNamespace(number_of_entries=1,get_entry=lambda _:entry)
        self.assertEqual(record_values(record,{0x0032})[0x0032],value)
        entry.data=b'bad'
        self.assertIsNone(record_values(record,{0x0032})[0x0032])

    def test_dsn_mdn_keep_structured_source_and_do_not_use_human_subject(self):
        r, = parse_report('', 'Final-Recipient: rfc822; dest@example.invalid\nAction: failed\nStatus: 5.1.1\nLast-Attempt-Date: invalid\n')
        self.assertEqual((r['evento'],r['fuente']),('DEVOLUCION','MIME_DSN_MDN'))
        self.assertIsNone(r['fecha_reporte_utc'])
        self.assertEqual(parse_report('Subject: Leido', 'Se entrego y leyo el correo'),[])

    def test_reenrichment_updates_existing_report_instead_of_inserting_again(self):
        repo=object.__new__(PstRepository)
        repo.one=Mock(return_value={'id_reporte':5});repo.execute=Mock();repo.insert=Mock()
        r=mapi_reports('REPORT.IPM.Note.DR',{},[{0x39fe:'dest@example.invalid',0x0c1b:'2.0.0'}])[0]
        value={'reportes':[r],'solicita_lectura':True,'solicita_entrega':None}
        repo.receipts(17,value);repo.receipts(17,value)
        repo.insert.assert_not_called()
        self.assertEqual(repo.one.call_count,2)
        self.assertTrue(any(RECEIPTS_VERSION in call.args[1] for call in repo.execute.call_args_list))


if __name__=='__main__':
    unittest.main()
