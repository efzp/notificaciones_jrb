"""Compara extractor actual y ampliacion de cuerpos en procesos aislados; sin SQL ni Azure."""
import argparse
import base64
import ctypes
from ctypes import wintypes
import gc
import gzip
import hashlib
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];WORK=ROOT.parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'resultados'/'simulacion_memoria_pst_10_20261203'
SAMPLE_IDS=[20,2474,2596,4524,5108,5185,5343,5851,15,897]

class MemoryCounters(ctypes.Structure):
 _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)]+[(name,ctypes.c_size_t) for name in (
  'PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage',
  'QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage','PrivateUsage')]

def memory():
 kernel=ctypes.WinDLL('kernel32',use_last_error=True)
 psapi=ctypes.WinDLL('psapi',use_last_error=True)
 kernel.GetCurrentProcess.restype=wintypes.HANDLE
 psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(MemoryCounters),wintypes.DWORD]
 psapi.GetProcessMemoryInfo.restype=wintypes.BOOL
 counters=MemoryCounters();counters.cb=ctypes.sizeof(counters)
 if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):raise ctypes.WinError(ctypes.get_last_error())
 return dict(rss=counters.WorkingSetSize,peak_rss=counters.PeakWorkingSetSize,
  private=counters.PrivateUsage,peak_commit=counters.PeakPagefileUsage)

def json_default(value):
 if isinstance(value,bytes):return base64.b64encode(value).decode('ascii')
 if hasattr(value,'isoformat'):return value.isoformat()
 raise TypeError(type(value).__name__)

def encode(value):return json.dumps(value,ensure_ascii=False,separators=(',',':'),default=json_default).encode('utf-8')

def expanded(message,origin,save_file=False):
 from tools.buscar_cedulas_cuerpos_pst import Visible,decode
 from pst.extract import record_values
 props=record_values(message.get_record_set(0),{0x3fde,0x3ffd})
 body='';fmt=None;raw_size=0
 for fmt,attribute in (('TEXTO','plain_text_body'),('HTML','html_body'),('RTF','rtf_body')):
  raw=getattr(message,attribute)
  if not raw:continue
  raw_size=len(raw.encode('utf-8') if isinstance(raw,str) else raw)
  if fmt=='RTF':
   from striprtf.striprtf import rtf_to_text
   body=rtf_to_text(raw.decode('latin-1') if isinstance(raw,bytes) else raw,errors='strict')
  else:body=decode(raw,props.get(0x3fde) or props.get(0x3ffd))
  if fmt=='HTML':parser=Visible();parser.feed(body);body=''.join(parser.parts)
  if body.strip():break
 if not body.strip():return None,dict(id_mensaje=origin['id_mensaje'],sin_cuerpo=True)
 body=re.sub(r'\n[\t \r]*\n(?:[\t \r]*\n)+','\n\n',body).strip()
 utf8=body.encode('utf-8');digest=hashlib.sha256(utf8).hexdigest()
 # Numeros candidatos, no identidades de paciente declaradas por este ensayo.
 identifiers=sorted(set(re.findall(r'(?<!\d)\d{6,12}(?!\d)',body)))
 reference=f'pst-text/v1/carga-{origin["id_carga"]}/{origin["id_mensaje"]}.json.gz'
 index=dict(id_mensaje=origin['id_mensaje'],version_indice='sim-cuerpo-v1',referencia_texto=reference,
  sha256_texto_utf8=digest,formato=fmt,caracteres=len(body),bytes_utf8=len(utf8),identificadores_candidatos=identifiers)
 document=encode(dict(version='sim-cuerpo-v1',id_mensaje=origin['id_mensaje'],formato=fmt,texto=body))
 compressed=gzip.compress(document,compresslevel=6,mtime=0)
 if save_file:
  target=OUT/'texto_comprimido_local'/f'{origin["id_mensaje"]}.json.gz';target.parent.mkdir(exist_ok=True)
  target.write_bytes(compressed)
 return index,dict(id_mensaje=origin['id_mensaje'],formato=fmt,raw_body_bytes=raw_size,
  text_chars=len(body),text_utf8_bytes=len(utf8),body_object_json_bytes=len(document),
  gzip_body_object_bytes=len(compressed),small_index_json_bytes=len(encode(index)),
  candidate_identifiers=len(identifiers),python_text_object_bytes=sys.getsizeof(body))

def child(mode,repetition):
 import pypff
 from pst.extract import extract_message,folder_at
 from pst.range_io import RangeReader
 config=json.loads((OUT/'muestra.json').read_text(encoding='utf-8'))
 source=WORK/config['archivo'];stat=source.stat();assert stat.st_size==config['pst_bytes']
 gc.collect();before_open=memory();started=time.perf_counter();fetches=0;fetched=0
 documents=[];indexes=[];sizes=[];snapshots=[]
 with source.open('rb') as stream:
  def fetch(offset,length):
   nonlocal fetches,fetched
   stream.seek(offset);data=stream.read(length);fetches+=1;fetched+=len(data);return data
  reader=RangeReader(stat.st_size,fetch,block_size=64*1024,cache_blocks=512)
  pst=pypff.file();pst.open_file_object(reader)
  after_open=memory()
  try:
   for origin in config['mensajes']:
    folder=folder_at(pst,json.loads(origin['ruta_indices']))
    message=folder.get_sub_message(origin['indice_en_carpeta'])
    assert message.identifier==origin['identificador_pst']
    value=extract_message(message)
    assert value['asunto']==origin['asunto'] and value['message_id']==origin['message_id'] and value['clase']==origin['clase_mapi']
    documents.append(value)
    if mode=='ampliado':
     index,metrics=expanded(message,origin,save_file=repetition==1)
     if index:indexes.append(index)
     metrics['mapi_message_bytes']=value['tamano']
     metrics['attachment_count']=len(value['adjuntos'])
     sizes.append(metrics)
    snapshots.append(memory())
    del value,message,folder
   cache_bytes=sum(len(v) for v in reader.cache.values())
   metadata_bytes=len(encode(documents));index_bytes=len(encode(indexes)) if indexes else 0
   after_processing=memory()
  finally:pst.close();reader.close()
 after_close=memory();assert source.stat().st_size==stat.st_size and source.stat().st_mtime_ns==stat.st_mtime_ns
 result=dict(mode=mode,repetition=repetition,pst_bytes=stat.st_size,selected_messages=len(documents),
  before_open=before_open,after_open=after_open,after_processing=after_processing,after_close=after_close,
  peak_process_rss_bytes=max(s['peak_rss'] for s in snapshots+[after_close]),
  peak_process_commit_bytes=max(s['peak_commit'] for s in snapshots+[after_close]),
  max_private_during_messages=max(s['private'] for s in snapshots),
  max_sampled_rss_during_messages=max(s['rss'] for s in snapshots),
  range_cache_limit_bytes=32*1024*1024,range_cache_actual_bytes=cache_bytes,
  range_fetch_requests=fetches,range_fetch_bytes=fetched,metadata_json_bytes=metadata_bytes,
  small_index_json_bytes=index_bytes,messages=sizes,elapsed_seconds=time.perf_counter()-started)
 (OUT/f'{mode}_{repetition}.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
 print(json.dumps({k:result[k] for k in ('mode','repetition','peak_process_rss_bytes','max_private_during_messages','elapsed_seconds')}),flush=True)

def parent():
 OUT.mkdir(exist_ok=True)
 meta=json.loads((ROOT/'resultados/origenes_cuerpos_diez_20261203.json').read_text(encoding='utf-8'))
 selected=[next(r for r in meta['origenes'] if r['id_mensaje']==mid) for mid in SAMPLE_IDS]
 assert len(selected)==10 and all(r['id_carga']==1 for r in selected)
 config=dict(archivo='JUNIO Y JULIO 2026.pst',pst_bytes=7430145024,mensajes=selected,
  criterio='Muestra intencional variada: lectura, devolucion, objecion, paciente, empleador, acuse, colectivo HTML/RTF y radicado institucional. No muestra aleatoria ni peor caso garantizado.')
 (OUT/'muestra.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
 del meta,selected,config
 for repetition in range(1,4):
  modes=('base','ampliado') if repetition%2 else ('ampliado','base')
  for mode in modes:
   command=[sys.executable,str(Path(__file__).resolve()),'--mode',mode,'--repetition',str(repetition)]
   p=subprocess.run(command,capture_output=True,text=True,timeout=300)
   if p.returncode:
    print(p.stderr,flush=True);raise RuntimeError('SIMULACION_FALLIDA_'+mode)
   print(p.stdout.strip(),flush=True)
 measurements=[json.loads((OUT/f'{mode}_{r}.json').read_text(encoding='utf-8')) for mode in ('base','ampliado') for r in range(1,4)]
 summary={}
 for mode in ('base','ampliado'):
  records=[r for r in measurements if r['mode']==mode]
  summary[mode]={key:dict(median=statistics.median(r[key] for r in records),minimum=min(r[key] for r in records),maximum=max(r[key] for r in records))
   for key in ('peak_process_rss_bytes','peak_process_commit_bytes','max_private_during_messages','range_cache_actual_bytes','range_fetch_bytes','elapsed_seconds')}
 extended=next(r for r in measurements if r['mode']=='ampliado' and r['repetition']==1)
 sizes=extended['messages']
 totals={key:sum(m[key] for m in sizes) for key in ('raw_body_bytes','text_utf8_bytes','body_object_json_bytes','gzip_body_object_bytes','small_index_json_bytes','candidate_identifiers')}
 totals['small_index_batch_json_bytes']=extended['small_index_json_bytes']
 projection={str(n):{key:totals[key]/10*n for key in ('text_utf8_bytes','gzip_body_object_bytes','small_index_json_bytes')} for n in (6994,9143,100000)}
 result=dict(date='2026-12-03',environment='Windows local, Python '+sys.version.split()[0],
  scope='Simulacion local de extraccion e indice. Sin SQL, sin subidas a Azure y sin llamada a IA.',
  pst_bytes=7430145024,sample_messages=10,repetitions_per_mode=3,measurements=summary,
  median_peak_rss_increase_bytes=summary['ampliado']['peak_process_rss_bytes']['median']-summary['base']['peak_process_rss_bytes']['median'],
  sample_storage_bytes=totals,messages=sizes,linear_storage_projection_only=projection,
  limits=['Muestra intencional de diez mensajes; no estima percentiles ni garantiza el mayor cuerpo del archivo.',
   'Mismo RangeReader y limite de cache que Azure, con fetch local; no incluye host Functions, red, SDK Azure ni ejecucion de IA.',
   'Los bytes JSON del indice no equivalen a ocupacion fisica SQL con paginas e indices.',
   'La RAM no se extrapola linealmente por numero de mensajes. Se conservan diez metadatos/indices de lote, pero se libera cada cuerpo.',
   'pypff entrega un cuerpo completo; un cuerpo excepcionalmente grande puede elevar el pico. No se midio ese peor caso.',
   'Solo el texto normalizado se comprime; no se extraen adjuntos binarios ni se conserva HTML/RTF bruto en el archivo de texto.'])
 (OUT/'RESUMEN.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'resumen':summary,'almacenamiento':totals,'delta_rss':result['median_peak_rss_increase_bytes']},ensure_ascii=True),flush=True)

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=('base','ampliado'));parser.add_argument('--repetition',type=int,default=1)
 args=parser.parse_args()
 if args.mode:child(args.mode,args.repetition)
 else:parent()
