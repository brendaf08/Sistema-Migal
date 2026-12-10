"""Bloque 4: Detección de inconsistencias contables y emisión de EV-058.

Solo lectura sobre los registros contables. El agente no concilia, no confirma, no paga ni
corrige: detecta, explica y, cuando el hallazgo es verificable, avisa a Cobranzas y Pagos
con EV-058.

Reglas de emisión:
- Se emite solo para hallazgos verificados.
- Anticipos, aplicaciones parciales y casos no verificables se informan, pero no se emiten.
- La emisión es idempotente por compañía + tipo + documento + registro de origen; solo se
  registra cuando al menos un agente receptor confirmó la entrega.
"""
from datetime import timedelta
import logging
import re

from odoo import fields, models
from odoo.tools import float_compare

from odoo.addons.migal_agente.agent.guardrails import normalize

from .movimiento_evento import _INTERNAL_EMISION_SENTINEL

_logger = logging.getLogger(__name__)

DIAS_DEFECTO = 30
DIAS_MAXIMO = 365
TOLERANCIA_RELATIVA = 0.005

_TIPOS = {
    "factura_sin_recepcion": "Factura de proveedor sin recepción",
    "pago_sin_factura": "Pago sin factura aplicada",
    "monto_no_cuadra": "Precio unitario no cuadra con la orden de compra",
}


def _soles(valor):
    return "S/ {:,.2f}".format(valor or 0.0)


def _compacto(texto):
    return re.sub(r"[^a-z0-9]", "", normalize(texto or ""))


def _monto_moneda(valor, moneda):
    """Formatea un monto con su moneda real, sin asumir soles."""
    nombre = (moneda or "").strip()
    if nombre.upper() in ("", "PEN", "S/", "SOL", "SOLES"):
        return _soles(valor)
    return "{} {:,.2f}".format(nombre, valor or 0.0)


class AgenteContabilidadInconsistencias(models.AbstractModel):
    _inherit = "migal.agente.contabilidad"

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------
    def _hallazgo(self, tipo, registro, detalle, *, monto=None, verificado=True, motivo=None):
        return {
            "tipo": tipo,
            "tipo_etiqueta": _TIPOS.get(tipo, tipo),
            "documento": registro.name or ("#%s" % registro.id),
            "tercero": registro.partner_id.display_name if registro.partner_id else "Sin tercero",
            "detalle": detalle,
            "monto": round(float(monto), 2) if monto is not None else None,
            "moneda": (registro.currency_id.name or "") if "currency_id" in registro._fields else "",
            "verificado": bool(verificado),
            "motivo_no_emitido": motivo,
            "res_model": registro._name,
            "res_id": registro.id,
            "emitido": False,
            "ya_emitido": False,
            "receptores": "",
        }

    # ------------------------------------------------------------------
    # Detección 1: factura de proveedor sin recepción
    # ------------------------------------------------------------------
    def _detectar_facturas_sin_recepcion(self, company, inicio, fin):
        Line = self.env["account.move.line"]
        if "purchase_line_id" not in Line._fields or "purchase.order" not in self.env:
            return {"calculable": False, "motivo": "purchase no está instalado o falta purchase_line_id."}, []
        PO = self.env["purchase.order"]
        if not PO.has_access("read"):
            return {"calculable": False, "motivo": "Sin permiso de lectura sobre purchase.order."}, []
        if "receipt_status" not in PO._fields:
            return {"calculable": False,
                    "motivo": "purchase_stock no está instalado; no se puede verificar la recepción."}, []

        Move = self.env["account.move"]
        if not Move.has_access("read"):
            return {"calculable": False, "motivo": "Sin permiso de lectura sobre account.move."}, []

        facturas = Move.search([
            ("company_id", "=", company.id),
            ("move_type", "in", ("in_invoice", "in_refund")),
            ("state", "=", "posted"),
            ("invoice_date", ">=", inicio),
            ("invoice_date", "<=", fin),
        ], order="invoice_date, id")
        hallazgos = []
        for factura in facturas:
            lineas_po = factura.invoice_line_ids.filtered("purchase_line_id")
            if not lineas_po:
                continue
            ordenes = lineas_po.purchase_line_id.order_id
            pendientes = ordenes.filtered(lambda o: o.receipt_status in ("pending", "partial"))
            if not pendientes:
                continue
            detalle = "La factura está vinculada a la(s) orden(es) %s, con recepción pendiente o parcial." % (
                ", ".join(pendientes.mapped("name")))
            hallazgos.append(self._hallazgo(
                "factura_sin_recepcion", factura, detalle, monto=factura.amount_total,
            ))
        return {"calculable": True, "motivo": False}, hallazgos

    # ------------------------------------------------------------------
    # Detección 2: pago sin factura aplicada
    # ------------------------------------------------------------------
    def _documento_referenciado(self, pago, company):
        """Busca un comprobante del mismo tercero mencionado en la referencia del pago."""
        if not pago.partner_id:
            return False
        textos = [pago.memo or "", pago.payment_reference or ""]
        texto = _compacto(" ".join(textos))
        if not texto:
            return False
        tipos = ("out_invoice", "out_refund") if pago.payment_type == "inbound" else ("in_invoice", "in_refund")
        candidatos = self.env["account.move"].search([
            ("company_id", "=", company.id),
            ("partner_id", "=", pago.partner_id.id),
            ("move_type", "in", tipos),
            ("state", "=", "posted"),
        ], order="invoice_date desc, id desc", limit=50)
        for move in candidatos:
            if move.name and _compacto(move.name) in texto:
                return move
        return False

    def _detectar_pagos_sin_factura(self, company, inicio, fin):
        Payment = self.env["account.payment"]
        if not Payment.has_access("read"):
            return {"calculable": False, "motivo": "Sin permiso de lectura sobre account.payment."}, []
        requeridos = ("reconciled_invoice_ids", "reconciled_bill_ids", "is_reconciled")
        faltantes = [c for c in requeridos if c not in Payment._fields]
        if faltantes:
            return {"calculable": False,
                    "motivo": "Faltan campos de conciliación en account.payment: %s." % ", ".join(faltantes)}, []
        if not self.env["account.move"].has_access("read"):
            return {"calculable": False, "motivo": "Sin permiso de lectura sobre account.move."}, []

        pagos = Payment.search([
            ("company_id", "=", company.id),
            ("state", "not in", ("draft", "canceled", "cancel", "rejected")),
            ("date", ">=", inicio),
            ("date", "<=", fin),
        ], order="date desc, id desc")
        hallazgos = []
        for pago in pagos:
            vinculadas = pago.reconciled_invoice_ids | pago.reconciled_bill_ids
            if vinculadas:
                if not pago.is_reconciled:
                    hallazgos.append(self._hallazgo(
                        "pago_sin_factura", pago,
                        "El pago tiene una aplicación parcial (%s comprobante(s)); no se emite aviso."
                        % len(vinculadas),
                        monto=pago.amount, verificado=False,
                        motivo="Aplicación parcial: revisar, no es una inconsistencia verificada.",
                    ))
                continue
            referencia = self._documento_referenciado(pago, company)
            if referencia:
                hallazgos.append(self._hallazgo(
                    "pago_sin_factura", pago,
                    "El pago referencia el comprobante %s, pero no está conciliado con él." % referencia.name,
                    monto=pago.amount, verificado=True,
                ))
            else:
                hallazgos.append(self._hallazgo(
                    "pago_sin_factura", pago,
                    "El pago no está conciliado y no referencia un comprobante concreto.",
                    monto=pago.amount, verificado=False,
                    motivo="Posible anticipo o pago aún no aplicado; no verificable como inconsistencia.",
                ))
        return {"calculable": True, "motivo": False}, hallazgos

    # ------------------------------------------------------------------
    # Detección 3: montos que no cuadran con la orden de compra
    # ------------------------------------------------------------------
    def _detectar_montos_no_cuadran(self, company, inicio, fin):
        Line = self.env["account.move.line"]
        if "purchase_line_id" not in Line._fields:
            return {"calculable": False, "motivo": "purchase no está instalado o falta purchase_line_id."}, []
        Move = self.env["account.move"]
        if not Move.has_access("read"):
            return {"calculable": False, "motivo": "Sin permiso de lectura sobre account.move."}, []

        facturas = Move.search([
            ("company_id", "=", company.id),
            ("move_type", "in", ("in_invoice", "in_refund")),
            ("state", "=", "posted"),
            ("invoice_date", ">=", inicio),
            ("invoice_date", "<=", fin),
        ], order="invoice_date, id")
        hallazgos = []
        for factura in facturas:
            moneda_factura = factura.currency_id
            for linea in factura.invoice_line_ids.filtered("purchase_line_id"):
                po_linea = linea.purchase_line_id
                moneda_oc = po_linea.order_id.currency_id
                if moneda_factura and moneda_oc and moneda_factura != moneda_oc:
                    hallazgos.append(self._hallazgo(
                        "monto_no_cuadra", factura,
                        "La factura y la orden %s usan monedas distintas; no es comparable el precio unitario." % po_linea.order_id.name,
                        monto=linea.price_subtotal, verificado=False,
                        motivo="Moneda distinta entre factura y orden de compra.",
                    ))
                    continue
                rounding = (moneda_factura.rounding if moneda_factura else 0.01) or 0.01
                if float_compare(linea.price_unit, po_linea.price_unit, precision_rounding=rounding) == 0:
                    continue
                hallazgos.append(self._hallazgo(
                    "monto_no_cuadra", factura,
                    "La línea «%s» tiene precio unitario %s en la factura, pero la orden %s fija precio unitario %s (comparación por precio unitario, no por cantidad/subtotal)." % (
                        (linea.name or "")[:60],
                        _monto_moneda(linea.price_unit, moneda_factura.name if moneda_factura else ""),
                        po_linea.order_id.name,
                        _monto_moneda(po_linea.price_unit, moneda_oc.name if moneda_oc else "")),
                    monto=linea.price_subtotal, verificado=True,
                ))
        return {"calculable": True, "motivo": False}, hallazgos

    # ------------------------------------------------------------------
    # Emisión idempotente de EV-058
    # ------------------------------------------------------------------
    def _emitir_hallazgo(self, company, hallazgo, emitir=True):
        """Emite EV-058 con registro create-only de entrega.

        Garantía: idempotencia best-effort por clave única. No crea registros bloqueantes
        ante ausencia de receptor o fallo antes de entrega; permite reintento en la próxima
        detección. Si la entrega ocurre pero el registro no llega a confirmar por caída/
        rollback, un reintento puede reemitir (at-least-once). No se garantiza exactly-once.
        """
        if not hallazgo["verificado"]:
            hallazgo["motivo_no_emitido"] = hallazgo.get("motivo_no_emitido") or "No verificado."
            return False
        if not emitir:
            hallazgo["motivo_no_emitido"] = "La notificación no se envió porque la emisión está desactivada."
            return False

        Emision = self.env["migal.contabilidad.inconsistencia.emision"].with_context(
            _migal_cont_emision_internal=_INTERNAL_EMISION_SENTINEL,
        )
        clave = Emision._calcular_clave(
            company.id, hallazgo["tipo"], hallazgo["documento"],
            hallazgo["res_model"], hallazgo["res_id"],
        )
        existente = Emision._obtener_emision(company.id, clave)
        if existente:
            hallazgo["ya_emitido"] = True
            hallazgo["receptores"] = existente.receptores or ""
            return False

        datos = {
            "tipo": hallazgo["tipo"],
            "documento": hallazgo["documento"],
            "detalle": hallazgo["detalle"],
        }
        try:
            entregados = self._emitir("EV-058", datos) or []
        except Exception:  # noqa: BLE001 - no romper la herramienta; permitir reintento
            _logger.exception("Agente contabilidad: fallo emitiendo EV-058 para %s.", hallazgo["documento"])
            hallazgo["motivo_no_emitido"] = "No se pudo enviar la notificación en este momento."
            return False

        if not entregados:
            hallazgo["motivo_no_emitido"] = "No se encontró ningún receptor para la notificación."
            return False

        try:
            reg, estado_reg = Emision._registrar_entrega({
                "company_id": company.id,
                "tipo": hallazgo["tipo"],
                "documento": hallazgo["documento"],
                "detalle": hallazgo["detalle"],
                "res_model": hallazgo["res_model"],
                "res_id": hallazgo["res_id"],
                "clave_idempotencia": clave,
                "receptores": ", ".join(entregados),
            })
        except Exception:  # noqa: BLE001 - entrega ya ocurrió; no crear bloqueo mutable
            _logger.exception(
                "Agente contabilidad: EV-058 entregado pero no se pudo confirmar registro (%s). "
                "Puede existir reintento at-least-once.", hallazgo["documento"],
            )
            hallazgo["motivo_no_emitido"] = "La notificación se envió, pero no se pudo confirmar su registro."
            return False

        if estado_reg == "ya_entregado":
            hallazgo["ya_emitido"] = True
            hallazgo["receptores"] = reg.receptores or ", ".join(entregados)
            return False
        if estado_reg == "conflicto":
            _logger.warning(
                "Agente contabilidad: conflicto de idempotencia al registrar EV-058 %s (%s); "
                "no se reemite en la misma transacción.",
                hallazgo["tipo"], hallazgo["documento"],
            )
            hallazgo["motivo_no_emitido"] = "No se pudo confirmar la notificación por un conflicto temporal."
            return False

        hallazgo["emitido"] = True
        hallazgo["receptores"] = ", ".join(entregados)
        return True

    # ------------------------------------------------------------------
    # Herramienta
    # ------------------------------------------------------------------
    def detectar_inconsistencias(self, dias=None, emitir=None):
        """Detecta inconsistencias verificables y emite EV-058 solo para las confirmadas."""
        titulo = "Inconsistencias contables"
        if dias in (None, False, ""):
            dias = DIAS_DEFECTO
        if isinstance(dias, bool) or not isinstance(dias, (int, float)) or int(dias) != dias:
            return self._resultado(False, "error", titulo, "Los días deben ser un número entero.")
        dias = int(dias)
        if not 1 <= dias <= DIAS_MAXIMO:
            return self._resultado(False, "error", titulo, "Los días deben estar entre 1 y %s." % DIAS_MAXIMO)
        emitir = True if emitir is None else bool(emitir)

        company = self.env.company
        hoy = self._hoy()
        inicio = hoy - timedelta(days=dias - 1)

        chequeos = {}
        hallazgos = []

        chequeos["factura_sin_recepcion"], encontrados = self._detectar_facturas_sin_recepcion(
            company, inicio, hoy)
        hallazgos += encontrados

        chequeos["pago_sin_factura"], encontrados = self._detectar_pagos_sin_factura(
            company, inicio, hoy)
        hallazgos += encontrados

        chequeos["monto_no_cuadra"], encontrados = self._detectar_montos_no_cuadran(
            company, inicio, hoy)
        hallazgos += encontrados

        emitidos = 0
        for hallazgo in hallazgos:
            if self._emitir_hallazgo(company, hallazgo, emitir=emitir):
                emitidos += 1

        verificados = sum(1 for h in hallazgos if h["verificado"])
        observaciones = len(hallazgos) - verificados
        ya_emitidos = sum(1 for h in hallazgos if h["ya_emitido"])

        controles = []
        avisos = []
        for nombre, info in chequeos.items():
            if not info["calculable"]:
                controles.append(self._control(_TIPOS[nombre], False, info["motivo"]))
                avisos.append("No se pudo verificar %s: %s" % (_TIPOS[nombre].lower(), info["motivo"]))

        filas = [
            [
                h["tipo_etiqueta"],
                h["documento"],
                h["tercero"],
                _monto_moneda(h["monto"], h["moneda"]) if h["monto"] is not None else "-",
                "Verificado" if h["verificado"] else "Observación",
                "Sí" if h["emitido"] else ("Ya emitido" if h["ya_emitido"] else "No"),
                h["detalle"] if h["verificado"] else (h["motivo_no_emitido"] or h["detalle"]),
            ]
            for h in hallazgos
        ]

        hay_no_calculable = any(not info["calculable"] for info in chequeos.values())
        if not hallazgos:
            if hay_no_calculable:
                mensaje = "No se detectaron inconsistencias contables en los últimos %s días, pero algunas verificaciones no pudieron completarse." % dias
                estado = "alerta"
            else:
                mensaje = "No se detectaron inconsistencias contables en los últimos %s días." % dias
                estado = "ok"
        else:
            estado = "alerta"
            partes = ["%s hallazgo(s): %s verificado(s), %s observación(es)." % (len(hallazgos), verificados, observaciones)]
            if emitidos:
                partes.append("%s notificación(es) enviada(s)." % emitidos)
            if ya_emitidos:
                partes.append("%s ya había(n) sido notificada(s)." % ya_emitidos)
            mensaje = " ".join(partes)
        if hay_no_calculable and hallazgos:
            mensaje = "%s Algunas verificaciones no pudieron completarse." % mensaje

        datos = {
            "company_id": company.id,
            "dias": dias,
            "fecha_desde": fields.Date.to_string(inicio),
            "fecha_hasta": fields.Date.to_string(hoy),
            "emitir_solicitado": emitir,
            "resumen": {
                "hallazgos": len(hallazgos),
                "verificados": verificados,
                "observaciones": observaciones,
                "emitidos": emitidos,
                "ya_emitidos": ya_emitidos,
            },
            "chequeos": chequeos,
            "hallazgos": hallazgos,
        }
        if filas:
            datos["tabla"] = {
                "columnas": [
                    "Tipo", "Documento", "Tercero", "Monto", "Clasificación", "Notificación", "Detalle",
                ],
                "filas": filas,
            }

        return self._resultado(
            True, estado, titulo, mensaje,
            reglas=["RN-014"],
            avisos=avisos,
            controles=controles,
            datos=datos,
        )
