from unittest.mock import patch

from markupsafe import Markup
from odoo.tests import TransactionCase, tagged

from ..agent import llm


@tagged("post_install", "-at_install", "migal_agente")
class TestRenderRespuesta(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agente = cls.env["migal.agente"]
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("migal_agente.llm_enabled", "False")
        icp.set_param("migal_agente.llm_data_ack", "False")
        icp.set_param("migal_agente.llm_api_key", "")

    def _activar_llm(self):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("migal_agente.llm_enabled", "True")
        icp.set_param("migal_agente.llm_data_ack", "True")
        icp.set_param("migal_agente.llm_api_key", "clave-de-prueba")

    def _resultado(self, **kwargs):
        base = {
            "ok": True,
            "estado": "ok",
            "titulo": "Titulo de prueba",
            "mensaje": "Mensaje de prueba.",
            "datos": {},
            "avisos": [],
            "controles": [],
            "reglas": [],
            "escalar_a": [],
        }
        base.update(kwargs)
        return base

    def _run_fake(self, texto_llm, llamadas):
        def fake_run(*args, **kwargs):
            return texto_llm, llamadas
        return fake_run

    def test_llm_con_tabla_no_duplica_mensaje_y_conserva_tabla(self):
        self._activar_llm()
        res = self._resultado(datos={"tabla": {"columnas": ["A", "B"], "filas": [["1", "2"]]}})
        with patch.object(llm, "run", return_value=("Resumen claro para el usuario.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Resumen claro para el usuario.", texto)
        self.assertIn("Detalle:", texto)
        self.assertIn("<table", texto)
        self.assertIn(">1<", texto)
        self.assertNotIn("Titulo de prueba", texto)
        self.assertNotIn("Mensaje de prueba.", texto)

    def test_llm_sin_tabla_ni_controles_no_muestra_detalle(self):
        # R2: sin bloque de datos renderizable, se conserva encabezado/mensaje como complemento.
        self._activar_llm()
        res = self._resultado(datos={})
        with patch.object(llm, "run", return_value=("Respuesta directa.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Respuesta directa.", texto)
        self.assertIn("Detalle:", texto)
        self.assertIn("Titulo de prueba", texto)
        self.assertIn("Mensaje de prueba.", texto)

    def test_llm_error_conserva_senal_visible(self):
        self._activar_llm()
        res = self._resultado(ok=False, estado="error", titulo="Error real", mensaje="No se pudo completar.")
        with patch.object(llm, "run", return_value=("Ocurrio un problema.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Ocurrio un problema.", texto)
        self.assertIn("Error real", texto)
        self.assertIn("No se pudo completar.", texto)

    def test_llm_sin_permiso_conserva_senal_visible(self):
        self._activar_llm()
        res = self._resultado(ok=False, estado="sin_permiso", titulo="Sin permiso", mensaje="No autorizado.")
        with patch.object(llm, "run", return_value=("No tienes permiso.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Sin permiso", texto)
        self.assertIn("No autorizado.", texto)

    def test_llm_varios_resultados_muestra_complementos(self):
        self._activar_llm()
        res1 = self._resultado(titulo="R1", mensaje="M1", datos={"tabla": {"columnas": ["C"], "filas": [["v1"]]}})
        res2 = self._resultado(titulo="R2", mensaje="M2", datos={})
        with patch.object(llm, "run", return_value=("Resumen combinado.", [("t1", {}, res1), ("t2", {}, res2)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Resumen combinado.", texto)
        self.assertIn("Detalle:", texto)
        self.assertIn("v1", texto)
        # res1: tiene tabla (bloque de datos) => compacto, no duplica mensaje
        self.assertNotIn("M1", texto)
        # res2: ok pero sin bloque de datos renderizable => R2 conserva encabezado/mensaje
        self.assertIn("R2", texto)
        self.assertIn("M2", texto)

    def test_sin_llm_renderiza_como_antes(self):
        res = self._resultado(titulo="Titulo normal", mensaje="Mensaje normal.", datos={"tabla": {"columnas": ["X"], "filas": [["10"]]}})
        with patch.object(type(self.agente), "ejecutar_herramienta", return_value=res):
            # forzar camino reglas con herramienta conocida via parse? easier: call _responder directly
            html, log = self.agente._responder("t", "prueba", "reglas", False, [], [res])
        texto = str(html)
        self.assertIn("Titulo normal", texto)
        self.assertIn("Mensaje normal.", texto)
        self.assertIn("10", texto)
        self.assertNotIn("Detalle:", texto)

    def test_tabla_vacia_sin_llm_muestra_sin_resultados(self):
        res = self._resultado(titulo="Sin datos", mensaje="Nada.", datos={"tabla": {"columnas": ["A"], "filas": []}})
        html = self.agente.render_resultado(res)
        self.assertIn("Sin resultados.", str(html))

    def test_tabla_vacia_con_llm_no_muestra_sin_resultados(self):
        self._activar_llm()
        res = self._resultado(titulo="Sin datos", mensaje="Nada.", datos={"tabla": {"columnas": ["A"], "filas": []}})
        with patch.object(llm, "run", return_value=("No hay datos disponibles.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("No hay datos disponibles.", texto)
        self.assertNotIn("Sin resultados.", texto)
        self.assertNotIn("Detalle:", texto)

    def test_llm_no_duplica_aviso_ya_explicado(self):
        self._activar_llm()
        aviso = "La información del periodo es parcial y puede faltar frente a los documentos reales."
        res = self._resultado(
            titulo="Movimientos",
            mensaje="Resumen.",
            datos={"tabla": {"columnas": ["C"], "filas": [["v1"]]}},
            avisos=[aviso],
        )
        texto_llm = "La información del periodo es parcial y puede faltar frente a los documentos reales. Se muestran los movimientos disponibles."
        with patch.object(llm, "run", return_value=(texto_llm, [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertEqual(texto.lower().count("información del periodo es parcial"), 1)
        self.assertIn("v1", texto)

    def test_llm_conserva_aviso_distinto(self):
        self._activar_llm()
        aviso = "Un pago registrado no significa que ya esté conciliado con el banco."
        res = self._resultado(
            titulo="Pendientes",
            mensaje="Resumen.",
            datos={"tabla": {"columnas": ["C"], "filas": [["v1"]]}},
            avisos=[aviso],
        )
        texto_llm = "Hay documentos pendientes de revisión en el cierre."
        with patch.object(llm, "run", return_value=(texto_llm, [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("conciliado con el banco", texto.lower())
        self.assertIn("v1", texto)


    def test_llm_ambiguo_con_tabla_conserva_encabezado_y_mensaje(self):
        # R1: ambiguo (ok=False) conserva encabezado/mensaje y muestra tabla de coincidencias.
        self._activar_llm()
        res = self._resultado(
            ok=False,
            estado="ambiguo",
            titulo="Disponibilidad",
            mensaje="Hay varias coincidencias. Repite la consulta con una referencia mas especifica.",
            datos={"tabla": {"columnas": ["Producto", "Referencia"], "filas": [["A", "P001"], ["B", "P002"]]}},
        )
        with patch.object(llm, "run", return_value=("Encontre varias coincidencias.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Disponibilidad", texto)
        self.assertIn("Hay varias coincidencias", texto)
        self.assertIn("<table", texto)
        self.assertIn("P001", texto)
        self.assertIn("P002", texto)
        # no duplica el mensaje
        self.assertEqual(texto.count("Hay varias coincidencias"), 1)

    def test_llm_sin_resultados_conserva_encabezado(self):
        self._activar_llm()
        res = self._resultado(
            ok=False,
            estado="sin_resultados",
            titulo="Cotizaciones",
            mensaje="No se encontraron cotizaciones para ese criterio.",
            datos={},
        )
        with patch.object(llm, "run", return_value=("No encontr? cotizaciones.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Cotizaciones", texto)
        self.assertIn("No se encontraron cotizaciones", texto)

    def test_llm_sin_resultados_con_tabla_conserva_encabezado_y_tabla(self):
        # R1: sin_resultados con contenido estructurado conserva encabezado y muestra tabla.
        self._activar_llm()
        res = self._resultado(
            ok=False,
            estado="sin_resultados",
            titulo="Cotizaciones",
            mensaje="No se encontraron cotizaciones para ese criterio.",
            datos={"tabla": {"columnas": ["Cotizacion"], "filas": [["S0001"]]}},
        )
        with patch.object(llm, "run", return_value=("No encontre coincidencias exactas.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Cotizaciones", texto)
        self.assertIn("No se encontraron cotizaciones", texto)
        self.assertIn("<table", texto)
        self.assertIn("S0001", texto)

    def test_llm_ok_solo_avisos_sin_bloque_datos_conserva_encabezado(self):
        self._activar_llm()
        res = self._resultado(
            ok=True,
            estado="alerta",
            titulo="Pendientes de cierre",
            mensaje="2 puntos por revisar antes del cierre del mes.",
            avisos=["KeyFacil conserva la emision fiscal; el IGV mostrado es referencial (RN-009)."],
            datos={"borradores": 1, "pagos_sin_conciliar": 1, "igv_ventas": 10.0},
        )
        with patch.object(llm, "run", return_value=("Hay pendientes de cierre por revisar.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Pendientes de cierre", texto)
        self.assertIn("2 puntos por revisar", texto)
        self.assertIn("RN-009", texto)

    def test_llm_ok_con_tabla_y_aviso_sigue_compacto(self):
        self._activar_llm()
        res = self._resultado(
            ok=True,
            estado="ok",
            titulo="Cartera",
            mensaje="Mensaje de cartera no debe duplicarse.",
            avisos=["Aviso importante de cartera."],
            datos={"tabla": {"columnas": ["Tramo", "Monto"], "filas": [["0-30", "100.00"]]}},
        )
        with patch.object(llm, "run", return_value=("Resumen de cartera generado por IA.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("0-30", texto)
        self.assertIn("Aviso importante de cartera.", texto)
        # encabezado/mensaje de herramienta no se duplica (hay bloque de datos)
        self.assertNotIn("<b>Cartera</b>", texto)
        self.assertNotIn("Mensaje de cartera no debe duplicarse.", texto)

    def test_llm_dos_avisos_distintos_vocabulario_parcial_no_suprime(self):
        self._activar_llm()
        aviso_duplicado = "Un pago registrado no significa que ya este conciliado con el banco."
        aviso_distinto = "La conciliacion bancaria requiere revision manual del extracto."
        res = self._resultado(
            ok=True,
            estado="alerta",
            titulo="Pagos",
            mensaje="Resumen.",
            datos={"tabla": {"columnas": ["C"], "filas": [["v1"]]}},
            avisos=[aviso_duplicado, aviso_distinto],
        )
        texto_llm = "Un pago registrado no significa que ya este conciliado con el banco. Revisa los pagos."
        with patch.object(llm, "run", return_value=(texto_llm, [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertEqual(texto.lower().count("un pago registrado no significa"), 1)
        self.assertIn("revision manual del extracto", texto.lower())
        self.assertIn("v1", texto)

    def test_llm_aviso_duplicado_substring_se_suprime(self):
        self._activar_llm()
        aviso = "Este resumen es informativo y no sustituye la declaracion fiscal."
        res = self._resultado(
            ok=True,
            estado="ok",
            titulo="IGV",
            mensaje="Resumen.",
            datos={"tabla": {"columnas": ["C"], "filas": [["v1"]]}},
            avisos=[aviso],
        )
        texto_llm = "Este resumen es informativo y no sustituye la declaracion fiscal. El IGV calculado es referencial."
        with patch.object(llm, "run", return_value=(texto_llm, [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertEqual(texto.lower().count("no sustituye la declaracion fiscal"), 1)
        self.assertIn("v1", texto)

    def test_llm_error_conserva_encabezado(self):
        self._activar_llm()
        res = self._resultado(ok=False, estado="error", titulo="Error", mensaje="Fallo al consultar.")
        with patch.object(llm, "run", return_value=("Ocurrio un error.", [("tool_x", {}, res)])):
            html, log = self.agente.procesar_mensaje("consulta", canal="prueba")
        texto = str(html)
        self.assertIn("Error", texto)
        self.assertIn("Fallo al consultar.", texto)
