"""Fragmentos para revision de identidad, actuacion y respuestas de la cohorte explicita."""
import json,re,sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pst.extract import folder_at,record_values
from tools.buscar_cedulas_cuerpos_pst import Visible,decode
from striprtf.striprtf import rtf_to_text
import pypff

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'resultados';WORK=ROOT.parents[1]
data=json.loads((OUT/'cruce_junio_julio_20261203.json').read_text(encoding='utf-8'))
meta=json.loads((OUT/'origenes_cuerpos_diez_20261203.json').read_text(encoding='utf-8'))
ids={m['id_mensaje'] for m in data['mensajes'] if m['clase_mapi'].startswith('IPM.Note')}
ids.update(e['id_aviso'] for e in data['eventos'] if e['evento'] in ('LECTURA','DEVOLUCION'))
grouped=defaultdict(list)
for row in meta['origenes']:
 if row['id_mensaje'] in ids:grouped[row['id_carga']].append(row)
result=[]
for load,origins in grouped.items():
 aliases=sorted([a for a in meta['archivos'] if a['id_carga']==load],key=lambda a:' V2' in a['nombre'])
 source=next(WORK/a['nombre'] for a in aliases if (WORK/a['nombre']).exists())
 with source.open('rb') as stream:
  file=pypff.file();file.open_file_object(stream)
  try:
   for row in origins:
    message=folder_at(file,json.loads(row['ruta_indices'])).get_sub_message(row['indice_en_carpeta'])
    assert message.identifier==row['identificador_pst']
    props=record_values(message.get_record_set(0),{0x3fde,0x3ffd});body='';fmt=None
    for fmt,attr in (('TEXTO','plain_text_body'),('HTML','html_body'),('RTF','rtf_body')):
     raw=getattr(message,attr)
     if not raw:continue
     if fmt=='RTF':body=rtf_to_text(raw.decode('latin-1') if isinstance(raw,bytes) else raw,errors='strict')
     else:body=decode(raw,props.get(0x3fde) or props.get(0x3ffd))
     if fmt=='HTML':parser=Visible();parser.feed(body);body=''.join(parser.parts)
     if body.strip():break
    split=re.split(r'(?im)^\s*(?:El\s+(?:El\s+)?[^\n]{0,200}escribi[oó]:|On[^\n]{0,200}wrote:|De:|From:|_{5,}|-{2,}\s*Original Message)',body,maxsplit=1)
    main=split[0]
    marker_lines=[re.sub(r'\s+',' ',line).strip() for line in body.splitlines() if re.search(r'(?i)audiencia|sala\s*\(?\d|AUD[: ]|NOTIFICACI.O.N EMPLEADOR|PROYECTOS Y|HABIBI|SAITEMP|MAXITEMPO|AEROPUERT|LOGIX|LIDER DE COLOMBIA',line)]
    flat=re.sub(r'\s+',' ',body)
    result.append(dict(id_mensaje=row['id_mensaje'],asunto=row['asunto'],formato=fmt,
      texto_principal=main.strip()[:1200],hay_cita=len(split)>1,
      contextos_audiencia=re.findall(r'(?i)audiencia.{0,180}',flat)[:5],
      marcadores_actuacion=marker_lines[:8],cedulas_principal=[cc for cc in data['cedulas'] if re.search(r'(?<!\d)'+cc+r'(?!\d)',main)],
      correos_principal=sorted(set(re.findall(r'[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}',main)))))
  finally:file.close()
(OUT/'revision_cuerpos_junio_julio_20261203.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'mensajes_revisados':len(result),'reportes':[r for r in result if r['id_mensaje'] in {20,44,2466,2474}]},ensure_ascii=True))
