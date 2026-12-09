"""Pruebas del Bloque 1: acumulación idempotente de eventos EV-038/040/043/055.

El receptor resuelve el documento real antes de acumular. Por eso las pruebas crean
facturas y pagos reales (publicados) y emiten el evento con sus datos reales, igual que
hacen los agentes de Cobranzas y Pagos.
"""
import calendar
from datetime import date
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_contabilidad")
class TestContabilidadEventosMes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.periodo_actual = cls.hoy.strftime("%Y-%m")
        cls.fco = new_test_user(cls.env, login="fco_ev_cont", groups="account.group_account_invoice")
        cls.ger = new_test_user(
            cls.env, login="ger_ev_cont",
            groups="sales_team.group_sale_manager,account.group_account_manager",
        )
        cls.ven = new_test_user(cls.env, login="ven_ev_cont", groups="sales_team.group_sale_salesman")
        cls.sin_rol = new_test_user(cls.env, login="base_ev_cont", groups="base.group_user")
        cls.producto = cls.env["product.product"].create({"name": "[PRUEBA] Producto eventos"})

    def agente(self, user):
        return self.env["migal.agente"].with_user(user)

    def _emitir(self, evento, datos, desde):
        return self.env["migal.agente"].emitir(evento, datos, desde=desde)

    def _asignar_documento_latam(self, factura):
        if "l10n_latam_document_number" not in factura._fields:
            return
        if not factura.l10n_latam_use_documents:
            return
        seq = getattr(self, "_latam_seq", 0) + 1
        self._latam_seq = seq
        factura.l10n_latam_document_number = "F001-%08d" % seq

    def _crear_factura(self, move_type, partner, precio=100.0, *, fecha=None, posted=True, company=None):
        company = company or self.env.company
        move = self.env["account.move"].with_company(company).create({
            "move_type": move_type,
            "partner_id": partner.id,
            "company_id": company.id,
            "invoice_date": fecha or self.hoy,
            "invoice_line_ids": [Command.create({
                "product_id": self.producto.id,
                "name": "[PRUEBA] Línea evento",
                "price_unit": precio,
                "quantity": 1.0,
                "tax_ids": [Command.clear()],
            })],
        })
        self._asignar_documento_latam(move)
        if posted:
            move.action_post()
        return move

    def _diario_banco(self, company=None):
        company = company or self.env.company
        return self.env["account.journal"].search([
            ("type", "in", ("bank", "cash")), ("company_id", "=", company.id)], limit=1)

    def _crear_pago(self, partner, monto, *, tipo="inbound", partner_type="customer",
                    fecha=None, company=None):
        company = company or self.env.company
        diario = self._diario_banco(company)
        if not diario:
            self.skipTest("No hay diario de banco/caja para crear el pago de prueba.")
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
            "date": fecha or self.hoy,
            "company_id": company.id,
            "memo": "[PRUEBA] Pago evento",
        }
        if metodo:
            vals["payment_method_line_id"] = metodo.id
        pago = self.env["account.payment"].with_company(company).create(vals)
        pago.action_post()
        return pago

    def _datos_factura(self, factura, campo="factura", tercero="cliente"):
        return {
            campo: factura.name,
            tercero: factura.partner_id.display_name,
            "monto": factura.amount_total,
            "vencimiento": str(factura.invoice_date_due or ""),
        }

    def _buscar(self, evento, documento, company=None):
        company = company or self.env.company
        return self.env["migal.contabilidad.movimiento"].search([
            ("company_id", "=", company.id),
            ("evento", "=", evento),
            ("documento", "=", documento),
        ])

    def test_recepcion_ev038_desde_factura_real(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Venta Evento"})
        factura = self._crear_factura("out_invoice", cliente, 300.0)
        entregados = self._emitir("EV-038", self._datos_factura(factura), desde="cobranzas")
        self.assertIn("contabilidad", entregados)

        movs = self._buscar("EV-038", factura.name)
        self.assertEqual(len(movs), 1)
        self.assertEqual(movs.origen_agente, "cobranzas")
        self.assertEqual(movs.tipo_movimiento, "venta")
        self.assertEqual(movs.res_model, "account.move")
        self.assertEqual(movs.res_id, factura.id)
        self.assertEqual(movs.currency_id, factura.currency_id)
        self.assertAlmostEqual(movs.monto, factura.amount_total, places=2)
        self.assertEqual(movs.fecha_evento, factura.invoice_date)
        self.assertEqual(movs.periodo, factura.invoice_date.strftime("%Y-%m"))

    def test_recepcion_ev040_desde_factura_real(self):
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Compra Evento"})
        factura = self._crear_factura("in_invoice", proveedor, 1200.5)
        # Si la arquitectura integrada auto-acumula EV-040 al publicar, limpiamos para
        # validar el camino manual de recepción con payload explícito.
        auto = self._buscar("EV-040", factura.name).filtered(lambda m: m.res_id == factura.id)
        if auto:
            auto.sudo().unlink()
        datos = {
            "factura": factura.name,
            "proveedor": factura.partner_id.display_name,
            "monto": factura.amount_total,
            "orden_compra": "P00020",
        }
        entregados = self._emitir("EV-040", datos, desde="pagos")
        self.assertIn("contabilidad", entregados)

        movs = self._buscar("EV-040", factura.name)
        self.assertEqual(len(movs), 1)
        self.assertEqual(movs.origen_agente, "pagos")
        self.assertEqual(movs.tipo_movimiento, "compra")
        self.assertEqual(movs.orden_compra, "P00020")

    def test_recepcion_ev043_y_ev055_desde_pagos_reales(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Cobro Evento"})
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Pago Evento"})
        cobro = self._crear_pago(cliente, 200.0, tipo="inbound", partner_type="customer")
        pago = self._crear_pago(proveedor, 450.75, tipo="outbound", partner_type="supplier")

        self._emitir("EV-043", {
            "pago": cobro.name, "cliente": cobro.partner_id.display_name, "monto": cobro.amount,
        }, desde="cobranzas")
        self._emitir("EV-055", {
            "pago": pago.name, "proveedor": pago.partner_id.display_name, "monto": pago.amount,
        }, desde="pagos")

        mov_cobro = self._buscar("EV-043", cobro.name)
        self.assertEqual(len(mov_cobro), 1)
        self.assertEqual(mov_cobro.origen_agente, "cobranzas")
        self.assertEqual(mov_cobro.tipo_movimiento, "cobro")
        self.assertEqual(mov_cobro.res_model, "account.payment")

        mov_pago = self._buscar("EV-055", pago.name)
        self.assertEqual(len(mov_pago), 1)
        self.assertEqual(mov_pago.origen_agente, "pagos")
        self.assertEqual(mov_pago.tipo_movimiento, "pago_proveedor")

    def test_nota_credito_reduce_el_monto_acumulado(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Nota Evento"})
        factura = self._crear_factura("out_invoice", cliente, 100.0)
        nota = self._crear_factura("out_refund", cliente, 40.0)
        self._emitir("EV-038", self._datos_factura(factura), desde="cobranzas")
        self._emitir("EV-038", self._datos_factura(nota), desde="cobranzas")

        mov_factura = self._buscar("EV-038", factura.name)
        mov_nota = self._buscar("EV-038", nota.name)
        self.assertAlmostEqual(mov_factura.monto, factura.amount_total, places=2)
        self.assertAlmostEqual(mov_nota.monto, -nota.amount_total, places=2)
        self.assertEqual(mov_nota.tipo_documento, "out_refund")

    def test_payload_invalido_no_acumula(self):
        Movimiento = self.env["migal.contabilidad.movimiento"]
        antes = Movimiento.search_count([("company_id", "=", self.env.company.id)])
        invalidos = [
            ("EV-038", "cobranzas", {"factura": "", "cliente": "X", "monto": 10}),
            ("EV-038", "cobranzas", {"factura": "F-1", "cliente": "X", "monto": -5}),
            ("EV-038", "cobranzas", {"factura": "F-2", "cliente": "X", "monto": "cien"}),
            ("EV-038", "cobranzas", {"factura": "F-3", "cliente": "X", "monto": True}),
            ("EV-038", "cobranzas", {"factura": "F-4", "cliente": "X", "monto": 10, "vencimiento": "invalida"}),
            ("EV-040", "pagos", {"factura": "F-5", "monto": 10}),
            ("EV-043", "cobranzas", {"pago": "P-1", "cliente": "", "monto": 10}),
            ("EV-055", "pagos", {"pago": "P-2", "proveedor": "Z", "monto": float("nan")}),
            ("EV-038", "cobranzas", {"factura": "X" * 201, "cliente": "X", "monto": 10}),
        ]
        for evento, emisor, payload in invalidos:
            self._emitir(evento, payload, desde=emisor)
        despues = Movimiento.search_count([("company_id", "=", self.env.company.id)])
        self.assertEqual(antes, despues, "Payloads inválidos no deben generar registros acumulados")

    def test_documento_inexistente_no_acumula(self):
        Movimiento = self.env["migal.contabilidad.movimiento"]
        antes = Movimiento.search_count([("company_id", "=", self.env.company.id)])
        self._emitir("EV-038", {
            "factura": "[PRUEBA] F-NO-EXISTE", "cliente": "[PRUEBA] Nadie", "monto": 10.0, "vencimiento": "",
        }, desde="cobranzas")
        despues = Movimiento.search_count([("company_id", "=", self.env.company.id)])
        self.assertEqual(antes, despues, "Un documento no resoluble no debe acumularse")

    def test_reintento_mismo_evento_idempotente(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Dup Evento"})
        factura = self._crear_factura("out_invoice", cliente, 500.0)
        datos = self._datos_factura(factura)
        self._emitir("EV-038", datos, desde="cobranzas")
        self._emitir("EV-038", dict(datos), desde="cobranzas")
        self._emitir("EV-038", dict(datos), desde="cobranzas")
        movs = self._buscar("EV-038", factura.name)
        self.assertEqual(len(movs), 1, "El reintento del mismo evento no debe duplicar")

    def test_distintos_documentos_y_periodos(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Periodos Evento"})
        f_a = self._crear_factura("out_invoice", cliente, 100.0)
        f_b = self._crear_factura("out_invoice", cliente, 100.0)
        for factura in (f_a, f_b):
            self._emitir("EV-038", self._datos_factura(factura), desde="cobranzas")

        mes_anterior = (
            date(self.hoy.year - 1, 12, 15) if self.hoy.month == 1
            else date(self.hoy.year, self.hoy.month - 1, 15)
        )
        f_ant = self._crear_factura("out_invoice", cliente, 250.0, fecha=mes_anterior)
        self._emitir("EV-038", self._datos_factura(f_ant), desde="cobranzas")

        res_actual = self.agente(self.fco).ejecutar_herramienta(
            "movimientos_mes", {"periodo": self.periodo_actual})
        docs_actual = {m["documento"] for m in res_actual["datos"]["movimientos_evento"]}
        self.assertTrue({f_a.name, f_b.name} <= docs_actual)
        self.assertNotIn(f_ant.name, docs_actual)

        res_anterior = self.agente(self.fco).ejecutar_herramienta(
            "movimientos_mes", {"periodo": mes_anterior.strftime("%Y-%m")})
        docs_ant = {m["documento"] for m in res_anterior["datos"]["movimientos_evento"]}
        self.assertIn(f_ant.name, docs_ant)
        self.assertNotIn(f_a.name, docs_ant)

    def test_aislamiento_entre_companias(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Compañía Evento"})
        factura = self._crear_factura("out_invoice", cliente, 111.0)
        self._emitir("EV-038", self._datos_factura(factura), desde="cobranzas")

        company_b = self.env["res.company"].create({"name": "[PRUEBA] Empresa Eventos B"})
        self.env.user.company_ids = [(4, company_b.id)]
        user_b = new_test_user(
            self.env, login="fco_ev_b", groups="account.group_account_invoice",
            company_id=company_b.id, company_ids=[(6, 0, [company_b.id])],
        )
        user_a = new_test_user(
            self.env, login="fco_ev_a", groups="account.group_account_invoice",
            company_id=self.env.company.id, company_ids=[(6, 0, [self.env.company.id])],
        )

        res_a = self.agente(user_a).with_company(self.env.company).ejecutar_herramienta("movimientos_mes", {})
        res_b = self.agente(user_b).with_company(company_b).ejecutar_herramienta("movimientos_mes", {})
        docs_a = {m["documento"] for m in res_a["datos"]["movimientos_evento"]}
        docs_b = {m["documento"] for m in res_b["datos"]["movimientos_evento"]}
        self.assertIn(factura.name, docs_a)
        self.assertNotIn(factura.name, docs_b)

    def test_movimientos_separan_monedas(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Multimoneda"})
        factura = self._crear_factura("out_invoice", cliente, 100.0)
        self._emitir("EV-038", self._datos_factura(factura), desde="cobranzas")

        moneda_company = self.env.company.currency_id
        moneda_extranjera = self.env["res.currency"].search([
            ("id", "!=", moneda_company.id),
            ("active", "in", [True, False]),
        ], limit=1)
        if not moneda_extranjera:
            self.skipTest("No hay una moneda distinta a la de la compañía para probar multimoneda.")
        moneda_extranjera.active = True
        try:
            factura_ext = self.env["account.move"].with_company(self.env.company).create({
                "move_type": "out_invoice",
                "partner_id": cliente.id,
                "company_id": self.env.company.id,
                "invoice_date": self.hoy,
                "currency_id": moneda_extranjera.id,
                "invoice_line_ids": [Command.create({
                    "product_id": self.producto.id,
                    "name": "[PRUEBA] Línea moneda extranjera",
                    "price_unit": 50.0,
                    "quantity": 1.0,
                    "tax_ids": [Command.clear()],
                })],
            })
            factura_ext.action_post()
        except Exception as err:
            self.skipTest("No fue posible publicar una factura en moneda extranjera: %s" % err)
        self._emitir("EV-038", self._datos_factura(factura_ext), desde="cobranzas")

        res = self.agente(self.fco).ejecutar_herramienta("movimientos_mes", {"periodo": self.periodo_actual})
        ventas = res["datos"]["resumen_eventos"]["EV-038"]
        # Verificación por documento creado (robusta ante otros movimientos del periodo).
        movimientos = [m for m in res["datos"]["movimientos_evento"] if m["documento"] in {factura.name, factura_ext.name}]
        self.assertEqual(len(movimientos), 2)
        monedas_docs = {m["moneda"] for m in movimientos}
        self.assertIn(factura.currency_id.name, monedas_docs)
        self.assertIn(moneda_extranjera.name, monedas_docs)
        self.assertEqual(len(monedas_docs), 2)
        self.assertGreaterEqual(len(ventas["montos_por_moneda"]), 2)
        self.assertIsNone(ventas["monto"])
        self.assertTrue(ventas["multimoneda"])

    def test_consulta_movimientos_mes_permisos_chat_y_proteccion(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Chat Evento"})
        factura = self._crear_factura("out_invoice", cliente, 300.0)
        self._emitir("EV-038", self._datos_factura(factura), desde="cobranzas")

        self.assertEqual(self.agente(self.sin_rol).ejecutar_herramienta("movimientos_mes", {})["estado"], "sin_permiso")
        self.assertEqual(self.agente(self.ven).ejecutar_herramienta("movimientos_mes", {})["estado"], "sin_permiso")
        res_ger = self.agente(self.ger).ejecutar_herramienta("movimientos_mes", {"origen": "cobranzas"})
        self.assertTrue(res_ger["ok"])
        self.assertTrue(all(m["origen"] == "cobranzas" for m in res_ger["datos"]["movimientos_evento"]))

        html, log = self.agente(self.fco).procesar_mensaje("movimientos del mes", canal="prueba")
        self.assertIn("movimientos_mes", log.tools_invoked)
        self.assertEqual(log.agente, "contabilidad")
        self.assertIn(factura.name, str(html))

        # Creación directa por RPC bloqueada por el centinela de contexto.
        with self.assertRaises(AccessError):
            self.env["migal.contabilidad.movimiento"].with_user(self.fco).create({
                "evento": "EV-038",
                "origen_agente": "cobranzas",
                "tipo_movimiento": "venta",
                "documento": "FAKE",
                "tercero": "FAKE",
                "monto": 1.0,
                "fecha_evento": self.hoy,
                "periodo": self.periodo_actual,
                "clave_idempotencia": "fake",
            })

    def test_error_en_almacenamiento_controlado(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Error Evento"})
        factura = self._crear_factura("out_invoice", cliente, 10.0)
        Mov = type(self.env["migal.contabilidad.movimiento"])
        with patch.object(Mov, "_registrar_desde_evento", side_effect=RuntimeError("db_error")):
            res = self.env["migal.agente.contabilidad"]._acumular_evento(
                "EV-038", self._datos_factura(factura),
            )
        self.assertFalse(res)

    # ------------------------------------------------------------------
    # H7: fechas, periodos y cobertura
    # ------------------------------------------------------------------
    def test_periodo_usa_fecha_fiscal_cuando_difiere_de_contable(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Fechas"})
        fecha_fiscal = date(self.hoy.year, self.hoy.month, 1)
        fecha_contable = self.hoy
        factura = self._crear_factura("out_invoice", cliente, 77.0, fecha=fecha_fiscal)
        # Forzar fecha contable distinta si el campo es escribible.
        if "date" in factura._fields:
            try:
                factura.write({"date": fecha_contable})
            except Exception:
                pass
        self._emitir("EV-038", self._datos_factura(factura), desde="cobranzas")
        mov = self._buscar("EV-038", factura.name)
        self.assertEqual(len(mov), 1)
        self.assertEqual(mov.fecha_evento, fecha_fiscal)
        self.assertEqual(mov.periodo, fecha_fiscal.strftime("%Y-%m"))
        self.assertEqual(mov.fecha_origen, "invoice_date")

    def test_eventos_en_primer_y_ultimo_dia_del_mes(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Borde Mes"})
        primer = self.hoy.replace(day=1)
        ultimo = date(self.hoy.year, self.hoy.month, calendar.monthrange(self.hoy.year, self.hoy.month)[1])
        f1 = self._crear_factura("out_invoice", cliente, 10.0, fecha=primer)
        f2 = self._crear_factura("out_invoice", cliente, 20.0, fecha=ultimo)
        self._emitir("EV-038", self._datos_factura(f1), desde="cobranzas")
        self._emitir("EV-038", self._datos_factura(f2), desde="cobranzas")
        m1 = self._buscar("EV-038", f1.name)
        m2 = self._buscar("EV-038", f2.name)
        self.assertEqual(m1.periodo, self.periodo_actual)
        self.assertEqual(m2.periodo, self.periodo_actual)
        res = self.agente(self.fco).ejecutar_herramienta("movimientos_mes", {"periodo": self.periodo_actual})
        docs = {m["documento"] for m in res["datos"]["movimientos_evento"]}
        self.assertIn(f1.name, docs)
        self.assertIn(f2.name, docs)

    def test_pago_fuera_del_periodo_consultado_no_aparece(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Fuera Periodo"})
        mes_anterior = (
            date(self.hoy.year - 1, 12, 15) if self.hoy.month == 1
            else date(self.hoy.year, self.hoy.month - 1, 15)
        )
        pago = self._crear_pago(cliente, 33.0, tipo="inbound", partner_type="customer", fecha=mes_anterior)
        self._emitir("EV-043", {"pago": pago.name, "cliente": cliente.display_name, "monto": pago.amount}, desde="cobranzas")
        res = self.agente(self.fco).ejecutar_herramienta("movimientos_mes", {"periodo": self.periodo_actual})
        docs = {m["documento"] for m in res["datos"]["movimientos_evento"]}
        self.assertNotIn(pago.name, docs)

    def test_periodos_invalidos(self):
        # formato inválido por schema: el núcleo devuelve entrada_invalida
        res = self.agente(self.fco).ejecutar_herramienta("movimientos_mes", {"periodo": "2026/12"})
        self.assertFalse(res["ok"])
        self.assertEqual(res["estado"], "entrada_invalida")
        # mes inválido pero formato válido: lo valida el método
        res2 = self.agente(self.fco).ejecutar_herramienta("movimientos_mes", {"periodo": "2026-13"})
        self.assertFalse(res2["ok"])
        self.assertEqual(res2["estado"], "error")

    def test_cobertura_parcial_cuando_falta_evento(self):
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Cobertura"})
        f1 = self._crear_factura("out_invoice", cliente, 10.0)
        f2 = self._crear_factura("out_invoice", cliente, 20.0)
        # Solo emitimos un evento; el otro documento existe en el periodo.
        self._emitir("EV-038", self._datos_factura(f1), desde="cobranzas")
        # Si la arquitectura instalada auto-acumula eventos al publicar, eliminamos el
        # movimiento de f2 para preservar el caso "documento real sin evento acumulado".
        auto_f2 = self._buscar("EV-038", f2.name).filtered(lambda m: m.res_id == f2.id)
        if auto_f2:
            auto_f2.sudo().unlink()
        res = self.agente(self.fco).ejecutar_herramienta("movimientos_mes", {"periodo": self.periodo_actual})
        cobertura = res["datos"]["cobertura"]
        self.assertEqual(cobertura["estado"], "parcial")
        detalle_ev38 = cobertura["detalle"]["EV-038"]
        self.assertGreaterEqual(detalle_ev38["documentos_periodo"], detalle_ev38["eventos_acumulados"] + 1)
        self.assertFalse(detalle_ev38["cubierto"])
        self.assertTrue(any("parcial" in a.lower() for a in res.get("avisos", [])))
        # evita warning de variable no usada; f2 existe intencionalmente
        self.assertTrue(f2.exists())

    def test_separacion_periodos_entre_companias(self):
        company_b = self.env["res.company"].create({"name": "[PRUEBA] Empresa Periodos B"})
        self.env.user.company_ids = [(4, company_b.id)]
        # Prerrequisitos verificables de company B: plan contable y diario de ventas.
        template_code = self.env.company.chart_template
        if not template_code:
            self.skipTest("Prerrequisito ausente: la compañía principal no tiene plan contable.")
        # Prerrequisito presente: un error inesperado en _load debe fallar el test.
        self.env["account.chart.template"]._load(
            template_code=template_code,
            company=company_b,
            install_demo=False,
        )
        journal_b = self.env["account.journal"].search([
            ("type", "=", "sale"), ("company_id", "=", company_b.id)], limit=1)
        if not journal_b:
            self.skipTest("Prerrequisito ausente: company B sin diario de ventas.")

        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Periodo Comp"})
        factura_a = self._crear_factura("out_invoice", cliente, 40.0, company=self.env.company)
        self._emitir("EV-038", self._datos_factura(factura_a), desde="cobranzas")

        # Con prerrequisitos listos, cualquier error al crear/postear/emitir en B es fallo real.
        partner_b = self.env["res.partner"].with_company(company_b).create({"name": "[PRUEBA] Cliente B"})
        factura_b = self._crear_factura("out_invoice", partner_b, 55.0, company=company_b)
        self._emitir("EV-038", self._datos_factura(factura_b), desde="cobranzas")

        user_b = new_test_user(
            self.env, login="fco_periodo_b", groups="account.group_account_invoice",
            company_id=company_b.id, company_ids=[(6, 0, [company_b.id])],
        )
        res_b = self.agente(user_b).with_company(company_b).ejecutar_herramienta(
            "movimientos_mes", {"periodo": self.periodo_actual})
        movs_b = self.env["migal.contabilidad.movimiento"].search([
            ("company_id", "=", company_b.id),
            ("evento", "=", "EV-038"),
            ("res_model", "=", "account.move"),
            ("res_id", "in", [factura_a.id, factura_b.id]),
        ])
        self.assertEqual(set(movs_b.mapped("res_id")), {factura_b.id})
        docs_b = {m["documento"] for m in res_b["datos"]["movimientos_evento"]}
        self.assertIn(factura_b.name, docs_b)

    def _empresa_con_prerrequisitos(self, nombre):
        company = self.env["res.company"].create({"name": nombre})
        self.env.user.company_ids = [(4, company.id)]
        template_code = self.env.company.chart_template
        if not template_code:
            self.skipTest("Prerrequisito ausente: la compañía principal no tiene plan contable.")
        self.env["account.chart.template"]._load(
            template_code=template_code,
            company=company,
            install_demo=False,
        )
        diario_venta = self.env["account.journal"].search([
            ("type", "=", "sale"), ("company_id", "=", company.id)], limit=1)
        diario_compra = self.env["account.journal"].search([
            ("type", "=", "purchase"), ("company_id", "=", company.id)], limit=1)
        diario_banco = self.env["account.journal"].search([
            ("type", "in", ("bank", "cash")), ("company_id", "=", company.id)], limit=1)
        if not diario_venta or not diario_compra or not diario_banco:
            self.skipTest("Prerrequisito ausente: la compañía de prueba no tiene diarios necesarios.")
        return company

    def test_cobertura_filtrada_origen_cobranzas_ignora_pagos(self):
        company = self._empresa_con_prerrequisitos("[PRUEBA] Cobertura Cobranzas")
        cliente = self.env["res.partner"].with_company(company).create({"name": "[PRUEBA] Cliente Cobertura C"})
        proveedor = self.env["res.partner"].with_company(company).create({"name": "[PRUEBA] Proveedor Cobertura C"})
        factura_cliente = self._crear_factura("out_invoice", cliente, 10.0, company=company)
        self._crear_factura("in_invoice", proveedor, 20.0, company=company)  # documento de pagos, sin evento
        self._emitir("EV-038", self._datos_factura(factura_cliente), desde="cobranzas")

        agente = self.env["migal.agente.contabilidad"].with_company(company)
        res = agente.movimientos_mes(periodo=self.periodo_actual, origen="cobranzas")
        cobertura = res["datos"]["cobertura"]
        self.assertEqual(cobertura["estado"], "disponible")
        self.assertEqual(cobertura["origen"], "cobranzas")
        self.assertEqual(set(cobertura["detalle"].keys()), {"EV-038", "EV-043"})
        self.assertTrue(cobertura["detalle"]["EV-038"]["cubierto"])

    def test_cobertura_filtrada_origen_pagos_ignora_cobranzas(self):
        company = self._empresa_con_prerrequisitos("[PRUEBA] Cobertura Pagos")
        cliente = self.env["res.partner"].with_company(company).create({"name": "[PRUEBA] Cliente Cobertura P"})
        proveedor = self.env["res.partner"].with_company(company).create({"name": "[PRUEBA] Proveedor Cobertura P"})
        self._crear_factura("out_invoice", cliente, 10.0, company=company)  # documento de cobranzas, sin evento
        factura_prov = self._crear_factura("in_invoice", proveedor, 20.0, company=company)
        self._emitir("EV-040", {
            "factura": factura_prov.name,
            "proveedor": factura_prov.partner_id.display_name,
            "monto": factura_prov.amount_total,
            "orden_compra": "",
        }, desde="pagos")

        agente = self.env["migal.agente.contabilidad"].with_company(company)
        res = agente.movimientos_mes(periodo=self.periodo_actual, origen="pagos")
        cobertura = res["datos"]["cobertura"]
        self.assertEqual(cobertura["estado"], "disponible")
        self.assertEqual(cobertura["origen"], "pagos")
        self.assertEqual(set(cobertura["detalle"].keys()), {"EV-040", "EV-055"})
        self.assertTrue(cobertura["detalle"]["EV-040"]["cubierto"])

    def test_cobertura_global_sin_filtro_incluye_todos_los_eventos(self):
        company = self._empresa_con_prerrequisitos("[PRUEBA] Cobertura Global")
        cliente = self.env["res.partner"].with_company(company).create({"name": "[PRUEBA] Cliente Global"})
        proveedor = self.env["res.partner"].with_company(company).create({"name": "[PRUEBA] Proveedor Global"})
        factura_cliente = self._crear_factura("out_invoice", cliente, 10.0, company=company)
        factura_prov = self._crear_factura("in_invoice", proveedor, 20.0, company=company)
        # Documento de pago real sin evento EV-043: fuerza diferencia de cobertura global.
        pago = self._crear_pago(cliente, 5.0, tipo="inbound", partner_type="customer", company=company)
        self._emitir("EV-038", self._datos_factura(factura_cliente), desde="cobranzas")
        self._emitir("EV-040", {
            "factura": factura_prov.name,
            "proveedor": factura_prov.partner_id.display_name,
            "monto": factura_prov.amount_total,
            "orden_compra": "",
        }, desde="pagos")
        # Si la arquitectura integrada auto-acumula EV-043 al registrar el pago, lo
        # eliminamos para mantener el caso "documento real sin evento acumulado".
        auto_pago = self.env["migal.contabilidad.movimiento"].sudo().search([
            ("company_id", "=", company.id),
            ("evento", "=", "EV-043"),
            ("res_model", "=", "account.payment"),
            ("res_id", "=", pago.id),
        ])
        if auto_pago:
            auto_pago.unlink()

        agente = self.env["migal.agente.contabilidad"].with_company(company)
        res = agente.movimientos_mes(periodo=self.periodo_actual)
        cobertura = res["datos"]["cobertura"]
        self.assertEqual(cobertura["origen"], "global")
        self.assertEqual(set(cobertura["detalle"].keys()), {"EV-038", "EV-040", "EV-043", "EV-055"})
        # Hay docs emitidos para EV-038/EV-040, pero existe un pago real sin EV-043 => parcial global.
        self.assertEqual(cobertura["estado"], "parcial")
        self.assertFalse(cobertura["detalle"]["EV-043"]["cubierto"])

    # ------------------------------------------------------------------
    # Seguridad de atribución de eventos (documento + tercero)
    # ------------------------------------------------------------------
    def test_rechaza_ev038_tercero_incorrecto_no_acumula(self):
        cliente_real = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Real EV038"})
        factura = self._crear_factura("out_invoice", cliente_real, 100.0)
        # Si la arquitectura integrada auto-acumula el evento, se elimina para probar el rechazo.
        auto = self.env["migal.contabilidad.movimiento"].sudo().search([
            ("company_id", "=", self.env.company.id), ("evento", "=", "EV-038"),
            ("res_model", "=", "account.move"), ("res_id", "=", factura.id),
        ])
        if auto:
            auto.unlink()
        antes = self._buscar("EV-038", factura.name)
        self.assertFalse(antes)

        datos = dict(self._datos_factura(factura), cliente="[PRUEBA] Cliente Intruso EV038")
        with self.assertLogs("odoo.addons.migal_agente_contabilidad.models.agente", level="WARNING") as logs:
            self._emitir("EV-038", datos, desde="cobranzas")

        self.assertFalse(self._buscar("EV-038", factura.name))
        self.assertTrue(any("rechazado" in m.lower() for m in logs.output))

        # Un evento válido posterior del mismo documento sí se procesa.
        self._emitir("EV-038", self._datos_factura(factura), desde="cobranzas")
        movs = self._buscar("EV-038", factura.name)
        self.assertEqual(len(movs), 1)
        self.assertEqual(movs.tercero, factura.partner_id.display_name)

    def test_rechaza_ev043_tercero_incorrecto_no_acumula(self):
        cliente_real = self.env["res.partner"].create({"name": "[PRUEBA] Cliente Real EV043"})
        pago = self._crear_pago(cliente_real, 55.0, tipo="inbound", partner_type="customer")
        auto = self.env["migal.contabilidad.movimiento"].sudo().search([
            ("company_id", "=", self.env.company.id), ("evento", "=", "EV-043"),
            ("res_model", "=", "account.payment"), ("res_id", "=", pago.id),
        ])
        if auto:
            auto.unlink()
        antes = self._buscar("EV-043", pago.name)
        self.assertFalse(antes)

        datos = {"pago": pago.name, "cliente": "[PRUEBA] Cliente Intruso EV043", "monto": pago.amount}
        with self.assertLogs("odoo.addons.migal_agente_contabilidad.models.agente", level="WARNING"):
            self._emitir("EV-043", datos, desde="cobranzas")

        self.assertFalse(self._buscar("EV-043", pago.name))

        # Evento válido posterior se procesa.
        self._emitir("EV-043", {"pago": pago.name, "cliente": pago.partner_id.display_name, "monto": pago.amount}, desde="cobranzas")
        movs = self._buscar("EV-043", pago.name)
        self.assertEqual(len(movs), 1)
        self.assertEqual(movs.tercero, pago.partner_id.display_name)

    def test_rechaza_ev040_documento_ambiguo_no_acumula(self):
        company_b = self._empresa_con_prerrequisitos("[PRUEBA] Empresa Ambigua EV040")
        self.env.user.company_ids = [(4, company_b.id)]
        ctx = dict(self.env.context, allowed_company_ids=[self.env.company.id, company_b.id])
        self.env = self.env(context=ctx)
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] Proveedor Ambiguo EV040"})
        factura_a = self._crear_factura("in_invoice", proveedor, 10.0, company=self.env.company)
        factura_b = self._crear_factura("in_invoice", proveedor, 20.0, company=company_b)
        # Fuerza ambigüedad: mismo nombre de documento y mismo tercero en dos compañías accesibles.
        self.env.cr.execute("UPDATE account_move SET name=%s WHERE id=%s", (factura_a.name, factura_b.id))
        self.env.invalidate_all()
        factura_b.invalidate_recordset(["name"])

        # Limpia auto-acumulaciones si la integración emitió al publicar.
        for fac, comp in ((factura_a, self.env.company), (factura_b, company_b)):
            auto = self.env["migal.contabilidad.movimiento"].sudo().search([
                ("company_id", "=", comp.id), ("evento", "=", "EV-040"),
                ("res_model", "=", "account.move"), ("res_id", "=", fac.id),
            ])
            if auto:
                auto.unlink()

        datos = {
            "factura": factura_a.name,
            "proveedor": proveedor.display_name,
            "monto": factura_a.amount_total,
            "orden_compra": "",
        }
        with self.assertLogs("odoo.addons.migal_agente_contabilidad.models.agente", level="WARNING") as logs:
            self._emitir("EV-040", datos, desde="pagos")

        self.assertFalse(self._buscar("EV-040", factura_a.name, company=self.env.company))
        self.assertFalse(self._buscar("EV-040", factura_a.name, company=company_b))
        self.assertTrue(any("rechazado" in m.lower() for m in logs.output))

        # Un evento válido posterior (documento único) sí se procesa.
        factura_c = self._crear_factura("in_invoice", proveedor, 30.0, company=self.env.company)
        self._emitir("EV-040", {
            "factura": factura_c.name,
            "proveedor": proveedor.display_name,
            "monto": factura_c.amount_total,
            "orden_compra": "",
        }, desde="pagos")
        self.assertEqual(len(self._buscar("EV-040", factura_c.name, company=self.env.company)), 1)
