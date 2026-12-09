"""Adjudicacion explicita del piloto; no es el motor general de cumplimiento."""
import csv
import json
import re
from collections import Counter
from datetime import datetime,timedelta
from pathlib import Path

root=Path(__file__).resolve().parents[1]
x=json.loads((root/'resultados/cruce_diez_cedulas_20261203.json').read_text(encoding='utf-8'))
# Cada asignacion se reviso contra cedula exacta, adjunto, asunto, audiencia y rol.
# Los roles institucionales aparecen explicitamente en el asunto; paciente en el asunto y correo Canopus.
assignments={
 159284:([4524,4525],['saraespitia963916@gmail.com'],'Paciente; audiencia 10 de julio en carpeta; dos registros con el mismo Message-ID.'),
 168376:([5851],['recepciondocumental@proteccion.com.co'],'PROTECCION explicita en asunto con audiencia 24 de julio.'),
 168377:([5823],['comunicacionesmedicinalaboralarl@axacolpatria.co'],'AXA y ARL explicitas en asunto con audiencia 24 de julio.'),
 168378:([5851],['cevidayrentas@suramericana.com.co','rentasvitalicias@sura.com.co'],'SEGUROS DE VIDA SURAMERICANA explicita en asunto; correos diferentes al maestro.'),
 168379:([5851],['tosorio@asulado.com.co'],'ASULADO explicita en asunto; correo diferente al maestro.'),
 168380:([5861],['notificacioneslabbta@epssanitas.com'],'EPS SANITAS explicita en asunto con audiencia 24 de julio.'),
 168381:([5918],['ac7752314@gmail.com'],'Paciente identificado en asunto y adjunto; audiencia 24 de julio en carpeta.')
}

def normalize(s):
 s=s.strip().lower()
 if s.startswith('rfc822;'):s=s[7:].strip()
 if len(s)>=2 and s[0]==s[-1] and s[0] in "'\"":s=s[1:-1]
 return s.strip()

result=[]
for expected in x['esperadas']:
 eid=expected['id_esperada']; mid,observed,note=assignments.get(eid,([],[],'No se encontro mensaje atribuible por cedula y rol en asunto/nombres de adjuntos.'))
 contacts=[c for c in x['contactos'] if c['id_esperada']==eid]
 emails={normalize(c['correo']) for c in contacts}
 matched=sorted(emails.intersection(observed))
 messages=[m for m in x['mensajes'] if m['id_mensaje'] in mid]
 pattern=re.compile(r'(?<!\d)'+re.escape(expected['cedula'])+r'(?!\d)')
 for message in messages:
  assert any(a['id_mensaje']==message['id_mensaje'] and pattern.search(a['nombre'] or '') for a in x['adjuntos'])
  assert any(d['id_mensaje']==message['id_mensaje'] and d['correo'] in observed for d in x['destinatarios'])
 events=[e for e in x['eventos'] if e['id_mensaje_original'] in mid and e['estado_vinculo']=='VINCULADA' and e['coincide_destinatario'] and e['correo_afectado'] in observed]
 confirmed=[e for e in events if e['correo_afectado'] in matched]
 status=('SIN_ENVIO_LOCALIZADO' if not mid else 'CORREO_DIFERENTE_AL_ESPERADO' if not matched else
  'ENTREGA_REPORTADA_CORREO_ESPERADO' if any(e['evento']=='ENTREGA' for e in confirmed) else 'ENVIO_COMPATIBLE_SIN_ACUSE_ATRIBUIBLE')
 channel='CORREO'
 if expected['tipo_parte']=='arl' and expected['id_entidad'] in (15,29):
  channel='PLATAFORMA_PROPIA'
  status='REQUIERE_VALIDACION_PLATAFORMA'
  note='Regla indicada por el usuario el 2026-12-03: ARL Sura y ARL Colmena requieren registro en plataforma propia. La ausencia en PST no acredita falta de notificacion. Registro y soporte de plataforma pendientes de verificar.'
 if expected['entidad']=='CESANTE':note+=' Revisar si CESANTE debe generar obligacion de ultimoempleador; no se excluyo del universo.'
 sent=sorted({str(datetime.fromisoformat(m['envio_utc'])-timedelta(hours=5)) for m in messages if m['envio_utc']})
 result.append(dict(cedula=expected['cedula'],id_caso=expected['id_caso'],id_esperada=eid,
  audiencia=expected['fecha_audiencia'],sala=expected['sala'],rol=expected['tipo_parte'],entidad=expected['entidad'],
  estado_preparacion=expected['estado_preparacion'],correos_esperados=sorted(emails),mensajes=mid,
  correos_observados=observed,correos_coincidentes=matched,envios_colombia=sent,
  resultado=status,canal_validacion=channel,avisos_correo_esperado=[e['id_aviso'] for e in confirmed],
  avisos_correo_alternativo=[e['id_aviso'] for e in events if e not in confirmed],
  lectura_atribuible=any(e['evento']=='LECTURA' for e in events),plazo='NO_EVALUADO_REGLA_PENDIENTE',
  nota=note))
assert len(result)==33
counts=dict(Counter(r['resultado'] for r in result))
assert counts=={'ENVIO_COMPATIBLE_SIN_ACUSE_ATRIBUIBLE':4,'SIN_ENVIO_LOCALIZADO':23,'ENTREGA_REPORTADA_CORREO_ESPERADO':1,'CORREO_DIFERENTE_AL_ESPERADO':2,'REQUIERE_VALIDACION_PLATAFORMA':3},counts
summary=[]
for cedula in x['cedulas']:
 group=[r for r in result if r['cedula']==cedula]
 summary.append(dict(cedula=cedula,casos=len([c for c in x['casos'] if c['cedula']==cedula]),esperadas=len(group),
  sin_correo=sum(r['estado_preparacion']=='SIN_CORREO' for r in group),
  con_envio_compatible=sum(bool(r['correos_coincidentes']) for r in group),
  correo_diferente=sum(r['resultado']=='CORREO_DIFERENTE_AL_ESPERADO' for r in group),
  sin_envio_localizado=sum(r['resultado']=='SIN_ENVIO_LOCALIZADO' for r in group),
  requiere_validacion_plataforma=sum(r['resultado']=='REQUIERE_VALIDACION_PLATAFORMA' for r in group)))
out={'fecha':'2026-12-03','modo':'PILOTO_SOLO_LECTURA','resumen':summary,'estados':counts,'detalle':result,
 'limites':['No se modificaron esperadas, contactos ni resultados operativos.','No se marco cumplimiento ni se evaluo plazo sin regla definida.',
 'ARL Sura y ARL Colmena usan plataforma propia por instruccion del usuario; solo aplica al rol ARL, no a EPS ni aseguradoras Sura. No se presume registro completado.',
 'No se leyeron cuerpos ni contenido binario de adjuntos. Ausencia de coincidencia en metadatos no prueba ausencia de envio.',
 'Los contactos JNC sin revision historica siguen siendo referencias; la coincidencia no acredita vigencia a la fecha del envio.',
 'Los dos registros 4524 y 4525 comparten Message-ID y metadatos; se trataron como un grupo candidato, sin eliminar filas SQL.',
 'La respuesta entrante 4238 de Seguros Bolivar no se uso para confirmar entrega al paciente.',
 'El numero 8064/8657 del nombre de PDF no se equiparo al reparto REP de Sabana.']}
base=root/'resultados/RESULTADO_CRUCE_DIEZ_CEDULAS_20261203'
base.with_suffix('.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
with base.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as f:
 writer=csv.DictWriter(f,fieldnames=list(result[0]),delimiter=';');writer.writeheader()
 for r in result:writer.writerow({k:' | '.join(map(str,v)) if isinstance(v,list) else v for k,v in r.items()})
print(json.dumps({'resumen':summary,'estados':counts},ensure_ascii=False))
