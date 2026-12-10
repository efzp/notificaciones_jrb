"""Verifica solo lectura los 155 resultados del piloto desplegado."""
import json,sys
from pathlib import Path
from collections import Counter
from datetime import timedelta
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from terceros.database import connect
from cruce.features import local_date
from cruce.domain import RULE_VERSION

def main():
 expected=json.loads((ROOT/'resultados/piloto40_20261209/sin_reparto_90d/RESULTADO.json').read_text(encoding='utf-8'))['detalle']
 states={r['id_esperada']:r['estado'] for r in expected}
 con=connect('JRB')
 try:
  cur=con.cursor();cur.execute('SELECT id_esperada,estado_revision_notificacion,activo,version_regla_cruce,fecha_audiencia,fecha_envio_utc,fecha_entrega_utc,fecha_lectura_utc,id_mensaje_envio,id_mensaje_entrega,id_mensaje_lectura FROM notif.resultado_cruce_notificacion ORDER BY id_esperada;')
  names=[d[0] for d in cur.description];rows=[dict(zip(names,r)) for r in cur.fetchall()]
  assert len(rows)==155,'TOTAL_RESULTADOS_INESPERADO'
  actual={r['id_esperada']:r['estado_revision_notificacion'] for r in rows if r['activo']}
  differences=[{'id_esperada':eid,'esperado':state,'actual':actual.get(eid)} for eid,state in states.items() if actual.get(eid)!=state]
  assert set(actual)==set(states) and not differences,repr(differences)
  for r in rows:
   assert r['version_regla_cruce']==RULE_VERSION
   for field in ('fecha_envio_utc','fecha_entrega_utc','fecha_lectura_utc'):
    if r[field]:assert r['fecha_audiencia']<=local_date(r[field])<=r['fecha_audiencia']+timedelta(days=90)
  report=dict(resultados=len(rows),activos=len(actual),estados=dict(Counter(actual.values())),diferencias_piloto=differences,version=RULE_VERSION,ventanas_90_dias_validas=True)
  (ROOT/'resultados/VALIDACION_RESULTADOS_CRUCE_SQL_20261209.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
  print(json.dumps(report))
 finally:con.close()
if __name__=='__main__':main()
