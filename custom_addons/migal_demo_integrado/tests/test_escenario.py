from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_demo_integrado")
class TestEscenarioIntegrado(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.env.user.write({"group_ids": [Command.link(
            cls.env.ref("migal_demo_integrado.group_migal_demo_preparador").id,
        )]})
        cls.almacen = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], order="sequence, id", limit=1,
        )
        cls.vendedor = new_test_user(
            cls.env, login="ven_escenario_integrado",
            groups="sales_team.group_sale_salesman,sale_order_request.group_sale_order_request_salesperson",
        )

    def _preparar(self):
        asistente = self.env["migal.demo.integrado.escenario"].create({
            "company_id": self.env.company.id,
            "warehouse_id": self.almacen.id,
            "vendedor_id": self.vendedor.id,
        })
        accion = asistente.action_cargar_escenario()
        return self.env["sale.order"].browse(accion["res_id"])

    def test_carga_cotizacion_contactos_tarifas_y_stock_repetible(self):
        orden = self._preparar()

        self.assertEqual(orden.state, "draft")
        self.assertTrue(orden.name)
        self.assertEqual(orden.user_id, self.vendedor)
        self.assertTrue(orden.sale_request_subject)
        self.assertTrue(orden.sale_request_applicable)
        valores_wizard_compra = self.env["migal.suministro.borrador.compra"].with_context(
            default_cotizacion_id=orden.id,
        ).default_get(["cotizacion_id", "fecha_requerida"])
        self.assertEqual(
            valores_wizard_compra["fecha_requerida"], fields.Date.to_date(orden.commitment_date),
        )
        self.assertEqual(orden.migal_demo_integrado_key, "GE703-CASO-INTEGRADO")
        self.assertTrue(orden.partner_id.name.startswith("[PRUEBA]"))
        self.assertTrue(orden.migal_maestro_id.name.startswith("[PRUEBA]"))
        self.assertNotEqual(orden.partner_id, orden.migal_maestro_id)
        self.assertEqual(orden.partner_shipping_id.type, "delivery")
        self.assertEqual(len(orden.order_line), 3)
        self.assertAlmostEqual(
            sum(linea.price_unit * linea.product_uom_qty for linea in orden.order_line), 4380.0, places=2,
        )
        self.assertAlmostEqual(orden.amount_total, orden.amount_untaxed + orden.amount_tax, places=2)
        self.assertIn("bolsa", orden.order_line[0].product_uom.name.lower())
        self.assertIn("varilla", orden.order_line[1].product_uom.name.lower())
        self.assertIn("unidad", orden.order_line[2].product_uom.name.lower())
        self.assertFalse(orden.picking_ids)
        self.assertFalse(self.env["purchase.order"].search_count([("migal_origen_cotizacion_id", "=", orden.id)]))
        self.assertFalse(self.env["sale.order.request"].search_count([("sale_order_id", "=", orden.id)]))

        productos = {line.product_id.default_code: line.product_id for line in orden.order_line}
        cantidades = {
            "PRU-GE703-CEM": 80.0,
            "PRU-GE703-FIE-12": 20.0,
            "PRU-GE703-PVC-2": 35.0,
        }
        for codigo, producto in productos.items():
            stock = producto.with_context(location=self.almacen.lot_stock_id.id).free_qty
            self.assertAlmostEqual(stock, cantidades[codigo], places=2)

        fierro = productos["PRU-GE703-FIE-12"]
        tarifas = self.env["product.supplierinfo"].search([
            ("product_id", "=", fierro.id),
            ("company_id", "=", self.env.company.id),
        ])
        self.assertEqual(sorted(tarifas.mapped("price")), [34.5, 35.8])
        self.assertEqual(sorted(tarifas.mapped("delay")), [1, 2])

        productos["PRU-GE703-CEM"].list_price = 77.0
        self.env["stock.quant"]._update_available_quantity(
            productos["PRU-GE703-CEM"], self.almacen.lot_stock_id, 1.0,
        )
        segundo = self._preparar()
        self.assertEqual(segundo, orden)
        self.assertEqual(productos["PRU-GE703-CEM"].list_price, 77.0)
        self.assertAlmostEqual(
            productos["PRU-GE703-CEM"].with_context(location=self.almacen.lot_stock_id.id).free_qty,
            81.0, places=2,
        )
        self.assertEqual(self.env["sale.order"].search_count([
            ("company_id", "=", self.env.company.id),
            ("migal_demo_integrado_key", "=", "GE703-CASO-INTEGRADO"),
        ]), 1)
        self.assertEqual(self.env["res.partner"].search_count([
            ("name", "=", "[PRUEBA] Constructora Horizonte S.A.C."),
            ("company_id", "=", self.env.company.id),
        ]), 1)

    def test_vendedor_crea_sov_preliminar_con_modalidad_despacho(self):
        orden = self._preparar()
        accion = orden.with_user(self.vendedor).action_create_sale_order_request_from_quotation()
        solicitud = self.env["sale.order.request"].browse(accion["res_id"])

        self.assertEqual(solicitud.sale_order_id, orden)
        self.assertEqual(solicitud.delivery_mode, "delivery")
        self.assertEqual(solicitud.state, "draft")
        self.assertEqual(orden.state, "draft")
        self.assertEqual(self.env["sale.order"].search_count([
            ("migal_demo_integrado_key", "=", "GE703-CASO-INTEGRADO"),
        ]), 1)

    def test_cargador_restringido_a_preparador(self):
        usuario = new_test_user(self.env, login="usuario_sin_permiso_demo", groups="base.group_user")
        asistente = self.env["migal.demo.integrado.escenario"].create({
            "company_id": self.env.company.id,
            "warehouse_id": self.almacen.id,
            "vendedor_id": self.vendedor.id,
        }).with_user(usuario)
        with self.assertRaises(AccessError):
            asistente.action_cargar_escenario()

    def test_no_reescribe_el_escenario_si_hay_sov_activa(self):
        orden = self._preparar()
        producto = orden.order_line[0].product_id
        producto.list_price = 77.0
        orden.with_user(self.vendedor).action_create_sale_order_request_from_quotation()

        with self.assertRaises(UserError):
            self._preparar()
        self.assertEqual(producto.list_price, 77.0)
