"""Pruebas de los botones del asistente flotante en la factura, la orden de compra y el proveedor."""
from odoo.tests import new_test_user, tagged

from .comun import ComunPagos


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestBotonesPagos(ComunPagos):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.comprador = new_test_user(cls.env, login="cmp_botones", groups="purchase.group_purchase_user")

    def botones(self, registro, user=None):
        """{id: acción} de los botones de este agente para el registro."""
        ctx = self.env["migal.agente"].with_user(user or self.fco).widget_contexto(registro._name, registro.id)
        return {a["id"].split(".", 1)[1]: a for a in ctx["acciones"] if a["id"].startswith("pagos.")}

    def pulsar(self, accion, registro, user=None):
        return self.env["migal.agente"].with_user(user or self.fco).widget_ejecutar(
            "pagos.%s" % accion, registro._name, registro.id)

    def test_boton_en_la_factura_de_proveedor(self):
        factura = self.factura(self.orden())
        botones = self.botones(factura)
        self.assertEqual(list(botones), ["cruzar_factura"])
        self.assertFalse(botones["cruzar_factura"].get("bloqueada"))

    def test_sin_boton_en_otros_documentos(self):
        credito = self.factura(tipo="in_refund")
        self.assertEqual(self.botones(credito), {})
        anulada = self.factura(publicar=False)
        anulada.button_cancel()
        self.assertEqual(self.botones(anulada), {})

    def test_pulsar_en_la_factura_muestra_los_controles(self):
        factura = self.factura(self.orden())
        with self.recepcion(8):
            res = self.pulsar("cruzar_factura", factura)
        self.assertTrue(res["ok"], res["final"])
        pasos = {p["titulo"]: p["tipo"] for p in res["pasos"]}
        self.assertEqual(pasos["Recepción"], "error")
        self.assertEqual(pasos["Precio"], "ok")
        self.assertEqual(res["pasos"][-1]["tipo"], "aviso", "Una alerta no se presenta como correcta")

    def test_factura_en_borrador(self):
        factura = self.factura(self.orden(), publicar=False)
        with self.recepcion(10):
            res = self.pulsar("cruzar_factura", factura)
        self.assertTrue(res["ok"], res["final"])
        self.assertEqual(res["pasos"][-1]["tipo"], "ok")

    def test_botones_en_la_orden_de_compra(self):
        orden = self.orden()
        self.assertEqual(list(self.botones(orden)), ["facturas_por_revisar"])
        self.factura(orden)
        self.assertEqual(list(self.botones(orden)), ["cruzar_factura", "facturas_por_revisar"])

    def test_orden_con_varias_facturas_no_elige_una(self):
        orden = self.orden()
        self.factura(orden, cantidad=5)
        self.factura(orden, cantidad=5)
        self.assertEqual(list(self.botones(orden)), ["facturas_por_revisar"])

    def test_sin_botones_en_una_orden_sin_confirmar(self):
        orden = self.env["purchase.order"].create({"partner_id": self.proveedor.id})
        self.assertEqual(self.botones(orden), {})

    def test_pulsar_en_la_orden_lista_los_pendientes(self):
        orden = self.orden()
        factura = self.factura(orden)
        with self.recepcion(8):
            res = self.pulsar("facturas_por_revisar", orden)
        paso = next(p for p in res["pasos"] if p["titulo"] == factura.name)
        self.assertIn("Motivo: Recepción", paso["detalle"])
        self.assertEqual(paso["tipo"], "aviso")

    def test_boton_del_proveedor_lista_los_documentos(self):
        factura = self.factura()
        factura.invoice_date_due = self.hoy
        res = self.pulsar("facturas_por_vencer", self.proveedor)
        self.assertTrue(res["ok"], res["final"])
        self.assertIn(factura.name, [p["titulo"] for p in res["pasos"]])

    def test_lista_larga_se_resume(self):
        filas = [["DOC-%s" % i, "[PRUEBA] Proveedor", 10.0] for i in range(11)]
        res = self.env["migal.agente.pagos"]._widget_desde_resultado(
            self.env["migal.agente.pagos"]._resultado(True, "ok", "Título", "Mensaje", datos={
                "tabla": {"columnas": ["Documento", "Proveedor", "Saldo"], "filas": filas}}))
        titulos = [p["titulo"] for p in res["pasos"]]
        self.assertEqual(titulos[:2], ["DOC-0", "DOC-1"])
        self.assertNotIn("DOC-8", titulos)
        self.assertIn("3 documentos más", titulos)

    def test_sin_rol_los_botones_quedan_bloqueados(self):
        orden = self.orden()
        factura = self.factura(orden)
        botones = self.botones(orden, user=self.comprador)
        self.assertTrue(botones)
        self.assertTrue(all(b["bloqueada"] for b in botones.values()))
        res = self.pulsar("facturas_por_revisar", orden, user=self.comprador)
        self.assertFalse(res["ok"])
        self.assertNotIn(factura.name, str(res["pasos"]))
