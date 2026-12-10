import json,time,hashlib
from functools import lru_cache
from collections import defaultdict,Counter
from uuid import UUID
from contextlib import contextmanager
from pst.cloud import identity,evidence as pst_evidence
from . import storage
from .domain import Failure,digest,INDEX_VERSION,RULE_VERSION
from .features import build
from .matching import Engine
from .repository import repository

CHUNK=100

@contextmanager
def evidence(credential):
 # El contexto PST traduce cualquier excepcion a indisponibilidad de Storage.
 # Preservar los codigos de integridad propios del motor sin exponer contenido.
 error=None
 with pst_evidence(credential) as container:
  try:yield container
  except Exception as exc:error=exc
 if error is not None:raise error

def index_name(run):return f'cruce/indices/{INDEX_VERSION}/datasets/{run["huella_evidencia"]}.json.gz'
def chunk_name(rows):return f'cruce/indices/{INDEX_VERSION}/bloques/{digest(rows)}.json.gz'

@lru_cache(maxsize=1)
def snapshot(blob,sha):
 with identity() as credential,evidence(credential) as container:return storage.read(container,dict(blob=blob,sha256=sha))

def check(run):
 if run['regla']!=RULE_VERSION or run['indice']!=INDEX_VERSION:raise Failure('CRUCE_VERSION_CAMBIO_NUEVA_EJECUCION')

def load_snapshot(run):
 check(run)
 return snapshot(run['snapshot']['blob'],run['snapshot']['sha256'])

@lru_cache(maxsize=1)
def context(snapshot_blob,snapshot_sha,index_blob,index_sha):
 data=snapshot(snapshot_blob,snapshot_sha)['evidencia']
 with identity() as credential,evidence(credential) as container:features=storage.read(container,dict(blob=index_blob,sha256=index_sha))
 if len(features)!=len(data['mensajes']) or {f['id_mensaje'] for f in features}!={m['id_mensaje'] for m in data['mensajes']}:raise Failure('CRUCE_INDICE_INCOMPLETO')
 return Engine(data,features)

def prepare(value):
 job=value['job'];request=value['request'];uid=UUID(hex=job[6:]);manifest=f'cruce/runs/{uid.hex}/manifest.json.gz'
 with identity() as credential,evidence(credential) as container:
  known=storage.existing(container,manifest)
  if known:
   run=storage.read(container,known)
   if run['regla']!=RULE_VERSION or run['indice']!=INDEX_VERSION or run['solicitud_hash']!=digest(request):raise Failure('CRUCE_VERSION_O_SOLICITUD_CAMBIO')
   return run
  orphan=storage.existing(container,f'cruce/runs/{uid.hex}/snapshot.json.gz')
  data=storage.read(container,orphan) if orphan else None
 if data is not None:
  if data.get('solicitud_hash')!=digest(request) or data.get('regla')!=RULE_VERSION or data.get('indice')!=INDEX_VERSION:raise Failure('CRUCE_VERSION_O_SOLICITUD_CAMBIO')
 else:
  with repository() as repo:data=repo.snapshot(request)
  # Fechas/bytes se convierten una sola vez a representacion de transporte canonica.
  from .domain import encode
  data=json.loads(encode(data));data.update(solicitud_hash=digest(request),regla=RULE_VERSION,indice=INDEX_VERSION)
 with identity() as credential,evidence(credential) as container:
  reference=storage.put(container,f'cruce/runs/{uid.hex}/snapshot.json.gz',data)
  run=dict(snapshot=reference,id_ejecucion=str(uid),corte=data['corte'],huella_evidencia=data['huella_evidencia'],
   total=len(data['ids']),mensajes=len(data['evidencia']['mensajes']),regla=RULE_VERSION,indice=INDEX_VERSION,
   solicitud_hash=digest(request),modo=request['modo'],simular=request['simular'])
  storage.put(container,manifest,run)
  return run

def index_batch(value):
 run=value['run'];position=value['cursor'];data=load_snapshot(run)['evidencia']['mensajes']
 with identity() as credential,evidence(credential) as container:
  complete=storage.existing(container,index_name(run))
  if complete:return dict(terminado=True,cursor=len(data),index=complete)
  rows=data[position:position+CHUNK]
  if rows:
   name=chunk_name(rows)
   if not storage.existing(container,name):
    features=[build(m,storage.body(container,m)) for m in rows]
    storage.put(container,name,features)
 return dict(terminado=position+len(rows)>=len(data),cursor=position+len(rows))

def finish_index(value):
 run=value['run'];data=load_snapshot(run)['evidencia']['mensajes']
 with identity() as credential,evidence(credential) as container:
  known=storage.existing(container,index_name(run))
  if known:return known
  features=[]
  for start in range(0,len(data),CHUNK):
   ref=storage.existing(container,chunk_name(data[start:start+CHUNK]))
   if not ref:raise Failure('CRUCE_INDICE_INCOMPLETO')
   features.extend(storage.read(container,ref))
  return storage.put(container,index_name(run),features)

def batch(value):
 run=value['run'];cursor=value['cursor'];ref=value['index'];ids=load_snapshot(run)['ids']
 selected=ids[cursor:cursor+100]
 engine=context(run['snapshot']['blob'],run['snapshot']['sha256'],ref['blob'],ref['sha256'])
 if not selected:return dict(terminado=True,cursor=cursor,estados={},guardados=0,sin_cambios=0,omitidas=0)
 counts=Counter();saved=unchanged=skipped=0;done=0;deadline=time.monotonic()+180
 with repository() as repo:
  expected={e['id_esperada']:e for e in repo.expected(selected)};contact=defaultdict(list)
  for row in repo.contacts(selected):contact[row['id_esperada']].append(row)
  for eid in selected:
   if done and time.monotonic()>=deadline:break
   e=expected.get(eid)
   if not e or not e['activo']:skipped+=1;done+=1;continue
   if run['modo']=='INCREMENTAL':
    current=repo.current(eid)
    if (current and current['huella_esperada']==bytes.fromhex(digest({'esperada':e,'contactos':contact[eid]}))
        and current['huella_evidencia']==bytes.fromhex(run['huella_evidencia'])
        and current['version_regla_cruce']==RULE_VERSION and current['version_indice_evidencia']==INDEX_VERSION):
     counts[current['estado_revision_notificacion']]+=1;unchanged+=1;done+=1;continue
   result=engine.evaluate(e,contact[eid])
   state='SIMULADO' if run['simular'] else repo.save(e,contact[eid],result,run,engine)
   if state in ('INACTIVA','SUPERADA'):skipped+=1
   else:
    counts[result['estado']]+=1
    if state=='GUARDADO':saved+=1
    elif state=='SIN_CAMBIOS':unchanged+=1
   done+=1
 return dict(terminado=cursor+done>=len(ids),cursor=cursor+done,estados=dict(counts),guardados=saved,sin_cambios=unchanged,omitidas=skipped)

def finish(value):
 run=value['run'];check(run);stats=value['stats'];processed=stats.get('procesadas',0)
 if processed!=run['total']:raise Failure('CRUCE_CONTEO_INCOMPLETO')
 result=dict(estado='COMPLETA' if not stats.get('omitidas') else 'COMPLETA_CON_CAMBIOS_DE_FUENTE',
  id_ejecucion=run['id_ejecucion'],total=run['total'],simulacion=run['simular'],version_regla=RULE_VERSION,ventana_dias=90,**stats)
 with identity() as credential,evidence(credential) as container:
  result['informe']=storage.put(container,f'cruce/runs/{UUID(run["id_ejecucion"]).hex}/resultado.json.gz',result)
 return result
