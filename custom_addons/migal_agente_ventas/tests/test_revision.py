from odoo.tests import TransactionCase, tagged

from ..models.revision import resumir_revision


@tagged('post_install', '-at_install')
class TestResumenRevision(TransactionCase):
    def resumen(self, **cambios):
        datos = dict(
            referencia='S00001', version_vigente=True, abierta=True,
            vigencia='2026-12-28', hoy='2026-12-18', total='S/ 24.00',
            lineas=[dict(producto_id=1, producto='[PRUEBA] Tubo', cantidad=2, precio=12)],
            cobertura=dict(ok=True, estado='cubierta', datos={
                'fecha_requerida': '2026-12-20', 'almacen': '[PRUEBA] Tienda',
                'lineas': [dict(producto='[PRUEBA] Tubo', estado='stock')]}),
            credito=dict(ok=True, estado='ok', datos={
                'deuda_total': 10, 'deuda_vencida': 0, 'limite_credito': 100}),
        )
        datos.update(cambios)
        return resumir_revision(**datos)

    def test_resumen_sin_alertas(self):
        pasos, estado = self.resumen()
        self.assertEqual(estado, 'ok')
        self.assertEqual(len(pasos), 4)
        self.assertIn('28/12/2026', pasos[0]['detalle'])
        self.assertIn('S/ 24.00', pasos[0]['detalle'])
        self.assertIn('1 con stock', pasos[2]['detalle'])
        self.assertIn('Deuda total S/ 10.00', pasos[3]['detalle'])
        self.assertNotIn('producto_id', str(pasos))

    def test_faltante_y_credito_alerta(self):
        pasos, estado = self.resumen(
            cobertura=dict(ok=True, estado='faltantes', datos={
                'fecha_requerida': '2026-12-20', 'lineas': [dict(
                    producto='[PRUEBA] Tubo', estado='faltante', faltante=3, uom='unidades',
                    fecha_posible='2026-12-25')]}),
            credito=dict(ok=True, estado='alerta', datos={
                'deuda_total': 120, 'deuda_vencida': 30, 'dias_max_vencido': 40,
                'limite_credito': 100, 'excede_limite': True}))
        self.assertEqual(estado, 'alerta')
        self.assertEqual([p['tipo'] for p in pasos[2:]], ['aviso', 'aviso'])
        self.assertIn('faltan 3 unidades', pasos[2]['detalle'])
        self.assertIn('25/12/2026', pasos[2]['detalle'])
        self.assertIn('Límite excedido', pasos[3]['detalle'])
        self.assertIn('40 día(s)', pasos[3]['detalle'])

    def test_reposicion_prevista_es_condicional(self):
        pasos, estado = self.resumen(cobertura=dict(ok=True, estado='cubierta_condicionada', datos={
            'fecha_atencion': '2026-12-22', 'lineas': [dict(
                producto='[PRUEBA] Tubo', estado='reposicion', fecha_posible='2026-12-22')]}))
        self.assertEqual(estado, 'alerta')
        self.assertIn('22/12/2026', pasos[2]['detalle'])
        self.assertIn('sujetos a confirmación', pasos[2]['detalle'])

    def test_respuestas_simuladas_o_sin_permiso(self):
        pasos, estado = self.resumen(cobertura=dict(ok=True, simulado=True, datos={}),
                                      credito=dict(ok=False, estado='sin_permiso'))
        self.assertEqual(estado, 'alerta')
        self.assertIn('sin verificar', pasos[2]['titulo'])
        self.assertIn('sin verificar', pasos[3]['titulo'])

    def test_vigencia_y_productos_repetidos(self):
        pasos, estado = self.resumen(vigencia='2026-12-10', lineas=[
            dict(producto_id=1, producto='[PRUEBA] Tubo', cantidad=0, precio=12),
            dict(producto_id=1, producto='[PRUEBA] Tubo', cantidad=2, precio=0)])
        self.assertEqual(estado, 'alerta')
        self.assertIn('Venció', pasos[0]['detalle'])
        for texto in ('Revisar cantidades', 'Revisar precios', 'varias líneas'):
            self.assertIn(texto, pasos[1]['detalle'])

    def test_sin_fecha_o_sin_cobertura_evaluable(self):
        pasos, estado = self.resumen(vigencia=False, cobertura=dict(ok=True, estado='sin_lineas', datos={}))
        self.assertEqual(estado, 'alerta')
        self.assertIn('Sin fecha', pasos[0]['detalle'])
        self.assertIn('Sin cobertura evaluable', pasos[2]['detalle'])
