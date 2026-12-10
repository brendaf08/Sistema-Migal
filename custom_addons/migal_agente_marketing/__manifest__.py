{
    "name": "Agente MIGAL · Marketing",
    "version": "19.0.2.0.0",
    "category": "Sales/CRM",
    "summary": "Agente de marketing: segmentación de clientes, productos para promoción y campañas para aprobar",
    "description": """
Agente de marketing (responsable: Brenda Mirano)
================================================

* Analiza y redacta; no envía mensajes masivos sin aprobación de Gerencia (RN-022).
* Herramientas iniciales: clientes_inactivos (consulta a cobranzas a quién excluir, solo esa bandera) y
  productos_para_promocion (consulta consultar_baja_rotacion a suministro; fuente operativa real).
* Consume consultar_situacion_credito, consultar_baja_rotacion y consultar_cotizaciones_perdidas.
* Emite EV-057 solo después de la aprobación humana de una propuesta comercial.

Ficha: producto/agentes/marketing.md · Contratos: arquitectura/integraciones/INT-02-contratos-agentes.md
""",
    "author": "Grupo 1 GE703 - ERP MIGAL",
    "website": "https://github.com/brendaf08/ERP-Migal",
    "license": "LGPL-3",
    "depends": ["migal_agente", "sale_management", "crm", "migal_agente_ventas", "point_of_sale", "pos_sale"],
    "data": ["security/ir.model.access.csv", "security/reglas.xml", "views/propuesta.xml"],
    "installable": True,
    "application": False,
}
