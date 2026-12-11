"""Preparar diferencias desde instrucciones; aplicar es una acción humana e idempotente."""
import math

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from .comercial import autorizar, abrir, huella, validar_borrador


class Cambios(models.Model):
    _check_company_auto = True
    _name = 'migal.venta.cambios'
    _description = 'Propuesta de cambios de una cotización'
    _order = 'id desc'
    name = fields.Char(required=True)
    order_id = fields.Many2one('sale.order', required=True, ondelete='cascade', check_company=True)
    company_id = fields.Many2one(related='order_id.company_id', store=True)
    currency_id = fields.Many2one(related='order_id.currency_id')
    user_id = fields.Many2one('res.users', required=True, default=lambda s: s.env.user)
    snapshot = fields.Char(required=True, readonly=True)
    state = fields.Selection([('draft', 'Por revisar'), ('aplicado', 'Aplicado')], default='draft', readonly=True)
    linea_ids = fields.One2many('migal.venta.cambio.linea', 'propuesta_id', readonly=True)
    importe_anterior = fields.Monetary(readonly=True)
    importe_propuesto = fields.Monetary(readonly=True, string='Total previsto')

    @api.model_create_multi
    def create(self, vals_list):
        autorizar(self.env)
        for vals in vals_list:
            if vals.get('state', 'draft') != 'draft':
                raise AccessError('Solo se crean propuestas por revisar.')
            order = self.env['sale.order'].browse(vals['order_id']).exists()
            validar_borrador(order)
            vals.update(user_id=self.env.uid, snapshot=huella(order), importe_anterior=order.amount_total)
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError('La propuesta conserva sus diferencias originales. Prepara una nueva si cambió la solicitud.')

    def action_aplicar(self):
        self.ensure_one()
        autorizar(self.env)
        self.check_access('write')
        self.env.cr.execute('SELECT id FROM migal_venta_cambios WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset(['state'])
        if self.state == 'aplicado':
            return {'type': 'ir.actions.act_window_close'}
        order = self.order_id
        self.env.cr.execute('SELECT id FROM sale_order WHERE id=%s FOR UPDATE', [order.id])
        order.invalidate_recordset()
        order.order_line.invalidate_recordset()
        validar_borrador(order)
        if huella(order) != self.snapshot:
            raise UserError('La cotización cambió desde la propuesta. Prepara otra antes de aplicar diferencias.')
        with self.env.cr.savepoint():
            for cambio in self.linea_ids:
                cambio._aplicar(order)
            if order.currency_id.compare_amounts(order.amount_total, self.importe_propuesto):
                raise UserError('La tarifa o los impuestos cambiaron. Prepara una nueva propuesta con los datos actuales.')
            super().write({'state': 'aplicado'})
            order.message_post(body='Cambios revisados y aplicados desde la propuesta %s por %s.' % (self.id, self.env.user.name))
        return {'type': 'ir.actions.act_window_close'}


class Linea(models.Model):
    _name = 'migal.venta.cambio.linea'
    _description = 'Diferencia propuesta de una cotización'
    propuesta_id = fields.Many2one('migal.venta.cambios', required=True, ondelete='cascade')
    order_line_id = fields.Many2one('sale.order.line', ondelete='set null')
    accion = fields.Selection([('cantidad', 'Cambiar cantidad'), ('agregar', 'Agregar'),
                               ('quitar', 'Quitar'), ('sustituir', 'Sustituir')], required=True)
    product_id = fields.Many2one('product.product', required=True)
    cantidad = fields.Float(required=True)
    antes = fields.Char(readonly=True)
    despues = fields.Char(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        autorizar(self.env)
        for vals in vals_list:
            propuesta = self.env['migal.venta.cambios'].browse(vals['propuesta_id'])
            propuesta.check_access('write')
            if propuesta.state != 'draft':
                raise AccessError('No se agregan diferencias a una propuesta aplicada.')
            line = self.env['sale.order.line'].browse(vals.get('order_line_id')).exists()
            if vals.get('accion') != 'agregar' and (not line or line.order_id != propuesta.order_id):
                raise ValidationError('La línea debe pertenecer a la cotización propuesta.')
            if vals.get('accion') != 'quitar':
                self._cantidad(vals.get('cantidad'))
        return super().create(vals_list)

    @staticmethod
    def _cantidad(valor):
        if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor) or valor <= 0:
            raise ValidationError('Las cantidades deben ser números positivos y finitos.')
        return float(valor)

    def _aplicar(self, order):
        self.ensure_one()
        line = self.order_line_id
        if self.accion != 'agregar' and (not line or line.order_id != order or line.display_type):
            raise UserError('La línea original ya no está disponible en esta cotización.')
        if self.accion == 'quitar':
            line.unlink()
        elif self.accion == 'cantidad':
            line.write({'product_uom_qty': self._cantidad(self.cantidad), 'price_unit': line.price_unit, 'discount': line.discount})
        else:
            self.product_id.check_access('read')
            if not self.product_id.active or not self.product_id.sale_ok:
                raise UserError('El producto propuesto ya no está disponible para venta.')
            vals = {'order_id': order.id, 'product_id': self.product_id.id,
                    'product_uom_qty': self._cantidad(self.cantidad)}
            if self.accion == 'sustituir':
                vals['sequence'] = line.sequence
                line.unlink()
            self.env['sale.order.line'].create(vals)
