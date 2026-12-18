{
    "name": "MIGAL | Escenario integrado GE703",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "summary": "Carga idempotente del escenario sintético de Ventas, Abastecimiento y Logística",
    "description": """
Escenario demostrativo integrado para MIGAL.

Los registros creados son sintéticos, se identifican con [PRUEBA] y se limitan
a productos, contactos, tarifas y una cotización del caso. El cargador no crea
ni confirma solicitudes de venta, compras, recepciones o pickings.
""",
    "license": "LGPL-3",
    "depends": [
        "migal_agente_suministro",
        "migal_agente_ventas",
        "sale_order_request",
        "migal_ui",
    ],
    "data": [
        "security/groups.xml",
        "security/ir.model.access.csv",
        "views/escenario_views.xml",
    ],
    "installable": True,
    "application": False,
}
