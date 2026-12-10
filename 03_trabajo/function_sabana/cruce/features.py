import re,unicodedata
from datetime import date,datetime,timedelta,timezone

def plain(s):return ''.join(c for c in unicodedata.normalize('NFKD',s or '') if not unicodedata.combining(c)).lower()
def norm(s):
 s=(s or '').strip().lower()
 if s.startswith('rfc822;'):s=s[7:].strip()
 return s.strip('"\' ')

def local_date(s):
 if not s:return None
 if isinstance(s,str):s=datetime.fromisoformat(s.replace('Z','+00:00'))
 if s.tzinfo is None:s=s.replace(tzinfo=timezone.utc)
 return s.astimezone(timezone(timedelta(hours=-5))).date()

def identities(s):
 found=set(re.findall(r'(?<!\d)\d{6,12}(?!\d)',s))
 for pattern in (r'(?<!\d)\d{1,3}(?:[. \u00a0-]\d{3}){1,4}(?!\d)',r'(?<!\d)(?:\d[ \t]){5,11}\d(?!\d)'):
  for x in re.findall(pattern,s):
   digits=re.sub(r'\D','',x)
   if 6<=len(digits)<=12:found.add(digits)
 return sorted(found)

MONTHS={'enero':1,'febrero':2,'marzo':3,'abril':4,'mayo':5,'junio':6,'julio':7,'agosto':8,'septiembre':9,'setiembre':9,'octubre':10,'noviembre':11,'diciembre':12}
def audiences(text):
 result=set();text=plain(text)
 for m in re.finditer(r'\baud(?:iencia)?\s*(?:del\s+dia\s*:?\s*)?(\d{1,2})[\s./-]*(?:de\s*)?([a-z]+)[\s./-]*(?:de\s*)?(20\d{2}|26)\b',text):
  try:result.add(date(int(m[3]) if len(m[3])==4 else 2000+int(m[3]),MONTHS[m[2]],int(m[1])).isoformat())
  except (KeyError,ValueError):pass
 return sorted(result)

def build(message,body):
 subject=message.get('asunto') or ''
 primary=re.split(r'(?im)^\s*(?:El\s+(?:El\s+)?[^\n]{0,200}escribi[oó]:|On[^\n]{0,200}wrote:|De:|From:|_{5,}|-{2,}\s*Original Message)',body,maxsplit=1)[0][:1800]
 routing=plain(subject+'\n'+re.split(r'(?i)me permito notificar|es de advertir|\btabla\b|\bcedulas?\b',primary,maxsplit=1)[0])
 normalized=plain(body)
 return dict(id_mensaje=message['id_mensaje'],numeros=identities(subject+'\n'+body),numeros_asunto=re.findall(r'(?<!\d)\d{8,12}(?!\d)',subject),
  tokens=sorted(set(re.findall(r'\b[a-z0-9]+\b',normalized))),roles=[r for r in ('paciente','empleador','afp','eps','arl','aseguradora') if re.search(r'\b'+r+r'\b',normalized)],
  roles_encabezado=[r for r,p in {'afp':r'\bafp\b','eps':r'\beps\b','arl':r'\barl\b','aseguradora':r'\baseguradora\b|\bseguros?\b'}.items() if re.search(p,routing)],
  prioridad=bool(re.search(r'notific|(?:remisi|envio).{0,20}dictamen',plain(subject))),
  audiencias=audiences(subject+'\n'+primary),
  objecion=bool(re.search(r'no soy|no corresponde|equivocad|no es mi|desconozco',plain(primary))),
  recibido=bool(re.search(r'^\s*(?:si[ ,]*)?recibido\b|confirmo.{0,25}recep|acuso.{0,15}recib',plain(primary))))

def outgoing(m):
 return bool(((m.get('remitente') or '').lower().endswith('@juntaregionalbogota.co')) or
  (m.get('tipo_remitente')=='EX' and re.fullmatch(r'Notificaciones Sala[123]',m.get('nombre_remitente') or '',re.I)
   and m.get('representado')==m.get('remitente') and (m.get('remitente') or '').upper().startswith('/O=')))
