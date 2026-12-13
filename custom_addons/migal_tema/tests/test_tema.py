from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestTema(TransactionCase):

    def _compilar(self, nombre):
        bundle = self.env['ir.qweb']._get_asset_bundle(nombre, css=True, js=False)
        adjunto = bundle.css()
        self.assertFalse(bundle.css_errors, f'Errores de estilos en {nombre}: {bundle.css_errors}')
        return adjunto.raw.decode()

    def test_estilos_del_sistema_compilan(self):
        css = self._compilar('web.assets_backend')
        self.assertIn('o_mt_inicio', css)
        self.assertIn('ibm-plex-sans-400-latin.woff2', css)

    def test_estilos_de_acceso_compilan(self):
        css = self._compilar('web.assets_frontend')
        self.assertIn('ibm-plex-sans-400-latin.woff2', css)
