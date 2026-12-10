"""Aplica permisos autorizados y prueba escrituras sinteticas con rollback."""
import json,sys,time,uuid
from pathlib import Path
from datetime import datetime,timedelta
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from terceros.database import connect
from sabana.database import SESSION_OPTIONS,sql_number
from cruce.repository import Repository

def main():
 con=connect('JRB',write=True);cur=con.cursor();r=Repository(con,time.monotonic()+1200)
 try:
  cur.execute(SESSION_OPTIONS)
  cur.execute((ROOT/'sql/21_permisos_motor_cruce.sql').read_text(encoding='utf-8'))
  while cur.nextset():pass
  cur.execute("EXECUTE AS USER='func-jrb-sabana-dev';")
  data=r.snapshot(dict(ids_esperadas=[159284],desde=None,hasta=None))
  assert data['ids']==[159284]
  e=r.expected(data['ids'])[0];contacts=r.contacts(data['ids'])
  run=dict(id_ejecucion=str(uuid.uuid4()),corte=data['corte'].isoformat(),huella_evidencia='a'*64,snapshot={'blob':'cruce/prueba-no-publicada','sha256':'a'*64})
  result=dict(estado='SIN_EVIDENCIA_LOCALIZADA',canal='CORREO',inicio='2026-06-01',fin='2026-08-30',etapa='PRUEBA',motivos=[],envios=[],entregas=[],lecturas=[],objeciones=[],devoluciones=[])
  cur.execute('BEGIN TRANSACTION;')
  assert r.save(e,contacts,result,run,SimpleNamespace())=='GUARDADO'
  assert r.save(e,contacts,result,run,SimpleNamespace())=='SIN_CAMBIOS'
  newer=dict(run,id_ejecucion=str(uuid.uuid4()),corte=(data['corte']+timedelta(seconds=1)).isoformat(),huella_evidencia='b'*64)
  assert r.save(e,contacts,result,newer,SimpleNamespace())=='GUARDADO'
  assert r.save(e,contacts,result,run,SimpleNamespace())=='SUPERADA'
  cur.execute('ROLLBACK TRANSACTION; REVERT;')
  count=cur.execute('SELECT COUNT_BIG(*) FROM notif.resultado_cruce_notificacion;').fetchone()[0]
  report=dict(permisos_aplicados=True,identidad='func-jrb-sabana-dev',mensajes=len(data['evidencia']['mensajes']),resultados_tras_rollback=count,pruebas=['snapshot','guardar','idempotencia','historia','rechazo_ejecucion_antigua','rollback'])
  (ROOT/'resultados/VALIDACION_SQL_MOTOR_CRUCE_20261209.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
  print(json.dumps(report))
 except Exception as e:
  print(json.dumps({'error':type(e).__name__,'sql':sql_number(e)}));raise
 finally:
  try:cur.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION; REVERT;')
  except Exception:pass
  r.close()
if __name__=='__main__':main()
