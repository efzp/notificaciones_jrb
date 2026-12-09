"""Enriquece mensajes existentes por ID de carga/elemento, sin nuevas cargas ni correos."""
import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from terceros.database import connect
from sabana.database import SESSION_OPTIONS
from pst.extract import extract_message, folder_at
from pst.receipts import RECEIPTS_VERSION
from pst.repository import PstRepository
from pst.domain import PstRequest
from pst.cloud import open_pst
from pst.range_io import RangeReader


def batches():
    script = (Path(__file__).resolve().parents[1]/'sql/18_recibos_pst.sql').read_text(encoding='utf-8-sig')
    return [b for b in re.split(r'^GO\s*$',script,flags=re.M|re.I) if b.strip()]


def migrate(connection, apply=False):
    cursor=connection.cursor()
    try:
        if not apply:
            cursor.execute('BEGIN TRANSACTION;')
        for sql in batches():
            cursor.execute(sql)
            while cursor.nextset():
                pass
        if not apply:
            cursor.execute('ROLLBACK TRANSACTION;')
    except Exception:
        cursor.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;')
        raise
    finally:
        cursor.close()


@contextmanager
def verified_file(repo, row, directory, container=None, graph=None):
    import pypff
    sources=repo.all('SELECT nombre,drive_id,item_id,version_origen FROM ing.pst_archivo WHERE id_contenido=?;', (row['id_contenido'],))
    if container is not None:
        from azure.core.exceptions import ResourceNotFoundError
        for source in sources:
            name=PstRequest(source['drive_id'],source['item_id'],source['version_origen']).job_id+'.pst'
            try:
                prop=container.get_blob_client(name).get_blob_properties()
            except ResourceNotFoundError:
                continue
            if prop.size!=row['tamano_bytes'] or prop.metadata.get('sha256','').lower()!=row['sha256'].lower():
                raise RuntimeError('PST_BLOB_CONTENIDO_NO_COINCIDE')
            # El cargador verifico SHA-256; If-Match protege cada lectura por rangos.
            with open_pst(container,{'blob':name,'blob_etag':prop.etag,'bytes':prop.size}) as file:
                yield file,lambda:None
            return
        raise RuntimeError('PST_BLOB_NO_DISPONIBLE')
    if graph is not None:
        from urllib.parse import quote,urlparse
        import requests
        for source in sources:
            endpoint='drives/'+quote(source['drive_id'],safe='')+'/items/'+quote(source['item_id'],safe='')
            metadata=graph.get(endpoint)
            if metadata.get('eTag')!=source['version_origen'] or metadata.get('size')!=row['tamano_bytes']:
                continue
            url=metadata.get('@microsoft.graph.downloadUrl','')
            parsed=urlparse(url)
            if parsed.scheme!='https' or not parsed.hostname or not parsed.hostname.endswith('.sharepoint.com'):
                raise RuntimeError('PST_DESCARGA_SP_NO_PERMITIDA')
            def fetch(offset,length):
                try:
                    with requests.get(url,headers={'Range':f'bytes={offset}-{offset+length-1}',
                      'If-Match':metadata['eTag']},stream=True,timeout=(15,60)) as response:
                        expected=f'bytes {offset}-{offset+length-1}/{metadata["size"]}'
                        if response.status_code!=206 or response.headers.get('Content-Range')!=expected:
                            raise RuntimeError('RANGO_INVALIDO')
                        data=response.content
                        if len(data)!=length:
                            raise RuntimeError('RANGO_INCOMPLETO')
                        return data
                except Exception:
                    raise RuntimeError('PST_RANGO_SP_NO_DISPONIBLE') from None
            def unchanged():
                current=graph.get(endpoint)
                if current.get('eTag')!=metadata['eTag'] or current.get('size')!=metadata['size']:
                    raise RuntimeError('PST_VERSION_SP_CAMBIO')
            reader=RangeReader(metadata['size'],fetch)
            file=pypff.file();opened=False
            try:
                file.open_file_object(reader);opened=True
                yield file,unchanged
            finally:
                if opened:file.close()
                reader.close()
            return
        raise RuntimeError('PST_VERSION_SP_NO_COINCIDE')
    paths=[directory/r['nombre'] for r in sources if (directory/r['nombre']).is_file()]
    if not paths:
        raise RuntimeError('PST_LOCAL_NO_DISPONIBLE')
    path=paths[0];before=path.stat()
    if before.st_size!=row['tamano_bytes']:
        raise RuntimeError('PST_TAMANO_NO_COINCIDE')
    with path.open('rb') as stream:
        fingerprint=hashlib.file_digest(stream,'sha256').hexdigest()
    if fingerprint.lower()!=row['sha256'].lower():
        raise RuntimeError('PST_CONTENIDO_NO_COINCIDE')
    def unchanged():
        after=path.stat()
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
            raise RuntimeError('PST_CAMBIO_DURANTE_LECTURA')
    file=pypff.file();file.open(str(path))
    try:
        yield file,unchanged
    finally:
        file.close()


def update(directory, apply=False, load_id=None, container=None, graph=None):
    import pypff
    connection=connect('JRB',write=apply)
    repo=PstRepository(connection,time.monotonic()+7200)
    repo.execute(SESSION_OPTIONS)
    stats=Counter()
    try:
        origins=repo.all('''SELECT o.id_mensaje,o.id_carga,o.identificador_pst,o.indice_en_carpeta,
          f.ruta_indices,c.id_contenido,CONVERT(varchar(64),p.sha256,2) AS sha256,p.tamano_bytes,
          m.message_id,m.clase_mapi,m.asunto
          FROM mail.mensaje_origen o JOIN ing.pst_carga c ON c.id_carga=o.id_carga
          JOIN ing.pst_contenido p ON p.id_carga_vigente=c.id_carga
          JOIN mail.pst_carpeta f ON f.id_carga=o.id_carga AND f.id_carpeta=o.id_carpeta
          JOIN mail.mensaje m ON m.id_mensaje=o.id_mensaje
          WHERE c.estado='COMPLETA' AND (m.version_recibos IS NULL OR m.version_recibos<>?)
          AND (? IS NULL OR c.id_carga=?) ORDER BY p.tamano_bytes,c.id_carga,f.id_carpeta,o.indice_en_carpeta;''',
          (RECEIPTS_VERSION,load_id,load_id))
        grouped=defaultdict(list)
        for row in origins:
            grouped[row['id_carga']].append(row)
        for load,rows in grouped.items():
            print(json.dumps({'fase':'VERIFICANDO_SHAREPOINT' if graph else 'VERIFICANDO_BLOB' if container else 'VERIFICANDO_SHA256','id_carga':load}),file=sys.stderr,flush=True)
            with verified_file(repo,rows[0],directory,container,graph) as (file,unchanged):
                for start in range(0,len(rows),100):
                    values=[]
                    for row in rows[start:start+100]:
                        native=folder_at(file,json.loads(row['ruta_indices'])).get_sub_message(row['indice_en_carpeta'])
                        if native.identifier!=row['identificador_pst']:
                            raise RuntimeError('PST_ELEMENTO_NO_COINCIDE')
                        value=extract_message(native)
                        if not value or (value['message_id'],value['clase'],value['asunto'])!=(row['message_id'],row['clase_mapi'],row['asunto']):
                            raise RuntimeError('PST_MENSAJE_NO_COINCIDE')
                        values.append((row['id_mensaje'],value))
                    unchanged()
                    if apply:
                        with repo.transaction():
                            repo.lock(load)
                            if not repo.one('SELECT id_contenido FROM ing.pst_contenido WHERE id_carga_vigente=?;', (load,)):
                                raise RuntimeError('PST_CARGA_DEJO_DE_SER_VIGENTE')
                            repo.receipt_batch(values)
                    for _,value in values:
                        stats['mensajes']+=1
                        stats['reportes']+=len(value['reportes'])
                        stats['solicitan_lectura']+=value.get('solicita_lectura') is True
                        stats['solicitan_entrega']+=value.get('solicita_entrega') is True
                    print(json.dumps({'fase':'ACTUALIZANDO' if apply else 'SIMULANDO','id_carga':load,'mensajes':min(start+100,len(rows)),'total':len(rows)}),file=sys.stderr,flush=True)
            stats['cargas']+=1
        return dict(stats,aplicado=apply,version_recibos=RECEIPTS_VERSION)
    finally:
        repo.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    migration=sub.add_parser('migrar');migration.add_argument('--aplicar',action='store_true')
    refresh=sub.add_parser('actualizar');refresh.add_argument('directorio',type=Path)
    refresh.add_argument('--aplicar',action='store_true');refresh.add_argument('--id-carga',type=int)
    args=parser.parse_args()
    if args.command=='migrar':
        connection=connect('JRB',write=True)
        try:
            migrate(connection,args.aplicar)
        finally:
            connection.close()
        print(json.dumps({'migracion':18,'aplicada':args.aplicar,'prueba_revertida':not args.aplicar}))
    else:
        print(json.dumps(update(args.directorio.resolve(),args.aplicar,args.id_carga)))
