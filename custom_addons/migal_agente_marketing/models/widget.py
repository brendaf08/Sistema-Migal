from odoo import api, models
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

    @api.model
    def widget_ejecutar(self, accion, res_model=False, res_id=False, params=None):
        # El núcleo evalúa el modelo abstracto como un recordset vacío y omite
        # el despacho. Atendemos solo nuestro prefijo, conservando la validación
        # de contratos, roles y bitácora de ejecutar_desde_boton.
        codigo, separador, propia = (accion or '').partition('.')
        if codigo == 'marketing' and separador:
            if res_model in ('res.partner',) and isinstance(res_id, int) and not isinstance(res_id, bool) and res_id > 0:
                record = self.env[res_model].browse(res_id).exists()
                if record:
                    record.check_access('read')
                    resultado = self.env['migal.agente.marketing']._widget_ejecutar(propia, record, params or {})
                    if resultado is not None:
                        return resultado
            mensaje = 'Esta opción ya no corresponde al documento actual. Vuelve a abrir el agente desde la ficha guardada.'
            return {'ok': False, 'pasos': [{'titulo': 'Actualizar contexto', 'detalle': mensaje, 'tipo': 'aviso'}], 'final': mensaje}
        return super().widget_ejecutar(accion, res_model, res_id, params)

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
