"""Pruebas de el evento EV-027 (recepción validada)."""
from odoo.tests import new_test_user, tagged

from .comun import ComunPagos

MARCA = "Cuentas por pagar:"


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestEscuchasPagos(ComunPagos):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.compras = new_test_user(cls.env, login="cmp_escucha",
                                    groups="stock.group_stock_user,purchase.group_purchase_user")
        cls.almacen = new_test_user(cls.env, login="alm_escucha", groups="stock.group_stock_user")

    def notas(self, registro):
        return [str(m.body) for m in registro.message_ids if MARCA in str(m.body)]

    def recibir(self, orden, cantidad, user=None):
        picking = orden.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
        if user:
            picking = picking.with_user(user)
        picking.move_ids.quantity = cantidad
        picking.with_context(skip_backorder=True).button_validate()

    def emitir_recepcion(self, orden, user=None):
        return self.env["migal.agente"].with_user(user or self.compras).emitir(
            "EV-027", {"recepcion": "WH/IN/PRUEBA", "orden_compra": orden.name}, desde="suministro")

    def test_recepcion_real_deja_el_resultado_en_la_factura(self):
        if "migal.agente.suministro" not in self.env:
            self.skipTest("El agente de suministro no está instalado.")
        orden = self.orden()
        factura = self.factura(orden, publicar=False)
        self.recibir(orden, 10, user=self.compras)
        notas = self.notas(factura)
        self.assertEqual(len(notas), 1, notas)
        self.assertIn("Sin diferencias", notas[0])
        self.assertEqual(factura.state, "draft", "La escucha no publica ni modifica la factura")

    def test_recepcion_incompleta_lista_las_diferencias(self):
        orden = self.orden()
        factura = self.factura(orden)
        with self.recepcion(8):
            entregados = self.emitir_recepcion(orden)
        self.assertIn("pagos", entregados)
        nota = self.notas(factura)[0]
        self.assertIn("Revisar antes de pagar", nota)
        self.assertIn("recibido 8", nota)

    def test_sin_acceso_a_facturas_no_anota_ni_falla(self):
        orden = self.orden()
        factura = self.factura(orden)
        with self.recepcion(10):
            entregados = self.emitir_recepcion(orden, user=self.almacen)
        self.assertIn("pagos", entregados)
        self.assertEqual(self.notas(factura), [])

    def test_no_anota_facturas_pagadas_ni_anuladas(self):
        orden = self.orden()
        anulada = self.factura(orden, publicar=False)
        anulada.button_cancel()
        pagada = self.factura(orden)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=pagada.ids).create({})._create_payments()
        self.assertIn(pagada.payment_state, ("paid", "in_payment"))
        with self.recepcion(10):
            self.emitir_recepcion(orden)
        self.assertEqual(self.notas(pagada), [])
        self.assertEqual(self.notas(anulada), [])

    def test_orden_desconocida_no_falla(self):
        entregados = self.env["migal.agente"].with_user(self.compras).emitir(
            "EV-027", {"recepcion": "WH/IN/PRUEBA", "orden_compra": "P99999999"}, desde="suministro")
        self.assertIn("pagos", entregados)
