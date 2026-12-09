import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from azure.core.exceptions import ResourceNotFoundError
from pst.domain import PstRequest, PstFailure
from pst import service

DOCUMENT={'drive_id':'drive','item_id':'item','version_origen':'v1'}


class CloudEnrichmentTests(unittest.TestCase):
    def test_job_version_changes_without_changing_base_ingestion_identity(self):
        request=PstRequest(**DOCUMENT)
        self.assertNotEqual(request.job_id,request.legacy_job_id)
        self.assertEqual(request.job_id,PstRequest(**DOCUMENT).job_id)

    def test_completed_load_is_enriched_from_verified_legacy_blob_without_copy_or_register(self):
        repo=Mock()
        repo.known.return_value={'id_carga':7,'estado':'COMPLETA','tamano_bytes':4096,'sha256':'AA'}
        repo.receipt_progress.return_value={'recibos_pendientes':9}
        repo.body_progress.return_value={'cuerpos_pendientes':9}
        repo.all.return_value=[DOCUMENT]
        @contextmanager
        def repository():yield repo
        container=Mock()
        def blob(name):
            b=Mock()
            if name in (PstRequest(**DOCUMENT).job_id+'.pst',PstRequest(**DOCUMENT).receipts_job_id+'.pst'):
                b.get_blob_properties.side_effect=ResourceNotFoundError()
            else:
                b.get_blob_properties.return_value=SimpleNamespace(size=4096,metadata={'sha256':'aa'},etag='immutable')
            return b
        container.get_blob_client.side_effect=blob
        @contextmanager
        def staging(_):yield container
        with patch.dict('os.environ',{'PST_DRIVE_ID':'drive'}),patch('pst.service.identity'),patch('pst.service.Graph'),patch('pst.service.repository',repository),patch('pst.service.staging',staging),patch('pst.service.stage_file') as stage:
            result=service.prepare(DOCUMENT)
        self.assertTrue(result['recibos'])
        self.assertEqual((result['id_carga'],result['blob_etag']),(7,'immutable'))
        self.assertEqual(result['blob'],PstRequest(**DOCUMENT).legacy_job_id+'.pst')
        stage.assert_not_called();repo.register.assert_not_called()

    def test_enrichment_uses_existing_ids_and_never_inserts_messages(self):
        repo=MagicMock()
        repo.receipt_rows.return_value=[dict(id_mensaje=42,identificador_pst=123,indice_en_carpeta=0,
            ruta_indices='[0]',message_id='original',clase_mapi='IPM.Note',asunto='subject')]
        repo.receipt_progress.return_value={'recibos_total':1,'recibos_pendientes':0}
        repo.body_progress.return_value={'cuerpos_total':1,'cuerpos_pendientes':0}
        @contextmanager
        def repository():yield repo
        value=dict(identificador=123,message_id='original',clase='IPM.Note',asunto='subject',reportes=[])
        with patch('pst.service.repository',repository),patch('pst.service.identity'),patch('pst.service.staging'),patch('pst.service.open_pst'),patch('pst.service.evidence'),patch('pst.service.store_body',return_value={'version':'pst-text-v1','estado':'SIN_CUERPO'}),patch('pst.service.folder_at'),patch('pst.service.extract_message',return_value=value):
            result=service.process_batch({'id_carga':7,'recibos':True})
        self.assertTrue(result['terminado'])
        repo.receipt_batch.assert_called_once_with([(42,value)])
        repo.body_batch.assert_called_once_with([(42,value['cuerpo'])])
        repo.message.assert_not_called();repo.batch.assert_not_called();repo.register.assert_not_called()

    def test_wrong_element_never_updates_existing_messages(self):
        repo=MagicMock()
        repo.receipt_rows.return_value=[dict(id_mensaje=42,identificador_pst=123,indice_en_carpeta=0,
            ruta_indices='[0]',message_id='original',clase_mapi='IPM.Note',asunto='subject')]
        @contextmanager
        def repository():yield repo
        with patch('pst.service.repository',repository),patch('pst.service.identity'),patch('pst.service.staging'),patch('pst.service.open_pst'),patch('pst.service.evidence'),patch('pst.service.folder_at'),patch('pst.service.extract_message',return_value=dict(identificador=999)):
            with self.assertRaises(PstFailure):service.process_receipts({'id_carga':7})
        repo.receipt_batch.assert_not_called()
