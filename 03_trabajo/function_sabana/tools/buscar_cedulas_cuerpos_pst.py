"""Busqueda local de solo lectura. Guarda coincidencias breves, no cuerpos completos."""
import argparse
import json
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pst.extract import folder_at,record_values,text

ROOT=Path(__file__).resolve().parents[1]
WORKSPACE=ROOT.parents[1]
OUT=ROOT/'resultados'
META=OUT/'origenes_cuerpos_diez_20261203.json'

class Visible(HTMLParser):
 def __init__(self):super().__init__(convert_charrefs=True);self.parts=[];self.skip=0
 def handle_starttag(self,tag,attrs):
  if tag in ('script','style'):self.skip+=1
  if tag in ('p','div','br','tr','li'):self.parts.append('\n')
 def handle_endtag(self,tag):
  if tag in ('script','style'):self.skip=max(0,self.skip-1)
 def handle_data(self,data):
  if not self.skip:self.parts.append(data)

def decode(raw,cp=None):
 if isinstance(raw,str):return raw
 choices=[]
 if raw.startswith((b'\xff\xfe',b'\xfe\xff')):choices.append('utf-16')
 meta=re.search(br'charset\s*=\s*["\x27]?([A-Za-z0-9_-]+)',raw[:8192],re.I)
 if meta:choices.append(meta[1].decode('ascii'))
 choices.append('utf-8-sig')
 if cp:choices.append('utf-8' if cp==65001 else 'cp'+str(cp))
 choices.append('cp1252')
 for encoding in dict.fromkeys(choices):
  try:return raw.decode(encoding)
  except (UnicodeError,LookupError):pass
 return raw.decode('utf-8',errors='replace')

def metadata():
 from terceros.database import connect
 from tools.piloto_cruce_diez_cedulas import rows
 c=connect('JRB')
 try:
  data={'origenes':rows(c,'''SELECT o.id_mensaje,o.id_carga,o.identificador_pst,o.indice_en_carpeta,f.ruta_indices,
    f.nombre carpeta,m.message_id,m.clase_mapi,m.asunto,m.envio_utc FROM mail.mensaje_origen o
    JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga JOIN ing.pst_carga c ON c.id_carga=o.id_carga AND c.estado='COMPLETA'
    JOIN mail.mensaje m ON m.id_mensaje=o.id_mensaje JOIN mail.pst_carpeta f ON f.id_carga=o.id_carga AND f.id_carpeta=o.id_carpeta
    ORDER BY o.id_carga,o.id_carpeta,o.indice_en_carpeta'''),
    'archivos':rows(c,'''SELECT DISTINCT p.id_carga_vigente id_carga,p.tamano_bytes,a.nombre FROM ing.pst_contenido p
    JOIN ing.pst_carga c ON c.id_carga=p.id_carga_vigente AND c.estado='COMPLETA' JOIN ing.pst_archivo a ON a.id_contenido=p.id_contenido''')}
 finally:c.close()
 META.write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
 print(json.dumps({'origenes':len(data['origenes']),'archivos':data['archivos']}),flush=True)

def run(load,maximum,reader='native',start=0,cohort_file=None,label='diez'):
 import pypff
 data=json.loads(META.read_text(encoding='utf-8'))
 cohort=json.loads((Path(cohort_file) if cohort_file else OUT/'cruce_diez_cedulas_20261203.json').read_text(encoding='utf-8'))['cedulas']
 patterns={cc:re.compile(r'(?<!\d)'+r'[. \u00a0-]*'.join(cc)+r'(?!\d)') for cc in cohort}
 origins=[o for o in data['origenes'] if o['id_carga']==load][start:]
 if maximum:origins=origins[:maximum]
 aliases=sorted([a for a in data['archivos'] if a['id_carga']==load],key=lambda a:' V2' in a['nombre'])
 source=next(WORKSPACE/a['nombre'] for a in aliases if (WORKSPACE/a['nombre']).exists())
 stat=source.stat()
 assert stat.st_size==aliases[0]['tamano_bytes'],'PST_TAMANO_NO_COINCIDE'
 result={'id_carga':load,'archivo':source.name,'inicio':start,'esperados':len(origins),'estado':'ABRIENDO','conteos':{},'coincidencias':[],'errores':[]}
 suffix=f'_desde_{start}' if start else ''
 target=OUT/f'cuerpos_{label}_carga_{load}{suffix}_20261203.json'
 def save():target.write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
 save();print(json.dumps({'id_carga':load,'fase':'ABRIENDO'}),flush=True)
 file=pypff.file();stream=None
 if reader=='stream':
  stream=source.open('rb');file.open_file_object(stream)
 else:file.open(str(source))
 counts=Counter();folders={}
 try:
  for number,row in enumerate(origins,1):
   try:
    key=row['ruta_indices']
    if key not in folders:folders[key]=folder_at(file,json.loads(key))
    message=folders[key].get_sub_message(row['indice_en_carpeta'])
    props=record_values(message.get_record_set(0),{0x001a,0x1035,0x3fde,0x3ffd})
    assert message.identifier==row['identificador_pst'],'IDENTIFICADOR_NO_COINCIDE'
    assert text(message.subject,2048)==row['asunto'],'ASUNTO_NO_COINCIDE'
    assert text(props.get(0x001a),255)==row['clase_mapi'],'CLASE_NO_COINCIDE'
    if props.get(0x1035):assert text(props[0x1035],2048)==row['message_id'],'MESSAGE_ID_NO_COINCIDE'
    available=False
    for fmt,attr in (('TEXTO','plain_text_body'),('HTML','html_body'),('RTF','rtf_body')):
     raw=getattr(message,attr)
     if not raw:continue
     if fmt=='RTF':
      from striprtf.striprtf import rtf_to_text
      # RTF lleva su propia pagina de codigos y escapes Unicode; latin-1 preserva los bytes.
      body=rtf_to_text(raw.decode('latin-1') if isinstance(raw,bytes) else raw,errors='strict')
     else:body=decode(raw,props.get(0x3fde) or props.get(0x3ffd))
     if fmt=='HTML':
      parser=Visible();parser.feed(body);body=''.join(parser.parts)
     if not body.strip():continue
     available=True;counts['formatos_'+fmt]+=1
     for cc,pattern in patterns.items():
      matches=list(pattern.finditer(body))
      if not matches:continue
      snippets=[]
      for match in matches[:4]:
       snippet=re.sub(r'\s+',' ',body[max(0,match.start()-140):match.end()+220]).strip()
       snippets.append(snippet)
      result['coincidencias'].append(dict(id_mensaje=row['id_mensaje'],cedula=cc,formato=fmt,
        ocurrencias=len(matches),extractos=snippets,asunto=row['asunto'],carpeta=row['carpeta']))
    counts['leidos']+=1
    counts['con_texto' if available else 'sin_cuerpo_textual_recuperable']+=1
   except Exception as exc:
    result['errores'].append({'id_mensaje':row['id_mensaje'],'error':type(exc).__name__,'detalle':str(exc)[:180]})
   if number%100==0:
    result.update(estado='LEYENDO',conteos=dict(counts));save()
    print(json.dumps({'id_carga':load,'procesados':number,'coincidencias':len(result['coincidencias']),'errores':len(result['errores'])}),flush=True)
 finally:
  file.close()
  if stream:stream.close()
 assert source.stat().st_size==stat.st_size and source.stat().st_mtime_ns==stat.st_mtime_ns,'ORIGEN_CAMBIO'
 result.update(estado='COMPLETA' if not result['errores'] else 'CON_ERRORES',conteos=dict(counts));save()
 print(json.dumps({'id_carga':load,'estado':result['estado'],'conteos':counts,'coincidencias':len(result['coincidencias']),'errores':len(result['errores'])}),flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--metadata',action='store_true');p.add_argument('--id-carga',type=int);p.add_argument('--maximum',type=int);p.add_argument('--reader',choices=('native','stream'),default='native');p.add_argument('--start',type=int,default=0);p.add_argument('--cohort-file');p.add_argument('--label',choices=('diez','veinte','junio_julio'),default='diez')
 a=p.parse_args()
 if a.metadata:metadata()
 else:run(a.id_carga,a.maximum,a.reader,a.start,a.cohort_file,a.label)
