{
    'name': 'MIGAL | Interfaz clara',
    'version': '19.0.1.28.0',
    'license': 'LGPL-3',
    'author': 'Equipo MIGAL',
    'depends': ['migal_agente', 'migal_reportes', 'migal_ocr', 'crm', 'point_of_sale', 'stock', 'sale_stock', 'sale_order_revision', 'purchase_stock'],
    'data': ['security/ir.model.access.csv', 'views/ubicacion.xml', 'views/interfaz.xml', 'views/menus_por_area.xml', 'views/productos.xml', 'views/formularios.xml', 'views/estados_venta.xml', 'views/direccion_reportes.xml', 'views/acciones_por_etapa.xml', 'views/compra_operativa.xml'],
    'assets': {
        'web._assets_primary_variables': [
            ('prepend', 'migal_ui/static/src/paleta.scss'),
        ],
        'web.assets_backend': ['migal_ui/static/src/interfaz.scss', 'migal_ui/static/src/estructura.scss', 'migal_ui/static/src/productos.scss', 'migal_ui/static/src/resumen_venta.scss',
            'migal_ui/static/src/accesibilidad.scss', 'migal_ui/static/src/lectura.scss', 'migal_ui/static/src/usabilidad_operativa.scss', 'migal_ui/static/src/modo_interfaz.js',
            'migal_ui/static/src/reglas_operativas.js', 'migal_ui/static/src/modo_operativo.js', 'migal_ui/static/src/modo_operativo.scss',
            'migal_ui/static/src/inicio.js', 'migal_ui/static/src/inicio.xml',
            'migal_ui/static/src/menu_organizacion.js', 'migal_ui/static/src/navegacion.js', 'migal_ui/static/src/vistas.js',
            'migal_ui/static/src/navegacion.xml', 'migal_ui/static/src/menu_organizacion.xml', 'migal_ui/static/src/vistas.xml', 'migal_ui/static/src/venta_barra.js', 'migal_ui/static/src/venta_barra.xml',
            'migal_ui/static/src/agente_whatsapp.js', 'migal_ui/static/src/agente_whatsapp.xml', 'migal_ui/static/src/agente_whatsapp.scss'],
        'web.assets_unit_tests': ['migal_ui/static/tests/modo_interfaz.test.js'],
        'point_of_sale._assets_pos': [
            'migal_ui/static/src/pos.scss',
            'migal_ui/static/src/lectura.scss',
            'migal_ui/static/src/pos_ubicacion.js',
            'migal_ui/static/src/pos_ubicacion.xml',
        ],
    },
    'installable': True,
}
