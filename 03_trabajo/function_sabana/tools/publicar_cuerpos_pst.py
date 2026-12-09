"""Migracion acotada, despliegue y piloto de cuerpos; sin imprimir credenciales ni correos."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import requests

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from terceros.database import connect
from sabana.database import SESSION_OPTIONS
from pst.repository import PstRepository

SUB='84e56f9e-b50d-4e86-9ac1-5baef9df3467'
GROUP='rg-jrb-sabana-dev';APP='func-jrb-sabana-dev'
HOST='https://func-jrb-sabana-dev-cjbufggmhqf3ane9.westus2-01.azurewebsites.net'
REPORT=ROOT/'resultados/DESPLIEGUE_CUERPOS_PST_20261204.json'
PACKAGE=ROOT/'.validation/deploy-cuerpos-20261204.zip'
RESTORE=ROOT/'.validation/deploy-recibos-durable-20261202.zip'
EXPECTED_ACTIVE='bfec9bc5-4aa2-4e67-a902-61534db672d9'


def az(*args,timeout=120):
    result=subprocess.run(['az.cmd',*args,'--only-show-errors'],capture_output=True,text=True,timeout=timeout)
    if result.returncode:
        raise RuntimeError('AZ_FALLO_'+str(args[:3]))
    return result.stdout


def migrate(apply=False):
    con=connect('JRB',write=True)
    repo=PstRepository(con,time.monotonic()+240)
    try:
        repo.execute(SESSION_OPTIONS)
        repo.execute('BEGIN TRANSACTION;')
        repo.execute((ROOT/'sql/19_cuerpos_pst.sql').read_text(encoding='utf-8'))
        while repo.cursor.nextset():pass
        # SQL real: restricciones, conversion hashes y UPDATE/INSERT de un indice.
        mid=repo.one('SELECT TOP(1) id_mensaje FROM mail.mensaje ORDER BY id_mensaje;')['id_mensaje']
        repo.execute('SAVE TRANSACTION prueba_indice;')
        body=dict(version='pst-text-v1',estado='GUARDADO',formato='TEXTO',contenedor='pst-evidencia',
            blob='validacion-sql-no-publicada.json.gz',blob_etag='test',sha256_texto='ab'*32,
            sha256_blob='cd'*32,caracteres=4,bytes_utf8=4,bytes_originales=4,bytes_gzip=24)
        repo.body_batch([(mid,body)])
        repo.body_batch([(mid,body)])
        check=repo.one('SELECT estado,DATALENGTH(sha256_texto) AS hash_bytes FROM mail.cuerpo_mensaje WHERE id_mensaje=?;',(mid,))
        assert check=={'estado':'GUARDADO','hash_bytes':32}
        repo.execute('ROLLBACK TRANSACTION prueba_indice;')
        count=repo.one('SELECT COUNT_BIG(*) AS indices FROM mail.cuerpo_mensaje;')
        repo.execute('COMMIT TRANSACTION;' if apply else 'ROLLBACK TRANSACTION;')
        return dict(aplicada=apply,indice_sql_validado=True,**count)
    except Exception:
        try:repo.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;')
        except Exception:pass
        raise
    finally:repo.close()


def deploy(package):
    az('functionapp','deployment','source','config-zip','--subscription',SUB,'-g',GROUP,'-n',APP,
       '--src',str(package),'--build-remote','true','--timeout','600',timeout=720)


def publish():
    report={'fecha':'2026-12-04','sha256_paquete':hashlib.sha256(PACKAGE.read_bytes()).hexdigest()}
    history=json.loads(az('functionapp','log','deployment','list','--subscription',SUB,'-g',GROUP,'-n',APP,'-o','json'))
    active=[v for v in history if v.get('active')]
    assert len(active)==1 and active[0]['id']==EXPECTED_ACTIVE,'DESPLIEGUE_CAMBIO_NO_SOBRESCRIBIR'
    report['validacion_sql']=migrate(False)
    report['migracion_sql']=migrate(True)
    REPORT.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('Migracion SQL validada y aplicada. Desplegando Function.',flush=True)
    try:
        deploy(PACKAGE)
        fs=json.loads(az('functionapp','function','list','--subscription',SUB,'-g',GROUP,'-n',APP,'-o','json'))
        report['funciones']=sorted(v['name'].rsplit('/',1)[-1] for v in fs)
        assert len(fs)==28 and 'PstProcesarLote' in report['funciones']
        report['desplegado']=True
    except Exception as error:
        report['error']=type(error).__name__
        print('Despliegue no validado; restaurando paquete anterior.',flush=True)
        try:
            deploy(RESTORE);report['restaurado']=True
        finally:REPORT.write_text(json.dumps(report,indent=2),encoding='utf-8')
        raise
    REPORT.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('Function publicada con 28 funciones.',flush=True)


def pilot_start():
    con=connect('JRB')
    repo=PstRepository(con,time.monotonic()+120)
    try:
        document=repo.one('SELECT TOP(1) a.drive_id,a.item_id,a.version_origen FROM ing.pst_archivo a '
            'JOIN ing.pst_carga c ON c.id_contenido=a.id_contenido WHERE c.id_carga=5 AND c.estado=\'COMPLETA\';')
        assert document,'PILOTO_CARGA_5_NO_DISPONIBLE'
        report=json.loads(REPORT.read_text(encoding='utf-8'))
        report['piloto_antes']=repo.one('SELECT COUNT_BIG(*) AS mensajes FROM mail.mensaje;')
    finally:repo.close()
    # Clave existente solo en memoria; nunca en URL, archivos o salida.
    key=az('functionapp','keys','list','--subscription',SUB,'-g',GROUP,'-n',APP,
        '--query','functionKeys.default','-o','tsv').strip()
    assert key and key!='None','CLAVE_NO_DISPONIBLE'
    result=requests.post(HOST+'/api/pst/ingestas',headers={'x-functions-key':key},json=document,timeout=60)
    assert result.status_code==202,'PILOTO_INICIO_HTTP_'+str(result.status_code)
    data=result.json()
    report['piloto']={'id_carga':5,'id_seguimiento':data['id_seguimiento'],'estado':data['estado']}
    REPORT.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report['piloto']),flush=True)


def pilot_status():
    report=json.loads(REPORT.read_text(encoding='utf-8'))
    key=az('functionapp','keys','list','--subscription',SUB,'-g',GROUP,'-n',APP,
        '--query','functionKeys.default','-o','tsv').strip()
    result=requests.get(HOST+'/api/pst/ingestas/'+report['piloto']['id_seguimiento'],
        headers={'x-functions-key':key},timeout=45)
    assert result.status_code==200,'PILOTO_ESTADO_HTTP_'+str(result.status_code)
    data=result.json()
    report['piloto']['consulta']=data
    if data['estado']=='Completed':
        con=connect('JRB');repo=PstRepository(con,time.monotonic()+120)
        try:
            report['piloto_despues']=repo.one('SELECT COUNT_BIG(*) AS mensajes FROM mail.mensaje;')
            assert report['piloto_antes']==report['piloto_despues'],'PILOTO_DUPLICO_MENSAJES'
            report['piloto']['resumen_cuerpos']=repo.body_progress(5)
            report['piloto']['formatos']=repo.all('SELECT b.formato,b.estado,COUNT_BIG(*) AS cantidad,'
                'SUM(CONVERT(bigint,b.bytes_utf8)) AS bytes_utf8,SUM(CONVERT(bigint,b.bytes_gzip)) AS bytes_gzip '
                'FROM mail.cuerpo_mensaje b JOIN mail.mensaje_origen o ON o.id_mensaje=b.id_mensaje '
                'WHERE o.id_carga=5 GROUP BY b.formato,b.estado;')
        finally:repo.close()
    REPORT.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report['piloto']),flush=True)
    return data['estado']


def complete():
    name='prueba-cuerpos-pst-20261204'
    args=('sql','server','firewall-rule')
    rules=json.loads(az(*args,'list','--subscription',SUB,'-g',GROUP,'-s','sql-jrb-sabana-dev','-o','json'))
    assert not any(r['name']==name for r in rules),'REGLA_TEMPORAL_YA_EXISTE'
    created=False
    try:
        az(*args,'create','--subscription',SUB,'-g',GROUP,'-s','sql-jrb-sabana-dev','-n',name,
           '--start-ip-address','186.30.130.12','--end-ip-address','186.30.130.12','-o','none')
        created=True
        print('Acceso SQL temporal limitado a la IP actual.',flush=True)
        publish()
        pilot_start()
        for _ in range(90):
            state=pilot_status()
            if state=='Completed':break
            if state in ('Failed','Terminated'):raise RuntimeError('PILOTO_FALLO')
            time.sleep(15)
        else:raise RuntimeError('PILOTO_SIGUE_EN_CURSO')
    finally:
        if created:
            az(*args,'delete','--subscription',SUB,'-g',GROUP,'-s','sql-jrb-sabana-dev','-n',name)
            print('Regla SQL temporal retirada.',flush=True)
            if REPORT.exists():
                report=json.loads(REPORT.read_text(encoding='utf-8'))
                report['firewall_temporal_retirado']=True
                REPORT.write_text(json.dumps(report,indent=2),encoding='utf-8')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['validar-sql','publicar','piloto-iniciar','piloto-estado','completo'])
    action=p.parse_args().action
    try:
        if action=='validar-sql':print(json.dumps(migrate(False)))
        elif action=='publicar':publish()
        elif action=='piloto-iniciar':pilot_start()
        elif action=='piloto-estado':pilot_status()
        else:complete()
    except Exception as error:
        print('FALLO_CONTROLADO:'+type(error).__name__,flush=True)
        sys.exit(1)
