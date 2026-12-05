"""Control adicional del cruce: la factura registrada frente a su factura electrónica.

Cuando el total coincide con el de la orden de compra, la importación de Odoo sustituye las líneas del
comprobante por las de la orden. Sin este control, esas diferencias de cantidad o precio no se detectan.
"""
from odoo import models
from odoo.tools.float_utils import float_compare

from .cruce import TOLERANCIA_PRECIO, _cantidad, _importe
from .factura_electronica import leer_factura_electronica

# Diferencia máxima del total atribuible a redondeo de impuestos.
TOLERANCIA_TOTAL = 0.05


def _por_precio(lineas):
    """[(precio unitario neto, cantidad)] a partir de líneas (cantidad, importe neto)."""
    grupos = {}
    for cantidad, importe in lineas:
        if cantidad:
            precio = round(importe / cantidad, 2)
            grupos[precio] = grupos.get(precio, 0.0) + cantidad
    return sorted(grupos.items())


class AgentePagosCruceXml(models.AbstractModel):
    _inherit = "migal.agente.pagos"

    def _factura_electronica(self, factura):
        """Datos del XML importado o adjuntado a la factura, o None si no tiene."""
        adjuntos = self.env["ir.attachment"].search(
            [("res_model", "=", "account.move"), ("res_id", "=", factura.id), ("name", "=ilike", "%.xml")],
            order="id desc")
        for adjunto in factura.ubl_cii_xml_id | adjuntos:
            datos = leer_factura_electronica(adjunto.raw)
            if datos:
                return datos
        return None

    def _diferencias_con_xml(self, factura, datos):
        moneda = factura.currency_id
        if datos["moneda"] and datos["moneda"] != moneda.name:
            return ["El XML está en %s y la factura registrada, en %s." % (datos["moneda"], moneda.name)]

        diferencias = []
        total = datos["total"]
        if total is not None and float_compare(
                abs(total - factura.amount_total), TOLERANCIA_TOTAL, precision_digits=2) > 0:
            diferencias.append("Total del XML %s; registrado %s." % (
                _importe(moneda, total), _importe(moneda, factura.amount_total)))
        if datos["cargos_generales"]:
            return diferencias

        lineas = factura.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        del_xml = _por_precio(datos["lineas"])
        registradas = _por_precio([(l.quantity, l.price_subtotal) for l in lineas])
        iguales = len(del_xml) == len(registradas) and all(
            float_compare(abs(p1 - p2), TOLERANCIA_PRECIO, precision_digits=4) <= 0
            and float_compare(c1, c2, precision_digits=3) == 0
            for (p1, c1), (p2, c2) in zip(del_xml, registradas))
        if del_xml and not iguales:
            def texto(grupos):
                return ", ".join("%s x %s" % (_cantidad(c), _importe(moneda, p)) for p, c in grupos) or "nada"
            diferencias.append("El XML factura %s; la factura registrada, %s." % (
                texto(del_xml), texto(registradas)))
        return diferencias

    def _revisar(self, factura):
        revision = super()._revisar(factura)
        datos = self._factura_electronica(factura)
        if not datos:
            return revision
        diferencias = self._diferencias_con_xml(factura, datos)
        if datos["cargos_generales"]:
            coincide = "El total coincide; con descuentos o cargos generales solo se compara el total."
        else:
            coincide = "Cantidades, precios y total coinciden con el XML."
        revision["controles"].append(
            self._control("Factura electrónica", not diferencias, " ".join(diferencias) or coincide))
        revision["diferencias"] += diferencias
        revision["difiere_xml"] = bool(diferencias)
        revision["escalar"] = revision["escalar"] or bool(diferencias)
        return revision
