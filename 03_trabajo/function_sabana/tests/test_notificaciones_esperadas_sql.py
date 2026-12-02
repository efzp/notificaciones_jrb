"""DDL/generacion opt-in. Todo se ejecuta en una transaccion exterior revertida."""
import hashlib
import json
import os
import re
import unittest
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

from sabana.database import SESSION_OPTIONS
from terceros.database import connect


class InstallerTests(unittest.TestCase):
    def test_installer_matches_source_and_has_no_go_batches(self):
        root=Path(__file__).resolve().parents[1]
        source=(root/'sql/16_notificaciones_esperadas.sql').read_text(encoding='utf-8')
        installer=(root/'sql/16_instalar_notificaciones_esperadas.sql').read_text(encoding='utf-8')
        self.assertIn(hashlib.sha256(source.encode()).hexdigest(),installer)
        self.assertNotRegex(installer,r'(?im)^GO\s*$')
        self.assertIn('COMMIT TRANSACTION;',installer)
        for name in ('notif.esperada','notif.esperada_correo','notif.actualizar_esperadas',
                     'rep.vw_notificaciones_esperadas','rep.vw_destinatarios_esperados','rep.vw_cobertura_notificaciones'):
            self.assertIn(name,installer)


@unittest.skipUnless(os.getenv('NOTIF_SQL_VALIDAR')=='1','Requiere identidad SQL explicita')
class ExpectedSqlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection=connect('JRB',write=True)
        cls.addClassCleanup(cls.cleanup)
        cls.cursor=cls.connection.cursor()
        if cls.cursor.execute("SELECT OBJECT_ID(N'notif.esperada');").fetchone()[0]:
            raise unittest.SkipTest('Existen tablas reales; usar una copia para estas pruebas')
        cls.before=cls.source_totals()
        cls.cursor.execute(SESSION_OPTIONS+' SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION;')
        script=(Path(__file__).resolve().parents[1]/'sql'/'16_notificaciones_esperadas.sql').read_text(encoding='utf-8')
        for batch in re.split(r'(?im)^GO\s*$',script):
            if batch.strip():
                cls.cursor.execute(batch)
                while cls.cursor.nextset():pass
        cls.events=[]

    @classmethod
    def source_totals(cls):
        return tuple(cls.connection.cursor().execute("""SELECT
          (SELECT COUNT_BIG(*) FROM ing.canopus_fila),
          (SELECT COUNT_BIG(*) FROM ref.contacto_reportado),
          (SELECT COUNT_BIG(*) FROM mail.direccion),
          (SELECT id_carga_terceros FROM ing.terceros_publicacion WHERE id=1),
          (SELECT MAX(id_carga_canopus) FROM ing.canopus_carga);""").fetchone())

    @classmethod
    def cleanup(cls):
        try:
            cls.connection.cursor().execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;')
            if hasattr(cls,'before') and cls.source_totals()!=cls.before:
                raise AssertionError('LOS_CONTEOS_ORIGINALES_CAMBIARON')
            if hasattr(cls,'events'):print(json.dumps({'simulaciones_y_publicaciones_rollback':cls.events}))
        finally:cls.connection.close()

    def execute(self, parameters='@simular=0'):
        self.cursor.execute('EXEC notif.actualizar_esperadas '+parameters+';')
        row=self.cursor.fetchone()
        result=dict(zip([c[0] for c in self.cursor.description],row))
        while self.cursor.nextset():pass
        self.events.append(result)
        return result

    def fingerprint(self):
        state=[]
        for table in ('notif.esperada','notif.esperada_correo'):
            state.append([tuple(r) for r in self.cursor.execute('SELECT * FROM '+table+' ORDER BY 1,2;')])
        return hashlib.sha256(json.dumps(state,default=str).encode()).hexdigest()

    def test_1_simulation_does_not_write(self):
        result=self.execute('@simular=1')
        self.assertGreater(result['obligaciones'],0)
        self.assertEqual(self.cursor.execute('SELECT COUNT(*) FROM notif.esperada;').fetchone()[0],0)

    def test_2_generation_and_replay_are_idempotent(self):
        first=self.execute();before=self.fingerprint();second=self.execute()
        self.assertEqual(first,second)
        self.assertEqual(self.fingerprint(),before)
        self.assertEqual(self.cursor.execute('SELECT COUNT_BIG(*) FROM notif.esperada WHERE activo=1;').fetchone()[0],first['obligaciones'])
        self.assertEqual(self.cursor.execute('SELECT COUNT_BIG(*) FROM notif.esperada_correo WHERE activo=1;').fetchone()[0],first['contactos'])

    def test_3_independent_excluded_and_two_insurers_preserved(self):
        self.assertEqual(self.cursor.execute("""SELECT COUNT(*) FROM notif.esperada n
          JOIN core.entidad e ON e.id_entidad=n.id_entidad WHERE n.activo=1 AND n.tipo_parte='ultimoempleador'
          AND LTRIM(RTRIM(e.nombre)) COLLATE Latin1_General_100_CI_AI=N'INDEPENDIENTE';""").fetchone()[0],0)
        self.assertGreater(self.cursor.execute("SELECT COUNT(*) FROM notif.esperada WHERE activo=1 AND tipo_parte='paciente';").fetchone()[0],0)
        originals=self.cursor.execute("""SELECT DISTINCT cp.id_caso,cp.id_entidad
          FROM ing.archivo a JOIN ing.carga ca ON ca.id_carga=a.id_carga_vigente AND ca.estado='PUBLICADA'
          JOIN ing.fila_origen f ON f.id_carga=ca.id_carga JOIN ing.parte_fila p ON p.id_fila=f.id_fila AND p.tipo_parte='aseguradora'
          JOIN core.caso_parte cp ON cp.id_caso_parte=p.id_caso_parte
          WHERE cp.id_entidad IS NOT NULL;""").fetchall()
        cut=self.cursor.execute('SELECT id_carga_terceros FROM ing.terceros_publicacion WHERE id=1;').fetchone()[0]
        mapping={r[0]:r[1] for r in self.cursor.execute("""SELECT id_entidad_origen,id_entidad_representante
          FROM ref.entidad_equivalencia WHERE id_carga_terceros=? AND origen='JRB' AND tipo_parte='aseguradora'
          AND id_entidad_representante IS NOT NULL;""",cut)}
        grouped=defaultdict(set)
        for case,entity in originals:grouped[case].add(mapping.get(entity,entity))
        duals=[(case,len(entities)) for case,entities in grouped.items() if len(entities)>1]
        actual={r[0]:r[1] for r in self.cursor.execute("""SELECT id_caso,COUNT(*)
          FROM notif.esperada WHERE tipo_parte='aseguradora' AND activo=1 GROUP BY id_caso;""")}
        for case,count in duals:
            self.assertEqual(actual.get(case,0),count)
        self.events.append({'casos_con_varias_aseguradoras_verificados':len(duals)})

    def test_4_preferred_source_multiple_addresses_and_fallback(self):
        case=self.cursor.execute("""SELECT TOP(1) e.id_caso FROM notif.esperada e
          JOIN notif.esperada_correo r ON r.id_esperada=e.id_esperada
          WHERE e.activo=1 AND e.tipo_parte='paciente' AND r.activo=1 AND r.origen='CANOPUS';""").fetchone()[0]
        source=self.cursor.execute("""SELECT TOP(1) f.id_fila FROM ing.archivo a
          JOIN ing.carga ca ON ca.id_carga=a.id_carga_vigente AND ca.estado='PUBLICADA'
          JOIN ing.fila_origen f ON f.id_carga=ca.id_carga
          JOIN ing.parte_fila p ON p.id_fila=f.id_fila AND p.tipo_parte='paciente' WHERE f.id_caso=?;""",case).fetchone()[0]
        for _ in range(2):
            address=self.cursor.execute("INSERT mail.direccion(tipo,direccion) OUTPUT inserted.id_direccion VALUES('SMTP',?);",
                 uuid4().hex+'@example.invalid').fetchone()[0]
            self.cursor.execute("""INSERT ref.contacto_reportado(origen,id_fila_consolidado,tipo_parte,campo_origen,id_direccion,estado)
              VALUES('CONSOLIDADO',?,'paciente','prueba_correo',?,'UTILIZABLE');""",source,address)
        self.execute('@id_caso='+str(case)+',@simular=0')
        selected=self.cursor.execute("SELECT origen FROM rep.vw_destinatarios_esperados WHERE id_caso=? AND tipo_parte='paciente';",case).fetchall()
        self.assertEqual([r[0] for r in selected],['CONSOLIDADO','CONSOLIDADO'])
        self.cursor.execute("UPDATE ref.contacto_reportado SET estado='REVISION' WHERE id_fila_consolidado=? AND campo_origen='prueba_correo';",source)
        self.execute('@id_caso='+str(case)+',@simular=0')
        selected=self.cursor.execute("SELECT origen FROM rep.vw_destinatarios_esperados WHERE id_caso=? AND tipo_parte='paciente';",case).fetchall()
        self.assertTrue(selected)
        self.assertTrue(all(r[0]=='CANOPUS' for r in selected))

    def test_5_canopus_scope_replay(self):
        load=self.cursor.execute('SELECT MAX(id_carga_canopus) FROM ing.canopus_carga WHERE vigente=1;').fetchone()[0]
        self.execute('@id_carga_canopus='+str(load)+',@simular=0')
        before=self.fingerprint()
        self.execute('@id_carga_canopus='+str(load)+',@simular=0')
        self.assertEqual(self.fingerprint(),before)

    def test_6_coverage_keeps_missing_applicability_visible(self):
        counts=dict((r[0],r[1]) for r in self.cursor.execute(
            'SELECT estado_aplicabilidad,COUNT_BIG(*) FROM rep.vw_cobertura_notificaciones GROUP BY estado_aplicabilidad;'))
        self.assertGreater(counts.get('NO_APLICA_INDEPENDIENTE',0),0)
        self.assertGreater(counts.get('REVISION_APLICABILIDAD',0),0)
        self.events.append({'cobertura':counts})
