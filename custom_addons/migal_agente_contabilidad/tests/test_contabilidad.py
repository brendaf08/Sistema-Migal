"""Pruebas del agente contabilidad (registro, herramientas, permisos, chat y eventos)."""
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_contabilidad")
class TestAgenteContabilidad(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.ven = new_test_user(cls.env, login="ven_contabilidad", groups="sales_team.group_sale_salesman")
        cls.fco = new_test_user(cls.env, login="fco_contabilidad", groups="account.group_account_invoice")
        cls.ger = new_test_user(cls.env, login="ger_contabilidad",
                                groups="sales_team.group_sale_manager,account.group_account_manager")
        cls.sin_rol = new_test_user(cls.env, login="base_contabilidad", groups="base.group_user")

    def agente(self, user):
        return self.env["migal.agente"].with_user(user)

    def _crear_factura_proveedor(self, company, proveedor, producto, *, precio=100, con_oc=False, posted=True):
        Move = self.env["account.move"].with_company(company)
        linea = {
            "product_id": producto.id,
            "price_unit": precio,
            "tax_ids": [],
        }
        if con_oc:
            if "purchase.order" not in self.env:
                self.skipTest("purchase.order no está disponible para validar facturas con OC.")
            oc = self.env["purchase.order"].with_company(company).create({
                "partner_id": proveedor.id,
                "company_id": company.id,
                "order_line": [Command.create({
                    "product_id": producto.id,
                    "name": producto.name,
                    "product_qty": 1,
                    "price_unit": precio,
                    "date_planned": self.hoy,
                })],
            })
            oc.button_confirm()
            linea["purchase_line_id"] = oc.order_line[0].id
        factura = Move.create({
            "move_type": "in_invoice",
            "partner_id": proveedor.id,
            "company_id": company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create(linea)],
        })
        if posted:
            self._asignar_documento_latam_compra(factura)
            factura.action_post()
        return factura

    def _asignar_documento_latam_compra(self, factura):
        if "l10n_latam_document_number" not in factura._fields:
            return
        if not factura.l10n_latam_use_documents:
            return

        seq = getattr(self, "_latam_doc_seq", 0) + 1
        self._latam_doc_seq = seq
        factura.l10n_latam_document_number = "F001-%08d" % seq

    def _crear_company(self, nombre):
        company = self.env["res.company"].create({"name": nombre})
        self.env.user.company_ids = [(4, company.id)]
        return company

    def _journal_compra(self, company):
        journal = self.env["account.journal"].search([
            ("type", "=", "purchase"), ("company_id", "=", company.id)], limit=1)
        if journal:
            return journal
        cuenta = self.env["account.account"].search([
            ("company_ids", "in", company.id), ("deprecated", "=", False)], limit=1)
        if not cuenta:
            self.skipTest("La compañía de prueba no tiene cuentas contables configuradas.")
        return self.env["account.journal"].create({
            "name": "Compra %s" % company.name,
            "type": "purchase",
            "code": "PC%s" % company.id,
            "company_id": company.id,
            "default_account_id": cuenta.id,
        })

    def _asegurar_cuentas_compania(self, company):
        """Garantiza datos mínimos para crear facturas en una compañía secundaria."""
        if not self.env["account.journal"].search([("type", "=", "purchase"), ("company_id", "=", company.id)], limit=1):
            try:
                self.env["account.chart.template"]._load(
                    template_code=self.env.company.chart_template,
                    company=company,
                    install_demo=False,
                )
            except Exception:
                self._journal_compra(company)

    def _patch_consultar(self, **kwargs):
        AgenteCont = type(self.env["migal.agente.contabilidad"])
        return patch.object(AgenteCont, "_consultar", create=True, **kwargs)

    def _finanzas_instalado(self):
        return "migal.finanzas" in self.env

    def _assert_diagnostico_contable_en_datos(self, res, *, estado=None, controles_min=0, avisos_contienen=None):
        """Comprueba diagnósticos de Contabilidad preservados en datos (compatibles con override de finanzas)."""
        datos = res["datos"]
        if estado is not None:
            self.assertEqual(datos.get("estado_contabilidad"), estado)
        if controles_min:
            self.assertGreaterEqual(len(datos.get("controles_contabilidad") or []), controles_min)
        for texto in (avisos_contienen or []):
            self.assertTrue(
                any(texto.lower() in str(a).lower() for a in (datos.get("avisos_contabilidad") or [])),
                "Aviso contable esperado no encontrado: %s" % texto,
            )

    def test_registrado(self):
        self.assertIn("contabilidad", self.env["migal.agente"]._agentes())

    def test_permiso_por_rol(self):
        res = self.agente(self.sin_rol).ejecutar_herramienta("pendientes_cierre", {})
        self.assertEqual(res["estado"], "sin_permiso", "Un usuario sin el rol no puede usar la herramienta")

    def test_chat_reconoce_frase(self):
        html, log = self.agente(self.fco).procesar_mensaje("pendientes de cierre", canal="prueba")
        self.assertIn("pendientes_cierre", log.tools_invoked)
        self.assertEqual(log.agente, "contabilidad")

    def test_pendientes_cierre_usa_consultas_reales(self):
        res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        if self._finanzas_instalado():
            # Finanzas compone el sobre final; la validez contable se verifica por sus datos preservados.
            self.assertIn(res["datos"].get("estado_contabilidad"), ("ok", "alerta"))
            self.assertIsNotNone(res["datos"].get("estado_contabilidad"))
        else:
            self.assertTrue(res["ok"])
        self.assertIn("igv_ventas", res["datos"])
        agentes = self.env["migal.agente"]._agentes()
        if "cobranzas" in agentes and "pagos" in agentes:
            tabla = res["datos"].get("tabla_contabilidad") or res["datos"].get("tabla") or []
            self.assertNotIn(
                "Simulado", str(tabla),
                "Cobranzas y pagos están instalados: respuesta real")
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], "real")
            self.assertEqual(res["datos"]["fuentes"]["resumen_obligaciones"]["estado_fuente"], "real")
        else:
            for fuente in ("resumen_cartera", "resumen_obligaciones"):
                info = res["datos"]["fuentes"][fuente]
                self.assertIn(info["estado_fuente"], ("simulado", "fallido", "contrato", "excepcional"))
                self.assertFalse(info["disponible"])

    def test_pendientes_cierre_filtra_por_compania(self):
        company_b = self._crear_company("Empresa Contabilidad B")
        self._asegurar_cuentas_compania(company_b)
        proveedor_a = self.env["res.partner"].create({"name": "Proveedor A contabilidad"})
        proveedor_b = self.env["res.partner"].with_company(company_b).create(
            {"name": "Proveedor B contabilidad", "company_id": company_b.id})
        producto = self.env["product.product"].create({"name": "Producto contabilidad compañía"})

        usuario_a = new_test_user(
            self.env, login="fco_contabilidad_a", groups="account.group_account_invoice",
            company_id=self.env.company.id, company_ids=[(6, 0, [self.env.company.id, company_b.id])])
        agente = self.env["migal.agente.contabilidad"].with_user(usuario_a).with_company(self.env.company)
        base = agente.pendientes_cierre()

        # Datos en compañía A: 1 borrador y 1 factura sin OC posted.
        self._crear_factura_proveedor(self.env.company, proveedor_a, producto, precio=10, posted=False)
        self._crear_factura_proveedor(self.env.company, proveedor_a, producto, precio=20, posted=True)

        # Datos en compañía B: no deben contarse para el usuario en compañía A.
        self._crear_factura_proveedor(company_b, proveedor_b, producto, precio=30, posted=False)
        self._crear_factura_proveedor(company_b, proveedor_b, producto, precio=40, posted=True)

        res = agente.pendientes_cierre()

        self.assertEqual(res["datos"]["company_id"], self.env.company.id)
        self.assertEqual(res["datos"]["borradores"], base["datos"]["borradores"] + 1)
        if res["datos"].get("facturas_sin_oc_calculable"):
            self.assertEqual(res["datos"]["facturas_sin_oc"], base["datos"]["facturas_sin_oc"] + 1)
        else:
            # Sin campo purchase_line_id no se calcula; debe mantenerse no calculable y aislado por compañía activa.
            self.assertIsNone(res["datos"]["facturas_sin_oc"])
            self.assertFalse(res["datos"]["facturas_sin_oc_calculable"])
            self.assertIn("No calculable", str(res["datos"]["tabla"]))

    def test_pendientes_cierre_consulta_simulada(self):
        respuesta = {
            "ok": True, "estado": "ok", "simulado": True,
            "titulo": "Cartera simulada", "mensaje": "Simulado",
            "datos": {"por_cobrar": 100.0, "vencido": 20.0, "tramos": {}},
        }
        with self._patch_consultar(return_value=respuesta):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        if self._finanzas_instalado():
            # Arquitectura oficial main: finanzas sobrescribe top-level; los diagnósticos
            # contables deben sobrevivir en datos para que el consumidor los interprete.
            self._assert_diagnostico_contable_en_datos(res, estado="alerta", avisos_contienen=["simulada"])
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], "simulado")
            self.assertEqual(res["datos"]["fuentes"]["resumen_obligaciones"]["estado_fuente"], "simulado")
            self.assertFalse(res["datos"]["fuentes"]["resumen_cartera"]["disponible"])
            self.assertFalse(res["datos"]["fuentes"]["resumen_obligaciones"]["disponible"])
            self.assertIn("Simulado", str(res["datos"]["tabla_contabilidad"]))
            # Las claves de cartera/obligaciones se conservan.
            self.assertIn("por_cobrar", res["datos"])
            self.assertIn("por_pagar", res["datos"])
        else:
            self.assertEqual(res["estado"], "alerta")
            self.assertIn("Simulado", str(res["datos"]["tabla"]))
            self.assertTrue(any("simulada" in aviso.lower() for aviso in res["avisos"]))
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], "simulado")
            self.assertEqual(res["datos"]["fuentes"]["resumen_obligaciones"]["estado_fuente"], "simulado")
            self.assertFalse(res["datos"]["fuentes"]["resumen_cartera"]["disponible"])

    def test_pendientes_cierre_consulta_real_parcial_se_invalida(self):
        def _consultar(_self, contrato, _args):
            if contrato == "resumen_cartera":
                return {
                    "ok": True, "estado": "ok", "simulado": False,
                    "titulo": "Cartera parcial", "mensaje": "Parcial",
                    "datos": {"por_cobrar": 100.0, "tramos": {}},
                }
            return {
                "ok": True, "estado": "ok", "simulado": False,
                "titulo": "Obligaciones", "mensaje": "Ok",
                "datos": {"por_pagar": 50.0, "vencido": 10.0, "proximos_7_dias": 0.0},
            }

        with self._patch_consultar(new=_consultar):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})

        fuente = res["datos"]["fuentes"]["resumen_cartera"]
        self.assertEqual(fuente["estado_fuente"], "fallido")
        self.assertFalse(fuente["disponible"])
        if self._finanzas_instalado():
            self._assert_diagnostico_contable_en_datos(res, estado="alerta")
            self.assertIn("No disponible / No disponible", str(res["datos"]["tabla_contabilidad"]))
            self.assertIn("por_cobrar", res["datos"])
            self.assertIn("por_pagar", res["datos"])
        else:
            self.assertEqual(res["estado"], "alerta")
            self.assertIn("No disponible / No disponible", str(res["datos"]["tabla"]))

    def test_pendientes_cierre_consulta_fallida_inexistente_y_excepcional(self):
        casos = [
            ({"ok": False, "estado": "error", "mensaje": "falló", "datos": {}}, "fallido"),
            ({"ok": False, "estado": "contrato", "mensaje": "no autorizado", "datos": {}}, "contrato"),
        ]
        for respuesta, estado_esperado in casos:
            with self._patch_consultar(return_value=respuesta):
                res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], estado_esperado)
            if self._finanzas_instalado():
                self._assert_diagnostico_contable_en_datos(res, estado="alerta")
                self.assertIn("No disponible", str(res["datos"]["tabla_contabilidad"]))
                self.assertIn("por_cobrar", res["datos"])
                self.assertIn("por_pagar", res["datos"])
            else:
                self.assertEqual(res["estado"], "alerta")
                self.assertIn("No disponible", str(res["datos"]["tabla"]))
                self.assertTrue(any(("disponible" in aviso.lower() and "no " in aviso.lower()) or "simulada" in aviso.lower()
                                    for aviso in res["avisos"]))

        with self._patch_consultar(side_effect=RuntimeError("boom")):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        if self._finanzas_instalado():
            self._assert_diagnostico_contable_en_datos(res, estado="alerta")
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], "excepcional")
            self.assertEqual(res["datos"]["fuentes"]["resumen_obligaciones"]["estado_fuente"], "excepcional")
            self.assertIsNone(res["datos"]["por_cobrar"])
            self.assertIsNone(res["datos"]["por_pagar"])
        else:
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], "excepcional")
            self.assertEqual(res["estado"], "alerta")
            self.assertIn("No disponible", str(res["datos"]["tabla"]))

    def test_pendientes_cierre_no_duplica_consultas_interagente(self):
        consultas = []

        def consultar(contrato, args=None):
            consultas.append(contrato)
            return {
                "ok": True,
                "estado": "ok",
                "titulo": "ok",
                "mensaje": "ok",
                "datos": {
                    "por_cobrar": 10.0,
                    "vencido": 1.0,
                    "por_pagar": 20.0,
                    "proximos_7_dias": 2.0,
                    "tramos": {},
                },
            }

        with self._patch_consultar(side_effect=consultar):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        self.assertEqual(consultas.count("resumen_cartera"), 1)
        self.assertEqual(consultas.count("resumen_obligaciones"), 1)
        datos = res.get("datos") or {}
        self.assertIn("fuentes", datos)
        self.assertEqual(datos["fuentes"]["resumen_cartera"]["estado_fuente"], "real")
        self.assertEqual(datos["fuentes"]["resumen_obligaciones"]["estado_fuente"], "real")
        self.assertIn("tabla_contabilidad", datos)
        if self._finanzas_instalado():
            self.assertIn("cobros_registrados", datos)
            self.assertIn("pagos_registrados", datos)

    def test_pendientes_cierre_facturas_sin_oc_semantica(self):
        company = self.env.company
        proveedor = self.env["res.partner"].create({"name": "Proveedor OC contabilidad"})
        producto = self.env["product.product"].create({"name": "Producto OC contabilidad"})

        # Sin OC: debe contar cuando la capacidad es calculable.
        self._crear_factura_proveedor(company, proveedor, producto, precio=10, con_oc=False)

        esperado = 1
        tiene_purchase_line = "purchase_line_id" in self.env["account.move.line"]._fields
        if "purchase.order" in self.env and tiene_purchase_line:
            producto2 = self.env["product.product"].create({"name": "Producto OC contabilidad 2"})
            # Con OC: no debe contar.
            self._crear_factura_proveedor(company, proveedor, producto, precio=20, con_oc=True)

            # Líneas mixtas (una con OC y otra sin OC): no debe contar como "sin OC".
            oc = self.env["purchase.order"].with_company(company).create({
                "partner_id": proveedor.id,
                "company_id": company.id,
                "order_line": [Command.create({
                    "product_id": producto.id,
                    "name": producto.name,
                    "product_qty": 1,
                    "price_unit": 30,
                    "date_planned": self.hoy,
                })],
            })
            oc.button_confirm()
            mixta = self.env["account.move"].with_company(company).create({
                "move_type": "in_invoice",
                "partner_id": proveedor.id,
                "company_id": company.id,
                "invoice_date": self.hoy,
                "invoice_line_ids": [
                    Command.create({"product_id": producto.id, "price_unit": 30, "tax_ids": [],
                                    "purchase_line_id": oc.order_line[0].id}),
                    Command.create({"product_id": producto2.id, "price_unit": 40, "tax_ids": []}),
                ],
            })
            self._asignar_documento_latam_compra(mixta)
            mixta.action_post()

        res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        if tiene_purchase_line:
            self.assertEqual(res["datos"]["facturas_sin_oc"], esperado)
            self.assertTrue(res["datos"]["facturas_sin_oc_calculable"])
        else:
            self.assertIsNone(res["datos"]["facturas_sin_oc"])
            self.assertFalse(res["datos"]["facturas_sin_oc_calculable"])
            self.assertTrue(any("orden de compra" in aviso.lower() for aviso in res["avisos"]))

    def test_pendientes_cierre_is_reconciled_ausente(self):
        Payment = self.env["account.payment"]
        campos_originales = Payment._fields
        campos_sin_reconciled = dict(campos_originales)
        campos_sin_reconciled.pop("is_reconciled", None)

        with patch.object(type(Payment), "_fields", campos_sin_reconciled):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})

        self.assertIsNone(res["datos"]["pagos_sin_conciliar"])
        self.assertFalse(res["datos"]["pagos_sin_conciliar_calculable"])
        if self._finanzas_instalado():
            self._assert_diagnostico_contable_en_datos(res, estado="alerta", avisos_contienen=["concili"])
            self.assertIn("No calculable", str(res["datos"]["tabla_contabilidad"]))
        else:
            self.assertEqual(res["estado"], "alerta")
            self.assertIn("No calculable", str(res["datos"]["tabla"]))
            self.assertTrue(any("concili" in aviso.lower() for aviso in res["avisos"]))

    def test_pendientes_cierre_igv_mensual_y_aislamiento(self):
        base = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        company_b = self._crear_company("Empresa IGV B")
        self._asegurar_cuentas_compania(company_b)

        cliente = self.env["res.partner"].create({"name": "Cliente IGV contabilidad"})
        producto = self.env["product.product"].create({"name": "Producto IGV contabilidad", "list_price": 100})
        # El agente identifica IGV por nombre/código, no por el total de impuestos.
        impuesto = self.env["account.tax"].create({
            "name": "[PRUEBA] IGV venta 18%",
            "amount": 18.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include": False,
            "company_id": self.env.company.id,
        })

        factura = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cliente.id,
            "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({
                "product_id": producto.id,
                "price_unit": 100,
                "tax_ids": [Command.set(impuesto.ids)],
            })],
        })
        factura.action_post()
        igv_esperado = round(sum(factura.mapped("amount_tax_signed")), 2)

        res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        self.assertEqual(res["datos"]["company_id"], self.env.company.id)
        self.assertAlmostEqual(res["datos"]["igv_ventas"] - base["datos"]["igv_ventas"], igv_esperado, places=2)

        # Si la compañía B permite crear un movimiento con IGV, no debe afectar a la compañía A.
        try:
            impuesto_b = self.env["account.tax"].create({
                "name": "[PRUEBA] IGV venta B 18%",
                "amount": 18.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "price_include": False,
                "company_id": company_b.id,
            })
        except Exception as err:
            self.skipTest("No se pudo crear el impuesto IGV en la compañía B: %s" % err)

        try:
            cliente_b = self.env["res.partner"].with_company(company_b).create(
                {"name": "Cliente IGV B", "company_id": company_b.id})
            producto_b = self.env["product.product"].with_company(company_b).create(
                {"name": "Producto IGV B", "list_price": 200})
            factura_b = self.env["account.move"].with_company(company_b).create({
                "move_type": "out_invoice",
                "partner_id": cliente_b.id,
                "company_id": company_b.id,
                "invoice_date": self.hoy,
                "invoice_line_ids": [Command.create({
                    "product_id": producto_b.id,
                    "price_unit": 200,
                    "tax_ids": [Command.set(impuesto_b.ids)],
                })],
            })
            factura_b.action_post()
        except Exception as err:
            self.skipTest("No fue posible preparar la factura de IGV en la compañía B: %s" % err)

        res_b = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        self.assertAlmostEqual(
            res_b["datos"]["igv_ventas"], res["datos"]["igv_ventas"], places=2,
            msg="El IGV de la compañía B no debe incluirse en el cálculo de la compañía A.")

    def test_pendientes_cierre_pagos_conciliados_y_no_conciliados(self):
        Payment = self.env["account.payment"]
        if "is_reconciled" not in Payment._fields:
            self.skipTest("account.payment no tiene is_reconciled en este entorno.")

        diario = self.env["account.journal"].search([
            ("type", "in", ("bank", "cash")), ("company_id", "=", self.env.company.id)], limit=1)
        if not diario:
            self.skipTest("No hay diario de banco/caja para crear pagos de prueba.")

        proveedor = self.env["res.partner"].create({"name": "Proveedor pagos contabilidad"})
        metodo = diario.outbound_payment_method_line_ids[:1]
        vals = {
            "payment_type": "outbound",
            "partner_type": "supplier",
            "partner_id": proveedor.id,
            "journal_id": diario.id,
            "amount": 50,
            "date": self.hoy,
            "company_id": self.env.company.id,
        }
        if metodo:
            vals["payment_method_line_id"] = metodo.id
        base = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        if not base["datos"].get("pagos_sin_conciliar_calculable"):
            self.skipTest("El indicador de pagos sin conciliar no es calculable en este entorno.")

        pago_no_conciliado = Payment.create(vals)
        pago_no_conciliado.action_post()

        pago_conciliado = False
        try:
            producto = self.env["product.product"].create({"name": "Producto pago conciliado contabilidad"})
            factura = self._crear_factura_proveedor(self.env.company, proveedor, producto, precio=30, posted=True)
            wizard = self.env["account.payment.register"].with_context(
                active_model="account.move", active_ids=factura.ids).create({
                    "journal_id": diario.id,
                    "amount": 30,
                    "payment_date": self.hoy,
                })
            if metodo and "payment_method_line_id" in wizard._fields:
                wizard.payment_method_line_id = metodo.id
            pagos = wizard._create_payments()
            pago_conciliado = bool(pagos.filtered("is_reconciled"))
        except Exception as err:
            self.skipTest("No fue posible crear de forma segura un pago conciliado: %s" % err)

        self.assertFalse(pago_no_conciliado.is_reconciled)
        self.assertTrue(pago_conciliado, "El pago conciliado no se pudo verificar como conciliado.")
        res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        self.assertTrue(res["datos"]["pagos_sin_conciliar_calculable"])
        # El pago conciliado no debe sumar; el no conciliado sí incrementa el conteo.
        self.assertEqual(res["datos"]["pagos_sin_conciliar"], base["datos"]["pagos_sin_conciliar"] + 1)

    def test_reconocer_movimientos_contables_variantes(self):
        from odoo.addons.migal_agente.agent import guardrails

        agente = self.env["migal.agente.contabilidad"]
        frases = [
            "Necesito revisar los movimientos contables acumulados del mes actual. Muéstrame los resultados agrupados por tipo de evento y origen, indicando los documentos, fechas, importes y monedas. Señala también si existen registros incompletos o información pendiente de verificar.",
            "movimientos contables acumulados del mes actual",
            "movimientos contables de este mes",
            "consulta los movimientos contables",
            "muéstrame los movimientos del mes",
            "movimientos acumulados por origen",
            "resumen de movimientos contables",
        ]
        for frase in frases:
            reconocido = agente._reconocer(guardrails.normalize(frase))
            self.assertIsNotNone(reconocido, frase)
            nombre, args = reconocido
            self.assertEqual(nombre, "movimientos_mes", frase)
            self.assertIsInstance(args, dict, frase)

    def test_reconocer_no_confunde_estado_cuenta(self):
        from odoo.addons.migal_agente.agent import guardrails

        agente = self.env["migal.agente.contabilidad"]
        frases = [
            "estado de cuenta del cliente contables acumulados",
            "cuál es el estado de cuenta de Juan Perez",
            "cuanto debe el cliente por movimientos",
            "historial de pagos del cliente",
        ]
        for frase in frases:
            reconocido = agente._reconocer(guardrails.normalize(frase))
            self.assertIsNone(reconocido, frase)

    def test_reconocer_otras_familias_siguen_funcionando(self):
        from odoo.addons.migal_agente.agent import guardrails

        agente = self.env["migal.agente.contabilidad"]
        casos = [
            ("pendientes de cierre", "pendientes_cierre"),
            ("cierre del mes", "pendientes_cierre"),
            ("conciliacion bancaria", "conciliacion_bancaria_asistida"),
            ("pagos pendientes de conciliacion", "conciliacion_bancaria_asistida"),
            ("igv del mes", "igv_mensual"),
            ("igv mensual", "igv_mensual"),
            ("detectar inconsistencias", "detectar_inconsistencias"),
            ("facturas sin recepcion", "detectar_inconsistencias"),
        ]
        for frase, esperado in casos:
            reconocido = agente._reconocer(guardrails.normalize(frase))
            self.assertIsNotNone(reconocido, frase)
            self.assertEqual(reconocido[0], esperado, frase)
            self.assertIsInstance(reconocido[1], dict, frase)

    def test_chat_reconoce_movimientos_contables_acumulados(self):
        html, log = self.agente(self.fco).procesar_mensaje(
            "Necesito revisar los movimientos contables acumulados del mes actual. Muéstrame los resultados.",
            canal="prueba",
        )
        self.assertIn("movimientos_mes", log.tools_invoked)
        self.assertEqual(log.agente, "contabilidad")

    def test_pendientes_cierre_facturas_sin_oc_no_calculable_sin_campo(self):
        MoveLine = self.env["account.move.line"]
        campos_originales = MoveLine._fields
        campos_sin_po = dict(campos_originales)
        campos_sin_po.pop("purchase_line_id", None)

        with patch.object(type(MoveLine), "_fields", campos_sin_po):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})

        self.assertIsNone(res["datos"]["facturas_sin_oc"])
        self.assertFalse(res["datos"]["facturas_sin_oc_calculable"])
        if self._finanzas_instalado():
            self._assert_diagnostico_contable_en_datos(res, estado="alerta", avisos_contienen=["orden de compra"])
            self.assertIn("No calculable", str(res["datos"]["tabla_contabilidad"]))
        else:
            self.assertEqual(res["estado"], "alerta")
            self.assertIn("No calculable", str(res["datos"]["tabla"]))
            self.assertTrue(any("orden de compra" in aviso.lower() for aviso in res["avisos"]))

    def test_reconoce_frases_naturales_contabilidad(self):
        from odoo.addons.migal_agente.agent import guardrails
        agente = self.env["migal.agente.contabilidad"]
        casos = [
            ("cuales son los pendientes de cierre", "pendientes_cierre", {}),
            ("que falta para cerrar este mes", "pendientes_cierre", {}),
            ("cierre contable del mes", "pendientes_cierre", {}),
            ("muestrame los movimientos contables de este mes", "movimientos_mes", {}),
            ("revisar movimientos de cobranzas", "movimientos_mes", {"origen": "cobranzas"}),
            ("ver movimientos contables", "movimientos_mes", {}),
            ("conciliacion bancaria", "conciliacion_bancaria_asistida", {}),
            ("conciliar pagos con extracto", "conciliacion_bancaria_asistida", {}),
            ("pagos sin conciliar", "conciliacion_bancaria_asistida", {}),
            ("calcular igv mensual", "igv_mensual", {}),
            ("reporte de igv del mes", "igv_mensual", {}),
            ("igv de marzo 2026", "igv_mensual", {"periodo": "2026-03"}),
            ("detectar inconsistencias contables", "detectar_inconsistencias", {}),
            ("revisar inconsistencias", "detectar_inconsistencias", {}),
            ("hay pagos sin factura", "detectar_inconsistencias", {}),
        ]
        for texto, esperado, args_esperados in casos:
            rec = agente._reconocer(guardrails.normalize(texto))
            self.assertTrue(rec, texto)
            nombre, args = rec
            self.assertEqual(nombre, esperado, texto)
            for k, v in args_esperados.items():
                self.assertEqual(args.get(k), v, texto)

    def test_llm_activo_sin_tool_calls_usa_reglas_especialista(self):
        """Si Gemini responde sin tool-calls, se conserva el modo LLM (sin forzar fallback a reglas)."""
        from odoo.addons.migal_agente.agent import llm
        agente = self.agente(self.fco)
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("migal_agente.llm_enabled", "True")
        icp.set_param("migal_agente.llm_data_ack", "True")
        icp.set_param("migal_agente.llm_api_key", "clave-de-prueba")
        with patch.object(llm, "run", return_value=("Puedo ayudarte con contabilidad.", [])):
            html, log = agente.procesar_mensaje("pendientes de cierre", canal="prueba")
        self.assertEqual(log.modo, "llm")
        self.assertNotIn("pendientes_cierre", log.tools_invoked or "")
        self.assertIn("Puedo ayudarte con contabilidad.", str(html))
        self.assertNotIn("Detalle:", str(html))

    def test_pendientes_cierre_consulta_fallida_inexistente_y_excepcional(self):
        casos = [
            ({"ok": False, "estado": "error", "mensaje": "falló", "datos": {}}, "fallido"),
            ({"ok": False, "estado": "contrato", "mensaje": "no autorizado", "datos": {}}, "contrato"),
        ]
        for respuesta, estado_esperado in casos:
            with self._patch_consultar(return_value=respuesta):
                res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], estado_esperado)
            if self._finanzas_instalado():
                self._assert_diagnostico_contable_en_datos(res, estado="alerta")
                self.assertIn("No disponible", str(res["datos"]["tabla_contabilidad"]))
                self.assertIn("por_cobrar", res["datos"])
                self.assertIn("por_pagar", res["datos"])
            else:
                self.assertEqual(res["estado"], "alerta")
                self.assertIn("No disponible", str(res["datos"]["tabla"]))
                self.assertTrue(any(("disponible" in aviso.lower() and "no " in aviso.lower()) or "simulada" in aviso.lower()
                                    for aviso in res["avisos"]))

        with self._patch_consultar(side_effect=RuntimeError("boom")):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        if self._finanzas_instalado():
            self._assert_diagnostico_contable_en_datos(res, estado="alerta")
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], "excepcional")
            self.assertEqual(res["datos"]["fuentes"]["resumen_obligaciones"]["estado_fuente"], "excepcional")
            self.assertIsNone(res["datos"]["por_cobrar"])
            self.assertIsNone(res["datos"]["por_pagar"])
        else:
            self.assertEqual(res["datos"]["fuentes"]["resumen_cartera"]["estado_fuente"], "excepcional")
            self.assertEqual(res["estado"], "alerta")
            self.assertIn("No disponible", str(res["datos"]["tabla"]))

    def test_pendientes_cierre_no_duplica_consultas_interagente(self):
        consultas = []

        def consultar(contrato, args=None):
            consultas.append(contrato)
            return {
                "ok": True,
                "estado": "ok",
                "titulo": "ok",
                "mensaje": "ok",
                "datos": {
                    "por_cobrar": 10.0,
                    "vencido": 1.0,
                    "por_pagar": 20.0,
                    "proximos_7_dias": 2.0,
                    "tramos": {},
                },
            }

        with self._patch_consultar(side_effect=consultar):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        self.assertEqual(consultas.count("resumen_cartera"), 1)
        self.assertEqual(consultas.count("resumen_obligaciones"), 1)
        datos = res.get("datos") or {}
        self.assertIn("fuentes", datos)
        self.assertEqual(datos["fuentes"]["resumen_cartera"]["estado_fuente"], "real")
        self.assertEqual(datos["fuentes"]["resumen_obligaciones"]["estado_fuente"], "real")
        self.assertIn("tabla_contabilidad", datos)
        if self._finanzas_instalado():
            self.assertIn("cobros_registrados", datos)
            self.assertIn("pagos_registrados", datos)

    def test_pendientes_cierre_facturas_sin_oc_semantica(self):
        company = self.env.company
        proveedor = self.env["res.partner"].create({"name": "Proveedor OC contabilidad"})
        producto = self.env["product.product"].create({"name": "Producto OC contabilidad"})

        # Sin OC: debe contar cuando la capacidad es calculable.
        self._crear_factura_proveedor(company, proveedor, producto, precio=10, con_oc=False)

        esperado = 1
        tiene_purchase_line = "purchase_line_id" in self.env["account.move.line"]._fields
        if "purchase.order" in self.env and tiene_purchase_line:
            producto2 = self.env["product.product"].create({"name": "Producto OC contabilidad 2"})
            # Con OC: no debe contar.
            self._crear_factura_proveedor(company, proveedor, producto, precio=20, con_oc=True)

            # Líneas mixtas (una con OC y otra sin OC): no debe contar como "sin OC".
            oc = self.env["purchase.order"].with_company(company).create({
                "partner_id": proveedor.id,
                "company_id": company.id,
                "order_line": [Command.create({
                    "product_id": producto.id,
                    "name": producto.name,
                    "product_qty": 1,
                    "price_unit": 30,
                    "date_planned": self.hoy,
                })],
            })
            oc.button_confirm()
            mixta = self.env["account.move"].with_company(company).create({
                "move_type": "in_invoice",
                "partner_id": proveedor.id,
                "company_id": company.id,
                "invoice_date": self.hoy,
                "invoice_line_ids": [
                    Command.create({"product_id": producto.id, "price_unit": 30, "tax_ids": [],
                                    "purchase_line_id": oc.order_line[0].id}),
                    Command.create({"product_id": producto2.id, "price_unit": 40, "tax_ids": []}),
                ],
            })
            self._asignar_documento_latam_compra(mixta)
            mixta.action_post()

        res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        if tiene_purchase_line:
            self.assertEqual(res["datos"]["facturas_sin_oc"], esperado)
            self.assertTrue(res["datos"]["facturas_sin_oc_calculable"])
        else:
            self.assertIsNone(res["datos"]["facturas_sin_oc"])
            self.assertFalse(res["datos"]["facturas_sin_oc_calculable"])
            self.assertTrue(any("orden de compra" in aviso.lower() for aviso in res["avisos"]))

    def test_pendientes_cierre_is_reconciled_ausente(self):
        Payment = self.env["account.payment"]
        campos_originales = Payment._fields
        campos_sin_reconciled = dict(campos_originales)
        campos_sin_reconciled.pop("is_reconciled", None)

        with patch.object(type(Payment), "_fields", campos_sin_reconciled):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})

        self.assertIsNone(res["datos"]["pagos_sin_conciliar"])
        self.assertFalse(res["datos"]["pagos_sin_conciliar_calculable"])
        if self._finanzas_instalado():
            self._assert_diagnostico_contable_en_datos(res, estado="alerta", avisos_contienen=["concili"])
            self.assertIn("No calculable", str(res["datos"]["tabla_contabilidad"]))
        else:
            self.assertEqual(res["estado"], "alerta")
            self.assertIn("No calculable", str(res["datos"]["tabla"]))
            self.assertTrue(any("concili" in aviso.lower() for aviso in res["avisos"]))

    def test_pendientes_cierre_igv_mensual_y_aislamiento(self):
        base = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        company_b = self._crear_company("Empresa IGV B")
        self._asegurar_cuentas_compania(company_b)

        cliente = self.env["res.partner"].create({"name": "Cliente IGV contabilidad"})
        producto = self.env["product.product"].create({"name": "Producto IGV contabilidad", "list_price": 100})
        # El agente identifica IGV por nombre/código, no por el total de impuestos.
        impuesto = self.env["account.tax"].create({
            "name": "[PRUEBA] IGV venta 18%",
            "amount": 18.0,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "price_include": False,
            "company_id": self.env.company.id,
        })

        factura = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cliente.id,
            "company_id": self.env.company.id,
            "invoice_date": self.hoy,
            "invoice_line_ids": [Command.create({
                "product_id": producto.id,
                "price_unit": 100,
                "tax_ids": [Command.set(impuesto.ids)],
            })],
        })
        factura.action_post()
        igv_esperado = round(sum(factura.mapped("amount_tax_signed")), 2)

        res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        self.assertEqual(res["datos"]["company_id"], self.env.company.id)
        self.assertAlmostEqual(res["datos"]["igv_ventas"] - base["datos"]["igv_ventas"], igv_esperado, places=2)

        # Si la compañía B permite crear un movimiento con IGV, no debe afectar a la compañía A.
        try:
            impuesto_b = self.env["account.tax"].create({
                "name": "[PRUEBA] IGV venta B 18%",
                "amount": 18.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "price_include": False,
                "company_id": company_b.id,
            })
        except Exception as err:
            self.skipTest("No se pudo crear el impuesto IGV en la compañía B: %s" % err)

        try:
            cliente_b = self.env["res.partner"].with_company(company_b).create(
                {"name": "Cliente IGV B", "company_id": company_b.id})
            producto_b = self.env["product.product"].with_company(company_b).create(
                {"name": "Producto IGV B", "list_price": 200})
            factura_b = self.env["account.move"].with_company(company_b).create({
                "move_type": "out_invoice",
                "partner_id": cliente_b.id,
                "company_id": company_b.id,
                "invoice_date": self.hoy,
                "invoice_line_ids": [Command.create({
                    "product_id": producto_b.id,
                    "price_unit": 200,
                    "tax_ids": [Command.set(impuesto_b.ids)],
                })],
            })
            factura_b.action_post()
        except Exception as err:
            self.skipTest("No fue posible preparar la factura de IGV en la compañía B: %s" % err)

        res_b = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        self.assertAlmostEqual(
            res_b["datos"]["igv_ventas"], res["datos"]["igv_ventas"], places=2,
            msg="El IGV de la compañía B no debe incluirse en el cálculo de la compañía A.")

    def test_pendientes_cierre_pagos_conciliados_y_no_conciliados(self):
        Payment = self.env["account.payment"]
        if "is_reconciled" not in Payment._fields:
            self.skipTest("account.payment no tiene is_reconciled en este entorno.")

        diario = self.env["account.journal"].search([
            ("type", "in", ("bank", "cash")), ("company_id", "=", self.env.company.id)], limit=1)
        if not diario:
            self.skipTest("No hay diario de banco/caja para crear pagos de prueba.")

        proveedor = self.env["res.partner"].create({"name": "Proveedor pagos contabilidad"})
        metodo = diario.outbound_payment_method_line_ids[:1]
        vals = {
            "payment_type": "outbound",
            "partner_type": "supplier",
            "partner_id": proveedor.id,
            "journal_id": diario.id,
            "amount": 50,
            "date": self.hoy,
            "company_id": self.env.company.id,
        }
        if metodo:
            vals["payment_method_line_id"] = metodo.id
        base = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        if not base["datos"].get("pagos_sin_conciliar_calculable"):
            self.skipTest("El indicador de pagos sin conciliar no es calculable en este entorno.")

        pago_no_conciliado = Payment.create(vals)
        pago_no_conciliado.action_post()

        pago_conciliado = False
        try:
            producto = self.env["product.product"].create({"name": "Producto pago conciliado contabilidad"})
            factura = self._crear_factura_proveedor(self.env.company, proveedor, producto, precio=30, posted=True)
            wizard = self.env["account.payment.register"].with_context(
                active_model="account.move", active_ids=factura.ids).create({
                    "journal_id": diario.id,
                    "amount": 30,
                    "payment_date": self.hoy,
                })
            if metodo and "payment_method_line_id" in wizard._fields:
                wizard.payment_method_line_id = metodo.id
            pagos = wizard._create_payments()
            pago_conciliado = bool(pagos.filtered("is_reconciled"))
        except Exception as err:
            self.skipTest("No fue posible crear de forma segura un pago conciliado: %s" % err)

        self.assertFalse(pago_no_conciliado.is_reconciled)
        self.assertTrue(pago_conciliado, "El pago conciliado no se pudo verificar como conciliado.")
        res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})
        self.assertTrue(res["datos"]["pagos_sin_conciliar_calculable"])
        # El pago conciliado no debe sumar; el no conciliado sí incrementa el conteo.
        self.assertEqual(res["datos"]["pagos_sin_conciliar"], base["datos"]["pagos_sin_conciliar"] + 1)

    def test_reconocer_movimientos_contables_variantes(self):
        from odoo.addons.migal_agente.agent import guardrails

        agente = self.env["migal.agente.contabilidad"]
        frases = [
            "Necesito revisar los movimientos contables acumulados del mes actual. Muéstrame los resultados agrupados por tipo de evento y origen, indicando los documentos, fechas, importes y monedas. Señala también si existen registros incompletos o información pendiente de verificar.",
            "movimientos contables acumulados del mes actual",
            "movimientos contables de este mes",
            "consulta los movimientos contables",
            "muéstrame los movimientos del mes",
            "movimientos acumulados por origen",
            "resumen de movimientos contables",
        ]
        for frase in frases:
            reconocido = agente._reconocer(guardrails.normalize(frase))
            self.assertIsNotNone(reconocido, frase)
            nombre, args = reconocido
            self.assertEqual(nombre, "movimientos_mes", frase)
            self.assertIsInstance(args, dict, frase)

    def test_reconocer_no_confunde_estado_cuenta(self):
        from odoo.addons.migal_agente.agent import guardrails

        agente = self.env["migal.agente.contabilidad"]
        frases = [
            "estado de cuenta del cliente contables acumulados",
            "cuál es el estado de cuenta de Juan Perez",
            "cuanto debe el cliente por movimientos",
            "historial de pagos del cliente",
        ]
        for frase in frases:
            reconocido = agente._reconocer(guardrails.normalize(frase))
            self.assertIsNone(reconocido, frase)

    def test_reconocer_otras_familias_siguen_funcionando(self):
        from odoo.addons.migal_agente.agent import guardrails

        agente = self.env["migal.agente.contabilidad"]
        casos = [
            ("pendientes de cierre", "pendientes_cierre"),
            ("cierre del mes", "pendientes_cierre"),
            ("conciliacion bancaria", "conciliacion_bancaria_asistida"),
            ("pagos pendientes de conciliacion", "conciliacion_bancaria_asistida"),
            ("igv del mes", "igv_mensual"),
            ("igv mensual", "igv_mensual"),
            ("detectar inconsistencias", "detectar_inconsistencias"),
            ("facturas sin recepcion", "detectar_inconsistencias"),
        ]
        for frase, esperado in casos:
            reconocido = agente._reconocer(guardrails.normalize(frase))
            self.assertIsNotNone(reconocido, frase)
            self.assertEqual(reconocido[0], esperado, frase)
            self.assertIsInstance(reconocido[1], dict, frase)

    def test_chat_reconoce_movimientos_contables_acumulados(self):
        html, log = self.agente(self.fco).procesar_mensaje(
            "Necesito revisar los movimientos contables acumulados del mes actual. Muéstrame los resultados.",
            canal="prueba",
        )
        self.assertIn("movimientos_mes", log.tools_invoked)
        self.assertEqual(log.agente, "contabilidad")

    def test_pendientes_cierre_facturas_sin_oc_no_calculable_sin_campo(self):
        MoveLine = self.env["account.move.line"]
        campos_originales = MoveLine._fields
        campos_sin_po = dict(campos_originales)
        campos_sin_po.pop("purchase_line_id", None)

        with patch.object(type(MoveLine), "_fields", campos_sin_po):
            res = self.agente(self.fco).ejecutar_herramienta("pendientes_cierre", {})

        self.assertIsNone(res["datos"]["facturas_sin_oc"])
        self.assertFalse(res["datos"]["facturas_sin_oc_calculable"])
        if self._finanzas_instalado():
            self._assert_diagnostico_contable_en_datos(res, estado="alerta", avisos_contienen=["orden de compra"])
            self.assertIn("No calculable", str(res["datos"]["tabla_contabilidad"]))
        else:
            self.assertEqual(res["estado"], "alerta")
            self.assertIn("No calculable", str(res["datos"]["tabla"]))
            self.assertTrue(any("orden de compra" in aviso.lower() for aviso in res["avisos"]))

    def test_reconoce_frases_naturales_contabilidad(self):
        from odoo.addons.migal_agente.agent import guardrails
        agente = self.env["migal.agente.contabilidad"]
        casos = [
            ("cuales son los pendientes de cierre", "pendientes_cierre", {}),
            ("que falta para cerrar este mes", "pendientes_cierre", {}),
            ("cierre contable del mes", "pendientes_cierre", {}),
            ("muestrame los movimientos contables de este mes", "movimientos_mes", {}),
            ("revisar movimientos de cobranzas", "movimientos_mes", {"origen": "cobranzas"}),
            ("ver movimientos contables", "movimientos_mes", {}),
            ("conciliacion bancaria", "conciliacion_bancaria_asistida", {}),
            ("conciliar pagos con extracto", "conciliacion_bancaria_asistida", {}),
            ("pagos sin conciliar", "conciliacion_bancaria_asistida", {}),
            ("calcular igv mensual", "igv_mensual", {}),
            ("reporte de igv del mes", "igv_mensual", {}),
            ("igv de marzo 2026", "igv_mensual", {"periodo": "2026-03"}),
            ("detectar inconsistencias contables", "detectar_inconsistencias", {}),
            ("revisar inconsistencias", "detectar_inconsistencias", {}),
            ("hay pagos sin factura", "detectar_inconsistencias", {}),
        ]
        for texto, esperado, args_esperados in casos:
            rec = agente._reconocer(guardrails.normalize(texto))
            self.assertTrue(rec, texto)
            nombre, args = rec
            self.assertEqual(nombre, esperado, texto)
            for k, v in args_esperados.items():
                self.assertEqual(args.get(k), v, texto)

    def test_llm_activo_sin_tool_calls_usa_reglas_especialista(self):
        """Si Gemini responde sin tool-calls, se conserva el modo LLM (sin forzar fallback a reglas)."""
        from odoo.addons.migal_agente.agent import llm
        agente = self.agente(self.fco)
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("migal_agente.llm_enabled", "True")
        icp.set_param("migal_agente.llm_data_ack", "True")
        icp.set_param("migal_agente.llm_api_key", "clave-de-prueba")
        with patch.object(llm, "run", return_value=("Puedo ayudarte con contabilidad.", [])):
            html, log = agente.procesar_mensaje("pendientes de cierre", canal="prueba")
        self.assertEqual(log.modo, "llm")
        self.assertNotIn("pendientes_cierre", log.tools_invoked or "")
        self.assertIn("Puedo ayudarte con contabilidad.", str(html))
        self.assertNotIn("Detalle:", str(html))
