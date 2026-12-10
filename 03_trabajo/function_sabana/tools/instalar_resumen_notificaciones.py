"""Valida el resumen con rollback y opcionalmente instala solo el procedimiento."""
import argparse,json,re,sys,hashlib,uuid
from datetime import datetime,timedelta
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from terceros.database import connect
from sabana.database import SESSION_OPTIONS,sql_number

SQL=ROOT/'sql/22_resumen_notificaciones_paciente.sql'
NAME='rep.consultar_resumen_notificaciones_paciente'
REPORT=ROOT/'resultados/VALIDACION_RESUMEN_NOTIFICACIONES_20261210.json'

def install(cur):
 for batch in re.split(r'(?im)^\s*GO\s*$',SQL.read_text(encoding='utf-8')):
  if batch.strip():
   cur.execute(batch)
   while cur.nextset():pass

def call(cur,suffix='',args=()):
 cur.execute('EXEC '+NAME+' '+suffix+';',args)
 names=[d[0] for d in cur.description];data=[dict(zip(names,row)) for row in cur.fetchall()]
 while cur.nextset():pass
 return data

def counts(cur):
 return list(cur.execute('SELECT (SELECT COUNT_BIG(*) FROM core.caso),(SELECT COUNT_BIG(*) FROM notif.esperada),(SELECT COUNT_BIG(*) FROM notif.resultado_cruce_notificacion),(SELECT COUNT_BIG(*) FROM mail.mensaje);').fetchone())

def validate():
 con=connect('JRB',write=True);cur=con.cursor();checks=[]
 try:
  cur.execute(SESSION_OPTIONS)
  before=counts(cur);original=cur.execute('SELECT OBJECT_DEFINITION(OBJECT_ID(?));',NAME).fetchone()[0]
  cur.execute('SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION;')
  install(cur);install(cur);checks.append('ddl_repetible')
  data=call(cur,"@desde='20260601',@hasta='20260801'")
  assert len({x['id_caso'] for x in data})==len(data)
  detail=[v for x in data for v in json.loads(x['detalle_entidades_json']) if v['id_esperada'] is not None]
  current=cur.execute("SELECT e.id_esperada,COALESCE(r.estado_revision_notificacion,'SIN_CRUZAR') FROM notif.esperada e JOIN core.caso c ON c.id_caso=e.id_caso LEFT JOIN notif.resultado_cruce_notificacion r ON r.id_esperada=e.id_esperada AND r.activo=1 WHERE e.activo=1 AND c.fecha_audiencia>='20260601' AND c.fecha_audiencia<'20260801';").fetchall()
  assert {v['id_esperada']:v['estado'] for v in detail}==dict(current)
  assert len(detail)==len(current)==sum(x['total_esperadas'] for x in data)
  checks.extend(['una_fila_por_caso','todas_las_entidades_sin_duplicar','estados_individuales_contra_sql'])
  for x in data:
   ds=json.loads(x['detalle_entidades_json']);real=[v for v in ds if v['id_esperada'] is not None]
   positive=sum(v['estado'] in ('ENVIO_LOCALIZADO','ENTREGA_REPORTADA','LECTURA_REPORTADA') for v in real)
   assert x['total_con_evidencia_atribuible']==positive
   assert x['total_obligaciones_pendientes']==len(real)-positive
   if x['evidencia_para_todas_las_obligaciones']:
    assert real and len(real)==positive and not x['total_roles_sin_generar'] and not x['total_roles_revision_aplicabilidad']
   for v in ds:
    if v['id_esperada'] is None and v['estado'].startswith('NO_APLICA'):assert v['evidencia_atribuible'] is False
   assert x['total_oportunas']==sum(v['temporalidad_envio']=='OPORTUNA' for v in real)
   assert x['total_extemporaneas']==sum(v['temporalidad_envio']=='EXTEMPORANEA' for v in real)
   assert x['total_oportunas']+x['total_extemporaneas']+x['total_revision_temporalidad']==positive
   assert all('=' not in x[k] for k in ('paciente','eps','afp','arl','aseguradoras','empleador'))
  checks.extend(['pendientes_no_son_cumplimiento','no_aplica_no_inventa_envios','plataforma_sigue_pendiente'])
  sample=data[0];bycc=call(cur,'@cedula=?,@incluir_detalle=0',(sample['cedula'],))
  assert bycc and all(x['cedula']==sample['cedula'] and x['detalle_entidades_json'] is None for x in bycc)
  bycase=call(cur,'@id_caso=?',(sample['id_caso'],));assert len(bycase)==1
  pending=call(cur,"@desde='20260601',@hasta='20260801',@solo_pendientes=1,@incluir_detalle=0")
  assert {x['id_caso'] for x in pending}=={x['id_caso'] for x in data if x['total_obligaciones_pendientes'] or x['total_roles_sin_generar'] or x['total_roles_revision_aplicabilidad'] or x['total_extemporaneas'] or x['total_revision_temporalidad']}
  checks.append('filtros_cedula_caso_pendientes_detalle')
  checks.extend(['estatus_por_parte_sin_repetir_entidades','temporales_conservan_toda_evidencia'])
  # Fixture reversible: misma cedula, dos audiencias y varias aseguradoras con estados distintos.
  seed='PRUEBA_RESUMEN_'+uuid.uuid4().hex[:12]
  fixture=[]
  for day in ('2026-06-04','2026-07-01'):
   fixture.append(cur.execute('INSERT core.caso(sala,fecha_audiencia,reparto_paciente,identificacion_paciente) OUTPUT inserted.id_caso VALUES(1,?,?,?);',day,seed,'999999999991').fetchone()[0])
  entities=[r[0] for r in cur.execute('SELECT TOP(2) id_entidad FROM core.entidad ORDER BY id_entidad;')]
  expected=[]
  for cid,role,entity in [(fixture[0],'paciente',None),(fixture[0],'aseguradora',entities[0]),(fixture[0],'aseguradora',entities[1]),(fixture[0],'arl',15),(fixture[1],'paciente',None)]:
   expected.append(cur.execute('INSERT notif.esperada(id_caso,tipo_parte,id_entidad) OUTPUT inserted.id_esperada VALUES(?,?,?);',cid,role,entity).fetchone()[0])
  mid=cur.execute('SELECT TOP(1) id_mensaje FROM mail.mensaje ORDER BY id_mensaje;').fetchone()[0]
  for eid,state,channel,message in [(expected[1],'ENVIO_LOCALIZADO','CORREO',mid),(expected[2],'SIN_EVIDENCIA_LOCALIZADA','CORREO',None),(expected[3],'REQUIERE_VALIDACION_PLATAFORMA','PLATAFORMA_PROPIA',None)]:
   cur.execute('INSERT notif.resultado_cruce_notificacion(id_esperada,id_ejecucion,estado_revision_notificacion,canal,metodo_validacion,version_regla_cruce,envio_localizado,id_mensaje_envio) VALUES(?,?,?,?,?,?,?,?);',eid,str(uuid.uuid4()),state,channel,'REGLAS','prueba-resumen-reversible',message is not None,message)
  fixture_rows=call(cur,"@cedula=N'999999999991',@desde='20260601',@hasta='20260801',@id_calendario=1")
  assert {x['id_caso'] for x in fixture_rows}==set(fixture)
  x=next(x for x in fixture_rows if x['id_caso']==fixture[0]);j=json.loads(x['detalle_entidades_json'])
  assert x['total_esperadas']==4 and x['total_cruzadas']==3 and x['total_obligaciones_pendientes']==3
  assert x['total_plataforma']==1 and x['total_sin_cruzar']==1 and not x['evidencia_para_todas_las_obligaciones']
  assert {v['estado'] for v in j if v['tipo_parte']=='aseguradora'}=={'ENVIO_LOCALIZADO','SIN_EVIDENCIA_LOCALIZADA'}
  assert x['aseguradoras']=='PARCIAL' and not x['condicion_aseguradoras'] and not x['condicion_aseguradoras_extemporaneo']
  assert str(x['fecha_limite_notificacion'])=='2026-06-10'
  cur.execute("UPDATE notif.resultado_cruce_notificacion SET fecha_envio_utc='2026-06-11T04:59:00' WHERE id_esperada=?;",expected[1])
  edge=call(cur,'@id_caso=?,@id_calendario=1',(fixture[0],))[0]
  info={v['id_esperada']:v for v in json.loads(edge['detalle_entidades_json']) if v['id_esperada']}
  assert info[expected[1]]['temporalidad_envio']=='OPORTUNA' and info[expected[1]]['dias_habiles_a_envio']==3
  cur.execute("UPDATE notif.resultado_cruce_notificacion SET estado_revision_notificacion='ENVIO_LOCALIZADO',envio_localizado=1,id_mensaje_envio=?,fecha_envio_utc='2026-06-11T05:00:00' WHERE id_esperada=?;",mid,expected[2])
  mixed=call(cur,'@id_caso=?,@id_calendario=1',(fixture[0],))[0]
  assert mixed['aseguradoras']=='ENVIO_LOCALIZADO' and not mixed['condicion_aseguradoras'] and mixed['condicion_aseguradoras_extemporaneo']
  assert mixed['total_oportunas']==1 and mixed['total_extemporaneas']==1
  assert 'ASEGURADORAS' not in (mixed['no_cumplimiento_revision_manual'] or '')
  assert 'ARL' in mixed['no_cumplimiento_revision_manual'] and 'PACIENTES' in mixed['no_cumplimiento_revision_manual']
  cur.execute("UPDATE notif.resultado_cruce_notificacion SET detalle_revision_json=N'{\"envios\":[],\"envios_total\":13}' WHERE id_esperada=?;",expected[2])
  uncertain=call(cur,'@id_caso=?,@id_calendario=1',(fixture[0],))[0]
  assert uncertain['condicion_aseguradoras_extemporaneo'] is None and uncertain['total_revision_temporalidad']==1
  # Caso real sin pendientes de evidencia: todas las partes oportunas, luego todas con envio tardio.
  complete=next(v for v in data if v['evidencia_para_todas_las_obligaciones'])
  limit=complete['fecha_limite_notificacion'];timely=datetime.combine(limit,datetime.min.time())+timedelta(days=1,hours=4,minutes=59)
  cur.execute("UPDATE r SET fecha_envio_utc=?,detalle_revision_json=N'{\"envios\":[],\"envios_total\":0}',fecha_entrega_utc=DATEADD(day,30,?) FROM notif.resultado_cruce_notificacion r JOIN notif.esperada e ON e.id_esperada=r.id_esperada WHERE r.activo=1 AND e.activo=1 AND e.id_caso=?;",timely,timely,complete['id_caso'])
  ontime=call(cur,'@id_caso=?',(complete['id_caso'],))[0]
  assert ontime['cumplimiento_total'] and not ontime['cumplimiento_extemporaneo'] and ontime['no_cumplimiento_revision_manual'] is None
  cur.execute('UPDATE r SET fecha_envio_utc=DATEADD(minute,1,fecha_envio_utc) FROM notif.resultado_cruce_notificacion r JOIN notif.esperada e ON e.id_esperada=r.id_esperada WHERE r.activo=1 AND e.activo=1 AND e.id_caso=?;',complete['id_caso'])
  late=call(cur,'@id_caso=?',(complete['id_caso'],))[0]
  assert not late['cumplimiento_total'] and late['cumplimiento_extemporaneo'] and late['no_cumplimiento_revision_manual'] is None
  assert late['estado_resumen']=='EVIDENCIA_COMPLETA_CON_EXTEMPORANEIDAD'
  checks.extend(['tres_habiles_excluyen_festivo_y_fin_semana','limite_inclusivo_y_hora_bogota','multiples_entidades_oportunas_y_tardias',
   'resumen_no_cumplimiento_por_parte','detalle_limitado_no_inventa_extemporaneidad','acuse_tardio_no_cambia_envio_oportuno','cumplimiento_total_y_extemporaneo_excluyentes'])
  checks.extend(['misma_cedula_dos_audiencias_separadas','varias_aseguradoras_no_se_ocultan','esperada_sin_cruce_no_se_confunde_con_sin_evidencia'])
  cur.execute('ROLLBACK TRANSACTION;')
  assert counts(cur)==before
  assert cur.execute('SELECT OBJECT_DEFINITION(OBJECT_ID(?));',NAME).fetchone()[0]==original
  checks.append('rollback_fuentes_y_ddl_intactos')
  return dict(pruebas=checks,casos_junio_julio=len(data),esperadas_junio_julio=len(detail),estados=dict(Counter(v['estado'] for v in detail)),
   oportunas=sum(x['total_oportunas'] for x in data),extemporaneas=sum(x['total_extemporaneas'] for x in data),revision_temporalidad=sum(x['total_revision_temporalidad'] for x in data),conteos_fuente=before)
 finally:
  try:cur.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;')
  finally:cur.close();con.close()

def apply():
 con=connect('JRB',write=True);cur=con.cursor()
 try:
  cur.execute(SESSION_OPTIONS);before=counts(cur)
  previous=cur.execute('SELECT OBJECT_DEFINITION(OBJECT_ID(?));',NAME).fetchone()[0]
  if previous:
   backup=ROOT/'resultados/RESPALDO_RESUMEN_ANTES_AJUSTE_20261210.sql'
   if not backup.exists():backup.write_text(previous,encoding='utf-8')
  cur.execute('BEGIN TRANSACTION;');install(cur);cur.execute('COMMIT TRANSACTION;')
  assert counts(cur)==before
  data=call(cur,"@desde='20260601',@hasta='20260801',@incluir_detalle=0")
  return dict(procedimiento=NAME,instalado=True,casos=len(data),esperadas=sum(x['total_esperadas'] for x in data),
   oportunas=sum(x['total_oportunas'] for x in data),extemporaneas=sum(x['total_extemporaneas'] for x in data),
   cumplimiento_total=sum(x['cumplimiento_total'] is True for x in data),cumplimiento_extemporaneo=sum(x['cumplimiento_extemporaneo'] is True for x in data),
   estados_resumen=dict(Counter(x['estado_resumen'] for x in data)),tablas_nuevas=0,cambios_resultados=0)
 finally:
  try:cur.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;')
  finally:cur.close();con.close()

if __name__=='__main__':
 parser=argparse.ArgumentParser();mode=parser.add_mutually_exclusive_group();mode.add_argument('--aplicar',action='store_true');mode.add_argument('--instalar-validado',action='store_true');args=parser.parse_args()
 report={'sha256_sql':hashlib.sha256(SQL.read_bytes()).hexdigest()}
 try:
  if args.instalar_validado:
   prior=json.loads(REPORT.read_text(encoding='utf-8'))
   assert prior['sha256_sql']==report['sha256_sql'] and 'validacion' in prior and 'error' not in prior,'FALTA_VALIDACION_DEL_MISMO_SQL'
   report['validacion']=prior['validacion']
  else:report['validacion']=validate()
  if args.aplicar or args.instalar_validado:report['instalacion']=apply()
  REPORT.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8');print(json.dumps(report,ensure_ascii=True))
 except Exception as e:
  report['error']={'tipo':type(e).__name__,'sql':sql_number(e)}
  if isinstance(e,AssertionError):report['error']['validacion']=str(e)
  REPORT.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report['error']));raise
