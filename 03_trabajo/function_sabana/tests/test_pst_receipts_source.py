import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools.actualizar_recibos_pst import verified_file


class VerifiedSourceTests(unittest.TestCase):
    def repo(self):
        repo=Mock()
        repo.all.return_value=[dict(nombre='source.pst',drive_id='drive',item_id='item',version_origen='v1')]
        return repo

    def test_blob_size_and_ingestion_hash_must_match_before_opening(self):
        row=dict(id_contenido=1,tamano_bytes=4096,sha256='AA')
        for size,fingerprint in ((4095,'aa'),(4096,'bb'),(4096,None)):
            with self.subTest(size=size,fingerprint=fingerprint):
                container=Mock()
                container.get_blob_client.return_value.get_blob_properties.return_value=SimpleNamespace(
                    size=size,metadata={'sha256':fingerprint} if fingerprint else {},etag='etag')
                with patch('tools.actualizar_recibos_pst.open_pst') as opener:
                    with self.assertRaisesRegex(RuntimeError,'PST_BLOB_CONTENIDO_NO_COINCIDE'):
                        with verified_file(self.repo(),row,Path('.'),container):
                            self.fail('No debe aceptar un origen distinto')
                    opener.assert_not_called()

    def test_verified_blob_etag_is_passed_to_conditional_range_reader(self):
        container=Mock()
        container.get_blob_client.return_value.get_blob_properties.return_value=SimpleNamespace(
            size=4096,metadata={'sha256':'aa'},etag='verified-etag')
        observed=[]
        @contextmanager
        def reader(client,reference):
            observed.append(reference)
            yield 'native-file'
        with patch('tools.actualizar_recibos_pst.open_pst',reader):
            with verified_file(self.repo(),dict(id_contenido=1,tamano_bytes=4096,sha256='AA'),Path('.'),container) as (file,check):
                self.assertEqual(file,'native-file');check()
        self.assertEqual(observed[0]['blob_etag'],'verified-etag')
        self.assertEqual(observed[0]['bytes'],4096)
        self.assertTrue(observed[0]['blob'].startswith('pst-'))


if __name__=='__main__':
    unittest.main()
