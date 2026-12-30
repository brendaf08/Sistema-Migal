from odoo import api, fields, models


class Venta(models.Model):
    _inherit = 'sale.order'

    migal_direccion_entrega = fields.Char(
        string='Dirección de entrega',
        help='Dirección o referencia física de esta venta. No cambia el domicilio del cliente ni la dirección fiscal o logística registrada en Odoo.',
    )
    migal_entrega_habilitada = fields.Boolean(
        string='Agregar dirección', compute='_compute_migal_entrega_habilitada',
        store=True, readonly=False, copy=False,
        help='Activa esta opción para indicar una dirección de entrega particular.',
    )

    @api.depends('migal_direccion_entrega')
    def _compute_migal_entrega_habilitada(self):
        for order in self:
            order.migal_entrega_habilitada = bool(order.migal_direccion_entrega)

    @api.onchange('migal_entrega_habilitada')
    def _onchange_migal_entrega_habilitada(self):
        # Desactivar explícitamente la entrega elimina solo la referencia de
        # esta venta; el cambio se guarda con el resto del formulario.
        if not self.migal_entrega_habilitada:
            self.migal_direccion_entrega = False

    # El estado nativo sigue siendo el que usan Odoo, las integraciones y
    # las cotizaciones históricas. Solo se agrupan las etapas de presentación.
    migal_estado_operativo = fields.Selection(
        [('draft', 'Cotización'), ('sale', 'Orden de venta'), ('cancel', 'Cancelado')],
        string='Estado', compute='_compute_migal_estado_operativo', store=True,
    )

    @api.depends('state')
    def _compute_migal_estado_operativo(self):
        for order in self:
            order.migal_estado_operativo = 'draft' if order.state in ('draft', 'sent') else order.state

    migal_cotizacion_lista = fields.Boolean(compute='_compute_migal_cotizacion_lista')

    @api.depends('state', 'partner_id', 'order_line.product_id', 'order_line.product_uom_qty', 'order_line.display_type')
    def _compute_migal_cotizacion_lista(self):
        for order in self:
            order.migal_cotizacion_lista = bool(order.partner_id and any(
                line.product_id and not line.display_type and line.product_uom_qty > 0
                for line in order.order_line))


class Compra(models.Model):
    _inherit = 'purchase.order'

    migal_compra_lista = fields.Boolean(compute='_compute_migal_compra_lista')
    migal_recepcion_abierta = fields.Boolean(compute='_compute_migal_recepcion_abierta')

    @api.depends('partner_id', 'order_line.product_id', 'order_line.product_qty', 'order_line.display_type')
    def _compute_migal_compra_lista(self):
        for order in self:
            order.migal_compra_lista = bool(order.partner_id and any(
                line.product_id and not line.display_type and line.product_qty > 0
                for line in order.order_line))

    @api.depends('picking_ids.state')
    def _compute_migal_recepcion_abierta(self):
        for order in self:
            order.migal_recepcion_abierta = any(
                picking.state not in ('done', 'cancel') for picking in order.picking_ids)


class Despacho(models.Model):
    _inherit = 'stock.picking'

    migal_direccion_entrega = fields.Char(
        related='sale_id.migal_direccion_entrega',
        string='Dirección de entrega de la venta',
        readonly=True,
    )
