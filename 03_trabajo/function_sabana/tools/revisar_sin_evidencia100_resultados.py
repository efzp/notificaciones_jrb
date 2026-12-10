"""Registra la revision contextual de los candidatos. No actualiza SQL ni llama IA externa."""
import json
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'resultados/sin_evidencia100_20261209'

def main():
 d=json.loads((OUT/'paquetes_revision.json').read_text(encoding='utf-8'))
 attachments=json.loads((OUT/'coincidencias_adjuntos.json').read_text(encoding='utf-8'))
 target={x['esperada']['id_esperada']:x for x in d['obligaciones']};assert len(target)==100
 changes={}
 def add(eid,mids,category,reason,state='COINCIDENCIA_AMBIGUA'):
  x=target[eid];cards={c['id_mensaje']:c for c in x['candidatos'] if c['en_ventana']}
  ats=[a for a in attachments if a['id_esperada']==eid and a['id_mensaje'] in mids and a['en_ventana']]
  assert all(mid in cards or any(a['id_mensaje']==mid for a in ats) for mid in mids)
  changes[eid]=dict(estado_propuesto=state,categoria=category,motivo=reason,id_mensajes=mids,
   requiere_revision_humana=state=='COINCIDENCIA_AMBIGUA',aplicado_sql=False,
   evidencia_cuerpo=[cards[mid] for mid in mids if mid in cards],evidencia_nombre_adjunto=ats)
 add(159311,[4584,4585],'IDENTIDAD_SOLO_EN_NOMBRE_ADJUNTO',
  'Envio masivo dirigido a Salud Total, audiencia 10 julio y envio 16 julio. Destinatario medicinalaboraldg@saludtotal.com.co coincide con la esperada; adjunto 93349342 - 8084 JOSE EGIDO LEYTON CRUZ.pdf identifica cedula y nombre. El cuerpo no contiene al paciente y tampoco dice EPS. Las dos copias no cuentan como dos obligaciones. No se abrio el PDF ni se infiere entrega.',state='ENVIO_LOCALIZADO')
 add(165679,[359,274],'CEDULA_MALFORMADA_CON_ACUSE_HUMANO',
  'La esperada identifica 1019146655; asunto/cuerpo escriben 101914665523. Coinciden nombre, audiencia 4 junio, envio 16 junio, contacto del paciente y cedula correcta en el nombre del PDF. Respuesta 274 desde el correo esperado confirma recibido. Requiere resolver discrepancia documental antes de acreditar automaticamente entrega; no truncar cedulas globalmente.')
 add(165687,[365,2402,267],'CEDULA_MALFORMADA_CON_DEVOLUCION',
  'La esperada identifica 1026553072; asunto/cuerpo escriben 102655307225. Nombre, audiencia 4 junio, envio 16 junio, correo esperado y nombre del PDF coinciden. Aviso 2402/reporte3121 devuelve el correo esperado por buzón sin espacio (452 4.2.2). Lectura267 corresponde al reenvio378 hacia Seguros del Estado, no al paciente; no acredita lectura ni entrega al paciente.')
 add(123910,[8370],'EMPLEADOR_SIN_CONTACTO_ESPERADO',
  'Correo saliente del 30 junio dirigido nominalmente a Avianca con cedula, nombre y audiencia 10 junio. Destino mnieves@grupoagrovid.com; la esperada no tiene contacto. La diferencia de dominio exige verificar representacion y contacto; no asumir que pertenece a Avianca.')
 add(125286,[8684],'EMPLEADOR_SIN_CONTACTO_ESPERADO',
  'Correo saliente del 1 julio dirigido a Turflor SAS, audiencia 22 junio y cedula/nombre correctos. Destino contratacionturflor@gmail.com; no existe contacto en la esperada. Validar e incorporar contacto con procedencia antes de atribucion automatica.')
 add(169533,[5010,5011],'CONTACTO_ALTERNATIVO_ASULADO',
  'Envio del 17 julio con paciente/cédula y audiencia 11 julio, encabezado Asulado y destinatario tosorio@asulado.com.co. La esperada usa notificacionesjudiciales@asulado.com.co. Es un contacto corporativo alternativo por validar, no debe sustituirse automaticamente; dos copias del mismo contexto.')
 add(130596,[7463,7497],'RESPUESTA_INSTITUCIONAL_SIN_ORIGINAL',
  'Respuesta de Famisanar con radicado 5001-2026-E-466701; hilo citado identifica paciente/cédula, audiencia 16 julio y envio 28 julio con destinatarios institucionales. No se localizo como mensaje independiente el original saliente atribuible a esa obligacion. El remitente correspondenciaV2@famisanar.com.co no pertenece a los contactos esperados. Conservar como candidato de radicacion, no acreditar automaticamente entrega.')
 detail=[]
 for eid,x in target.items():
  e=x['esperada'];within=[c for c in x['candidatos'] if c['en_ventana']]
  has_attach=any(a['id_esperada']==eid and a['en_ventana'] for a in attachments)
  decision=changes.get(eid,dict(estado_propuesto='SIN_EVIDENCIA_LOCALIZADA',
   categoria='CONTEXTO_NO_ATRIBUIBLE' if within or has_attach else 'SIN_NUEVO_CANDIDATO_ATRIBUIBLE_EN_VENTANA',
   motivo='Las coincidencias corresponden a otro destinatario, entidad, audiencia, nombre parcial o tramite de honorarios; no acreditan esta obligacion.' if within or has_attach else 'No se encontro envio atribuible en el corpus inspeccionado dentro de 90 dias. No demuestra que no se haya notificado.',
   id_mensajes=sorted({c['id_mensaje'] for c in within}),requiere_revision_humana=False,aplicado_sql=False))
  detail.append(dict(id_esperada=eid,cedula=e['cedula'],fecha_audiencia=e['fecha_audiencia'],tipo_parte=e['tipo_parte'],entidad=e['entidad'],
   estado_sql_original='SIN_EVIDENCIA_LOCALIZADA',**decision))
 counts=dict(Counter(x['estado_propuesto'] for x in detail));assert counts=={'SIN_EVIDENCIA_LOCALIZADA':93,'COINCIDENCIA_AMBIGUA':6,'ENVIO_LOCALIZADO':1}
 categories=dict(Counter(x['categoria'] for x in detail));assert categories['CONTEXTO_NO_ATRIBUIBLE']==24 and categories['SIN_NUEVO_CANDIDATO_ATRIBUIBLE_EN_VENTANA']==69
 result=dict(modalidad='REVISION_CONTEXTUAL_ASISTENTE_SIN_API_IA_EXTERNA',criterio=d['criterio'],muestra=100,cedulas=len({x['cedula'] for x in detail}),
  ventana_dias=90,cobertura=d['cobertura'],cuerpos=d['cuerpos'],nombres_adjuntos_inspeccionados=15884,
  pdfs_abiertos=0,estados_propuestos=counts,categorias=categories,notificaciones_con_hallazgos_relevantes=7,actualizaciones_sql=0,detalle=detail)
 (OUT/'RESULTADO_REVISION.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
 lines=['REVISION DE 100 SIN EVIDENCIA - JUNIO/JULIO 2026',d['criterio'],'9143 mensajes revisados;9140 cuerpos verificados y3 sin cuerpo;15884 nombres de adjuntos, sin abrir PDFs.',
  'Propuesta contextual:1 envio localizado,6 ambiguas para revision y93 sin evidencia atribuible. SQL permanece sin cambios.','']
 for x in detail:
  lines.append(f"{x['id_esperada']} | {x['cedula']} | {x['tipo_parte']} | {x['entidad']} | {x['estado_propuesto']} | mensajes {x['id_mensajes']} | {x['motivo']}")
 (OUT/'RESUMEN_REVISION.txt').write_text('\n'.join(lines),encoding='utf-8')
 print(json.dumps({k:v for k,v in result.items() if k not in ('detalle','cobertura','criterio')},ensure_ascii=True))

if __name__=='__main__':main()
