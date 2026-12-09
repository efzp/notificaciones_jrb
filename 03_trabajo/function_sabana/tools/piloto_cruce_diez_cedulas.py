"""Piloto de solo lectura: primeras diez cedulas del query solicitado."""
import json
import argparse
import re
import sys
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from terceros.database import connect

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'resultados'/'cruce_diez_cedulas_20261203.json'

def rows(connection,sql,args=()):
    cursor=connection.cursor()
    try:
        cursor.execute(sql,args)
        names=[c[0] for c in cursor.description]
        return [dict(zip(names,r)) for r in cursor.fetchall()]
    finally:cursor.close()

def main(top=10,cohort_file=None,desde=None,hasta=None,output_file=None):
    if top not in (10,20):raise ValueError('TAMANO_NO_PERMITIDO')
    output=Path(output_file) if output_file else OUT if top==10 else ROOT/'resultados'/'cruce_veinte_cedulas_20261203.json'
    if bool(desde)!=bool(hasta):raise ValueError('PERIODO_INCOMPLETO')
    connection=connect('JRB')
    try:
        connection.cursor().execute('SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION;')
        if cohort_file:
            cedulas=json.loads(Path(cohort_file).read_text(encoding='utf-8'))['cedulas']
            if len(cedulas)!=len(set(cedulas)) or not all(re.fullmatch(r'\d{6,12}',s) for s in cedulas):raise ValueError('COHORTE_INVALIDA')
        else:
            cedulas=[r['cedula'] for r in rows(connection,f"""SELECT DISTINCT TOP({top}) identificacion_paciente AS cedula
              FROM core.caso WHERE NULLIF(LTRIM(RTRIM(identificacion_paciente)),'') IS NOT NULL ORDER BY cedula""")]
        marks=','.join('?' for _ in cedulas)
        case_filter=' AND fecha_audiencia>=? AND fecha_audiencia<?' if desde else ''
        contact_filter=' AND c.fecha_audiencia>=? AND c.fecha_audiencia<?' if desde else ''
        scoped_args=cedulas+([desde,hasta] if desde else [])
        data={'consulta_utc':datetime.now(timezone.utc).isoformat(),'cedulas':cedulas,'audiencia_desde_inclusiva':desde,'audiencia_hasta_exclusiva':hasta}
        data['casos']=rows(connection,f'''SELECT id_caso,identificacion_paciente AS cedula,fecha_audiencia,sala
          FROM core.caso WHERE identificacion_paciente IN({marks}){case_filter} ORDER BY identificacion_paciente,fecha_audiencia,id_caso''',scoped_args)
        data['esperadas']=rows(connection,f'''SELECT * FROM rep.vw_notificaciones_esperadas
          WHERE activo=1 AND cedula IN({marks}){case_filter} ORDER BY cedula,fecha_audiencia,id_esperada''',scoped_args)
        data['contactos']=rows(connection,f'''SELECT d.* FROM rep.vw_destinatarios_esperados d
          JOIN core.caso c ON c.id_caso=d.id_caso WHERE c.identificacion_paciente IN({marks}){contact_filter}''',scoped_args)
        conditions=[];args=[]
        for cedula in cedulas:
            conditions.append('(CHARINDEX(?,m.asunto)>0 OR EXISTS(SELECT 1 FROM mail.adjunto a WHERE a.id_mensaje=m.id_mensaje AND CHARINDEX(?,a.nombre)>0))')
            args.extend([cedula,cedula])
        data['mensajes']=rows(connection,'''SELECT m.id_mensaje,m.clase_mapi,m.asunto,m.envio_utc,
          m.solicita_lectura,m.solicita_entrega,m.version_recibos
          FROM mail.mensaje m WHERE m.clase_mapi LIKE 'IPM.Note%' AND EXISTS(
           SELECT 1 FROM mail.mensaje_origen o JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga
           JOIN ing.pst_carga c ON c.id_carga=o.id_carga AND c.estado='COMPLETA' WHERE o.id_mensaje=m.id_mensaje)
          AND ('''+ ' OR '.join(conditions)+') ORDER BY m.id_mensaje',args)
        ids=[m['id_mensaje'] for m in data['mensajes']]
        if ids:
            mid=','.join('?' for _ in ids)
            data['adjuntos']=rows(connection,f'SELECT id_mensaje,ordinal,nombre FROM mail.adjunto WHERE id_mensaje IN({mid})',ids)
            data['destinatarios']=rows(connection,f'''SELECT DISTINCT d.id_mensaje,d.tipo,
              mail.normalizar_correo_recibo(COALESCE(s.direccion,CASE WHEN x.tipo='SMTP' THEN x.direccion END)) correo
              FROM mail.destinatario d LEFT JOIN mail.direccion x ON x.id_direccion=d.id_direccion
              LEFT JOIN mail.direccion s ON s.id_direccion=d.id_smtp_resuelto
              WHERE d.tipo IN(1,2,3) AND d.id_mensaje IN({mid})''',ids)
            data['eventos']=rows(connection,f'SELECT * FROM rep.vw_eventos_recibos_pst WHERE id_mensaje_original IN({mid})',ids)
        else:
            data.update(adjuntos=[],destinatarios=[],eventos=[])
        data['cobertura_pst']=rows(connection,'''SELECT c.id_carga,c.estado,COUNT_BIG(*) mensajes,
          MIN(m.envio_utc) primer_envio_utc,MAX(m.envio_utc) ultimo_envio_utc
          FROM ing.pst_contenido p JOIN ing.pst_carga c ON c.id_carga=p.id_carga_vigente
          JOIN mail.mensaje_origen o ON o.id_carga=c.id_carga JOIN mail.mensaje m ON m.id_mensaje=o.id_mensaje
          WHERE c.estado='COMPLETA' GROUP BY c.id_carga,c.estado''')
        connection.cursor().execute('COMMIT TRANSACTION;')
    finally:connection.close()
    output.write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    print(json.dumps({'cedulas':cedulas,'casos':len(data['casos']),'esperadas':len(data['esperadas']),
      'contactos':len(data['contactos']),'mensajes_candidatos':len(data['mensajes'])},ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--top',type=int,choices=(10,20),default=10)
    parser.add_argument('--cohort-file');parser.add_argument('--desde');parser.add_argument('--hasta');parser.add_argument('--output-file')
    args=parser.parse_args();main(args.top,args.cohort_file,args.desde,args.hasta,args.output_file)
