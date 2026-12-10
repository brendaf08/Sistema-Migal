"""Propuesta del programa de pagos a proveedores, ordenada por vencimiento (RN-013, RN-014).

La herramienta solo propone: no registra, concilia ni ejecuta pagos.
"""
from datetime import timedelta

from odoo import models
from odoo.tools import format_date

from .cruce import _importe


class AgentePagosPrograma(models.AbstractModel):
    _inherit = "migal.agente.pagos"

    def _clasificar_para_pago(self, facturas):
        """Separa las facturas publicadas en programables, gastos sin orden de compra y observadas."""
        programa, sin_orden, excluidas = facturas.browse(), facturas.browse(), facturas.browse()
        for factura in facturas:
            revision = self._revisar(factura)
            if all(c["ok"] for c in revision["controles"]):
                programa |= factura
            elif not (revision["ordenes"] or revision["sin_aplicar"]
                      or revision.get("difiere_xml") or revision.get("difiere_total")):
                # Sin orden no hay con qué cruzar: Finanzas decide si el gasto corresponde.
                sin_orden |= factura
            else:
                excluidas |= factura
        return programa, sin_orden, excluidas

    def _total_compania(self, facturas):
        """Saldo pendiente en moneda de la compañía."""
        return round(sum(abs(f.amount_residual_signed) for f in facturas), 2)

    def proponer_programa_pagos(self, dias=None, proveedor=None):
        hoy = self._hoy()
        abiertas = self._facturas_abiertas(proveedor)
        publicadas = abiertas.filtered(lambda f: f.state == "posted")
        if dias:
            limite = hoy + timedelta(days=dias)
            publicadas = publicadas.filtered(lambda f: not f.invoice_date_due or f.invoice_date_due <= limite)
        # Las vencidas y más próximas primero; sin fecha, al final.
        publicadas = publicadas.sorted(lambda f: (not f.invoice_date_due, f.invoice_date_due or hoy, f.id))
        programa, sin_orden, excluidas = self._clasificar_para_pago(publicadas)

        def fila(turno, factura):
            vence = factura.invoice_date_due
            texto = format_date(self.env, vence) if vence else "Sin fecha"
            if vence and vence < hoy:
                texto += " (vencida)"
            return [turno, factura.name, factura.partner_id.display_name, texto,
                    _importe(factura.currency_id, factura.amount_residual)]

        filas = [fila(str(turno), f) for turno, f in enumerate(programa, start=1)]
        filas += [fila("Sin orden", f) for f in sin_orden]

        moneda = self.env.company.currency_id
        total = self._total_compania(programa)
        total_sin_orden = self._total_compania(sin_orden)
        vencido = self._total_compania(programa.filtered(lambda f: f.invoice_date_due and f.invoice_date_due < hoy))
        mensaje = "%s facturas programadas por %s (vencido %s)." % (
            len(programa), _importe(moneda, total), _importe(moneda, vencido))
        if sin_orden:
            mensaje += " Aparte, %s gastos sin orden de compra por %s." % (
                len(sin_orden), _importe(moneda, total_sin_orden))
        if excluidas:
            mensaje += " %s facturas quedan fuera por observaciones." % len(excluidas)

        avisos = ["Es una propuesta: FCO decide y registra los pagos (RN-014)."]
        if sin_orden:
            avisos.append("Los gastos sin orden de compra requieren que Finanzas confirme que corresponden.")
        if excluidas:
            avisos.append("Las facturas con observaciones se consultan con «facturas por revisar».")
        borradores = len(abiertas.filtered(lambda f: f.state == "draft"))
        if borradores:
            avisos.append("Facturas en borrador que no se incluyen hasta publicarlas: %s." % borradores)

        return self._resultado(
            True, "alerta" if sin_orden or excluidas else "ok", "Programa de pagos propuesto", mensaje,
            reglas=["RN-013", "RN-014"], avisos=avisos,
            datos={"programa": programa.mapped("name"), "sin_orden": sin_orden.mapped("name"),
                   "excluidas": excluidas.mapped("name"), "total_programado": total,
                   "total_sin_orden": total_sin_orden, "vencido": vencido,
                   "tabla": {"columnas": ["Turno", "Documento", "Proveedor", "Vence", "Saldo"], "filas": filas}})
