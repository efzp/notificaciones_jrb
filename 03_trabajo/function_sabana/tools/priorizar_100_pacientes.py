"""Seleccion fija de 100 cedulas distintas, priorizando notificacion al paciente."""
import json,sys
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from terceros.database import connect
from tools.instalar_resumen_notificaciones import call
OUT=ROOT/'resultados/prioritarios100_20261210'
ROLES={'paciente':'pacientes','eps':'eps','afp':'afp','arl':'arl','aseguradoras':'aseguradoras','empleador':'empleador'}
POSITIVE={'ENVIO_LOCALIZADO','ENTREGA_REPORTADA','LECTURA_REPORTADA'}

def scores(row):
 applicable=[key for key in ROLES if not row[key].startswith('NO_APLICA')]
 timely=sum(row['condicion_'+ROLES[k]] is True for k in applicable)
 resolved=sum(row['condicion_'+ROLES[k]] is True or row['condicion_'+ROLES[k]+'_extemporaneo'] is True for k in applicable)
 patient_priority=0 if row['paciente'] not in POSITIVE or not (row['condicion_pacientes'] or row['condicion_pacientes_extemporaneo']) else 1 if row['condicion_pacientes_extemporaneo'] else 2
 return dict(prioridad_paciente=patient_priority,condiciones_aplicables=len(applicable),condiciones_cumplidas=timely,
  condiciones_resueltas=resolved,condiciones_pendientes=len(applicable)-resolved)

def key(row):
 return (row['prioridad_paciente'],row['condiciones_cumplidas'],row['condiciones_resueltas'],-row['condiciones_pendientes'],
  str(row['fecha_audiencia']),row['cedula'],row['id_caso'])

def main():
 OUT.mkdir(exist_ok=True)
 con=connect('JRB');cur=con.cursor()
 try:
  cur.execute('SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION;')
  when=cur.execute('SELECT SYSUTCDATETIME();').fetchone()[0].isoformat()
  data=call(cur,"@desde='20260601',@hasta='20260801',@incluir_detalle=0")
  cur.execute('COMMIT TRANSACTION;')
 finally:cur.close();con.close()
 for row in data:row.update(scores(row))
 # El peor caso representa la prioridad del paciente; sus otros casos se conservaran en la vista.
 patients={}
 for row in sorted(data,key=key):patients.setdefault(row['cedula'],row)
 selected=sorted(patients.values(),key=key)[:100];assert len(selected)==100
 for rank,row in enumerate(selected,1):row['orden_seleccion']=rank
 ids={row['cedula'] for row in selected};all_cases=[row for row in data if row['cedula'] in ids]
 document=dict(corte_utc=when,desde='2026-06-01',hasta_exclusivo='2026-08-01',
  criterio=['Primero paciente pendiente de notificacion atribuible o de temporalidad','Despues menor numero de partes oportunas, excluyendo NO_APLICA',
   'Despues menor numero de partes resueltas aun extemporaneas','Despues mas partes pendientes','Desempate audiencia mas antigua, cedula e id_caso'],
  pacientes=100,casos=len(all_cases),poblacion_pacientes=len(patients),poblacion_casos=len(data),seleccion=selected,casos_seleccionados=all_cases)
 (OUT/'seleccion.json').write_text(json.dumps(document,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
 (OUT/'resumen_periodo_fuente.json').write_text(json.dumps(data,ensure_ascii=False,default=str),encoding='utf-8')
 lines=['100 PACIENTES PRIORITARIOS - JUNIO/JULIO 2026',f'Corte UTC: {when}',
  'Se seleccionan cedulas distintas. Orden: paciente pendiente, menos partes oportunas, menos resueltas, mas pendientes, audiencia mas antigua.',
  'NO_APLICA no aumenta el numero de condiciones cumplidas. El caso mas critico determina la posicion; la vista incluye sus otros casos del periodo.','']
 for r in selected:
  lines.append(f"{r['orden_seleccion']:03d}. Cedula {r['cedula']} | {r['nombre_paciente'] or 'SIN NOMBRE VIGENTE'} | caso prioritario {r['id_caso']} | audiencia {r['fecha_audiencia']} | sala {r['sala']}")
  lines.append(f"     Paciente: {r['paciente']} | oportunas {r['condiciones_cumplidas']}/{r['condiciones_aplicables']} | resueltas {r['condiciones_resueltas']} | pendientes {r['condiciones_pendientes']}")
  lines.append(f"     Revision: {r['resumen_no_cumplimiento'] or 'SIN PENDIENTES DE REVISION'}")
 (OUT/'LISTADO_100_PACIENTES.txt').write_text('\n'.join(lines),encoding='utf-8')
 print(json.dumps({'pacientes':len(selected),'casos':len(all_cases),'estado_paciente':dict(Counter(r['paciente'] for r in selected)),
  'condiciones_oportunas':dict(Counter(r['condiciones_cumplidas'] for r in selected)),
  'condiciones_resueltas':dict(Counter(r['condiciones_resueltas'] for r in selected)),
  'primeros_5':[{k:r[k] for k in ('orden_seleccion','cedula','id_caso','paciente','condiciones_cumplidas','condiciones_pendientes')} for r in selected[:5]]},ensure_ascii=True))

if __name__=='__main__':main()
