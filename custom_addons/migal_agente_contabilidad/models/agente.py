"""Agente de contabilidad. Responsable: César Joaquín.

Ficha y tareas: producto/agentes/contabilidad.md
"""
import calendar
from datetime import date
import json
import logging
import math
import re

from odoo import fields, models
from odoo.tools import float_compare, format_date

from .movimiento_evento import EVENTO_META, _INTERNAL_EVENT_SENTINEL

_logger = logging.getLogger(__name__)

SIN_ENTRADA = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
DIAS = {"type": "integer", "description": "Días de la ventana de análisis.", "minimum": 1, "maximum": 730}
NOMBRE = {"type": "string", "minLength": 2, "maxLength": 120, "description": "Nombre, RUC/DNI o referencia."}
PERIODO = {
    "type": "string",
    "description": "Periodo mensual en formato AAAA-MM (por defecto el mes actual).",
    "pattern": r"^\d{4}-\d{2}$",
    "maxLength": 7,
}
ORIGEN_EVENTO = {
    "type": "string",
    "description": "Filtrar por agente origen: cobranzas o pagos.",
    "pattern": r"^(cobranzas|pagos)$",
    "maxLength": 20,
}

MESES_ES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}


def _soles(valor):
    return "S/ {:,.2f}".format(valor or 0.0)


def _sumar_moneda(acumulado, moneda, monto):
    """Suma un monto a un diccionario {moneda: total} sin mezclar monedas."""
    clave = moneda or "Sin moneda"
    acumulado[clave] = round(acumulado.get(clave, 0.0) + float(monto or 0.0), 2)


def _total_si_una_moneda(por_moneda):
    """Devuelve el total solo si hay una única moneda; si no, no inventa un total."""
    if len(por_moneda) == 1:
        return next(iter(por_moneda.values()))
    return None


def _monto_con_moneda(valor, moneda):
    """Formatea un monto indicando su moneda sin asumir soles."""
    nombre = (moneda or "").strip()
    if nombre.upper() in ("", "PEN", "S/", "SOL", "SOLES"):
        return "S/ {:,.2f}".format(valor or 0.0)
    return "{} {:,.2f}".format(nombre, valor or 0.0)


def _rango_periodo(periodo_str, hoy):
    """Valida 'AAAA-MM' (o usa hoy) y devuelve (periodo, fecha_inicio, fecha_fin) o (None, None, error)."""
    if not periodo_str:
        inicio = hoy.replace(day=1)
        ultimo = calendar.monthrange(inicio.year, inicio.month)[1]
        return inicio.strftime("%Y-%m"), inicio, inicio.replace(day=ultimo), None
    texto = (periodo_str or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})", texto)
    if not m:
        return None, None, None, "El periodo debe tener formato AAAA-MM."
    anio, mes = int(m.group(1)), int(m.group(2))
    if not 1 <= mes <= 12:
        return None, None, None, "El mes del periodo debe estar entre 01 y 12."
    inicio = date(anio, mes, 1)
    fin = date(anio, mes, calendar.monthrange(anio, mes)[1])
    return texto, inicio, fin, None


class AgenteContabilidad(models.AbstractModel):
    _name = "migal.agente.contabilidad"
    _inherit = "migal.agente.especialista"
    _description = "Agente MIGAL · Contabilidad"
    _agente_codigo = "contabilidad"
    _agente_nombre = "Contabilidad"

    def _herramientas(self):
        return {
            "pendientes_cierre": {
                "description": "Revisión de cierre del mes: documentos en borrador, pagos sin conciliar, facturas de "
                               "proveedor sin orden de compra, IGV referencial del mes y saldos por cobrar y por pagar.",
                "input_schema": SIN_ENTRADA,
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-009", "RN-014"],
                "metodo": "pendientes_cierre",
            },
            "movimientos_mes": {
                "description": "Consulta los movimientos acumulados del periodo recibidos por eventos de "
                               "cobranzas y pagos, diferenciando origen, "
                               "moneda y cobertura (disponible, parcial o no disponible).",
                "input_schema": {
                    "type": "object",
                    "properties": {"periodo": PERIODO, "origen": ORIGEN_EVENTO},
                    "required": [],
                    "additionalProperties": False,
                },
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo lectura y bitácora).",
                "reglas": ["RN-009", "RN-014"],
                "metodo": "movimientos_mes",
            },
            "conciliacion_bancaria_asistida": {
                "description": "Identifica pagos sin conciliar y propone posibles coincidencias con líneas de "
                               "extractos bancarios según importe, fecha, referencia, tercero y diario. No concilia.",
                "input_schema": {
                    "type": "object",
                    "properties": {"dias": DIAS, "diario": NOMBRE},
                    "required": [],
                    "additionalProperties": False,
                },
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo propuestas de lectura y bitácora).",
                "reglas": ["RN-014"],
                "metodo": "conciliacion_bancaria_asistida",
            },
            "igv_mensual": {
                "description": "Calcula el IGV identificado del mes desglosado por tipo de comprobante "
                               "(facturas, boletas, notas de crédito y débito; ventas y compras), separando otros "
                               "impuestos cuando no corresponden a IGV.",
                "input_schema": {
                    "type": "object",
                    "properties": {"periodo": PERIODO},
                    "required": [],
                    "additionalProperties": False,
                },
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo cálculo referencial y bitácora).",
                "reglas": ["RN-009"],
                "metodo": "igv_mensual",
            },
            "detectar_inconsistencias": {
                "description": "Detecta inconsistencias contables verificables: facturas de proveedor sin recepción, "
                               "pagos sin factura y montos que no cuadran contra la orden de compra. "
                               "Notifica solo los hallazgos verificados; no modifica asientos ni concilia.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "dias": {
                            "type": "integer",
                            "description": "Ventana de revisión en días hacia atrás (por defecto 30).",
                            "minimum": 1,
                            "maximum": 365,
                        },
                        "emitir": {
                            "type": "boolean",
                            "description": "Enviar notificación para hallazgos verificados (por defecto sí).",
                        },
                    },
                    "required": [],
                    "additionalProperties": False,
                },
                "roles": ["FCO", "GER"],
                "escritura": "Solo registros internos de notificación; no modifica asientos.",
                "reglas": ["RN-014"],
                "metodo": "detectar_inconsistencias",
            },
        }

    def _eventos_escuchados(self):
        return {
            "EV-038": "_al_emitirse_comprobante_venta",
            "EV-040": "_al_recibirse_comprobante_compra",
            "EV-043": "_al_aplicarse_cobro",
            "EV-055": "_al_registrarse_documento",
        }

    def _extraer_periodo_texto(self, texto):
        m_iso = re.search(r"\b(\d{4})-(\d{2})\b", texto)
        if m_iso:
            mes = int(m_iso.group(2))
            if 1 <= mes <= 12:
                return f"{m_iso.group(1)}-{m_iso.group(2)}"
        hoy = self._hoy()
        if re.search(r"\bmes\s+(?:pasado|anterior)\b", texto):
            prev = hoy.replace(day=1)
            anio, mes = (prev.year - 1, 12) if prev.month == 1 else (prev.year, prev.month - 1)
            return f"{anio:04d}-{mes:02d}"
        m_mes = re.search(r"\b(" + "|".join(MESES_ES) + r")\b(?:\s+(?:de|del)?\s*(\d{4}))?", texto)
        if m_mes:
            mes = MESES_ES[m_mes.group(1)]
            anio = int(m_mes.group(2)) if m_mes.group(2) else (hoy.year if mes <= hoy.month else hoy.year - 1)
            return f"{anio:04d}-{mes:02d}"
        return None

    def _reconocer(self, texto):
        es_estado_cuenta = bool(re.search(
            r"\b(estado\s+de\s+cuenta|historial\s+de\s+pagos|cuanto\s+(?:me\s+|nos\s+)?debe|que\s+debe|deuda|saldo)\b",
            texto,
        ))
        if not es_estado_cuenta and re.search(
            r"\b(movimientos?\s+(?:contables?\s+)?(?:acumulados?\s+)?(?:de\s+(?:cobranzas|pagos)\s+)?"
            r"(?:(?:del|de\s+este|de)\s+mes(?:\s+actual)?|mes\s+actual|del\s+periodo|de\s+este\s+periodo)"
            r"|movimientos?\s+(?:contables?\s+)?acumulados?"
            r"|movimientos?\s+contables?(?:\s+del?\s+(?:mes|periodo|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre|\d{4}-\d{2}))?"
            r"|resumen\s+de\s+movimientos(?:\s+contables?)?"
            r"|eventos?\s+contables?(?:\s+del\s+mes(?:\s+actual)?)?"
            r"|(?:consulta(?:r)?|revisa(?:r)?|muestrame|mostrar|ver|listar?)\s+(?:los\s+)?movimientos?(?:\s+contables?)?)\b",
            texto,
        ):
            args = {}
            periodo = self._extraer_periodo_texto(texto)
            if periodo:
                args["periodo"] = periodo
            if re.search(r"\bcobranzas?\b", texto) and not re.search(r"\bpagos?\b", texto):
                args["origen"] = "cobranzas"
            elif re.search(r"\bpagos?\b", texto) and not re.search(r"\bcobranzas?\b", texto):
                args["origen"] = "pagos"
            return "movimientos_mes", args
        if re.search(
            r"\b(pagos? pendientes? de conciliacion|posibles? coincidencias? bancarias?"
            r"|conciliacion\s+bancaria(?:\s+asistida)?|conciliacion\s+asistida"
            r"|conciliar(?:\s+pagos?|\s+banco|\s+bancaria)(?:\s+con\s+extracto)?|conciliar\s+con\s+extracto"
            r"|pagos?\s+sin\s+conciliar|extractos?\s+bancarios?)\b",
            texto,
        ):
            return "conciliacion_bancaria_asistida", {}
        if re.search(
            r"\b(igv\s+(?:referencial\s+)?(?:del\s+mes|mensual|por\s+tipo(?:\s+de\s+comprobante)?|por\s+comprobante)"
            r"|igv\s+(?:de\s+)?(?:este\s+mes|mes\s+pasado|mes\s+anterior"
            r"|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre|\d{4}-\d{2})"
            r"|(?:calcular|calcula|revisar|revisa|ver|mostrar|muestrame|reporte\s+de)\s+(?:el\s+)?igv(?:\s+mensual)?"
            r"|igv\s+mensual)\b",
            texto,
        ):
            args = {}
            periodo = self._extraer_periodo_texto(texto)
            if periodo:
                args["periodo"] = periodo
            return "igv_mensual", args
        if re.search(
            r"\b((?:detectar|detecta|revisar|revisa|buscar|busca|ver|mostrar|muestrame)\s+inconsistencias?"
            r"|inconsistencias?\s+contables?"
            r"|facturas?\s+sin\s+recepcion"
            r"|pagos?\s+sin\s+factura"
            r"|montos?\s+que\s+no\s+cuadran)\b",
            texto,
        ):
            return "detectar_inconsistencias", {}
        if re.search(r"\b(pendientes?\s+de\s+cierre|cierre\s+(?:contable|de|del)\s+mes|cierre\s+contable|como\s+va\s+la\s+contabilidad|resumen\s+contable|que\s+falta\s+para\s+cerrar)\b", texto):
            return "pendientes_cierre", {}
        return None

    @staticmethod
    def _estado_consulta(res, claves_numericas=()):
        """Clasifica la respuesta de una consulta interagente sin alterar su contrato.

        Estados posibles: real, simulado, fallido, contrato, excepcional.
        La información ausente o no confiable no se convierte en valores numéricos reales.
        """
        if not isinstance(res, dict):
            return {
                "estado_fuente": "excepcional",
                "disponible": False,
                "simulado": False,
                "ok": False,
                "estado": "excepcional",
                "mensaje": "La consulta devolvió una respuesta inválida.",
                "datos": {},
                "valores": {clave: None for clave in claves_numericas},
            }
        simulado = bool(res.get("simulado"))
        ok = bool(res.get("ok"))
        estado = res.get("estado")
        datos = res.get("datos") if isinstance(res.get("datos"), dict) else {}
        if simulado:
            estado_fuente = "simulado"
        elif ok:
            estado_fuente = "real"
        elif estado == "contrato":
            estado_fuente = "contrato"
        elif estado == "excepcional":
            estado_fuente = "excepcional"
        else:
            estado_fuente = "fallido"
        disponible = estado_fuente == "real"
        valores = {}
        for clave in claves_numericas:
            valor = datos.get(clave)
            valores[clave] = valor if disponible and isinstance(valor, (int, float)) else None
        if disponible and any(valores.get(clave) is None for clave in claves_numericas):
            disponible = False
            estado_fuente = "fallido"
            mensaje = "La consulta no devolvió los datos numéricos esperados."
            valores = {clave: None for clave in claves_numericas}
        else:
            mensaje = res.get("mensaje") or res.get("titulo") or ""
        return {
            "estado_fuente": estado_fuente,
            "disponible": disponible,
            "simulado": simulado,
            "ok": ok,
            "estado": estado,
            "mensaje": mensaje,
            "datos": datos,
            "valores": valores,
        }

    def _consultar_fuente(self, contrato, args, claves_numericas=()):
        """Ejecuta una consulta interagente y la normaliza para uso en cierre.

        Cualquier excepción se convierte en estado excepcional para no interrumpir
        el cálculo de indicadores locales.
        """
        try:
            res = self._consultar(contrato, args)
        except Exception as err:  # noqa: BLE001 - la consulta externa no debe tumbar el cierre
            _logger.exception("Agente contabilidad: error consultando %s", contrato)
            res = {"ok": False, "estado": "excepcional", "mensaje": str(err), "datos": {}}
        info = self._estado_consulta(res, claves_numericas=claves_numericas)
        info["contrato"] = contrato
        return info

    @staticmethod
    def _formato_monto_o_no_disponible(valor):
        if isinstance(valor, (int, float)):
            return _soles(valor)
        return "No disponible"

    def _indicador_pagos_sin_conciliar(self, company):
        """Cuenta pagos sin conciliar de la compañía activa.

        Si el campo is_reconciled no existe, el indicador se reporta como no calculable
        para evitar presentar un cero engañoso.
        """
        Payment = self.env["account.payment"]
        dominio = [
            ("company_id", "=", company.id),
            ("state", "not in", ("draft", "canceled", "cancel")),
        ]
        if "is_reconciled" not in Payment._fields:
            return None, {
                "calculable": False,
                "motivo": "No se pudo verificar la conciliación de pagos.",
            }
        cantidad = Payment.search_count(dominio + [("is_reconciled", "=", False)])
        return cantidad, {"calculable": True, "motivo": False}

    def _facturas_proveedor_sin_oc(self, company):
        """Cuenta facturas de proveedor posted sin ninguna línea vinculada a orden de compra.

        La semántica se conserva: una factura con líneas mixtas no se considera sin OC.
        Si el campo purchase_line_id no existe (módulo purchase no instalado), no se puede
        determinar la vinculación con OC y el indicador se reporta como no calculable.
        """
        Line = self.env["account.move.line"]
        if "purchase_line_id" not in Line._fields:
            return None, {
                "calculable": False,
                "motivo": "No se pudo verificar la relación con órdenes de compra.",
            }
        compras = self.env["account.move"].search([
            ("move_type", "=", "in_invoice"),
            ("state", "=", "posted"),
            ("company_id", "=", company.id),
        ])
        return len(compras.filtered(
            lambda f: not f.invoice_line_ids.filtered("purchase_line_id")
        )), {"calculable": True, "motivo": False}

    def pendientes_cierre(self):
        hoy = self._hoy()
        _periodo, inicio, fin, _err = _rango_periodo(None, hoy)
        company = self.env.company
        Move = self.env["account.move"]
        tipos = ("out_invoice", "out_refund", "in_invoice", "in_refund")

        borradores_domain = [
            ("move_type", "in", tipos),
            ("state", "=", "draft"),
            ("company_id", "=", company.id),
        ]
        borradores = Move.search_count(borradores_domain)
        borradores_docs = Move.search(borradores_domain, order="date desc, id desc", limit=5)

        sin_conciliar, pagos_info = self._indicador_pagos_sin_conciliar(company)
        sin_oc, sin_oc_info = self._facturas_proveedor_sin_oc(company)

        igv_calc = self._calcular_igv_periodo(company, inicio, fin)
        igv_ventas = igv_calc["igv_ventas"]
        igv_compras = igv_calc["igv_compras"]
        igv_identificado = igv_calc.get("igv_identificado", True)
        documentos_sin_igv = igv_calc.get("documentos_sin_igv_identificado", 0)
        impuestos_totales_ventas = igv_calc.get("impuestos_totales_ventas", 0.0)
        impuestos_totales_compras = igv_calc.get("impuestos_totales_compras", 0.0)

        cartera = self._consultar_fuente("resumen_cartera", {}, claves_numericas=("por_cobrar", "vencido"))
        obligaciones = self._consultar_fuente(
            "resumen_obligaciones", {}, claves_numericas=("por_pagar", "vencido", "proximos_7_dias"))

        avisos = []
        controles = []
        revisar = 0
        if not igv_calc.get("calculable"):
            controles.append(self._control(
                "Impuestos del periodo", False, "No se pudo calcular el impuesto del periodo con la información disponible."))
            avisos.append("No se pudo calcular el impuesto del periodo con la información disponible.")
        elif not igv_identificado:
            avisos.append(
                "No se pudo identificar el IGV en %s comprobante(s) del periodo; los impuestos totales se muestran por separado." % documentos_sin_igv
            )

        if borradores:
            revisar += 1
        if sin_conciliar is None:
            revisar += 1
            avisos.append("No se pudo verificar qué pagos están conciliados.")
            controles.append(self._control("Pagos sin conciliar", False, "No se pudo verificar la conciliación de pagos."))
        elif sin_conciliar:
            revisar += 1
        if sin_oc is None:
            revisar += 1
            avisos.append("No se pudo verificar qué facturas de proveedor tienen orden de compra.")
            controles.append(self._control("Facturas de proveedor sin orden de compra", False, "No se pudo verificar la relación con órdenes de compra."))
        elif sin_oc:
            revisar += 1

        fuentes = {"resumen_cartera": cartera, "resumen_obligaciones": obligaciones}
        for nombre, fuente in fuentes.items():
            if fuente["disponible"]:
                continue
            nombre_fuente = "cartera por cobrar" if nombre == "resumen_cartera" else "obligaciones por pagar"
            detalle = "No se pudo obtener información de %s." % nombre_fuente
            controles.append(self._control(nombre_fuente.capitalize(), False, detalle))
            if fuente["simulado"]:
                avisos.append("La información de %s es simulada y no se usa para este cierre." % nombre_fuente)
            else:
                avisos.append("La información de %s no está disponible en este momento." % nombre_fuente)

        estado_pagos = "No calculable" if sin_conciliar is None else ("Revisar" if sin_conciliar else "OK")
        valor_pagos = "No calculable" if sin_conciliar is None else sin_conciliar
        estado_sin_oc = "No calculable" if sin_oc is None else ("Revisar" if sin_oc else "OK")
        valor_sin_oc = "No calculable" if sin_oc is None else sin_oc

        igv_calculable = igv_calc.get("calculable")
        estado_igv = "" if igv_calculable else "No calculable"
        filas = [
            ["Documentos en borrador", borradores, "Revisar" if borradores else "OK"],
            ["Pagos sin conciliar", valor_pagos, estado_pagos],
            ["Facturas de proveedor sin orden de compra", valor_sin_oc, estado_sin_oc],
            ["IGV de ventas identificado",
             _soles(igv_ventas) if igv_calculable else "No calculable", estado_igv],
            ["IGV de compras identificado",
             _soles(igv_compras) if igv_calculable else "No calculable", estado_igv],
            ["Impuestos totales de ventas",
             _soles(impuestos_totales_ventas) if igv_calculable else "No calculable",
             "Incluye otros impuestos" if igv_calculable else "No calculable"],
            ["Impuestos totales de compras",
             _soles(impuestos_totales_compras) if igv_calculable else "No calculable",
             "Incluye otros impuestos" if igv_calculable else "No calculable"],
            [
                "Por cobrar / vencido",
                "%s / %s" % (
                    self._formato_monto_o_no_disponible(cartera["valores"].get("por_cobrar")),
                    self._formato_monto_o_no_disponible(cartera["valores"].get("vencido")),
                ),
                "Simulado" if cartera["simulado"] else ("No disponible" if not cartera["disponible"] else ""),
            ],
            [
                "Por pagar / vencido",
                "%s / %s" % (
                    self._formato_monto_o_no_disponible(obligaciones["valores"].get("por_pagar")),
                    self._formato_monto_o_no_disponible(obligaciones["valores"].get("vencido")),
                ),
                "Simulado" if obligaciones["simulado"] else ("No disponible" if not obligaciones["disponible"] else ""),
            ],
        ]

        hay_fuente_no_disponible = any(not f["disponible"] for f in fuentes.values())
        igv_no_calculable = not igv_calc.get("calculable")
        estado = "alerta" if revisar or hay_fuente_no_disponible or igv_no_calculable else "ok"

        pendientes = []
        if borradores:
            nombres = [m.name or m.ref or ("Borrador #%s" % m.id) for m in borradores_docs]
            detalle_docs = ": %s" % ", ".join(nombres) if nombres else ""
            if borradores > len(nombres):
                detalle_docs = "%s, ..." % detalle_docs
            etiqueta = "documento" if borradores == 1 else "documentos"
            pendientes.append("%s %s en borrador%s" % (borradores, etiqueta, detalle_docs))
        if sin_conciliar is None:
            pendientes.append("conciliación de pagos por verificar")
        elif sin_conciliar:
            pagos_docs = self.env["account.payment"].search([
                ("company_id", "=", company.id),
                ("state", "not in", ("draft", "canceled", "cancel")),
                ("is_reconciled", "=", False),
            ], order="date desc, id desc", limit=5)
            nombres = [p.name or ("Pago #%s" % p.id) for p in pagos_docs]
            detalle_docs = ": %s" % ", ".join(nombres) if nombres else ""
            if sin_conciliar > len(nombres):
                detalle_docs = "%s, ..." % detalle_docs
            pendientes.append("%s pago(s) sin conciliar%s" % (sin_conciliar, detalle_docs))
        if sin_oc is None:
            pendientes.append("facturas de proveedor sin orden de compra por verificar")
        elif sin_oc:
            pendientes.append("%s factura(s) de proveedor sin orden de compra" % sin_oc)

        if pendientes:
            mensaje = "Antes del cierre falta revisar: %s." % "; ".join(pendientes)
        else:
            mensaje = "No hay puntos pendientes por revisar antes del cierre del mes."
        if hay_fuente_no_disponible:
            mensaje = "%s Parte de la información complementaria no está disponible." % mensaje

        datos = {
                "company_id": company.id,
                "borradores": borradores,
                "pagos_sin_conciliar": sin_conciliar,
                "pagos_sin_conciliar_calculable": bool(pagos_info["calculable"]),
                "facturas_sin_oc": sin_oc,
                "facturas_sin_oc_calculable": bool(sin_oc_info.get("calculable")),
                "igv_ventas": round(igv_ventas, 2),
                "igv_compras": round(igv_compras, 2),
                "igv_identificado": bool(igv_identificado),
                "documentos_sin_igv_identificado": documentos_sin_igv,
                "impuestos_totales_ventas": round(impuestos_totales_ventas, 2),
                "impuestos_totales_compras": round(impuestos_totales_compras, 2),
                "otros_impuestos_ventas": round(igv_calc.get("otros_impuestos_ventas", 0.0), 2),
                "otros_impuestos_compras": round(igv_calc.get("otros_impuestos_compras", 0.0), 2),
                "por_cobrar": cartera["valores"].get("por_cobrar"),
                "por_pagar": obligaciones["valores"].get("por_pagar"),
                "vencido_cobrar": cartera["valores"].get("vencido"),
                "vencido_pagar": obligaciones["valores"].get("vencido"),
                "proximos_7_dias_pagar": obligaciones["valores"].get("proximos_7_dias"),
                "fuentes": {
                    nombre: {
                        "contrato": fuente["contrato"],
                        "estado_fuente": fuente["estado_fuente"],
                        "disponible": fuente["disponible"],
                        "simulado": fuente["simulado"],
                        "ok": fuente["ok"],
                        "estado": fuente.get("estado"),
                        "mensaje": fuente["mensaje"],
                    }
                    for nombre, fuente in fuentes.items()
                },
                # Copia en datos para sobrevivir a overrides externos (p. ej. migal_finanzas)
                # que fusionan anterior.get('datos') pero reemplazan controles/avisos top-level.
                "estado_contabilidad": estado,
                "mensaje_contabilidad": mensaje,
                "controles_contabilidad": list(controles),
                "avisos_contabilidad": list(avisos),
                "tabla_contabilidad": {"columnas": ["Revisi?n", "Valor", "Estado"], "filas": filas},
                "tabla": {"columnas": ["Revisi?n", "Valor", "Estado"], "filas": filas},
            }
        resultado = self._resultado(
            True, estado, "Pendientes de cierre", mensaje,
            reglas=["RN-009", "RN-014"],
            avisos=avisos,
            controles=controles,
            datos=datos,
        )
        contexto = {
            "company": company,
            "hoy": hoy,
            "inicio": inicio,
            "fin": fin,
            "borradores": borradores,
            "sin_conciliar": sin_conciliar,
            "pagos_info": pagos_info,
            "sin_oc": sin_oc,
            "sin_oc_info": sin_oc_info,
            "igv_calculable": igv_calculable,
            "fuentes": fuentes,
        }
        return self._enriquecer_pendientes_cierre(resultado, contexto)

    def _enriquecer_pendientes_cierre(self, resultado, contexto):
        return resultado

    # ------------------------------------------------------------------
    # Bloque 1: Acumulación y consulta de eventos del mes
    # ------------------------------------------------------------------
    def _resolver_contexto_evento(self, evento, documento, tercero):
        """Resuelve el documento real que originó el evento, sin sudo() ni suposiciones.

        El payload de INT-02 no trae compañía ni un identificador único de evento. Por eso
        se busca el documento en las compañías accesibles (``env.companies``) y solo se
        acepta cuando hay un único registro compatible. Si no existe o es ambiguo, se
        devuelve ``None``: nunca se cae a la compañía activa ni a la fecha de hoy.

        Devuelve un diccionario con compañía, fecha y su origen, moneda, monto del
        documento, modelo/ID de origen y tipo de documento.
        """
        comp_ids = self.env.companies.ids
        if not comp_ids:
            return None

        if evento in ("EV-038", "EV-040"):
            Move = self.env["account.move"]
            if not Move.has_access("read"):
                return None
            tipos = ("out_invoice", "out_refund") if evento == "EV-038" else ("in_invoice", "in_refund")
            matches = Move.search([
                ("company_id", "in", comp_ids),
                ("move_type", "in", tipos),
                ("state", "=", "posted"),
                ("name", "=", documento),
            ], limit=10)
            exactos = matches.filtered(
                lambda m: (m.partner_id.display_name or "").strip() == tercero)
            if len(exactos) != 1:
                _logger.warning(
                    "Agente contabilidad: %s con documento %s y tercero %s rechazado: %s coincidencia(s) de documento, %s con tercero exacto; se requiere coincidencia única de documento y tercero.",
                    evento, documento, tercero, len(matches), len(exactos),
                )
                return None
            move = exactos[0]
            fecha = move.invoice_date or move.date
            if not fecha:
                return None
            fecha_origen = "invoice_date" if move.invoice_date else "date"
            signo = -1.0 if move.move_type in ("out_refund", "in_refund") else 1.0
            return {
                "company": move.company_id,
                "currency": move.currency_id,
                "fecha": fecha,
                "fecha_origen": fecha_origen,
                "res_model": "account.move",
                "res_id": move.id,
                "monto_documento": round(signo * float(move.amount_total or 0.0), 2),
                "tipo_documento": move.move_type,
            }

        if evento in ("EV-043", "EV-055"):
            Payment = self.env["account.payment"]
            if not Payment.has_access("read"):
                return None
            p_type = "inbound" if evento == "EV-043" else "outbound"
            partner_type = "customer" if evento == "EV-043" else "supplier"
            matches = Payment.search([
                ("company_id", "in", comp_ids),
                ("payment_type", "=", p_type),
                ("partner_type", "=", partner_type),
                ("state", "not in", ("draft", "canceled", "cancel", "rejected")),
                ("name", "=", documento),
            ], limit=10)
            exactos = matches.filtered(
                lambda p: (p.partner_id.display_name or "").strip() == tercero)
            if len(exactos) != 1:
                _logger.warning(
                    "Agente contabilidad: %s con pago %s y tercero %s rechazado: %s coincidencia(s) de documento, %s con tercero exacto; se requiere coincidencia única de documento y tercero.",
                    evento, documento, tercero, len(matches), len(exactos),
                )
                return None
            pago = exactos[0]
            if not pago.date:
                return None
            return {
                "company": pago.company_id,
                "currency": pago.currency_id,
                "fecha": pago.date,
                "fecha_origen": "payment_date",
                "res_model": "account.payment",
                "res_id": pago.id,
                "monto_documento": round(float(pago.amount or 0.0), 2),
                "tipo_documento": pago.payment_type,
            }

        return None

    def _validar_payload_evento(self, evento, datos):
        """Valida el payload real según contrato INT-02 sin inventar campos."""
        meta = EVENTO_META.get(evento)
        if not meta or not isinstance(datos, dict):
            return None, "Evento o payload inválido."
        doc_raw = datos.get(meta["campo_doc"])
        tercero_raw = datos.get(meta["campo_tercero"])
        monto_raw = datos.get("monto")
        if not isinstance(doc_raw, str) or not doc_raw.strip():
            return None, "Falta el identificador de documento (%s)." % meta["campo_doc"]
        if len(doc_raw.strip()) > 200:
            return None, "El identificador de documento excede 200 caracteres."
        if not isinstance(tercero_raw, str) or not tercero_raw.strip():
            return None, "Falta el tercero (%s)." % meta["campo_tercero"]
        if len(tercero_raw.strip()) > 200:
            return None, "El tercero excede 200 caracteres."
        if isinstance(monto_raw, bool) or not isinstance(monto_raw, (int, float)) or not math.isfinite(monto_raw):
            return None, "El monto recibido no es numérico válido."
        if float(monto_raw) < 0:
            return None, "El monto del evento no puede ser negativo."

        fecha_venc = False
        extra = ""
        if evento == "EV-038":
            venc_raw = datos.get("vencimiento")
            if venc_raw not in (None, "", False):
                if not isinstance(venc_raw, str):
                    return None, "La fecha de vencimiento debe ser texto ISO."
                try:
                    fecha_venc = fields.Date.to_date(venc_raw.strip())
                except ValueError:
                    return None, "Fecha de vencimiento inválida: %s." % venc_raw
                if not fecha_venc:
                    return None, "Fecha de vencimiento inválida: %s." % venc_raw
                extra = fields.Date.to_string(fecha_venc)
        orden_compra = ""
        if evento == "EV-040":
            oc_raw = datos.get("orden_compra")
            if oc_raw not in (None, "", False):
                if not isinstance(oc_raw, str):
                    return None, "orden_compra debe ser texto."
                orden_compra = oc_raw.strip()[:200]
            extra = orden_compra

        return {
            "meta": meta,
            "documento": doc_raw.strip(),
            "tercero": tercero_raw.strip(),
            "monto": round(float(monto_raw), 2),
            "fecha_vencimiento": fecha_venc,
            "orden_compra": orden_compra,
            "extra": extra,
        }, None

    def _acumular_evento(self, evento, datos):
        """Valida, resuelve el documento y acumula de forma idempotente un evento.

        La compañía, la fecha y la moneda se toman del documento real (no del payload ni
        de la compañía activa). Si el documento no se puede resolver de forma única, el
        evento se descarta y se registra en el log: es preferible no acumular a atribuir
        el movimiento a la compañía equivocada.
        """
        limpio, error = self._validar_payload_evento(evento, datos)
        if error:
            _logger.warning("Agente contabilidad: evento %s descartado (%s). Payload=%s", evento, error, datos)
            return False

        contexto = self._resolver_contexto_evento(evento, limpio["documento"], limpio["tercero"])
        if not contexto:
            _logger.warning(
                "Agente contabilidad: evento %s descartado; no se resolvió un documento único para %s (%s).",
                evento, limpio["documento"], limpio["tercero"],
            )
            return False

        company = contexto["company"]
        currency = contexto["currency"]
        fecha_evento = contexto["fecha"]
        periodo = fecha_evento.strftime("%Y-%m")
        monto_documento = contexto["monto_documento"]
        rounding = (currency.rounding if currency else 0.01) or 0.01
        coincide = float_compare(
            limpio["monto"], abs(monto_documento), precision_rounding=rounding) == 0
        if not coincide:
            _logger.warning(
                "Agente contabilidad: %s %s recibió monto %s pero el documento registra %s; "
                "se acumula el monto del documento.",
                evento, limpio["documento"], limpio["monto"], abs(monto_documento),
            )
        contexto_detalle = (
            "Documento %s#%s (comp=%s, moneda=%s, fecha_origen=%s); "
            "monto payload=%s, monto documento=%s (%s)." % (
                contexto["res_model"], contexto["res_id"], company.id,
                currency.name if currency else "?", contexto["fecha_origen"],
                limpio["monto"], abs(monto_documento), "coincide" if coincide else "difiere",
            )
        )

        Movimiento = self.env["migal.contabilidad.movimiento"]
        clave = Movimiento._calcular_clave(
            company.id, evento, contexto["res_model"], contexto["res_id"],
        )
        vals = {
            "company_id": company.id,
            "currency_id": currency.id if currency else self.env.company.currency_id.id,
            "evento": evento,
            "origen_agente": limpio["meta"]["origen"],
            "tipo_movimiento": limpio["meta"]["tipo"],
            "documento": limpio["documento"],
            "tercero": limpio["tercero"],
            "monto": monto_documento,
            "fecha_evento": fecha_evento,
            "periodo": periodo,
            "fecha_origen": contexto["fecha_origen"],
            "fecha_vencimiento": limpio["fecha_vencimiento"],
            "orden_compra": limpio["orden_compra"],
            "tipo_documento": contexto["tipo_documento"],
            "res_model": contexto["res_model"],
            "res_id": contexto["res_id"],
            "contexto_detalle": contexto_detalle,
            "payload_json": json.dumps(datos, ensure_ascii=False, default=str),
            "clave_idempotencia": clave,
        }
        try:
            Movimiento = Movimiento.with_context(_migal_cont_event_internal=_INTERNAL_EVENT_SENTINEL)
            rec, creado = Movimiento._registrar_desde_evento(vals)
            _logger.info(
                "Agente contabilidad: %s %s (%s, %s, comp=%s, nuevo=%s).",
                evento, limpio["documento"], limpio["tercero"], periodo, company.id, creado,
            )
            return rec
        except Exception as err:  # noqa: BLE001 - evitar pérdida silenciosa sin tumbar emisor
            _logger.exception("Agente contabilidad: error acumulando %s (%s): %s", evento, limpio["documento"], err)
            return False

    def _al_emitirse_comprobante_venta(self, datos):
        return self._acumular_evento("EV-038", datos)

    def _al_recibirse_comprobante_compra(self, datos):
        return self._acumular_evento("EV-040", datos)

    def _al_aplicarse_cobro(self, datos):
        return self._acumular_evento("EV-043", datos)

    def _al_registrarse_documento(self, datos):
        """Receptor de EV-055 (y compatibilidad si se invoca directamente)."""
        evento = "EV-055"
        if isinstance(datos, dict):
            if "factura" in datos and "cliente" in datos:
                evento = "EV-038"
            elif "factura" in datos and "proveedor" in datos:
                evento = "EV-040"
            elif "pago" in datos and "cliente" in datos:
                evento = "EV-043"
        return self._acumular_evento(evento, datos)

    def _resumen_movimientos_periodo(self, company, periodo, origen=None):
        """Agrupa movimientos acumulados por origen y evento sin mezclar monedas.

        Cada grupo expone ``montos_por_moneda`` y un ``monto``/``monto_total`` que solo
        tiene valor cuando hay una única moneda. Si el grupo es multimoneda, el total es
        ``None`` para no sumar importes de monedas distintas.
        """
        Movimiento = self.env["migal.contabilidad.movimiento"]
        dominio = [("company_id", "=", company.id), ("periodo", "=", periodo)]
        if origen:
            dominio.append(("origen_agente", "=", origen))
        registros = Movimiento.search(dominio, order="fecha_evento desc, id desc")
        por_evento = {
            ev: {
                "cantidad": 0,
                "origen": meta["origen"],
                "etiqueta": meta["etiqueta"],
                "montos_por_moneda": {},
            }
            for ev, meta in EVENTO_META.items()
        }
        por_origen = {
            "cobranzas": {"cantidad": 0, "montos_por_moneda": {}},
            "pagos": {"cantidad": 0, "montos_por_moneda": {}},
        }
        items = []
        for reg in registros:
            ev = reg.evento
            moneda = reg.currency_id.name or "Sin moneda"
            por_evento[ev]["cantidad"] += 1
            _sumar_moneda(por_evento[ev]["montos_por_moneda"], moneda, reg.monto)
            ori = por_origen[reg.origen_agente]
            ori["cantidad"] += 1
            _sumar_moneda(ori["montos_por_moneda"], moneda, reg.monto)
            items.append({
                "id": reg.id,
                "evento": ev,
                "origen": reg.origen_agente,
                "tipo": reg.tipo_movimiento,
                "documento": reg.documento,
                "tercero": reg.tercero,
                "monto": round(reg.monto, 2),
                "moneda": moneda,
                "currency_id": reg.currency_id.id,
                "fecha": fields.Date.to_string(reg.fecha_evento),
                "vencimiento": fields.Date.to_string(reg.fecha_vencimiento) if reg.fecha_vencimiento else None,
                "orden_compra": reg.orden_compra or None,
            })
        for datos in por_evento.values():
            datos["monto"] = _total_si_una_moneda(datos["montos_por_moneda"])
            datos["multimoneda"] = len(datos["montos_por_moneda"]) > 1
        for datos in por_origen.values():
            datos["monto_total"] = _total_si_una_moneda(datos["montos_por_moneda"])
            datos["multimoneda"] = len(datos["montos_por_moneda"]) > 1
        return registros, por_evento, por_origen, items

    def _cobertura_movimientos(self, company, inicio, fin, por_evento, origen=None):
        """Compara los eventos acumulados con los documentos reales del periodo.

        Los movimientos se acumulan solo desde que el módulo escucha eventos, por lo que
        la cobertura es informativa: ``disponible`` si hay al menos tantos eventos como
        documentos reales; ``parcial`` si faltan eventos; ``no_disponible`` si no se puede
        verificar por permisos o campos ausentes.

        Cuando se indica ``origen`` (cobranzas/pagos), la cobertura se limita a los eventos
        de ese origen para no marcar como parcial por documentos de otro origen.
        """
        Move = self.env["account.move"]
        Payment = self.env["account.payment"]
        if not Move.has_access("read") or not Payment.has_access("read"):
            return {
                "estado": "no_disponible",
                "calculable": False,
                "motivo": "Sin permiso de lectura para verificar la cobertura.",
                "detalle": {},
            }
        requeridos = ("invoice_date", "state", "move_type")
        faltantes = [c for c in requeridos if c not in Move._fields]
        if faltantes or "date" not in Payment._fields:
            return {
                "estado": "no_disponible",
                "calculable": False,
                "motivo": "Faltan campos para verificar la cobertura: %s." % ", ".join(faltantes or ["date"]),
                "detalle": {},
            }

        esperado = {
            "EV-038": Move.search_count([
                ("company_id", "=", company.id), ("move_type", "in", ("out_invoice", "out_refund")),
                ("state", "=", "posted"), ("invoice_date", ">=", inicio), ("invoice_date", "<=", fin),
            ]),
            "EV-040": Move.search_count([
                ("company_id", "=", company.id), ("move_type", "in", ("in_invoice", "in_refund")),
                ("state", "=", "posted"), ("invoice_date", ">=", inicio), ("invoice_date", "<=", fin),
            ]),
            "EV-043": Payment.search_count([
                ("company_id", "=", company.id), ("payment_type", "=", "inbound"),
                ("partner_type", "=", "customer"),
                ("state", "not in", ("draft", "canceled", "cancel", "rejected")),
                ("date", ">=", inicio), ("date", "<=", fin),
            ]),
            "EV-055": Payment.search_count([
                ("company_id", "=", company.id), ("payment_type", "=", "outbound"),
                ("partner_type", "=", "supplier"),
                ("state", "not in", ("draft", "canceled", "cancel", "rejected")),
                ("date", ">=", inicio), ("date", "<=", fin),
            ]),
        }
        eventos_origen = {
            "cobranzas": ("EV-038", "EV-043"),
            "pagos": ("EV-040", "EV-055"),
        }
        eventos_evaluados = eventos_origen.get(origen, ("EV-038", "EV-040", "EV-043", "EV-055"))
        detalle = {}
        completa = True
        for ev in eventos_evaluados:
            cantidad_esperada = esperado[ev]
            acumulado = por_evento.get(ev, {}).get("cantidad", 0)
            cubierto = acumulado >= cantidad_esperada
            completa = completa and cubierto
            detalle[ev] = {
                "documentos_periodo": cantidad_esperada,
                "eventos_acumulados": acumulado,
                "cubierto": cubierto,
            }
        return {
            "estado": "disponible" if completa else "parcial",
            "calculable": True,
            "motivo": False,
            "origen": origen or "global",
            "nota": "Los eventos se acumulan desde que el módulo está instalado; "
                    "la cobertura compara con los documentos reales del periodo.",
            "detalle": detalle,
        }

    def movimientos_mes(self, periodo=None, origen=None):
        """Consulta movimientos acumulados por eventos del periodo y compañía activa."""
        titulo = "Movimientos acumulados del mes"
        periodo_norm, _ini, _fin, err = _rango_periodo(periodo, self._hoy())
        if err:
            return self._resultado(False, "error", titulo, err)
        if origen and origen not in ("cobranzas", "pagos"):
            return self._resultado(False, "error", titulo, "El origen debe ser cobranzas o pagos.")

        company = self.env.company
        inicio = _ini
        fin = _fin
        registros, por_evento, por_origen, items = self._resumen_movimientos_periodo(
            company, periodo_norm, origen=origen,
        )
        cobertura = self._cobertura_movimientos(company, inicio, fin, por_evento, origen=origen)
        filas = [
            [
                it["evento"],
                it["origen"].capitalize(),
                it["documento"],
                it["tercero"],
                it["moneda"],
                format_date(self.env, fields.Date.to_date(it["fecha"])),
                _monto_con_moneda(it["monto"], it["moneda"]),
            ]
            for it in items
        ]
        if items:
            mensaje = (
                f"Periodo {periodo_norm}: {len(items)} movimiento(s) registrado(s) "
                f"(cobranzas: {por_origen['cobranzas']['cantidad']}, pagos: {por_origen['pagos']['cantidad']})."
            )
            estado = "ok"
        else:
            mensaje = f"No hay movimientos registrados en el periodo {periodo_norm}."
            estado = "sin_resultados"

        avisos = []
        if items:
            avisos.append("Los montos se muestran por moneda y no se suman monedas distintas en un mismo total.")
        if cobertura["estado"] == "parcial":
            avisos.append(
                "La información del periodo es parcial y puede faltar frente a los documentos reales."
            )
        elif cobertura["estado"] == "no_disponible":
            avisos.append("No se pudo confirmar si la información del periodo está completa.")
        datos = {
                "company_id": company.id,
                "periodo": periodo_norm,
                "origen_filtro": origen or None,
                "total_registros": len(registros),
                "resumen_origen": por_origen,
                "resumen_eventos": por_evento,
                "cobertura": cobertura,
                "movimientos_evento": items,
            }
        if filas:
            datos["tabla"] = {
                    "columnas": ["Evento", "Origen", "Documento", "Tercero", "Moneda", "Fecha", "Monto"],
                    "filas": filas,
                }
        return self._resultado(
            True, estado, titulo, mensaje,
            reglas=["RN-009", "RN-014"],
            avisos=avisos,
            datos=datos,
        )
