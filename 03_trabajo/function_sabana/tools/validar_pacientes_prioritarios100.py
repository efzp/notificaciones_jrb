"""Auditoria de fuentes SQL y PST para la cohorte fija. Solo lectura de datos."""
import json,re,sys,time
from pathlib import Path
from collections import Counter,defaultdict
from datetime import date
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from terceros.database import connect
from tools.piloto_cruce_diez_cedulas import rows
from cruce.repository import Repository
from cruce.domain import encode
from cruce.features import plain,norm,local_date,outgoing,build,identities
OUT=ROOT/'resultados/validacion_prioritarios100_20261210';WORK=ROOT.parents[1]
VIEW='rep.vw_100_pacientes_prioritarios_junio_julio_2026'

def obtain():
 OUT.mkdir(exist_ok=True)
 con=connect('JRB');r=Repository(con,time.monotonic()+1200)
 try:
  cases=rows(con,'SELECT * FROM '+VIEW+' ORDER BY orden_seleccion,fecha_audiencia,id_caso;')
  assert len({c['cedula'] for c in cases})==100
  caseids=json.dumps([c['id_caso'] for c in cases])
  ids=[x['id_esperada'] for x in rows(con,'SELECT e.id_esperada FROM notif.esperada e JOIN OPENJSON(?) j ON e.id_caso=CONVERT(bigint,j.value) WHERE e.activo=1 ORDER BY e.id_esperada;',(caseids,))]
  s=r.snapshot(dict(ids_esperadas=ids,desde=None,hasta=None));s['casos']=cases
  s['esperadas']=r.expected(ids);s['contactos']=r.contacts(ids)
  encoded=json.dumps(ids)
  s['resultados']=rows(con,'SELECT r.* FROM notif.resultado_cruce_notificacion r JOIN OPENJSON(?) j ON r.id_esperada=CONVERT(bigint,j.value) WHERE r.activo=1 ORDER BY r.id_esperada;',(encoded,))
  s['nombres']=rows(con,"""SELECT DISTINCT f.id_caso,cd.nombre_paciente FROM ing.fila_origen f
   JOIN OPENJSON(?) j ON f.id_caso=CONVERT(bigint,j.value)
   JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
   JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga JOIN core.caso_dato cd ON cd.id_caso_dato=f.id_caso_dato;""",(caseids,))
  s['origenes']=rows(con,"""SELECT o.id_mensaje,o.id_carga,o.identificador_pst,o.indice_en_carpeta,f.ruta_indices,o.flags_mapi
   FROM mail.mensaje_origen o JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga
   JOIN ing.pst_carga c ON c.id_carga=o.id_carga AND c.estado='COMPLETA'
   JOIN mail.pst_carpeta f ON f.id_carga=o.id_carga AND f.id_carpeta=o.id_carpeta ORDER BY o.id_mensaje;""")
  s['archivos']=rows(con,"""SELECT DISTINCT p.id_carga_vigente AS id_carga,p.tamano_bytes,a.nombre
   FROM ing.pst_contenido p JOIN ing.pst_carga c ON c.id_carga=p.id_carga_vigente AND c.estado='COMPLETA'
   JOIN ing.pst_archivo a ON a.id_contenido=p.id_contenido;""")
  s['adjuntos']=rows(con,'SELECT id_mensaje,nombre FROM mail.adjunto WHERE nombre IS NOT NULL ORDER BY id_mensaje,id_adjunto;')
 finally:r.close()
 (OUT/'snapshot.json').write_bytes(encode(s))
 print(json.dumps({'pacientes':100,'casos':len(cases),'esperadas':len(ids),'estados':dict(Counter(x['estado_revision_notificacion'] for x in s['resultados'])),
  'paciente_estados_todos_los_casos':dict(Counter(c['paciente'] for c in cases))}),flush=True)

def search():
 import pypff
 from pst.bodies import extract_body
 from pst.extract import folder_at
 from email.parser import Parser
 from email import policy
 from email.utils import getaddresses
 from cruce.matching import Engine
 s=json.loads((OUT/'snapshot.json').read_bytes());cases={c['id_caso']:c for c in s['casos']}
 mm={m['id_mensaje']:m for m in s['evidencia']['mensajes']};cc_cases=defaultdict(set);names=defaultdict(list);name_token_cases=defaultdict(set)
 rep_cases=defaultdict(set);rep_patterns={}
 for cid,c in cases.items():
  cc_cases[c['cedula']].add(cid)
  rep=plain(c['reparto_paciente'] or '');repkey=re.sub(r'[^a-z0-9]','',rep)
  if len(repkey)>=6:
   rep_cases[repkey].add(cid)
   rep_patterns[cid]=re.compile(r'(?<![a-z0-9])'+r'[\s.:-]*'.join(re.escape(x) for x in re.findall('[a-z]+|[0-9]+',rep))+r'(?![a-z0-9])')
 for n in s['nombres']:
  if n['nombre_paciente']:
   nt=set(re.findall('[a-z]+',plain(n['nombre_paciente'])))-{'de','del','la','los','las'}
   if nt not in names[n['id_caso']]:names[n['id_caso']].append(nt)
   for token in nt:name_token_cases[token].add(n['id_caso'])
 dest=defaultdict(set);contacts=defaultdict(set);contact_rows=defaultdict(list);expected_by_case=defaultdict(list);patient_emails=defaultdict(set)
 for c in s['contactos']:contacts[c['id_esperada']].add(norm(c['correo']));contact_rows[c['id_esperada']].append(c)
 for e in s['esperadas']:
  expected_by_case[e['id_caso']].append(e)
  if e['tipo_parte']=='paciente':
   for address in contacts[e['id_esperada']]:patient_emails[address].add(e['id_caso'])
 for d in s['evidencia']['destinatarios']:
  if d['tipo'] in (1,2,3) and d['correo']:dest[d['id_mensaje']].add(norm(d['correo']))
 attachments=defaultdict(list)
 for a in s['adjuntos']:attachments[a['id_mensaje']].append(a['nombre'])
 grouped=defaultdict(list)
 for o in s['origenes']:
  if o['id_mensaje'] in mm:grouped[o['id_carga']].append(o)
 cards=defaultdict(list);features=[];coverage=[];bodies=Counter();seen=set()
 for load,origins in sorted(grouped.items()):
  aliases=sorted((a for a in s['archivos'] if a['id_carga']==load),key=lambda x:' V2' in x['nombre'])
  source=next(WORK/a['nombre'] for a in aliases if (WORK/a['nombre']).exists());before=source.stat();assert before.st_size==aliases[0]['tamano_bytes']
  print(json.dumps({'fase':'PST','carga':load,'mensajes':len(origins)}),flush=True)
  f=pypff.file();folders={};read=0
  with source.open('rb') as stream:
   f.open_file_object(stream)
   try:
    for o in sorted(origins,key=lambda x:(x['ruta_indices'],x['indice_en_carpeta'])):
     mid=o['id_mensaje'];m=mm[mid];key=o['ruta_indices']
     if key not in folders:folders[key]=folder_at(f,json.loads(key))
     native=folders[key].get_sub_message(o['indice_en_carpeta']);assert int(native.identifier)==o['identificador_pst']
     b=extract_body(native);assert b['estado']==m['estado_cuerpo']
     if b['estado']=='GUARDADO':assert b['sha256_texto']==m['hash_texto_almacenado']
     bodies[b['estado']]+=1;seen.add(mid);read+=1
     body=b.get('texto','');text=(m['asunto'] or '')+'\n'+body;fold=plain(text)
     feat=build(m,body);features.append(feat);day=local_date(m['envio_utc'])
     by_cc={cid for cc in set(feat['numeros']).intersection(cc_cases) for cid in cc_cases[cc]}
     repkeys=set(feat['tokens'])|{'rep'+x for x in re.findall(r'\brep[\s.:-]*(\d+)\b',fold)}
     by_rep={cid for rep in repkeys.intersection(rep_cases) for cid in rep_cases[rep]}
     possible_names=Counter(cid for token in set(feat['tokens']).intersection(name_token_cases) for cid in name_token_cases[token])
     by_name={}
     for cid,ncount in possible_names.items():
      if ncount<2:continue
      wins=[]
      for nt in names[cid]:
       if len(nt)<2 or len(nt.intersection(feat['tokens']))<min(3,len(nt)):continue
       for anchor in sorted(nt,key=len,reverse=True)[:1]:
        for found in re.finditer(r'\b'+re.escape(anchor)+r'\b',fold):
         a=max(0,found.start()-130);z=min(len(fold),found.end()+130);local=set(re.findall('[a-z]+',fold[a:z]))
         if len(nt.intersection(local))>=min(3,len(nt)) and len(nt.intersection(local))/len(nt)>=.75:wins.append((a,z))
      if wins:by_name[cid]=wins[:2]
     attach_hits=defaultdict(list)
     for name in attachments[mid]:
      for cc in set(identities(name)).intersection(cc_cases):
       for cid in cc_cases[cc]:attach_hits[cid].append(name)
     by_email={cid for address in dest[mid]|{norm(m.get('remitente'))} for cid in patient_emails[address]}
     relevant=by_cc|by_rep|set(by_name)|set(attach_hits)|by_email
     if relevant:
      raw=native.transport_headers or ''
      if isinstance(raw,bytes):raw=raw.decode('utf-8',errors='replace')
      headers=Parser(policy=policy.default).parsestr(raw,headersonly=True)
      header_from=[a.lower() for _,a in getaddresses(headers.get_all('From',[])) if a]
      for cid in relevant:
       c=cases[cid];cc=c['cedula'];start=date.fromisoformat(c['fecha_audiencia'][:10]);delta=(day-start).days if day else None
       cc_re=re.compile(r'(?<!\d)'+r'[. \u00a0-]*'.join(re.escape(x) for x in cc)+r'(?!\d)')
       found=cc_re.search(text);snips=[]
       if found:snips.append(re.sub(r'\s+',' ',text[max(0,found.start()-170):found.end()+260]))
       if cid in by_rep:
        rf=rep_patterns[cid].search(fold)
        if rf:snips.append(re.sub(r'\s+',' ',text[max(0,rf.start()-100):rf.end()+240]))
       snips.extend(re.sub(r'\s+',' ',text[a:z]) for a,z in by_name.get(cid,[]))
       cards[cid].append(dict(id_mensaje=mid,asunto=m['asunto'],fecha=str(day),dias_desde_audiencia=delta,
        en_ventana=delta is not None and 0<=delta<=90,oportuno_segun_fecha=bool(day and c['fecha_limite_notificacion'] and start<=day<=date.fromisoformat(c['fecha_limite_notificacion'][:10])),
        clase_mapi=m['clase_mapi'],saliente=outgoing(m),saliente_por_cabecera=any(x.endswith('@juntaregionalbogota.co') for x in header_from),
        remitente=m.get('remitente'),nombre_remitente=m.get('nombre_remitente'),remitentes_cabecera=header_from,destinatarios=sorted(dest[mid]),
        cedula=bool(found),nombre=cid in by_name,reparto=cid in by_rep,adjuntos_identifican=attach_hits.get(cid,[]),por_contacto_paciente=cid in by_email,
        audiencias=feat['audiencias'],roles=feat['roles'],roles_encabezado=feat['roles_encabezado'],
        objecion=feat['objecion'],recibido=feat['recibido'],encabezado=body[:2400],fragmentos=snips[:3],hash_texto=m['hash_texto_almacenado']))
     if read%1000==0:print(json.dumps({'carga':load,'leidos':read,'casos_con_candidatos':len(cards)}),flush=True)
   finally:f.close()
  assert before.st_size==source.stat().st_size and before.st_mtime_ns==source.stat().st_mtime_ns
  coverage.append(dict(carga=load,archivo=source.name,leidos=read))
 assert seen==set(mm)
 engine=Engine(s['evidencia'],features);sql={r['id_esperada']:r for r in s['resultados']};diffs=[];decisions=[]
 for e in s['esperadas']:
  r=engine.evaluate(e,contact_rows[e['id_esperada']]);old=sql.get(e['id_esperada'],{}).get('estado_revision_notificacion','SIN_CRUZAR')
  decisions.append(dict(id_esperada=e['id_esperada'],id_caso=e['id_caso'],tipo_parte=e['tipo_parte'],entidad=e['entidad'],estado_sql=old,resultado_motor=r,contactos=sorted(contacts[e['id_esperada']])))
  if r['estado']!=old:diffs.append(dict(id_esperada=e['id_esperada'],antes=old,ahora=r['estado']))
 report=dict(pacientes=100,casos=len(cases),mensajes=len(seen),cobertura=coverage,cuerpos=dict(bodies),
  diferencias_reproduccion_motor=diffs,esperadas=decisions,
  casos_revisados=[dict(caso=c,nombres=[' '.join(sorted(nt)) for nt in names[cid]],
   candidatos=cards[cid]) for cid,c in sorted(cases.items(),key=lambda x:(x[1]['orden_seleccion'],x[0]))])
 (OUT/'REVISION_DIRECTA.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'fase':'COMPLETA','pacientes':100,'casos':len(cases),'esperadas':len(decisions),'mensajes':len(seen),'cuerpos':dict(bodies),
  'casos_con_contexto_en_ventana':sum(any(x['en_ventana'] for x in cards[cid]) for cid in cases),
  'diferencias_motor':len(diffs)}),flush=True)

if __name__=='__main__':{'obtener':obtain,'buscar':search}[sys.argv[1]]()
