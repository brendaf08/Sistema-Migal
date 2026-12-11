"""Reutiliza el catálogo nativo, conservando precios, impuestos y cantidades."""
from collections import Counter
from odoo import models
from odoo.exceptions import UserError
from odoo.fields import Domain


def _habituales(order, states):
    order.ensure_one()
    order.check_access('write')
    if order.state not in ('draft', 'sent'):
        raise UserError('Agrega productos desde una cotización o compra en borrador.')
    anteriores = order.env[order._name].search([
        ('company_id', '=', order.company_id.id), ('create_uid', '=', order.env.uid),
        ('state', 'in', states)], order='date_order desc, id desc', limit=40)
    frecuencias = Counter(l.product_id.id for l in anteriores.order_line if l.product_id and not l.display_type)
    ids = [id for id, count in frecuencias.most_common(20)]
    if not ids:
        raise UserError('Todavía no tienes un historial suficiente. Usa Catálogo para buscar los productos y continúa esta misma operación.')
    action = order.action_add_from_catalog()
    action['domain'] = list(Domain.AND([action.get('domain', []), [('id', 'in', ids)]]))
    return action


class Venta(models.Model):
    _inherit = 'sale.order'

    def action_migal_productos_habituales(self):
        return _habituales(self, ['sale'])

    def action_migal_guardar_borrador(self):
        self.ensure_one()
        self.check_access('write')
        if self.state not in ('draft', 'sent'):
            raise UserError('Esta venta ya salió de la etapa de cotización. Consulta su estado actual.')
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Cotización guardada', 'message': 'Puedes continuar desde Mi trabajo → Continuar una venta.',
            'type': 'success', 'sticky': False}}


class Compra(models.Model):
    _inherit = 'purchase.order'

    def action_migal_productos_habituales(self):
        return _habituales(self, ['purchase', 'done'])

    def action_migal_guardar_borrador(self):
        self.ensure_one()
        self.check_access('write')
        if self.state not in ('draft', 'sent'):
            raise UserError('Esta compra ya salió de la etapa de propuesta. Consulta su estado actual.')
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Compra guardada', 'message': 'Puedes continuar desde Mi trabajo → Continuar una compra.',
            'type': 'success', 'sticky': False}}
