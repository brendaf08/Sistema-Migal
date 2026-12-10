{
    "name": "Agente MIGAL · Ventas",
    "version": "19.0.2.0.0",
    "category": "Sales/Sales",
    "summary": "Agente de ventas: cotizaciones, envío al cliente, seguimiento y solicitud de orden de venta",
    "description": """
Agente de ventas (responsable: Brenda Mirano)
=============================================

* Las herramientas comerciales existentes (cotizaciones por cliente y versión, WhatsApp, QR) siguen en el
  núcleo y pertenecen a este agente; se trasladarán aquí después de la entrega.
* Contexto comercial, revisión, agenda y borradores de recuperación y cambios revisables.
* Ofrece consultar_cotizaciones_perdidas a marketing con datos reales, motivos explícitos y versiones vigentes.
* Consume evaluar_cobertura_preliminar (suministro) y consultar_situacion_credito (cobranzas).
* Emite EV-018 (orden de venta confirmada). Escucha EV-027 (recepción validada) y EV-057 (campaña aprobada).

Ficha: producto/agentes/ventas.md · Contratos: arquitectura/integraciones/INT-02-contratos-agentes.md
""",
    "author": "Grupo 1 GE703 - ERP MIGAL",
    "website": "https://github.com/brendaf08/ERP-Migal",
    "license": "LGPL-3",
    "depends": ["migal_agente", "sale_management", "crm", "migal_reportes", "migal_ocr", "sale_order_revision", "point_of_sale", "pos_sale"],
    "data": ["security/ir.model.access.csv", "security/reglas.xml", "views/comercial.xml"],
    "installable": True,
    "application": False,
}
