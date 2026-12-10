import asyncio,json,logging
from uuid import uuid4,UUID
import azure.functions as func
import azure.durable_functions as df
from sabana.domain import AppError
from .domain import JOB,Failure,request,digest
from . import service

bp=df.Blueprint()

def response(data,status=200,location=None):
 headers={'Cache-Control':'no-store'}
 if location:headers.update(Location=location,**{'Retry-After':'30'})
 return func.HttpResponse(json.dumps(data),status_code=status,mimetype='application/json',headers=headers)

@bp.function_name(name='IniciarCruceNotificaciones')
@bp.route(route='notificaciones/cruces',methods=['POST'],auth_level=func.AuthLevel.FUNCTION)
@bp.durable_client_input(client_name='client')
async def start(req:func.HttpRequest,client):
 try:
  if len(req.get_body())>16384:return response({'codigo':'CRUCE_SOLICITUD_GRANDE'},413)
  try:raw=req.get_json()
  except ValueError:return response({'codigo':'JSON_INVALIDO'},400)
  document=request(raw);uid=UUID(raw['id_solicitud']) if raw.get('id_solicitud') else uuid4();job='cruce-'+uid.hex
  current=await asyncio.wait_for(client.get_status(job),timeout=15)
  if not current:await asyncio.wait_for(client.start_new('OrquestarCruceNotificaciones',instance_id=job,client_input={'job':job,'request':document}),timeout=15)
  else:
   old=getattr(current,'input_',None)
   if isinstance(old,str):old=json.loads(old)
   if old and old.get('request') is not None and digest(old['request'])!=digest(document):return response({'codigo':'CRUCE_ID_CON_OTRA_SOLICITUD'},409)
   if old and old.get('run',{}).get('solicitud_hash') and old['run']['solicitud_hash']!=digest(document):return response({'codigo':'CRUCE_ID_CON_OTRA_SOLICITUD'},409)
  location=req.url.split('?',1)[0].rstrip('/')+'/'+job
  return response({'id_seguimiento':job,'estado':'ACEPTADA' if not current else current.runtime_status.name,'consulta_estado':location},202,location)
 except AppError as e:return response({'codigo':e.code,'mensaje':e.message},e.status)
 except Exception as e:
  logging.error('Cruce inicio fallo tipo=%s',type(e).__name__);return response({'codigo':'CRUCE_INICIO_NO_DISPONIBLE'},503)

@bp.function_name(name='EstadoCruceNotificaciones')
@bp.route(route='notificaciones/cruces/{job}',methods=['GET'],auth_level=func.AuthLevel.FUNCTION)
@bp.durable_client_input(client_name='client')
async def status(req:func.HttpRequest,client):
 job=req.route_params.get('job','')
 if not JOB.fullmatch(job):return response({'codigo':'CRUCE_ID_INVALIDO'},400)
 try:
  current=await asyncio.wait_for(client.get_status(job),timeout=15)
  if not current:return response({'codigo':'CRUCE_NO_ENCONTRADO'},404)
  state=current.runtime_status.name;doc={'id_seguimiento':job,'estado':state,'progreso':current.custom_status}
  if state=='Completed':doc['resultado']=current.output
  if state in ('Failed','Terminated'):doc['codigo']='CRUCE_EJECUCION_FALLIDA'
  return response(doc)
 except Exception as e:
  logging.error('Cruce estado fallo tipo=%s',type(e).__name__);return response({'codigo':'CRUCE_ESTADO_NO_DISPONIBLE'},503)

@bp.function_name(name='ReanudarCruceNotificaciones')
@bp.route(route='notificaciones/cruces/{job}/reanudar',methods=['POST'],auth_level=func.AuthLevel.FUNCTION)
@bp.durable_client_input(client_name='client')
async def resume(req:func.HttpRequest,client):
 job=req.route_params.get('job','')
 if not JOB.fullmatch(job):return response({'codigo':'CRUCE_ID_INVALIDO'},400)
 try:
  current=await asyncio.wait_for(client.get_status(job),timeout=15)
  if not current:return response({'codigo':'CRUCE_NO_ENCONTRADO'},404)
  if current.runtime_status.name not in ('Failed','Terminated'):return response({'codigo':'CRUCE_NO_REANUDABLE'},409)
  await asyncio.wait_for(client.restart(job,restart_with_new_instance_id=False),timeout=15)
  return response({'id_seguimiento':job,'estado':'REANUDADA'},202)
 except Exception as e:
  logging.error('Cruce reanudar fallo tipo=%s',type(e).__name__);return response({'codigo':'CRUCE_REANUDACION_NO_DISPONIBLE'},503)

def orchestrate(context):
 state=context.get_input();retry=df.RetryOptions(10000,3)
 if 'run' not in state:
  context.set_custom_status({'fase':'PREPARANDO'})
  state={'run':(yield context.call_activity_with_retry('CrucePreparar',retry,state)),'fase':'INDICE','cursor':0,'stats':{'procesadas':0,'guardados':0,'sin_cambios':0,'omitidas':0,'estados':{}}}
 run=state['run']
 if run['total']==0:return (yield context.call_activity_with_retry('CruceFinalizar',retry,state))
 for _ in range(40):
  if state['fase']=='INDICE':
   step=yield context.call_activity_with_retry('CruceIndexarLote',retry,{'run':run,'cursor':state['cursor']})
   state['cursor']=step['cursor'];context.set_custom_status({'fase':'INDEXANDO','mensajes':step['cursor'],'total_mensajes':run['mensajes']})
   if step['terminado']:
    state['index']=yield context.call_activity_with_retry('CruceFinalizarIndice',retry,{'run':run})
    state['fase']='CRUCE';state['cursor']=0
  else:
   previous=state['cursor'];step=yield context.call_activity_with_retry('CruceProcesarLote',retry,{'run':run,'cursor':previous,'index':state['index']})
   stats=state['stats'];stats['procesadas']+=step['cursor']-previous
   for name in ('guardados','sin_cambios','omitidas'):stats[name]+=step[name]
   for name,count in step['estados'].items():stats['estados'][name]=stats['estados'].get(name,0)+count
   state['cursor']=step['cursor'];context.set_custom_status(dict(fase='CRUZANDO',total=run['total'],**stats))
   if step['terminado']:return (yield context.call_activity_with_retry('CruceFinalizar',retry,state))
 context.continue_as_new(state)

@bp.function_name(name='OrquestarCruceNotificaciones')
@bp.orchestration_trigger(context_name='context')
def run(context):return (yield from orchestrate(context))

def safe(method,value):
 try:return method(value)
 except Failure as e:raise RuntimeError(str(e)) from None
 except Exception as e:
  logging.error('Cruce actividad fallo tipo=%s',type(e).__name__)
  raise RuntimeError('CRUCE_ACTIVIDAD_NO_DISPONIBLE') from None

@bp.function_name(name='CrucePreparar')
@bp.activity_trigger(input_name='value')
def prepare_activity(value):return safe(service.prepare,value)
@bp.function_name(name='CruceIndexarLote')
@bp.activity_trigger(input_name='value')
def index_activity(value):return safe(service.index_batch,value)
@bp.function_name(name='CruceFinalizarIndice')
@bp.activity_trigger(input_name='value')
def index_finish_activity(value):return safe(service.finish_index,value)
@bp.function_name(name='CruceProcesarLote')
@bp.activity_trigger(input_name='value')
def batch_activity(value):return safe(service.batch,value)
@bp.function_name(name='CruceFinalizar')
@bp.activity_trigger(input_name='value')
def finish_activity(value):return safe(service.finish,value)
