"""Recupera respuestas/avisos vinculados que no repiten cedula ni reparto."""
import json,re,sys
from pathlib import Path
from collections import defaultdict
from email import policy
from email.parser import Parser
from email.utils import getaddresses
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from pst.extract import folder_at
from pst.bodies import extract_body
import pypff
OUT=ROOT/'resultados/piloto40_20261209';WORK=ROOT.parents[1]

def main():
 d=json.loads((OUT/'snapshot.json').read_text(encoding='utf-8'))
 corpus=json.loads((OUT/'hallazgos_cuerpos.json').read_text(encoding='utf-8'))
 known={h['id_mensaje'] for h in corpus['hallazgos']};msgs={m['id_mensaje']:m for m in d['mensajes']}
 identifiers={msgs[mid]['message_id'] for mid in known if msgs[mid]['message_id']}
 selected={r['id_mensaje'] for r in d['referencias'] if r['valor_texto'] and r['valor_texto'].strip() in identifiers and r['id_mensaje'] not in known}
 grouped=defaultdict(list)
 for mid in selected:
  if mid in msgs:grouped[msgs[mid]['id_carga']].append(msgs[mid])
 extra=[]
 for load,rows in grouped.items():
  aliases=sorted([a for a in d['archivos'] if a['id_carga']==load],key=lambda a:' V2' in a['nombre'])
  source=next(WORK/a['nombre'] for a in aliases if (WORK/a['nombre']).exists())
  before=source.stat();assert before.st_size==aliases[0]['tamano_bytes']
  f=pypff.file();folders={}
  with source.open('rb') as stream:
   f.open_file_object(stream)
   try:
    for row in rows:
     path=row['ruta_indices']
     if path not in folders:folders[path]=folder_at(f,json.loads(path))
     native=folders[path].get_sub_message(row['indice_en_carpeta']);assert int(native.identifier)==row['identificador_pst']
     b=extract_body(native)
     if b['estado']=='GUARDADO':assert b['sha256_texto']==row['hash_texto_almacenado']
     raw=native.transport_headers or ''
     if isinstance(raw,bytes):raw=raw.decode('utf-8',errors='replace')
     head=Parser(policy=policy.default).parsestr(raw,headersonly=True)
     senders=[a.lower() for _,a in getaddresses(head.get_all('From',[])) if a]
     flags=row.get('flags_mapi') or 0
     outgoing=bool((flags&32 and not flags&8) or any(a.endswith('@juntaregionalbogota.co') for a in senders+[row.get('remitente') or '',row.get('representado') or '']))
     body=b.get('texto','')
     main=re.split(r'(?im)^\s*(?:El\s+(?:El\s+)?[^\n]{0,200}escribi[oó]:|On[^\n]{0,200}wrote:|De:|From:|_{5,}|-{2,}\s*Original Message)',body,maxsplit=1)[0]
     extra.append(dict(id_mensaje=row['id_mensaje'],cedulas=[],casos_reparto=[],cedulas_asunto=[],repartos_asunto=[],distancia_reparto_cedula={},
      asunto_notificacion=False,remitentes_cabecera=senders,saliente=outgoing,texto_principal=main[:1800],fragmentos=[],
      entidades_mencionadas={},roles_mencionados=[],hash_texto=b.get('sha256_texto'),recuperado_por_referencia=True))
   finally:f.close()
  assert before.st_size==source.stat().st_size and before.st_mtime_ns==source.stat().st_mtime_ns
 (OUT/'respuestas_vinculadas.json').write_text(json.dumps(extra,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'mensajes_vinculados_adicionales':len(extra)}))

if __name__=='__main__':main()
