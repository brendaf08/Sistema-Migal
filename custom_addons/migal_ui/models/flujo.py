from odoo import api, fields, models


class Venta(models.Model):
    _inherit = 'sale.order'

    migal_cotizacion_lista = fields.Boolean(compute='_compute_migal_cotizacion_lista')

    @api.depends('state', 'partner_id', 'order_line.product_id', 'order_line.product_uom_qty', 'order_line.display_type')
    def _compute_migal_cotizacion_lista(self):
        for order in self:
            order.migal_cotizacion_lista = bool(order.partner_id and any(
                line.product_id and not line.display_type and line.product_uom_qty > 0
                for line in order.order_line))
