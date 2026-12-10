import hashlib,json,re,gzip,io
from datetime import date,datetime
from uuid import UUID
from sabana.domain import AppError

RULE_VERSION='jrb-reglas-90d-sin-reparto-v1'
INDEX_VERSION='jrb-evidencia-v1'
JOB=re.compile(r'cruce-[0-9a-f]{32}\Z')
MAX_JSON=96*1024**2

class Failure(Exception):pass

def wire(value):
 if isinstance(value,(date,datetime)):return value.isoformat()
 if isinstance(value,bytes):return value.hex()
 raise TypeError(type(value).__name__)

def encode(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=wire).encode('utf-8')
def digest(value):return hashlib.sha256(encode(value)).hexdigest()
def packed(value):
 raw=encode(value)
 if len(raw)>MAX_JSON:raise Failure('CRUCE_DATOS_EXCEDEN_LIMITE')
 b=io.BytesIO()
 with gzip.GzipFile(fileobj=b,mode='wb',filename='',mtime=0) as f:f.write(raw)
 return b.getvalue()

def unpack(raw):
 with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:data=f.read(MAX_JSON+1)
 if len(data)>MAX_JSON:raise Failure('CRUCE_DATOS_EXCEDEN_LIMITE')
 return json.loads(data)

def request(value):
 if not isinstance(value,dict) or set(value)-{'modo','ids_esperadas','desde','hasta','simular','id_solicitud'}:
  raise AppError('CRUCE_SOLICITUD_INVALIDA','Solicitud de cruce invalida.')
 mode=value.get('modo','COMPLETO')
 if mode not in ('COMPLETO','INCREMENTAL'):raise AppError('CRUCE_MODO_INVALIDO','Use COMPLETO o INCREMENTAL.')
 ids=value.get('ids_esperadas')
 if ids is not None and (not isinstance(ids,list) or not 1<=len(ids)<=500 or any(type(i)!=int or i<=0 or i>2**63-1 for i in ids) or len(set(ids))!=len(ids)):
  raise AppError('CRUCE_IDS_INVALIDOS','Indique hasta500 IDs de esperada distintos y positivos.')
 if ('desde' in value)!=('hasta' in value):raise AppError('CRUCE_PERIODO_INVALIDO','Indique desde y hasta juntos.')
 if 'desde' in value:
  try:
   a=date.fromisoformat(value['desde']);b=date.fromisoformat(value['hasta'])
   if a>=b:raise ValueError()
  except (TypeError,ValueError):raise AppError('CRUCE_PERIODO_INVALIDO','Use fechas ISO; hasta es exclusivo.') from None
 if type(value.get('simular',False))!=bool:raise AppError('CRUCE_SIMULAR_INVALIDO','simular debe ser booleano.')
 if 'id_solicitud' in value:
  try:UUID(value['id_solicitud'])
  except (ValueError,TypeError,AttributeError):raise AppError('CRUCE_ID_INVALIDO','id_solicitud debe ser un UUID.') from None
 return dict(modo=mode,ids_esperadas=sorted(ids) if ids else None,desde=value.get('desde'),hasta=value.get('hasta'),simular=value.get('simular',False))
