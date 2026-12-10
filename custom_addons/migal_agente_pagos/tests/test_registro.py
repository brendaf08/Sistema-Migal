"""Pruebas de preparar_factura_compra: registro en borrador de un comprobante sin XML."""
from odoo import Command
from odoo.tests import new_test_user, tagged

from .comun import ComunPagos

NUMERO = "F001-00000501"


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestRegistroPagos(ComunPagos):

    def recibir(self, orden, cantidad):
        picking = orden.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
        picking.move_ids.quantity = cantidad
        picking.with_context(skip_backorder=True).button_validate()

    def preparar(self, orden, numero=NUMERO, user=None, **args):
        return self.ejecutar("preparar_factura_compra", dict(args, orden_compra=orden.name, numero=numero), user)

    def facturas(self, orden):
        return orden.invoice_ids.filtered(lambda f: f.state != "cancel")

    def test_prepara_un_borrador_con_lo_recibido(self):
        orden = self.orden()
        self.recibir(orden, 8)
        res = self.preparar(orden, fecha=str(self.hoy))
        self.assertTrue(res["ok"], res["mensaje"])
        factura = self.facturas(orden)
        self.assertEqual(factura.state, "draft")
        self.assertEqual(factura.ref, NUMERO)
        self.assertEqual(factura.invoice_date, self.hoy)
        self.assertEqual(factura.invoice_line_ids.quantity, 8)
        self.assertEqual(factura.invoice_line_ids.price_unit, 100.0)
        self.assertEqual((res["res_model"], res["res_id"]), ("account.move", factura.id))
        if factura.l10n_latam_use_documents:
            self.assertEqual(factura.l10n_latam_document_number, NUMERO)
            factura.action_post()
            self.assertEqual(factura.state, "posted")

    def test_solo_incluye_lo_que_falta_facturar(self):
        orden = self.orden()
        self.recibir(orden, 10)
        self.factura(orden, cantidad=4)
        self.assertTrue(self.preparar(orden)["ok"])
        borrador = self.facturas(orden).filtered(lambda f: f.state == "draft")
        self.assertEqual(borrador.invoice_line_ids.quantity, 6)

    def test_sin_recepcion_no_prepara_nada(self):
        orden = self.orden()
        res = self.preparar(orden)
        self.assertFalse(res["ok"])
        self.assertFalse(self.facturas(orden))

    def test_no_prepara_dos_veces(self):
        orden = self.orden()
        self.recibir(orden, 10)
        self.assertTrue(self.preparar(orden)["ok"])
        self.assertFalse(self.preparar(orden, numero="F001-00000502")["ok"])
        self.assertEqual(len(self.facturas(orden)), 1)

    def test_numero_ya_registrado_para_el_proveedor(self):
        self.factura(referencia=NUMERO)
        orden = self.orden()
        self.recibir(orden, 10)
        res = self.preparar(orden)
        self.assertFalse(res["ok"])
        self.assertIn("ya figura", res["mensaje"])
        self.assertFalse(self.facturas(orden))

    def test_servicio_se_factura_por_lo_pedido(self):
        servicio = self.env["product.product"].create({"name": "[PRUEBA] Flete", "type": "service"})
        orden = self.env["purchase.order"].create({
            "partner_id": self.proveedor.id,
            "order_line": [Command.create({"product_id": servicio.id, "product_qty": 1, "price_unit": 50.0,
                                           "tax_ids": []})]})
        orden.button_confirm()
        self.assertTrue(self.preparar(orden)["ok"])
        self.assertEqual(self.facturas(orden).amount_total, 50.0)

    def test_orden_inexistente_o_sin_confirmar(self):
        borrador = self.env["purchase.order"].create({"partner_id": self.proveedor.id})
        self.assertFalse(self.preparar(borrador)["ok"])
        res = self.ejecutar("preparar_factura_compra", {"orden_compra": "P99999999", "numero": NUMERO})
        self.assertFalse(res["ok"])

    def test_numero_con_formato_invalido(self):
        orden = self.orden()
        self.assertEqual(self.preparar(orden, numero="123")["estado"], "entrada_invalida")

    def test_permiso_por_rol(self):
        orden = self.orden()
        self.recibir(orden, 10)
        gerente = new_test_user(self.env, login="ger_registro", groups="sales_team.group_sale_manager")
        for usuario in (gerente, self.sin_rol):
            self.assertEqual(self.preparar(orden, user=usuario)["estado"], "sin_permiso")
        self.assertFalse(self.facturas(orden))

    def test_frase_de_chat(self):
        orden = self.orden()
        self.recibir(orden, 10)
        html, log = self.env["migal.agente"].with_user(self.fco).procesar_mensaje(
            "preparar la factura %s de la orden %s" % (NUMERO, orden.name), canal="prueba")
        self.assertIn("preparar_factura_compra", log.tools_invoked or "", str(html))
        self.assertEqual(self.facturas(orden).ref, NUMERO)
