import asyncio,json,unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
import azure.functions as func
from cruce.domain import request,Failure,packed,unpack
from cruce.features import build,identities
from cruce.matching import Engine
from cruce.functions import start,status,orchestrate

def message(mid=1,**extra):
 return dict({'id_mensaje':mid,'clase_mapi':'IPM.Note','asunto':'NOTIFICACION PACIENTE CC 1000003226','envio_utc':'2026-06-05T15:00:00',
  'message_id':'<original>','nombre_remitente':'Notificaciones Sala3','remitente':'/O=JUNTA','representado':'/O=JUNTA','tipo_remitente':'EX','hash_texto_almacenado':'abc'},**extra)
def expected(**extra):return dict({'id_esperada':8,'cedula':'1000003226','fecha_audiencia':'2026-06-05','tipo_parte':'paciente','id_entidad':None,'entidad':None},**extra)
def engine(messages=None,body='Cedula 1000003226',events=None,refs=None,dest=None):
 mm=messages or [message()]
 return Engine(dict(mensajes=mm,destinatarios=dest or [{'id_mensaje':1,'tipo':1,'correo':'paciente@example.org'}],eventos=events or [],referencias=refs or []),[build(m,body if m['id_mensaje']==1 else 'Recibido') for m in mm])
CONTACT=[{'correo':'paciente@example.org','id_direccion':4}]

class RulesTests(unittest.TestCase):
 def test_identifiers_format_and_boundaries(self):
  self.assertIn('1000003226',identities('C.C. 1.000.003.226'))
  self.assertNotIn('1000003226',identities('910000032268'))
 def test_90_calendar_days_inclusive_in_bogota(self):
  # June5 +90=September3. 04:59UTC September4 is still September3 local.
  for when,positive in [('2026-09-04T04:59:00',True),('2026-09-04T05:00:00',False),('2026-06-05T04:59:00',False)]:
   result=engine([message(envio_utc=when)]).evaluate(expected(),CONTACT)
   self.assertEqual(result['estado']=='ENVIO_LOCALIZADO',positive)
 def test_reparto_is_not_required_and_foreign_subject_is_ambiguous(self):
  self.assertEqual(engine().evaluate(expected(),CONTACT)['estado'],'ENVIO_LOCALIZADO')
  result=engine([message(asunto='NOTIFICACION PACIENTE 1999999999')]).evaluate(expected(),CONTACT)
  self.assertEqual(result['estado'],'COINCIDENCIA_AMBIGUA')
 def test_different_smtp_is_never_automatically_accepted(self):
  result=engine().evaluate(expected(),[{'correo':'otro@example.org'}])
  self.assertEqual(result['estado'],'COINCIDENCIA_AMBIGUA')
 def test_platform_rule_is_scoped_to_arl(self):
  self.assertEqual(engine().evaluate(expected(tipo_parte='arl',id_entidad=15),CONTACT)['estado'],'REQUIERE_VALIDACION_PLATAFORMA')
  self.assertNotEqual(engine().evaluate(expected(tipo_parte='aseguradora',id_entidad=15),CONTACT)['estado'],'REQUIERE_VALIDACION_PLATAFORMA')
 def test_wrong_institution_role_does_not_receive_credit(self):
  m=message(asunto='NOTIFICACION AFP - ALFA ASEGURADORA')
  e=expected(tipo_parte='arl',id_entidad=19,entidad='SEGUROS BOLIVAR ARL')
  r=engine([m],body='Cedula 1000003226. Tabla: ARL BOLIVAR').evaluate(e,CONTACT)
  self.assertEqual(r['estado'],'COINCIDENCIA_AMBIGUA')
  self.assertIn('ENCABEZADO_DIRIGIDO_A_OTRO_ROL',r['motivos'])
 def test_read_receipt_does_not_invent_delivery(self):
  event=dict(id_reporte=5,id_aviso=2,id_mensaje_original=1,estado_vinculo='VINCULADA',destinatario_confirmado=True,correo_afectado='paciente@example.org',fecha_reporte_utc='2026-06-06T15:00:00',evento='LECTURA')
  r=engine([message(),message(2,clase_mapi='REPORT.IPM.Note.IPNRN',message_id='<read>')],events=[event]).evaluate(expected(),CONTACT)
  self.assertEqual(r['estado'],'LECTURA_REPORTADA');self.assertEqual(r['entregas'],[])
 def test_identity_objection_overrides_a_positive_send(self):
  original=message();reply=message(2,message_id='<reply>',remitente='paciente@example.org',tipo_remitente='SMTP',envio_utc='2026-06-06T15:00:00')
  data=dict(mensajes=[original,reply],destinatarios=[dict(id_mensaje=1,tipo=1,correo='paciente@example.org')],referencias=[dict(id_mensaje=2,valor_texto='<original>')],eventos=[])
  r=Engine(data,[build(original,'1000003226'),build(reply,'No soy ese paciente')]).evaluate(expected(),CONTACT)
  self.assertEqual(r['estado'],'COINCIDENCIA_AMBIGUA');self.assertEqual(r['objeciones'],[2])
 def test_delivery_to_internal_cc_never_credits_patient(self):
  event=dict(id_reporte=5,id_aviso=2,id_mensaje_original=1,estado_vinculo='VINCULADA',destinatario_confirmado=True,correo_afectado='interno@juntaregionalbogota.co',fecha_reporte_utc='2026-06-06T15:00:00',evento='ENTREGA')
  r=engine([message(),message(2,clase_mapi='REPORT.IPM.Note.DR')],events=[event]).evaluate(expected(),CONTACT)
  self.assertEqual(r['estado'],'ENVIO_LOCALIZADO');self.assertEqual(r['entregas'],[])
 def test_receipt_after_window_does_not_raise_state(self):
  event=dict(id_reporte=5,id_aviso=2,id_mensaje_original=1,estado_vinculo='VINCULADA',destinatario_confirmado=True,correo_afectado='paciente@example.org',fecha_reporte_utc='2026-10-01T15:00:00',evento='LECTURA')
  r=engine([message(),message(2,clase_mapi='REPORT.IPM.Note.IPNRN')],events=[event]).evaluate(expected(),CONTACT)
  self.assertEqual(r['estado'],'ENVIO_LOCALIZADO')
 def test_explicit_different_audience_remains_ambiguous(self):
  r=engine([message(asunto='NOTIFICACION PACIENTE 1000003226 AUD 15-JULIO-2026')]).evaluate(expected(),CONTACT)
  self.assertEqual(r['estado'],'COINCIDENCIA_AMBIGUA');self.assertIn('AUDIENCIA_DISTINTA_EN_CONTEXTO',r['motivos'])

class DurableTests(unittest.TestCase):
 def test_persisted_cursor_and_counts_flow_to_final_activity(self):
  from unittest.mock import Mock
  state={'run':{'total':2},'fase':'CRUCE','cursor':0,'index':{'blob':'ref'},'stats':{'procesadas':0,'guardados':0,'sin_cambios':0,'omitidas':0,'estados':{}}}
  ctx=Mock();ctx.get_input.return_value=state;ctx.call_activity_with_retry.side_effect=lambda name,*args:name
  flow=orchestrate(ctx);self.assertEqual(next(flow),'CruceProcesarLote')
  step={'cursor':2,'terminado':True,'guardados':2,'sin_cambios':0,'omitidas':0,'estados':{'ENVIO_LOCALIZADO':2}}
  self.assertEqual(flow.send(step),'CruceFinalizar')
  self.assertEqual(state['stats']['procesadas'],2)
  with self.assertRaises(StopIteration):flow.send({'estado':'COMPLETA'})

class IntegrityTests(unittest.TestCase):
 def test_gzip_is_downloaded_as_stored_before_hash_validation(self):
  import hashlib
  from unittest.mock import Mock
  from cruce import storage
  container=Mock();blob=container.get_blob_client.return_value
  raw=packed({'prueba':True})
  blob.get_blob_properties.return_value=SimpleNamespace(size=len(raw),etag='etag')
  blob.download_blob.return_value.readall.return_value=raw
  result=storage.read(container,dict(blob='cruce/prueba.json.gz',sha256=hashlib.sha256(raw).hexdigest()))
  self.assertEqual(result,{'prueba':True})
  self.assertIs(blob.download_blob.call_args.kwargs['decompress'],False)
 def test_corrupt_blob_cannot_become_no_evidence(self):
  from unittest.mock import Mock
  from cruce import storage
  from cruce.domain import Failure
  container=Mock();blob=container.get_blob_client.return_value
  blob.get_blob_properties.return_value=SimpleNamespace(size=4,etag='etag')
  blob.download_blob.return_value.readall.return_value=b'bad!'
  with self.assertRaisesRegex(Failure,'HUELLA_OBJETO_DISTINTA'):
   storage.read(container,dict(blob='cruce/prueba.json.gz',sha256='a'*64))
 def test_index_cannot_mix_engine_versions(self):
  from cruce.service import load_snapshot
  from cruce.domain import Failure
  with self.assertRaisesRegex(Failure,'VERSION_CAMBIO'):
   load_snapshot({'regla':'version-anterior','indice':'version-anterior'})

class HttpTests(unittest.TestCase):
 def test_scope_defaults_to_all_active(self):
  r=request({});self.assertEqual(r['modo'],'COMPLETO');self.assertIsNone(r['ids_esperadas'])
 def test_input_cannot_choose_blob_account_window_or_sql(self):
  for data in ({'url':'https://example.org'},{'dias':999},{'ids_esperadas':[1,1]},{'simular':'yes'}):
   with self.assertRaises(Exception):request(data)
 def test_start_is_fast_and_requires_no_sql_or_storage(self):
  client=SimpleNamespace(get_status=AsyncMock(return_value=None),start_new=AsyncMock())
  req=func.HttpRequest(method='POST',url='https://app/api/notificaciones/cruces',body=b'{"simular":true}')
  fn=start._function.get_user_function().__wrapped__
  with patch('cruce.service.prepare') as prep:result=asyncio.run(fn(req,client))
  self.assertEqual(result.status_code,202);client.start_new.assert_awaited_once();prep.assert_not_called()
 def test_invalid_status_id_never_reaches_durable(self):
  client=SimpleNamespace(get_status=AsyncMock())
  req=func.HttpRequest(method='GET',url='https://app/api/notificaciones/cruces/x',route_params={'job':'../x'},body=b'')
  result=asyncio.run(status._function.get_user_function().__wrapped__(req,client))
  self.assertEqual(result.status_code,400);client.get_status.assert_not_awaited()
 def test_packed_data_roundtrip(self):self.assertEqual(unpack(packed({'ids':[1,2]})),{'ids':[1,2]})

if __name__=='__main__':unittest.main()
