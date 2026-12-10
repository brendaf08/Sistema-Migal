"""Pruebas del Bloque 2: conciliación bancaria asistida (propuestas sin modificación contable)."""
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_contabilidad")
class TestContabilidadConciliacionBancaria(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.fco = new_test_user(cls.env, login="fco_conc_cont", groups="account.group_account_invoice")
        cls.ger = new_test_user(
            cls.env, login="ger_conc_cont",
            groups="sales_team.group_sale_manager,account.group_account_manager",
        )
        cls.ven = new_test_user(cls.env, login="ven_conc_cont", groups="sales_team.group_sale_salesman")
        cls.sin_rol = new_test_user(cls.env, login="base_conc_cont", groups="base.group_user")

        cls.diario_banco = cls.env["account.journal"].search([
            ("type", "=", "bank"), ("company_id", "=", cls.env.company.id),
        ], limit=1)
        if not cls.diario_banco:
            cls.diario_banco = cls.env["account.journal"].create({
                "name": "[PRUEBA] Banco Principal",
                "type": "bank",
                "code": "BNKP",
                "company_id": cls.env.company.id,
            })

    def agente(self, user):
        return self.env["migal.agente"].with_user(user)

    def _crear_pago(self, company, diario, partner, monto, *, fecha=None, tipo="outbound",
                    partner_type="supplier", memo=False, posted=True):
        Payment = self.env["account.payment"].with_company(company)
        metodo = (
            diario.inbound_payment_method_line_ids[:1]
            if tipo == "inbound"
            else diario.outbound_payment_method_line_ids[:1]
        )
        vals = {
            "payment_type": tipo,
            "partner_type": partner_type,
            "partner_id": partner.id,
            "journal_id": diario.id,
            "amount": monto,
            "date": fecha or self.hoy,
            "company_id": company.id,
        }
        if memo:
            vals["memo"] = memo
        if metodo:
            vals["payment_method_line_id"] = metodo.id
        pago = Payment.create(vals)
        if posted:
            pago.action_post()
        return pago

    def _crear_extracto(self, company, diario, monto, *, fecha=None, partner=None, payment_ref="[PRUEBA] Movimiento banco"):
        StLine = self.env["account.bank.statement.line"].with_company(company)
        vals = {
            "journal_id": diario.id,
            "company_id": company.id,
            "date": fecha or self.hoy,
            "amount": monto,
            "payment_ref": payment_ref,
        }
        if partner:
            vals["partner_id"] = partner.id
        return StLine.create(vals)

    def test_coincidencia_exacta_y_no_modifica_registros(self):
        if "is_reconciled" not in self.env["account.payment"]._fields:
            self.skipTest("is_reconciled no disponible")
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Banco Exacto"})
        pago = self._crear_pago(
            self.env.company, self.diario_banco, proveedor, 250.0,
            memo="OP-884411",
        )
        st_line = self._crear_extracto(
            self.env.company, self.diario_banco, -250.0,
            partner=proveedor, payment_ref="[PRUEBA] Transf OP-884411",
        )
        estado_antes_pago = (pago.state, pago.is_reconciled)
        estado_antes_ext = (st_line.is_reconciled, st_line.move_id.state)

        res = self.agente(self.fco).ejecutar_herramienta("conciliacion_bancaria_asistida", {})
        self.assertTrue(res["ok"])
        prop = next((p for p in res["datos"]["propuestas"] if p["pago_id"] == pago.id), None)
        self.assertIsNotNone(prop)
        self.assertEqual(prop["clasificacion"], "probable")
        self.assertEqual(prop["extracto_id"], st_line.id)
        self.assertAlmostEqual(prop["diferencia_importe"], 0.0, places=2)
        self.assertEqual(prop["diferencia_dias"], 0)
        self.assertEqual(prop["estado_propuesta"], "Propuesta pendiente de revisión (FCO)")

        # Verificación estricta: no modifica pagos ni extractos.
        pago.invalidate_recordset()
        st_line.invalidate_recordset()
        self.assertEqual((pago.state, pago.is_reconciled), estado_antes_pago)
        self.assertEqual((st_line.is_reconciled, st_line.move_id.state), estado_antes_ext)

    def test_solo_importe_igual_no_es_probable(self):
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Solo Monto"})
        pago = self._crear_pago(
            self.env.company, self.diario_banco, proveedor, 321.45,
            fecha=self.hoy - timedelta(days=4),
        )
        # Extracto sin partner ni referencia y con 4 días de diferencia -> solo importe igual.
        st_line = self._crear_extracto(
            self.env.company, self.diario_banco, -321.45,
            fecha=self.hoy, partner=None, payment_ref="[PRUEBA] Cargo bancario generico",
        )
        res = self.agente(self.fco).ejecutar_herramienta("conciliacion_bancaria_asistida", {})
        prop = next(p for p in res["datos"]["propuestas"] if p["pago_id"] == pago.id)
        self.assertEqual(prop["extracto_id"], st_line.id)
        self.assertEqual(prop["clasificacion"], "potencial")

    def test_diferencia_de_importe_y_referencia(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Dif Importe"})
        pago = self._crear_pago(
            self.env.company, self.diario_banco, cliente, 1000.0,
            tipo="inbound", partner_type="customer", memo="OPE-992211",
        )
        st_line = self._crear_extracto(
            self.env.company, self.diario_banco, 995.0,
            partner=cliente, payment_ref="[PRUEBA] Abono OPE-992211 menos comision",
        )
        res = self.agente(self.fco).ejecutar_herramienta("conciliacion_bancaria_asistida", {})
        prop = next(p for p in res["datos"]["propuestas"] if p["pago_id"] == pago.id)
        self.assertEqual(prop["extracto_id"], st_line.id)
        self.assertEqual(prop["clasificacion"], "potencial")
        self.assertAlmostEqual(prop["diferencia_importe"], 5.0, places=2)
        self.assertTrue(any("Referencia coincidente" in m for m in prop["motivos"]))

    def test_diferencia_de_fecha_amplia_es_potencial(self):
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Fecha Lejana"})
        pago = self._crear_pago(
            self.env.company, self.diario_banco, proveedor, 410.0,
            fecha=self.hoy - timedelta(days=12), memo="OP-771100",
        )
        self._crear_extracto(
            self.env.company, self.diario_banco, -410.0,
            fecha=self.hoy, partner=proveedor, payment_ref="[PRUEBA] OP-771100",
        )
        res = self.agente(self.fco).ejecutar_herramienta("conciliacion_bancaria_asistida", {})
        prop = next(p for p in res["datos"]["propuestas"] if p["pago_id"] == pago.id)
        self.assertEqual(prop["clasificacion"], "potencial")
        self.assertEqual(prop["diferencia_dias"], 12)

    def test_varios_candidatos_posibles_degrada_a_potencial(self):
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Multi"})
        pago = self._crear_pago(self.env.company, self.diario_banco, proveedor, 180.0, memo="Lote X")
        self._crear_extracto(self.env.company, self.diario_banco, -180.0, partner=proveedor, payment_ref="[PRUEBA] Cargo A")
        self._crear_extracto(self.env.company, self.diario_banco, -180.0, partner=proveedor, payment_ref="[PRUEBA] Cargo B")

        res = self.agente(self.fco).ejecutar_herramienta("conciliacion_bancaria_asistida", {})
        prop = next(p for p in res["datos"]["propuestas"] if p["pago_id"] == pago.id)
        self.assertEqual(prop["clasificacion"], "potencial")
        self.assertGreaterEqual(len(prop["candidatos"]), 2)

    def test_ningun_candidato_y_pago_conciliado_excluido(self):
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Sin Ext"})
        pago_sin = self._crear_pago(self.env.company, self.diario_banco, proveedor, 999.99)

        # Crear factura y pago conciliado con la factura en diario sin cuenta transitoria.
        producto = self.env["product.product"].create({"name": "[PRUEBA] Prod Conciliado"})
        factura = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": proveedor.id,
            "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({"product_id": producto.id, "price_unit": 77.0, "tax_ids": []})],
        })
        if "l10n_latam_document_number" in factura._fields and factura.l10n_latam_use_documents:
            factura.l10n_latam_document_number = "F001-99000777"
        factura.action_post()
        metodo = self.diario_banco.outbound_payment_method_line_ids[:1]
        wiz = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=factura.ids,
        ).create({"journal_id": self.diario_banco.id, "amount": 77.0, "payment_date": self.hoy})
        if metodo and "payment_method_line_id" in wiz._fields:
            wiz.payment_method_line_id = metodo.id
        pagos_conc = wiz._create_payments()

        res = self.agente(self.fco).ejecutar_herramienta("conciliacion_bancaria_asistida", {})
        ids_propuestos = {p["pago_id"] for p in res["datos"]["propuestas"]}
        self.assertIn(pago_sin.id, ids_propuestos)
        for p_conc in pagos_conc.filtered(lambda p: p.is_reconciled and p.state == "paid"):
            self.assertNotIn(p_conc.id, ids_propuestos)

        prop_sin = next(p for p in res["datos"]["propuestas"] if p["pago_id"] == pago_sin.id)
        self.assertEqual(prop_sin["clasificacion"], "sin_candidato")

    def test_aislamiento_entre_companias(self):
        company_b = self.env["res.company"].create({"name": "[PRUEBA] Empresa Conciliacion B"})
        self.env.user.company_ids = [(4, company_b.id)]
        try:
            self.env["account.chart.template"]._load(
                template_code=self.env.company.chart_template, company=company_b, install_demo=False,
            )
        except Exception as err:
            self.skipTest("No se pudo inicializar plan contable en compañía B: %s" % err)

        diario_b = self.env["account.journal"].search([("type", "=", "bank"), ("company_id", "=", company_b.id)], limit=1)
        if not diario_b:
            self.skipTest("Sin diario banco en compañía B")

        prov_a = self.env["res.partner"].create({"name": "[PRUEBA] Prov Conc A"})
        prov_b = self.env["res.partner"].with_company(company_b).create(
            {"name": "[PRUEBA] Prov Conc B", "company_id": company_b.id},
        )
        pago_a = self._crear_pago(self.env.company, self.diario_banco, prov_a, 515.0, memo="OP-1111")
        pago_b = self._crear_pago(company_b, diario_b, prov_b, 515.0, memo="OP-1111")
        self._crear_extracto(company_b, diario_b, -515.0, partner=prov_b, payment_ref="[PRUEBA] OP-1111")

        user_a = new_test_user(
            self.env, login="fco_conc_a", groups="account.group_account_invoice",
            company_id=self.env.company.id, company_ids=[(6, 0, [self.env.company.id])],
        )
        res_a = self.agente(user_a).with_company(self.env.company).ejecutar_herramienta("conciliacion_bancaria_asistida", {})
        ids_a = {p["pago_id"] for p in res_a["datos"]["propuestas"]}
        self.assertIn(pago_a.id, ids_a)
        self.assertNotIn(pago_b.id, ids_a)
        prop_a = next(p for p in res_a["datos"]["propuestas"] if p["pago_id"] == pago_a.id)
        # No debe cruzar con el extracto de la compañía B.
        self.assertEqual(prop_a["clasificacion"], "sin_candidato")

    def test_informacion_incompleta_y_permisos_chat(self):
        Payment = self.env["account.payment"]
        campos_sin_rec = dict(Payment._fields)
        campos_sin_rec.pop("is_reconciled", None)
        with patch.object(type(Payment), "_fields", campos_sin_rec):
            res_nc = self.agente(self.fco).ejecutar_herramienta("conciliacion_bancaria_asistida", {})
        self.assertEqual(res_nc["estado"], "alerta")
        self.assertFalse(res_nc["datos"]["calculable"])

        # Pago con monto cero -> información insuficiente (cuando está pendiente).
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Prov Monto Cero"})
        pago_cero = self._crear_pago(self.env.company, self.diario_banco, proveedor, 0.0, posted=False)
        prop_cero = self.env["migal.agente.contabilidad"]._evaluar_conciliacion_pago(
            pago_cero, self.env["account.bank.statement.line"].browse(), self.env.company,
        )
        self.assertEqual(prop_cero["clasificacion"], "info_insuficiente")

        # Permisos y frases de chat.
        self.assertEqual(self.agente(self.sin_rol).ejecutar_herramienta("conciliacion_bancaria_asistida", {})["estado"], "sin_permiso")
        self.assertEqual(self.agente(self.ven).ejecutar_herramienta("conciliacion_bancaria_asistida", {})["estado"], "sin_permiso")
        self.assertTrue(self.agente(self.ger).ejecutar_herramienta("conciliacion_bancaria_asistida", {})["ok"])

        for frase in ("pagos pendientes de conciliación", "posibles coincidencias bancarias"):
            _html, log = self.agente(self.fco).procesar_mensaje(frase, canal="prueba")
            self.assertIn("conciliacion_bancaria_asistida", log.tools_invoked)
            self.assertEqual(log.agente, "contabilidad")
