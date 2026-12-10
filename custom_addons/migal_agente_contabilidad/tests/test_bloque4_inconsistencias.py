"""Pruebas del Bloque 4: detección de inconsistencias y emisión idempotente de EV-058.

Solo se emite para hallazgos verificados. Anticipos, aplicaciones parciales y casos no
verificables se informan, pero no se emiten. El agente no modifica registros contables.
"""
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_contabilidad")
class TestContabilidadInconsistencias(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.fco = new_test_user(cls.env, login="fco_inc_cont", groups="account.group_account_invoice")
        cls.ger = new_test_user(
            cls.env, login="ger_inc_cont",
            groups="sales_team.group_sale_manager,account.group_account_manager",
        )
        cls.ven = new_test_user(cls.env, login="ven_inc_cont", groups="sales_team.group_sale_salesman")
        cls.sin_rol = new_test_user(cls.env, login="base_inc_cont", groups="base.group_user")
        producto_vals = {"name": "[PRUEBA] Producto inconsistencias", "type": "consu"}
        if "is_storable" in cls.env["product.product"]._fields:
            producto_vals["is_storable"] = True
        cls.producto = cls.env["product.product"].create(producto_vals)

    def agente(self, user):
        return self.env["migal.agente"].with_user(user)

    def _asignar_documento_latam(self, factura):
        if "l10n_latam_document_number" not in factura._fields:
            return
        if not factura.l10n_latam_use_documents:
            return
        seq = getattr(self, "_latam_seq", 0) + 1
        self._latam_seq = seq
        factura.l10n_latam_document_number = "F001-%08d" % seq

    def _crear_oc(self, proveedor, precio=100.0):
        if "purchase.order" not in self.env:
            self.skipTest("purchase no está instalado.")
        oc = self.env["purchase.order"].create({
            "partner_id": proveedor.id,
            "company_id": self.env.company.id,
            "order_line": [Command.create({
                "product_id": self.producto.id,
                "name": "[PRUEBA] Línea OC",
                "product_qty": 1,
                "price_unit": precio,
                "date_planned": self.hoy,
            })],
        })
        oc.button_confirm()
        return oc

    def _crear_factura_proveedor(self, proveedor, precio, *, purchase_line=None, posted=True):
        linea = {
            "product_id": self.producto.id,
            "name": "[PRUEBA] Línea factura proveedor",
            "price_unit": precio,
            "quantity": 1.0,
            "tax_ids": [Command.clear()],
        }
        if purchase_line:
            linea["purchase_line_id"] = purchase_line.id
        factura = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": proveedor.id,
            "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create(linea)],
        })
        self._asignar_documento_latam(factura)
        if posted:
            factura.action_post()
        return factura

    def _diario_banco(self):
        return self.env["account.journal"].search([
            ("type", "in", ("bank", "cash")), ("company_id", "=", self.env.company.id)], limit=1)

    def _crear_pago(self, partner, monto, *, tipo="inbound", partner_type="customer", memo=False):
        diario = self._diario_banco()
        if not diario:
            self.skipTest("No hay diario de banco/caja.")
        metodo = (
            diario.inbound_payment_method_line_ids[:1]
            if tipo == "inbound" else diario.outbound_payment_method_line_ids[:1]
        )
        vals = {
            "payment_type": tipo,
            "partner_type": partner_type,
            "partner_id": partner.id,
            "journal_id": diario.id,
            "amount": monto,
            "date": self.hoy,
            "company_id": self.env.company.id,
        }
        if memo:
            vals["memo"] = memo
        if metodo:
            vals["payment_method_line_id"] = metodo.id
        pago = self.env["account.payment"].create(vals)
        pago.action_post()
        return pago

    def _hallazgo(self, res, tipo, documento):
        return next(
            (h for h in res["datos"]["hallazgos"]
             if h["tipo"] == tipo and h["documento"] == documento),
            None,
        )

    def _patch_emitir(self, entregados):
        AgenteCont = type(self.env["migal.agente.contabilidad"])
        return patch.object(AgenteCont, "_emitir", return_value=entregados)

    # ------------------------------------------------------------------
    def test_factura_sin_recepcion_emite_una_vez(self):
        if "purchase.order" not in self.env or "receipt_status" not in self.env["purchase.order"]._fields:
            self.skipTest("purchase_stock no está disponible para verificar recepciones.")
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Sin Recepción"})
        oc = self._crear_oc(proveedor, precio=100.0)
        factura = self._crear_factura_proveedor(proveedor, 100.0, purchase_line=oc.order_line[0])
        self.assertIn(oc.receipt_status, ("pending", "partial"))

        Emision = self.env["migal.contabilidad.inconsistencia.emision"]
        with self._patch_emitir(["cobranzas", "pagos"]):
            res1 = self.agente(self.fco).ejecutar_herramienta("detectar_inconsistencias", {"emitir": True})
        h1 = self._hallazgo(res1, "factura_sin_recepcion", factura.name)
        self.assertTrue(h1["emitido"], "El hallazgo verificado debe emitirse")
        self.assertEqual(Emision.search_count([
            ("company_id", "=", self.env.company.id),
            ("tipo", "=", "factura_sin_recepcion"),
            ("documento", "=", factura.name),
        ]), 1)

        with self._patch_emitir(["cobranzas", "pagos"]):
            res2 = self.agente(self.fco).ejecutar_herramienta("detectar_inconsistencias", {"emitir": True})
        h2 = self._hallazgo(res2, "factura_sin_recepcion", factura.name)
        self.assertTrue(h2["ya_emitido"])
        self.assertFalse(h2["emitido"])
        self.assertEqual(Emision.search_count([
            ("company_id", "=", self.env.company.id),
            ("tipo", "=", "factura_sin_recepcion"),
            ("documento", "=", factura.name),
        ]), 1, "La emisión debe ser idempotente")

    def test_pago_con_referencia_sin_conciliar_emite_y_anticipo_no(self):
        if "reconciled_invoice_ids" not in self.env["account.payment"]._fields:
            self.skipTest("account.payment no expone reconciled_invoice_ids.")
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Pago Sin Factura"})
        factura = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cliente.id,
            "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({
                "product_id": self.producto.id,
                "name": "[PRUEBA] Línea venta",
                "price_unit": 200.0,
                "quantity": 1.0,
                "tax_ids": [Command.clear()],
            })],
        })
        factura.action_post()
        pago_ref = self._crear_pago(cliente, 200.0, memo=factura.name)
        pago_anticipo = self._crear_pago(cliente, 50.0, memo="[PRUEBA] Anticipo sin referencia")

        with self._patch_emitir(["cobranzas", "pagos"]):
            res = self.agente(self.fco).ejecutar_herramienta("detectar_inconsistencias", {})

        h_ref = self._hallazgo(res, "pago_sin_factura", pago_ref.name)
        self.assertIsNotNone(h_ref)
        self.assertTrue(h_ref["verificado"])
        self.assertTrue(h_ref["emitido"])

        h_ant = self._hallazgo(res, "pago_sin_factura", pago_anticipo.name)
        self.assertIsNotNone(h_ant)
        self.assertFalse(h_ant["verificado"], "Un anticipo no es una inconsistencia verificada")
        self.assertFalse(h_ant["emitido"])

    def test_monto_distinto_de_la_orden_se_detecta_y_no_se_modifica(self):
        if "purchase.order" not in self.env:
            self.skipTest("purchase no está instalado.")
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Monto OC"})
        oc = self._crear_oc(proveedor, precio=100.0)
        factura = self._crear_factura_proveedor(proveedor, 150.0, purchase_line=oc.order_line[0])
        estado_antes = (factura.state, factura.amount_total)
        oc_estado_antes = oc.state

        with self._patch_emitir(["cobranzas", "pagos"]):
            res = self.agente(self.fco).ejecutar_herramienta("detectar_inconsistencias", {})

        hallazgo = self._hallazgo(res, "monto_no_cuadra", factura.name)
        self.assertIsNotNone(hallazgo)
        self.assertTrue(hallazgo["verificado"])
        self.assertTrue(hallazgo["emitido"])

        factura.invalidate_recordset()
        oc.invalidate_recordset()
        self.assertEqual((factura.state, factura.amount_total), estado_antes)
        self.assertEqual(oc.state, oc_estado_antes)

    def test_emitir_desactivado_y_sin_receptores_no_registra(self):
        # Hallazgo verificable independiente de purchase: pago con referencia a factura
        # publicado pero no conciliado (pago_sin_factura). Conserva la intención original:
        # emitir=False no registra; sin receptores no bloquea ni crea registro falso.
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Sin Receptor"})
        factura = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cliente.id,
            "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({
                "product_id": self.producto.id,
                "name": "[PRUEBA] Línea venta",
                "price_unit": 120.0,
                "quantity": 1.0,
                "tax_ids": [Command.clear()],
            })],
        })
        factura.action_post()
        pago = self._crear_pago(cliente, 120.0, memo=factura.name)
        Emision = self.env["migal.contabilidad.inconsistencia.emision"]

        with self._patch_emitir(["cobranzas", "pagos"]):
            res_sin = self.agente(self.fco).ejecutar_herramienta(
                "detectar_inconsistencias", {"emitir": False})
        h_sin = self._hallazgo(res_sin, "pago_sin_factura", pago.name)
        self.assertIsNotNone(h_sin)
        self.assertTrue(h_sin["verificado"])
        self.assertFalse(h_sin["emitido"])
        self.assertFalse(h_sin["ya_emitido"])
        self.assertIn("desactivada", (h_sin["motivo_no_emitido"] or "").lower())

        with self._patch_emitir([]):
            res_sr = self.agente(self.fco).ejecutar_herramienta("detectar_inconsistencias", {})
        h_sr = self._hallazgo(res_sr, "pago_sin_factura", pago.name)
        self.assertIsNotNone(h_sr)
        self.assertTrue(h_sr["verificado"])
        self.assertFalse(h_sr["emitido"])
        self.assertIn("receptor", (h_sr["motivo_no_emitido"] or "").lower())
        self.assertEqual(Emision.search_count([
            ("company_id", "=", self.env.company.id),
            ("tipo", "=", "pago_sin_factura"),
            ("documento", "=", pago.name),
        ]), 0)

    def test_permisos_chat_y_validacion_de_dias(self):
        self.assertEqual(
            self.agente(self.sin_rol).ejecutar_herramienta("detectar_inconsistencias", {})["estado"],
            "sin_permiso",
        )
        self.assertEqual(
            self.agente(self.ven).ejecutar_herramienta("detectar_inconsistencias", {})["estado"],
            "sin_permiso",
        )
        self.assertTrue(self.agente(self.ger).ejecutar_herramienta("detectar_inconsistencias", {})["ok"])

        for dias in (0, -1, 400):
            res = self.agente(self.fco).ejecutar_herramienta("detectar_inconsistencias", {"dias": dias})
            self.assertFalse(res["ok"])
            self.assertEqual(res["estado"], "entrada_invalida")

        # El validador actual del núcleo coacciona integer con int(value);
        # por eso 2.5 se normaliza a 2 y debe resolverse como ejecución normal.
        res_float = self.agente(self.fco).ejecutar_herramienta(
            "detectar_inconsistencias", {"dias": 2.5}
        )
        self.assertTrue(res_float["ok"])
        self.assertIn(
            res_float["estado"],
            ("ok", "alerta", "sin_resultados"),
        )

        for frase in ("detectar inconsistencias", "pagos sin factura", "montos que no cuadran"):
            _html, log = self.agente(self.fco).procesar_mensaje(frase, canal="prueba")
            self.assertIn("detectar_inconsistencias", log.tools_invoked)
            self.assertEqual(log.agente, "contabilidad")

    # ------------------------------------------------------------------
    # H4: idempotencia y robustez de EV-058 (diseño create-only aprobado)
    # ------------------------------------------------------------------
    def _hallazgo_manual(self, registro, tipo="factura_sin_recepcion", detalle="Detalle [PRUEBA]"):
        return {
            "tipo": tipo,
            "tipo_etiqueta": tipo,
            "documento": registro.name or ("#%s" % registro.id),
            "tercero": registro.partner_id.display_name if registro.partner_id else "Sin tercero",
            "detalle": detalle,
            "monto": 10.0,
            "moneda": "PEN",
            "verificado": True,
            "motivo_no_emitido": None,
            "res_model": registro._name,
            "res_id": registro.id,
            "emitido": False,
            "ya_emitido": False,
            "receptores": "",
        }

    def test_ev058_emision_exitosa_registra_entregado(self):
        partner = self.env["res.partner"].create({"name": "[PRUEBA] EV058 OK"})
        factura = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": partner.id, "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({"name": "[PRUEBA]", "price_unit": 10, "quantity": 1})],
        })
        self._asignar_documento_latam(factura)
        factura.action_post()
        agente = self.env["migal.agente.contabilidad"].with_user(self.fco)
        hallazgo = self._hallazgo_manual(factura)
        with self._patch_emitir(["cobranzas"]):
            emitido = agente._emitir_hallazgo(self.env.company, hallazgo, emitir=True)
        self.assertTrue(emitido)
        self.assertTrue(hallazgo["emitido"])
        Emision = self.env["migal.contabilidad.inconsistencia.emision"]
        clave = Emision._calcular_clave(self.env.company.id, hallazgo["tipo"], hallazgo["documento"], factura._name, factura.id)
        reg = Emision._obtener_emision(self.env.company.id, clave)
        self.assertEqual(reg.estado, "entregado")
        self.assertIn("cobranzas", reg.receptores)

    def test_ev058_sin_receptores_no_bloquea_reintento(self):
        partner = self.env["res.partner"].create({"name": "[PRUEBA] EV058 sin receptor"})
        factura = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": partner.id, "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({"name": "[PRUEBA]", "price_unit": 10, "quantity": 1})],
        })
        self._asignar_documento_latam(factura)
        factura.action_post()
        agente = self.env["migal.agente.contabilidad"].with_user(self.fco)
        hallazgo = self._hallazgo_manual(factura, tipo="pago_sin_factura")
        with self._patch_emitir([]):
            emitido = agente._emitir_hallazgo(self.env.company, hallazgo, emitir=True)
        self.assertFalse(emitido)
        Emision = self.env["migal.contabilidad.inconsistencia.emision"]
        clave = Emision._calcular_clave(self.env.company.id, hallazgo["tipo"], hallazgo["documento"], factura._name, factura.id)
        self.assertFalse(Emision._obtener_emision(self.env.company.id, clave))

        hallazgo2 = self._hallazgo_manual(factura, tipo="pago_sin_factura")
        with self._patch_emitir(["pagos"]):
            emitido2 = agente._emitir_hallazgo(self.env.company, hallazgo2, emitir=True)
        self.assertTrue(emitido2)
        reg = Emision._obtener_emision(self.env.company.id, clave)
        self.assertEqual(reg.estado, "entregado")

    def test_ev058_fallo_antes_de_entregar_permite_reintento(self):
        partner = self.env["res.partner"].create({"name": "[PRUEBA] EV058 fallo antes"})
        factura = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": partner.id, "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({"name": "[PRUEBA]", "price_unit": 10, "quantity": 1})],
        })
        self._asignar_documento_latam(factura)
        factura.action_post()
        agente = self.env["migal.agente.contabilidad"].with_user(self.fco)
        hallazgo = self._hallazgo_manual(factura, tipo="monto_no_cuadra")
        with patch.object(type(agente), "_emitir", side_effect=RuntimeError("emit_fail")):
            emitido = agente._emitir_hallazgo(self.env.company, hallazgo, emitir=True)
        self.assertFalse(emitido)
        Emision = self.env["migal.contabilidad.inconsistencia.emision"]
        clave = Emision._calcular_clave(self.env.company.id, hallazgo["tipo"], hallazgo["documento"], factura._name, factura.id)
        self.assertFalse(Emision._obtener_emision(self.env.company.id, clave))

        hallazgo2 = self._hallazgo_manual(factura, tipo="monto_no_cuadra")
        with self._patch_emitir(["cobranzas"]):
            emitido2 = agente._emitir_hallazgo(self.env.company, hallazgo2, emitir=True)
        self.assertTrue(emitido2)
        reg = Emision._obtener_emision(self.env.company.id, clave)
        self.assertEqual(reg.estado, "entregado")

    def test_ev058_fallo_post_entrega_no_bloquea_reintento(self):
        partner = self.env["res.partner"].create({"name": "[PRUEBA] EV058 post entrega"})
        factura = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": partner.id, "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({"name": "[PRUEBA]", "price_unit": 10, "quantity": 1})],
        })
        self._asignar_documento_latam(factura)
        factura.action_post()
        agente = self.env["migal.agente.contabilidad"].with_user(self.fco)
        hallazgo = self._hallazgo_manual(factura, tipo="factura_sin_recepcion", detalle="Post [PRUEBA]")
        EmisionModel = type(self.env["migal.contabilidad.inconsistencia.emision"])
        create_real = EmisionModel.create

        def create_falla(self_rec, vals_list):
            # simula caída antes de confirmar registro de entrega
            raise RuntimeError("create_fail")

        with self._patch_emitir(["cobranzas", "pagos"]):
            with patch.object(EmisionModel, "create", new=create_falla):
                emitido = agente._emitir_hallazgo(self.env.company, hallazgo, emitir=True)
        self.assertFalse(emitido)
        Emision = self.env["migal.contabilidad.inconsistencia.emision"]
        clave = Emision._calcular_clave(self.env.company.id, hallazgo["tipo"], hallazgo["documento"], factura._name, factura.id)
        # Sin registro bloqueante; siguiente detección puede reintentar (at-least-once).
        self.assertFalse(Emision._obtener_emision(self.env.company.id, clave))

    def test_ev058_reintento_existente_no_duplica(self):
        partner = self.env["res.partner"].create({"name": "[PRUEBA] EV058 reintento"})
        factura = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": partner.id, "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({"name": "[PRUEBA]", "price_unit": 10, "quantity": 1})],
        })
        self._asignar_documento_latam(factura)
        factura.action_post()
        agente = self.env["migal.agente.contabilidad"].with_user(self.fco)
        hallazgo = self._hallazgo_manual(factura, tipo="pago_sin_factura", detalle="Reintento [PRUEBA]")
        with self._patch_emitir(["cobranzas"]) as emitir:
            emitido1 = agente._emitir_hallazgo(self.env.company, dict(hallazgo), emitir=True)
            hallazgo2 = self._hallazgo_manual(factura, tipo="pago_sin_factura", detalle="Reintento [PRUEBA]")
            emitido2 = agente._emitir_hallazgo(self.env.company, hallazgo2, emitir=True)
        self.assertTrue(emitido1)
        self.assertFalse(emitido2)
        self.assertTrue(hallazgo2["ya_emitido"])
        self.assertEqual(emitir.call_count, 1)

    def test_ev058_concurrencia_misma_clave_no_duplica(self):
        partner = self.env["res.partner"].create({"name": "[PRUEBA] EV058 concurrencia"})
        factura = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": partner.id, "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({"name": "[PRUEBA]", "price_unit": 10, "quantity": 1})],
        })
        self._asignar_documento_latam(factura)
        factura.action_post()
        agente = self.env["migal.agente.contabilidad"].with_user(self.fco)
        Emision = self.env["migal.contabilidad.inconsistencia.emision"]
        clave = Emision._calcular_clave(self.env.company.id, "factura_sin_recepcion", factura.name, factura._name, factura.id)
        sentinel = __import__("odoo.addons.migal_agente_contabilidad.models.movimiento_evento", fromlist=["_INTERNAL_EMISION_SENTINEL"])._INTERNAL_EMISION_SENTINEL
        existente = self.env["migal.contabilidad.inconsistencia.emision"].with_context(
            _migal_cont_emision_internal=sentinel
        ).create({
            "company_id": self.env.company.id,
            "tipo": "factura_sin_recepcion",
            "documento": factura.name,
            "detalle": "Ya emitido [PRUEBA]",
            "estado": "entregado",
            "receptores": "cobranzas",
            "res_model": factura._name,
            "res_id": factura.id,
            "clave_idempotencia": clave,
        })
        self.assertTrue(existente)
        hallazgo = self._hallazgo_manual(factura, tipo="factura_sin_recepcion")
        with self._patch_emitir(["cobranzas"]) as emitir:
            emitido = agente._emitir_hallazgo(self.env.company, hallazgo, emitir=True)
        self.assertFalse(emitido)
        self.assertTrue(hallazgo["ya_emitido"])
        emitir.assert_not_called()

    def test_ev058_rpc_directo_rechazado(self):
        Emision = self.env["migal.contabilidad.inconsistencia.emision"].with_user(self.fco)
        with self.assertRaises(AccessError):
            Emision.create({
                "company_id": self.env.company.id,
                "tipo": "factura_sin_recepcion",
                "documento": "[PRUEBA] FAKE",
                "detalle": "No debería crearse",
                "estado": "entregado",
                "receptores": "cobranzas",
                "res_model": "account.move",
                "res_id": 1,
                "clave_idempotencia": "x" * 64,
            })
        sentinel = __import__("odoo.addons.migal_agente_contabilidad.models.movimiento_evento", fromlist=["_INTERNAL_EMISION_SENTINEL"])._INTERNAL_EMISION_SENTINEL
        reg = self.env["migal.contabilidad.inconsistencia.emision"].with_context(
            _migal_cont_emision_internal=sentinel
        ).create({
            "company_id": self.env.company.id,
            "tipo": "pago_sin_factura",
            "documento": "[PRUEBA] EMISION",
            "detalle": "Detalle",
            "estado": "entregado",
            "receptores": "cobranzas",
            "res_model": "account.move",
            "res_id": 1,
            "clave_idempotencia": "y" * 64,
        })
        with self.assertRaises(AccessError):
            reg.with_user(self.fco).write({"detalle": "cambio"})
        with self.assertRaises(AccessError):
            reg.with_user(self.fco).unlink()
