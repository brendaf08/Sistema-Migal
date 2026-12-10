{
    "name": "Agente MIGAL · Contabilidad",
    "version": "19.0.1.0.0",
    "category": "Accounting",
    "summary": "Agente de contabilidad: revisiones de cierre, conciliación, IGV referencial e inconsistencias",
    "description": """
Agente de contabilidad (responsable: César Joaquín)
===================================================

* Solo lectura sobre contabilidad: no crea ni modifica asientos, no concilia, no paga ni aprueba.
  KeyFacil conserva la emisión fiscal (RN-009); los importes de IGV que muestra son referenciales.
* Herramientas: pendientes_cierre, movimientos_mes, conciliacion_bancaria_asistida, igv_mensual y
  detectar_inconsistencias. pendientes_cierre consulta resumen_cartera a cobranzas y
  resumen_obligaciones a pagos.
* Emite EV-058 (inconsistencia contable detectada) solo para hallazgos verificados. Escucha
  EV-038, EV-040, EV-043 y EV-055 y acumula movimientos de forma idempotente sin duplicar reintentos.

Ficha: producto/agentes/contabilidad.md · Contratos: arquitectura/integraciones/INT-02-contratos-agentes.md
""",
    "author": "Grupo 1 GE703 - ERP MIGAL",
    "website": "https://github.com/brendaf08/ERP-Migal",
    "license": "LGPL-3",
    "depends": ["migal_agente", "account", "sales_team"],
    "data": [
        "security/ir.model.access.csv",
        "security/ir_rule.xml",
    ],
    "installable": True,
    "application": False,
}
