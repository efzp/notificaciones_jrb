"""Reglas genericas. Los tokens son candidatos, no identidades confirmadas globales."""
import re
from collections import defaultdict
from datetime import date,timedelta
from .features import plain,norm,local_date,outgoing

FINANCIAL={7:('porvenir.com.co','en-contacto.co'),9:('segurosalfa.com.co','codess.org.co'),32:('proteccion.com.co',),33:('suramericana.com.co','sura.com.co'),34:('asulado.com.co',)}
STOP={'seguros','seguro','compania','sociedad','administradora','pensiones','colombia','limitada','inversiones','paciente'}

class Engine:
 def __init__(self,data,features):
  self.data=data;self.mm={m['id_mensaje']:m for m in data['mensajes']};self.ff={f['id_mensaje']:f for f in features}
  self.dest=defaultdict(set);self.address_ids=defaultdict(dict);self.refs=defaultdict(set);self.msgids=defaultdict(list);self.byid=defaultdict(set);self.replies=defaultdict(set)
  for d in data['destinatarios']:
   if d['tipo'] in (1,2,3) and d['correo']:
    self.dest[d['id_mensaje']].add(norm(d['correo']))
    if d.get('id_direccion'):self.address_ids[d['id_mensaje']][norm(d['correo'])]=d['id_direccion']
  for r in data['referencias']:
   if r['valor_texto']:self.refs[r['id_mensaje']].add(r['valor_texto'].strip());self.replies[r['valor_texto'].strip()].add(r['id_mensaje'])
  for m in data['mensajes']:
   if m['message_id']:self.msgids[m['message_id'].strip()].append(m['id_mensaje'])
  for f in features:
   for n in f['numeros']:self.byid[n].add(f['id_mensaje'])

 def same_group(self,ids):
  if not ids:return False
  sig=set()
  for mid in ids:
   m=self.mm[mid]
   if not m.get('hash_texto_almacenado'):return False
   sig.add((m['message_id'],m['hash_texto_almacenado'],m['asunto'],m['envio_utc'],m['remitente'],tuple(sorted(self.dest[mid]))))
  return len(sig)==1

 def event_belongs(self,event,ids):
  if event['id_mensaje_original'] in ids:return True
  if event['estado_vinculo']!='AMBIGUA':return False
  linked={mid for ref in self.refs[event['id_aviso']] for mid in self.msgids[ref] if self.mm[mid]['clase_mapi'].startswith('IPM.Note')}
  return bool(linked.intersection(ids)) and self.same_group(linked)

 def evaluate(self,e,contacts):
  start=date.fromisoformat(str(e['fecha_audiencia'])[:10]);end=start+timedelta(days=90)
  role=e['tipo_parte'];expected={norm(c['correo']) for c in contacts};strong=[];weak=[];outside=[];incoming=[]
  base=dict(id_esperada=e['id_esperada'],estado='SIN_EVIDENCIA_LOCALIZADA',canal='CORREO',envios=[],entregas=[],lecturas=[],devoluciones=[],objeciones=[],acuses_manuales=[],candidatos=[],fuera_ventana=[],motivos=[],inicio=str(start),fin=str(end))
  if role=='arl' and e['id_entidad'] in (15,29):return dict(base,estado='REQUIERE_VALIDACION_PLATAFORMA',canal='PLATAFORMA_PROPIA',motivos=['ARL_CON_PLATAFORMA_PROPIA'])
  if not re.fullmatch(r'\d{6,12}',e['cedula'] or ''):return dict(base,estado='COINCIDENCIA_AMBIGUA',motivos=['IDENTIFICADOR_REQUIERE_REVISION'])
  entity_tokens={t for t in re.findall(r'[a-z0-9]+',plain(e.get('entidad'))) if len(t)>3 and t not in STOP}
  for mid in sorted(self.byid[e['cedula']]):
   m=self.mm[mid];f=self.ff[mid]
   if not m['clase_mapi'].startswith('IPM.Note'):continue
   when=local_date(m['envio_utc']);within=when is not None and start<=when<=end
   matched=expected.intersection(self.dest[mid]);entity=bool(entity_tokens.intersection(f['tokens']))
   role_found=role in f['roles'] or (role=='ultimoempleador' and 'empleador' in f['roles'])
   if not outgoing(m):
    if within and norm(m.get('remitente')) in expected:incoming.append(mid)
    continue
   if not matched:
    relevant=(('paciente' in plain(m['asunto'])) and (e['cedula'] in f['numeros_asunto'] or len(f['numeros'])==1)) if role=='paciente' else entity and role_found
    if not relevant:continue
   issues=[]
   if f['numeros_asunto'] and e['cedula'] not in f['numeros_asunto']:issues.append('ASUNTO_IDENTIFICA_OTRO_DOCUMENTO')
   if not matched:issues.append('SIN_CORREO_ESPERADO' if not expected else 'CORREO_DESTINO_DIFERENTE')
   if role!='paciente' and not entity:issues.append('ENTIDAD_NO_CORROBORADA')
   if role!='paciente' and not role_found and not re.search(r'\b'+re.escape(role)+r'\b',plain(m['asunto'])):issues.append('ROL_NO_CORROBORADO')
   if role in ('afp','eps','arl','aseguradora') and f['roles_encabezado'] and role not in f['roles_encabezado']:issues.append('ENCABEZADO_DIRIGIDO_A_OTRO_ROL')
   if role in ('afp','aseguradora') and e['id_entidad'] in FINANCIAL and matched and not any(a.rsplit('@',1)[-1] in FINANCIAL[e['id_entidad']] for a in matched):issues.append('CORREO_COMPARTIDO_CON_OTRO_ROL_O_ENTIDAD')
   if f.get('audiencias') and str(start) not in f['audiencias']:issues.append('AUDIENCIA_DISTINTA_EN_CONTEXTO')
   if not within:outside.append(mid);continue
   item=(mid,matched,issues)
   (weak if issues else strong).append(item)
  primary=[x for x in strong if self.ff[x[0]]['prioridad']];accepted=primary or strong
  ids={x[0] for x in accepted};matched=set().union(*(x[1] for x in accepted)) if accepted else set()
  delivery=[];reading=[];failed=[];no_read=[];negative=[];manual=[]
  for event in (self.data['eventos'] if ids else ()):
   if not ids or not event['destinatario_confirmado'] or not self.event_belongs(event,ids):continue
   address=norm(event['correo_afectado'])
   if address not in matched:continue
   when=local_date(event['fecha_reporte_utc'] or self.mm.get(event['id_aviso'],{}).get('envio_utc'))
   if when is None or not start<=when<=end or when<min(local_date(self.mm[mid]['envio_utc']) for mid in ids):continue
   if event['evento']=='ENTREGA':delivery.append(event)
   elif event['evento']=='LECTURA':reading.append(event)
   elif event['evento']=='DEVOLUCION':failed.append(event)
   elif event['evento']=='NO_LECTURA':no_read.append(event)
  review=ids|{x[0] for x in weak}
  replies={mid for original in review for mid in self.replies[self.mm[original]['message_id']]}
  for mid in replies:
   m=self.mm.get(mid);f=self.ff.get(mid)
   if not m or not f or outgoing(m):continue
   when=local_date(m['envio_utc'])
   if when is None or not start<=when<=end or norm(m.get('remitente')) not in (matched or expected):continue
   if f['objecion']:negative.append(mid)
   elif ids and f['recibido']:manual.append(mid)
  reasons=[]
  if negative or (delivery and failed) or (reading and no_read):state='COINCIDENCIA_AMBIGUA';reasons=['OBJECION_IDENTIDAD_O_EVIDENCIA_CONTRADICTORIA']
  elif reading:state='LECTURA_REPORTADA'
  elif delivery or manual:state='ENTREGA_REPORTADA'
  elif ids:state='ENVIO_LOCALIZADO'
  elif weak or incoming:
   state='COINCIDENCIA_AMBIGUA';reasons=sorted({reason for _,_,issues in weak for reason in issues})
   if incoming:reasons.append('RESPUESTA_SIN_ENVIO_ATRIBUIBLE')
  else:state='SIN_EVIDENCIA_LOCALIZADA';reasons=['SIN_CANDIDATO_ATRIBUIBLE_EN_VENTANA']
  if outside:reasons.append('CANDIDATOS_FUERA_VENTANA')
  if not expected:reasons.append('ESPERADA_SIN_CORREO')
  return dict(base,estado=state,envios=sorted(ids),entregas=sorted({x['id_aviso'] for x in delivery}|set(manual)),lecturas=sorted({x['id_aviso'] for x in reading}),
   reportes_entrega=sorted({x['id_reporte'] for x in delivery}),reportes_lectura=sorted({x['id_reporte'] for x in reading}),
   devoluciones=sorted({x['id_aviso'] for x in failed}),no_lecturas=sorted({x['id_aviso'] for x in no_read}),
   objeciones=sorted(negative),acuses_manuales=sorted(manual),candidatos=sorted({x[0] for x in weak}|set(incoming)),fuera_ventana=sorted(set(outside)),
   motivos=sorted(set(reasons)),correo_match=sorted(matched),etapa='ASUNTO_NOTIFICACION' if primary else 'RECUPERACION_OTROS_ASUNTOS' if strong else 'SIN_ATRIBUCION_COMPLETA')
