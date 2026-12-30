from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestEstilosMigal(HttpCase):
    def test_compilacion_y_lectura(self):
        """El servidor debe producir CSS real, no la hoja de error de LibSass."""
        for bundle in ('web.assets_backend', 'point_of_sale._assets_pos'):
            with self.subTest(bundle=bundle):
                response = self.url_open(f'/web/assets/debug/{bundle}.css', timeout=120)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn('## CSS error message ##', response.text)
                self.assertNotIn('css_error_message {', response.text)
                self.assertIn('migal_ui/static/src/lectura.scss', response.text)
                self.assertIn('font-size: 18px !important', response.text)
                if bundle == 'web.assets_backend':
                    self.assertIn('migal_ui/static/src/usabilidad_operativa.scss', response.text)
                    self.assertIn('o_migal_venta_cabecera', response.text)
                    self.assertIn('font-size: 24px !important', response.text)
