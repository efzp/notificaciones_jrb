"""Avisos, reservas y generador reales; transaccion revertida y fuentes de prueba."""
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from sabana.database import SESSION_OPTIONS
from terceros.database import connect
from notificaciones import control, worker

ROOT=Path(__file__).resolve().parents[1]


class BorrowedConnection:
    def __init__(self,connection):self.connection=connection
    def __getattr__(self,name):return getattr(self.connection,name)
    def close(self):pass


@unittest.skipUnless(os.getenv('NOTIF_AUTOMATION_SQL_VALIDAR')=='1','Requiere identidad SQL explicita')
class NotificationAutomationSqlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection=connect('JRB',write=True);cls.cursor=cls.connection.cursor()
        cls.addClassCleanup(cls.cleanup)
        if cls.cursor.execute("SELECT OBJECT_ID(N'notif.actualizacion');").fetchone()[0]:
            raise unittest.SkipTest('Existe una cola real; usar copia para las pruebas')
        cls.before=cls.totals()
        installer=(ROOT/'sql/16_instalar_notificaciones_esperadas.sql').read_text(encoding='utf-8')
        queue=(ROOT/'sql/17_automatizacion_esperadas.sql').read_text(encoding='utf-8')
        # Compilar los triggers originales en una transaccion corta y liberar sus bloqueos.
        cls.cursor.execute(SESSION_OPTIONS+' SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION;')
        for script in (installer,queue):
            cls.cursor.execute(script)
            while cls.cursor.nextset():pass
        cls.cursor.execute('ROLLBACK TRANSACTION;')
        cls.cursor.execute('BEGIN TRANSACTION;')
        cls.cursor.execute(installer)
        while cls.cursor.nextset():pass
        cls.cursor.execute("""CREATE TABLE notif.prueba_archivo(id_archivo bigint PRIMARY KEY,id_carga_vigente bigint NULL);
            CREATE TABLE notif.prueba_canopus(id_carga_canopus int PRIMARY KEY,vigente bit,estado varchar(12));
            CREATE TABLE notif.prueba_terceros(id tinyint PRIMARY KEY,id_carga_terceros int);""")
        for original,fake in (
            ('TRIGGER ing.tr_archivo_avisar_esperadas ON ing.archivo','TRIGGER notif.tr_prueba_archivo ON notif.prueba_archivo'),
            ('TRIGGER ing.tr_canopus_avisar_esperadas ON ing.canopus_carga','TRIGGER notif.tr_prueba_canopus ON notif.prueba_canopus'),
            ('TRIGGER ing.tr_terceros_avisar_esperadas ON ing.terceros_publicacion','TRIGGER notif.tr_prueba_terceros ON notif.prueba_terceros')):
            if original not in queue:raise AssertionError('TRIGGER_FUENTE_CAMBIO')
            queue=queue.replace(original,fake)
        cls.cursor.execute(queue)
        while cls.cursor.nextset():pass
        cls.load=cls.cursor.execute('SELECT MAX(id_carga_canopus) FROM ing.canopus_carga WHERE vigente=1;').fetchone()[0]
        cls.events=[]
        cls.env=patch.dict(os.environ,{'NOTIF_AUTOMATION_ENABLED':'1','NOTIF_DEBOUNCE_SECONDS':'0'})
        cls.env.start();cls.addClassCleanup(cls.env.stop)
        for module in (control,worker):
            change=patch.object(module,'connect',return_value=BorrowedConnection(cls.connection))
            change.start();cls.addClassCleanup(change.stop)

    @classmethod
    def totals(cls):
        base=tuple(cls.cursor.execute("""SELECT
          (SELECT COUNT_BIG(*) FROM ref.contacto_reportado),
          (SELECT COUNT_BIG(*) FROM mail.direccion),
          (SELECT COUNT_BIG(*) FROM ing.canopus_fila),
          (SELECT id_carga_terceros FROM ing.terceros_publicacion WHERE id=1),
          (SELECT COUNT(*) FROM ing.archivo WHERE id_carga_vigente IS NOT NULL),
          OBJECT_ID(N'notif.esperada'),OBJECT_ID(N'notif.actualizacion');""").fetchone())
        if base[-2]:
            return base+tuple(cls.cursor.execute('SELECT (SELECT COUNT_BIG(*) FROM notif.esperada),(SELECT COUNT_BIG(*) FROM notif.esperada_correo);').fetchone())
        return base

    @classmethod
    def cleanup(cls):
        try:
            cls.cursor.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;')
            if hasattr(cls,'before') and cls.totals()!=cls.before:raise AssertionError('ORIGINALES_MODIFICADOS')
            if hasattr(cls,'events'):print(json.dumps({'automatizacion_sql_revertida':cls.events},default=str))
        finally:cls.connection.close()

    def test_1_triggers_only_emit_on_publication_change(self):
        q=self.cursor
        q.execute("INSERT notif.prueba_archivo VALUES(1,NULL); INSERT notif.prueba_canopus VALUES(?,0,'RECIBIDA');",self.load)
        self.assertEqual(q.execute('SELECT COUNT(*) FROM notif.actualizacion;').fetchone()[0],1)
        q.execute("UPDATE notif.prueba_archivo SET id_carga_vigente=1; UPDATE notif.prueba_canopus SET vigente=1,estado='PUBLICADA'; INSERT notif.prueba_terceros VALUES(1,9);")
        self.assertEqual(q.execute('SELECT COUNT(*) FROM notif.actualizacion;').fetchone()[0],4)
        q.execute("UPDATE notif.prueba_archivo SET id_carga_vigente=id_carga_vigente; UPDATE notif.prueba_canopus SET vigente=vigente; UPDATE notif.prueba_terceros SET id_carga_terceros=id_carga_terceros;")
        self.assertEqual(q.execute('SELECT COUNT(*) FROM notif.actualizacion;').fetchone()[0],4)
        q.execute('UPDATE notif.prueba_archivo SET id_carga_vigente=NULL; UPDATE notif.prueba_canopus SET vigente=0;')
        self.assertEqual(q.execute('SELECT COUNT(*) FROM notif.actualizacion;').fetchone()[0],6)
        # Solo avisos ficticios; conservar el inicial MANUAL para probar generacion completa.
        q.execute("DELETE notif.actualizacion WHERE fuente<>'MANUAL';")

    def test_2_new_notice_during_generation_is_not_completed_with_old_batch(self):
        reservation=control.claim();self.assertEqual(reservation['estado'],'RESERVADA')
        self.assertTrue(reservation['completa'])
        original=control.complete
        def incoming(cursor,value,result):
            cursor.execute("INSERT notif.actualizacion(fuente,id_carga_origen) VALUES('CANOPUS',?);",self.load)
            return original(cursor,value,result)
        with patch.object(control,'complete',side_effect=incoming):
            result=worker.generate(reservation)
        self.assertEqual(result['estado'],'COMPLETADA')
        self.assertEqual(self.cursor.execute("SELECT COUNT(*) FROM notif.actualizacion WHERE estado='PENDIENTE';").fetchone()[0],1)
        self.events.append(result)

    def test_3_scoped_generation_and_duplicate_delivery(self):
        result=worker.process({})
        self.assertEqual(result['estado'],'COMPLETADA')
        self.assertFalse(result['completa']);self.assertEqual(result['id_carga_canopus'],self.load)
        self.assertEqual(worker.process({})['estado'],'SIN_PENDIENTES')
        self.events.append(result)

    def test_3a_expired_lease_is_reclaimed_and_exhausted(self):
        q=self.cursor
        own=q.execute("INSERT notif.actualizacion(fuente) OUTPUT inserted.id_actualizacion VALUES('MANUAL');").fetchone()[0]
        first=control.claim();self.assertEqual(first['estado'],'RESERVADA')
        q.execute('UPDATE notif.actualizacion SET reserva_hasta_utc=DATEADD(SECOND,-1,SYSUTCDATETIME()) WHERE id_actualizacion=?;',own)
        second=control.claim()
        self.assertNotEqual(first['id_ejecucion'],second['id_ejecucion'])
        with self.assertRaisesRegex(RuntimeError,'NOTIF_RESERVA_PERDIDA'):control.assert_reserved(q,first)
        q.execute('UPDATE notif.actualizacion SET max_intentos=intentos WHERE id_actualizacion=?;',own)
        control.fail(second)
        self.assertEqual(q.execute('SELECT estado FROM notif.actualizacion WHERE id_actualizacion=?;',own).fetchone()[0],'AGOTADA')
        self.assertEqual(control.claim()['estado'],'REQUIERE_REVISION')
        q.execute('DELETE notif.actualizacion WHERE id_actualizacion=?;',own)
        self.events.append({'reserva_expirada_y_limite_de_intentos_verificados':True})

    def test_3b_two_canopus_loads_are_grouped_as_full_generation(self):
        self.cursor.execute("INSERT notif.actualizacion(fuente,id_carga_origen) VALUES('CANOPUS',?),('CANOPUS',?);",self.load,self.load+1)
        batch=control.claim()
        self.assertTrue(batch['completa']);self.assertEqual(batch['solicitudes'],2)
        self.assertIsNone(batch['id_carga_canopus'])
        self.cursor.execute('DELETE notif.actualizacion WHERE id_ejecucion=?;',batch['id_ejecucion'])

    def test_3c_consolidado_waits_for_requested_master_refresh(self):
        q=self.cursor
        own=q.execute("INSERT notif.actualizacion(fuente,id_carga_origen) OUTPUT inserted.id_actualizacion VALUES('CONSOLIDADO',1);").fetchone()[0]
        pending=q.execute("""INSERT ing.terceros_actualizacion(origen,tipo_fuente,id_carga_origen,hash_revision)
          OUTPUT inserted.id_actualizacion VALUES('JRB','EXCEL',N'999999999999',?);""",uuid4().bytes+uuid4().bytes).fetchone()[0]
        self.assertEqual(control.claim()['estado'],'ESPERANDO')
        self.assertEqual(q.execute('SELECT intentos FROM notif.actualizacion WHERE id_actualizacion=?;',own).fetchone()[0],0)
        q.execute('DELETE ing.terceros_actualizacion WHERE id_actualizacion=?;',pending)
        q.execute('DELETE notif.actualizacion WHERE id_actualizacion=?;',own)

    def test_4_failure_rolls_back_generation_before_queue_completion(self):
        # Forzar una escritura real del generador con un contacto sintetico.
        q=self.cursor
        case=q.execute("""SELECT TOP(1) e.id_caso FROM notif.esperada e
          JOIN notif.esperada_correo r ON r.id_esperada=e.id_esperada AND r.activo=1 AND r.origen='CANOPUS'
          WHERE e.activo=1 AND e.tipo_parte='paciente';""").fetchone()[0]
        source=q.execute("""SELECT TOP(1) f.id_fila FROM ing.fila_origen f
          JOIN ing.carga ca ON ca.id_carga=f.id_carga AND ca.estado='PUBLICADA'
          JOIN ing.archivo a ON a.id_carga_vigente=ca.id_carga
          JOIN ing.parte_fila p ON p.id_fila=f.id_fila AND p.tipo_parte='paciente'
          WHERE f.id_caso=?;""",case).fetchone()[0]
        address=q.execute("INSERT mail.direccion(tipo,direccion) OUTPUT inserted.id_direccion VALUES('SMTP',?);",
                          uuid4().hex+'@example.invalid').fetchone()[0]
        q.execute("""INSERT ref.contacto_reportado(origen,id_fila_consolidado,tipo_parte,campo_origen,id_direccion,estado)
          VALUES('CONSOLIDADO',?,'paciente','prueba_automatizacion',?,'UTILIZABLE');""",source,address)
        q.execute("INSERT notif.actualizacion(fuente,id_carga_origen) VALUES('CANOPUS',?);",self.load)
        reservation=control.claim()
        with patch.object(control,'complete',side_effect=RuntimeError('PRUEBA_ANTES_CONFIRMAR')), \
             self.assertRaisesRegex(RuntimeError,'PRUEBA_ANTES_CONFIRMAR'):
            worker.generate(reservation)
        self.assertEqual(q.execute('SELECT @@TRANCOUNT;').fetchone()[0],0)
        self.assertEqual(self.totals(),self.before)
        self.events.append({'fallo_antes_completar_revertido':True})
