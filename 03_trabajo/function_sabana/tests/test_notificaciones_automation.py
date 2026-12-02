import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from canopus.functions import run_orchestration as canopus
from terceros.functions import run_orchestration_v2 as terceros_v2
from notificaciones import control, dispatch, functions, worker
from notificaciones.domain import execution, job_id

RESERVATION = dict(estado='RESERVADA',id_ejecucion='de15045c-c933-4ec4-923b-a9f9e643280a',
                   solicitudes=2,completa=False,id_carga_canopus=12)


def context(value=None):
    return SimpleNamespace(get_input=lambda:value or {},instance_id='source-technical',
        current_utc_datetime=datetime(2026,11,6,tzinfo=timezone.utc),
        set_custom_status=Mock(),continue_as_new=Mock(),
        call_activity_with_retry=lambda name,retry,value:(name,value),
        create_timer=lambda when:('timer',when))


class DomainTests(unittest.TestCase):
    def test_job_id_stable_and_revision_changes_job(self):
        self.assertEqual(job_id('CANOPUS','source-1'),job_id('CANOPUS','source-1'))
        self.assertNotEqual(job_id('CANOPUS','source-1'),job_id('CANOPUS','source-2'))
        self.assertNotIn('source-1',job_id('CANOPUS','source-1'))

    def test_reservation_rejects_unbounded_inputs(self):
        self.assertEqual(execution(RESERVATION)[2],12)
        for change in ({'solicitudes':True},{'solicitudes':1001},{'id_ejecucion':'bad'},
                       {'completa':True},{'id_carga_canopus':None},{'completa':0}):
            with self.assertRaises(ValueError):execution(dict(RESERVATION,**change))


@patch.dict(os.environ,{'NOTIF_AUTOMATION_ENABLED':'1'})
class DispatchTests(unittest.TestCase):
    def client(self,state=None):
        current=SimpleNamespace(runtime_status=SimpleNamespace(name=state)) if state else None
        return SimpleNamespace(get_status=AsyncMock(return_value=current),start_new=AsyncMock())

    def test_launch_does_not_access_sql_or_store_source_data(self):
        client=self.client()
        with patch.object(control,'claim') as claim:
            result=asyncio.run(dispatch.schedule(client,'CANOPUS','source-1'))
        self.assertEqual(result['estado'],'PROGRAMADA')
        self.assertEqual(client.start_new.call_args.kwargs['client_input'],{})
        self.assertEqual(client.start_new.call_args.args[0],'OrquestarNotificacionesEsperadas')
        claim.assert_not_called()

    def test_duplicate_disabled_and_failed_dispatch_do_not_lose_publication(self):
        client=self.client('Running')
        result=asyncio.run(dispatch.schedule(client,'TERCEROS','source-1'))
        self.assertEqual(result['estado'],'Running');client.start_new.assert_not_awaited()
        with patch.dict(os.environ,{'NOTIF_AUTOMATION_ENABLED':'0'}):
            self.assertEqual(asyncio.run(dispatch.schedule(None,'CANOPUS','source-1')),{'estado':'DESHABILITADA'})
        client=self.client();client.start_new.side_effect=RuntimeError('private token')
        result=asyncio.run(dispatch.schedule(client,'CANOPUS','source-1'))
        self.assertEqual(result['estado'],'AVISO_PENDIENTE')
        self.assertNotIn('private',json.dumps(result))

    def test_activity_error_is_sanitized(self):
        method=functions.update_activity._function.get_user_function()
        with patch.object(worker,'process',side_effect=Exception('private SQL')), \
             self.assertRaisesRegex(RuntimeError,'^NOTIF_ACTIVIDAD_NO_DISPONIBLE$'):
            method({})


class OrchestrationTests(unittest.TestCase):
    def test_canopus_old_history_unchanged_and_v2_schedules_only_publication(self):
        flow=canopus(context({'blob':'technical'}))
        self.assertEqual(next(flow)[0],'CanopusProcesar')
        with self.assertRaises(StopIteration):
            flow.send({'estado':'PUBLICADA'})
        flow=canopus(context({'blob':'technical'}),programar=True);next(flow)
        self.assertEqual(flow.send({'estado':'PUBLICADA'})[0],'ProgramarNotificacionesEsperadas')
        with self.assertRaises(StopIteration) as done:flow.send({'estado':'PROGRAMADA'})
        self.assertEqual(done.exception.value['esperadas']['estado'],'PROGRAMADA')
        flow=canopus(context(),programar=True);next(flow)
        with self.assertRaises(StopIteration) as done:flow.send({'estado':'ERROR'})
        self.assertNotIn('esperadas',done.exception.value)

    def test_terceros_v2_notifies_after_committed_master(self):
        flow=terceros_v2(context({'id_actualizacion':10}))
        self.assertEqual(next(flow)[0],'TercerosProcesarActualizacion')
        self.assertEqual(flow.send({'estado':'COMPLETADA'})[0],'ProgramarNotificacionesEsperadas')
        with self.assertRaises(StopIteration) as done:flow.send({'estado':'PROGRAMADA'})
        self.assertEqual(done.exception.value['estado'],'COMPLETADA')

    def test_waits_with_durable_timer_drains_batches_and_reports_exhaustion(self):
        ctx=context();flow=functions.run_orchestration(ctx)
        self.assertEqual(next(flow)[0],'ActualizarNotificacionesEsperadas')
        self.assertEqual(flow.send({'estado':'ESPERANDO','espera_segundos':120})[0],'timer')
        self.assertEqual(flow.send(None)[0],'ActualizarNotificacionesEsperadas')
        self.assertEqual(flow.send({'estado':'COMPLETADA','obligaciones':10})[0],'ActualizarNotificacionesEsperadas')
        with self.assertRaises(StopIteration) as done:flow.send({'estado':'SIN_PENDIENTES'})
        self.assertEqual(done.exception.value['ultimo_lote']['obligaciones'],10)
        flow=functions.run_orchestration(context());next(flow)
        with self.assertRaises(StopIteration) as done:flow.send({'estado':'REQUIERE_REVISION','agotadas':1})
        self.assertEqual(done.exception.value['estado'],'REQUIERE_REVISION')


@patch.dict(os.environ,{'NOTIF_AUTOMATION_ENABLED':'1'})
class WorkerTests(unittest.TestCase):
    def test_no_work_and_disabled_do_not_generate(self):
        with patch.object(control,'claim',return_value={'estado':'SIN_PENDIENTES'}),patch.object(worker,'generate') as generate:
            self.assertEqual(worker.process({})['estado'],'SIN_PENDIENTES');generate.assert_not_called()
        with patch.dict(os.environ,{'NOTIF_AUTOMATION_ENABLED':'0'}),patch.object(control,'claim') as claim:
            self.assertEqual(worker.process({})['estado'],'DESHABILITADA');claim.assert_not_called()

    def test_generation_failure_remains_retryable_and_does_not_return_sql(self):
        with patch.object(control,'claim',return_value=RESERVATION),patch.object(worker,'generate',side_effect=Exception('private SQL')), \
             patch.object(control,'fail') as fail:
            result=worker.process({})
        fail.assert_called_once_with(RESERVATION)
        self.assertEqual(result['estado'],'ESPERANDO');self.assertNotIn('private',json.dumps(result))

    def test_success_and_lost_reservation_are_handled(self):
        with patch.object(control,'claim',return_value=RESERVATION),patch.object(worker,'generate',return_value={'estado':'COMPLETADA'}):
            self.assertEqual(worker.process({})['estado'],'COMPLETADA')
        with patch.object(worker,'connect') as connect,patch.object(control,'assert_reserved',side_effect=RuntimeError('NOTIF_RESERVA_PERDIDA')):
            connection=connect.return_value
            connection.cursor.return_value.execute.return_value.fetchone.return_value=(0,)
            with self.assertRaisesRegex(RuntimeError,'NOTIF_RESERVA_PERDIDA'):worker.generate(RESERVATION)
        statements=[c.args[0] for c in connection.cursor.return_value.execute.call_args_list]
        self.assertFalse(any(s.startswith('EXEC notif.actualizar_esperadas') for s in statements))
        self.assertTrue(any('ROLLBACK' in s for s in statements))
        connection.close.assert_called_once()


class PackagingTests(unittest.TestCase):
    def test_runtime_includes_notificaciones_without_deploying_sql_migrations(self):
        from tools.preparar_paquete import SOURCE,prepare
        with tempfile.TemporaryDirectory(prefix='.validation-notificaciones-',dir=SOURCE) as folder:
            files=prepare(Path(folder)/'deploy')
        self.assertIn('notificaciones/functions.py',files)
        self.assertIn('notificaciones/worker.py',files)
        self.assertNotIn('sql/17_automatizacion_esperadas.sql',files)
