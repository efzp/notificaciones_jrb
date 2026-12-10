"""Genera la vista de la cohorte fija reutilizando las expresiones del resumen validado."""
import json,re,sys,hashlib,argparse,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from terceros.database import connect
from tools.instalar_resumen_notificaciones import SESSION_OPTIONS,counts
OUT=ROOT/'resultados/prioritarios100_20261210'
SQL=ROOT/'sql/23_vista_100_pacientes_prioritarios.sql'
VIEW='rep.vw_100_pacientes_prioritarios_junio_julio_2026'

def generate():
 s=json.loads((OUT/'seleccion.json').read_text(encoding='utf-8'))
 source=(ROOT/'sql/22_resumen_notificaciones_paciente.sql').read_text(encoding='utf-8')
 pieces=re.findall(r'(?ms)^  SELECT .*?;(?=\n|$)',source)
 ctes=[];seen=[];final=None
 values=',\n '.join(f"({r['orden_seleccion']},{r['id_caso']})" for r in s['seleccion'])
 ctes.append('v_seleccion AS (SELECT x.orden_seleccion,x.id_caso_priorizado FROM (VALUES\n '+values+'\n )x(orden_seleccion,id_caso_priorizado))')
 for block in pieces:
  found=re.search(r'\bINTO #(\w+)\b',block)
  if found:
   name=found[1];seen.append(name)
   if name=='casos':
    block="""SELECT s.orden_seleccion,s.id_caso_priorizado,c.id_caso,c.identificacion_paciente AS cedula,c.fecha_audiencia,c.sala,c.reparto_paciente
 FROM v_seleccion s JOIN core.caso base ON base.id_caso=s.id_caso_priorizado
 JOIN core.caso c ON c.identificacion_paciente=base.identificacion_paciente
 WHERE c.fecha_audiencia>='20260601' AND c.fecha_audiencia<'20260801'
 AND (EXISTS(SELECT 1 FROM notif.esperada e WHERE e.id_caso=c.id_caso AND e.activo=1)
  OR EXISTS(SELECT 1 FROM ing.fila_origen f JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
   JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga WHERE f.id_caso=c.id_caso))"""
   else:block=re.sub(r'\bINTO #'+name+r'\b','',block).strip().removesuffix(';')
   block=re.sub(r'#(\w+)',r'v_\1',block).replace('@id_calendario','NULL')
   ctes.append('v_'+name+' AS (\n'+block+'\n)')
  elif block.startswith('  SELECT c.id_caso,c.cedula'):
   block=block.replace('SELECT c.id_caso,c.cedula','SELECT c.orden_seleccion,c.id_caso_priorizado,c.id_caso,c.cedula',1)
   begin=block.index('   CASE WHEN @incluir_detalle=1 THEN (SELECT')
   end=block.index('END AS detalle_entidades_json',begin)+len('END AS detalle_entidades_json')
   block=block[:begin]+'   CONVERT(nvarchar(max),NULL) AS detalle_entidades_json'+block[end:]
   block=block.split('\n  ORDER BY c.fecha_audiencia',1)[0]
   block=block.replace('@incluir_detalle','0').replace('@solo_pendientes','0')
   final=re.sub(r'#(\w+)',r'v_\1',block).strip()
 assert len(seen)==13,(len(seen),seen)
 assert final and '@' not in '\n'.join(ctes+[final])
 ctes.append('v_salida AS (\n'+final+'\n)')
 text="""/* Cohorte FIJA de100cedulas seleccionada el10dic2026 para junio/julio2026.
   Prioridad: paciente pendiente, menos partes oportunas, menos resueltas,
   mas pendientes; desempate audiencia/cedula/id_caso. NO_APLICA no aumenta cumplidas.
   Incluye TODOS sus casos del periodo; estados y condiciones se consultan en vivo.
   Sin nuevas tablas ni cambios en datos. No vuelve a seleccionar otros pacientes.
   Expresiones derivadas del procedimiento de resumen; conservar su equivalencia.
*/
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
IF DB_NAME()<>N'sqldb-jrb-sabana-dev' THROW 52300,N'Base incorrecta.',1;
GO
CREATE OR ALTER VIEW """+VIEW+'\nAS\nWITH '+',\n'.join(ctes)+"""
SELECT r.*,
 a.condiciones_aplicables,a.condiciones_cumplidas,a.condiciones_resueltas,
 a.condiciones_aplicables-a.condiciones_resueltas AS condiciones_pendientes,
 CONVERT(datetime2(3),'"""+s['corte_utc']+"""') AS fecha_corte_seleccion_utc
FROM v_salida r
CROSS APPLY(SELECT
 SUM(CASE WHEN x.estado NOT LIKE 'NO_APLICA%' THEN 1 ELSE 0 END) AS condiciones_aplicables,
 SUM(CASE WHEN x.estado NOT LIKE 'NO_APLICA%' AND x.condicion=1 THEN 1 ELSE 0 END) AS condiciones_cumplidas,
 SUM(CASE WHEN x.estado NOT LIKE 'NO_APLICA%' AND (x.condicion=1 OR x.extemporanea=1) THEN 1 ELSE 0 END) AS condiciones_resueltas
 FROM (VALUES(r.paciente,r.condicion_pacientes,r.condicion_pacientes_extemporaneo),
  (r.eps,r.condicion_eps,r.condicion_eps_extemporaneo),(r.afp,r.condicion_afp,r.condicion_afp_extemporaneo),
  (r.arl,r.condicion_arl,r.condicion_arl_extemporaneo),(r.aseguradoras,r.condicion_aseguradoras,r.condicion_aseguradoras_extemporaneo),
  (r.empleador,r.condicion_empleador,r.condicion_empleador_extemporaneo))x(estado,condicion,extemporanea)
)a;
"""
 SQL.write_text(text,encoding='utf-8')
 return s

def ddl(cur):
 for block in re.split(r'(?im)^\s*GO\s*$',SQL.read_text(encoding='utf-8')):
  if block.strip():
   cur.execute(block)
   while cur.nextset():pass

def query(cur):
 cur.execute('SELECT * FROM '+VIEW+' ORDER BY orden_seleccion,fecha_audiencia,id_caso;')
 names=[d[0] for d in cur.description]
 return [dict(zip(names,r)) for r in cur.fetchall()]

def validate(s):
 con=connect('JRB',write=True);cur=con.cursor()
 try:
  cur.execute(SESSION_OPTIONS);before=counts(cur)
  original=cur.execute('SELECT OBJECT_DEFINITION(OBJECT_ID(?));',VIEW).fetchone()[0]
  cur.execute('SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION;')
  ddl(cur);ddl(cur);started=time.monotonic();data=query(cur);elapsed=time.monotonic()-started
  assert len({r['cedula'] for r in data})==100
  assert {r['id_caso'] for r in data}=={r['id_caso'] for r in s['casos_seleccionados']}
  expected={r['id_caso']:r for r in s['casos_seleccionados']}
  fields=['paciente','eps','afp','arl','aseguradoras','empleador','total_esperadas','total_con_evidencia_atribuible',
   'condiciones_aplicables','condiciones_cumplidas','condiciones_resueltas','condiciones_pendientes','cumplimiento_total',
   'cumplimiento_extemporaneo','no_cumplimiento_revision_manual','resumen_no_cumplimiento','total_oportunas','total_extemporaneas']
  differences=[{'caso':r['id_caso'],'campo':f} for r in data for f in fields if r[f]!=expected[r['id_caso']][f]]
  assert not differences,repr(differences[:10])
  cur.execute('ROLLBACK TRANSACTION;')
  assert counts(cur)==before and cur.execute('SELECT OBJECT_DEFINITION(OBJECT_ID(?));',VIEW).fetchone()[0]==original
  return dict(pacientes=100,casos=len(data),diferencias_con_procedimiento=differences,segundos_consulta=round(elapsed,2),
   pruebas=['ddl_repetible','100_cedulas_distintas','todos_los_casos_del_periodo','condiciones_contra_procedimiento','no_aplica_no_suma_cumplidas','rollback_sin_cambios'])
 finally:
  try:cur.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;')
  finally:cur.close();con.close()

def apply():
 con=connect('JRB',write=True);cur=con.cursor()
 try:
  cur.execute(SESSION_OPTIONS);before=counts(cur)
  cur.execute('BEGIN TRANSACTION;');ddl(cur);cur.execute('COMMIT TRANSACTION;')
  data=query(cur);assert len({r['cedula'] for r in data})==100 and before==counts(cur)
  (OUT/'vista_validada.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
  return dict(vista=VIEW,instalada=True,pacientes=100,casos=len(data),cambios_datos=0)
 finally:cur.close();con.close()

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--aplicar',action='store_true');args=p.parse_args()
 s=generate();report=dict(sha256_sql=hashlib.sha256(SQL.read_bytes()).hexdigest(),validacion=validate(s))
 if args.aplicar:report['instalacion']=apply()
 (OUT/'VALIDACION_VISTA.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
 print(json.dumps(report,ensure_ascii=True))
