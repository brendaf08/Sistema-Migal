"""Pruebas del control «Total del comprobante»."""
from odoo.tests import tagged

from .comun import ComunPagos

CONTROL = "Total del comprobante"


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestTotalComprobante(ComunPagos):

    def factura_con_total(self, total, con_orden=True):
        factura = self.factura(self.orden() if con_orden else None)
        factura.migal_total_comprobante = total
        return factura

    def cruzar(self, factura):
        with self.recepcion(10):
            return self.ejecutar("cruzar_factura", {"factura": factura.name})

    def programa(self):
        with self.recepcion(10):
            return self.ejecutar("proponer_programa_pagos", {"proveedor": self.proveedor.name})["datos"]

    def control(self, res):
        return [c for c in res["controles"] if c["control"] == CONTROL]

    def test_total_coincidente_entra_al_programa(self):
        factura = self.factura_con_total(1000.0)
        res = self.cruzar(factura)
        self.assertTrue(self.control(res)[0]["ok"])
        self.assertEqual(res["estado"], "ok", res["mensaje"])
        self.assertIn(factura.name, self.programa()["programa"])

    def test_diferencia_de_redondeo_se_admite(self):
        res = self.cruzar(self.factura_con_total(1000.04))
        self.assertTrue(self.control(res)[0]["ok"])

    def test_total_distinto_observa_la_factura_y_la_excluye(self):
        factura = self.factura_con_total(1180.0)
        res = self.cruzar(factura)
        self.assertFalse(self.control(res)[0]["ok"])
        self.assertEqual(res["estado"], "alerta")
        self.assertIn("GER", res["escalar_a"])
        self.assertIn("1,180.00", " ".join(res["datos"]["diferencias"]))
        self.assertIn(factura.name, self.programa()["excluidas"])

    def test_total_distinto_sin_orden_no_figura_como_gasto(self):
        factura = self.factura_con_total(1180.0, con_orden=False)
        datos = self.programa()
        self.assertIn(factura.name, datos["excluidas"])
        self.assertNotIn(factura.name, datos["sin_orden"])

    def test_pendientes_nombran_el_motivo(self):
        factura = self.factura_con_total(1180.0)
        with self.recepcion(10):
            res = self.ejecutar("facturas_por_revisar", {"proveedor": self.proveedor.name})
        filas = [f for f in res["datos"]["tabla"]["filas"] if f[0] == factura.name]
        self.assertIn(CONTROL, filas[0][2])

    def test_sin_total_no_agrega_el_control(self):
        self.assertFalse(self.control(self.cruzar(self.factura(self.orden()))))

    def test_campo_visible_en_la_factura_de_proveedor(self):
        vista = self.env["account.move"].with_user(self.fco).get_view(
            self.env.ref("account.view_move_form").id, "form")
        self.assertIn("migal_total_comprobante", vista["arch"])
