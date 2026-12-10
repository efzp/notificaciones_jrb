"""Recuperacion ampliada para revision contextual del asistente; sin API LLM ni escritura SQL."""
import json,re,sys,unicodedata
from pathlib import Path
from collections import defaultdict,Counter
from datetime import datetime,timedelta
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.piloto40_evaluar import norm,plain,local_date
from pst.bodies import extract_body
from pst.extract import folder_at
import pypff
OUT=ROOT/'resultados/piloto40_20261209';TARGET=OUT/'ia_89';WORK=ROOT.parents[1]

def main():
 s=json.loads((OUT/'snapshot.json').read_text(encoding='utf-8'))
 r=json.loads((OUT/'sin_reparto/RESULTADO.json').read_text(encoding='utf-8'))
 names=json.loads((TARGET/'nombres_casos.json').read_text(encoding='utf-8'))
 nn={n['id_caso']:n['nombre_paciente'] for n in names}
 expected={e['id_esperada']:e for e in s['esperadas']}
 targets=[x for x in r['detalle'] if x['estado']=='SIN_EVIDENCIA_LOCALIZADA'];assert len(targets)==89
 contacts=defaultdict(set);dest=defaultdict(set)
 for c in s['contactos']:contacts[c['id_esperada']].add(norm(c['correo']))
 for x in s['destinatarios']:
  if x['tipo'] in (1,2,3) and x['correo']:dest[x['id_mensaje']].add(norm(x['correo']))
 tokens={cid:set(re.findall('[a-z]+',plain(name)))-{'de','del','la','los'} for cid,name in nn.items()}
 primary=json.loads((OUT/'hallazgos_cuerpos.json').read_text(encoding='utf-8'))['hallazgos']
 prior={h['id_mensaje']:h for h in primary}
 mm={m['id_mensaje']:m for m in s['mensajes']}
 selected=defaultdict(set)
 for e in targets:
  start=datetime.fromisoformat(e['audiencia']).date();end=start+timedelta(days=45)
  for m in s['mensajes']:
   when=local_date(m['envio_utc'])
   if not m['clase_mapi'].startswith('IPM.Note') or when is None or not start<=when<=end:continue
   words=set(re.findall('[a-z]+',plain(m['asunto'])))
   name=tokens[e['id_caso']]
   named=len(name)>=3 and len(name.intersection(words))>=3 and len(name.intersection(words))/len(name)>=.75
   known=e['cedula'] in prior.get(m['id_mensaje'],{}).get('cedulas',[])
   if contacts[e['id_esperada']].intersection(dest[m['id_mensaje']]) or named or known:selected[m['id_mensaje']].add(e['id_esperada'])
 grouped=defaultdict(list)
 for mid in selected:grouped[mm[mid]['id_carga']].append(mm[mid])
 cards=defaultdict(list);coverage=[];body_count=Counter()
 months={6:'junio',7:'julio'}
 for load,rows in sorted(grouped.items()):
  aliases=sorted([a for a in s['archivos'] if a['id_carga']==load],key=lambda x:' V2' in x['nombre'])
  source=next(WORK/a['nombre'] for a in aliases if (WORK/a['nombre']).exists())
  before=source.stat();assert before.st_size==aliases[0]['tamano_bytes']
  f=pypff.file();folders={};verified=0
  print(json.dumps({'fase':'RECUPERANDO_CONTEXTO','carga':load,'mensajes':len(rows)}),flush=True)
  with source.open('rb') as stream:
   f.open_file_object(stream)
   try:
    for m in sorted(rows,key=lambda m:(m['ruta_indices'],m['indice_en_carpeta'])):
     key=m['ruta_indices']
     if key not in folders:folders[key]=folder_at(f,json.loads(key))
     native=folders[key].get_sub_message(m['indice_en_carpeta']);assert int(native.identifier)==m['identificador_pst']
     b=extract_body(native);assert b['estado']==m['estado_cuerpo']
     if b['estado']=='GUARDADO':assert b['sha256_texto']==m['hash_texto_almacenado']
     body_count[b['estado']]+=1;verified+=1
     body=b.get('texto','');joined=(m['asunto'] or '')+'\n'+body;folded=plain(joined)
     for eid in selected[m['id_mensaje']]:
      e=next(x for x in targets if x['id_esperada']==eid);start=datetime.fromisoformat(e['audiencia']).date()
      cc=re.compile(r'(?<!\d)'+r'[. \u00a0-]*'.join(e['cedula'])+r'(?!\d)');cc_matches=list(cc.finditer(joined))
      name=tokens[e['id_caso']];name_windows=[]
      for anchor in sorted(name,key=len,reverse=True)[:2]:
       for match in re.finditer(r'\b'+re.escape(anchor)+r'\b',folded):
        begin=max(0,match.start()-130);end=min(len(folded),match.end()+130)
        words=set(re.findall('[a-z]+',folded[begin:end]))
        if len(name)>=3 and len(name.intersection(words))>=3 and len(name.intersection(words))/len(name)>=.75:name_windows.append((begin,end))
      if not cc_matches and not name_windows:continue
      datepattern=rf'(?<!\d)0?{start.day}[\s./-]*(?:de[\s./-]*)?{months[start.month]}[\s./-]*(?:de[\s./-]*)?(?:2026|26)(?!\d)|(?<!\d)0?{start.day}[./-]0?{start.month}[./-](?:2026|26)(?!\d)'
      audience_contexts=[re.sub(r'\s+',' ',joined[max(0,x.start()-60):x.end()+80]) for x in re.finditer(datepattern,folded,re.I)]
      fragments=[re.sub(r'\s+',' ',joined[max(0,x.start()-160):x.end()+220]) for x in cc_matches[:3]]
      fragments += [re.sub(r'\s+',' ',joined[a:z]) for a,z in name_windows[:3]]
      matched=sorted(contacts[eid].intersection(dest[m['id_mensaje']]))
      routing=re.split(r'(?i)me permito notificar|es de advertir',body,maxsplit=1)[0][:1400]
      outgoing=((m['tipo_remitente']=='EX' and re.fullmatch(r'Notificaciones Sala[123]',m.get('nombre_remitente') or '',re.I)
        and m['remitente']==m['representado']) or (m.get('remitente') or '').lower().endswith('@juntaregionalbogota.co'))
      cards[eid].append(dict(id_mensaje=m['id_mensaje'],asunto=m['asunto'],fecha_envio_local=str(local_date(m['envio_utc'])),
       saliente=bool(outgoing),remitente=m.get('remitente') if m['tipo_remitente']=='SMTP' else m['nombre_remitente'],
       cedula_localizada=bool(cc_matches),nombre_coincidente=bool(name_windows),correos_destino=sorted(dest[m['id_mensaje']]),
       correos_esperados_coincidentes=matched,audiencia_contextos=audience_contexts[:3],encabezado_contextual=routing,
       fragmentos=list(dict.fromkeys(fragments))[:5],id_carga=load,hash_texto=b.get('sha256_texto')))
   finally:f.close()
  assert before.st_size==source.stat().st_size and before.st_mtime_ns==source.stat().st_mtime_ns
  coverage.append({'id_carga':load,'mensajes_revisados':verified})
 report={'modalidad':'SIMULACION_REVISION_CONTEXTUAL_ASISTENTE_SIN_API_LLM_EXTERNA','obligaciones':[],'cobertura':coverage,'textos':dict(body_count)}
 for e in targets:
  report['obligaciones'].append(dict(id_esperada=e['id_esperada'],cedula=e['cedula'],id_caso=e['id_caso'],
   nombre_paciente=nn[e['id_caso']],tipo_parte=e['tipo_parte'],entidad=e['entidad'],audiencia=e['audiencia'],fin_ventana=e['fin_ventana'],
   contactos_esperados=sorted(contacts[e['id_esperada']]),candidatos_en_ventana=cards[e['id_esperada']],
   candidatos_fuera_de_ventana=e['mensajes_fuera_ventana']))
 (TARGET/'paquetes_revision.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'fase':'CONTEXTO_COMPLETO','mensajes_ampliados':sum(c['mensajes_revisados'] for c in coverage),
  'obligaciones_con_candidatos':sum(bool(e['candidatos_en_ventana']) for e in report['obligaciones']),
  'candidatos':sum(len(e['candidatos_en_ventana']) for e in report['obligaciones'])}),flush=True)

if __name__=='__main__':main()
