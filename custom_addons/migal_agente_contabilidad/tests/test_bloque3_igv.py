"""Pruebas del Bloque 3: IGV referencial identificado por línea de impuesto (RN-009).

El cálculo no toma el total de impuestos como IGV: reconoce IGV por código de impuesto
(``l10n_pe_edi_tax_code == '1000'``) o por nombre/grupo que contenga «IGV». Los impuestos
no reconocidos se informan como «otros impuestos» y el comprobante queda como no
identificado.
"""
from datetime import date

from odoo import Command, fields
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_contabilidad")
class TestContabilidadIgvComprobante(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.periodo_actual = cls.hoy.strftime("%Y-%m")
        cls.fco = new_test_user(cls.env, login="fco_igv_cont", groups="account.group_account_invoice")
        cls.ger = new_test_user(
            cls.env, login="ger_igv_cont",
            groups="sales_team.group_sale_manager,account.group_account_manager",
        )
        cls.ven = new_test_user(cls.env, login="ven_igv_cont", groups="sales_team.group_sale_salesman")
        cls.sin_rol = new_test_user(cls.env, login="base_igv_cont", groups="base.group_user")

        cls.imp_venta = cls._crear_impuesto("sale", "[PRUEBA] IGV venta 18%", 18.0)
        cls.imp_compra = cls._crear_impuesto("purchase", "[PRUEBA] IGV compra 18%", 18.0)
        cls.imp_otro = cls._crear_impuesto("sale", "[PRUEBA] ISC 10%", 10.0)
        if "l10n_pe_edi_tax_code" in cls.imp_otro._fields:
            cls.imp_otro.l10n_pe_edi_tax_code = "9999"
        if "description" in cls.imp_otro._fields:
            cls.imp_otro.description = "ISC"

    @classmethod
    def _crear_impuesto(cls, uso, nombre, monto):
        return cls.env["account.tax"].create({
            "name": nombre,
            "amount": monto,
            "amount_type": "percent",
            "type_tax_use": uso,
            "price_include": False,
            "company_id": cls.env.company.id,
        })

    def agente(self, user):
        return self.env["migal.agente"].with_user(user)

    def _asignar_latam(self, move, doc_code=None):
        if "l10n_latam_document_number" not in move._fields or not move.l10n_latam_use_documents:
            return
        if doc_code and "l10n_latam_document_type_id" in move._fields:
            doc_type = self.env["l10n_latam.document.type"].search([
                ("code", "=", doc_code),
            ], limit=1)
            if doc_type:
                move.l10n_latam_document_type_id = doc_type
        seq = getattr(self, "_latam_seq", 0) + 1
        self._latam_seq = seq
        pref = "B001" if doc_code == "03" else ("FC01" if doc_code == "07" else "F001")
        move.l10n_latam_document_number = f"{pref}-{seq:08d}"

    def _crear_move(self, company, partner, move_type, lineas, *, fecha=None, posted=True, doc_code=None):
        Move = self.env["account.move"].with_company(company)
        move = Move.create({
            "move_type": move_type,
            "partner_id": partner.id,
            "company_id": company.id,
            "invoice_date": fecha or self.hoy,
            "invoice_line_ids": [Command.create(l) for l in lineas],
        })
        self._asignar_latam(move, doc_code=doc_code)
        if posted:
            move.action_post()
        return move

    def _producto(self, nombre):
        return self.env["product.product"].create({"name": nombre})

    def test_desglose_ventas_compras_notas_credito_y_no_duplicacion(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente IGV"})
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor IGV"})
        producto = self._producto("[PRUEBA] Producto IGV")

        base = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})

        f_venta = self._crear_move(self.env.company, cliente, "out_invoice", [
            {"product_id": producto.id, "price_unit": 100.0, "quantity": 1, "tax_ids": [Command.set(self.imp_venta.ids)]},
            {"product_id": producto.id, "price_unit": 200.0, "quantity": 1, "tax_ids": [Command.set(self.imp_venta.ids)]},
        ], doc_code="01")
        nc_venta = self._crear_move(self.env.company, cliente, "out_refund", [
            {"product_id": producto.id, "price_unit": 50.0, "quantity": 1, "tax_ids": [Command.set(self.imp_venta.ids)]},
        ], doc_code="07")
        f_compra = self._crear_move(self.env.company, proveedor, "in_invoice", [
            {"product_id": producto.id, "price_unit": 120.0, "quantity": 1, "tax_ids": [Command.set(self.imp_compra.ids)]},
        ], doc_code="01")
        nc_compra = self._crear_move(self.env.company, proveedor, "in_refund", [
            {"product_id": producto.id, "price_unit": 20.0, "quantity": 1, "tax_ids": [Command.set(self.imp_compra.ids)]},
        ], doc_code="07")

        igv_v_esperado = round(f_venta.amount_tax_signed + nc_venta.amount_tax_signed, 2)
        igv_c_esperado = round(-f_compra.amount_tax_signed - nc_compra.amount_tax_signed, 2)

        res = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})
        self.assertTrue(res["ok"])
        self.assertTrue(res["datos"]["caracter_referencial"])
        self.assertTrue(res["datos"]["keyfacil_emisor"])
        self.assertIn("RN-009", res["reglas"])
        self.assertAlmostEqual(res["datos"]["igv_ventas"] - base["datos"]["igv_ventas"], igv_v_esperado, places=2)
        self.assertAlmostEqual(res["datos"]["igv_compras"] - base["datos"]["igv_compras"], igv_c_esperado, places=2)
        self.assertAlmostEqual(
            res["datos"]["igv_neto_periodo"],
            res["datos"]["igv_ventas"] - res["datos"]["igv_compras"],
            places=2,
        )
        self.assertAlmostEqual(
            res["datos"]["impuestos_totales_ventas"] - base["datos"]["impuestos_totales_ventas"],
            f_venta.amount_tax_signed + nc_venta.amount_tax_signed,
            places=2,
        )
        self.assertGreater(res["datos"]["ventas"]["notas_credito"], 0)
        self.assertGreater(res["datos"]["compras"]["notas_credito"], 0)
        categorias = {(g["operacion"], g["categoria"]) for g in res["datos"]["por_tipo"]}
        self.assertTrue({
            ("venta", "comprobante"),
            ("venta", "nota_credito"),
            ("compra", "comprobante"),
            ("compra", "nota_credito"),
        } <= categorias)

    def test_impuesto_que_no_es_igv_se_informa_aparte(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente ISC"})
        producto = self._producto("[PRUEBA] Producto ISC")
        base = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})

        factura = self._crear_move(self.env.company, cliente, "out_invoice", [
            {"product_id": producto.id, "price_unit": 100.0, "quantity": 1,
             "tax_ids": [Command.set(self.imp_otro.ids)]},
        ], doc_code="01")

        res = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})
        # El impuesto no es IGV: no incrementa igv_ventas, pero sí los impuestos totales y otros.
        self.assertAlmostEqual(res["datos"]["igv_ventas"], base["datos"]["igv_ventas"], places=2)
        self.assertAlmostEqual(
            res["datos"]["impuestos_totales_ventas"] - base["datos"]["impuestos_totales_ventas"],
            factura.amount_tax_signed, places=2,
        )
        self.assertAlmostEqual(
            res["datos"]["otros_impuestos_ventas"] - base["datos"]["otros_impuestos_ventas"],
            factura.amount_tax_signed, places=2,
        )
        self.assertEqual(
            res["datos"]["documentos_sin_igv_identificado"],
            base["datos"]["documentos_sin_igv_identificado"] + 1,
        )
        self.assertFalse(res["datos"]["igv_identificado"])
        self.assertTrue(any("no se pudo identificar" in a.lower() for a in res["avisos"]))

    def test_excluye_borradores_cancelados_y_otros_periodos(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente IGV Filtros"})
        producto = self._producto("[PRUEBA] Prod IGV Filtros")
        base = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})

        self._crear_move(self.env.company, cliente, "out_invoice", [
            {"product_id": producto.id, "price_unit": 500.0, "tax_ids": [Command.set(self.imp_venta.ids)]},
        ], posted=False)

        cancelada = self._crear_move(self.env.company, cliente, "out_invoice", [
            {"product_id": producto.id, "price_unit": 400.0, "tax_ids": [Command.set(self.imp_venta.ids)]},
        ], posted=False)
        cancelada.button_cancel()

        mes_ant = (
            date(self.hoy.year - 1, 12, 10) if self.hoy.month == 1
            else date(self.hoy.year, self.hoy.month - 1, 10)
        )
        f_ant = self._crear_move(self.env.company, cliente, "out_invoice", [
            {"product_id": producto.id, "price_unit": 300.0, "tax_ids": [Command.set(self.imp_venta.ids)]},
        ], fecha=mes_ant, posted=True)

        res = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})
        self.assertAlmostEqual(res["datos"]["igv_ventas"], base["datos"]["igv_ventas"], places=2)
        self.assertGreaterEqual(res["datos"]["excluidos"]["borradores"], base["datos"]["excluidos"]["borradores"] + 1)
        self.assertGreaterEqual(res["datos"]["excluidos"]["cancelados"], base["datos"]["excluidos"]["cancelados"] + 1)

        res_ant = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": mes_ant.strftime("%Y-%m")})
        self.assertGreaterEqual(res_ant["datos"]["igv_ventas"], round(f_ant.amount_tax_signed, 2))

    def test_sin_documentos_y_campos_fiscales_no_disponibles(self):
        res_vacio = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": "1999-01"})
        self.assertTrue(res_vacio["ok"])
        self.assertEqual(res_vacio["estado"], "sin_resultados")
        self.assertEqual(res_vacio["datos"]["igv_ventas"], 0.0)
        self.assertEqual(res_vacio["datos"]["igv_compras"], 0.0)
        self.assertTrue(res_vacio["datos"]["igv_identificado"])

        Move = self.env["account.move"]
        campos_sin_tax = dict(Move._fields)
        campos_sin_tax.pop("amount_tax_signed", None)
        from unittest.mock import patch
        with patch.object(type(Move), "_fields", campos_sin_tax):
            res_nd = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})
        self.assertEqual(res_nd["estado"], "alerta")
        self.assertFalse(res_nd["datos"]["calculable"])

    def test_aislamiento_companias_chat_y_permisos(self):
        company_b = self.env["res.company"].create({"name": "[PRUEBA] Empresa IGV Comp B"})
        self.env.user.company_ids = [(4, company_b.id)]
        try:
            self.env["account.chart.template"]._load(
                template_code=self.env.company.chart_template, company=company_b, install_demo=False,
            )
        except Exception as err:
            self.skipTest("Sin plan contable en compañía B: %s" % err)

        imp_b = self.env["account.tax"].create({
            "name": "[PRUEBA] IGV venta B 18%",
            "amount": 18.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include": False,
            "company_id": company_b.id,
        })
        cliente_b = self.env["res.partner"].with_company(company_b).create(
            {"name": "[PRUEBA] Cliente IGV B", "company_id": company_b.id},
        )
        producto = self._producto("[PRUEBA] Prod IGV Comp")
        base_a = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})
        self._crear_move(company_b, cliente_b, "out_invoice", [
            {"product_id": producto.id, "price_unit": 800.0, "tax_ids": [Command.set(imp_b.ids)]},
        ], posted=True)
        res_a = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})
        self.assertAlmostEqual(res_a["datos"]["igv_ventas"], base_a["datos"]["igv_ventas"], places=2)

        self.assertEqual(self.agente(self.sin_rol).ejecutar_herramienta("igv_mensual", {})["estado"], "sin_permiso")
        self.assertEqual(self.agente(self.ven).ejecutar_herramienta("igv_mensual", {})["estado"], "sin_permiso")
        self.assertTrue(self.agente(self.ger).ejecutar_herramienta("igv_mensual", {})["ok"])

        for frase in ("IGV del mes", "IGV por tipo de comprobante"):
            html, log = self.agente(self.fco).procesar_mensaje(frase, canal="prueba")
            self.assertIn("igv_mensual", log.tools_invoked)
            self.assertNotIn("pendientes_cierre", log.tools_invoked)
            self.assertEqual(log.agente, "contabilidad")
            self.assertIn("IGV", str(html))

    def test_igv_identificado_por_codigo_fiscal_1000_si_existe(self):
        """H6: reconoce IGV por código fiscal 1000 cuando el campo está disponible."""
        Tax = self.env["account.tax"]
        if "l10n_pe_edi_tax_code" not in Tax._fields:
            self.skipTest("l10n_pe_edi_tax_code no está disponible en este entorno.")
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente IGV 1000"})
        producto = self._producto("[PRUEBA] Producto IGV 1000")
        impuesto = Tax.create({
            "name": "[PRUEBA] Impuesto código 1000",
            "amount": 18.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include": False,
            "company_id": self.env.company.id,
            "l10n_pe_edi_tax_code": "1000",
        })
        base = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})
        factura = self._crear_move(self.env.company, cliente, "out_invoice", [
            {"product_id": producto.id, "price_unit": 100.0, "quantity": 1, "tax_ids": [Command.set(impuesto.ids)]},
        ], doc_code="01")
        res = self.agente(self.fco).ejecutar_herramienta("igv_mensual", {"periodo": self.periodo_actual})
        self.assertAlmostEqual(
            res["datos"]["igv_ventas"] - base["datos"]["igv_ventas"],
            round(factura.amount_tax_signed, 2), places=2,
        )
        self.assertTrue(res["datos"]["igv_identificado"] or res["datos"]["documentos_sin_igv_identificado"] == base["datos"]["documentos_sin_igv_identificado"])
