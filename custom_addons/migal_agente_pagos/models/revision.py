"""Lista de pendientes antes de pagar: facturas observadas y compras recibidas sin factura (RN-013, RN-014).

La herramienta solo lee: no publica, concilia, paga ni modifica documentos.
"""
from odoo import models
from odoo.tools.float_utils import float_compare

from .cruce import _importe

MOTIVOS_COMPRA = ("Orden de compra", "Recepción", "Precio")


class AgentePagosRevision(models.AbstractModel):
    _inherit = "migal.agente.pagos"

    def _del_proveedor(self, registros, proveedor):
        if not proveedor:
            return registros
        return registros.filtered(lambda r: proveedor.casefold() in (r.partner_id.display_name or "").casefold())

    def _facturas_abiertas(self, proveedor=None):
        """Facturas de proveedor en borrador o publicadas con saldo, de la compañía actual."""
        facturas = self.env["account.move"].search([
            ("move_type", "=", "in_invoice"), ("company_id", "=", self.env.company.id),
            "|", ("state", "=", "draft"),
            "&", ("state", "=", "posted"), ("payment_state", "in", ("not_paid", "partial"))],
            order="invoice_date_due, id")
        return self._del_proveedor(facturas, proveedor)

    def _motivos(self, factura, revision):
        observados = [c["control"] for c in revision["controles"] if not c["ok"]]
        if not revision["ordenes"]:
            # Sin orden fallan los tres controles de compra; se informa una sola causa.
            observados = ["Sin orden de compra"] + [c for c in observados if c not in MOTIVOS_COMPRA]
        if factura.state == "draft" and observados:
            observados.append("borrador")
        return ", ".join([observados[0]] + [m.lower() for m in observados[1:]]) if observados else ""

    def _recibido_sin_factura(self, proveedor=None):
        """{orden: importe con impuestos de lo recibido que no figura en ninguna factura}."""
        lineas = self.env["purchase.order.line"].search([
            ("order_id.state", "=", "purchase"), ("order_id.company_id", "=", self.env.company.id),
            ("display_type", "=", False), ("qty_received", ">", 0)], order="order_id, id")
        pendientes = {}
        for linea in self._del_proveedor(lineas, proveedor):
            # qty_invoiced incluye las facturas en borrador y descuenta las notas de crédito.
            falta = linea.qty_received - linea.qty_invoiced
            if float_compare(falta, 0.0, precision_digits=3) <= 0:
                continue
            unitario = linea.price_total / linea.product_qty if linea.product_qty else linea.price_unit
            pendientes[linea.order_id] = pendientes.get(linea.order_id, 0.0) + falta * unitario
        return pendientes

    def facturas_por_revisar(self, proveedor=None):
        observadas, filas, escalar = [], [], False
        for factura in self._facturas_abiertas(proveedor):
            revision = self._revisar(factura)
            motivos = self._motivos(factura, revision)
            if not motivos:
                continue
            escalar = escalar or revision["escalar"]
            numero = factura.name if factura.name and factura.name != "/" else factura.ref or factura.display_name
            saldo = factura.amount_total if factura.state == "draft" else factura.amount_residual
            observadas.append(numero)
            filas.append([numero, factura.partner_id.display_name, motivos, _importe(factura.currency_id, saldo)])

        pendientes = self._recibido_sin_factura(proveedor)
        for orden, importe in pendientes.items():
            filas.append([orden.name, orden.partner_id.display_name, "Recibido sin factura",
                          _importe(orden.currency_id, importe)])

        return self._resultado(
            True, "alerta" if filas else "ok", "Facturas y compras por revisar",
            "%s facturas con observaciones y %s compras recibidas sin factura." % (len(observadas), len(pendientes)),
            reglas=["RN-013", "RN-014"], escalar_a=["GER"] if escalar else [],
            avisos=["El detalle de cada factura se obtiene con «revisar factura» y su número.",
                    "El agente no aprueba ni ejecuta pagos; FCO decide (RN-014)."],
            datos={"facturas": observadas, "ordenes_sin_factura": [o.name for o in pendientes],
                   "tabla": {"columnas": ["Documento", "Proveedor", "Motivo", "Importe"], "filas": filas}})
