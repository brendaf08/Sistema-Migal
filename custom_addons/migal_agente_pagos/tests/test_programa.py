"""Pruebas de la herramienta proponer_programa_pagos (orden sugerido de pago, sin ejecutar nada)."""
from datetime import timedelta

from odoo.tests import tagged

from .comun import ComunPagos


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestProgramaPagos(ComunPagos):

    def proponer(self, user=None, proveedor="[PRUEBA] Proveedor cruce", **args):
        return self.ejecutar("proponer_programa_pagos", dict(args, proveedor=proveedor), user)

    def con_orden(self, vence=30):
        """Factura publicada, vinculada a una orden, que vence en los días indicados."""
        return self.publicar_con_vencimiento(self.factura(self.orden(), publicar=False), vence)

    def publicar_con_vencimiento(self, factura, vence):
        fecha = self.hoy + timedelta(days=min(vence, 0))
        factura.write({"invoice_date": fecha, "invoice_date_due": self.hoy + timedelta(days=vence)})
        factura.action_post()
        return factura

    def gasto(self, vence=30):
        return self.publicar_con_vencimiento(self.factura(publicar=False), vence)

    def test_ordena_por_vencimiento(self):
        lejana, vencida, cercana = self.con_orden(vence=30), self.con_orden(vence=-5), self.con_orden(vence=3)
        with self.recepcion(10):
            res = self.proponer()
        self.assertEqual(res["estado"], "ok", res["mensaje"])
        self.assertEqual(res["datos"]["programa"], [vencida.name, cercana.name, lejana.name])
        self.assertEqual([f[0] for f in res["datos"]["tabla"]["filas"]], ["1", "2", "3"])
        self.assertIn("vencida", res["datos"]["tabla"]["filas"][0][3])
        self.assertEqual(res["datos"]["total_programado"], 3000.0)
        self.assertEqual(res["datos"]["vencido"], 1000.0)

    def test_factura_observada_queda_fuera(self):
        factura = self.con_orden()
        with self.recepcion(8):
            res = self.proponer()
        self.assertEqual(res["estado"], "alerta")
        self.assertEqual(res["datos"]["programa"], [])
        self.assertEqual(res["datos"]["excluidas"], [factura.name])
        self.assertEqual(res["datos"]["tabla"]["filas"], [])
        self.assertEqual(res["datos"]["total_programado"], 0.0)

    def test_gasto_sin_orden_va_aparte(self):
        gasto = self.gasto(vence=-2)
        compra = self.con_orden(vence=10)
        with self.recepcion(10):
            res = self.proponer()
        self.assertEqual(res["datos"]["programa"], [compra.name])
        self.assertEqual(res["datos"]["sin_orden"], [gasto.name])
        self.assertEqual(res["datos"]["excluidas"], [])
        self.assertEqual([f[0] for f in res["datos"]["tabla"]["filas"]], ["1", "Sin orden"])
        self.assertEqual(res["datos"]["total_sin_orden"], 1000.0)
        self.assertEqual(res["datos"]["total_programado"], 1000.0)

    def test_gasto_con_credito_sin_aplicar_queda_fuera(self):
        gasto = self.gasto()
        self.factura(tipo="in_refund", cantidad=1)
        res = self.proponer()
        self.assertEqual(res["datos"]["sin_orden"], [])
        self.assertEqual(res["datos"]["excluidas"], [gasto.name])

    def test_borrador_no_se_programa(self):
        self.factura(self.orden(), publicar=False)
        res = self.proponer()
        self.assertEqual(res["datos"]["programa"], [])
        self.assertEqual(res["datos"]["excluidas"], [])
        self.assertTrue(any("borrador" in aviso for aviso in res["avisos"]))

    def test_ventana_de_dias(self):
        cercana, _lejana = self.con_orden(vence=5), self.con_orden(vence=40)
        vencida = self.con_orden(vence=-20)
        with self.recepcion(10):
            res = self.proponer(dias=7)
        self.assertEqual(res["datos"]["programa"], [vencida.name, cercana.name])

    def test_no_registra_pagos(self):
        factura = self.con_orden()
        pagos = self.env["account.payment"].search_count([])
        with self.recepcion(10):
            self.proponer()
        self.assertEqual(self.env["account.payment"].search_count([]), pagos)
        self.assertEqual(factura.payment_state, "not_paid")

    def test_factura_pagada_no_se_programa(self):
        factura = self.gasto()
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=factura.ids).create({})._create_payments()
        res = self.proponer()
        self.assertEqual(res["estado"], "ok", res["mensaje"])
        self.assertEqual(res["datos"]["tabla"]["filas"], [])

    def test_permiso_por_rol(self):
        self.gasto()
        self.assertEqual(self.proponer(user=self.sin_rol)["estado"], "sin_permiso")
        self.assertEqual(self.proponer(user=self.ger)["estado"], "alerta")

    def test_frase_de_chat(self):
        for frase in ("programa de pagos", "proponer el programa de pagos", "¿qué facturas pagamos primero?",
                      "¿qué debemos pagar primero?", "programa de pagos para 15 días"):
            _html, log = self.env["migal.agente"].with_user(self.fco).procesar_mensaje(frase, canal="prueba")
            self.assertIn("proponer_programa_pagos", log.tools_invoked or "", frase)
            self.assertEqual(log.agente, "pagos", frase)
        pagos = self.env["migal.agente.pagos"]
        self.assertEqual(pagos._reconocer("programa de pagos para 15 dias"), ("proponer_programa_pagos", {"dias": 15}))
        self.assertIsNone(pagos._reconocer("historial de pagos de juan perez"))
