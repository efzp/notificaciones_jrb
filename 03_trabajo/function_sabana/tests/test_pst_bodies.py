import gzip
import hashlib
import json
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock, patch

from azure.core.exceptions import ResourceExistsError
from pst.bodies import extract_body, store_body
from pst.domain import PstFailure
from pst.repository import PstRepository
from pst import service


def message(**values):
    return SimpleNamespace(get_record_set=lambda _:SimpleNamespace(number_of_entries=0),
        **dict({'plain_text_body':None,'html_body':None,'rtf_body':None},**values))


class BodyTests(unittest.TestCase):
    def test_formats_preserve_identifiers_and_remove_html_executable_style(self):
        samples = [message(plain_text_body=b'Cedula 1000003226\r\nDictamen'),
            message(html_body=b'<html><head><style>oculto</style></head><body><p>Cedula 1000003226</p><script>oculto</script><p>Dictamen</p></body></html>'),
            message(rtf_body=br'{\rtf1\ansi Cedula 1000003226\par Dictamen}')]
        for sample,fmt in zip(samples,('TEXTO','HTML','RTF')):
            result=extract_body(sample)
            self.assertEqual(result['estado'],'GUARDADO')
            self.assertEqual(result['formato'],fmt)
            self.assertIn('1000003226',result['texto'])
            self.assertNotIn('oculto',result['texto'])
            self.assertEqual(result['sha256_texto'],hashlib.sha256(result['texto'].encode()).hexdigest())

    def test_no_body_limit_and_corruption_are_not_saved_as_complete_text(self):
        self.assertEqual(extract_body(message())['estado'],'SIN_CUERPO')
        with patch.dict('os.environ',{'PST_BODY_MAX_RAW_BYTES':'1024'}):
            result=extract_body(message(plain_text_body=b'a'*1025))
        self.assertEqual(result['estado'],'LIMITE_EXCEDIDO')
        self.assertNotIn('texto',result)
        class Broken:
            get_record_set=lambda self,_:SimpleNamespace(number_of_entries=0)
            @property
            def plain_text_body(self):raise OSError('private body')
        self.assertEqual(extract_body(Broken())['estado'],'ERROR_LECTURA')

    def test_blob_document_is_compressed_and_sql_index_has_no_body(self):
        container=Mock(container_name='pst-evidencia')
        container.get_blob_client.return_value.upload_blob.return_value={'etag':'v1'}
        result=store_body(container,message(plain_text_body=b'Cedula 1000003226'),5,123)
        payload=container.get_blob_client.return_value.upload_blob.call_args.args[0]
        doc=json.loads(gzip.decompress(payload))
        self.assertEqual(doc['texto'],'Cedula 1000003226')
        self.assertEqual(doc['identificador_pst'],123)
        self.assertNotIn('texto',result)
        self.assertNotIn('1000003226',result['blob'])
        self.assertFalse(container.get_blob_client.return_value.upload_blob.call_args.kwargs['overwrite'])
        self.assertTrue(container.get_blob_client.return_value.upload_blob.call_args.kwargs['validate_content'])
        self.assertEqual(result['sha256_blob'],hashlib.sha256(payload).hexdigest())

    def test_retry_reuses_exact_blob_and_rejects_conflicting_existing_object(self):
        container=Mock(container_name='pst-evidencia')
        blob=container.get_blob_client.return_value
        blob.upload_blob.return_value={'etag':'v1'}
        first=store_body(container,message(plain_text_body=b'texto'),5,123)
        args=blob.upload_blob.call_args
        blob.upload_blob.side_effect=ResourceExistsError()
        blob.get_blob_properties.return_value=SimpleNamespace(size=len(args.args[0]),metadata=args.kwargs['metadata'],etag='v1')
        second=store_body(container,message(plain_text_body=b'texto'),5,123)
        self.assertEqual(first,second)
        blob.get_blob_properties.return_value.size+=1
        with self.assertRaisesRegex(PstFailure,'PST_CUERPO_BLOB_CONFLICTO'):
            store_body(container,message(plain_text_body=b'texto'),5,123)

    def test_storage_error_never_advances_new_ingestion_cursor(self):
        repo=MagicMock()
        repo.next_folder.return_value={'id_carpeta':3,'siguiente_indice':0,'elementos_reportados':1,'ruta_indices':'[]'}
        @contextmanager
        def repository():yield repo
        with patch('pst.service.repository',repository),patch('pst.service.identity'),patch('pst.service.staging'),patch('pst.service.open_pst'),patch('pst.service.evidence'),patch('pst.service.folder_at'),patch('pst.service.extract_message',return_value={'identificador':123}),patch('pst.service.store_body',side_effect=PstFailure('PST_CUERPO_STORAGE_NO_DISPONIBLE')):
            with self.assertRaises(PstFailure):service.process_batch({'id_carga':5})
        repo.batch.assert_not_called()

    def test_sql_serialization_whitelists_index_even_if_caller_supplies_text(self):
        repo=PstRepository.__new__(PstRepository)
        repo.execute=Mock();repo.cursor=Mock();repo.cursor.nextset.return_value=False
        repo.body_batch([(42,{'version':'pst-text-v1','estado':'SIN_CUERPO','texto':'SECRET_BODY'})])
        sql,params=repo.execute.call_args.args
        self.assertNotIn('SECRET_BODY',params[0])
        self.assertNotIn('texto',json.loads(params[0])[0])
        self.assertEqual(json.loads(params[0])[0]['id_mensaje'],42)
