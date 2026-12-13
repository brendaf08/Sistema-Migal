from odoo.tools import format_amount
"""Pruebas del agente cuentas por cobrar (registro, herramientas, permisos, chat y eventos)."""
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_cobranzas")
class TestAgenteCobranzas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.ven = new_test_user(cls.env, login="ven_cobranzas", groups="sales_team.group_sale_salesman")
        cls.fco = new_test_user(cls.env, login="fco_cobranzas", groups="account.group_account_invoice")
        cls.ger = new_test_user(cls.env, login="ger_cobranzas",
                                groups="sales_team.group_sale_manager,account.group_account_manager")
        cls.sin_rol = new_test_user(cls.env, login="base_cobranzas", groups="base.group_user")

    def agente(self, user):
        return self.env["migal.agente"].with_user(user)

    def test_registrado(self):
        self.assertIn("cobranzas", self.env["migal.agente"]._agentes())
        herramientas = self.env["migal.agente.cobranzas"]._herramientas()
        for nombre, spec in herramientas.items():
            self.assertTrue(spec.get("description"), nombre)
            self.assertEqual(spec["input_schema"]["type"], "object", nombre)
            self.assertFalse(spec["input_schema"].get("additionalProperties", True), nombre)
            self.assertTrue(spec.get("roles"), nombre)
            self.assertTrue(spec.get("reglas"), nombre)

    def test_permiso_por_rol(self):
        res = self.agente(self.sin_rol).ejecutar_herramienta("resumen_cartera", {})
        self.assertEqual(res["estado"], "sin_permiso", "Un usuario sin el rol no puede usar la herramienta")

    def test_chat_reconoce_frase(self):
        html, log = self.agente(self.fco).procesar_mensaje("cartera", canal="prueba")
        self.assertIn("resumen_cartera", log.tools_invoked)
        self.assertEqual(log.agente, "cobranzas")

    def test_situacion_credito_y_cartera(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente prueba cobranzas", "credit_limit": 50})
        producto = self.env["product.product"].create({"name": "[PRUEBA] Producto prueba cobranzas", "list_price": 100})
        factura = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": cliente.id, "invoice_date": self.hoy - timedelta(days=60),
            "invoice_date_due": self.hoy - timedelta(days=45),
            "invoice_line_ids": [Command.create({"product_id": producto.id, "price_unit": 100, "tax_ids": []})]})
        factura.action_post()
        res = self.agente(self.fco).ejecutar_herramienta("consultar_situacion_credito", {"cliente": cliente.name})
        self.assertTrue(
            {"cliente", "deuda_total", "deuda_vencida", "dias_max_vencido", "limite_credito", "excede_limite", "excluir"}
            <= set(res["datos"])
        )
        self.assertTrue(res["datos"]["excede_limite"])
        self.assertTrue(res["datos"]["excluir"])
        self.assertGreaterEqual(res["datos"]["dias_max_vencido"], 45)
        res = self.agente(self.fco).ejecutar_herramienta("resumen_cartera", {})
        self.assertTrue({"por_cobrar", "vencido", "tramos"} <= set(res["datos"]))
        self.assertTrue({"0-30", "31-60", "61-90", "+90"} <= set(res["datos"]["tramos"]))
        self.assertGreater(res["datos"]["vencido"], 0)
        log = self.env["migal.agente.log"].sudo().search([("canal", "=", "evento"), ("input_prompt", "like", "EV-038")],
                                                          order="id desc", limit=1)
        self.assertTrue(log, "Contabilizar una factura de cliente emite EV-038")

    def _crear_documento_prueba(self, cliente, producto, monto, dias_vencimiento, move_type="out_invoice"):
        fecha_vence = self.hoy - timedelta(days=dias_vencimiento)
        fecha_emision = min(fecha_vence - timedelta(days=10), self.hoy - timedelta(days=1))
        documento = self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": cliente.id,
            "invoice_date": fecha_emision,
            "invoice_date_due": fecha_vence,
            "invoice_payment_term_id": False,
            "invoice_line_ids": [Command.create({"product_id": producto.id, "price_unit": monto, "tax_ids": []})],
        })
        documento.action_post()
        return documento

    def test_lista_priorizada_cobranza_calculo_y_orden(self):
        producto = self.env["product.product"].create({"name": "[PRUEBA] Producto prioridad cobranza", "list_price": 100})
        cliente_alta = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Prioridad Alta"})
        cliente_media = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Prioridad Media"})
        cliente_baja = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Prioridad Baja"})
        cliente_vigente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Por Vencer"})
        cliente_nc = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Nota Credito"})

        fac_alta = self._crear_documento_prueba(cliente_alta, producto, 500, 40)       # 500 * 40 = 20000
        fac_media = self._crear_documento_prueba(cliente_media, producto, 1000, 10)    # 1000 * 10 = 10000
        fac_baja = self._crear_documento_prueba(cliente_baja, producto, 100, 50)       # 100 * 50 = 5000
        fac_vigente = self._crear_documento_prueba(cliente_vigente, producto, 2000, -10)
        nota_credito = self._crear_documento_prueba(cliente_nc, producto, 800, 30, move_type="out_refund")

        res = self.agente(self.fco).ejecutar_herramienta("lista_priorizada_cobranza", {"limite": 100})
        self.assertTrue(res["ok"], res["mensaje"])
        self.assertEqual(res["estado"], "alerta")
        self.assertEqual(set(res["reglas"]), {"RN-010", "RN-014"})

        cuentas = res["datos"]["cuentas"]
        puntajes = [c["puntaje_prioridad"] for c in cuentas]
        self.assertEqual(puntajes, sorted(puntajes, reverse=True), "Las cuentas deben ordenarse de mayor a menor puntaje")

        por_doc = {c["documento"]: c for c in cuentas}
        self.assertNotIn(fac_vigente.name, por_doc)
        self.assertNotIn(nota_credito.name, por_doc)
        orden_prueba = [c["documento"] for c in cuentas if c["documento"] in {fac_alta.name, fac_media.name, fac_baja.name}]
        self.assertEqual(orden_prueba, [fac_alta.name, fac_media.name, fac_baja.name])

        self.assertEqual(por_doc[fac_alta.name]["monto_vencido"], 500.0)
        self.assertEqual(por_doc[fac_alta.name]["dias_vencidos"], 40)
        self.assertEqual(por_doc[fac_alta.name]["puntaje_prioridad"], 20000.0)
        self.assertEqual(por_doc[fac_media.name]["puntaje_prioridad"], 10000.0)
        self.assertEqual(por_doc[fac_baja.name]["puntaje_prioridad"], 5000.0)

        resumen = res["datos"]["resumen"]
        self.assertEqual(resumen["cuentas_mostradas"], len(cuentas))
        self.assertGreaterEqual(resumen["total_cuentas"], 3)
        self.assertAlmostEqual(resumen["monto_mostrado"], round(sum(c["monto_vencido"] for c in cuentas), 2))
        self.assertGreaterEqual(resumen["total_vencido"], resumen["monto_mostrado"])
        if resumen["total_cuentas"] == len(cuentas):
            self.assertAlmostEqual(resumen["total_vencido"], resumen["monto_mostrado"])
            self.assertAlmostEqual(resumen["puntaje_total"], round(sum(c["puntaje_prioridad"] for c in cuentas), 2))
        self.assertEqual(
            res["datos"]["tabla"]["columnas"],
            ["#", "Cliente", "Documento", "Vencimiento", "Monto vencido", "Días vencidos", "Puntaje"],
        )
        self.assertEqual(len(res["datos"]["tabla"]["filas"]), len(cuentas))

        res_filtro = self.agente(self.fco).ejecutar_herramienta(
            "lista_priorizada_cobranza", {"dias_minimos": 30, "limite": 100},
        )
        docs_filtro = {c["documento"] for c in res_filtro["datos"]["cuentas"]}
        self.assertIn(fac_alta.name, docs_filtro)
        self.assertIn(fac_baja.name, docs_filtro)
        self.assertNotIn(fac_media.name, docs_filtro)

        res_top2 = self.agente(self.fco).ejecutar_herramienta("lista_priorizada_cobranza", {"limite": 2})
        self.assertEqual(len(res_top2["datos"]["cuentas"]), 2)
        self.assertEqual(res_top2["datos"]["resumen"]["cuentas_mostradas"], 2)
        self.assertGreaterEqual(res_top2["datos"]["resumen"]["total_cuentas"], 3)

        res_invalido = self.agente(self.fco).ejecutar_herramienta(
            "lista_priorizada_cobranza", {"parametro_invalido": 1},
        )
        self.assertFalse(res_invalido["ok"])
        self.assertEqual(res_invalido["estado"], "entrada_invalida")

    def test_lista_priorizada_cobranza_permisos_por_rol(self):
        self.assertTrue(self.agente(self.fco).ejecutar_herramienta("lista_priorizada_cobranza", {})["ok"])
        self.assertTrue(self.agente(self.ger).ejecutar_herramienta("lista_priorizada_cobranza", {})["ok"])
        res_ven = self.agente(self.ven).ejecutar_herramienta("lista_priorizada_cobranza", {})
        self.assertEqual(res_ven["estado"], "sin_permiso")
        res_sin_rol = self.agente(self.sin_rol).ejecutar_herramienta("lista_priorizada_cobranza", {})
        self.assertEqual(res_sin_rol["estado"], "sin_permiso")

    def test_lista_priorizada_cobranza_chat(self):
        html, log = self.agente(self.fco).procesar_mensaje("Lista priorizada de cobranza del día", canal="prueba")
        self.assertIn("lista_priorizada_cobranza", log.tools_invoked)
        self.assertEqual(log.agente, "cobranzas")
        self.assertIn("Lista priorizada de cobranza del día", html)

        html_filtros, log_filtros = self.agente(self.ger).procesar_mensaje(
            "priorizar cobranza top 5 con más de 15 días", canal="prueba",
        )
        self.assertIn("lista_priorizada_cobranza", log_filtros.tools_invoked)
        self.assertEqual(log_filtros.agente, "cobranzas")
        self.assertIn('"limite": 5', log_filtros.tools_invoked)
        self.assertIn('"dias_minimos": 15', log_filtros.tools_invoked)
        self.assertIn("Lista priorizada de cobranza del día", html_filtros)

    def test_borrador_recordatorio_pago_con_deuda(self):
        producto = self.env["product.product"].create({"name": "[PRUEBA] Producto recordatorio", "list_price": 100})
        cliente = self.env["res.partner"].create({
            "name": "[PRUEBA] Cliente Recordatorio Pago",
            "phone": "+51 987 654 321",
        })
        fac_vencida = self._crear_documento_prueba(cliente, producto, 450, 20)
        fac_por_vencer = self._crear_documento_prueba(cliente, producto, 300, -10)

        icp = self.env["ir.config_parameter"].sudo()
        yape_anterior = icp.get_param("migal_agente.pago_yape")
        icp.set_param("migal_agente.pago_yape", "999888777")
        try:
            res = self.agente(self.fco).ejecutar_herramienta(
                "borrador_recordatorio_pago", {"cliente": cliente.name},
            )
        finally:
            icp.set_param("migal_agente.pago_yape", yape_anterior or "")

        self.assertTrue(res["ok"], res["mensaje"])
        self.assertEqual(res["estado"], "alerta")
        self.assertTrue({"RN-010", "RN-014", "RN-022"} <= set(res["reglas"]))
        datos = res["datos"]
        self.assertTrue(datos["requiere_revision_humana"])
        self.assertFalse(datos["envio_automatico"])
        self.assertTrue(datos["tiene_deuda"])
        self.assertEqual(datos["monto_vencido"], 450.0)
        self.assertEqual(datos["monto_por_vencer"], 300.0)
        self.assertEqual(datos["monto_total"], 750.0)
        self.assertIn(cliente.name, datos["borrador"])
        self.assertIn(format_amount(self.env, 450, self.env.company.currency_id), datos["borrador"])
        self.assertIn(fac_vencida.name, datos["borrador"])
        self.assertIn(fac_por_vencer.name, datos["borrador"])
        self.assertIn("999888777", datos["borrador"])

        res_id = self.agente(self.fco).ejecutar_herramienta(
            "borrador_recordatorio_pago",
            {"cliente": str(cliente.id), "tono": "formal", "incluir_detalle": False},
        )
        self.assertTrue(res_id["ok"], res_id["mensaje"])
        self.assertEqual(res_id["datos"]["cliente_id"], cliente.id)
        self.assertEqual(res_id["datos"]["tono"], "formal")
        self.assertNotIn("Detalle de comprobantes", res_id["datos"]["borrador"])

        res_invalido = self.agente(self.fco).ejecutar_herramienta(
            "borrador_recordatorio_pago", {"cliente": cliente.name, "masivo": True},
        )
        self.assertFalse(res_invalido["ok"])
        self.assertEqual(res_invalido["estado"], "entrada_invalida")

    def test_borrador_recordatorio_pago_sin_deuda_y_no_existe(self):
        producto = self.env["product.product"].create({"name": "[PRUEBA] Producto sin deuda", "list_price": 100})
        cliente_al_dia = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Al Dia"})
        cliente_preventivo = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Solo Por Vencer"})
        self._crear_documento_prueba(cliente_preventivo, producto, 200, -5)

        res_al_dia = self.agente(self.fco).ejecutar_herramienta(
            "borrador_recordatorio_pago", {"cliente": cliente_al_dia.name},
        )
        self.assertTrue(res_al_dia["ok"], res_al_dia["mensaje"])
        self.assertEqual(res_al_dia["estado"], "ok")
        self.assertFalse(res_al_dia["datos"]["tiene_deuda"])
        self.assertEqual(res_al_dia["datos"]["borrador"], "")
        self.assertTrue(res_al_dia["datos"]["requiere_revision_humana"])
        self.assertFalse(res_al_dia["datos"]["envio_automatico"])

        res_sin_vencida = self.agente(self.fco).ejecutar_herramienta(
            "borrador_recordatorio_pago", {"cliente": cliente_preventivo.name, "incluir_por_vencer": False},
        )
        self.assertTrue(res_sin_vencida["ok"])
        self.assertFalse(res_sin_vencida["datos"]["tiene_deuda"])
        self.assertEqual(res_sin_vencida["datos"]["borrador"], "")

        res_no_existe = self.agente(self.fco).ejecutar_herramienta(
            "borrador_recordatorio_pago", {"cliente": "[PRUEBA] Cliente Que No Existe 999"},
        )
        self.assertFalse(res_no_existe["ok"])
        self.assertEqual(res_no_existe["estado"], "error")
        self.assertTrue(res_no_existe["datos"]["requiere_revision_humana"])
        self.assertFalse(res_no_existe["datos"]["envio_automatico"])

    def test_borrador_recordatorio_pago_permisos_por_rol(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Permisos Recordatorio"})
        self.assertTrue(
            self.agente(self.fco).ejecutar_herramienta("borrador_recordatorio_pago", {"cliente": cliente.name})["ok"]
        )
        self.assertTrue(
            self.agente(self.ger).ejecutar_herramienta("borrador_recordatorio_pago", {"cliente": cliente.name})["ok"]
        )
        res_ven = self.agente(self.ven).ejecutar_herramienta(
            "borrador_recordatorio_pago", {"cliente": cliente.name},
        )
        self.assertEqual(res_ven["estado"], "sin_permiso")
        res_sin_rol = self.agente(self.sin_rol).ejecutar_herramienta(
            "borrador_recordatorio_pago", {"cliente": cliente.name},
        )
        self.assertEqual(res_sin_rol["estado"], "sin_permiso")

    def test_borrador_recordatorio_pago_chat(self):
        producto = self.env["product.product"].create({"name": "[PRUEBA] Producto chat recordatorio", "list_price": 100})
        cliente = self.env["res.partner"].create({
            "name": "[PRUEBA] Cliente Chat Recordatorio",
            "phone": "+51 912 345 678",
        })
        self._crear_documento_prueba(cliente, producto, 250, 15)

        html, log = self.agente(self.fco).procesar_mensaje(
            "Borrador de recordatorio de pago para %s" % cliente.name, canal="prueba",
        )
        self.assertIn("borrador_recordatorio_pago", log.tools_invoked)
        self.assertEqual(log.agente, "cobranzas")
        self.assertIn("Borrador de recordatorio", html)
        self.assertIn(format_amount(self.env, 250, self.env.company.currency_id), html)

        _html_masivo, log_masivo = self.agente(self.fco).procesar_mensaje(
            "enviar recordatorio de pago a todos los clientes", canal="prueba",
        )
        self.assertEqual(log_masivo.resultado, "bloqueado")
        self.assertIn("RN-022", log_masivo.rule_triggered)

    def test_ev018_vendedor_sin_acceso_contable_escala_a_finanzas(self):
        """Si quien confirma no lee datos contables, el control RN-004 no se omite en silencio."""
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Revision Pendiente", "credit_limit": 1000.0})
        payload = {"orden": "[PRUEBA] S99002", "cliente": cliente.name, "monto": 500.0, "lineas": []}
        agente = self.env["migal.agente.cobranzas"].with_user(self.ven)
        with patch.object(type(agente), "consultar_situacion_credito", side_effect=AccessError("sin acceso")):
            res = agente._al_confirmarse_venta(payload)
        self.assertEqual(res["estado"], "alerta")
        self.assertEqual(res["escalar_a"], ["FCO", "GER"])
        self.assertEqual(res["reglas"], ["RN-004"])
        self.assertTrue(res["datos"]["evaluacion_pendiente"])
        self.assertFalse(res["datos"]["excede_limite"])
        self.assertNotIn("1,000", res["mensaje"], "No se revela el límite de crédito al vendedor")
        log = self.env["migal.agente.log"].sudo().search([
            ("agente", "=", "cobranzas"), ("canal", "=", "evento"), ("escalation_flag", "=", True),
            ("input_prompt", "ilike", "S99002")], limit=1)
        self.assertTrue(log, "La revisión pendiente queda en la bitácora escalada a Finanzas y Gerencia")
        self.assertEqual(set(log.escalated_to.split(",")), {"FCO", "GER"})

    def test_ev018_alerta_si_supera_limite_credito(self):
        producto = self.env["product.product"].create({"name": "[PRUEBA] Producto EV-018", "list_price": 100})
        cliente = self.env["res.partner"].create({
            "name": "[PRUEBA] Cliente Limite Excedido",
            "credit_limit": 1000.0,
        })
        self._crear_documento_prueba(cliente, producto, 700, 10)

        payload = {
            "orden": "[PRUEBA] S99001",
            "cliente": cliente.name,
            "monto": 500.0,
            "lineas": [{"producto": producto.display_name, "cantidad": 5}],
        }
        recibieron = self.agente(self.fco).emitir("EV-018", payload, desde="ventas")
        self.assertIn("cobranzas", recibieron)

        log = self.env["migal.agente.log"].sudo().search([
            ("agente", "=", "cobranzas"),
            ("canal", "=", "evento"),
            ("escalation_flag", "=", True),
            ("res_model", "=", "res.partner"),
            ("res_id", "=", cliente.id),
        ], order="id desc", limit=1)
        self.assertTrue(log, "Debe registrarse alerta escalada a FCO y GER al superar el límite")
        self.assertEqual(log.rule_triggered, "RN-004")
        self.assertEqual(set(log.escalated_to.split(",")), {"FCO", "GER"})
        for esperado in (cliente.name, "[PRUEBA] S99001", "S/ 700.00", "S/ 500.00", "S/ 1,200.00", "S/ 1,000.00", "S/ 200.00"):
            self.assertIn(esperado, log.output_response)

        res = self.env["migal.agente.cobranzas"].with_user(self.fco)._al_confirmarse_venta(payload)
        self.assertTrue(res["ok"])
        self.assertEqual(res["estado"], "alerta")
        self.assertEqual(res["reglas"], ["RN-004"])
        self.assertEqual(res["escalar_a"], ["FCO", "GER"])
        datos = res["datos"]
        self.assertTrue(datos["excede_limite"])
        self.assertEqual(datos["deuda_actual"], 700.0)
        self.assertEqual(datos["monto_venta"], 500.0)
        self.assertEqual(datos["total_proyectado"], 1200.0)
        self.assertEqual(datos["limite_credito"], 1000.0)
        self.assertEqual(datos["exceso"], 200.0)

    def test_ev018_sin_alerta_dentro_del_limite(self):
        producto = self.env["product.product"].create({"name": "[PRUEBA] Producto EV-018 ok", "list_price": 100})
        cliente = self.env["res.partner"].create({
            "name": "[PRUEBA] Cliente Dentro Limite",
            "credit_limit": 1500.0,
        })
        self._crear_documento_prueba(cliente, producto, 400, 10)

        payload = {
            "orden": "[PRUEBA] S99002",
            "cliente": cliente.name,
            "monto": 600.0,
            "lineas": [{"producto": producto.display_name, "cantidad": 6}],
        }
        recibieron = self.agente(self.fco).emitir("EV-018", payload, desde="ventas")
        self.assertIn("cobranzas", recibieron)

        alertas = self.env["migal.agente.log"].sudo().search_count([
            ("agente", "=", "cobranzas"),
            ("canal", "=", "evento"),
            ("escalation_flag", "=", True),
            ("res_model", "=", "res.partner"),
            ("res_id", "=", cliente.id),
        ])
        self.assertEqual(alertas, 0, "No debe generarse alerta cuando está dentro del límite de crédito")

        res = self.env["migal.agente.cobranzas"].with_user(self.fco)._al_confirmarse_venta(payload)
        self.assertTrue(res["ok"])
        self.assertEqual(res["estado"], "ok")
        self.assertFalse(res["datos"]["excede_limite"])
        self.assertEqual(res["datos"]["exceso"], 0.0)
        self.assertEqual(res["datos"]["total_proyectado"], 1000.0)

        cliente_sin_limite = self.env["res.partner"].create({
            "name": "[PRUEBA] Cliente Sin Limite",
            "credit_limit": 0.0,
        })
        res_sin_limite = self.env["migal.agente.cobranzas"].with_user(self.fco)._al_confirmarse_venta({
            "orden": "[PRUEBA] S99003",
            "cliente": cliente_sin_limite.name,
            "monto": 300.0,
        })
        self.assertTrue(res_sin_limite["ok"])
        self.assertEqual(res_sin_limite["estado"], "ok")
        self.assertFalse(res_sin_limite["datos"]["excede_limite"])

    def test_ev058_registra_observacion_contable_completa(self):
        producto = self.env["product.product"].create({"name": "[PRUEBA] Producto EV-058", "list_price": 100})
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Observacion Contable"})
        factura = self._crear_documento_prueba(cliente, producto, 350, 15)

        payload = {
            "tipo": "diferencia_saldo",
            "documento": factura.name,
            "detalle": "Diferencia entre cobro reportado y saldo en cuenta por cobrar.",
            "monto": 120.50,
            "referencia": "[PRUEBA] REF-CONTA-01",
            "fecha": fields.Date.to_string(self.hoy),
            "origen": "contabilidad",
        }
        recibieron = self.agente(self.fco).emitir("EV-058", payload, desde="contabilidad")
        self.assertIn("cobranzas", recibieron)

        log = self.env["migal.agente.log"].sudo().search([
            ("agente", "=", "cobranzas"),
            ("canal", "=", "evento"),
            ("input_prompt", "like", "EV-058"),
            ("res_model", "=", "res.partner"),
            ("res_id", "=", cliente.id),
        ], order="id desc", limit=1)
        self.assertTrue(log, "Debe registrarse la observación contable en la bitácora del agente")
        self.assertTrue(log.escalation_flag)
        self.assertEqual(set(log.escalated_to.split(",")), {"FCO", "GER"})
        self.assertTrue({"RN-010", "RN-014", "CT-004"} <= set(log.rule_triggered.split(",")))
        for esperado in (
            factura.name,
            cliente.name,
            "diferencia_saldo",
            "S/ 120.50",
            "[PRUEBA] REF-CONTA-01",
            "Diferencia entre cobro reportado",
        ):
            self.assertIn(esperado, log.output_response)

        self.assertEqual(factura.payment_state, "not_paid")
        self.assertEqual(factura.amount_residual, 350.0)

        res = self.env["migal.agente.cobranzas"].with_user(self.fco)._al_detectarse_inconsistencia(payload)
        self.assertTrue(res["ok"])
        self.assertEqual(res["estado"], "alerta")
        datos = res["datos"]
        self.assertEqual(datos["documento"], factura.name)
        self.assertEqual(datos["cliente"], cliente.display_name)
        self.assertEqual(datos["monto"], 120.5)
        self.assertFalse(datos["ajuste_automatico"])
        self.assertFalse(datos["payload_incompleto"])

    def test_ev058_maneja_payload_incompleto_sin_errores(self):
        recibieron = self.agente(self.fco).emitir(
            "EV-058", {"documento": "[PRUEBA] DOC-PARCIAL", "monto": "no_numerico"}, desde="contabilidad",
        )
        self.assertIn("cobranzas", recibieron)

        log = self.env["migal.agente.log"].sudo().search([
            ("agente", "=", "cobranzas"),
            ("canal", "=", "evento"),
            ("input_prompt", "like", "[PRUEBA] DOC-PARCIAL"),
        ], order="id desc", limit=1)
        self.assertTrue(log, "Un payload incompleto igual debe quedar registrado sin romper la ejecución")

        agente = self.env["migal.agente.cobranzas"].with_user(self.fco)
        for entrada in ({}, None):
            res = agente._al_detectarse_inconsistencia(entrada)
            self.assertTrue(res["ok"])
            self.assertEqual(res["estado"], "alerta")
            self.assertTrue(res["datos"]["payload_incompleto"])
            self.assertFalse(res["datos"]["ajuste_automatico"])
            self.assertIsNone(res["datos"]["monto"])
            self.assertTrue(any("incompletos" in aviso for aviso in res["avisos"]))

    def test_ev018_resuelve_cliente_si_situacion_omite_res_id(self):
        cliente = self.env["res.partner"].create({
            "name": "[PRUEBA] Cliente Sin ResId",
            "credit_limit": 1000.0,
        })
        respuesta_sin_res_id = {
            "ok": True,
            "estado": "ok",
            "titulo": "Saldo comercial del cliente",
            "mensaje": "Saldo por órdenes confirmadas: S/ 700.00; vencido: S/ 700.00.",
            "datos": {
                "cliente": cliente.display_name,
                "deuda_total": 700.0,
                "deuda_vencida": 700.0,
                "limite_credito": 1000.0,
                "excede_limite": False,
                "excluir": False,
            },
        }
        payload = {
            "orden": "[PRUEBA] S99004",
            "cliente": cliente.name,
            "monto": 500.0,
        }
        modelo_cls = type(self.env["migal.agente.cobranzas"])
        with patch.object(modelo_cls, "consultar_situacion_credito", return_value=respuesta_sin_res_id):
            recibieron = self.agente(self.fco).emitir("EV-018", payload, desde="ventas")
            self.assertIn("cobranzas", recibieron)
            res = self.env["migal.agente.cobranzas"].with_user(self.fco)._al_confirmarse_venta(payload)

        self.assertTrue(res["ok"])
        self.assertEqual(res["estado"], "alerta")
        self.assertEqual(res["res_model"], "res.partner")
        self.assertEqual(res["res_id"], cliente.id)
        self.assertEqual(res["datos"]["cliente_id"], cliente.id)

        log = self.env["migal.agente.log"].sudo().search([
            ("agente", "=", "cobranzas"),
            ("canal", "=", "evento"),
            ("escalation_flag", "=", True),
            ("res_model", "=", "res.partner"),
            ("res_id", "=", cliente.id),
        ], order="id desc", limit=1)
        self.assertTrue(
            log,
            "Debe resolver el cliente y registrar res_model/res_id aunque consultar_situacion_credito omita res_id",
        )
