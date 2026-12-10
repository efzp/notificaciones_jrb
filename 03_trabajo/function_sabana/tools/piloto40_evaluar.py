"""Piloto conservador, por obligacion. No publica resultados SQL ni invoca IA externa."""
import argparse,json,re,csv,sys,unicodedata
from pathlib import Path
from collections import Counter,defaultdict
from datetime import datetime,timedelta,timezone
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'resultados/piloto40_20261209'

def norm(s):
 s=(s or '').strip().lower()
 if s.startswith('rfc822;'):s=s[7:].strip()
 return s.strip('"\' ')

def plain(s):return ''.join(c for c in unicodedata.normalize('NFKD',s or '') if not unicodedata.combining(c)).lower()

def local_date(s):
 if not s:return None
 t=datetime.fromisoformat(s.replace('Z','+00:00'))
 if t.tzinfo is None:t=t.replace(tzinfo=timezone.utc)
 return t.astimezone(timezone(timedelta(hours=-5))).date()

def main(require_reparto=True,target_dir=None,window_days=45):
 if window_days not in (45,90):raise ValueError('VENTANA_NO_PERMITIDA')
 default_target=(OUT if require_reparto else OUT/'sin_reparto') if window_days==45 else OUT/('con_reparto_90d' if require_reparto else 'sin_reparto_90d')
 target=target_dir or default_target
 target.mkdir(exist_ok=True)
 d=json.loads((OUT/'snapshot.json').read_text(encoding='utf-8'))
 corpus=json.loads((OUT/'hallazgos_cuerpos.json').read_text(encoding='utf-8'))
 assert sum(c['leidos'] for c in corpus['cobertura'])==9143
 assert corpus['conteos']=={'GUARDADO':9140,'SIN_CUERPO':3} or (corpus['conteos'].get('GUARDADO')==9140 and corpus['conteos'].get('SIN_CUERPO')==3)
 mm={m['id_mensaje']:m for m in d['mensajes']};hh={h['id_mensaje']:h for h in corpus['hallazgos']}
 for h in json.loads((OUT/'respuestas_vinculadas.json').read_text(encoding='utf-8')):hh[h['id_mensaje']]=h
 # Outlook conserva remitentes internos EX sin cabecera SMTP. No inventar SMTP:
 # reconocer las identidades MAPI de los buzones Notificaciones Sala1/2/3.
 for mid,h in hh.items():
  m=mm[mid]
  if (not h['saliente'] and m.get('tipo_remitente')=='EX'
      and re.fullmatch(r'Notificaciones Sala[123]',m.get('nombre_remitente') or '',re.I)
      and m.get('representado')==m.get('remitente') and (m.get('remitente') or '').upper().startswith('/O=')):
   h['saliente']=True;h['fuente_identidad_emisor']='MAPI_BUZON_NOTIFICACIONES_SALA'
 dest=defaultdict(set)
 for x in d['destinatarios']:
  if x['tipo'] in (1,2,3) and x['correo']:dest[x['id_mensaje']].add(norm(x['correo']))
 contacts=defaultdict(set)
 for c in d['contactos']:contacts[c['id_esperada']].add(norm(c['correo']))
 refs=defaultdict(set)
 for r in d['referencias']:
  if r['valor_texto']:refs[r['id_mensaje']].add(r['valor_texto'].strip())
 bymsgid=defaultdict(list)
 for m in d['mensajes']:
  if m['message_id']:bymsgid[m['message_id'].strip()].append(m['id_mensaje'])
 def signature(mid):
  m=mm[mid]
  return (m['message_id'],m['hash_texto_almacenado'],m['asunto'],m['envio_utc'],m['remitente'],tuple(sorted(dest[mid])))
 def ev_belongs(event,mids):
  if event['id_mensaje_original'] in mids:return True
  if event['estado_vinculo']!='AMBIGUA':return False
  linked={mid for ref in refs[event['id_aviso']] for mid in bymsgid.get(ref,[]) if mm[mid]['clase_mapi'].startswith('IPM.Note')}
  if not linked or not linked.intersection(mids):return False
  # Un Message-ID igual no basta; verificar tambien cuerpo, fecha, asunto y sobre.
  return len({signature(mid) for mid in linked})==1 and bool(next(iter(linked)) and mm[next(iter(linked))]['hash_texto_almacenado'])
 financial_domains={7:('porvenir.com.co','en-contacto.co'),9:('segurosalfa.com.co','codess.org.co'),
  32:('proteccion.com.co',),33:('suramericana.com.co','sura.com.co'),34:('asulado.com.co',)}
 results=[];candidates=[]
 for e in d['esperadas']:
  eid=e['id_esperada'];cid=e['id_caso'];cc=e['cedula'];role=e['tipo_parte'];entity=e['entidad']
  start=datetime.fromisoformat(e['fecha_audiencia']).date();end=start+timedelta(days=window_days)
  expected=contacts[eid];strong=[];weak=[];outside=[];incoming=[]
  if role=='arl' and e['id_entidad'] in (15,29):
   results.append(dict(cedula=cc,id_caso=cid,id_esperada=eid,reparto=e['reparto_paciente'],audiencia=str(start),fin_ventana=str(end),
    tipo_parte=role,entidad=entity,estado='REQUIERE_VALIDACION_PLATAFORMA',mensajes_envio=[],entregas=[],lecturas=[],devoluciones=[],
    etapa_busqueda='PLATAFORMA_PROPIA',motivos=['ARL_CON_REGISTRO_EN_PLATAFORMA_PROPIA'],candidatos_revision=[],mensajes_fuera_ventana=[]))
   continue
  for mid,h in hh.items():
   rep=cid in h['casos_reparto'];ced=cc in h['cedulas']
   if not(rep or ced):continue
   m=mm[mid]
   if not m['clase_mapi'].startswith('IPM.Note'):continue
   actual=dest[mid];matched=sorted(expected.intersection(actual))
   entity_mentioned=bool(entity and h['entidades_mencionadas'].get(entity))
   role_mentioned=role in h['roles_mencionados'] or (role=='ultimoempleador' and 'empleador' in h['roles_mencionados'])
   date=local_date(m['envio_utc']);within=date is not None and start<=date<=end
   senders={norm(a) for a in h['remitentes_cabecera']+[m['remitente'] or ''] if '@' in a}
   if not h['saliente']:
    if within and senders.intersection(expected):incoming.append(mid)
    continue
   if not matched:
    if role=='paciente':
     # Sin contacto o direccion diferente: solo candidato si el asunto refiere al paciente.
     relevant=ced and (cc in h['cedulas_asunto'] or len(h['cedulas'])==1) and ('paciente' in plain(m['asunto']) or rep)
    else:relevant=ced and entity_mentioned and role_mentioned
    if not relevant:continue
   issues=[]
   if require_reparto and not rep:issues.append('REPARTO_NO_LOCALIZADO')
   if not ced:issues.append('CEDULA_NO_LOCALIZADA')
   distance=h['distancia_reparto_cedula'].get(str(cid),h['distancia_reparto_cedula'].get(cid))
   if rep and ced and distance is not None and distance>600 and len(h['casos_reparto'])>1:issues.append('ASOCIACION_REPARTO_CEDULA_POR_REVISAR')
   subject_numbers=re.findall(r'(?<!\d)\d{8,12}(?!\d)',m['asunto'] or '')
   if subject_numbers and cc not in subject_numbers:issues.append('ASUNTO_IDENTIFICA_OTRO_DOCUMENTO')
   if not matched:issues.append('SIN_CORREO_ESPERADO' if not expected else 'CORREO_DESTINO_DIFERENTE')
   if role!='paciente' and not entity_mentioned:issues.append('ENTIDAD_NO_CORROBORADA_EN_CONTEXTO')
   if role!='paciente' and not role_mentioned and not re.search(r'\b'+re.escape(role)+r'\b',plain(m['asunto'])):issues.append('ROL_NO_CORROBORADO_EN_CONTEXTO')
   # Los roles de una tabla de pacientes no son los roles destinatarios del correo.
   # Si el encabezado dirige expresamente a otro rol institucional, conservar la duda.
   routing=plain((m['asunto'] or '')+'\n'+re.split(r'(?i)me permito notificar|es de advertir',h['texto_principal'],maxsplit=1)[0])
   route_roles={r for r,p in {'afp':r'\bafp\b','eps':r'\beps\b','arl':r'\barl\b',
       'aseguradora':r'\baseguradora\b|\bseguros?\b'}.items() if re.search(p,routing)}
   if role in ('afp','eps','arl','aseguradora') and route_roles and role not in route_roles:
    issues.append('ENCABEZADO_DIRIGIDO_A_OTRO_ROL')
   if role in ('afp','aseguradora') and e['id_entidad'] in financial_domains and matched:
    if not any(a.rsplit('@',1)[-1] in financial_domains[e['id_entidad']] for a in matched):issues.append('CORREO_COMPARTIDO_CON_OTRO_ROL_O_ENTIDAD')
   candidate=dict(id_esperada=eid,id_caso=cid,cedula=cc,id_mensaje=mid,asunto=m['asunto'],fecha_envio_local=str(date) if date else None,
    en_ventana=within,prioridad_asunto=h['asunto_notificacion'],reparto_localizado=rep,cedula_localizada=ced,
    distancia_identificadores=distance,correos_coincidentes=matched,correos_destino=sorted(actual),motivos_revision=issues,
    etapa='ASUNTO_NOTIFICACION' if h['asunto_notificacion'] else 'RECUPERACION_OTROS_ASUNTOS')
   candidates.append(candidate)
   if not within:outside.append(mid);continue
   if not issues:strong.append(candidate)
   else:weak.append(candidate)
  # Primera via: asuntos de notificacion. Recuperacion si no hay atribucion completa en esa via.
  primary=[c for c in strong if c['prioridad_asunto']]
  accepted=primary or strong
  mids={c['id_mensaje'] for c in accepted};delivery=[];reading=[];failed=[];manual=[];negative=[]
  matched_addresses=set().union(*(set(c['correos_coincidentes']) for c in accepted)) if accepted else set()
  for ev in d['eventos']:
   if not mids or not ev_belongs(ev,mids) or not ev['destinatario_confirmado']:continue
   address=norm(ev['correo_afectado'])
   if address not in matched_addresses:continue
   when=local_date(ev['fecha_reporte_utc'] or mm.get(ev['id_aviso'],{}).get('envio_utc'))
   if when is None or not start<=when<=end:continue
   earliest=min(local_date(mm[mid]['envio_utc']) for mid in mids)
   if when<earliest:continue
   if ev['evento']=='ENTREGA':delivery.append(ev['id_aviso'])
   elif ev['evento']=='LECTURA':reading.append(ev['id_aviso'])
   elif ev['evento']=='DEVOLUCION':failed.append(ev['id_aviso'])
  review_mids=mids|{c['id_mensaje'] for c in weak}
  for mid,h in hh.items():
   if h['saliente'] or not review_mids:continue
   m=mm[mid];when=local_date(m['envio_utc'])
   if when is None or not start<=when<=end:continue
   linked={n for ref in refs[mid] for n in bymsgid.get(ref,[])}
   if not linked.intersection(review_mids):continue
   senders={norm(a) for a in h['remitentes_cabecera']+[m['remitente'] or ''] if '@' in a}
   if not senders.intersection(matched_addresses or expected):continue
   main=plain(h['texto_principal'])
   if re.search(r'no soy|no corresponde|equivocad|no es mi|desconozco',main):negative.append(mid)
   elif mids and re.search(r'^\s*(?:si[ ,]*)?recibido\b|confirmo.{0,25}recep|acuso.{0,15}recib',main):manual.append(mid)
  reasons=[]
  if negative or (delivery and failed):state='COINCIDENCIA_AMBIGUA';reasons.append('OBJECION_IDENTIDAD_O_EVIDENCIA_CONTRADICTORIA')
  elif reading:state='LECTURA_REPORTADA'
  elif delivery or manual:state='ENTREGA_REPORTADA'
  elif mids:state='ENVIO_LOCALIZADO'
  elif weak or incoming:
   state='COINCIDENCIA_AMBIGUA';reasons=sorted({a for c in weak for a in c['motivos_revision']})
   if incoming:reasons.append('RESPUESTA_SIN_ENVIO_COMPLETAMENTE_ATRIBUIBLE')
  else:state='SIN_EVIDENCIA_LOCALIZADA';reasons=['SIN_CANDIDATO_ATRIBUIBLE_EN_VENTANA']
  if outside:reasons.append('EXISTEN_CANDIDATOS_FUERA_DE_VENTANA')
  if not expected:reasons.append('ESPERADA_SIN_CORREO')
  results.append(dict(cedula=cc,id_caso=cid,id_esperada=eid,reparto=e['reparto_paciente'],audiencia=str(start),fin_ventana=str(end),
   tipo_parte=role,entidad=entity,estado=state,mensajes_envio=sorted(mids),entregas=sorted(set(delivery+manual)),lecturas=sorted(set(reading)),
   devoluciones=sorted(set(failed)),objeciones=negative,acuses_manuales=manual,
   etapa_busqueda='ASUNTO_NOTIFICACION' if primary else 'RECUPERACION_OTROS_ASUNTOS' if strong else 'SIN_ATRIBUCION_COMPLETA',
   motivos=sorted(set(reasons)),candidatos_revision=sorted({c['id_mensaje'] for c in weak}|set(incoming)),mensajes_fuera_ventana=sorted(set(outside))))
 assert len(results)==len(d['esperadas'])==155 and len({r['id_esperada'] for r in results})==155
 assert {r['cedula'] for r in results}==set(d['cedulas'])
 summary=[]
 for cc in d['cedulas']:
  rr=[r for r in results if r['cedula']==cc];ct=Counter(r['estado'] for r in rr)
  summary.append(dict(cedula=cc,audiencia=rr[0]['audiencia'],reparto=rr[0]['reparto'],esperadas=len(rr),**dict(ct)))
 report=dict(fecha='2026-12-09',modo='PILOTO_LOCAL_SOLO_LECTURA',version_regla=f'piloto-asunto-reparto-cedula-{window_days}d-v1' if require_reparto else f'piloto-asunto-cedula-{window_days}d-sin-reparto-v1',
  reparto_obligatorio=require_reparto,ventana_dias=window_days,
  criterio_muestra=d['criterio'],reglas=[f'Ventana audiencia a audiencia+{window_days} dias, inclusiva, America/Bogota.',
  'Priorizar asunto notificacion/dictamen, despues reparto y cedula en asunto/cuerpo; recuperar otros asuntos si no hay coincidencia completa.',
  'Confirmar correo esperado, entidad y rol. Ausencia de identificador/correo discrepante produce revision, no positivo.',
  'Acuses vinculados por referencias, destinatario afectado y fecha; no acreditar retransmisiones ni banderas locales como entrega/lectura.',
  'ARL Sura/Colmena: plataforma propia. No se leen adjuntos binarios. Sin escritura a tablas de resultados.',
  'Sin revision contextual automatizada de IA externa; candidatos no resueltos quedan ambiguos para la segunda etapa.'],
  cedulas=40,casos=len({e['id_caso'] for e in d['esperadas']}),esperadas=155,estados=dict(Counter(r['estado'] for r in results)),
  cobertura=corpus['cobertura'],conteos_cuerpos=corpus['conteos'],resumen_por_cedula=summary,detalle=results,candidatos=candidates)
 if not require_reparto:
  report['reglas'][1]='Priorizar asunto notificacion/dictamen, cedula en asunto/cuerpo y recuperar otros asuntos. Reparto solo informativo, no obligatorio.'
  report['reglas'][2]='Confirmar cedula, correo esperado, entidad y rol. Correo discrepante u otra duda produce revision, no positivo.'
 (target/'RESULTADO.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 def write(name,data,fields):
  with (target/name).open('w',encoding='utf-8-sig',newline='') as f:
   w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
   for row in data:w.writerow({k:' | '.join(map(str,row.get(k,[]))) if isinstance(row.get(k),list) else row.get(k,0) for k in fields})
 states=['ENVIO_LOCALIZADO','ENTREGA_REPORTADA','LECTURA_REPORTADA','SIN_EVIDENCIA_LOCALIZADA','COINCIDENCIA_AMBIGUA','REQUIERE_VALIDACION_PLATAFORMA']
 write('RESUMEN_40_CEDULAS.csv',summary,['cedula','audiencia','reparto','esperadas']+states)
 write('DETALLE_155_ESPERADAS.csv',results,['cedula','id_caso','id_esperada','reparto','audiencia','fin_ventana','tipo_parte','entidad','estado','etapa_busqueda','mensajes_envio','entregas','lecturas','devoluciones','candidatos_revision','mensajes_fuera_ventana','motivos'])
 print(json.dumps({'cedulas':40,'casos':report['casos'],'esperadas':155,'estados':report['estados'],
  'candidatos':len(candidates),'con_envio_completo':sum(bool(r['mensajes_envio']) for r in results)},ensure_ascii=False))

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--sin-reparto',action='store_true')
 parser.add_argument('--dias',type=int,choices=(45,90),default=45)
 args=parser.parse_args()
 main(require_reparto=not args.sin_reparto,window_days=args.dias)
