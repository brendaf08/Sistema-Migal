"""Control adicional del cruce: la factura registrada frente al total de su comprobante (RN-013).

Los comprobantes llegan principalmente en PDF. El total que figura en ellos se anota en la factura y
permite detectar diferencias sin leer el archivo.
"""
from odoo import fields, models
from odoo.tools.float_utils import float_compare

from .cruce import _importe
from .cruce_xml import TOLERANCIA_TOTAL


class AccountMove(models.Model):
    _inherit = "account.move"

    migal_total_comprobante = fields.Monetary(
        "Total del comprobante", currency_field="currency_id", copy=False, tracking=True,
        help="Importe total, con impuestos, que figura en el comprobante del proveedor. "
             "La revisión de la factura avisa si no coincide.")


class AgentePagosTotal(models.AbstractModel):
    _inherit = "migal.agente.pagos"

    def _revisar(self, factura):
        revision = super()._revisar(factura)
        indicado = factura.migal_total_comprobante
        if not indicado:
            return revision
        moneda = factura.currency_id
        difiere = float_compare(
            abs(factura.amount_total - indicado), TOLERANCIA_TOTAL, precision_digits=2) > 0
        if difiere:
            detalle = "El comprobante indica %s y la factura registrada suma %s." % (
                _importe(moneda, indicado), _importe(moneda, factura.amount_total))
            revision["diferencias"].append(detalle)
            revision["escalar"] = True
        else:
            detalle = "Coincide con el comprobante: %s." % _importe(moneda, indicado)
        revision["controles"].append(self._control("Total del comprobante", not difiere, detalle))
        revision["difiere_total"] = difiere
        return revision
