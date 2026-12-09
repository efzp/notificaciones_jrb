"""Piloto auditado de veinte cedulas: evidencia local, sin escrituras SQL ni dictamen de cumplimiento."""
import csv,json,re
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'resultados'
data=json.loads((OUT/'cruce_veinte_cedulas_20261203.json').read_text(encoding='utf-8'))
meta=json.loads((OUT/'origenes_cuerpos_diez_20261203.json').read_text(encoding='utf-8'))
coverage=defaultdict(set);body_counts=Counter();hits=[];evidence=[]
for path in sorted(OUT.glob('cuerpos_veinte_carga*20261203.json')):
 part=json.loads(path.read_text(encoding='utf-8'))
 assert part['estado']=='COMPLETA' and not part['errores'],path.name
 start=part['inicio'];size=part['conteos']['leidos']
 assert size==part['esperados']
 indexes=set(range(start,start+size));assert not coverage[part['id_carga']].intersection(indexes)
 coverage[part['id_carga']].update(indexes);body_counts.update(part['conteos']);hits.extend(part['coincidencias'])
 evidence.append({'archivo':path.name,'id_carga':part['id_carga'],'inicio':start,'cantidad':size})
for load in coverage:
 assert coverage[load]==set(range(sum(o['id_carga']==load for o in meta['origenes'])))
assert set(coverage)=={1,2,3,5,6} and body_counts['leidos']==9143
assert body_counts['con_texto']==9140 and body_counts['sin_cuerpo_textual_recuperable']==3

# Adjudicaciones del piloto, verificadas contra identidad, audiencia, sala y rol en asunto/cuerpo.
# Las direcciones se asignan al rol concreto; no se usa toda la lista del correo colectivo.
assignments={
 159284:([4524,4525],['saraespitia963916@gmail.com'],'Dictamen de paciente, audiencia 10 julio, sala3; dos copias con mismo Message-ID.'),
 168376:([5851],['recepciondocumental@proteccion.com.co'],'PROTECCION en asunto, cedula en cuerpo y PDF; audiencia24 julio, sala3.'),
 168377:([5823],['comunicacionesmedicinalaboralarl@axacolpatria.co'],'AXA ARL en asunto, cedula en cuerpo y PDF; audiencia24 julio, sala3.'),
 168378:([5851],['cevidayrentas@suramericana.com.co','rentasvitalicias@sura.com.co'],'Suramericana en asunto colectivo; direcciones distintas del maestro.'),
 168379:([5851],['tosorio@asulado.com.co'],'Asulado en asunto colectivo; entrega al correo alternativo, no al esperado.'),
 168380:([5861],['notificacioneslabbta@epssanitas.com'],'EPS Sanitas en asunto, cedula en cuerpo y PDF; audiencia24 julio, sala3.'),
 168381:([5918],['ac7752314@gmail.com'],'Dictamen de paciente, audiencia24 julio, sala3.'),
 167902:([5343,5344],['conceptorehabilitacion@porvenir.com.co'],'Porvenir en asunto colectivo; no atribuirle el correo de Alfa aunque figure como esperado de AFP.'),
 167904:([5343,5344],['citaciones.alfa@codess.org.co','servicioalcliente@segurosalfa.com.co'],'Alfa en asunto colectivo; audiencia17 julio, sala3; copias con mismo Message-ID.'),
 167905:([5329,5330],['maria.joyar@nuevaeps.com.co','medicina.laboral@nuevaeps.com.co','sandra.patino@nuevaeps.com.co'],'Nueva EPS en asunto; acuses existentes con vinculo ambiguo a dos copias.'),
 167906:([5261,5263],['eatefania3232@gmail.com'],'Dictamen de paciente, audiencia17 julio, sala3. Respuesta expresa Recibido en5185.'),
 167907:([5108],['afiliaciones.servicios@gmail.com'],'Hallazgo solo por cuerpo: NOTIFICACION EMPLEADOR, cedula, empresa, audiencia17 julio y sala3; sin PDF nominal.')
}

def normalize(value):
 value=value.strip().lower()
 if value.startswith('rfc822;'):value=value[7:].strip()
 if len(value)>=2 and value[0]==value[-1] and value[0] in "'\"":value=value[1:-1]
 return value.strip()

messages={m['id_mensaje']:m for m in data['mensajes']}
assert messages[5185]['remitente']=='eatefania3232@gmail.com'
assert messages[5185]['envio_utc']>messages[5261]['envio_utc']
assert any(r['id_mensaje']==5185 and r['tipo']==1 and r['valor_texto']==messages[5261]['message_id'] for r in data['referencias'])
manual_body=json.loads((OUT/'revision_cuerpos_veinte_20261203.json').read_text(encoding='utf-8'))
assert next(r['extracto'] for r in manual_body if r['id_mensaje']==5185).lstrip().startswith('Recibido\n')

results=[]
for expected in data['esperadas']:
 eid=expected['id_esperada'];ids,observed,note=assignments.get(eid,([],[],'Sin envio atribuible en asunto, adjuntos ni cuerpos recuperados.'))
 contacts=[c for c in data['contactos'] if c['id_esperada']==eid]
 expected_emails={normalize(c['correo']) for c in contacts};matched=sorted(expected_emails.intersection(observed))
 for mid in ids:
  assert messages[mid]['clase_mapi']=='IPM.Note'
  assert any(h['id_mensaje']==mid and h['cedula']==expected['cedula'] for h in hits)
  assert any(d['id_mensaje']==mid and d['correo'] in observed for d in data['destinatarios'])
 events=[e for e in data['eventos'] if e['id_mensaje_original'] in ids and e['estado_vinculo']=='VINCULADA' and e['coincide_destinatario'] and e['correo_afectado'] in observed]
 confirmed=[e for e in events if e['correo_afectado'] in matched]
 delivery=any(e['evento']=='ENTREGA' for e in confirmed)
 state=('SIN_ENVIO_LOCALIZADO' if not ids else 'CORREO_DIFERENTE_AL_ESPERADO' if not matched else
  'ENTREGA_REPORTADA_CORREO_ESPERADO' if delivery else 'ENVIO_COMPATIBLE_SIN_CONFIRMACION_FINAL')
 channel='CORREO';manual=[];ambiguous=[]
 if expected['tipo_parte']=='arl' and expected['id_entidad'] in (15,29):
  channel='PLATAFORMA_PROPIA';state='REQUIERE_VALIDACION_PLATAFORMA'
  note='Regla del usuario: ARL Sura y Colmena se registran en plataforma propia; soporte pendiente de verificar.'
 if eid==167905:
  ambiguous=[e['id_aviso'] for e in data['eventos'] if e['estado_vinculo']=='AMBIGUA' and e['correo_afectado'] in observed]
  assert set(ambiguous)=={5064,5065,5066}
  state='REVISION_ENTREGA_POR_DUPLICADOS'
 if eid==167906:manual=[5185];state='ACUSE_MANUAL_RECIBIDO'
 if expected['entidad']=='CESANTE':note+=' Revisar si CESANTE debe generar obligacion de empleador; no se excluye automaticamente.'
 groups={messages[mid]['message_id'] or 'id:'+str(mid) for mid in ids}
 times=sorted({str(datetime.fromisoformat(messages[mid]['envio_utc'])-timedelta(hours=5)) for mid in ids if messages[mid]['envio_utc']})
 days=sorted({(datetime.fromisoformat(t).date()-datetime.fromisoformat(expected['fecha_audiencia']).date()).days for t in times})
 sources=[]
 pattern=re.compile(r'(?<!\d)'+r'[. \u00a0-]*'.join(expected['cedula'])+r'(?!\d)')
 if any(pattern.search(messages[mid]['asunto'] or '') for mid in ids):sources.append('ASUNTO')
 if any(a['id_mensaje'] in ids and pattern.search(a['nombre'] or '') for a in data['adjuntos']):sources.append('NOMBRE_ADJUNTO')
 if ids:sources.append('CUERPO')
 results.append(dict(cedula=expected['cedula'],id_caso=expected['id_caso'],id_esperada=eid,
  fecha_audiencia=expected['fecha_audiencia'],sala=expected['sala'],rol=expected['tipo_parte'],entidad=expected['entidad'],
  estado_preparacion=expected['estado_preparacion'],canal=channel,resultado=state,
  fuentes_identidad=sources,mensajes=ids,grupos_message_id=len(groups),copias_mismo_message_id=len(ids)>len(groups),
  correos_esperados=sorted(expected_emails),correos_observados=observed,correos_coincidentes=matched,
  envios_colombia=times,dias_calendario_desde_audiencia=days,avisos_entrega_esperado=[e['id_aviso'] for e in confirmed if e['evento']=='ENTREGA'],
  avisos_entrega_alternativo=[e['id_aviso'] for e in events if e['evento']=='ENTREGA' and e not in confirmed],
  avisos_entrega_ambiguos=ambiguous,respuestas_acuse_manual=manual,
  lectura_tecnica_confirmada=False,plazo='NO_EVALUADO_REGLA_PENDIENTE',
  contacto_jnc_sin_revision_historica=any(c['referencia_jnc_sin_validacion_historica'] for c in contacts),nota=note))

states=dict(Counter(r['resultado'] for r in results))
assert len(results)==74 and len(data['cedulas'])==20
assert states=={'ENVIO_COMPATIBLE_SIN_CONFIRMACION_FINAL':6,'SIN_ENVIO_LOCALIZADO':56,
 'REQUIERE_VALIDACION_PLATAFORMA':6,'ENTREGA_REPORTADA_CORREO_ESPERADO':1,
 'CORREO_DIFERENTE_AL_ESPERADO':3,'REVISION_ENTREGA_POR_DUPLICADOS':1,'ACUSE_MANUAL_RECIBIDO':1},states
summary=[]
for cc in data['cedulas']:
 group=[r for r in results if r['cedula']==cc]
 summary.append(dict(cedula=cc,casos=len([c for c in data['casos'] if c['cedula']==cc]),esperadas=len(group),
  con_envio_y_correo_coincidente=sum(bool(r['correos_coincidentes']) for r in group),
  con_entrega_esperado=sum(r['resultado']=='ENTREGA_REPORTADA_CORREO_ESPERADO' for r in group),
  acuse_manual=sum(r['resultado']=='ACUSE_MANUAL_RECIBIDO' for r in group),
  revision_entrega_duplicados=sum(r['resultado']=='REVISION_ENTREGA_POR_DUPLICADOS' for r in group),
  correo_diferente=sum(r['resultado']=='CORREO_DIFERENTE_AL_ESPERADO' for r in group),
  plataforma=sum(r['canal']=='PLATAFORMA_PROPIA' for r in group),
  sin_envio=sum(r['resultado']=='SIN_ENVIO_LOCALIZADO' for r in group)))
rules=[
 'Separar canal antes de cruzar: ARL Sura y Colmena requieren evidencia de su plataforma propia, solo en rol ARL.',
 'Cruzar por obligacion y caso, cedula completa, audiencia y sala; no fusionar varios casos de una cedula ni usar coincidencias numericas parciales.',
 'Identificar en asunto, nombre de adjunto o cuerpo, incluidos HTML y RTF; separar texto actual de citas de mensajes previos.',
 'Exigir actuacion y destinatario compatibles: dictamen para paciente/entidad y comunicacion de resultado para empleador; el empleador puede estar identificado solo en el cuerpo.',
 'Validar entidad y rol en envios colectivos antes de comparar correos; no propagar el contacto de Alfa a Porvenir ni interpretar ENTIDAD REMITENTE como destinatario.',
 'Comparar SMTP exacto normalizando mayusculas, espacios exteriores, prefijo rfc822 y comillas; no corregir dominios o nombres automaticamente. Conservar discrepancias y procedencia JNC/Canopus.',
 'Confirmar entrega/devolucion/lectura solo con referencia y destinatario verificables; solicitudes, copias internas y avisos Relayed.DR no prueban entrega final ni lectura.',
 'Registrar acuse manual solo cuando el texto principal expresa recepcion, el remitente corresponde al destinatario y la respuesta referencia el envio; no confundir POR FAVOR CONFIRMAR RECIBIDO citado con respuesta.',
 'Agrupar copias con mismo Message-ID para revision sin borrar filas ni contar envios extra; no resolver automaticamente acuses que SQL conserva ambiguos.',
 'Guardar fecha de envio y dias transcurridos, pero no declarar cumplimiento o vencimiento hasta definir plazo y evidencia exigida por actuacion. Sin evidencia localizada no equivale a incumplimiento.'
]
report=dict(fecha='2026-12-03',modo='PILOTO_SOLO_LECTURA',cedulas=data['cedulas'],casos=len(data['casos']),esperadas=len(results),
 estados=states,resumen_por_cedula=summary,detalle=results,reglas=rules,
 cobertura_cuerpos=dict(body_counts),tramos=evidence,cedulas_halladas_en_cuerpos=sorted({h['cedula'] for h in hits}),
 mensajes_con_coincidencia_cuerpo=sorted({h['id_mensaje'] for h in hits}),
 hallazgo_solo_cuerpo={'id_mensaje':5108,'id_esperada':167907},
 limites=['Tres mensajes sin cuerpo textual recuperable.','No se leyo el contenido de PDF ni se modificaron tablas SQL.',
 'La vigencia historica de contactos JNC y los soportes de plataformas propias no se validaron.','No se declaro cumplimiento ni incumplimiento.'])
base=OUT/'RESULTADO_CRUCE_VEINTE_CEDULAS_20261203'
base.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
for suffix,records in (('',results),('_RESUMEN',summary)):
 with base.with_name(base.name+suffix).with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as f:
  writer=csv.DictWriter(f,fieldnames=list(records[0]),delimiter=';');writer.writeheader()
  for row in records:writer.writerow({k:' | '.join(map(str,v)) if isinstance(v,list) else v for k,v in row.items()})
base.with_name(base.name+'_REGLAS').with_suffix('.txt').write_text('\n'.join(f'{i}. {rule}' for i,rule in enumerate(rules,1)),encoding='utf-8')
print(json.dumps({'estados':states,'cobertura':dict(body_counts),'resumen':summary},ensure_ascii=True))
