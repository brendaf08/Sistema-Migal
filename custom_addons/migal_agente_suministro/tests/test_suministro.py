"""Pruebas del agente de cadena de suministro (caso normal, borde, permiso y evento)."""
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.migal_agente.agent import llm


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_suministro")
class TestAgenteSuministro(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.env.user.write({"groups_id": [Command.link(
            cls.env.ref("migal_agente_suministro.group_compra_gerencia").id,
        )]})
        cls.cmp = new_test_user(cls.env, login="cmp_sum", groups="purchase.group_purchase_user,stock.group_stock_user")
        cls.ven = new_test_user(cls.env, login="ven_sum", groups="sales_team.group_sale_salesman")
        cls.proveedor = cls.env["res.partner"].create({"name": "Proveedor prueba suministro"})
        cls.producto = cls.env["product.product"].create({"name": "Producto prueba suministro", "is_storable": True,
                                                           "purchase_ok": True})
        cls.po = cls.env["purchase.order"].create({"partner_id": cls.proveedor.id, "order_line": [
            Command.create({"product_id": cls.producto.id, "product_qty": 10})]})
        cls.po.button_confirm()

    def _agente(self, user):
        return self.env["migal.agente"].with_user(user)

    def test_baja_rotacion_excluye_salida_pos(self):
        almacen = self.po.picking_type_id.warehouse_id
        ubicacion = almacen.lot_stock_id
        productos = self.env["product.product"].create([
            {"name": "[PRUEBA] Sin ventas", "is_storable": True},
            {"name": "[PRUEBA] Vendido por POS", "is_storable": True},
            {"name": "[PRUEBA] Sin existencias", "is_storable": True},
        ])
        sin_ventas, vendido_pos, sin_stock = productos
        quant = self.env["stock.quant"]
        quant._update_available_quantity(sin_ventas, ubicacion, 10)
        quant._update_available_quantity(vendido_pos, ubicacion, 10)

        caja = self.env["pos.config"].create({"name": "[PRUEBA] Caja baja rotación"})
        sesion = self.env["pos.session"].create({"config_id": caja.id})
        destino = self.env.ref("stock.stock_location_customers")
        picking = self.env["stock.picking"].create({
            "picking_type_id": almacen.out_type_id.id,
            "location_id": ubicacion.id,
            "location_dest_id": destino.id,
            "pos_session_id": sesion.id,
        })
        movimiento = self.env["stock.move"].create({
            "product_id": vendido_pos.id,
            "product_uom_qty": 2,
            "product_uom": vendido_pos.uom_id.id,
            "location_id": ubicacion.id,
            "location_dest_id": destino.id,
            "picking_id": picking.id,
        })
        picking.action_confirm()
        picking.action_assign()
        movimiento.quantity = 2
        movimiento.picked = True
        picking._action_done()
        self.assertEqual(movimiento.state, "done")
        self.assertEqual(vendido_pos.qty_available, 8)

        resultado = self._agente(self.ven).consultar("marketing", "consultar_baja_rotacion", {})
        self.assertTrue(resultado["ok"], resultado["mensaje"])
        self.assertFalse(resultado.get("simulado"))
        self.assertEqual(resultado["datos"]["dias"], 90)
        filas = {p["producto"]: p for p in resultado["datos"]["productos"]}
        self.assertEqual(filas[sin_ventas.display_name]["stock"], 10)
        self.assertEqual(filas[sin_ventas.display_name]["vendido"], 0)
        self.assertNotIn(vendido_pos.display_name, filas)
        self.assertNotIn(sin_stock.display_name, filas)

    def test_baja_rotacion_chat_con_ventana(self):
        agente = self._agente(self.ven)
        for texto in ("inventario sin ventas en 30 días", "¿Qué productos llevan 30 días sin venderse?"):
            html, log = agente.procesar_mensaje(texto, canal="prueba")
            self.assertIn("en 30 días", html)
            self.assertIn("consultar_baja_rotacion", log.tools_invoked)
            self.assertEqual(log.agente, "suministro")

    def test_baja_rotacion_restringe_rol(self):
        usuario = new_test_user(self.env, login="sin_rol_rotacion", groups="base.group_user")
        resultado = self._agente(usuario).ejecutar_herramienta("consultar_baja_rotacion", {})
        self.assertEqual(resultado["estado"], "sin_permiso")


    def test_registro_y_herramientas(self):
        self.assertIn("suministro", self.env["migal.agente"]._agentes())
        spec = self.env["migal.agente"]._spec("evaluar_cobertura_preliminar")
        self.assertEqual(spec["agente"], "suministro", "La cobertura pertenece a cadena de suministro")

    def test_compras_pendientes_y_recepcion(self):
        res = self._agente(self.cmp).ejecutar_herramienta("listar_compras_pendientes", {})
        self.assertTrue(res["ok"])
        self.assertIn(self.po.name, res["datos"]["por_recibir"])
        res = self._agente(self.cmp).ejecutar_herramienta("consultar_recepcion", {"orden_compra": self.po.name})
        self.assertEqual(res["estado"], "pendiente")

    def test_widget_boton_estado_recepcion(self):
        agente = self._agente(self.cmp)
        contexto = agente.widget_contexto("purchase.order", self.po.id)
        accion = "suministro.consultar_recepcion"
        self.assertIn(accion, [boton["id"] for boton in contexto["acciones"]])

        res = agente.widget_ejecutar(accion, "purchase.order", self.po.id)
        self.assertTrue(res["ok"], res["final"])
        self.assertIn(f"Recepción de {self.po.name}", res["html"])
        self.assertIn("Pendiente", res["html"])
        log = self.env["migal.agente.log"].sudo().search([
            ("canal", "=", "boton"), ("res_model", "=", "purchase.order"), ("res_id", "=", self.po.id),
        ], limit=1)
        self.assertIn("consultar_recepcion", log.tools_invoked)

        sin_acceso = new_test_user(self.env, login="sin_compras_widget_sum", groups="base.group_user")
        with self.assertRaises(AccessError):
            self._agente(sin_acceso).widget_ejecutar(accion, "purchase.order", self.po.id)

        borrador = self.env["purchase.order"].create({"partner_id": self.proveedor.id})
        res_borrador = agente.widget_ejecutar(accion, "purchase.order", borrador.id)
        self.assertFalse(res_borrador["ok"])

    def test_recepcion_parcial_emite_ev027(self):
        picking = self.po.picking_ids
        picking.move_ids.quantity = 6
        accion = picking.button_validate()
        if isinstance(accion, dict) and accion.get("res_model") == "stock.backorder.confirmation":
            self.env["stock.backorder.confirmation"].with_context(accion["context"]).create({}).process()
        res = self._agente(self.cmp).ejecutar_herramienta("consultar_recepcion", {"orden_compra": self.po.name})
        self.assertEqual(res["estado"], "parcial")
        self.assertEqual(res["datos"]["productos"][0]["pendiente"], 4)
        log = self.env["migal.agente.log"].sudo().search([("canal", "=", "evento"), ("input_prompt", "like", "EV-027")],
                                                          order="id desc", limit=1)
        self.assertTrue(log, "La recepción validada emite EV-027")

    def test_diagnostico_faltantes_separa_ubicaciones_y_fecha(self):
        almacen = self.po.picking_type_id.warehouse_id
        origen = almacen.lot_stock_id
        auxiliar = self.env["stock.location"].create({
            "name": "[PRUEBA] Auxiliar diagnóstico",
            "usage": "internal",
            "location_id": origen.id,
            "company_id": origen.company_id.id,
        })
        producto = self.env["product.product"].create({
            "name": "[PRUEBA] Bolsas diagnóstico <demo>",
            "is_storable": True,
            "purchase_ok": True,
        })
        quant = self.env["stock.quant"]
        quant._update_available_quantity(producto, origen, 40)
        quant._update_available_quantity(producto, auxiliar, 30)

        orden = self.env["sale.order"].create({
            "partner_id": self.proveedor.id,
            "warehouse_id": almacen.id,
            "user_id": self.ven.id,
            "order_line": [Command.create({"product_id": producto.id, "product_uom_qty": 100})],
        })
        llegada = fields.Datetime.now() + timedelta(days=2)
        compra = self.env["purchase.order"].create({
            "partner_id": self.proveedor.id,
            "picking_type_id": almacen.in_type_id.id,
            "order_line": [Command.create({
                "product_id": producto.id, "product_qty": 50, "date_planned": llegada,
            })],
        })
        compra.button_confirm()
        self.assertEqual(compra.state, "purchase")
        self.assertTrue(compra.picking_ids.move_ids)

        vendedor = self._agente(self.ven)
        fecha = fields.Date.context_today(vendedor) + timedelta(days=1)
        args = {"cotizacion": orden.name, "fecha_requerida": fields.Date.to_string(fecha)}
        resultado = vendedor.ejecutar_herramienta("diagnosticar_faltantes", args)
        self.assertTrue(resultado["ok"], resultado["mensaje"])
        linea = resultado["datos"]["detalle_faltantes"][0]
        self.assertEqual(linea["libre_origen"], 40)
        self.assertEqual(linea["recepcion_en_plazo"], 0)
        self.assertEqual(linea["saldo_sin_traslado"], 60)
        self.assertEqual(linea["traslados"], [{"ubicacion": auxiliar.complete_name, "cantidad": 30}])
        self.assertEqual(linea["saldo_si_traslado"], 30)

        args["fecha_requerida"] = fields.Date.to_string(fecha + timedelta(days=1))
        posterior = vendedor.ejecutar_herramienta("diagnosticar_faltantes", args)
        self.assertTrue(posterior["ok"], posterior["mensaje"])
        linea_posterior = posterior["datos"]["detalle_faltantes"][0]
        self.assertEqual(linea_posterior["recepcion_en_plazo"], 50)
        self.assertEqual(linea_posterior["saldo_sin_traslado"], 10)
        self.assertEqual(linea_posterior["traslados"][0]["cantidad"], 10)
        self.assertEqual(linea_posterior["saldo_si_traslado"], 0)

        html, log = vendedor.procesar_mensaje(f"diagnóstico de {orden.name} para {fecha}", canal="prueba")
        self.assertIn("Diagnóstico de faltantes", html)
        self.assertEqual(html.count("<th>"), 1)
        self.assertIn("Bolsas diagnóstico &lt;demo&gt;", html)
        self.assertIn("<strong>Traslado posible</strong> 30 desde", html)
        self.assertIn("<strong>Saldo si se traslada</strong> 30", html)
        self.assertIn("diagnosticar_faltantes", log.tools_invoked)
        self.assertEqual(log.agente, "suministro")

        html, log = vendedor.procesar_mensaje(
            f"¿Qué nos falta para atender la cotización {orden.name} el {fecha:%d/%m/%Y}?",
            canal="prueba",
        )
        self.assertIn("diagnosticar_faltantes", log.tools_invoked)
        self.assertIn("<strong>Saldo si se traslada</strong> 30", html)

    def test_diagnostico_faltantes_restringe_rol(self):
        usuario = new_test_user(self.env, login="sin_rol_diagnostico", groups="base.group_user")
        resultado = self._agente(usuario).ejecutar_herramienta(
            "diagnosticar_faltantes", {"cotizacion": "S00001", "fecha_requerida": "2099-01-01"},
        )
        self.assertEqual(resultado["estado"], "sin_permiso")

    def test_entregas_en_riesgo_prioriza_faltante_y_despacho_parcial(self):
        almacen = self.po.picking_type_id.warehouse_id
        origen = almacen.lot_stock_id
        ahora = fields.Datetime.now()
        faltante, parcial, cubierto = self.env["product.product"].create([
            {"name": "[PRUEBA] Cemento con faltante", "is_storable": True},
            {"name": "[PRUEBA] Fierro con salida parcial", "is_storable": True},
            {"name": "[PRUEBA] Ladrillo reservado", "is_storable": True},
        ])
        for producto, stock in [(faltante, 4), (parcial, 10), (cubierto, 10)]:
            self.env["stock.quant"]._update_available_quantity(producto, origen, stock)

        def venta(producto, cantidad, fecha):
            orden = self.env["sale.order"].create({
                "partner_id": self.proveedor.id,
                "warehouse_id": almacen.id,
                "commitment_date": fecha,
                "order_line": [Command.create({"product_id": producto.id, "product_uom_qty": cantidad})],
            })
            orden.action_confirm()
            orden.picking_ids.action_assign()
            return orden

        orden_parcial = venta(parcial, 5, ahora + timedelta(days=2))
        orden_riesgo = venta(faltante, 8, ahora + timedelta(days=1))
        orden_cubierta = venta(cubierto, 5, ahora + timedelta(days=3))
        orden_futura = venta(faltante, 5, ahora + timedelta(days=15))

        salida = orden_parcial.picking_ids
        salida.move_ids.quantity = 2
        salida.move_ids.picked = True
        salida._action_done()
        pendiente = (orden_parcial.picking_ids - salida)
        self.assertTrue(pendiente)
        pendiente.action_assign()
        pendiente.move_ids.picked = True

        compra = self.env["purchase.order"].create({
            "partner_id": self.proveedor.id,
            "picking_type_id": almacen.in_type_id.id,
            "order_line": [Command.create({
                "product_id": faltante.id, "product_qty": 6, "price_unit": 1,
                "date_planned": ahora - timedelta(days=1),
            })],
        })
        compra.button_confirm()
        compra.picking_ids.move_ids.date = ahora - timedelta(days=1)
        recepcion = compra.picking_ids.name

        agente = self._agente(self.cmp)
        resultado = agente.ejecutar_herramienta("priorizar_entregas_en_riesgo", {"dias": 7})
        self.assertTrue(resultado["ok"], resultado["mensaje"])
        entregas = resultado["datos"]["entregas"]
        casos = {e["orden"]: e["lineas"][0] for e in entregas}
        self.assertEqual([e["orden"] for e in entregas if e["orden"] in (orden_riesgo.name, orden_parcial.name)],
                         [orden_riesgo.name, orden_parcial.name])
        self.assertNotIn(orden_cubierta.name, casos)
        self.assertNotIn(orden_futura.name, casos)
        riesgo = casos[orden_riesgo.name]
        self.assertEqual((riesgo["reservado"], riesgo["preparado"], riesgo["pendiente"]), (4, 0, 8))
        self.assertIn("Compras", riesgo["responsables"])
        self.assertTrue(any(recepcion in causa for causa in riesgo["causas"]))
        parcial = casos[orden_parcial.name]
        self.assertEqual((parcial["preparado"], parcial["despachado"], parcial["pendiente"]), (3, 2, 3))
        self.assertIn("Despacho parcial", parcial["causas"])
        self.assertEqual(parcial["recepcion_cliente"], "Sin confirmación registrada")

        html, log = agente.procesar_mensaje("entregas en riesgo en 7 días", canal="prueba")
        self.assertIn("Entregas en riesgo", html)
        self.assertIn("priorizar_entregas_en_riesgo", log.tools_invoked)

        html, log = agente.procesar_mensaje(
            "¿Qué pedidos podrían atrasarse en los próximos 7 días?", canal="prueba",
        )
        self.assertIn("priorizar_entregas_en_riesgo", log.tools_invoked)
        self.assertIn(orden_riesgo.name, html)
        self.assertNotIn(orden_futura.name, html)
        self.assertEqual(log.agente, "suministro")

    def test_entregas_en_riesgo_restringe_rol(self):
        resultado = self._agente(self.ven).ejecutar_herramienta("priorizar_entregas_en_riesgo", {})
        self.assertEqual(resultado["estado"], "sin_permiso")

    def test_borrador_compra_revisa_faltante_y_reutiliza_solicitud(self):
        comprador = new_test_user(self.env, login="cmp_borrador_sum", groups=(
            "purchase.group_purchase_user,stock.group_stock_user,sales_team.group_sale_salesman"
        ))
        agente = self._agente(comprador)
        almacen = self.po.picking_type_id.warehouse_id
        hoy = fields.Date.context_today(agente)
        fecha = hoy + timedelta(days=5)
        producto = self.env["product.product"].create({
            "name": "[PRUEBA] Cemento borrador", "is_storable": True, "purchase_ok": True,
        })
        caja = self.env["uom.uom"].create({
            "name": "[PRUEBA] Caja 5", "relative_uom_id": producto.uom_id.id, "relative_factor": 5,
        })
        tarifa = self.env["product.supplierinfo"].create({
            "product_id": producto.id, "partner_id": self.proveedor.id, "price": 100,
            "discount": 10, "product_uom_id": caja.id, "min_qty": 1, "delay": 1,
        })
        self.env["stock.quant"]._update_available_quantity(producto, almacen.lot_stock_id, 5)
        cotizacion = self.env["sale.order"].create({
            "partner_id": self.proveedor.id, "warehouse_id": almacen.id, "user_id": comprador.id,
            "order_line": [Command.create({"product_id": producto.id, "product_uom_qty": 25})],
        })
        compra = self.env["purchase.order"].create({
            "partner_id": self.proveedor.id, "picking_type_id": almacen.in_type_id.id,
            "order_line": [Command.create({
                "product_id": producto.id, "product_uom_id": producto.uom_id.id, "product_qty": 5,
                "date_planned": fields.Datetime.now() + timedelta(days=2),
            })],
        })
        compra.button_confirm()
        compra.picking_ids.move_ids.date = fields.Datetime.now() + timedelta(days=2)
        pendiente = self.env["purchase.order"].create({
            "partner_id": self.proveedor.id, "picking_type_id": almacen.in_type_id.id,
            "order_line": [Command.create({
                "product_id": producto.id, "product_uom_id": producto.uom_id.id, "product_qty": 10,
            })],
        })
        html, log = agente.procesar_mensaje(f"borrador de compra de {cotizacion.name} para {fecha}", canal="prueba")
        self.assertEqual(log.resultado, "ok", html)
        self.assertIn("proponer_borrador_compra", log.tools_invoked)
        self.assertIn(pendiente.name, html)
        html, log = agente.procesar_mensaje(
            f"¿Puedes armar un borrador de compra para {cotizacion.name} dentro de 5 días?",
            canal="prueba",
        )
        self.assertEqual(log.resultado, "ok", html)
        self.assertIn("proponer_borrador_compra", log.tools_invoked)
        self.assertIn(pendiente.name, html)
        resultado = agente.ejecutar_herramienta("proponer_borrador_compra", {
            "referencia": cotizacion.name, "fecha_requerida": fecha.isoformat(),
        })
        propuesta = resultado["datos"]["propuestas"][0]
        self.assertEqual(propuesta["cantidad_propuesta"], 15)
        self.assertEqual(propuesta["recepcion_en_plazo"], 5)
        self.assertEqual({c["referencia"] for c in propuesta["compras_abiertas"]}, {compra.name, pendiente.name})
        dominio = [("migal_origen_cotizacion_id", "=", cotizacion.id)]
        self.assertFalse(self.env["purchase.order"].search(dominio))

        contexto = agente.widget_contexto("sale.order", cotizacion.id)
        self.assertIn("suministro_borrador_compra", [a["id"] for a in contexto["acciones"]])
        accion = agente.widget_abrir("suministro_borrador_compra", "sale.order", cotizacion.id)
        self.assertEqual(accion["context"]["default_cotizacion_id"], cotizacion.id)
        wizard = self.env[accion["res_model"]].with_user(comprador).with_context(**accion["context"]).create({
            "producto_id": producto.id, "fecha_requerida": fecha,
        })
        with self.assertRaises(UserError):
            wizard.action_guardar_borrador()
        wizard.action_revisar()
        self.assertEqual(wizard.tarifa_id.id, tarifa.id)
        self.assertFalse(self.env["purchase.order"].search(dominio))
        wizard.validar_compras = True

        self.env["stock.quant"]._update_available_quantity(producto, almacen.lot_stock_id, 5)
        with self.assertRaisesRegex(UserError, "Cambió el faltante"):
            wizard.action_guardar_borrador()
        wizard.action_revisar()
        wizard.validar_compras = True
        accion = wizard.action_guardar_borrador()
        borrador = self.env["purchase.order"].search(dominio)
        self.assertEqual(accion["res_id"], borrador.id)
        self.assertEqual(borrador.state, "draft")
        self.assertFalse(borrador.picking_ids)
        self.assertEqual(borrador.origin, cotizacion.name)
        self.assertEqual(borrador.partner_id, self.proveedor)
        self.assertEqual(borrador.order_line.product_uom_id, caja)
        self.assertEqual(borrador.order_line.product_qty, 2)
        self.assertEqual(borrador.order_line.price_subtotal, 180)
        self.assertTrue(any("RN-012" in m.body for m in borrador.message_ids))
        self.assertEqual(wizard.action_guardar_borrador()["res_id"], borrador.id)
        self.assertEqual(self.env["purchase.order"].search_count(dominio), 1)

    def test_borrador_compra_restringe_rol(self):
        agente = self._agente(self.ven)
        resultado = agente.ejecutar_herramienta("proponer_borrador_compra", {
            "referencia": "S00001", "fecha_requerida": "2099-01-01",
        })
        self.assertEqual(resultado["estado"], "sin_permiso")
        self.assertFalse(self.env["migal.suministro.borrador.compra"].with_user(self.ven).has_access("create"))

    def test_comparar_proveedores_normaliza_unidades_y_filtra_tarifas(self):
        hoy = fields.Date.context_today(self.env.user)
        fecha = hoy + timedelta(days=2)
        producto = self.env["product.product"].create({
            "name": "[PRUEBA] Comparación por caja", "default_code": "PRUEBA-CMP-01",
            "is_storable": True, "purchase_ok": True,
        })
        caja = self.env["uom.uom"].create({
            "name": "[PRUEBA] Caja de 10", "relative_uom_id": producto.uom_id.id, "relative_factor": 10,
        })
        rapido, lento, minimo, vencido, sin_precio = self.env["res.partner"].create([
            {"name": f"[PRUEBA] {nombre} comparación"}
            for nombre in ("Rápido", "Lento", "Mínimo", "Vencido", "Sin precio")
        ])
        self.env["product.supplierinfo"].create([
            {"product_id": producto.id, "partner_id": rapido.id, "price": 110, "discount": 10,
             "product_uom_id": caja.id, "min_qty": 2, "delay": 1},
            {"product_tmpl_id": producto.product_tmpl_id.id, "partner_id": lento.id, "price": 9,
             "min_qty": 1, "delay": 5},
            {"product_id": producto.id, "partner_id": minimo.id, "price": 8,
             "min_qty": 50, "delay": 1},
            {"product_id": producto.id, "partner_id": vencido.id, "price": 1,
             "date_end": hoy - timedelta(days=1)},
            {"product_id": producto.id, "partner_id": sin_precio.id, "price": 0},
        ])
        agente = self._agente(self.cmp)
        resultado = agente.ejecutar_herramienta(
            "comparar_proveedores",
            {"producto": producto.default_code, "cantidad": 20, "fecha_requerida": str(fecha)},
        )
        self.assertTrue(resultado["ok"], resultado["mensaje"])
        opciones = resultado["datos"]["opciones"]
        self.assertEqual(len(opciones), 4)
        self.assertEqual(opciones[0]["proveedor"], rapido.display_name)
        self.assertAlmostEqual(opciones[0]["precio_unitario"], 9.9)
        self.assertEqual(opciones[0]["total_estimado"], 198)
        self.assertEqual(opciones[0]["cantidad_proveedor"], 2)
        self.assertEqual(opciones[0]["minimo"], 20)
        self.assertEqual(opciones[1]["proveedor"], lento.display_name)
        self.assertEqual(opciones[1]["total_estimado"], 180)
        self.assertIn("Llegaría después de la fecha requerida", opciones[1]["avisos"])
        por_proveedor = {opcion["proveedor"]: opcion for opcion in opciones}
        self.assertFalse(por_proveedor[minimo.display_name]["aplica"])
        self.assertIsNone(por_proveedor[minimo.display_name]["total_estimado"])
        self.assertIsNone(por_proveedor[sin_precio.display_name]["precio_unitario"])
        self.assertNotIn(vencido.display_name, por_proveedor)

        html, log = agente.procesar_mensaje(
            f"comparar proveedores de {producto.default_code} por 20,5 para {fecha}", canal="prueba",
        )
        self.assertIn("Comparación de proveedores", html)
        self.assertIn("comparar_proveedores", log.tools_invoked)
        self.assertEqual(log.agente, "suministro")
        self.assertFalse(self.env["purchase.order.line"].search_count([("product_id", "=", producto.id)]))

    def test_comparar_proveedores_acepta_cantidad_primero_y_nombre_de_catalogo(self):
        producto, variante = self.env["product.product"].create([
            {"name": "[PRUEBA] CEMENTO SOL TIPO I – 42.5 KG", "default_code": "PRUEBA-NAT-64", "purchase_ok": True},
            {"name": "[PRUEBA] CEMENTO SOL TIPO II – 42.5 KG", "default_code": "PRUEBA-NAT-65", "purchase_ok": True},
        ])
        self.env["product.supplierinfo"].create({
            "product_id": producto.id, "partner_id": self.proveedor.id, "price": 25, "min_qty": 1, "delay": 1,
        })
        agente = self._agente(self.cmp)
        manana = fields.Date.context_today(agente) + timedelta(days=1)
        for texto in (
            "comparar proveedores por 20 unidades de [prueba] cemento sol tipo I de 42,5kg",
            f"comparar proveedores por 20 de {producto.default_code}",
            f"comparar proveedores por 20 unid. del producto {producto.default_code} para {manana}",
            f"¿Qué proveedores me ofrecen 20 unidades del producto {producto.default_code} para mañana?",
            f"¿Puedes comparar provedores por 20 de {producto.default_code}?",
        ):
            html, log = agente.procesar_mensaje(texto, canal="prueba")
            self.assertEqual(log.resultado, "ok")
            self.assertIn(producto.default_code, html)
            self.assertNotIn(variante.default_code, html)
            self.assertIn("500.00", html)
        resultado = agente.ejecutar_herramienta("comparar_proveedores", {
            "producto": producto.default_code, "cantidad": 20, "unidad": "kg",
        })
        self.assertFalse(resultado["ok"])
        resultado = agente.ejecutar_herramienta("comparar_proveedores", {
            "producto": "cemento sol tipo i", "cantidad": 20, "por_referencia": True,
        })
        self.assertFalse(resultado["ok"])

    def test_comparar_proveedores_infiere_la_unidad_del_catalogo(self):
        producto = self.env["product.product"].create({
            "name": "[PRUEBA] Alambre por peso", "default_code": "CMP-ALAMBRE-KG",
            "purchase_ok": True, "uom_id": self.env.ref("uom.product_uom_kgm").id,
        })
        self.env["product.supplierinfo"].create({
            "product_id": producto.id, "partner_id": self.proveedor.id, "price": 4.29,
        })
        agente = self._agente(self.cmp)
        for unidad in ("", " kg", " kilos"):
            html, log = agente.procesar_mensaje(
                f"comparar proveedores por 50{unidad} de {producto.default_code}", canal="prueba",
            )
            self.assertEqual(log.resultado, "ok")
            self.assertIn(producto.default_code, html)
            self.assertIn("50 kg", html)
            self.assertIn("214.50", html)

    def test_comparar_proveedores_restringe_rol(self):
        resultado = self._agente(self.ven).ejecutar_herramienta(
            "comparar_proveedores", {"producto": "64", "cantidad": 20},
        )
        self.assertEqual(resultado["estado"], "sin_permiso")

    def test_reposicion_minimos_considera_recepcion_pendiente(self):
        almacen = self.po.picking_type_id.warehouse_id
        ubicacion = almacen.lot_stock_id
        producto = self.env["product.product"].create({
            "name": "[PRUEBA] Reposición mínima",
            "default_code": "PRUEBA-MIN-SUM",
            "is_storable": True,
            "purchase_ok": True,
        })
        self.env["stock.quant"]._update_available_quantity(producto, ubicacion, 40)
        self.env["stock.warehouse.orderpoint"].create({
            "product_id": producto.id,
            "warehouse_id": almacen.id,
            "location_id": ubicacion.id,
            "product_min_qty": 100,
            "product_max_qty": 200,
            "trigger": "manual",
        })

        agente = self._agente(self.cmp)
        args = {"producto": "prueba-min-sum"}
        resultado = agente.ejecutar_herramienta("sugerir_reposicion_minimos", args)
        self.assertTrue(resultado["ok"], resultado["mensaje"])
        sugerencias = resultado["datos"]["sugerencias"]
        self.assertEqual(len(sugerencias), 1)
        self.assertEqual(sugerencias[0]["previsto"], 40)
        self.assertEqual(sugerencias[0]["sugerido"], 160)

        html, log = agente.procesar_mensaje("reposición por mínimos de PRUEBA-MIN-SUM", canal="prueba")
        self.assertIn("Sugerencia de reposición", html)
        self.assertIn("sugerir_reposicion_minimos", log.tools_invoked)
        html, log = agente.procesar_mensaje(
            "¿Cuánto debo reponer del producto PRUEBA-MIN-SUM según el mínimo?", canal="prueba",
        )
        self.assertIn("sugerir_reposicion_minimos", log.tools_invoked)
        self.assertIn(producto.default_code, html)
        self.assertEqual(log.agente, "suministro")
        self.assertFalse(self.env["purchase.order.line"].search_count([("product_id", "=", producto.id)]))

        compra = self.env["purchase.order"].create({
            "partner_id": self.proveedor.id,
            "picking_type_id": almacen.in_type_id.id,
            "order_line": [Command.create({
                "product_id": producto.id,
                "product_qty": 80,
                "date_planned": fields.Datetime.now(),
            })],
        })
        compra.button_confirm()
        resultado = agente.ejecutar_herramienta("sugerir_reposicion_minimos", args)
        self.assertTrue(resultado["ok"], resultado["mensaje"])
        self.assertFalse(resultado["datos"]["sugerencias"])

    def test_reposicion_minimos_restringe_rol(self):
        resultado = self._agente(self.ven).ejecutar_herramienta("sugerir_reposicion_minimos", {})
        self.assertEqual(resultado["estado"], "sin_permiso")

    def test_permiso_por_rol(self):
        res = self._agente(self.ven).ejecutar_herramienta("listar_compras_pendientes", {})
        self.assertEqual(res["estado"], "sin_permiso")

    def test_chat_reconoce_frase(self):
        html, log = self._agente(self.cmp).procesar_mensaje("que compras pendientes hay", canal="prueba")
        self.assertIn("listar_compras_pendientes", log.tools_invoked)
        self.assertEqual(log.agente, "suministro")

    def test_disponibilidad_producto_por_ubicacion(self):
        almacen = self.po.picking_type_id.warehouse_id
        principal = almacen.lot_stock_id
        auxiliar = self.env["stock.location"].create({
            "name": "[PRUEBA] Auxiliar disponibilidad",
            "usage": "internal",
            "location_id": principal.id,
            "company_id": principal.company_id.id,
        })
        producto = self.env["product.product"].create({
            "name": "[PRUEBA] Disponibilidad suministro",
            "default_code": "PRUEBA-SUM-DISP-TEST",
            "is_storable": True,
        })
        quant = self.env["stock.quant"]
        quant._update_available_quantity(producto, principal, 60)
        movimiento = self.env["stock.move"].create({
            "product_id": producto.id,
            "product_uom_qty": 20,
            "product_uom": producto.uom_id.id,
            "location_id": principal.id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            "picking_type_id": almacen.out_type_id.id,
            "company_id": almacen.company_id.id,
        })
        movimiento._action_confirm(merge=False)
        movimiento._action_assign()
        quant._update_available_quantity(producto, auxiliar, 30)

        resultado = self._agente(self.ven).ejecutar_herramienta(
            "consultar_disponibilidad_producto", {"producto": "prueba-sum-disp-test"},
        )
        self.assertTrue(resultado["ok"], resultado["mensaje"])
        filas = {fila[0]: fila[1:] for fila in resultado["datos"]["tabla"]["filas"]}
        self.assertEqual(filas, {
            principal.complete_name: ["60", "20", "40"],
            auxiliar.complete_name: ["30", "0", "30"],
        })

    def test_disponibilidad_producto_restringe_rol(self):
        usuario = new_test_user(self.env, login="sin_rol_disponibilidad", groups="base.group_user")
        resultado = self._agente(usuario).ejecutar_herramienta(
            "consultar_disponibilidad_producto", {"producto": self.producto.name},
        )
        self.assertEqual(resultado["estado"], "sin_permiso")

    def test_chat_disponibilidad_producto(self):
        html, log = self._agente(self.ven).procesar_mensaje(
            f"disponibilidad de {self.producto.name}", canal="prueba",
        )
        self.assertIn("Disponibilidad por ubicación", html)
        self.assertIn("consultar_disponibilidad_producto", log.tools_invoked)
        self.assertEqual(log.agente, "suministro")

    def test_widget_disponibilidad_producto_desde_cotizacion(self):
        self.producto.default_code = "PRUEBA-SUM-WIDGET"
        cotizacion = self.env["sale.order"].create({
            "partner_id": self.proveedor.id,
            "user_id": self.ven.id,
            "order_line": [Command.create({"product_id": self.producto.id, "product_uom_qty": 1})],
        })
        agente = self._agente(self.ven)
        for frase in (
            "disponibilidad de PRUEBA-SUM-WIDGET",
            "disponiibldad de PRUEBA-SUM-WIDGET",
            "¿Cuánto stock libre queda del producto PRUEBA-SUM-WIDGET?",
            f"¿Cuánto stock hay de {self.producto.name}?",
        ):
            with self.subTest(frase=frase):
                res = agente.widget_mensaje(frase, "sale.order", cotizacion.id)
                self.assertEqual(res["resultado"], "ok", res["html"])
                self.assertIn(self.producto.default_code, res["html"])

    def test_chat_pide_datos_sin_ejecutar_comparacion(self):
        html, log = self._agente(self.cmp).procesar_mensaje(
            "¿Puedes comparar proveedores del producto 64?", canal="prueba",
        )
        self.assertIn("cantidad", html)
        self.assertEqual(log.resultado, "ayuda")
        self.assertNotIn("comparar_proveedores", log.tools_invoked or "")

    def test_chat_llm_publica_herramientas_de_suministro_y_puede_volver_a_reglas(self):
        gerente = new_test_user(
            self.env, login="ger_sum_llm", groups="sales_team.group_sale_manager,stock.group_stock_user",
        )
        agente = self._agente(gerente)
        self.producto.default_code = "PRUEBA-SUM-IA"
        ubicacion = self.po.picking_type_id.warehouse_id.lot_stock_id
        self.env["stock.quant"]._update_available_quantity(self.producto, ubicacion, 9)
        herramientas = {
            "consultar_disponibilidad_producto", "consultar_baja_rotacion",
            "diagnosticar_faltantes", "sugerir_reposicion_minimos",
            "priorizar_entregas_en_riesgo", "comparar_proveedores", "proponer_borrador_compra",
        }
        config = {
            "activo": True, "api_key": "clave-ficticia", "model": "gemini-prueba", "proveedor": "gemini",
        }
        llamada = {"name": "consultar_disponibilidad_producto", "args": {"producto": self.producto.default_code}}
        respuestas = [
            {"candidates": [{"content": {"parts": [{"functionCall": llamada}]}}]},
            {"candidates": [{"content": {"parts": [{"text": "Consulté el inventario."}]}}]},
        ]
        with patch.object(type(agente), "_llm_config", return_value=config):
            with patch.object(llm, "_gemini_post", side_effect=respuestas) as simulado:
                html, log = agente.procesar_mensaje("¿En qué ubicaciones tienen libre ese producto?", canal="prueba")
                peticion = simulado.call_args_list[0].args[2]
                declaradas = {spec["name"] for spec in peticion["tools"][0]["functionDeclarations"]}
                self.assertTrue(herramientas <= declaradas)
                self.assertEqual(log.resultado, "ok", html)
                self.assertIn("Consulté el inventario.", html)
                self.assertIn(ubicacion.complete_name, html)
                self.assertIn(llamada["name"], log.tools_invoked)
            with patch.object(llm, "_gemini_post", side_effect=llm.LLMUnavailable("Sin conexión de prueba")):
                html, log = agente.procesar_mensaje("disponiibldad de PRUEBA-SUM-IA", canal="prueba")
                self.assertIn("Disponibilidad por ubicación", html)
                self.assertIn(llamada["name"], log.tools_invoked)
