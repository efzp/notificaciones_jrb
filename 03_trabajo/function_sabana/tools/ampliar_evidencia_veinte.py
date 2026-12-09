"""Evidencia de candidatos de las veinte cedulas; consultas de solo lectura."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from terceros.database import connect
from tools.piloto_cruce_diez_cedulas import rows

root=Path(__file__).resolve().parents[1];out=root/'resultados'
parser=argparse.ArgumentParser();parser.add_argument('--data-file');parser.add_argument('--label',default='veinte',choices=('veinte','junio_julio'))
args=parser.parse_args()
path=Path(args.data_file) if args.data_file else out/'cruce_veinte_cedulas_20261203.json';data=json.loads(path.read_text(encoding='utf-8'))
ids={m['id_mensaje'] for m in data['mensajes']}
for p in out.glob(f'cuerpos_{args.label}_carga*20261203.json'):
 part=json.loads(p.read_text(encoding='utf-8'))
 ids.update(h['id_mensaje'] for h in part['coincidencias'])
ids=sorted(ids);marks=','.join('?' for _ in ids)
c=connect('JRB')
try:
 related=rows(c,f'''SELECT DISTINCT m.id_mensaje FROM mail.referencia_mensaje r
   JOIN mail.mensaje m ON m.hash_message_id=r.hash_valor AND m.message_id=r.valor_texto
   WHERE r.id_mensaje IN({marks}) AND r.tipo IN(1,2,3) AND m.clase_mapi LIKE 'IPM.Note%' ''',ids)
 ids=sorted(set(ids).union(r['id_mensaje'] for r in related));marks=','.join('?' for _ in ids)
 data['mensajes']=rows(c,f'''SELECT m.id_mensaje,m.message_id,m.clase_mapi,m.asunto,m.envio_utc,
   m.solicita_lectura,m.solicita_entrega,m.version_recibos,d.direccion remitente,d.tipo tipo_remitente,
   r.direccion representado,m.nombre_remitente
   FROM mail.mensaje m LEFT JOIN mail.direccion d ON d.id_direccion=m.id_remitente
   LEFT JOIN mail.direccion r ON r.id_direccion=m.id_representado WHERE m.id_mensaje IN({marks}) ORDER BY m.id_mensaje''',ids)
 data['adjuntos']=rows(c,f'SELECT id_mensaje,ordinal,nombre FROM mail.adjunto WHERE id_mensaje IN({marks})',ids)
 data['destinatarios']=rows(c,f'''SELECT DISTINCT d.id_mensaje,d.tipo,
   mail.normalizar_correo_recibo(COALESCE(s.direccion,CASE WHEN x.tipo='SMTP' THEN x.direccion END)) correo
   FROM mail.destinatario d LEFT JOIN mail.direccion x ON x.id_direccion=d.id_direccion
   LEFT JOIN mail.direccion s ON s.id_direccion=d.id_smtp_resuelto WHERE d.tipo IN(1,2,3) AND d.id_mensaje IN({marks})''',ids)
 data['eventos']=rows(c,f'''SELECT e.* FROM rep.vw_eventos_recibos_pst e WHERE e.id_mensaje_original IN({marks})
   OR EXISTS(SELECT 1 FROM mail.referencia_mensaje r JOIN mail.mensaje m ON m.hash_message_id=r.hash_valor AND m.message_id=r.valor_texto
   WHERE r.id_mensaje=e.id_aviso AND r.tipo IN(1,2,3) AND m.id_mensaje IN({marks}))''',ids+ids)
 data['procedencias']=rows(c,f'''SELECT m.id_mensaje,o.id_carga,o.identificador_pst,p.ruta_indices,p.nombre carpeta
   FROM mail.mensaje m JOIN mail.mensaje_origen o ON o.id_mensaje=m.id_mensaje
   JOIN mail.pst_carpeta p ON p.id_carga=o.id_carga AND p.id_carpeta=o.id_carpeta WHERE m.id_mensaje IN({marks})''',ids)
 reference_ids=sorted(set(ids).union(e['id_aviso'] for e in data['eventos']))
 reference_marks=','.join('?' for _ in reference_ids)
 data['referencias']=rows(c,f'SELECT id_mensaje,tipo,valor_texto FROM mail.referencia_mensaje WHERE id_mensaje IN({reference_marks})',reference_ids)
finally:c.close()
path.write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print(json.dumps({'candidatos':len(ids),'eventos':len(data['eventos']),
 'resumen_eventos':{str(k):sum(e['estado_vinculo']==k for e in data['eventos']) for k in ('VINCULADA','AMBIGUA','SIN_REFERENCIA')},
 'respuestas':[m for m in data['mensajes'] if m['id_mensaje'] in (4238,5185)],
 },ensure_ascii=True,default=str))
