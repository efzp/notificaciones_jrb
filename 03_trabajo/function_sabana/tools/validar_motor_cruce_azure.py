"""Prueba acotada de Azure; mantiene la clave de Function solo en memoria."""
import argparse,json,subprocess,time,uuid,sys
from pathlib import Path
import requests
ROOT=Path(__file__).resolve().parents[1]
BASE='https://func-jrb-sabana-dev-cjbufggmhqf3ane9.westus2-01.azurewebsites.net/api/notificaciones/cruces'
SUB='84e56f9e-b50d-4e86-9ac1-5baef9df3467'
EXPECTED={'ENVIO_LOCALIZADO':40,'ENTREGA_REPORTADA':7,'COINCIDENCIA_AMBIGUA':30,'SIN_EVIDENCIA_LOCALIZADA':67,'REQUIERE_VALIDACION_PLATAFORMA':11}

def main():
 p=argparse.ArgumentParser();p.add_argument('fase',choices=['simulacion','guardar','incremental']);p.add_argument('--job');args=p.parse_args()
 reportpath=ROOT/f'resultados/VALIDACION_AZURE_CRUCE_{args.fase.upper()}_20261209.json'
 if args.fase!='simulacion':
  previous=json.loads((ROOT/'resultados/VALIDACION_AZURE_CRUCE_SIMULACION_20261209.json').read_text())
  assert previous['estado']=='Completed' and previous['resultado']['estados']==EXPECTED,'SIMULACION_NO_COINCIDE'
 s=json.loads((ROOT/'resultados/piloto40_20261209/snapshot.json').read_text(encoding='utf-8'))
 ids=sorted(e['id_esperada'] for e in s['esperadas']);assert len(ids)==155
 key=subprocess.run(['az.cmd','functionapp','keys','list','--subscription',SUB,'-g','rg-jrb-sabana-dev','-n','func-jrb-sabana-dev','--query','functionKeys.default','-o','tsv'],capture_output=True,text=True,check=True).stdout.strip()
 assert key and '\n' not in key
 session=requests.Session();session.headers['x-functions-key']=key
 if args.job:job=args.job
 else:
  body=dict(modo='INCREMENTAL' if args.fase=='incremental' else 'COMPLETO',ids_esperadas=ids,simular=args.fase=='simulacion',id_solicitud=str(uuid.uuid4()))
  response=session.post(BASE,json=body,timeout=90)
  if response.status_code!=202:print(json.dumps({'http':response.status_code,'respuesta':response.text[:500]}));sys.exit(1)
  job=response.json()['id_seguimiento']
  print(json.dumps({'fase':args.fase,'job':job,'alcance':len(ids)}),flush=True)
 deadline=time.monotonic()+3600
 previous=None
 while time.monotonic()<deadline:
  try:
   response=session.get(BASE+'/'+job,timeout=40)
   if response.status_code!=200:print(json.dumps({'http':response.status_code}),flush=True);time.sleep(15);continue
   result=response.json();reportpath.write_text(json.dumps(result,indent=2),encoding='utf-8')
   progress=json.dumps(result,sort_keys=True)
   if progress!=previous:print(progress,flush=True);previous=progress
   if result['estado'] in ('Completed','Failed','Terminated'):
    if result['estado']!='Completed':sys.exit(2)
    assert result['resultado']['estados']==EXPECTED,'DIFERENCIAS_RESPECTO_PILOTO'
    assert result['resultado']['total']==155 and result['resultado']['omitidas']==0
    return
  except requests.RequestException as e:print(json.dumps({'reintento_http':type(e).__name__}),flush=True)
  time.sleep(20)
 raise RuntimeError('TIEMPO_ESPERA_AGOTADO_CONSULTAR_JOB_EXISTENTE')
if __name__=='__main__':main()
