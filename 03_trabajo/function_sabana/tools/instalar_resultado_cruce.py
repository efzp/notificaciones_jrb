"""Valida con rollback y aplica solo el DDL de resultado de cruce en JRB."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from terceros.database import connect
from sabana.database import SESSION_OPTIONS,sql_number

DDL=ROOT/'sql/20_resultado_cruce_notificacion.sql'
REPORT=ROOT/'resultados/INSTALACION_RESULTADO_CRUCE_JRB_20261209.json'
TABLE='notif.resultado_cruce_notificacion'


def counts(cursor):
    r=cursor.execute('SELECT (SELECT COUNT_BIG(*) FROM notif.esperada),'
        '(SELECT COUNT_BIG(*) FROM mail.mensaje),(SELECT COUNT_BIG(*) FROM mail.cuerpo_mensaje);').fetchone()
    return dict(zip(('esperadas','mensajes','cuerpos_indexados'),r))


def validate():
    import pyodbc
    con=connect('JRB',write=True);cur=con.cursor()
    script=DDL.read_text(encoding='utf-8')
    checks=[]
    try:
        cur.execute(SESSION_OPTIONS)
        before=counts(cur)
        exists=cur.execute('SELECT OBJECT_ID(?,\'U\');',TABLE).fetchone()[0] is not None
        cur.execute('BEGIN TRANSACTION;')
        for _ in range(2):
            cur.execute(script)
            while cur.nextset():pass
        checks.extend(('ddl_aplicable','ddl_repetible'))
        cur.execute('SET XACT_ABORT OFF;')
        ids=[r[0] for r in cur.execute('SELECT TOP(2) id_esperada FROM notif.esperada WHERE activo=1 ORDER BY id_esperada;')]
        assert len(ids)==2
        mid=cur.execute('SELECT TOP(1) id_mensaje FROM mail.mensaje ORDER BY id_mensaje;').fetchone()[0]
        job=str(uuid.uuid4())

        def insert(eid,state='SIN_EVIDENCIA_LOCALIZADA',**fields):
            values=dict(id_esperada=eid,id_ejecucion=job,estado_revision_notificacion=state,
                canal='CORREO',metodo_validacion='REGLAS',version_regla_cruce='prueba-ddl-no-publicada',**fields)
            cols=','.join('['+n+']' for n in values)
            return cur.execute('INSERT '+TABLE+'('+cols+') OUTPUT inserted.id_resultado_cruce VALUES('
                +','.join('?' for _ in values)+');',tuple(values.values())).fetchone()[0]

        def rejected(label,expected,action):
            cur.execute('SAVE TRANSACTION prueba_invalida;')
            try:action()
            except pyodbc.Error as error:
                number=sql_number(error)
                assert number in expected,(label,number)
                cur.execute('ROLLBACK TRANSACTION prueba_invalida;')
                checks.append(label)
            else:raise AssertionError('NO_RECHAZADO_'+label)

        rid=insert(ids[0])
        assert cur.execute('SELECT e.id_esperada FROM '+TABLE+' r JOIN notif.esperada e ON e.id_esperada=r.id_esperada WHERE r.id_resultado_cruce=?;',rid).fetchone()[0]==ids[0]
        checks.append('fk_esperada_valida')
        rejected('fk_esperada_inexistente',{547},lambda:insert(-1))
        rejected('un_solo_resultado_vigente',{2601,2627},lambda:insert(ids[0]))
        cur.execute('UPDATE '+TABLE+' SET activo=0 WHERE id_resultado_cruce=?;',rid)
        insert(ids[0])
        checks.append('historia_mas_resultado_vigente')
        rejected('estado_fuera_catalogo',{547},lambda:insert(ids[1],'ENTREGA_CERTIFICADA'))
        rejected('entrega_sin_soporte',{547},lambda:insert(ids[1],'ENTREGA_REPORTADA',entrega_reportada=True))
        rejected('lectura_sin_soporte',{547},lambda:insert(ids[1],'LECTURA_REPORTADA',lectura_reportada=True))
        rejected('fk_mensaje_inexistente',{547},lambda:insert(ids[1],'ENVIO_LOCALIZADO',envio_localizado=True,id_mensaje_envio=-1))
        rejected('json_invalido',{547},lambda:insert(ids[1],detalle_revision_json='{no-json'))
        # Lectura no inventa ni exige un reporte de entrega.
        cur.execute('SAVE TRANSACTION lectura_independiente;')
        reading=insert(ids[1],'LECTURA_REPORTADA',lectura_reportada=True,id_mensaje_lectura=mid)
        assert cur.execute('SELECT entrega_reportada FROM '+TABLE+' WHERE id_resultado_cruce=?;',reading).fetchone()[0] is None
        cur.execute('ROLLBACK TRANSACTION lectura_independiente;')
        checks.append('lectura_independiente_de_entrega')
        cur.execute('SAVE TRANSACTION plataforma;')
        values=(ids[1],job,'REQUIERE_VALIDACION_PLATAFORMA','PLATAFORMA_PROPIA','REGLAS','prueba-ddl-no-publicada')
        cur.execute('INSERT '+TABLE+'(id_esperada,id_ejecucion,estado_revision_notificacion,canal,metodo_validacion,version_regla_cruce) VALUES(?,?,?,?,?,?);',values)
        cur.execute('ROLLBACK TRANSACTION plataforma;')
        checks.append('plataforma_sin_correo')
        cur.execute('ROLLBACK TRANSACTION;')
        assert before==counts(cur)
        assert (cur.execute('SELECT OBJECT_ID(?,\'U\');',TABLE).fetchone()[0] is not None)==exists
        checks.append('rollback_sin_cambios_datos')
        return dict(pruebas=checks,conteos=before,existia=exists)
    finally:
        try:cur.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;')
        finally:cur.close();con.close()


def apply():
    con=connect('JRB',write=True);cur=con.cursor()
    try:
        cur.execute(SESSION_OPTIONS)
        before=counts(cur)
        cur.execute(DDL.read_text(encoding='utf-8'))
        while cur.nextset():pass
        assert before==counts(cur)
        columns=[r[0] for r in cur.execute('SELECT name FROM sys.columns WHERE object_id=OBJECT_ID(?) ORDER BY column_id;',TABLE)]
        fks=[dict(nombre=r[0],tabla_destino=r[1],columna_destino=r[2]) for r in cur.execute(
            'SELECT f.name,OBJECT_SCHEMA_NAME(f.referenced_object_id)+\'.\'+OBJECT_NAME(f.referenced_object_id),c.name '
            'FROM sys.foreign_keys f JOIN sys.foreign_key_columns fc ON fc.constraint_object_id=f.object_id '
            'JOIN sys.columns c ON c.object_id=f.referenced_object_id AND c.column_id=fc.referenced_column_id '
            'WHERE f.parent_object_id=OBJECT_ID(?) ORDER BY f.name;',TABLE)]
        total=cur.execute('SELECT COUNT_BIG(*) FROM '+TABLE+';').fetchone()[0]
        return dict(aplicada=True,tabla=TABLE,columnas=columns,relaciones=fks,resultados=total,conteos=before)
    finally:cur.close();con.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--aplicar',action='store_true');args=parser.parse_args()
    report={'fecha':'2026-12-09','sha256_sql':hashlib.sha256(DDL.read_bytes()).hexdigest()}
    try:
        report['validacion']=validate()
        if args.aplicar:report['instalacion']=apply()
        REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False))
    except Exception as error:
        report['error']={'tipo':type(error).__name__,'codigo_sql':sql_number(error)}
        if isinstance(error,AssertionError):report['error']['validacion']=str(error)
        REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report['error']));sys.exit(1)
