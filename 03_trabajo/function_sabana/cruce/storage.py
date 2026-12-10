"""Objetos tecnicos inmutables en el contenedor privado de evidencia."""
import hashlib,re
from azure.core import MatchConditions
from azure.core.exceptions import ResourceExistsError,ResourceNotFoundError
from azure.storage.blob import ContentSettings
from .domain import Failure,packed,unpack

def read(container,reference):
 if not reference['blob'].startswith('cruce/'):raise Failure('CRUCE_REFERENCIA_INVALIDA')
 blob=container.get_blob_client(reference['blob'])
 props=blob.get_blob_properties()
 if props.size>16*1024**2:raise Failure('CRUCE_OBJETO_EXCEDE_LIMITE')
 raw=blob.download_blob(etag=props.etag,match_condition=MatchConditions.IfNotModified,max_concurrency=1,decompress=False).readall()
 if hashlib.sha256(raw).hexdigest()!=reference['sha256']:raise Failure('CRUCE_HUELLA_OBJETO_DISTINTA')
 return unpack(raw)

def existing(container,name):
 try:p=container.get_blob_client(name).get_blob_properties()
 except ResourceNotFoundError:return None
 sha=p.metadata.get('sha256','')
 if not re.fullmatch('[0-9a-f]{64}',sha):raise Failure('CRUCE_INDICE_SIN_HUELLA')
 return {'blob':name,'sha256':sha}

def put(container,name,data):
 if not name.startswith('cruce/'):raise Failure('CRUCE_REFERENCIA_INVALIDA')
 raw=packed(data);sha=hashlib.sha256(raw).hexdigest();blob=container.get_blob_client(name)
 try:blob.upload_blob(raw,overwrite=False,max_concurrency=1,validate_content=True,metadata={'sha256':sha},
  content_settings=ContentSettings(content_type='application/json',content_encoding='gzip'))
 except ResourceExistsError:
  props=blob.get_blob_properties()
  if props.size!=len(raw) or props.metadata.get('sha256')!=sha:raise Failure('CRUCE_OBJETO_INMUTABLE_CONFLICTO')
 return dict(blob=name,sha256=sha)

def body(container,m):
 if m['estado_cuerpo']=='SIN_CUERPO':return ''
 if m['estado_cuerpo']!='GUARDADO' or m['contenedor']!=container.container_name:raise Failure('CRUCE_ENRIQUECIMIENTO_PENDIENTE')
 if not (m['blob'] or '').startswith('pst-text/'):raise Failure('CRUCE_CUERPO_REFERENCIA_INVALIDA')
 b=container.get_blob_client(m['blob'])
 if not 0<m['bytes_gzip']<=8*1024**2:raise Failure('CRUCE_CUERPO_EXCEDE_LIMITE')
 raw=b.download_blob(etag=m['blob_etag'],match_condition=MatchConditions.IfNotModified,max_concurrency=1,decompress=False).readall()
 if len(raw)!=m['bytes_gzip'] or hashlib.sha256(raw).hexdigest()!=m['sha256_blob']:raise Failure('CRUCE_CUERPO_HUELLA_DISTINTA')
 doc=unpack(raw);text=doc['texto']
 if hashlib.sha256(text.encode('utf-8')).hexdigest()!=m['hash_texto_almacenado']:raise Failure('CRUCE_TEXTO_HUELLA_DISTINTA')
 return text
