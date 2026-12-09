"""Consolida tramos verificados del diagnostico, sin escribir en SQL."""
import csv,json
from collections import Counter,defaultdict
from pathlib import Path

root=Path(__file__).resolve().parents[1]
out=root/'resultados'
metadata=json.loads((out/'origenes_cuerpos_diez_20261203.json').read_text(encoding='utf-8'))
coverage=defaultdict(set);counts=Counter();hits=[];evidence=[]
for path in sorted(out.glob('cuerpos_diez_carga*20261203.json')):
 part=json.loads(path.read_text(encoding='utf-8'))
 assert not part['errores'],part['errores']
 start=part.get('inicio',0);size=part['conteos']['leidos']
 if part['estado']!='COMPLETA':assert part['id_carga']==1 and start==0 and size==2700
 indexes=set(range(start,start+size))
 assert not coverage[part['id_carga']].intersection(indexes),'TRAMOS_SOLAPADOS'
 coverage[part['id_carga']].update(indexes)
 counts.update(part['conteos']);hits.extend(part['coincidencias'])
 evidence.append({'archivo':path.name,'id_carga':part['id_carga'],'inicio':start,'cantidad':size})
for load in coverage:
 expected=sum(o['id_carga']==load for o in metadata['origenes'])
 assert coverage[load]==set(range(expected)),('COBERTURA_INCOMPLETA',load)
assert counts['leidos']==9143
assert counts['con_texto']==9140
assert counts['sin_cuerpo_textual_recuperable']==3
assert {h['cedula'] for h in hits}=={'1000003226','1000049907'}
unique=sorted({h['id_mensaje'] for h in hits})
assert len(unique)==11
previous=json.loads((out/'RESULTADO_CRUCE_DIEZ_CEDULAS_20261203.json').read_text(encoding='utf-8'))
for row in previous['detalle']:
 row['mensajes_cuerpo_con_cedula']=[m for m in row['mensajes'] if any(h['id_mensaje']==m and h['cedula']==row['cedula'] for h in hits)]
 row['cuerpo_corrobora_cedula_actuacion_audiencia_sala']=bool(row['mensajes_cuerpo_con_cedula'])
 row['indicio_retransmision_al_paciente']=(4235 if row['id_esperada']==159284 else 5921 if row['id_esperada']==168381 else None)
 row['lectura_atribuible']=False
summary={
 'fecha':'2026-12-03','modo':'SOLO_LECTURA','mensajes_revisados':counts['leidos'],
 'cuerpos_con_texto_recuperado':counts['con_texto'],'sin_cuerpo_textual_recuperable':3,
 'conteos_formatos':dict(counts),'errores_lectura':0,'cargas_completas':sorted(coverage),
 'tramos':evidence,'cedulas_con_coincidencia':sorted({h['cedula'] for h in hits}),
 'mensajes_coincidentes':unique,'coincidencias':hits,'nuevas_cedulas_frente_al_piloto':0,
 'avisos_retransmision':[4234,4235,5921],'entregas_internas_no_propagadas':[4236,4237],
 'resumen_cruce_sin_cambios':previous['estados'],
 'interpretacion':'El cuerpo corrobora dictamen, audiencia y sala en los envios ya localizados. Los avisos Relayed.DR no confirman entrega final ni lectura; declaran falta de notificacion del servidor destino.',
 'limites':['Tres mensajes no tienen cuerpo textual recuperable.','Se busco cedula completa, incluyendo separadores de puntos/espacios/guiones, en texto, HTML visible y RTF convertido.',
 'Una mencion en cuerpo o asunto citado no confirma por si sola una notificacion ni entrega al destinatario.',
 'No se leyo contenido binario de PDF ni se modificaron tablas SQL.','Solo se guardaron fragmentos de coincidencia, no cuerpos completos.']}
(out/'BUSQUEDA_CUERPOS_DIEZ_CEDULAS_20261203.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
base=out/'RESULTADO_CRUCE_DIEZ_CEDULAS_CON_CUERPOS_20261203'
base.with_suffix('.json').write_text(json.dumps(previous,ensure_ascii=False,indent=2),encoding='utf-8')
with base.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as stream:
 writer=csv.DictWriter(stream,fieldnames=list(previous['detalle'][0]),delimiter=';');writer.writeheader()
 for row in previous['detalle']:writer.writerow({k:' | '.join(map(str,v)) if isinstance(v,list) else v for k,v in row.items()})
print(json.dumps({k:v for k,v in summary.items() if k not in {'coincidencias','limites','tramos'}},ensure_ascii=False))
