"""Agente de cuentas por pagar. Responsable: Diego Pinedo.

Ficha y tareas: producto/agentes/pagos.md
"""
import re
from datetime import timedelta

from odoo import models
from odoo.tools import format_date

SIN_ENTRADA = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
DIAS = {"type": "integer", "description": "Días de la ventana de análisis.", "minimum": 1, "maximum": 730}
NOMBRE = {"type": "string", "minLength": 2, "maxLength": 120, "description": "Nombre, RUC/DNI o referencia."}


def _soles(valor):
    return "S/ {:,.2f}".format(valor or 0.0)


def _importe_escrito(texto):
    """Número de un importe escrito como 1481.44, 1,481.44, 1.481,44 o 481,44.

    Un formato no reconocido se devuelve como texto para que la validación lo rechace en lugar de ignorarlo.
    """
    texto = texto.rstrip(".,")
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?", texto):
        return float(texto.replace(",", ""))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{1,2}", texto):
        return float(texto.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d+,\d{1,2}", texto):
        return float(texto.replace(",", "."))
    return texto


class AgentePagos(models.AbstractModel):
    _name = "migal.agente.pagos"
    _inherit = "migal.agente.especialista"
    _description = "Agente MIGAL · Cuentas por pagar"
    _agente_codigo = "pagos"
    _agente_nombre = "Cuentas por pagar"

    def _herramientas(self):
        return {
            "facturas_por_vencer": {
                "description": "Facturas de proveedor sin pagar que vencen en los próximos días o ya vencieron.",
                "input_schema": {"type": "object", "properties": {"dias": DIAS, "proveedor": NOMBRE}, "required": [],
                                 "additionalProperties": False},
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-014"],
                "metodo": "facturas_por_vencer",
            },
            "resumen_obligaciones": {
                "description": "Total por pagar a proveedores, vencido y por vencer en 7 días.",
                "input_schema": SIN_ENTRADA,
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": [],
                "metodo": "resumen_obligaciones",
            },
            "cruzar_factura": {
                "description": "Compara una factura de proveedor con la orden de compra, la recepción y los precios, "
                               "y avisa si hay pagos o notas de crédito sin aplicar.",
                "input_schema": {"type": "object", "properties": {
                    "factura": {"type": "string", "minLength": 3, "maxLength": 60,
                                "description": "Número o referencia de la factura, p. ej. F001-00003307."},
                    "proveedor": NOMBRE}, "required": ["factura"], "additionalProperties": False},
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-013", "RN-014"],
                "metodo": "cruzar_factura",
            },
            "facturas_por_revisar": {
                "description": "Facturas de proveedor abiertas con diferencias o pagos sin aplicar, y compras "
                               "recibidas que aún no tienen factura.",
                "input_schema": {"type": "object", "properties": {"proveedor": NOMBRE}, "required": [],
                                 "additionalProperties": False},
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-013", "RN-014"],
                "metodo": "facturas_por_revisar",
            },
            "proponer_programa_pagos": {
                "description": "Orden sugerido de pago a proveedores por vencimiento, sin las facturas observadas "
                               "y con los gastos sin orden de compra aparte. No registra pagos.",
                "input_schema": {"type": "object", "properties": {"dias": DIAS, "proveedor": NOMBRE},
                                 "required": [], "additionalProperties": False},
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-013", "RN-014"],
                "metodo": "proponer_programa_pagos",
            },
            "preparar_factura_compra": {
                "description": "Prepara en borrador la factura de proveedor de una orden de compra, con lo recibido "
                               "y aún no facturado, para un comprobante sin factura electrónica. Con el total del "
                               "comprobante, avisa si no coincide. No la publica.",
                "input_schema": {"type": "object", "properties": {
                    "orden_compra": {"type": "string", "pattern": r"^[A-Za-z]{1,4}\d{3,}$", "maxLength": 30,
                                     "description": "Orden de compra, p. ej. P00006."},
                    "numero": {"type": "string", "pattern": r"^[A-Za-z0-9]{4}-\d{1,8}$", "maxLength": 13,
                               "description": "Serie y número del comprobante, p. ej. F001-00000123."},
                    "fecha": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "maxLength": 10,
                              "description": "Fecha de emisión, AAAA-MM-DD."},
                    "total": {"type": "number", "minimum": 0.01,
                              "description": "Importe total con impuestos que figura en el comprobante."}},
                    "required": ["orden_compra", "numero"], "additionalProperties": False},
                "roles": ["FCO"],
                "escritura": "Factura de proveedor en borrador; no se publica.",
                "reglas": ["RN-013"],
                "metodo": "preparar_factura_compra",
            },
        }

    def _eventos_escuchados(self):
        return {"EV-027": "_al_validarse_recepcion", "EV-058": "_al_detectarse_inconsistencia"}

    def _reconocer(self, texto):
        registro = re.search(r"\bprepara(?:r)?(?: la)? factura (?:de proveedor )?([a-z0-9]{4}-\d{1,8}) "
                             r"(?:de|para)(?: la)? (?:orden(?: de compra)? )?([a-z]{1,4}\d{3,})\b", texto)
        if registro:
            args = {"numero": registro.group(1), "orden_compra": registro.group(2)}
            total = re.match(r",? (?:por(?: un total de)?|(?:con )?(?:un )?total(?: de)?:?) (?:s/\.? ?)?(\d[\d.,]*)",
                             texto[registro.end():])
            if total:
                args["total"] = _importe_escrito(total.group(1))
            return "preparar_factura_compra", args
        if re.search(r"\bprograma(?:cion)? de pagos\b|\borden de pagos\b"
                     r"|\bque (?:facturas )?(?:pagamos|(?:debemos|hay que|conviene) pagar) primero\b", texto):
            ventana = re.search(r"\b([1-9]\d{0,2}) dias\b", texto)
            dias = min(int(ventana.group(1)), 730) if ventana else None
            return "proponer_programa_pagos", {"dias": dias} if dias else {}
        if re.search(r"\bfacturas?(?: de proveedor(?:es)?)? (?:por|para) revisar\b|\bque facturas (?:debo |hay que )?revisar\b"
                     r"|\b(?:compras?|recibid[oa]s?|mercaderia)(?: recibid[oa]s?)? sin factura\b", texto):
            return "facturas_por_revisar", {}
        cruce = re.search(r"\b(?:revisa|revisar|cruza|cruzar|cruce(?: de)?|verifica|verificar)(?: la)? factura "
                          r"(?:de proveedor )?([a-z0-9]+(?:-[a-z0-9]+)+)", texto)
        if cruce:
            return "cruzar_factura", {"factura": cruce.group(1)}
        if re.search(r"\b(facturas? por vencer|cuentas por pagar|que debemos|deudas? con proveedores|facturas? de proveedor)\b", texto):
            ventana = re.search(r"\b(\d{1,5}) dias\b", texto)
            dias = min(int(ventana.group(1)), 730) if ventana else 0
            return "facturas_por_vencer", {"dias": dias} if dias else {}
        return None

    def _acciones_widget(self, record):
        if record._name == "res.partner" and record.supplier_rank:
            return [{"id": "facturas_por_vencer", "label": "Facturas por vencer", "icon": "fa-calendar",
                     "descripcion": "Facturas de este proveedor sin pagar"}]
        return []

    def _argumentos_widget(self, accion, record, params):
        if accion == "facturas_por_vencer":
            return {"proveedor": record.commercial_partner_id.name[:120], "dias": 60}
        return None

    def _coincide_proveedor(self, socio, proveedor):
        """True si el texto indicado es parte del nombre del proveedor o su RUC/DNI completo."""
        texto = (proveedor or "").strip().casefold()
        if texto in (socio.display_name or "").casefold():
            return True
        documento = (socio.commercial_partner_id.vat or socio.vat or "").strip().casefold()
        return bool(documento) and texto.replace(" ", "") == documento.replace(" ", "")

    def _por_pagar(self):
        return self.env["account.move"].search([
            ("move_type", "=", "in_invoice"), ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")), ("company_id", "=", self.env.company.id)],
            order="invoice_date_due")

    def facturas_por_vencer(self, dias=7, proveedor=None):
        hoy = self._hoy()
        facturas = self._por_pagar().filtered(lambda f: f.invoice_date_due and f.invoice_date_due <= hoy + timedelta(days=dias))
        if proveedor:
            facturas = facturas.filtered(lambda f: self._coincide_proveedor(f.partner_id, proveedor))
        vencidas = facturas.filtered(lambda f: f.invoice_date_due < hoy)
        filas = [[f.name, f.partner_id.display_name, format_date(self.env, f.invoice_date_due), _soles(f.amount_residual),
                  "Vencida" if f in vencidas else "Por vencer"] for f in facturas]
        return self._resultado(True, "ok", "Facturas de proveedor por vencer",
                               "%s facturas (%s vencidas) por %s." % (len(facturas), len(vencidas),
                                                                      _soles(sum(facturas.mapped("amount_residual")))),
                               reglas=["RN-014"], avisos=["Los pagos los ejecuta FCO; el agente solo propone (RN-014)."],
                               datos={"facturas": facturas.mapped("name"), "vencidas": vencidas.mapped("name"), "tabla": {
                                   "columnas": ["Factura", "Proveedor", "Vence", "Saldo", "Estado"], "filas": filas}})

    def resumen_obligaciones(self):
        hoy = self._hoy()
        facturas = self._por_pagar()
        por_pagar = sum(facturas.mapped("amount_residual"))
        vencido = sum(facturas.filtered(lambda f: f.invoice_date_due and f.invoice_date_due < hoy).mapped("amount_residual"))
        proximos = sum(facturas.filtered(lambda f: f.invoice_date_due and hoy <= f.invoice_date_due <= hoy + timedelta(days=7))
                       .mapped("amount_residual"))
        return self._resultado(True, "ok", "Obligaciones con proveedores", "Por pagar %s, vencido %s." % (
            _soles(por_pagar), _soles(vencido)), datos={"por_pagar": round(por_pagar, 2), "vencido": round(vencido, 2),
                                                        "proximos_7_dias": round(proximos, 2)})
