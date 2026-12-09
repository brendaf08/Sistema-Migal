"""Pruebas de los eventos que escucha el agente: EV-027 (recepción validada) y EV-058 (inconsistencia contable)."""
from odoo import Command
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

    def emitir_inconsistencia(self, documento, user=None, tipo="[PRUEBA] Importe sin asiento"):
        return self.env["migal.agente"].with_user(user or self.fco).emitir(
            "EV-058", {"tipo": tipo, "documento": documento,
                       "detalle": "[PRUEBA] Revisar el importe."}, desde="contabilidad")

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

    def test_inconsistencia_se_anota_en_la_factura(self):
        factura = self.factura()
        self.assertIn("pagos", self.emitir_inconsistencia(factura.name))
        notas = self.notas(factura)
        self.assertEqual(len(notas), 1, notas)
        self.assertIn("Importe sin asiento", notas[0])
        self.assertIn("Revisar el importe", notas[0])

    def test_codigo_de_contabilidad_se_anota_con_su_nombre(self):
        factura = self.factura()
        self.emitir_inconsistencia(factura.name, tipo="factura_sin_recepcion")
        nota = self.notas(factura)[0]
        self.assertIn("Factura de proveedor sin recepción", nota)
        self.assertNotIn("factura_sin_recepcion", nota)

    def test_inconsistencia_se_anota_en_el_pago_al_proveedor(self):
        factura = self.factura()
        pago = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=factura.ids).create({})._create_payments()
        self.emitir_inconsistencia(pago.name)
        self.assertEqual(len(self.notas(pago)), 1)

    def test_inconsistencia_de_otro_documento_se_ignora(self):
        cliente = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": self.proveedor.id, "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({"product_id": self.producto.id, "price_unit": 5, "tax_ids": []})]})
        cliente.action_post()
        self.assertIn("pagos", self.emitir_inconsistencia(cliente.name))
        self.assertEqual(self.notas(cliente), [])

    def test_inconsistencia_ambigua_no_se_anota(self):
        otro = self.env["res.partner"].create({"name": "[PRUEBA] Otro proveedor", "supplier_rank": 1})
        una = self.factura(referencia="PRUEBA-REPETIDA")
        dos = self.factura(referencia="PRUEBA-REPETIDA", proveedor=otro)
        self.emitir_inconsistencia("PRUEBA-REPETIDA")
        self.assertEqual(self.notas(una) + self.notas(dos), [])
