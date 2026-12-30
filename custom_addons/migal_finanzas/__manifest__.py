{
    'name': 'MIGAL | Control comercial y financiero',
    'version': '19.0.1.10.0', 'license': 'LGPL-3', 'author': 'Equipo MIGAL',
    'depends': ['migal_ui', 'migal_agente_cobranzas', 'migal_agente_pagos', 'migal_agente_marketing', 'migal_agente_contabilidad'],
    'data': ['security/ir.model.access.csv', 'views/finanzas.xml', 'views/resumen_venta.xml', 'views/recorridos.xml', 'views/cobro_simple.xml'],
    'installable': True,
}
