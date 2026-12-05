"""Pruebas de la herramienta cruzar_factura (orden de compra, recepción, factura y pagos sin aplicar)."""
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestCruceFactura(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.fco = new_test_user(cls.env, login="fco_cruce", groups="account.group_account_invoice")
        cls.ger = new_test_user(cls.env, login="ger_cruce",
                                groups="sales_team.group_sale_manager,account.group_account_manager")
        cls.sin_rol = new_test_user(cls.env, login="base_cruce", groups="base.group_user")
        cls.proveedor = cls.env["res.partner"].create({"name": "[PRUEBA] Proveedor cruce", "supplier_rank": 1})
        cls.producto = cls.env["product.product"].create({"name": "[PRUEBA] Producto cruce", "type": "consu"})
        cls.correlativo = 0

    def orden(self, cantidad=10, precio=100.0, proveedor=None):
        orden = self.env["purchase.order"].create({
            "partner_id": (proveedor or self.proveedor).id,
            "order_line": [Command.create({"product_id": self.producto.id, "product_qty": cantidad,
                                           "price_unit": precio, "tax_ids": []})]})
        orden.button_confirm()
        return orden

    def factura(self, orden=None, cantidad=10, precio=100.0, proveedor=None, referencia=None,
                tipo="in_invoice", publicar=True):
        type(self).correlativo += 1
        linea = {"product_id": self.producto.id, "quantity": cantidad, "price_unit": precio, "tax_ids": []}
        if orden:
            linea["purchase_line_id"] = orden.order_line[:1].id
        factura = self.env["account.move"].create({
            "move_type": tipo, "partner_id": (proveedor or self.proveedor).id, "invoice_date": self.hoy,
            "ref": referencia or "PRUEBA-CRUCE-%s" % self.correlativo,
            "invoice_line_ids": [Command.create(linea)]})
        if "l10n_latam_document_number" in factura._fields and factura.l10n_latam_use_documents:
            factura.l10n_latam_document_number = "F077-%08d" % self.correlativo
        if publicar:
            factura.action_post()
        return factura

    def recepcion(self, recibido, simulado=False, ok=True):
        """Sustituye la consulta a suministro para no depender de su implementación."""
        def consultar(agente, herramienta, args):
            return {"ok": ok, "estado": "ok" if ok else "sin_permiso", "simulado": simulado,
                    "datos": {"orden_compra": args["orden_compra"], "productos": [
                        {"producto": self.producto.display_name, "pedido": 10, "recibido": recibido,
                         "pendiente": max(10 - recibido, 0)}]}}
        return patch.object(self.env.registry["migal.agente.pagos"], "_consultar", autospec=True,
                            side_effect=consultar)

    def cruzar(self, referencia, user=None, **args):
        return self.env["migal.agente"].with_user(user or self.fco).ejecutar_herramienta(
            "cruzar_factura", dict(args, factura=referencia))

    def control(self, res, nombre):
        return next(c for c in res["controles"] if c["control"] == nombre)

    def test_factura_que_cuadra(self):
        factura = self.factura(self.orden())
        with self.recepcion(10):
            res = self.cruzar(factura.ref)
        self.assertEqual(res["estado"], "ok", res["mensaje"])
        self.assertEqual(res["datos"]["diferencias"], [])
        self.assertEqual(res["datos"]["factura"], factura.name)
        self.assertEqual(res["datos"]["saldo"], 1000.0)
        self.assertEqual(res["datos"]["tabla"]["filas"][0][1:5], ["10", "10", "10", "10"])

    def test_facturado_mas_que_recibido(self):
        factura = self.factura(self.orden())
        with self.recepcion(8):
            res = self.cruzar(factura.ref)
        self.assertEqual(res["estado"], "alerta")
        self.assertFalse(self.control(res, "Recepción")["ok"])
        self.assertTrue(self.control(res, "Precio")["ok"])

    def test_precio_distinto_al_pedido(self):
        factura = self.factura(self.orden(), precio=108.0)
        with self.recepcion(10):
            res = self.cruzar(factura.ref)
        self.assertEqual(res["estado"], "alerta")
        self.assertFalse(self.control(res, "Precio")["ok"])
        self.assertTrue(self.control(res, "Recepción")["ok"])

    def test_facturado_acumulado_de_la_orden(self):
        orden = self.orden()
        self.factura(orden, cantidad=6)
        segunda = self.factura(orden, cantidad=6)
        with self.recepcion(10):
            res = self.cruzar(segunda.ref)
        self.assertEqual(res["estado"], "alerta", "Dos facturas de 6 superan las 10 unidades recibidas")
        self.assertEqual(res["datos"]["tabla"]["filas"][0][3], "12")

    def test_borrador_se_cruza_antes_de_publicar(self):
        factura = self.factura(self.orden(), publicar=False)
        with self.recepcion(8):
            res = self.cruzar(factura.ref)
        self.assertEqual(res["estado"], "alerta")
        self.assertTrue(any("borrador" in aviso for aviso in res["avisos"]))

    def test_recepcion_simulada_no_se_usa(self):
        factura = self.factura(self.orden())
        with self.recepcion(10, simulado=True):
            res = self.cruzar(factura.ref)
        self.assertEqual(res["estado"], "alerta")
        self.assertFalse(self.control(res, "Recepción")["ok"])
        self.assertEqual(res["datos"]["tabla"]["filas"][0][2], "Sin verificar")

    def test_linea_sin_orden_de_compra(self):
        factura = self.factura()
        res = self.cruzar(factura.ref)
        self.assertEqual(res["estado"], "alerta")
        self.assertFalse(self.control(res, "Orden de compra")["ok"])

    def test_pago_o_credito_sin_aplicar(self):
        factura = self.factura(self.orden())
        self.factura(tipo="in_refund", cantidad=1)
        with self.recepcion(10):
            res = self.cruzar(factura.ref)
        self.assertEqual(res["estado"], "alerta")
        self.assertEqual(res["datos"]["pagos_sin_aplicar"], 100.0)
        self.assertFalse(self.control(res, "Pagos sin aplicar")["ok"])

    def test_referencia_inexistente(self):
        res = self.cruzar("PRUEBA-NO-EXISTE")
        self.assertFalse(res["ok"])
        self.assertEqual(res["estado"], "error")

    def test_referencia_repetida_pide_proveedor(self):
        otro = self.env["res.partner"].create({"name": "[PRUEBA] Segundo proveedor", "supplier_rank": 1})
        primera = self.factura(referencia="PRUEBA-REPETIDA")
        self.factura(proveedor=otro, referencia="PRUEBA-REPETIDA")
        res = self.cruzar("PRUEBA-REPETIDA")
        self.assertEqual(res["estado"], "ambiguo")
        res = self.cruzar("PRUEBA-REPETIDA", proveedor="proveedor cruce")
        self.assertEqual(res["datos"]["factura"], primera.name)

    def test_permiso_por_rol(self):
        factura = self.factura(self.orden())
        self.assertEqual(self.cruzar(factura.ref, user=self.sin_rol)["estado"], "sin_permiso")
        with self.recepcion(10):
            self.assertEqual(self.cruzar(factura.ref, user=self.ger)["estado"], "ok")

    def test_frase_de_chat(self):
        factura = self.factura(self.orden())
        for frase in ("revisar factura %s", "cruce de la factura %s"):
            with self.recepcion(10):
                _html, log = self.env["migal.agente"].with_user(self.fco).procesar_mensaje(
                    frase % factura.ref, canal="prueba")
            self.assertIn("cruzar_factura", log.tools_invoked or "", frase)
            self.assertEqual(log.agente, "pagos")

    def test_cruce_con_recepcion_real(self):
        """Integración con la consulta de suministro, solo si está disponible."""
        if "migal.agente.suministro" not in self.env or "picking_ids" not in self.env["purchase.order"]._fields:
            self.skipTest("Requiere migal_agente_suministro y purchase_stock")
        orden = self.orden()
        movimiento = orden.picking_ids.move_ids
        movimiento.quantity = 8
        orden.picking_ids.with_context(skip_backorder=True).button_validate()
        factura = self.factura(orden)
        res = self.cruzar(factura.ref)
        self.assertEqual(res["estado"], "alerta", res["mensaje"])
        self.assertEqual(res["datos"]["tabla"]["filas"][0][2], "8")
