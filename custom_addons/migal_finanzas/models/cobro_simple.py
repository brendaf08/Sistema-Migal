"""Cobros y pagos con contexto visible y un medio habitual por operador."""
from odoo import api, fields, models


class Preferencias(models.Model):
    _inherit = 'res.users'
    migal_medio_habitual_id = fields.Many2one('migal.medio.pago', string='Medio habitual')

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['migal_medio_habitual_id']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['migal_medio_habitual_id']


def _habitual(model, salida=False):
    domain = [('company_id', '=', model.env.company.id)]
    if salida:
        domain.append(('salida_id', '!=', False))
    medios = model.env['migal.medio.pago'].search(domain)
    preferido = model.env.user.migal_medio_habitual_id
    return preferido if preferido in medios else medios[:1]


class Cobro(models.TransientModel):
    _inherit = 'migal.venta.cobro.wizard'
    medio_id = fields.Many2one(default=lambda s: _habitual(s))
    saldo_anterior = fields.Monetary(related='order_id.migal_saldo_cobro', string='Falta cobrar en esta orden')
    saldo_despues = fields.Monetary(compute='_compute_saldo_despues', string='Quedaría pendiente')
    referencia_necesaria = fields.Boolean(related='medio_id.referencia_obligatoria')
    recordar_medio = fields.Boolean('Usar este medio como habitual', default=True)

    @api.depends('amount', 'saldo_anterior')
    def _compute_saldo_despues(self):
        for w in self:
            w.saldo_despues = max(w.saldo_anterior - w.amount, 0)

    def action_registrar(self):
        super().action_registrar()
        if self.recordar_medio:
            self.env.user.write({'migal_medio_habitual_id': self.medio_id.id})
        return {'type': 'ir.actions.act_window', 'name': self.order_id.name, 'res_model': 'sale.order',
                'res_id': self.order_id.id, 'views': [(False, 'form')], 'target': 'current'}


class Pago(models.TransientModel):
    _inherit = 'migal.pago.proveedor.wizard'
    company_id = fields.Many2one(related='order_id.company_id')
    medio_id = fields.Many2one(default=lambda s: _habitual(s, salida=True))
    saldo_anterior = fields.Monetary(related='order_id.migal_saldo', string='Falta pagar en esta compra')
    saldo_despues = fields.Monetary(compute='_compute_saldo_despues', string='Quedaría pendiente')
    referencia_necesaria = fields.Boolean(related='medio_id.referencia_obligatoria')
    recordar_medio = fields.Boolean('Usar este medio como habitual', default=True)

    @api.depends('amount', 'saldo_anterior')
    def _compute_saldo_despues(self):
        for w in self:
            w.saldo_despues = max(w.saldo_anterior - w.amount, 0)

    def action_pagar(self):
        super().action_pagar()
        if self.recordar_medio:
            self.env.user.write({'migal_medio_habitual_id': self.medio_id.id})
        return {'type': 'ir.actions.act_window', 'name': self.order_id.name, 'res_model': 'purchase.order',
                'res_id': self.order_id.id, 'views': [(False, 'form')], 'target': 'current'}
