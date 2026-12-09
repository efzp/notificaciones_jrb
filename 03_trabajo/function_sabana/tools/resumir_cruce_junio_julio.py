"""Cruce revisado de la cohorte explicita. No publica resultados ni modifica SQL."""
import csv,json,re
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'resultados'
data=json.loads((OUT/'cruce_junio_julio_20261203.json').read_text(encoding='utf-8'))
cohort=json.loads((OUT/'cohorte_junio_julio_20261203.json').read_text(encoding='utf-8'))['cedulas']
meta=json.loads((OUT/'origenes_cuerpos_diez_20261203.json').read_text(encoding='utf-8'))
review={r['id_mensaje']:r for r in json.loads((OUT/'revision_cuerpos_junio_julio_20261203.json').read_text(encoding='utf-8'))}
assert data['cedulas']==cohort and len(cohort)==20
assert len(data['casos'])==20 and len(data['esperadas'])==84
assert all('2026-06-01'<=c['fecha_audiencia']<'2026-08-01' for c in data['casos'])
assert all('2026-06-01'<=e['fecha_audiencia']<'2026-08-01' for e in data['esperadas'])
coverage=defaultdict(set);counts=Counter();hits=[];fragments=[]
for path in sorted(OUT.glob('cuerpos_junio_julio_carga*20261203.json')):
 part=json.loads(path.read_text(encoding='utf-8'))
 assert part['estado']=='COMPLETA' and not part['errores'],path.name
 start=part['inicio'];length=part['conteos']['leidos'];assert length==part['esperados']
 indexes=set(range(start,start+length));assert not coverage[part['id_carga']].intersection(indexes)
 coverage[part['id_carga']].update(indexes);counts.update(part['conteos']);hits+=part['coincidencias']
 fragments.append({'archivo':path.name,'id_carga':part['id_carga'],'inicio':start,'cantidad':length})
for load,positions in coverage.items():assert positions==set(range(sum(o['id_carga']==load for o in meta['origenes'])))
assert set(coverage)=={1,2,3,5,6} and counts['leidos']==9143 and counts['con_texto']==9140
messages={m['id_mensaje']:m for m in data['mensajes']}

def norm(s):
 s=s.strip().lower()
 if s.startswith('rfc822;'):s=s[7:].strip()
 if len(s)>=2 and s[0]==s[-1] and s[0] in "'\"":s=s[1:-1]
 return s.strip()

assignments={}
def put(cc,role,entity,ids,allowed=None,note='Identidad, actuacion, audiencia y sala revisadas en el piloto.'):
 target=[e for e in data['esperadas'] if e['cedula']==cc and e['tipo_parte']==role and e['id_entidad']==entity]
 assert len(target)==1,(cc,role,entity)
 observed=sorted({d['correo'] for d in data['destinatarios'] if d['id_mensaje'] in ids and d['tipo']==1 and d['correo']})
 if allowed is not None:
  allowed=allowed.split('|');assert set(allowed).issubset(observed),(cc,allowed,observed)
  observed=sorted(allowed)
 assignments[target[0]['id_esperada']]={'ids':ids,'observed':observed,'note':note}

alfa='citaciones.alfa@codess.org.co|servicioalcliente@segurosalfa.com.co'
sura='cevidayrentas@suramericana.com.co|rentasvitalicias@sura.com.co'
proteccion='recepciondocumental@proteccion.com.co'
porvenir='conceptorehabilitacion@porvenir.com.co'
porvenir2='conceptorehabilitacion@porvenir.com.co|porvenir@en-contacto.co'
put('1000003226','paciente',None,[4524,4525],'saraespitia963916@gmail.com')
for cc in ('1000049907','1000287374'):
 put(cc,'afp',32,[5851],proteccion)
 put(cc,'aseguradora',33,[5851],sura)
 put(cc,'aseguradora',34,[5851],'tosorio@asulado.com.co')
 put(cc,'eps',37,[5861])
put('1000049907','arl',10,[5823])
put('1000049907','paciente',None,[5918])
put('1000287374','paciente',None,[5920])
put('1000287374','ultimoempleador',6287,[5967])
put('1000064670','afp',7,[5343,5344],porvenir,'No atribuir a Porvenir el correo de Alfa aunque figure tambien entre los candidatos AFP del maestro.')
put('1000064670','aseguradora',9,[5343,5344],alfa)
put('1000064670','eps',8,[5329,5330])
put('1000064670','paciente',None,[5261,5263])
put('1000064670','ultimoempleador',6238,[5108])
put('1000220180','afp',7,[897],porvenir)
put('1000220180','aseguradora',9,[897],alfa,'Alfa figura expresamente en el cuerpo aunque el asunto solo menciona Porvenir.')
put('1000220180','arl',19,[882])
put('1000220180','eps',21,[886])
put('1000220180','paciente',None,[933])
put('1000220180','ultimoempleador',6168,[944])
for cc,pt,eps,employer,company in (
 ('1000253059',8175,[8179],8207,2029),('1000699318',8169,[8145,8146],8197,575)):
 put(cc,'afp',7,[8166],porvenir2)
 put(cc,'aseguradora',9,[8166],alfa,'Alfa figura expresamente en el cuerpo del envio colectivo.')
 put(cc,'arl',19,[8189])
 put(cc,'eps',21,eps)
 put(cc,'paciente',None,[pt])
 put(cc,'ultimoempleador',company,[employer])
put('1000253332','paciente',None,[6858],'adaniela2002@hotmail.com','No hay correo esperado; direccion observada en PST, pendiente de verificar e incorporar al maestro.')
put('1000253332','ultimoempleador',237,[6858],'servicioalcliente@segurosbolivar.com','El envio es notificacion al paciente y tambien incluye Bolivar; no se acredita automaticamente el rol de ultimo empleador.')
put('1000382962','paciente',None,[3595],'santiagogamboarojas@gmail.com','La entrega a Seguros Mundial del mismo mensaje no se acredita al paciente.')
put('1000470799','afp',32,[81],proteccion)
put('1000470799','aseguradora',33,[81],sura)
put('1000470799','eps',21,[124])
put('1000470799','paciente',None,[169])
put('1000470799','ultimoempleador',1207,[172,214,173],note='El correo esperado .co devuelve por DNS; reenvio a info@saitempsa.com con lectura recuperada del cuerpo del aviso20. El172 tiene campos de plantilla inconsistentes; el214 identifica correctamente al paciente.')
put('1000836069','afp',11,[7963,8085])
put('1000836069','eps',30,[7988],'botpbb01@suramericana.com.co|cedictamenjuntaseps@suramericana.com.co')
put('1000836069','paciente',None,[7973])
put('1000836069','ultimoempleador',3783,[7997])
put('1000852162','afp',7,[2706],porvenir)
put('1000852162','aseguradora',9,[2706],alfa)
put('1000852162','arl',19,[2700])
put('1000852162','eps',21,[2712])
put('1000852162','paciente',None,[2741,2823],note='El titular del correo esperado niega ser el paciente en2596. Hay reenvio a otro correo; su titularidad no esta validada. La entrega tecnica no subsana esta contradiccion.')
put('1000852162','ultimoempleador',5750,[2773])

manual={167906:5185,168400:5947,166525:170}
response_without_original={128701:7179,128700:7246}
auto_receipts={166524:15,167188:831,162663:2690,143949:8140}
institutional={143579:8081}

def refs(mid):return {r['valor_texto'] for r in data['referencias'] if r['id_mensaje']==mid and r['tipo'] in (1,2,3) and r['valor_texto']}
def belongs(event,ids):
 if event['id_mensaje_original'] in ids:return True
 if event['estado_vinculo']=='AMBIGUA':return bool(refs(event['id_aviso']).intersection(messages[mid]['message_id'] for mid in ids if messages[mid]['message_id']))
 return False

read_event=next(e for e in data['eventos'] if e['id_aviso']==20)
assert read_event['evento']=='LECTURA' and read_event['id_mensaje_original']==173 and read_event['estado_vinculo']=='VINCULADA'
assert review[20]['correos_principal']==['info@saitempsa.com'] and 'fue leído' in review[20]['texto_principal'].lower()
assert any(d['id_mensaje']==173 and d['correo']=='info@saitempsa.com' for d in data['destinatarios'])
assert 'no soy juan sebastián villamil montoya' in review[2596]['texto_principal'].lower()
assert messages[2596]['remitente']=='jsebastianbv@hotmail.com' and messages[2741]['message_id'] in refs(2596)

results=[]
for expected in data['esperadas']:
 eid=expected['id_esperada'];assignment=assignments.get(eid,{'ids':[],'observed':[],'note':'Sin envio atribuible en las fuentes revisadas.'})
 ids=assignment['ids'];observed=assignment['observed'];note=assignment['note']
 expected_rows=[c for c in data['contactos'] if c['id_esperada']==eid]
 expected_emails={norm(c['correo']) for c in expected_rows};matched=sorted(expected_emails.intersection(observed))
 for mid in ids:
  assert messages[mid]['clase_mapi']=='IPM.Note'
  assert any(h['id_mensaje']==mid and h['cedula']==expected['cedula'] for h in hits),(eid,mid)
  assert any(d['id_mensaje']==mid and d['correo'] in observed for d in data['destinatarios'])
 events=[e for e in data['eventos'] if belongs(e,ids)]
 exact=[e for e in events if e['estado_vinculo']=='VINCULADA' and e['coincide_destinatario'] and e['correo_afectado'] in observed]
 expected_events=[e for e in exact if e['correo_afectado'] in matched]
 delivery=[e['id_aviso'] for e in expected_events if e['evento']=='ENTREGA']
 failed=[e['id_aviso'] for e in expected_events if e['evento']=='DEVOLUCION']
 alternate=[e['id_aviso'] for e in exact if e['evento']=='ENTREGA' and e['correo_afectado'] not in matched]
 ambiguous=[e['id_aviso'] for e in events if e['estado_vinculo']=='AMBIGUA' and e['correo_afectado'] in observed]
 state=('SIN_ENVIO_LOCALIZADO' if not ids else 'SIN_CORREO_ESPERADO_CON_ENVIO' if not expected_emails else
  'ENVIO_CORREO_COINCIDENTE' if matched else 'CORREO_DIFERENTE_AL_ESPERADO')
 channel='CORREO';manual_ids=[];auto_ids=[];institution_ids=[];reply_ids=[]
 if expected['tipo_parte']=='arl' and expected['id_entidad'] in (15,29):
  channel='PLATAFORMA_PROPIA';state='REQUIERE_VALIDACION_PLATAFORMA';note='Regla del usuario: validar registro en plataforma propia; no se exige evidencia PST.'
 if eid in manual:
  mid=manual[eid]
  assert norm(messages[mid]['remitente']) in expected_emails
  assert refs(mid).intersection(messages[m]['message_id'] for m in ids)
  assert re.match(r'(?i)^recibido\b',review[mid]['texto_principal'])
  manual_ids=[mid]
 if eid in response_without_original:
  mid=response_without_original[eid];state='RESPUESTA_SIN_ORIGINAL_LOCALIZADO';reply_ids=[mid]
  assert not any(m['message_id'] in refs(mid) for m in data['mensajes'] if m['clase_mapi']=='IPM.Note')
  note='Respuesta con identidad y audiencia corroboradas en el texto citado; original no localizado en SQL/PST. No reconstruir un envio como si se hubiera extraido.'
  if eid==128701:assert review[mid]['texto_principal'].lower()=='si recibido' and norm(messages[mid]['remitente']) in expected_emails
 if eid in auto_receipts:
  mid=auto_receipts[eid];assert refs(mid).intersection(messages[m]['message_id'] for m in ids)
  assert 'radicada' in review[mid]['texto_principal'].lower();auto_ids=[mid]
 if eid in institutional:
  mid=institutional[eid];assert norm(messages[mid]['remitente']) in expected_emails
  assert refs(mid).intersection(messages[m]['message_id'] for m in ids)
  assert 'fue notificada' in review[mid]['texto_principal'].lower();institution_ids=[mid]
 if eid==169207:state='REVISION_ROL_DESTINATARIO'
 if eid==162664:state='REVISION_IDENTIDAD_DESTINATARIO';reply_ids=[2596]
 if expected['entidad']=='CESANTE':note+=' Revisar si CESANTE debe generar una obligacion de empleador.'
 patient_marker=expected['tipo_parte']=='paciente' and any('sincorreo' in e for e in expected_emails)
 if patient_marker:note+=' El correo esperado parece un marcador interno sin correo; requiere revisar su uso para paciente.'
 group_ids={messages[mid]['message_id'] or 'id:'+str(mid) for mid in ids}
 times=sorted({str(datetime.fromisoformat(messages[mid]['envio_utc'])-timedelta(hours=5)) for mid in ids if messages[mid]['envio_utc']})
 days=sorted({(datetime.fromisoformat(t).date()-datetime.fromisoformat(expected['fecha_audiencia']).date()).days for t in times})
 pattern=re.compile(r'(?<!\d)'+r'[. \u00a0-]*'.join(expected['cedula'])+r'(?!\d)')
 sources=[]
 if any(pattern.search(messages[mid]['asunto'] or '') for mid in ids):sources.append('ASUNTO')
 if any(a['id_mensaje'] in ids and pattern.search(a['nombre'] or '') for a in data['adjuntos']):sources.append('NOMBRE_ADJUNTO')
 if ids:sources.append('CUERPO')
 results.append(dict(cedula=expected['cedula'],id_caso=expected['id_caso'],id_esperada=eid,
  audiencia=expected['fecha_audiencia'],sala=expected['sala'],rol=expected['tipo_parte'],entidad=expected['entidad'],
  canal=channel,resultado_cruce=state,estado_preparacion=expected['estado_preparacion'],
  mensajes=ids,fuentes_identidad=sources,correos_esperados=sorted(expected_emails),correos_observados=observed,correos_coincidentes=matched,
  entrega_tecnica_correo_esperado=bool(delivery),avisos_entrega_esperado=delivery,
  devolucion_correo_esperado=bool(failed),avisos_devolucion_esperado=failed,
  avisos_entrega_alternativo=alternate,avisos_entrega_ambiguos=ambiguous,
  acuses_manuales_correlacionados=manual_ids,radicados_institucionales=auto_ids,acuses_institucionales= institution_ids,
  respuestas_revision=reply_ids,lectura_alternativa_en_cuerpo=[20] if eid==166526 else [],
  correo_lectura_alternativa='info@saitempsa.com' if eid==166526 else None,
  identidad_destinatario_objetada=eid==162664,marcador_sin_correo=patient_marker,
  copias_mismo_message_id=len(ids)>len(group_ids),envios_colombia=times,dias_calendario_desde_audiencia=days,
  contacto_jnc_sin_revision_historica=any(c['referencia_jnc_sin_validacion_historica'] for c in expected_rows),
  plazo='NO_EVALUADO_REGLA_PENDIENTE',nota=note))

states=dict(Counter(r['resultado_cruce'] for r in results))
expected_counts={'ENVIO_CORREO_COINCIDENTE':34,'CORREO_DIFERENTE_AL_ESPERADO':17,'SIN_CORREO_ESPERADO_CON_ENVIO':1,
 'RESPUESTA_SIN_ORIGINAL_LOCALIZADO':2,'REVISION_ROL_DESTINATARIO':1,'REVISION_IDENTIDAD_DESTINATARIO':1,
 'REQUIERE_VALIDACION_PLATAFORMA':6,'SIN_ENVIO_LOCALIZADO':22}
assert states==expected_counts,states
summary=[]
for cc in cohort:
 group=[r for r in results if r['cedula']==cc];counter=Counter(r['resultado_cruce'] for r in group)
 summary.append(dict(cedula=cc,audiencia=group[0]['audiencia'],sala=group[0]['sala'],esperadas=len(group),
  envio_correo_coincidente=counter['ENVIO_CORREO_COINCIDENTE'],correo_diferente=counter['CORREO_DIFERENTE_AL_ESPERADO'],
  plataforma=counter['REQUIERE_VALIDACION_PLATAFORMA'],sin_envio=counter['SIN_ENVIO_LOCALIZADO'],
  respuestas_sin_original=counter['RESPUESTA_SIN_ORIGINAL_LOCALIZADO'],
  revisiones=counter['REVISION_ROL_DESTINATARIO']+counter['REVISION_IDENTIDAD_DESTINATARIO'],
  sin_correo_esperado_con_envio=counter['SIN_CORREO_ESPERADO_CON_ENVIO'],
  entregas_sin_objecion_identidad=sum(bool(r['avisos_entrega_esperado']) and not r['identidad_destinatario_objetada'] for r in group),
  acuses_manuales=sum(bool(r['acuses_manuales_correlacionados']) for r in group)))
receipt_summary=dict(entregas_correo_esperado_sin_objecion_identidad=sum(bool(r['avisos_entrega_esperado']) and not r['identidad_destinatario_objetada'] for r in results),
 entrega_tecnica_con_identidad_objetada=sum(bool(r['avisos_entrega_esperado']) and r['identidad_destinatario_objetada'] for r in results),
 obligaciones_con_devolucion_esperado=sum(r['devolucion_correo_esperado'] for r in results),
 acuses_manuales_correlacionados=sum(bool(r['acuses_manuales_correlacionados']) for r in results),
 acuses_institucionales=sum(bool(r['acuses_institucionales']) for r in results),
 radicados_institucionales_correlacionados=sum(bool(r['radicados_institucionales']) for r in results),
 obligaciones_con_lectura_alternativa_recuperada=sum(bool(r['lectura_alternativa_en_cuerpo']) for r in results))
incidents=[
 {'cedula':'1000852162','tipo':'IDENTIDAD_OBJETADA','mensaje':2596,'detalle':'El remitente del correo esperado niega ser el paciente; conservar entrega tecnica y objecion de identidad separadas. Reenvio2823 a otro correo sin titularidad validada.'},
 {'cedula':'1000470799','tipo':'DEVOLUCION_Y_REENVIO','mensaje':20,'detalle':'El esperado incapacidades@saitempsa.co devuelve por dominio inexistente (2466/2474). El reenvio173 a info@saitempsa.com tiene aviso MAPI de lectura20 con SMTP expreso en el cuerpo.'},
 {'cedula':'1000470799','tipo':'ADJUNTO_EN_CORREO_DE_OTRO_PACIENTE','mensaje':171,'detalle':'Asunto y destinatario corresponden a otro paciente; no acreditar al caso por encontrar su cedula en un adjunto.'},
 {'cedula':'1000470799','tipo':'ENTIDADES_ADICIONALES','mensajes':[67,136],'detalle':'Correos a EPS Sanitas y Colpensiones no se atribuyen a esperadas EPS Famisanar ni AFP Proteccion.'},
 {'cedula':'1000470799','tipo':'PLANTILLA_INCONSISTENTE','mensaje':172,'detalle':'Campos de referencia muestran fecha como nombre/cedula; el cuerpo contiene tabla del caso. El214 conserva referencia personal correcta.'},
 {'cedula':'1000253332','tipo':'CONTACTO_PACIENTE_AUSENTE','mensaje':6858,'detalle':'La esperada paciente esta SIN_CORREO; se encontro envio a adaniela2002@hotmail.com. No se actualizo el contacto automaticamente.'},
 {'cedula':'1000225371','tipo':'CONTACTO_PACIENTE_POR_REVISAR','detalle':'Correo esperado felectronicasincorreo@juntaregionalbogota.co parece marcador interno, no contacto validado del paciente.'}
]
report=dict(fecha='2026-12-03',modo='PILOTO_SOLO_LECTURA',cedulas=cohort,
 periodo_audiencia={'desde_inclusiva':'2026-06-01','hasta_exclusiva':'2026-08-01'},
 filtro_fecha_envio_pst=None,casos=len(data['casos']),esperadas=len(results),estados=states,evidencias=receipt_summary,
 resumen_por_cedula=summary,detalle=results,incidencias=incidents,cobertura_cuerpos=dict(counts),tramos=fragments,
 cedulas_con_mencion_cuerpo=sorted({h['cedula'] for h in hits}),
 reglas=['La lista de20 cedulas es la indicada por el usuario; casos, esperadas y contactos se limitan a audiencias junio/julio2026.',
 'La fecha del envio no se limita a junio/julio; conservar envios posteriores de audiencias del periodo.',
 'ARL Sura y Colmena requieren soporte de plataforma propia; ausencia en PST no es incumplimiento.',
 'Cruzar caso, actuacion, audiencia/sala y entidad/rol; cedula en cuerpo citado o adjunto de otro paciente no basta.',
 'Comparar SMTP exacto normalizado conservando discrepancias y fuentes. No reutilizar el correo de Alfa para acreditar Porvenir.',
 'Separar envio, solicitud, entrega, devolucion, lectura, radicado institucional y acuse manual. Las evidencias se atribuyen al destinatario concreto.',
 'Una objecion expresa de identidad impide acreditar al paciente aunque exista entrega tecnica al correo esperado.',
 'El acuse manual debe estar en texto principal y correlacionado por remitente y referencias; si falta original, conservar revision.',
 'Resolver duplicados antes de confirmar acuses ambiguos. Mantener la devolucion y el reenvio a correo alternativo como hechos separados.',
 'Lectura recuperada del cuerpo exige clase MAPI de lectura, referencia unica y SMTP expreso coincidente con destinatario original; no se deduce de una palabra del asunto.',
 'No declarar cumplimiento ni plazo sin regla definida; tres cuerpos no aportaron texto recuperable y no se leyeron PDF binarios.'])
base=OUT/'RESULTADO_CRUCE_JUNIO_JULIO_20_CEDULAS_20261203'
base.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
for suffix,records in (('',results),('_RESUMEN',summary)):
 with base.with_name(base.name+suffix).with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as stream:
  writer=csv.DictWriter(stream,fieldnames=list(records[0]),delimiter=';');writer.writeheader()
  for row in records:writer.writerow({k:' | '.join(map(str,v)) if isinstance(v,list) else v for k,v in row.items()})
base.with_name(base.name+'_REGLAS').with_suffix('.txt').write_text('\n'.join(f'{i}. {r}' for i,r in enumerate(report['reglas'],1)),encoding='utf-8')
print(json.dumps({'estados':states,'evidencias':receipt_summary,'resumen':summary},ensure_ascii=True))
