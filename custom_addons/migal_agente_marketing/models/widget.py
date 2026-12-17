from odoo import models
from odoo.exceptions import AccessError, UserError
from .propuesta import autorizar


class WidgetMarketing(models.AbstractModel):
    _inherit = 'migal.agente.marketing'

    def _acciones_widget(self, record):
        if record._name != 'res.partner' or record.migal_marcador_contacto != 'maestro' or not self.env.user.has_group('sales_team.group_sale_salesman'):
            return []
        actions = [{'id': 'aporte_maestros', 'label': 'Aporte de este maestro', 'icon': 'fa-users', 'descripcion': 'Clientes y compras con referencia registrada'},
            {'id': 'preparar_seguimiento_maestro', 'label': 'Preparar contacto individual', 'icon': 'fa-comment-o', 'descripcion': 'Borrador para revisar y programar'}]
        if self.env['migal.marketing.beneficio'].search_count([('company_id', '=', self.env.company.id), ('state', '=', 'active')]):
            actions.append({'id': 'proponer_beneficio_maestro', 'label': 'Evaluar beneficio definido', 'icon': 'fa-gift', 'descripcion': 'Comprobar criterios de Gerencia; no otorga beneficios'})
        if self.env.user.has_group('sales_team.group_sale_manager'):
            actions.append({'id': 'politicas', 'label': 'Definir beneficios para maestros', 'icon': 'fa-sliders', 'descripcion': 'Configuración exclusiva de Gerencia', 'abrir': True})
        return actions

    def _argumentos_widget(self, accion, record, params):
        if record._name == 'res.partner' and record.migal_marcador_contacto == 'maestro' and accion in ('aporte_maestros', 'preparar_seguimiento_maestro', 'proponer_beneficio_maestro'):
            return {'maestro': str(record.id)}
        return super()._argumentos_widget(accion, record, params)

    def _widget_desde_resultado(self, res):
        widget = super()._widget_desde_resultado(res)
        table = (res.get('datos') or {}).get('tabla') or {}
        for fila in table.get('filas', [])[:5]:
            widget['pasos'].insert(-1, {'titulo': str(fila[0]), 'detalle': ' · '.join(map(str, fila[1:])), 'tipo': 'info'})
        if res.get('ok') and res.get('res_model') == 'migal.marketing.propuesta':
            widget['documento'] = {'accion': 'marketing.abrir_propuesta', 'label': 'Revisar propuesta',
                'icon': 'fa-external-link', 'params': {'id': res['res_id']}}
        return self.env['migal.agente']._migal_widget_comercial(widget, res)


class AbrirMarketing(models.AbstractModel):
    _inherit = 'migal.agente'

    def _widget_abrir(self, accion, record, params=None):
        if accion == 'marketing.politicas':
            autorizar(self.env, gerente=True)
            return {'type': 'ir.actions.act_window', 'name': 'Beneficios definidos por Gerencia',
                'res_model': 'migal.marketing.beneficio', 'views': [(False, 'list'), (False, 'form')],
                'domain': [('company_id', '=', self.env.company.id)], 'target': 'current'}
        if accion == 'marketing.abrir_propuesta':
            autorizar(self.env)
            pid = (params or {}).get('id')
            if isinstance(pid, bool) or not isinstance(pid, int):
                raise UserError('Identifica una propuesta válida.')
            p = self.env['migal.marketing.propuesta'].browse(pid).exists()
            p.check_access('read')
            if not p or p.company_id != self.env.company or record._name != 'res.partner' or p.destinatario_id != record:
                raise AccessError('La propuesta no corresponde a este contacto y compañía.')
            return {'type': 'ir.actions.act_window', 'name': 'Revisar propuesta comercial',
                'res_model': p._name, 'res_id': p.id, 'views': [(False, 'form')], 'target': 'new'}
        return super()._widget_abrir(accion, record, params=params)


class PromocionesVentas(models.AbstractModel):
    _inherit = 'migal.agente.ventas'

    def _herramientas(self):
        return {
            **super()._herramientas(),
            'consultar_promociones_vigentes': {
                'description': 'Consulta las promociones dirigidas, vigentes y aprobadas para una cotización.',
                'input_schema': {
                    'type': 'object',
                    'properties': {'pedido_id': {'type': 'integer', 'minimum': 1}},
                    'required': ['pedido_id'],
                    'additionalProperties': False,
                },
                'roles': ['VEN', 'GER'],
                'escritura': 'Ninguna (solo bitácora).',
                'reglas': ['RN-022'],
                'metodo': 'consultar_promociones_vigentes',
            },
        }

    def _acciones_widget(self, record):
        acciones = super()._acciones_widget(record)
        if (record._name == 'sale.order' and record.state in ('draft', 'sent')
                and not record.current_revision_id and record.company_id == self.env.company
                and self.env.user.has_group('sales_team.group_sale_salesman')):
            return [*acciones, {
                'id': 'consultar_promociones_vigentes',
                'label': 'Promociones aprobadas',
                'icon': 'fa-tags',
                'descripcion': 'Promociones vigentes para el cliente o maestro de esta cotización',
            }]
        return acciones

    def _argumentos_widget(self, accion, record, params):
        if accion == 'consultar_promociones_vigentes' and record._name == 'sale.order':
            return {'pedido_id': record.id}
        return super()._argumentos_widget(accion, record, params)

    def consultar_promociones_vigentes(self, pedido_id):
        autorizar(self.env)
        pedido = self.env['sale.order'].browse(pedido_id).exists()
        if not pedido:
            raise UserError('No se encontró la cotización.')
        pedido.check_access('read')
        if pedido.company_id != self.env.company or pedido.state not in ('draft', 'sent') or pedido.current_revision_id:
            raise UserError('Abre la cotización vigente en la compañía correspondiente.')

        contactos = pedido.partner_id | pedido.partner_id.commercial_partner_id | pedido.migal_maestro_id
        promociones = self.env['migal.marketing.propuesta'].search([
            ('company_id', '=', pedido.company_id.id),
            ('destinatario_id', 'in', contactos.ids),
            ('tipo', '=', 'promocion'),
            ('state', 'in', ['approved', 'agendado', 'contactado']),
            ('approved_at', '!=', False),
            ('hasta', '>=', self._hoy()),
        ], order='hasta, id', limit=25)
        return self._resultado(
            True, 'ok' if promociones else 'sin_resultados', 'Promociones aprobadas',
            'Promociones vigentes para esta cotización.' if promociones
            else 'No hay promociones vigentes accesibles para esta cotización.',
            datos={'tabla': {
                'columnas': ['Promoción', 'Destinatario', 'Productos', 'Vigente hasta'],
                'filas': [[p.name, p.destinatario_id.display_name,
                           ', '.join(p.producto_ids.mapped('display_name')), str(p.hasta)] for p in promociones],
            }},
        )
