"""Pruebas de la herramienta cruzar_factura (orden de compra, recepción, factura y pagos sin aplicar)."""
from odoo.tests import tagged

from .comun import ComunPagos


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestCruceFactura(ComunPagos):

    def cruzar(self, referencia, user=None, **args):
        return self.ejecutar("cruzar_factura", dict(args, factura=referencia), user)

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
