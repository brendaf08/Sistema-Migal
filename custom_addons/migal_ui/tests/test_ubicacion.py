from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.exceptions import AccessError, ValidationError


@tagged('post_install', '-at_install')
class TestUbicacionMigal(TransactionCase):

    def test_mueble_compartido_por_productos_y_variantes(self):
        mueble = self.env['migal.ubicacion.mueble'].create({
            'codigo': ' m-01 ', 'name': 'Estante de tornillos',
        })
        self.assertEqual(mueble.codigo, 'M-01')
        products = self.env['product.template'].create([
            {'name': 'Producto de prueba 1', 'migal_mueble_id': mueble.id},
            {'name': 'Producto de prueba 2', 'migal_mueble_id': mueble.id},
        ])
        self.assertEqual(products.mapped('migal_mueble_codigo'), ['M-01', 'M-01'])
        self.assertEqual(products[0].product_variant_id.migal_mueble_id, mueble)
        self.assertEqual(products[0].migal_mueble_etiqueta, 'M-01 — Estante de tornillos')
        mueble.write({'name': 'Estante de herramientas'})
        self.assertEqual(products[1].migal_mueble_etiqueta, 'M-01 — Estante de herramientas')
        products[0].migal_mueble_id = False
        self.assertFalse(products[0].migal_mueble_codigo)
        with self.assertRaises(ValidationError):
            mueble.write({'codigo': '  '})

    def test_lectura_cajero_sin_edicion_catalogo(self):
        cajero = new_test_user(self.env, login='test_migal_mueble_pos', groups='point_of_sale.group_pos_user')
        mueble = self.env['migal.ubicacion.mueble'].create({'codigo': 'M-02', 'name': 'Mostrador'})
        self.assertEqual(mueble.with_user(cajero).codigo, 'M-02')
        with self.assertRaises(AccessError):
            mueble.with_user(cajero).write({'name': 'Otro'})

    def test_campos_pos(self):
        config = self.env['pos.config'].search([], limit=1)
        if not config:
            self.skipTest('No hay configuración de punto de venta en la base de pruebas.')
        fields = self.env['product.template']._load_pos_data_fields(config)
        self.assertIn('migal_mueble_codigo', fields)
        self.assertIn('migal_mueble_etiqueta', fields)

    def test_plantilla_pos_no_sombrea_getters_de_tarjeta(self):
        """OWL usa una asignación al contexto; un getter del mismo nombre la bloquea."""
        import re
        from lxml import etree
        from odoo.tools import file_open

        with file_open('migal_ui/static/src/pos_ubicacion.xml', 'rb') as xml:
            template = etree.parse(xml)
        with file_open('migal_ui/static/src/pos_ubicacion.js', 'r') as js:
            getters = set(re.findall(r'\bget\s+(\w+)\s*\(', js.read()))
        variables = set(template.xpath("//t[@t-inherit='point_of_sale.ProductCard']//*[@t-set]/@t-set"))
        self.assertTrue(variables)
        self.assertTrue(getters)
        self.assertFalse(variables & getters, 'Las variables OWL no pueden ocultar getters de solo lectura.')

    def test_enlace_tooltip_pos_serializado_en_javascript(self):
        from lxml import etree
        from odoo.tools import file_open

        with file_open('migal_ui/static/src/pos_ubicacion.xml', 'rb') as xml:
            template = etree.parse(xml)
        info = template.xpath("//attribute[@name='t-att-data-tooltip-info']/text()")[0]
        self.assertIn('detalleTarjetaMigal.tooltip', info)
        self.assertNotIn('JSON.stringify', info)
        with file_open('migal_ui/static/src/pos_ubicacion.js', 'r') as js:
            self.assertIn('tooltip: JSON.stringify(detalle)', js.read())
