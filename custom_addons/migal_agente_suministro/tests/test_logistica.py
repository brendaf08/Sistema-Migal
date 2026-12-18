from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_suministro")
class TestLogisticaIntegrada(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.almacen = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], order="sequence, id", limit=1,
        )
        cls.cliente = cls.env["res.partner"].create({
            "name": "[PRUEBA] Cliente de logística integrada",
            "customer_rank": 1,
        })
        cls.alm = new_test_user(cls.env, login="alm_logistica_integrada", groups="stock.group_stock_user")
        cls.ven = new_test_user(cls.env, login="ven_logistica_integrada", groups="sales_team.group_sale_salesman")
        cls.cmp = new_test_user(cls.env, login="cmp_logistica_integrada", groups=(
            "purchase.group_purchase_user,stock.group_stock_user,sales_team.group_sale_salesman"
        ))
        cls.ger = new_test_user(
            cls.env, login="ger_logistica_integrada",
            groups="migal_agente_suministro.group_compra_gerencia",
        )
        cls.productos = cls.env["product.product"].create([
            {"name": "[PRUEBA] Cemento logístico", "is_storable": True, "sale_ok": True, "purchase_ok": True, "weight": 42.5},
            {"name": "[PRUEBA] Fierro logístico", "is_storable": True, "sale_ok": True, "purchase_ok": True, "weight": 9.0},
            {"name": "[PRUEBA] PVC logístico", "is_storable": True, "sale_ok": True, "purchase_ok": True, "weight": 1.5},
        ])
        for producto, cantidad in zip(cls.productos, (80, 20, 35)):
            cls.env["stock.quant"]._update_available_quantity(producto, cls.almacen.lot_stock_id, cantidad)
        cls.orden = cls.env["sale.order"].create({
            "partner_id": cls.cliente.id,
            "warehouse_id": cls.almacen.id,
            "user_id": cls.alm.id,
            "order_line": [Command.create({
                "product_id": producto.id, "product_uom_qty": cantidad, "price_unit": precio,
            }) for producto, cantidad, precio in zip(cls.productos, (50, 60, 20), (31, 40.5, 20))],
        })

    def _agente(self, usuario=None):
        return self.env["migal.agente"].with_user(usuario or self.alm)

    def test_evento_018_y_propuesta_de_despacho_solo_lectura(self):
        self.orden.action_confirm()
        salida = self.orden.picking_ids.filtered(lambda p: p.picking_type_code == "outgoing")
        self.assertTrue(salida)
        self.orden.with_user(self.alm).check_access("read")
        self.assertEqual(len(self.orden.with_user(self.alm).order_line), 3)
        with self.assertRaises(AccessError):
            self.orden.with_user(self.alm).write({"note": "[PRUEBA] Almacén no modifica la venta"})
        salida.action_assign()

        cantidades_antes = [(m.quantity, m.state) for m in salida.move_ids]
        estado_antes = salida.state
        reservas_antes = sum(self.env["stock.quant"].search([
            ("product_id", "in", self.productos.ids),
            ("location_id", "child_of", self.almacen.lot_stock_id.id),
        ]).mapped("reserved_quantity"))
        agente = self._agente()
        resultado = agente.ejecutar_herramienta(
            "proponer_despacho_parcial", {"referencia": self.orden.name},
        )
        self.assertTrue(resultado["ok"], resultado)
        propuestas = {linea["producto_id"]: linea for linea in resultado["datos"]["propuestas"]}
        cemento, fierro, pvc = self.productos
        self.assertEqual(propuestas[cemento.id]["propuesto"], 50)
        self.assertEqual(propuestas[fierro.id]["propuesto"], 20)
        self.assertEqual(propuestas[fierro.id]["saldo"], 40)
        self.assertEqual(propuestas[pvc.id]["propuesto"], 20)
        self.assertAlmostEqual(resultado["datos"]["peso_total_kg"], 2335)
        self.assertIn("50", resultado["mensaje"])
        self.assertIn("60", resultado["avisos"][-1])
        self.assertEqual(cantidades_antes, [(m.quantity, m.state) for m in salida.move_ids])
        reservas_despues = sum(self.env["stock.quant"].search([
            ("product_id", "in", self.productos.ids),
            ("location_id", "child_of", self.almacen.lot_stock_id.id),
        ]).mapped("reserved_quantity"))
        self.assertEqual(reservas_antes, reservas_despues)
        self.assertEqual(salida.state, estado_antes)

        _, log = agente.procesar_mensaje(f"propuesta de despacho para {self.orden.name}", canal="prueba")
        self.assertIn("proponer_despacho_parcial", log.tools_invoked)

        registro_evento = self.env["migal.agente.log"].sudo().search([
            ("canal", "=", "evento"), ("input_prompt", "like", "[evento] EV-018%"),
            ("res_model", "=", "sale.order"), ("res_id", "=", self.orden.id),
        ], order="id desc", limit=1)
        self.assertTrue(registro_evento)
        accion = registro_evento.with_user(self.alm).action_abrir_documento_origen()
        self.assertEqual(accion["res_model"], "sale.order")
        self.assertEqual(accion["res_id"], self.orden.id)

        sin_rol = self._agente(self.ven).ejecutar_herramienta(
            "proponer_despacho_parcial", {"referencia": self.orden.name},
        )
        self.assertFalse(sin_rol["ok"])
        self.assertEqual(sin_rol["estado"], "sin_permiso")

    def test_venta_confirmada_por_ventas_transfiere_evento_sin_permisos_logisticos(self):
        orden = self.env["sale.order"].create({
            "partner_id": self.cliente.id,
            "warehouse_id": self.almacen.id,
            "user_id": self.ven.id,
            "order_line": [Command.create({
                "product_id": self.productos[0].id, "product_uom_qty": 1, "price_unit": 31,
            })],
        })
        orden.with_user(self.ven).action_confirm()

        registro = self.env["migal.agente.log"].sudo().search([
            ("canal", "=", "evento"), ("input_prompt", "like", "[evento] EV-018%"),
            ("res_model", "=", "sale.order"), ("res_id", "=", orden.id),
        ], order="id desc", limit=1)
        self.assertTrue(registro)
        self.assertTrue(registro.with_user(self.ven).action_abrir_documento_origen())
        propuesta = self.env["migal.agente.log"].sudo().search([
            ("canal", "=", "evento"), ("input_prompt", "like", "[propuesta EV-018]%"),
            ("res_model", "=", "sale.order"), ("res_id", "=", orden.id),
        ], order="id desc", limit=1)
        self.assertIn("puede abrir", (propuesta.output_response or "").lower())

    def test_cmp_no_confirma_ni_escribe_oc_confirmada_y_gerencia_si(self):
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor autorización", "supplier_rank": 1})
        compra_cmp = self.env["purchase.order"].with_user(self.cmp).create({
            "partner_id": proveedor.id,
            "order_line": [Command.create({"product_id": self.productos[0].id, "product_qty": 1})],
        })
        with self.assertRaises(AccessError):
            compra_cmp.button_confirm()
        with self.assertRaises(AccessError):
            compra_cmp.write({"state": "purchase"})
        with self.assertRaises(AccessError):
            self.env["purchase.order"].with_user(self.cmp).create({
                "partner_id": proveedor.id, "state": "purchase",
            })
        self.assertEqual(compra_cmp.state, "draft")

        compra_ger = self.env["purchase.order"].with_user(self.ger).create({
            "partner_id": proveedor.id,
            "order_line": [Command.create({"product_id": self.productos[0].id, "product_qty": 1})],
        })
        compra_ger.button_confirm()
        self.assertEqual(compra_ger.state, "purchase")
        with self.assertRaises(AccessError):
            compra_ger.with_user(self.cmp).write({"state": "done"})

    def test_conformidad_humana_registra_cantidades_saldo_y_evitar_duplicado(self):
        producto = self.env["product.product"].create({
            "name": "[PRUEBA] Producto de entrega parcial", "is_storable": True, "sale_ok": True,
        })
        self.env["stock.quant"]._update_available_quantity(producto, self.almacen.lot_stock_id, 5)
        orden = self.env["sale.order"].create({
            "partner_id": self.cliente.id,
            "warehouse_id": self.almacen.id,
            "order_line": [Command.create({"product_id": producto.id, "product_uom_qty": 10, "price_unit": 1})],
        })
        orden.action_confirm()
        salida = orden.picking_ids.filtered(lambda p: p.picking_type_code == "outgoing")
        salida.action_assign()
        salida.move_ids.quantity = 5
        salida.move_ids.picked = True
        accion = salida.button_validate()
        if isinstance(accion, dict) and accion.get("res_model") == "stock.backorder.confirmation":
            self.env["stock.backorder.confirmation"].with_context(accion["context"]).create({}).process()
        self.assertEqual(salida.state, "done")

        registro = self.env["migal.suministro.entrega.conformidad"].with_user(self.alm).create({
            "picking_id": salida.id, "receptor": "  [PRUEBA] Receptor en obra  ",
            "observacion": "[PRUEBA] Constancia de recepción simulada para el caso.",
        })
        self.assertEqual(registro.receptor, "[PRUEBA] Receptor en obra")
        self.assertEqual(len(registro.line_ids), 1)
        self.assertEqual(registro.line_ids.cantidad, 5)
        self.assertIn(f": 5 {producto.uom_id.name}", registro.saldo_pendiente)
        self.assertTrue(any("conformidad de obra" in str(m.body).lower() for m in salida.message_ids))
        with self.assertRaises(UserError), self.cr.savepoint():
            self.env["migal.suministro.entrega.conformidad"].with_user(self.alm).create({
                "picking_id": salida.id, "receptor": "[PRUEBA] Receptor duplicado",
            })

    def test_conformidad_restringida_a_almacen_y_salida_validada(self):
        usuario = new_test_user(self.env, login="sin_rol_conformidad", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.env["migal.suministro.entrega.conformidad"].with_user(usuario).create({
                "picking_id": 1, "receptor": "[PRUEBA] Sin permiso",
            })

    def test_ev027_mantiene_saldo_y_segunda_salida_cierra_venta(self):
        self.orden.action_confirm()
        primera_salida = self.orden.picking_ids.filtered(lambda p: p.picking_type_code == "outgoing").with_user(self.alm)
        primera_salida.action_assign()
        primera_salida.move_ids.picked = True
        accion = primera_salida.button_validate()
        if isinstance(accion, dict) and accion.get("res_model") == "stock.backorder.confirmation":
            self.env["stock.backorder.confirmation"].with_context(accion["context"]).create({}).process()
        self.assertEqual(primera_salida.state, "done")
        backorder = self.orden.picking_ids.filtered(
            lambda p: p.picking_type_code == "outgoing" and p.state not in ("done", "cancel")
        ).with_user(self.alm)
        self.assertTrue(backorder)
        self.assertEqual(backorder.move_ids.product_uom_qty, 40)

        constancia = self.env["migal.suministro.entrega.conformidad"].with_user(self.alm).create({
            "picking_id": primera_salida.id,
            "receptor": "[PRUEBA] Receptor de primera entrega",
        })
        self.assertIn(f": 40 {self.productos[1].uom_id.name}", constancia.saldo_pendiente)

        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Aceros de reposición", "supplier_rank": 1})
        compra = self.env["purchase.order"].with_user(self.ger).create({
            "partner_id": proveedor.id,
            "company_id": self.env.company.id,
            "picking_type_id": self.almacen.in_type_id.id,
            "origin": self.orden.name,
            "migal_origen_cotizacion_id": self.orden.id,
            "order_line": [Command.create({
                "product_id": self.productos[1].id,
                "product_qty": 40,
                "price_unit": 34.5,
            })],
        })
        compra.button_confirm()
        entrada = compra.picking_ids.filtered(lambda p: p.picking_type_code == "incoming")
        entrada = entrada.with_user(self.alm)
        entrada.move_ids.quantity = 40
        entrada.move_ids.picked = True
        resultado_validacion = entrada.button_validate()
        if isinstance(resultado_validacion, dict) and resultado_validacion.get("res_model") == "stock.backorder.confirmation":
            self.env["stock.backorder.confirmation"].with_context(resultado_validacion["context"]).create({}).process()
        self.assertEqual(entrada.state, "done")

        aviso = self.env["migal.venta.recepcion.aviso"].search([("picking_id", "=", entrada.id)])
        self.assertTrue(aviso, "Ventas recibe una referencia visible a EV-027.")
        self.assertIn(self.productos[1], aviso.producto_ids)
        log_ev027 = self.env["migal.agente.log"].sudo().search([
            ("canal", "=", "evento"), ("input_prompt", "like", "[evento] EV-027%"),
            ("res_model", "=", "stock.picking"), ("res_id", "=", entrada.id),
        ], order="id desc", limit=1)
        self.assertTrue(log_ev027)
        self.assertIn("ventas", (log_ev027.output_response or "").lower())
        self.assertIn("pagos", (log_ev027.output_response or "").lower())

        # La repetición del evento puede dejar una nueva traza, pero no debe duplicar documentos ni avisos.
        self.env["migal.agente.suministro"]._emitir("EV-027", {
            "recepcion": entrada.name,
            "recepcion_id": entrada.id,
            "orden_compra": compra.name,
            "orden_compra_id": compra.id,
            "proveedor": compra.partner_id.display_name,
            "lineas": [{
                "producto": movimiento.product_id.display_name,
                "producto_id": movimiento.product_id.id,
                "recibido": movimiento.quantity,
            } for movimiento in entrada.move_ids],
        })
        self.assertEqual(self.env["migal.venta.recepcion.aviso"].search_count([
            ("picking_id", "=", entrada.id),
        ]), 1)
        self.assertEqual(self.env["purchase.order"].search_count([
            ("migal_origen_cotizacion_id", "=", self.orden.id),
        ]), 1)

        propuesta = self._agente().ejecutar_herramienta(
            "proponer_despacho_parcial", {"referencia": entrada.name},
        )
        self.assertTrue(propuesta["ok"], propuesta)
        self.assertEqual(propuesta["datos"]["compra"], compra.name)
        self.assertEqual(propuesta["datos"]["recepciones"][0]["productos"][0]["cantidad"], 40)
        saldo = {linea["producto"]: linea["cantidad"] for linea in propuesta["datos"]["saldo_venta"]}
        self.assertEqual(saldo[self.productos[1].display_name], 40)
        propuesta_acero = next(
            linea for linea in propuesta["datos"]["propuestas"] if linea["producto_id"] == self.productos[1].id
        )
        self.assertEqual(propuesta_acero["propuesto"], 40)
        self.assertEqual(propuesta_acero["saldo"], 0)

        backorder.action_assign()
        backorder.move_ids.picked = True
        finalizacion = backorder.button_validate()
        if isinstance(finalizacion, dict) and finalizacion.get("res_model") == "stock.backorder.confirmation":
            self.env["stock.backorder.confirmation"].with_context(finalizacion["context"]).create({}).process()
        self.assertEqual(backorder.state, "done")
        entregado = {line.product_id: line.qty_delivered for line in self.orden.order_line}
        self.assertEqual(entregado[self.productos[0]], 50)
        self.assertEqual(entregado[self.productos[1]], 60)
        self.assertEqual(entregado[self.productos[2]], 20)
        self.assertEqual(self.orden.state, "sale")
