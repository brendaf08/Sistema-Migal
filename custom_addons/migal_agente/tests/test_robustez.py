"""Pruebas de robustez: ningún fallo interrumpe al usuario ni muestra mensajes técnicos."""
from odoo.exceptions import AccessError, MissingError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..agent import contracts, errores

TECNICO = ("Traceback", "psycopg", "Operation:", "enough rights", "not allowed to access", "NoneType")


@tagged("post_install", "-at_install", "migal_agente")
class TestRobustez(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.ger = new_test_user(cls.env, login="ger_robustez",
                                groups="sales_team.group_sale_manager,account.group_account_manager")
        cls.sin_rol = new_test_user(cls.env, login="sinrol_robustez", groups="base.group_user")
        cls.Agente = cls.env["migal.agente"].with_user(cls.ger)

    def _sin_tecnico(self, texto):
        for marca in TECNICO:
            self.assertNotIn(marca, str(texto))

    # Validación de entrada ----------------------------------------------
    def test_numero_infinito_o_nan_se_rechaza(self):
        for valor in (float("inf"), float("-inf"), float("nan")):
            res = self.Agente.ejecutar_herramienta("cotizaciones_por_vencer", {"dias": valor})
            self.assertFalse(res["ok"])
            self.assertEqual(res["estado"], "entrada_invalida", valor)

    def test_texto_con_nul_o_solo_espacios(self):
        res = self.Agente.ejecutar_herramienta("consultar_situacion_credito", {"cliente": "\x00"})
        self.assertEqual(res["estado"], "entrada_invalida")
        res = self.Agente.ejecutar_herramienta("consultar_situacion_credito", {"cliente": "   "})
        self.assertEqual(res["estado"], "entrada_invalida")
        res = self.Agente.ejecutar_herramienta("consultar_situacion_credito", {"cliente": "Zz\x00Zz"})
        self.assertNotEqual(res["titulo"], "Error interno")
        self.assertNotIn("\x00", str(res))

    def test_limpiar_texto(self):
        self.assertEqual(errores.limpiar_texto("a\x00b\x07c\n"), "abc\n")
        self.assertEqual(len(errores.limpiar_texto("x" * 5000)), errores.MAX_TEXTO)

    # Traducción de excepciones ------------------------------------------
    def test_traducir_excepciones(self):
        estado, _t, msg, _e = errores.traducir(AccessError("You do not have enough rights ... User: 7"))
        self.assertEqual(estado, "sin_permiso")
        self._sin_tecnico(msg)
        estado, _t, msg, _e = errores.traducir(MissingError("Record does not exist"))
        self.assertEqual(estado, "no_encontrado")
        estado, _t, msg, _e = errores.traducir(UserError("Falta la fecha de emisión."))
        self.assertEqual(msg, "Falta la fecha de emisión.")
        estado, _t, msg, _e = errores.traducir(UserError("duplicate key value violates unique constraint"))
        self._sin_tecnico(msg)
        self.assertNotIn("duplicate", msg)
        estado, _t, msg, escalar = errores.traducir(RuntimeError("boom"))
        self.assertEqual(estado, "error")
        self.assertIn("ERR-", msg)
        self.assertEqual(escalar, ["SIS"])
        estado, _t, msg, _e = errores.traducir(ValueError("A string literal cannot contain NUL"))
        self.assertEqual(estado, "entrada_invalida")

    # Herramienta que falla ----------------------------------------------
    def test_herramienta_que_falla_devuelve_mensaje_con_referencia(self):
        modelo = self.env["migal.agente.cobranzas"].__class__
        original = modelo.resumen_cartera

        def roto(self_, *a, **k):
            raise RuntimeError("fallo forzado")

        modelo.resumen_cartera = roto
        try:
            res = self.Agente.ejecutar_herramienta("resumen_cartera", {})
        finally:
            modelo.resumen_cartera = original
        self.assertFalse(res["ok"])
        self.assertIn("ERR-", res["mensaje"])
        self.assertNotIn("fallo forzado", res["mensaje"])
        # La transacción sigue utilizable tras el fallo
        self.env.cr.execute("SELECT 1")

    def test_error_de_base_de_datos_no_aborta_la_transaccion(self):
        modelo = self.env["migal.agente.cobranzas"].__class__
        original = modelo.resumen_cartera

        def sql_roto(self_, *a, **k):
            self_.env.cr.execute("SELECT * FROM tabla_que_no_existe")

        modelo.resumen_cartera = sql_roto
        try:
            res = self.Agente.ejecutar_herramienta("resumen_cartera", {})
        finally:
            modelo.resumen_cartera = original
        self.assertFalse(res["ok"])
        self.assertIn("ERR-", res["mensaje"])
        self.env.cr.execute("SELECT 1")
        self.assertTrue(self.Agente.ejecutar_herramienta("resumen_cartera", {})["ok"])

    def test_falta_de_permiso_de_datos_se_explica_en_espanol(self):
        modelo = self.env["migal.agente.cobranzas"].__class__
        original = modelo.resumen_cartera

        def sin_acceso(self_, *a, **k):
            raise AccessError("You do not have enough rights to access the field \"credit_limit\"\nOperation: read\nUser: 9")

        modelo.resumen_cartera = sin_acceso
        try:
            res = self.Agente.ejecutar_herramienta("resumen_cartera", {})
        finally:
            modelo.resumen_cartera = original
        self.assertEqual(res["estado"], "sin_permiso")
        self._sin_tecnico(res["mensaje"])

    # Chat ---------------------------------------------------------------
    def test_chat_con_entradas_hostiles_siempre_responde(self):
        frases = ["", "   ", "\x00", "a" * 6000, "'; DROP TABLE sale_order;--", "<script>alert(1)</script>", "🙂", None, 123]
        for usuario in (self.ger, self.sin_rol):
            agente = self.env["migal.agente"].with_user(usuario)
            for frase in frases:
                html, _log = agente.procesar_mensaje_seguro(frase, session_id="robustez")
                self.assertTrue(str(html).strip(), repr(frase))
                self._sin_tecnico(html)

    def test_chat_de_usuario_sin_rol_no_muestra_error_tecnico(self):
        agente = self.env["migal.agente"].with_user(self.sin_rol)
        for frase in ("cotización S99999", "QR de la S99999", "whatsapp de la S99999", "cartera"):
            html, _log = agente.procesar_mensaje_seguro(frase, session_id="sr")
            self._sin_tecnico(html)

    def test_error_en_el_chat_se_informa_y_se_registra(self):
        agente = self.env["migal.agente"].with_user(self.ger)
        modelo = self.env["migal.agente"].__class__
        original = modelo._llm_config

        def roto(self_):
            raise RuntimeError("configuración rota")

        modelo._llm_config = roto
        try:
            html, log = agente.procesar_mensaje_seguro("cartera", session_id="roto")
        finally:
            modelo._llm_config = original
        self.assertIn("ERR-", str(html))
        self.assertEqual(log.resultado, "error")

    # Asistente flotante -------------------------------------------------
    def test_asistente_con_identificadores_invalidos(self):
        agente = self.Agente
        for res_id in ("abc", "1; DROP", -5, 0, 10 ** 15, None, [1], {"a": 1}):
            ctx = agente.widget_contexto("res.partner", res_id)
            self.assertIn("acciones", ctx)
            res = agente.widget_ejecutar("cobranzas.generar_estado_cuenta", "res.partner", res_id, {})
            self.assertFalse(res["ok"])
            self.assertTrue(res["pasos"])
        res = agente.widget_ejecutar("x.y", "modelo.inexistente", 1, "no-es-dict")
        self.assertFalse(res["ok"])

    def test_asistente_con_registro_inexistente(self):
        res = self.Agente.widget_ejecutar("ventas.revisar", "sale.order", 99999999, {})
        self.assertFalse(res["ok"])

    def test_asistente_con_modelo_que_no_es_texto(self):
        for res_model in ([], {}, ["sale.order"], 5, 1.5, True):
            ctx = self.Agente.widget_contexto(res_model, 1)
            self.assertIsInstance(ctx, dict)
            res = self.Agente.widget_ejecutar("ventas.cobertura", res_model, 1, {})
            self.assertFalse(res["ok"])
            self.assertTrue(res["pasos"])

    def test_contexto_de_cotizacion_con_id_hostil_y_sin_acceso(self):
        # Incluye las extensiones de otros módulos (OCR, suministro) que amplían el contexto del asistente.
        cmp_ = new_test_user(self.env, login="cmp_robustez", groups="purchase.group_purchase_user")
        ven = new_test_user(self.env, login="ven_robustez", groups="sales_team.group_sale_salesman")
        cliente = self.env["res.partner"].create({"name": "[PRUEBA] Cliente robustez"})
        orden = self.env["sale.order"].create({"partner_id": cliente.id})
        for usuario in (self.ger, cmp_, ven, self.sin_rol):
            agente = self.env["migal.agente"].with_user(usuario)
            for res_id in ("abc", "1; DROP", 1.5, True, [1], {"a": 1}, -3, 10 ** 15, orden.id):
                ctx = agente.widget_contexto("sale.order", res_id)
                self.assertIsInstance(ctx, dict, (usuario.login, res_id))
                self.assertIn("acciones", ctx)

    def test_chat_con_session_id_hostil(self):
        for sid in ("\x00", "a\x00b", "x" * 5000, 5, [1], {"a": 1}, ""):
            html, log = self.Agente.procesar_mensaje_seguro("cartera", session_id=sid)
            self.assertTrue(str(html).strip())
            self.assertNotIn("Error inesperado", str(html), repr(sid))
            self.assertNotIn("Dato no v", str(html), repr(sid))
            self.assertTrue(log, repr(sid))

    def test_consulta_y_herramienta_con_nombre_que_no_es_texto(self):
        for nombre in ([], {}, ["resumen_cartera"], None, 5):
            res = self.Agente.consultar("marketing", nombre, {})
            self.assertFalse(res["ok"])
            self.assertEqual(res["estado"], "contrato", repr(nombre))
            res = self.Agente.ejecutar_herramienta(nombre, {})
            self.assertFalse(res["ok"])
            self.assertEqual(res["estado"], "entrada_invalida", repr(nombre))
            self.assertNotIn("ERR-", res["mensaje"])

    # Eventos ------------------------------------------------------------
    def test_evento_con_datos_mal_formados_no_interrumpe(self):
        for evento, dueno in (("EV-018", "ventas"), ("EV-027", "suministro"), ("EV-058", "contabilidad")):
            for datos in ({}, {"orden": None, "cliente": None, "monto": "abc"}, {"factura": "\x00", "lineas": "x"}):
                self.Agente.emitir(evento, datos, desde=dueno)
