import json,time
from contextlib import contextmanager
from datetime import datetime
from sabana.database import SqlRepository,connect_sql
from .domain import Failure,encode,digest,RULE_VERSION,INDEX_VERSION
from .features import norm

@contextmanager
def repository():
 r=Repository(connect_sql(),time.monotonic()+1200)
 try:yield r
 finally:r.close()

class Repository(SqlRepository):
 def expected(self,ids):
  return self.all('SELECT e.* FROM rep.vw_notificaciones_esperadas e JOIN OPENJSON(?) j ON e.id_esperada=CONVERT(bigint,j.value) ORDER BY e.id_esperada;',(json.dumps(ids),))
 def contacts(self,ids):
  return self.all('SELECT d.* FROM rep.vw_destinatarios_esperados d JOIN OPENJSON(?) j ON d.id_esperada=CONVERT(bigint,j.value) ORDER BY d.id_esperada,d.id_direccion;',(json.dumps(ids),))
 def snapshot(self,request):
  self.execute('SET TRANSACTION ISOLATION LEVEL SNAPSHOT;')
  try:
   with self.transaction():
    params=[];where=' WHERE e.activo=1'
    if request['ids_esperadas'] is not None:where+=' AND e.id_esperada IN(SELECT CONVERT(bigint,value) FROM OPENJSON(?))';params.append(json.dumps(request['ids_esperadas']))
    if request['desde']:where+=' AND c.fecha_audiencia>=? AND c.fecha_audiencia<?';params.extend((request['desde'],request['hasta']))
    ids=[r['id_esperada'] for r in self.all('SELECT e.id_esperada FROM notif.esperada e JOIN core.caso c ON c.id_caso=e.id_caso'+where+' ORDER BY e.id_esperada;',params)]
    if request['ids_esperadas'] is not None and ids!=request['ids_esperadas']:raise Failure('CRUCE_IDS_NO_ACTIVOS_O_FUERA_FILTRO')
    data={}
    data['mensajes']=self.all("""SELECT DISTINCT m.id_mensaje,m.clase_mapi,m.asunto,m.envio_utc,m.message_id,m.nombre_remitente,
     s.direccion AS remitente,s.tipo AS tipo_remitente,rr.direccion AS representado,
     CONVERT(varchar(64),b.sha256_texto,2) AS hash_texto_almacenado,b.estado AS estado_cuerpo,b.version AS version_cuerpo,
     b.contenedor,b.blob,b.blob_etag,CONVERT(varchar(64),b.sha256_blob,2) AS sha256_blob,b.bytes_gzip
     FROM mail.mensaje m JOIN mail.mensaje_origen o ON o.id_mensaje=m.id_mensaje
     JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga JOIN ing.pst_carga c ON c.id_carga=o.id_carga AND c.estado='COMPLETA'
     LEFT JOIN mail.direccion s ON s.id_direccion=m.id_remitente LEFT JOIN mail.direccion rr ON rr.id_direccion=m.id_representado
     LEFT JOIN mail.cuerpo_mensaje b ON b.id_mensaje=m.id_mensaje ORDER BY m.id_mensaje;""")
    if len(data['mensajes'])!=len({m['id_mensaje'] for m in data['mensajes']}):raise Failure('CRUCE_MENSAJE_ORIGEN_AMBIGUO')
    if any(m['estado_cuerpo'] not in ('GUARDADO','SIN_CUERPO') for m in data['mensajes']):raise Failure('CRUCE_ENRIQUECIMIENTO_PENDIENTE')
    for m in data['mensajes']:
     for k in ('hash_texto_almacenado','sha256_blob'):
      if m[k]:m[k]=m[k].lower()
    data['destinatarios']=self.all("""SELECT d.id_mensaje,d.tipo,d.fuente,COALESCE(s.id_direccion,CASE WHEN x.tipo='SMTP' THEN x.id_direccion END) AS id_direccion,
     COALESCE(s.direccion,CASE WHEN x.tipo='SMTP' THEN x.direccion END) AS correo
     FROM mail.destinatario d LEFT JOIN mail.direccion x ON x.id_direccion=d.id_direccion LEFT JOIN mail.direccion s ON s.id_direccion=d.id_smtp_resuelto
     WHERE EXISTS(SELECT 1 FROM mail.mensaje_origen o JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga WHERE o.id_mensaje=d.id_mensaje)
     ORDER BY d.id_mensaje,d.id_destinatario;""")
    for recipient in data['destinatarios']:recipient['correo']=norm(recipient['correo']) or None
    data['referencias']=self.all("""SELECT r.id_mensaje,r.tipo,r.valor_texto FROM mail.referencia_mensaje r WHERE r.tipo IN(1,2,3)
     AND EXISTS(SELECT 1 FROM mail.mensaje_origen o JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga WHERE o.id_mensaje=r.id_mensaje)
     ORDER BY r.id_mensaje,r.tipo,r.ordinal;""")
    data['eventos']=self.all('SELECT * FROM rep.vw_eventos_recibos_pst ORDER BY id_reporte;')
    when=self.one('SELECT SYSUTCDATETIME() AS corte;')['corte']
   return {'ids':ids,'evidencia':data,'corte':when,'huella_evidencia':digest(data)}
  finally:self.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED;')

 def current(self,eid):return self.one('SELECT id_resultado_cruce,id_ejecucion,estado_revision_notificacion,huella_esperada,huella_evidencia,version_regla_cruce,version_indice_evidencia,fecha_revision_utc FROM notif.resultado_cruce_notificacion WHERE id_esperada=? AND activo=1;',(eid,))

 def save(self,expected,contacts,result,run,engine):
  fingerprint=digest({'esperada':expected,'contactos':contacts})
  with self.transaction():
   lock=self.one("DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource=?,@LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=10000; SELECT @r AS r;",('notif:cruce:'+str(expected['id_esperada']),))
   if lock['r']<0:raise Failure('CRUCE_ESPERADA_OCUPADA')
   lock=self.one("DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource='notif:actualizar',@LockMode='Shared',@LockOwner='Transaction',@LockTimeout=10000; SELECT @r AS r;")
   if lock['r']<0:raise Failure('CRUCE_FUENTES_OCUPADAS')
   live=self.expected([expected['id_esperada']]);now_contacts=self.contacts([expected['id_esperada']])
   if not live or not live[0]['activo']:return 'INACTIVA'
   if digest({'esperada':live[0],'contactos':now_contacts})!=fingerprint:raise Failure('CRUCE_ESPERADA_CAMBIO')
   old=self.current(expected['id_esperada'])
   if old and old['huella_esperada']==bytes.fromhex(fingerprint) and old['huella_evidencia']==bytes.fromhex(run['huella_evidencia']) and old['version_regla_cruce']==RULE_VERSION and old['version_indice_evidencia']==INDEX_VERSION:return 'SIN_CAMBIOS'
   if old and str(old['id_ejecucion']).lower()!=run['id_ejecucion'].lower() and old['fecha_revision_utc']>datetime.fromisoformat(run['corte']):return 'SUPERADA'
   self.execute('UPDATE notif.resultado_cruce_notificacion SET activo=0,actualizado_utc=SYSUTCDATETIME() WHERE id_esperada=? AND activo=1;',(expected['id_esperada'],))
   detail={k:result.get(k) for k in ('inicio','fin','etapa','motivos')}
   detail['evidencia_snapshot']=run['snapshot'];detail['evidencia_sha256']=run['huella_evidencia']
   for k in ('envios','entregas','lecturas','objeciones','candidatos','fuera_ventana','devoluciones','no_lecturas'):
    values=result.get(k,[]);detail[k]=values[:12];detail[k+'_total']=len(values)
   description='; '.join(result['motivos']) or result['estado']
   first=lambda k:next(iter(result.get(k,[])),None)
   address=next(iter(result.get('correo_match',[])),None)
   expected_dir=next((c['id_direccion'] for c in contacts if norm(c['correo'])==address),None)
   actual_dir=next((engine.address_ids[mid].get(address) for mid in result['envios'] if engine.address_ids[mid].get(address)),None)
   values=dict(id_esperada=expected['id_esperada'],id_ejecucion=run['id_ejecucion'],estado_revision_notificacion=result['estado'],canal=result['canal'],
    descripcion_revision=description[:2000],metodo_validacion='REGLAS',version_regla_cruce=RULE_VERSION,version_indice_evidencia=INDEX_VERSION,
    huella_esperada=bytes.fromhex(fingerprint),huella_evidencia=bytes.fromhex(run['huella_evidencia']),
    envio_localizado=bool(result['envios']),entrega_reportada=bool(result['entregas']),lectura_reportada=bool(result['lecturas']),
    devolucion_reportada=bool(result['devoluciones']),no_lectura_reportada=bool(result.get('no_lecturas')),
    evidencia_contradictoria=bool(result['objeciones'] or (result['entregas'] and result['devoluciones']) or (result['lecturas'] and result.get('no_lecturas'))),
    coincide_documento=bool(result['envios']),coincide_correo=bool(result.get('correo_match')),
    id_mensaje_envio=first('envios'),id_mensaje_entrega=first('entregas'),id_mensaje_lectura=first('lecturas'),
    id_reporte_entrega=first('reportes_entrega'),id_reporte_lectura=first('reportes_lectura'),id_direccion_esperada=expected_dir,id_direccion_destino=actual_dir,
    fecha_audiencia=expected['fecha_audiencia'],fecha_revision_utc=run['corte'],detalle_revision_json=json.dumps(detail,ensure_ascii=True,separators=(',',':')))
   for field,key in (('fecha_envio_utc','envios'),('fecha_entrega_utc','entregas'),('fecha_lectura_utc','lecturas')):
    mid=first(key);values[field]=engine.mm[mid]['envio_utc'] if mid else None
   if len(values['detalle_revision_json'].encode('utf-16le'))>8000:raise Failure('CRUCE_DETALLE_EXCEDE_LIMITE')
   keys=','.join('['+k+']' for k in values)
   self.execute('INSERT notif.resultado_cruce_notificacion('+keys+') VALUES('+','.join('?' for _ in values)+');',tuple(values.values()))
   return 'GUARDADO'
