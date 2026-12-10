"""Snapshot de solo lectura para piloto de 40 cedulas, audiencias junio/julio2026."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from terceros.database import connect
from tools.piloto_cruce_diez_cedulas import rows

OUT=ROOT/'resultados/piloto40_20261209';OUT.mkdir(exist_ok=True)

def main():
 c=connect('JRB')
 try:
  c.cursor().execute('SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION;')
  ids=[r['cedula'] for r in rows(c,"""SELECT DISTINCT TOP(40) c.identificacion_paciente AS cedula FROM core.caso c
   WHERE c.fecha_audiencia>='20260601' AND c.fecha_audiencia<'20260801'
   AND EXISTS(SELECT 1 FROM notif.esperada e WHERE e.id_caso=c.id_caso AND e.activo=1)
   ORDER BY cedula;""")]
  assert len(ids)==40
  marks=','.join('?' for _ in ids)
  d={'cedulas':ids,'criterio':'Primeras 40 cedulas en orden textual con esperadas activas y audiencias junio/julio2026. No seleccionadas por evidencia PST.'}
  d['esperadas']=rows(c,f"SELECT * FROM rep.vw_notificaciones_esperadas WHERE activo=1 AND fecha_audiencia>='20260601' AND fecha_audiencia<'20260801' AND cedula IN({marks}) ORDER BY cedula,fecha_audiencia,id_esperada;",ids)
  d['contactos']=rows(c,f"SELECT d.* FROM rep.vw_destinatarios_esperados d JOIN core.caso c ON c.id_caso=d.id_caso WHERE c.fecha_audiencia>='20260601' AND c.fecha_audiencia<'20260801' AND c.identificacion_paciente IN({marks});",ids)
  d['mensajes']=rows(c,"""SELECT m.*,o.id_carga,o.identificador_pst,o.indice_en_carpeta,o.flags_mapi,f.ruta_indices,f.nombre AS carpeta,
   s.direccion AS remitente,s.tipo AS tipo_remitente,rr.direccion AS representado,
   b.sha256_texto AS hash_texto_almacenado,b.estado AS estado_cuerpo
   FROM mail.mensaje m JOIN mail.mensaje_origen o ON o.id_mensaje=m.id_mensaje
   JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga
   JOIN ing.pst_carga c ON c.id_carga=o.id_carga AND c.estado='COMPLETA'
   JOIN mail.pst_carpeta f ON f.id_carga=o.id_carga AND f.id_carpeta=o.id_carpeta
   LEFT JOIN mail.direccion s ON s.id_direccion=m.id_remitente
   LEFT JOIN mail.direccion rr ON rr.id_direccion=m.id_representado
   LEFT JOIN mail.cuerpo_mensaje b ON b.id_mensaje=m.id_mensaje ORDER BY o.id_carga,f.id_carpeta,o.indice_en_carpeta;""")
  d['archivos']=rows(c,"""SELECT DISTINCT p.id_carga_vigente AS id_carga,p.tamano_bytes,CONVERT(varchar(64),p.sha256,2) AS sha256,a.nombre
   FROM ing.pst_contenido p JOIN ing.pst_carga c ON c.id_carga=p.id_carga_vigente AND c.estado='COMPLETA'
   JOIN ing.pst_archivo a ON a.id_contenido=p.id_contenido;""")
  d['destinatarios']=rows(c,"""SELECT d.id_mensaje,d.tipo,d.fuente,d.nombre_mostrado,
   mail.normalizar_correo_recibo(COALESCE(s.direccion,CASE WHEN x.tipo='SMTP' THEN x.direccion END)) AS correo
   FROM mail.destinatario d LEFT JOIN mail.direccion x ON x.id_direccion=d.id_direccion
   LEFT JOIN mail.direccion s ON s.id_direccion=d.id_smtp_resuelto
   WHERE EXISTS(SELECT 1 FROM mail.mensaje_origen o JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga WHERE o.id_mensaje=d.id_mensaje);""")
  d['referencias']=rows(c,'SELECT id_mensaje,tipo,valor_texto FROM mail.referencia_mensaje WHERE tipo IN(1,2,3);')
  d['eventos']=rows(c,'SELECT * FROM rep.vw_eventos_recibos_pst;')
  d['adjuntos']=rows(c,'SELECT id_mensaje,nombre FROM mail.adjunto;')
  d['conteos_sql']=rows(c,'SELECT (SELECT COUNT_BIG(*) FROM notif.resultado_cruce_notificacion) AS resultados_cruce,(SELECT COUNT_BIG(*) FROM mail.mensaje) AS mensajes;')[0]
  c.cursor().execute('COMMIT TRANSACTION;')
 finally:c.close()
 def default(v):
  if isinstance(v,bytes):return v.hex()
  return str(v)
 (OUT/'snapshot.json').write_text(json.dumps(d,ensure_ascii=False,indent=2,default=default),encoding='utf-8')
 from collections import Counter
 domains=Counter((m['remitente'] or '').rsplit('@',1)[-1].lower() for m in d['mensajes'] if m['clase_mapi'].startswith('IPM.Note'))
 print(json.dumps({'cedulas':len(ids),'casos':len({e['id_caso'] for e in d['esperadas']}),'esperadas':len(d['esperadas']),'mensajes':len(d['mensajes']),'dominios_remitentes':domains.most_common(12),'cargas':d['archivos']},ensure_ascii=False),flush=True)

if __name__=='__main__':main()
