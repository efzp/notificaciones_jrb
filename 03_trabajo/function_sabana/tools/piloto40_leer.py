"""Lee PST locales y contrasta cada texto con su hash SQL; solo persiste fragmentos candidatos."""
import json,re,sys,hashlib,unicodedata
from pathlib import Path
from collections import Counter,defaultdict
from email import policy
from email.parser import Parser
from email.utils import getaddresses
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from pst.bodies import extract_body
from pst.extract import folder_at,record_values,text
import pypff

OUT=ROOT/'resultados/piloto40_20261209';WORK=ROOT.parents[1]

def plain(s):return ''.join(c for c in unicodedata.normalize('NFKD',s or '') if not unicodedata.combining(c)).lower()

def main():
 d=json.loads((OUT/'snapshot.json').read_text(encoding='utf-8'))
 cases={e['id_caso']:e for e in d['esperadas']}
 cp={cc:re.compile(r'(?<!\d)'+r'[. \u00a0-]*'.join(cc)+r'(?!\d)') for cc in d['cedulas']}
 rp={c:re.compile(r'(?<![A-Z0-9])'+r'[ \t.\-]*'.join(re.findall(r'[A-Za-z]+|\d+',e['reparto_paciente']))+r'(?![A-Z0-9])',re.I) for c,e in cases.items()}
 entities=sorted({e['entidad'] for e in d['esperadas'] if e['entidad']})
 grouped=defaultdict(list)
 for m in d['mensajes']:grouped[m['id_carga']].append(m)
 hits=[];coverage=[];counts=Counter()
 for load,rows in grouped.items():
  aliases=sorted([a for a in d['archivos'] if a['id_carga']==load],key=lambda a:' V2' in a['nombre'])
  source=next(WORK/a['nombre'] for a in aliases if (WORK/a['nombre']).exists())
  before=source.stat();assert before.st_size==aliases[0]['tamano_bytes']
  print(json.dumps({'fase':'LEYENDO_PST','carga':load,'mensajes':len(rows)}),flush=True)
  f=pypff.file();folders={};read=0;local=Counter()
  with source.open('rb') as stream:
   f.open_file_object(stream)
   try:
    for row in rows:
     key=row['ruta_indices']
     if key not in folders:folders[key]=folder_at(f,json.loads(key))
     native=folders[key].get_sub_message(row['indice_en_carpeta'])
     assert int(native.identifier)==row['identificador_pst']
     assert text(native.subject,2048)==row['asunto']
     props=record_values(native.get_record_set(0),{0x001a,0x1035})
     assert text(props.get(0x001a),255)==row['clase_mapi']
     if props.get(0x1035):assert text(props[0x1035],2048)==row['message_id']
     b=extract_body(native)
     assert b['estado']==row['estado_cuerpo'],(row['id_mensaje'],'ESTADO_CUERPO_DISTINTO')
     if b['estado']=='GUARDADO':assert b['sha256_texto']==row['hash_texto_almacenado'],(row['id_mensaje'],'HASH_TEXTO_DISTINTO')
     local[b['estado']]+=1
     body=b.get('texto','');subject=row['asunto'] or '';joined=subject+'\n'+body
     cc_hits={cc:[(m.start(),m.end()) for m in p.finditer(joined)] for cc,p in cp.items() if p.search(joined)}
     rep_hits={cid:[(m.start(),m.end()) for m in p.finditer(joined)] for cid,p in rp.items() if p.search(joined)}
     if cc_hits or rep_hits:
      raw=native.transport_headers or ''
      if isinstance(raw,bytes):raw=raw.decode('utf-8',errors='replace')
      headers=Parser(policy=policy.default).parsestr(raw,headersonly=True)
      senders=[a.lower() for _,a in getaddresses(headers.get_all('From',[])) if a]
      represented=[a.lower() for _,a in getaddresses(headers.get_all('Sender',[])) if a]
      flags=row.get('flags_mapi') or 0
      outgoing=bool((flags&32 and not flags&8) or any(a.endswith('@juntaregionalbogota.co') for a in senders+[row.get('remitente') or '',row.get('representado') or '']))
      snippet_positions=[]
      for pp in list(cc_hits.values())+list(rep_hits.values()):snippet_positions.extend(pp[:4])
      snippets=[]
      for start,end in sorted(set(snippet_positions)):
       frag=re.sub(r'\s+',' ',joined[max(0,start-180):min(len(joined),end+320)]).strip()
       if frag not in snippets:snippets.append(frag)
      primary=re.split(r'(?im)^\s*(?:El\s+(?:El\s+)?[^\n]{0,200}escribi[oó]:|On[^\n]{0,200}wrote:|De:|From:|_{5,}|-{2,}\s*Original Message)',body,maxsplit=1)[0]
      normalized=plain(body)
      entity_terms={}
      for ent in entities:
       tokens=[t for t in re.findall(r'[a-z0-9]+',plain(ent)) if len(t)>3 and t not in {'seguros','seguro','compania','sociedad','administradora','pensiones','colombia','limitada','inversiones','paciente'}]
       found=[t for t in tokens if re.search(r'\b'+re.escape(t)+r'\b',normalized)]
       if found:entity_terms[ent]=found
      pairs={}
      for cid,pp in rep_hits.items():
       cc=cases[cid]['cedula'];cp_pos=cc_hits.get(cc,[])
       if cp_pos:
        pairs[cid]=min(max(0,max(a[0],bb[0])-min(a[1],bb[1])) for a in pp for bb in cp_pos)
      hits.append(dict(id_mensaje=row['id_mensaje'],cedulas=list(cc_hits),casos_reparto=list(rep_hits),
       cedulas_asunto=[cc for cc,p in cp.items() if p.search(subject)],
       repartos_asunto=[cid for cid,p in rp.items() if p.search(subject)],distancia_reparto_cedula=pairs,
       asunto_notificacion=bool(re.search(r'notific|(?:remisi|envio).{0,20}dictamen|dictamen',plain(subject))),
       remitentes_cabecera=senders,representados_cabecera=represented,saliente=outgoing,flags_mapi=flags,
       texto_principal=primary.strip()[:1800],fragmentos=snippets[:18],entidades_mencionadas=entity_terms,
       roles_mencionados=[t for t in ('paciente','empleador','afp','eps','arl','aseguradora') if re.search(r'\b'+t+r'\b',normalized)],
       formato=b.get('formato'),caracteres=b.get('caracteres'),hash_texto=b.get('sha256_texto')))
     read+=1
     if read%500==0:print(json.dumps({'fase':'AVANCE_LECTURA','carga':load,'leidos':read,'candidatos':len(hits)}),flush=True)
   finally:f.close()
  assert before.st_size==source.stat().st_size and before.st_mtime_ns==source.stat().st_mtime_ns
  assert read==len(rows)
  coverage.append(dict(id_carga=load,archivo=source.name,leidos=read,estados=dict(local),textos_contrastados_con_hash_sql=local['GUARDADO']))
  counts.update(local)
  (OUT/'hallazgos_cuerpos.json').write_text(json.dumps(dict(cobertura=coverage,conteos=dict(counts),hallazgos=hits),ensure_ascii=False,indent=2),encoding='utf-8')
 assert sum(c['leidos'] for c in coverage)==len(d['mensajes'])==9143
 print(json.dumps({'fase':'LECTURA_COMPLETA','mensajes':9143,'conteos':dict(counts),'hallazgos':len(hits),'con_reparto':sum(bool(h['casos_reparto']) for h in hits),'con_cedula':sum(bool(h['cedulas']) for h in hits)}),flush=True)

if __name__=='__main__':main()
