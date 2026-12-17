"""Registro en borrador de un comprobante sin XML, a partir de su orden de compra (RN-013).

La herramienta crea una factura de proveedor en borrador; no la publica ni la paga.
"""
from odoo import Command, fields, models
from odoo.tools.float_utils import float_compare

from .cruce import _cantidad, _importe

TITULO = "Factura en borrador"


class AgentePagosRegistro(models.AbstractModel):
    _inherit = "migal.agente.pagos"

    def _por_facturar(self, orden):
        """[(línea, cantidad)] recibida, o pedida si es un servicio, que no figura en ninguna factura."""
        pendientes = []
        for linea in orden.order_line.filtered(lambda l: l.product_id and not l.display_type):
            base = linea.product_qty if linea.product_id.type == "service" else linea.qty_received
            # qty_invoiced incluye las facturas en borrador.
            falta = base - linea.qty_invoiced
            if float_compare(falta, 0.0, precision_digits=3) > 0:
                pendientes.append((linea, falta))
        return pendientes

    def _fecha_emision(self, fecha):
        """(fecha, None) si la fecha es válida, o (None, motivo) para responder sin crear nada."""
        try:
            fecha = fields.Date.to_date(fecha)
        except ValueError:
            return None, "La fecha %s no existe en el calendario. Indicarla como AAAA-MM-DD." % fecha
        if fecha > self._hoy():
            return None, "La fecha de emisión %s es posterior a hoy. Revisar el comprobante." % fecha
        return fecha, None

    def preparar_factura_compra(self, orden_compra, numero, fecha=None, total=None):
        numero = numero.upper()
        if fecha:
            fecha, motivo = self._fecha_emision(fecha)
            if motivo:
                return self._resultado(False, "entrada_invalida", TITULO, motivo)
        orden = self.env["purchase.order"].search(
            [("name", "=", orden_compra.upper()), ("company_id", "=", self.env.company.id)], limit=1)
        if orden.state != "purchase":
            return self._resultado(False, "error", TITULO,
                                   "No encontré la orden de compra confirmada %s." % orden_compra.upper())
        proveedor = orden.partner_id.commercial_partner_id
        repetidas = self._buscar_facturas(numero).filtered(lambda f: f.commercial_partner_id == proveedor)
        if repetidas:
            return self._resultado(False, "error", TITULO, "El número %s ya figura en una factura de %s." % (
                numero, proveedor.display_name), res=repetidas[:1])
        pendientes = self._por_facturar(orden)
        if not pendientes:
            return self._resultado(
                False, "error", TITULO,
                "La orden %s no tiene nada recibido pendiente de facturar. Revisar si ya existe una factura." % (
                    orden.name), res=orden)

        valores = orden._prepare_invoice()
        valores["ref"] = numero
        if fecha:
            valores["invoice_date"] = fecha
        if total:
            valores["migal_total_comprobante"] = total
        valores["invoice_line_ids"] = [
            Command.create(dict(linea._prepare_account_move_line(), quantity=cantidad))
            for linea, cantidad in pendientes]
        factura = self.env["account.move"].create(valores)
        if ("l10n_latam_document_number" in factura._fields and factura.l10n_latam_use_documents
                and factura.l10n_latam_document_type_id):
            factura.l10n_latam_document_number = numero

        revision = self._revisar(factura)
        avisos = ["Cantidades y precios provienen de la orden y la recepción: contrastarlos con el comprobante "
                  "antes de publicar.",
                  "La factura queda en borrador; FCO la revisa y la publica."]
        if not fecha:
            avisos.append("Falta la fecha de emisión del comprobante.")
        if not total:
            avisos.append("Falta el total del comprobante: anotarlo en la factura para compararlo.")
        mensaje = "%s de %s por %s, desde la orden %s." % (
            numero, proveedor.display_name, _importe(factura.currency_id, factura.amount_total), orden.name)
        if revision.get("difiere_total"):
            mensaje += " No coincide con el total del comprobante, %s." % _importe(factura.currency_id, total)
        filas =[[linea.product_id.display_name, _cantidad(cantidad), _importe(orden.currency_id, linea.price_unit)]
                 for linea, cantidad in pendientes]
        observados = [c["control"] for c in revision["controles"] if not c["ok"]]
        return self._resultado(
            True, "alerta" if observados else "ok", TITULO, mensaje,
            res=factura, controles=revision["controles"], reglas=["RN-013"], avisos=avisos,
            datos={"factura": numero, "orden_compra": orden.name, "total": round(factura.amount_total, 2),
                   "tabla": {"columnas": ["Producto", "Cantidad", "Precio orden"], "filas": filas}})
