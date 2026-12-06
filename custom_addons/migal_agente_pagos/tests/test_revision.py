"""Pruebas de la herramienta facturas_por_revisar (facturas observadas y compras recibidas sin factura)."""
from odoo.tests import tagged

from .comun import ComunPagos


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestFacturasPorRevisar(ComunPagos):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Un servicio permite fijar a mano la cantidad recibida, con o sin inventario instalado.
        cls.servicio = cls.env["product.product"].create({
            "name": "[PRUEBA] Flete revisión", "type": "service", "purchase_method": "receive"})

    def revisar(self, user=None, proveedor="[PRUEBA] Proveedor cruce"):
        return self.ejecutar("facturas_por_revisar", {"proveedor": proveedor} if proveedor else {}, user)

    def recibida(self, recibido=4, cantidad=10, precio=100.0):
        orden = self.orden(cantidad=cantidad, precio=precio, producto=self.servicio)
        orden.order_line.qty_received = recibido
        return orden

    def fila(self, res, documento):
        return next(f for f in res["datos"]["tabla"]["filas"] if f[0] == documento)

    def test_sin_pendientes(self):
        factura = self.factura(self.orden())
        with self.recepcion(10):
            res = self.revisar()
        self.assertEqual(res["estado"], "ok", res["mensaje"])
        self.assertNotIn(factura.name, res["datos"]["facturas"])
        self.assertEqual(res["datos"]["tabla"]["filas"], [])
        self.assertEqual(res["escalar_a"], [])

    def test_factura_con_diferencia(self):
        factura = self.factura(self.orden())
        with self.recepcion(8):
            res = self.revisar()
        self.assertEqual(res["estado"], "alerta")
        self.assertEqual(res["datos"]["facturas"], [factura.name])
        self.assertEqual(self.fila(res, factura.name)[2], "Recepción")
        self.assertIn("1,000.00", self.fila(res, factura.name)[3])
        self.assertEqual(res["escalar_a"], ["GER"])

    def test_factura_sin_orden(self):
        factura = self.factura()
        res = self.revisar()
        self.assertEqual(self.fila(res, factura.name)[2], "Sin orden de compra")

    def test_borrador_observado(self):
        factura = self.factura(self.orden(), precio=108.0, publicar=False)
        with self.recepcion(10):
            res = self.revisar()
        self.assertEqual(len(res["datos"]["facturas"]), 1)
        self.assertEqual(res["datos"]["tabla"]["filas"][0][2], "Precio, borrador")
        self.assertIn("1,080.00", res["datos"]["tabla"]["filas"][0][3])
        self.assertEqual(factura.state, "draft", "La herramienta no publica la factura")

    def test_pago_o_credito_sin_aplicar(self):
        factura = self.factura(self.orden())
        self.factura(tipo="in_refund", cantidad=1)
        with self.recepcion(10):
            res = self.revisar()
        self.assertEqual(self.fila(res, factura.name)[2], "Pagos sin aplicar")
        self.assertEqual(res["escalar_a"], [], "Un pago sin aplicar lo resuelve Finanzas")

    def test_factura_pagada_no_se_lista(self):
        factura = self.factura()
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=factura.ids).create({})._create_payments()
        self.assertIn(factura.payment_state, ("paid", "in_payment"))
        self.assertEqual(self.revisar()["datos"]["facturas"], [])

    def test_compra_recibida_sin_factura(self):
        orden = self.recibida(recibido=4)
        res = self.revisar()
        self.assertEqual(res["estado"], "alerta")
        self.assertEqual(res["datos"]["ordenes_sin_factura"], [orden.name])
        self.assertEqual(self.fila(res, orden.name)[2], "Recibido sin factura")
        self.assertIn("400.00", self.fila(res, orden.name)[3])

    def test_mercaderia_recibida_por_inventario(self):
        """Integración con la recepción real, solo si el inventario está instalado."""
        if "picking_ids" not in self.env["purchase.order"]._fields:
            self.skipTest("Requiere purchase_stock")
        orden = self.orden()
        orden.picking_ids.move_ids.quantity = 8
        orden.picking_ids.with_context(skip_backorder=True).button_validate()
        res = self.revisar()
        self.assertEqual(res["datos"]["ordenes_sin_factura"], [orden.name])
        self.assertIn("800.00", self.fila(res, orden.name)[3])

    def test_factura_parcial_deja_el_resto(self):
        orden = self.recibida(recibido=10)
        self.factura(orden, cantidad=6)
        res = self.revisar()
        self.assertEqual(res["datos"]["ordenes_sin_factura"], [orden.name])
        self.assertIn("400.00", self.fila(res, orden.name)[3])

    def test_factura_en_borrador_cuenta_como_registrada(self):
        orden = self.recibida(recibido=10)
        self.factura(orden, cantidad=10, publicar=False)
        self.assertEqual(self.revisar()["datos"]["ordenes_sin_factura"], [])

    def test_orden_sin_recepcion_no_se_lista(self):
        self.recibida(recibido=0)
        self.assertEqual(self.revisar()["datos"]["ordenes_sin_factura"], [])

    def test_filtro_por_proveedor(self):
        otro = self.env["res.partner"].create({"name": "[PRUEBA] Otro de revisión", "supplier_rank": 1})
        propia = self.factura()
        ajena = self.factura(proveedor=otro)
        self.assertEqual(self.revisar(proveedor="otro de revisión")["datos"]["facturas"], [ajena.name])
        todas = self.revisar(proveedor=None)["datos"]["facturas"]
        self.assertIn(propia.name, todas)
        self.assertIn(ajena.name, todas)

    def test_permiso_por_rol(self):
        self.recibida()
        self.assertEqual(self.revisar(user=self.sin_rol)["estado"], "sin_permiso")
        self.assertEqual(self.revisar(user=self.ger)["estado"], "alerta")
        self.assertEqual(self.revisar(user=self.fco)["estado"], "alerta")

    def test_frase_de_chat(self):
        for frase in ("facturas por revisar", "¿qué facturas debo revisar?", "facturas de proveedor por revisar",
                      "compras recibidas sin factura", "mercadería recibida sin factura"):
            _html, log = self.env["migal.agente"].with_user(self.fco).procesar_mensaje(frase, canal="prueba")
            self.assertIn("facturas_por_revisar", log.tools_invoked or "", frase)
            self.assertEqual(log.agente, "pagos", frase)
