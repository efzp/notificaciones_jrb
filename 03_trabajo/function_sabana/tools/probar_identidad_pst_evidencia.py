"""Despliega una prueba limitada, verifica y restaura el paquete original; nunca muestra claves."""
import argparse
import base64
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock,patch
import zipfile

import requests

ROOT=Path(__file__).resolve().parents[1]
AREA=ROOT/'.validation'/'prueba_pst_evidencia_20261203'
SOURCE=AREA/'pst_evidencia_probe.py'
RESTORE=ROOT/'.validation'/'deploy-recibos-durable-20261202.zip'
TEMP=AREA/'paquete_prueba.zip'
REPORT=ROOT/'resultados'/'PRUEBA_IDENTIDAD_PST_EVIDENCIA_20261204.json'
SUB='84e56f9e-b50d-4e86-9ac1-5baef9df3467'
GROUP='rg-jrb-sabana-dev';APP='func-jrb-sabana-dev'
HOST='https://func-jrb-sabana-dev-cjbufggmhqf3ane9.westus2-01.azurewebsites.net'
PROBE='ValidarPstEvidenciaTemporal';KEY_NAME='prueba-temporal-20261204'
EXPECTED_ACTIVE='881b0aaf-a0ba-43e1-99e5-7718ae0ec759'

def az(*args,timeout=120):
    result=subprocess.run(['az.cmd',*args,'--only-show-errors'],capture_output=True,text=True,timeout=timeout)
    if result.returncode:
        # No volcar salidas de comandos de claves ni tokens.
        if 'keys' in args:
            raise RuntimeError('AZ_FALLO_CLAVE_TEMPORAL_'+str(result.returncode))
        detail=result.stderr[-1400:]
        import re
        detail=re.sub(r'(?i)([?&](?:code|sig|token|key)=)[^\s&]+',r'\1[OCULTO]',detail)
        raise RuntimeError('AZ_FALLO_'+str(args[:3])+'_'+str(result.returncode)+':'+detail)
    return result.stdout

def funcs():
    value=az('functionapp','function','list','--subscription',SUB,'-g',GROUP,'-n',APP,'-o','json')
    return {v['name'].rsplit('/',1)[-1] for v in json.loads(value)}

def deploy(package):
    az('functionapp','deployment','source','config-zip','--subscription',SUB,'-g',GROUP,'-n',APP,
       '--src',str(package),'--build-remote','true','--timeout','600',timeout=720)

def local_checks():
    spec=importlib.util.spec_from_file_location('probe_validation',SOURCE)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    payload=base64.urlsafe_b64encode(json.dumps({'oid':module.EXPECTED_PRINCIPAL}).encode()).decode().rstrip('=')
    credential=MagicMock();credential.get_token.return_value=SimpleNamespace(token='e30.'+payload+'.signature')
    container=MagicMock();container.get_container_properties.return_value={'public_access':None}
    blob=container.get_blob_client.return_value
    blob.upload_blob.return_value={'etag':'v1'}
    blob.download_blob.return_value.readall.return_value=module.PAYLOAD
    blob.exists.return_value=False
    service=MagicMock();service.get_container_client.return_value=container
    with patch.object(module,'ManagedIdentityCredential') as mi,patch.object(module,'BlobServiceClient') as client:
        mi.return_value.__enter__.return_value=credential
        client.return_value.__enter__.return_value=service
        result=module.run_probe()
        assert result['estado']=='CORRECTA' and result['ausencia_confirmada']
        blob.upload_blob.assert_called_once();blob.delete_blob.assert_called_once()
        client.assert_called_once()
    bad=base64.urlsafe_b64encode(json.dumps({'oid':'otra-identidad'}).encode()).decode().rstrip('=')
    credential.get_token.return_value=SimpleNamespace(token='e30.'+bad+'.signature')
    with patch.object(module,'ManagedIdentityCredential') as mi,patch.object(module,'BlobServiceClient') as client:
        mi.return_value.__enter__.return_value=credential
        result=module.run_probe()
        assert result['estado']=='FALLIDA' and result['fase']=='IDENTIDAD'
        client.assert_not_called()
    return {'prueba_local_exitosa':True,'identidad_distinta_rechazada_sin_storage':True}

def prepare():
    manifest=json.loads((ROOT/'resultados/manifest_recibos_durable_20261202.json').read_text(encoding='utf-8'))
    with zipfile.ZipFile(RESTORE) as z:
        assert set(z.namelist())==set(manifest)
        assert all(hashlib.sha256(z.read(n)).hexdigest()==h for n,h in manifest.items())
        with zipfile.ZipFile(TEMP,'w',compression=zipfile.ZIP_DEFLATED) as out:
            for name in z.namelist():
                raw=z.read(name)
                if name=='function_app.py':raw+=b'\nfrom pst.pst_evidencia_probe import bp as evidencia_probe_bp\napp.register_functions(evidencia_probe_bp)\n'
                # Preservar permisos Linux; writestr(nombre, ...) asignaria0600
                # y el host no podria leer host.json al montar el paquete.
                out.writestr(copy.copy(z.getinfo(name)),raw)
            info=zipfile.ZipInfo('pst/pst_evidencia_probe.py')
            info.create_system=3;info.external_attr=0o100644<<16;info.compress_type=zipfile.ZIP_DEFLATED
            out.writestr(info,SOURCE.read_bytes())
    with zipfile.ZipFile(TEMP) as packed,zipfile.ZipFile(RESTORE) as original:
        assert all((i.external_attr>>16)&0o444==0o444 for i in packed.infolist()),'PAQUETE_SIN_LECTURA_LINUX'
        assert all(packed.getinfo(n).external_attr==original.getinfo(n).external_attr for n in original.namelist())
        assert len(packed.namelist())==44
    return hashlib.sha256(RESTORE.read_bytes()).hexdigest()

def run():
    report={'fecha':'2026-12-04','validaciones_locales':local_checks(),
        'paquete_original_sha256':prepare(),'prueba':None,'restaurado':False,'clave_temporal_eliminada':False}
    def save():REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    history=json.loads(az('functionapp','log','deployment','list','--subscription',SUB,'-g',GROUP,'-n',APP,'-o','json'))
    active=[h for h in history if h.get('active')]
    assert len(active)==1 and active[0]['id']==EXPECTED_ACTIVE,'DESPLIEGUE_CAMBIO_NO_SOBRESCRIBIR'
    report['despliegue_anterior']=active[0]['id'];before=funcs()
    assert PROBE not in before
    report['funciones_anteriores']=sorted(before);save()
    attempted=False;key_created=False;failure=None;key=None
    try:
        attempted=True;print('Desplegando prueba temporal autenticada.',flush=True)
        deploy(TEMP)
        for _ in range(18):
            if PROBE in funcs():break
            time.sleep(5)
        else:raise RuntimeError('PRUEBA_NO_INDEXADA')
        key=secrets.token_urlsafe(48)
        az('functionapp','function','keys','set','--subscription',SUB,'-g',GROUP,'-n',APP,
           '--function-name',PROBE,'--key-name',KEY_NAME,'--key-value',key)
        key_created=True
        print('Ejecutando escritura, lectura y borrado con identidad de sistema.',flush=True)
        response=requests.post(HOST+'/api/diagnostico/pst-evidencia-temporal',
            headers={'x-functions-key':key},json={},timeout=180)
        try:result=response.json()
        except ValueError:raise RuntimeError('RESPUESTA_PRUEBA_NO_JSON_'+str(response.status_code)) from None
        report['http_prueba']=response.status_code;report['prueba']=result;save()
        print(json.dumps({'http':response.status_code,'resultado':result}),flush=True)
        if response.status_code!=200 or result.get('estado')!='CORRECTA':raise RuntimeError('PRUEBA_STORAGE_FALLIDA')
    except Exception as error:
        failure=type(error).__name__+':'+str(error)
        report['error']=failure;save()
    finally:
        if key_created:
            try:
                az('functionapp','function','keys','delete','--subscription',SUB,'-g',GROUP,'-n',APP,
                   '--function-name',PROBE,'--key-name',KEY_NAME)
                report['clave_temporal_eliminada']=True
            except Exception as error:report['error_limpieza_clave']=type(error).__name__
        key=None
        if attempted:
            print('Restaurando paquete original de la Function.',flush=True)
            try:
                deploy(RESTORE)
                for _ in range(18):
                    after=funcs()
                    if after==before:
                        report['restaurado']=True;report['funciones_despues']=sorted(after);break
                    time.sleep(5)
                if not report['restaurado']:report['error_restauracion']='FUNCIONES_NO_COINCIDEN'
            except Exception as error:report['error_restauracion']=type(error).__name__
        save()
    if not report['restaurado'] or not report['clave_temporal_eliminada'] or failure:
        raise RuntimeError('VALIDACION_REQUIERE_REVISION_VER_REPORTE')
    print('Prueba correcta. Archivo borrado, clave retirada y Function restaurada.',flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--validar-local',action='store_true')
    if parser.parse_args().validar_local:print(json.dumps(local_checks()))
    else:run()
