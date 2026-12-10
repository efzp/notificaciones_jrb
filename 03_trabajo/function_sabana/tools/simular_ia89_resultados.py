"""Registra adjudicaciones contextuales revisadas por el asistente, no un motor LLM productivo."""
import json,csv
from pathlib import Path
from collections import Counter
from datetime import datetime,timedelta
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'resultados/piloto40_20261209';OUT=BASE/'ia_89'


def main():
 baseline=json.loads((BASE/'sin_reparto/RESULTADO.json').read_text(encoding='utf-8'))
 packets=json.loads((OUT/'paquetes_revision.json').read_text(encoding='utf-8'))
 target={e['id_esperada']:e for e in packets['obligaciones']};assert len(target)==89
 decisions={}
 def review(eid,mid,category,reason):
  e=target[eid];card=next(c for c in e['candidatos_en_ventana'] if c['id_mensaje']==mid)
  assert card['cedula_localizada'] or card['nombre_coincidente']
  date=datetime.fromisoformat(card['fecha_envio_local']).date();start=datetime.fromisoformat(e['audiencia']).date()
  assert start<=date<=start+timedelta(days=45)
  assert card['audiencia_contextos']
  decisions[eid]=dict(id_esperada=eid,cedula=e['cedula'],tipo_parte=e['tipo_parte'],entidad=e['entidad'],
   estado_anterior='SIN_EVIDENCIA_LOCALIZADA',estado_simulado='COINCIDENCIA_AMBIGUA',categoria=category,
   motivo=reason,evidencias_id_mensaje=[mid],fecha_evidencia=card['fecha_envio_local'],
   requiere_revision_humana=True,aplicable_automaticamente=False,
   evidencia=dict(asunto=card['asunto'],hash_texto=card['hash_texto'],correos_destino=card['correos_destino'],
    correos_esperados_coincidentes=card['correos_esperados_coincidentes'],
    destinatario_contextual=card['encabezado_contextual'][:800],fragmentos_identidad=card['fragmentos'][:2],
    contexto_audiencia=card['audiencia_contextos'][:1]))
 for eid,mid in ((168378,5851),(168397,5851),(166523,81)):
  review(eid,mid,'CONTACTO_ALTERNATIVO_ASEGURADORA',
   'El encabezado nombra Seguros de Vida Suramericana; el cuerpo identifica paciente y audiencia, y hay destinatarios cevidayrentas@suramericana.com.co/rentasvitalicias@sura.com.co. No coinciden con los contactos esperados. Verificar vigencia y uso del contacto antes de acreditar la obligacion.')
 for eid in (168379,168398):
  review(eid,5851,'CONTACTO_ALTERNATIVO_ASEGURADORA',
   'El encabezado nombra Asulado y el cuerpo incluye paciente y audiencia. Destinatario observado tosorio@asulado.com.co, distinto de notificacionesjudiciales@asulado.com.co. Evidencia de envio a un contacto alternativo; no se valida su uso ni se modifica el maestro automaticamente.')
 for eid in (128700,128838):
  review(eid,7246,'RESPUESTA_INSTITUCIONAL_SIN_ORIGINAL',
   'Respuesta de correspondenciaV2@famisanar.com.co con radicado 5001-2026-E-447238. El hilo citado identifica audiencia del 2 de julio y los pacientes. No se localizo el original saliente como mensaje independiente; la direccion de respuesta difiere de los contactos esperados. Verificar correlacion y destinatario antes de acreditar entrega.')
 review(169207,6858,'ROL_DEL_TERCERO_POR_VALIDAR',
  'El envio identifica paciente y audiencia e incluye servicioalcliente@segurosbolivar.com. La esperada trata a Seguros Comerciales Bolivar como ultimoempleador, pero el mensaje se dirige al paciente y no acredita expresamente ese rol. Revisar asignacion de rol y contacto, sin convertirlo en notificacion de empleador confirmada.')
 review(165104,3798,'CANAL_DESPACHO_JUDICIAL_POR_REVISAR',
  'Remision de dictamen del caso y fecha coincidentes a Fiscalia Segunda Local de Ubate. El propio correo declara que el despacho se encargara de la comunicacion; no es evidencia directa de notificacion al paciente ni coincide con sus correos esperados. Revisar canal y soporte posterior; no inferir validez legal ni entrega al paciente.')
 assert len(decisions)==9
 rejected=0;without_context=0
 for eid,e in target.items():
  if eid in decisions:continue
  if not e['candidatos_en_ventana']:
   category='SIN_NUEVA_EVIDENCIA_DE_IDENTIDAD_EN_VENTANA';without_context+=1
   reason='La recuperacion ampliada por contactos, nombres, cedula y fecha no encontro contexto atribuible suficiente. Los candidatos tardios, si existen, permanecen fuera del limite de45dias.'
  elif e['entidad']=='CESANTE':
   category='OBLIGACION_EMPLEADOR_POR_REVISAR';rejected+=1
   reason='Hay comunicaciones del paciente a otras partes, pero CESANTE no identifica un empleador notificado. Revisar si corresponde generar esta obligacion; no inferir un envio de empleador.'
  else:
   category='CONTEXTO_DE_OTRO_DESTINATARIO_O_ROL';rejected+=1
   reason='El contexto refiere al paciente o a una EPS distinta del rol de esta obligacion. La mencion del paciente en ese hilo no acredita envio a su AFP, aseguradora, empleador u otro destinatario.'
  decisions[eid]=dict(id_esperada=eid,cedula=e['cedula'],tipo_parte=e['tipo_parte'],entidad=e['entidad'],
   estado_anterior='SIN_EVIDENCIA_LOCALIZADA',estado_simulado='SIN_EVIDENCIA_LOCALIZADA',categoria=category,motivo=reason,
   evidencias_id_mensaje=sorted({c['id_mensaje'] for c in e['candidatos_en_ventana']}),
   candidatos_fuera_ventana=e['candidatos_fuera_de_ventana'],requiere_revision_humana=category=='OBLIGACION_EMPLEADOR_POR_REVISAR',aplicable_automaticamente=False)
 assert len(decisions)==89 and without_context==67 and rejected==13
 detail=[]
 for row in baseline['detalle']:
  copied=dict(row)
  if row['id_esperada'] in target:
   assert row['estado']=='SIN_EVIDENCIA_LOCALIZADA'
   copied['estado']=decisions[row['id_esperada']]['estado_simulado']
   copied['revision_contextual']=decisions[row['id_esperada']]
  detail.append(copied)
 before=dict(Counter(r['estado'] for r in baseline['detalle']));after=dict(Counter(r['estado'] for r in detail))
 assert after=={'ENVIO_LOCALIZADO':24,'COINCIDENCIA_AMBIGUA':33,'SIN_EVIDENCIA_LOCALIZADA':80,'REQUIERE_VALIDACION_PLATAFORMA':11,'ENTREGA_REPORTADA':7}
 assert sum(after.values())==155
 assert all(d['aplicable_automaticamente'] is False for d in decisions.values())
 report=dict(fecha='2026-12-09',modalidad='SIMULACION_REVISION_CONTEXTUAL_ASISTENTE_SIN_API_LLM_EXTERNA',
  entradas={'obligaciones':89,'cedulas':len({e['cedula'] for e in target.values()}),'mensajes_recuperacion_ampliada':sum(c['mensajes_revisados'] for c in packets['cobertura']),
   'obligaciones_con_contexto':22,'sin_nuevo_contexto':without_context,'contextos_descartados_otro_rol_u_obligacion':rejected},
  resultado={'nuevas_atribuciones_confirmadas':0,'nuevos_candidatos_para_revision':9,'siguen_sin_evidencia_atribuible':80},
  estados_globales_antes=before,estados_globales_simulados=after,decisiones=[decisions[eid] for eid in target],detalle_global_simulado=detail,
  validaciones={'89_ids_unicos':True,'155_obligaciones_conservadas':True,'ventana_45_dias_respetada':True,'31_atribuciones_previas_sin_cambios':True,
   '11_plataforma_sin_cambios':True,'0_llamadas_api_llm_externa':True,'0_escrituras_sql':True},
  limites=['Es una revision contextual realizada por el asistente con evidencia recuperada; no un benchmark ni una ejecucion de un modelo externo desplegado.',
   'Nueve propuestas ambiguas no equivalen a nueve notificaciones confirmadas. Requieren validar contactos, originales o canal/rol.',
   'La busqueda ampliada reviso502mensajes seleccionados por contactos/nombres/identificadores y fechas, sobre la cobertura inicial de9143mensajes. No es prueba de inexistencia de otros soportes.',
   'No se leyeron PDFs/adjuntos ni se validaron plataformas propias. No se modificaron contactos, funciones ni resultados productivos.'])
 (OUT/'RESULTADO_SIMULACION.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 def write(name,data,fields):
  with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
   w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
   for row in data:w.writerow({k:' | '.join(map(str,row.get(k,[]))) if isinstance(row.get(k),list) else row.get(k,'') for k in fields})
 fields=['id_esperada','cedula','tipo_parte','entidad','estado_anterior','estado_simulado','categoria','evidencias_id_mensaje','motivo','requiere_revision_humana','aplicable_automaticamente']
 write('DETALLE_89_OBLIGACIONES.csv',report['decisiones'],fields)
 write('NUEVOS_9_CANDIDATOS.csv',[d for d in report['decisiones'] if d['estado_simulado']=='COINCIDENCIA_AMBIGUA'],fields)
 comparison=[dict(estado=s,antes=before.get(s,0),simulado=after.get(s,0)) for s in ('ENVIO_LOCALIZADO','ENTREGA_REPORTADA','LECTURA_REPORTADA','COINCIDENCIA_AMBIGUA','SIN_EVIDENCIA_LOCALIZADA','REQUIERE_VALIDACION_PLATAFORMA')]
 write('COMPARACION_GLOBAL.csv',comparison,['estado','antes','simulado'])
 print(json.dumps({'entradas':report['entradas'],'resultado':report['resultado'],'global':after},ensure_ascii=False))

if __name__=='__main__':main()
