"""Prueba del puente que permite ejecutar los botones del asistente de este agente."""
from odoo.tests import tagged

from .comun import ComunPagos


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestPuenteBotones(ComunPagos):

    def test_boton_del_proveedor_se_ejecuta(self):
        res = self.env["migal.agente"].with_user(self.fco).widget_ejecutar(
            "pagos.facturas_por_vencer", "res.partner", self.proveedor.id)
        self.assertTrue(res["ok"], res["final"])
