"""Reenriquece cargas PST vigentes mediante HTTP Durable; nunca copia cuerpos a SQL."""
import hashlib
import json
from pathlib import Path
import sys
import time

import requests

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.publicar_cuerpos_pst import az,SUB,GROUP,APP,HOST
from terceros.database import connect
from pst.repository import PstRepository

REPORT=ROOT/'resultados/ENRIQUECIMIENTO_CUERPOS_COMPLETO_20261204.json'


def snapshot():
    repo=PstRepository(connect('JRB'),time.monotonic()+180)
    try:
        loads=repo.all("SELECT c.id_carga,c.mensajes_extraidos FROM ing.pst_carga c JOIN ing.pst_contenido p "
            "ON p.id_carga_vigente=c.id_carga WHERE c.estado='COMPLETA' ORDER BY c.mensajes_extraidos,c.id_carga;")
        for load in loads:
            load.update(repo.body_progress(load['id_carga']))
        counters=repo.one('SELECT (SELECT COUNT_BIG(*) FROM mail.mensaje) AS mensajes,'
            '(SELECT COUNT_BIG(*) FROM mail.mensaje_origen) AS origenes,'
            '(SELECT COUNT_BIG(*) FROM ing.pst_carga) AS cargas;')
        ids=repo.all('SELECT id_mensaje FROM mail.mensaje ORDER BY id_mensaje;')
        counters['sha256_ids_mensaje']=hashlib.sha256(json.dumps(ids,separators=(',',':')).encode()).hexdigest()
        formats=repo.all("SELECT b.estado,b.formato,COUNT_BIG(*) AS cantidad,SUM(CONVERT(bigint,b.bytes_utf8)) AS bytes_utf8,"
            "SUM(CONVERT(bigint,b.bytes_gzip)) AS bytes_gzip FROM mail.cuerpo_mensaje b JOIN mail.mensaje_origen o "
            "ON o.id_mensaje=b.id_mensaje JOIN ing.pst_contenido p ON p.id_carga_vigente=o.id_carga "
            "WHERE b.version='pst-text-v1' GROUP BY b.estado,b.formato;")
        return dict(cargas=loads,contadores=counters,formatos=formats)
    finally:repo.close()


def source(load_id):
    repo=PstRepository(connect('JRB'),time.monotonic()+90)
    try:
        result=repo.one('SELECT TOP(1) a.drive_id,a.item_id,a.version_origen FROM ing.pst_archivo a '
            'JOIN ing.pst_carga c ON c.id_contenido=a.id_contenido WHERE c.id_carga=? ORDER BY a.id_pst DESC;',(load_id,))
        assert result,'ORIGEN_NO_DISPONIBLE'
        return result
    finally:repo.close()


def run():
    name='enriquecer-cuerpos-20261204'
    firewall=('sql','server','firewall-rule')
    rules=json.loads(az(*firewall,'list','--subscription',SUB,'-g',GROUP,'-s','sql-jrb-sabana-dev','-o','json'))
    assert not any(r['name']==name for r in rules),'REGLA_TEMPORAL_EXISTENTE'
    report={'fecha':'2026-12-04','estado':'EN_CURSO','trabajos':[]}
    def save():REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    created=False
    try:
        az(*firewall,'create','--subscription',SUB,'-g',GROUP,'-s','sql-jrb-sabana-dev','-n',name,
           '--start-ip-address','186.30.130.12','--end-ip-address','186.30.130.12','-o','none')
        created=True
        report['antes']=snapshot();save()
        print(json.dumps({'fase':'INVENTARIO','cargas':report['antes']['cargas']}),flush=True)
        key=az('functionapp','keys','list','--subscription',SUB,'-g',GROUP,'-n',APP,
            '--query','functionKeys.default','-o','tsv').strip()
        assert key and key!='None','CLAVE_NO_DISPONIBLE'
        headers={'x-functions-key':key}
        for load in report['antes']['cargas']:
            if not load['cuerpos_pendientes']:continue
            load_id=load['id_carga']
            response=requests.post(HOST+'/api/pst/ingestas',headers=headers,json=source(load_id),timeout=60)
            assert response.status_code==202,'INICIO_HTTP_'+str(response.status_code)
            data=response.json();job={'id_carga':load_id,'id_seguimiento':data['id_seguimiento'],'estado':data['estado']}
            report['trabajos'].append(job);save()
            print(json.dumps(dict(fase='INICIADA',**job)),flush=True)
            for _ in range(480):
                try:
                    response=requests.get(HOST+'/api/pst/ingestas/'+job['id_seguimiento'],headers=headers,timeout=45)
                    if response.status_code in (429,500,502,503,504):
                        time.sleep(10);continue
                    assert response.status_code==200,'ESTADO_HTTP_'+str(response.status_code)
                    value=response.json()
                except (requests.Timeout,requests.ConnectionError):
                    time.sleep(10);continue
                job['estado']=value['estado']
                job['progreso']=value.get('progreso')
                if value['estado']=='Completed':
                    job['resultado']=value.get('resultado');save()
                    print(json.dumps(dict(fase='COMPLETADA',**job)),flush=True)
                    assert job['resultado']['cuerpos_pendientes']==0,'CUERPOS_PENDIENTES'
                    break
                if value['estado'] in ('Failed','Terminated'):
                    save();raise RuntimeError('ENRIQUECIMIENTO_FALLO_CARGA_'+str(load_id))
                save()
                print(json.dumps(dict(fase='PROGRESO',**job)),flush=True)
                time.sleep(15)
            else:raise RuntimeError('TRABAJO_SIGUE_EN_CURSO')
        key=None;headers=None
        report['despues']=snapshot()
        assert report['antes']['contadores']==report['despues']['contadores'],'CAMBIO_INESPERADO_DE_IDENTIDADES'
        assert all(v['cuerpos_pendientes']==0 for v in report['despues']['cargas']),'PENDIENTES_FINALES'
        report['estado']='COMPLETO';save()
        print(json.dumps({'fase':'FINAL','resultado':report['despues']}),flush=True)
    except Exception as error:
        report['estado']='REQUIERE_REVISION';report['tipo_error']=type(error).__name__
        if isinstance(error,(AssertionError,RuntimeError)):report['codigo']=str(error)
        save();raise
    finally:
        if created:
            az(*firewall,'delete','--subscription',SUB,'-g',GROUP,'-s','sql-jrb-sabana-dev','-n',name)
            report['firewall_temporal_retirado']=True;save()
            print('Acceso SQL temporal retirado.',flush=True)


if __name__=='__main__':
    try:run()
    except Exception as error:
        print('FALLO_CONTROLADO:'+type(error).__name__,flush=True)
        sys.exit(1)
