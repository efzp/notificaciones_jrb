"""Adjudicaciones contextuales documentadas de la auditoria; sin escrituras SQL."""
import json,sys
from pathlib import Path
from collections import Counter,defaultdict
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'resultados/validacion_prioritarios100_20261210'

def main():
 s=json.loads((OUT/'snapshot.json').read_bytes());d=json.loads((OUT/'REVISION_DIRECTA.json').read_text(encoding='utf-8'))
 cases={x['caso']['id_caso']:x for x in d['casos_revisados']};es=defaultdict(list);rr={r['id_esperada']:r for r in s['resultados']}
 for e in s['esperadas']:es[e['id_caso']].append(e)
 priorities=[x for x in d['casos_revisados'] if x['caso']['id_caso']==x['caso']['id_caso_priorizado']];assert len(priorities)==100
 contacts=defaultdict(set)
 for c in s['contactos']:contacts[c['id_esperada']].add(c['correo'].lower())
 found={};additional=[]
 def patient(cid):return next(e for e in es[cid] if e['tipo_parte']=='paciente')
 def card(cid,mid):return next(c for c in cases[cid]['candidatos'] if c['id_mensaje']==mid)
 def add(cid,category,mids,reason):
  e=patient(cid)
  assert all(card(cid,mid)['en_ventana'] for mid in mids)
  found[cid]=dict(categoria=category,id_mensajes=mids,motivo=reason,requiere_revision=True,aplicado_sql=False)
 for cid,mid in [(2745,7628),(2026,8427),(2038,8431),(2040,8429)]:
  c=card(cid,mid);e=patient(cid)
  assert c['cedula'] and c['nombre'] and c['remitente'].lower() in contacts[e['id_esperada']]
  add(cid,'ACUSE_HUMANO_SIN_ORIGINAL_INDEPENDIENTE',[mid],
   'Respuesta desde el correo esperado que confirma recibido del dictamen. El hilo identifica cedula, nombre y audiencia correctos; no se localizo el envio original como mensaje independiente. Revisar correlacion del hilo para acreditar entrega; fechas de envio citadas superan tres dias habiles.')
 c=card(7339,7853);ev=next(e for e in s['evidencia']['eventos'] if e['id_reporte']==2053)
 assert c['saliente'] and c['cedula'] and c['nombre'] and 'teresamejia1907@hotmail.com' in c['destinatarios']
 assert ev['id_mensaje_original']==7853 and ev['id_aviso']==7851 and ev['evento']=='ENTREGA' and ev['destinatario_confirmado'] and ev['correo_afectado']=='teresamejia1907@hotmail.com'
 add(7339,'ENTREGA_REPORTADA_CONTACTO_CORREGIDO',[7853,7851],
  'El reenvio declara expresamente autorizada teresamejia1907@hotmail.com, mientras la esperada usa Gmail. Corresponde a cedula 52751225, dictamen 11junio2026 y Sala2. Envio 13agosto,63dias calendario/41habiles despues; entrega tecnica al Hotmail confirmada por reporte2053 vinculado7853. No confundir con reporte2054 a destinataria interna. Actualizar contacto solo tras revision de procedencia; no se acredita envio oportuno ni lectura.')
 add(7353,'NOTIFICACION_REFERIDA_EN_HILO_DE_APELACION',[7855],
  'El reenvio interno contiene escrito de la paciente desde correo esperado y cita notificacion del 21julio a ese mismo correo, dictamen 11junio2026/Sala2. La paciente menciona notificacion recibida y presenta recurso. Evidencia contextual, no acuse de la Junta al recurso ni original saliente independiente. El envio referido seria extemporaneo:25habiles; requiere reconstruccion controlada.')
 # Evidencia para EPS, diferente de la obligacion del paciente.
 for cid,mid,rad,send in [(7314,2427,'5001-2026-E-374889','2026-06-11'),(7315,2427,'5001-2026-E-374889','2026-06-11'),
  (7309,2427,'5001-2026-E-374889','2026-06-11'),(7379,2386,'5001-2026-E-378849','2026-06-12'),(7375,2386,'5001-2026-E-378849','2026-06-12')]:
  e=next(e for e in es[cid] if e['tipo_parte']=='eps' and 'FAMISANAR' in (e['entidad'] or '').upper());c=card(cid,mid)
  assert c['cedula'] and c['en_ventana'] and c['remitente'].lower()=='famibpms@famisanar.com.co'
  additional.append(dict(id_caso=cid,cedula=e['cedula'],id_esperada=e['id_esperada'],tipo_parte='eps',id_mensaje=mid,radicado=rad,
   envio_referido=send,envio_referido_oportuno=True,estado_sql=rr[e['id_esperada']]['estado_revision_notificacion'],
   motivo='Radicacion de Famisanar; hilo y tabla identifican paciente, audiencia y Sala2. Fecha citada de envio dentro de3habiles. Original no localizado como mensaje independiente. Requiere correlacion y validacion de contactos; no acredita notificacion al paciente.',aplicado_sql=False))
 details=[]
 no_contact=[]
 for x in priorities:
  c=x['caso'];cid=c['id_caso'];e=patient(cid)
  other_positive=[o['caso'] for o in d['casos_revisados'] if o['caso']['cedula']==c['cedula'] and o['caso']['id_caso']!=cid and o['caso']['paciente'] in ('ENVIO_LOCALIZADO','ENTREGA_REPORTADA','LECTURA_REPORTADA')]
  if cid in found:decision=found[cid]
  elif other_positive:
   decision=dict(categoria='ENVIO_EN_OTRA_AUDIENCIA_O_REPARTO',id_mensajes=[],motivo='Existe envio atribuible para otro caso de la misma cedula, con audiencia y/o reparto distintos. No se reutiliza para cerrar este caso.',otros_casos=[o['id_caso'] for o in other_positive],aplicado_sql=False)
  elif not contacts[e['id_esperada']]:
   decision=dict(categoria='PACIENTE_SIN_CONTACTO_EN_FUENTES',id_mensajes=[],motivo='Sin correo esperado y sin contacto utilizable en la vista de origen. Completar informacion y validar autorizacion.',aplicado_sql=False);no_contact.append(c['cedula'])
  else:decision=dict(categoria='SIN_NUEVA_EVIDENCIA_ATRIBUIBLE_AL_PACIENTE',id_mensajes=[],motivo='La busqueda ampliada no permite atribuir envio al paciente para su caso prioritario. Los contextos de otras entidades, audiencias o nombres parciales no acreditan esa notificacion.',aplicado_sql=False)
  ds=[r for r in d['esperadas'] if r['id_caso']==cid]
  details.append(dict(orden=c['orden_seleccion'],cedula=c['cedula'],nombre=c['nombre_paciente'],id_caso=cid,reparto=c['reparto_paciente'],audiencia=c['fecha_audiencia'],sala=c['sala'],
   id_esperada_paciente=e['id_esperada'],estado_paciente_sql=c['paciente'],contactos=sorted(contacts[e['id_esperada']]),
   hallazgos_otros_terceros=[a for a in additional if a['id_caso']==cid],estados_por_obligacion=[dict(id_esperada=r['id_esperada'],tipo_parte=r['tipo_parte'],entidad=r['entidad'],estado=r['estado_sql'],motivos=r['resultado_motor']['motivos']) for r in ds],**decision))
 categories=dict(Counter(r['categoria'] for r in details))
 assert sorted(categories.values())==[1,1,2,3,4,89],categories
 assert not d['diferencias_reproduccion_motor']
 report=dict(pacientes=100,casos=103,esperadas=len(s['esperadas']),mensajes=d['mensajes'],cuerpos=d['cuerpos'],
  fechas_regla='3dias habiles desde audiencia sobre envio;90dias ventana de busqueda',reproduccion_motor_sin_diferencias=True,
  estados_sql=dict(Counter(r['estado_revision_notificacion'] for r in s['resultados'])),categorias_paciente_prioritario=categories,
  casos_prioritarios_sala2=sum(r['sala']==2 for r in details),pacientes_sin_correo=no_contact,
  entrega_directa_contacto_corregido=1,acuses_humanos_paciente_sin_original=4,hilos_recurso_con_notificacion_referida=1,
  radicaciones_eps_notificaciones=5,radicaciones_eps_correos_distintos=2,radicaciones_eps=additional,
  elementos_nativos=sum(r['mensajes_pst'] for r in json.loads((OUT/'INVENTARIO_NATIVO_CONTRA_SQL.json').read_text(encoding='utf-8'))),
  elementos_reunion_excluidos=7,actualizaciones_sql=0,detalle_pacientes=details)
 (OUT/'RESULTADO_VALIDACION.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 text=['VALIDACION DIRECTA DE100PACIENTES PRIORITARIOS - 10DIC2026','100cedulas/103casos/665obligaciones.9143mensajes revisados:9140textos SHA verificados y3SIN_CUERPO.',
  'Inventario nativo9150elementos:7reuniones excluidas por tipo, sin perdida de mensajes admitidos. Motor reproducido sin diferencias. SQL no actualizado.',
  'Hallazgos:1entrega acontacto corregido,4acuses humanos sin original,1notificacion citada en recurso;5obligacionesEPS conradicacion en2correos distintos.',
  '90casosprioritarios deSala2;PSTjunioSala2 solo325mensajes,carpetas tempranas con3/1/1/5mensajes. La ausencia en estos archivos no prueba ausencia de notificacion.',
  '3pacientes sin contacto utilizable en fuentes: '+', '.join(no_contact),'']
 for r in details:
  text.extend([f"{r['orden']:03d}. {r['cedula']} | {r['nombre']} | caso{r['id_caso']} | audiencia{r['audiencia']} | sala{r['sala']}",
   f"  SQL: {r['estado_paciente_sql']} | Revision: {r['categoria']} | mensajes {r['id_mensajes']}",
   '  '+r['motivo']])
  for a in r['hallazgos_otros_terceros']:text.append(f"  EPS: mensaje{a['id_mensaje']} radicado{a['radicado']} envio citado{a['envio_referido']} oportuno;correlacion pendiente.")
 (OUT/'RESUMEN_VALIDACION_100_PACIENTES.txt').write_text('\n'.join(text),encoding='utf-8')
 print(json.dumps({k:v for k,v in report.items() if k not in ('detalle_pacientes','radicaciones_eps')},ensure_ascii=True))

if __name__=='__main__':main()
