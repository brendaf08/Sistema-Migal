from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models.agente_whatsapp import telefono_migal


@tagged("post_install", "-at_install")
class TestAgenteWhatsappDiario(TransactionCase):

    def test_normalizacion(self):
        self.assertEqual(telefono_migal("987 654 321"), "+51987654321")
        self.assertEqual(telefono_migal("51987654321"), "+51987654321")
        self.assertEqual(telefono_migal("0051 987-654-321"), "+51987654321")
        self.assertEqual(telefono_migal("+56 912345678"), "+56912345678")
        for invalido in ("", "123", "abc", "987654321hola", None, 987654321):
            self.assertFalse(telefono_migal(invalido))

    def test_envio_puntual_sin_modificar_contacto(self):
        self.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        user = new_test_user(self.env, login="test_migal_wa_diario", groups="sales_team.group_sale_salesman")
        partner = self.env["res.partner"].create({"name": "[PRUEBA] Cliente sin teléfono"})
        product = self.env["product.product"].create({
            "name": "[PRUEBA] Servicio", "type": "service", "list_price": 20,
        })
        order = self.env["sale.order"].with_user(user).create({
            "partner_id": partner.id,
            "user_id": user.id,
            "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 1})],
        })
        agente = self.env["migal.agente"].with_user(user)
        ctx = agente.widget_contexto("sale.order", order.id)
        self.assertTrue(ctx["migal_cotizacion_simple"])
        self.assertFalse(ctx["migal_telefono"])
        self.assertIn("qr", [a["id"] for a in ctx["acciones"]])
        invalido = agente.widget_ejecutar("procesar_cotizacion", "sale.order", order.id, {"telefono": "123"})
        self.assertFalse(invalido["ok"])
        res = agente.widget_ejecutar("procesar_cotizacion", "sale.order", order.id, {"telefono": "912345678"})
        self.assertTrue(res["ok"], res["final"])
        self.assertEqual(res["whatsapp"]["telefono"], "+51912345678")
        self.assertEqual(res["whatsapp"]["order_id"], order.id)
        self.assertEqual(res["final"], "Cotización lista para enviar.")
        self.assertFalse(partner.phone)
        self.assertFalse(self.env["migal.agente.whatsapp.envio"].search([("order_id", "=", order.id)]))
        registro = agente.widget_ejecutar("registrar_envio", "sale.order", order.id, {
            "telefono": res["whatsapp"]["telefono"], "mensaje": "Cotización adjunta",
        })
        self.assertTrue(registro["registrado"], registro["final"])
        envio = self.env["migal.agente.whatsapp.envio"].search([("order_id", "=", order.id)])
        self.assertEqual(envio.telefono, "+51912345678")
        self.assertEqual(envio.mensaje, "Cotización adjunta")
        self.assertFalse(partner.phone)
        self.assertEqual(order.state, "draft")
        partner.phone = "987654321"
        self.assertEqual(agente.widget_contexto("sale.order", order.id)["migal_telefono"], "+51987654321")
