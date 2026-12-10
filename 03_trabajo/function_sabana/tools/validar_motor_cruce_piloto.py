"""Regresion del evaluador general con hechos extraidos del piloto, sin adjudicaciones por cedula."""
import json,sys
from pathlib import Path
from collections import defaultdict,Counter
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from cruce.features import build
from cruce.matching import Engine

def main():
 p=ROOT/'resultados/piloto40_20261209'
 s=json.loads((p/'snapshot.json').read_text(encoding='utf-8'))
 hs=json.loads((p/'hallazgos_cuerpos.json').read_text(encoding='utf-8'))['hallazgos']+json.loads((p/'respuestas_vinculadas.json').read_text(encoding='utf-8'))
 expected=json.loads((p/'sin_reparto_90d/RESULTADO.json').read_text(encoding='utf-8'))
 hh={h['id_mensaje']:h for h in hs};features=[];contacts=defaultdict(list)
 for c in s['contactos']:contacts[c['id_esperada']].append(c)
 for m in s['mensajes']:
  h=hh.get(m['id_mensaje']);f=build(m,h['texto_principal'] if h else '')
  if h:
   f['numeros']=h['cedulas'];f['roles']=h['roles_mencionados']
   f['tokens']=sorted({token for tokens in h['entidades_mencionadas'].values() for token in tokens})
  features.append(f)
 engine=Engine(s,features);old={e['id_esperada']:e for e in expected['detalle']};results=[];diffs=[]
 for e in s['esperadas']:
  r=engine.evaluate(e,contacts[e['id_esperada']]);results.append(r)
  if r['estado']!=old[e['id_esperada']]['estado']:diffs.append({'id_esperada':e['id_esperada'],'antes':old[e['id_esperada']]['estado'],'ahora':r['estado'],'motivos':r['motivos']})
 report={'tipo':'REGRESION_HECHOS_PILOTO_NO_REEMPLAZA_PRUEBA_BLOB_REAL','esperadas':len(results),'estados':dict(Counter(r['estado'] for r in results)),'diferencias':diffs}
 (ROOT/'resultados/VALIDACION_MOTOR_CRUCE_PILOTO_20261209.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
 print(json.dumps(report))
 assert not diffs

if __name__=='__main__':main()
