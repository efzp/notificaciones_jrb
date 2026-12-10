"""Muestra reproducible y recuperacion local ampliada; nunca escribe resultados SQL."""
import json,re,sys,time,csv
from pathlib import Path
from collections import Counter,defaultdict
from datetime import date,timedelta
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from terceros.database import connect
from tools.piloto_cruce_diez_cedulas import rows
from cruce.repository import Repository
from cruce.features import plain,norm,local_date,outgoing,build
from cruce.domain import encode
OUT=ROOT/'resultados/sin_evidencia100_20261209';WORK=ROOT.parents[1]

def obtain():
 OUT.mkdir(exist_ok=True)
 c=connect('JRB');r=Repository(c,time.monotonic()+1200)
 try:
  selected=rows(c,"""WITH candidatos AS (
   SELECT e.id_esperada,MONTH(c.fecha_audiencia) AS mes,
    ROW_NUMBER() OVER(PARTITION BY MONTH(c.fecha_audiencia) ORDER BY HASHBYTES('SHA2_256',CONCAT('jrb-sin-evidencia100-20261209:',e.id_esperada)),e.id_esperada) AS rn
   FROM notif.esperada e JOIN core.caso c ON c.id_caso=e.id_caso
   JOIN notif.resultado_cruce_notificacion r ON r.id_esperada=e.id_esperada AND r.activo=1
   WHERE e.activo=1 AND r.estado_revision_notificacion='SIN_EVIDENCIA_LOCALIZADA'
    AND c.fecha_audiencia>='20260601' AND c.fecha_audiencia<'20260801')
   SELECT id_esperada,mes FROM candidatos WHERE rn<=CASE mes WHEN 6 THEN 29 ELSE 71 END ORDER BY id_esperada;""")
  ids=[x['id_esperada'] for x in selected];assert len(ids)==100
  s=r.snapshot(dict(ids_esperadas=ids,desde=None,hasta=None))
  s['esperadas']=r.expected(ids);s['contactos']=r.contacts(ids)
  s['nombres']=rows(c,"SELECT DISTINCT d.id_caso,d.nombre_paciente FROM core.caso_dato d JOIN notif.esperada e ON e.id_caso=d.id_caso JOIN OPENJSON(?) j ON e.id_esperada=CONVERT(bigint,j.value);",(json.dumps(ids),))
  s['origenes']=rows(c,"""SELECT o.id_mensaje,o.id_carga,o.identificador_pst,o.indice_en_carpeta,f.ruta_indices
   FROM mail.mensaje_origen o JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga
   JOIN ing.pst_carga c ON c.id_carga=o.id_carga AND c.estado='COMPLETA'
   JOIN mail.pst_carpeta f ON f.id_carga=o.id_carga AND f.id_carpeta=o.id_carpeta ORDER BY o.id_mensaje;""")
  s['archivos']=rows(c,"""SELECT DISTINCT p.id_carga_vigente AS id_carga,p.tamano_bytes,a.nombre
   FROM ing.pst_contenido p JOIN ing.pst_carga c ON c.id_carga=p.id_carga_vigente AND c.estado='COMPLETA'
   JOIN ing.pst_archivo a ON a.id_contenido=p.id_contenido;""")
  s['criterio']='Muestreo reproducible SHA256 por id_esperada, 29 junio y 71 julio, proporcion 1893/4579 de 6472 sin evidencia; semilla jrb-sin-evidencia100-20261209.'
 finally:r.close()
 (OUT/'snapshot.json').write_bytes(encode(s))
 print(json.dumps({'seleccionadas':len(ids),'cedulas':len({e['cedula'] for e in s['esperadas']}),'meses':dict(Counter(x['mes'] for x in selected)),'roles':dict(Counter(e['tipo_parte'] for e in s['esperadas'])),'mensajes':len(s['evidencia']['mensajes'])}),flush=True)

def search():
 import pypff
 from pst.bodies import extract_body
 from pst.extract import folder_at
 s=json.loads((OUT/'snapshot.json').read_bytes());es=s['esperadas'];mm={m['id_mensaje']:m for m in s['evidencia']['mensajes']}
 names=defaultdict(list)
 for n in s['nombres']:
  if n['nombre_paciente']:names[n['id_caso']].append(n['nombre_paciente'])
 contacts=defaultdict(set);dest=defaultdict(set)
 for c in s['contactos']:contacts[c['id_esperada']].add(norm(c['correo']))
 for d in s['evidencia']['destinatarios']:
  if d['tipo'] in (1,2,3) and d['correo']:dest[d['id_mensaje']].add(norm(d['correo']))
 configs={}
 for e in es:
  cc=e['cedula'];rep=e.get('reparto_paciente') or ''
  configs[e['id_esperada']]=dict(cc=re.compile(r'(?<![a-z0-9])'+r'[. \u00a0-]*'.join(re.escape(x) for x in cc)+r'(?![a-z0-9])',re.I),
   names=[set(re.findall('[a-z]+',plain(n)))-{'de','del','la','los','las'} for n in names[e['id_caso']]],
   rep=re.compile(r'(?<![a-z0-9])'+r'[ \t.\-]*'.join(re.escape(x) for x in re.findall('[a-z]+|[0-9]+',plain(rep)))+r'(?![a-z0-9])') if len(rep)>=6 else None)
 grouped=defaultdict(list)
 for o in s['origenes']:
  if o['id_mensaje'] in mm:grouped[o['id_carga']].append(o)
 cards=defaultdict(list);coverage=[];seen=set();bodies=Counter();generic=[];meta_contacts=Counter()
 for load,origins in sorted(grouped.items()):
  aliases=sorted((a for a in s['archivos'] if a['id_carga']==load),key=lambda x:' V2' in x['nombre'])
  source=next(WORK/a['nombre'] for a in aliases if (WORK/a['nombre']).exists())
  stat=source.stat();assert stat.st_size==aliases[0]['tamano_bytes']
  f=pypff.file();folders={};read=0
  print(json.dumps({'fase':'LEYENDO_PST','carga':load,'mensajes':len(origins)}),flush=True)
  with source.open('rb') as stream:
   f.open_file_object(stream)
   try:
    for o in sorted(origins,key=lambda x:(x['ruta_indices'],x['indice_en_carpeta'])):
     mid=o['id_mensaje'];m=mm[mid];key=o['ruta_indices']
     if key not in folders:folders[key]=folder_at(f,json.loads(key))
     native=folders[key].get_sub_message(o['indice_en_carpeta']);assert int(native.identifier)==o['identificador_pst']
     b=extract_body(native);assert b['estado']==m['estado_cuerpo']
     if b['estado']=='GUARDADO':assert b['sha256_texto']==m['hash_texto_almacenado']
     bodies[b['estado']]+=1;read+=1;seen.add(mid)
     body=b.get('texto','');text=(m['asunto'] or '')+'\n'+body;fold=plain(text);tokens=set(re.findall('[a-z]+',fold))
     day=local_date(m['envio_utc']);feat=build(m,body)
     generic.append(feat)
     for e in es:
      eid=e['id_esperada'];cfg=configs[eid];start=date.fromisoformat(e['fecha_audiencia'][:10]);delta=(day-start).days if day else None
      match=cfg['cc'].search(text);rep=cfg['rep'].search(fold) if cfg['rep'] else None
      namehits=[]
      for nt in cfg['names']:
       if len(nt)<2 or len(nt.intersection(tokens))<min(3,len(nt)):continue
       for anchor in sorted(nt,key=len,reverse=True)[:1]:
        for found in re.finditer(r'\b'+re.escape(anchor)+r'\b',fold):
         a=max(0,found.start()-130);z=min(len(fold),found.end()+130);local=set(re.findall('[a-z]+',fold[a:z]))
         if len(nt.intersection(local))>=min(3,len(nt)) and len(nt.intersection(local))/len(nt)>=.75:namehits.append((a,z))
      matched=sorted(contacts[eid].intersection(dest[mid]))
      if matched and delta is not None and 0<=delta<=90:meta_contacts[eid]+=1
      if not match and not rep and not namehits:continue
      positions=([(max(0,match.start()-150),match.end()+240)] if match else [])+namehits[:2]+([(max(0,rep.start()-100),rep.end()+170)] if rep else [])
      fragments=[re.sub(r'\s+',' ',text[a:z]) for a,z in positions]
      card=dict(id_mensaje=mid,asunto=m['asunto'],fecha=str(day),dias_desde_audiencia=delta,en_ventana=delta is not None and 0<=delta<=90,
       saliente=outgoing(m),clase_mapi=m['clase_mapi'],remitente=m.get('remitente'),nombre_remitente=m.get('nombre_remitente'),
       destinatarios=sorted(dest[mid]),correos_esperados_coincidentes=matched,cedula=bool(match),nombre=bool(namehits),reparto=bool(rep),
       roles=feat['roles'],roles_encabezado=feat['roles_encabezado'],audiencias=feat['audiencias'],objecion=feat['objecion'],
       encabezado=body[:1800],fragmentos=fragments[:4],hash_texto=m['hash_texto_almacenado'])
      cards[eid].append(card)
     if read%1000==0:print(json.dumps({'carga':load,'leidos':read,'casos_con_candidatos':len(cards)}),flush=True)
   finally:f.close()
  assert stat.st_size==source.stat().st_size and stat.st_mtime_ns==source.stat().st_mtime_ns
  coverage.append(dict(carga=load,archivo=source.name,leidos=read))
 assert seen==set(mm)
 from cruce.matching import Engine
 engine=Engine(s['evidencia'],generic);contactrows=defaultdict(list)
 for c in s['contactos']:contactrows[c['id_esperada']].append(c)
 report=dict(criterio=s['criterio'],cobertura=coverage,cuerpos=dict(bodies),obligaciones=[])
 for e in es:
  baseline=engine.evaluate(e,contactrows[e['id_esperada']]);assert baseline['estado']=='SIN_EVIDENCIA_LOCALIZADA',(e['id_esperada'],baseline['estado'])
  report['obligaciones'].append(dict(esperada=e,nombres=names[e['id_caso']],contactos=sorted(contacts[e['id_esperada']]),
   correos_por_contacto_en_ventana=meta_contacts[e['id_esperada']],resultado_motor=baseline,candidatos=cards[e['id_esperada']]))
 (OUT/'paquetes_revision.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'fase':'COMPLETA','mensajes':len(seen),'cuerpos':dict(bodies),'obligaciones_con_candidatos_en_ventana':sum(any(c['en_ventana'] for c in x['candidatos']) for x in report['obligaciones']),'candidatos_en_ventana':sum(c['en_ventana'] for x in report['obligaciones'] for c in x['candidatos'])}),flush=True)

if __name__=='__main__':
 {'obtener':obtain,'buscar':search}[sys.argv[1]]()
