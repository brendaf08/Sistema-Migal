from markupsafe import Markup, escape
from odoo import api, models
from odoo.exceptions import AccessError, UserError
from .comercial import abrir, autorizar


class AccionesVentas(models.AbstractModel):
    _inherit = 'migal.agente.ventas'

    def _acciones_widget(self, record):
        if not self.env.user.has_group('sales_team.group_sale_salesman'):
            return []
        if record._name == 'sale.order':
            if record.current_revision_id:
                return []
            if record.state in ('draft', 'sent', 'cancel'):
                acciones = [{'id': 'contexto', 'label': 'Maestro y motivo de seguimiento', 'icon': 'fa-address-book-o',
                    'descripcion': 'Registrar la referencia de esta operación o el motivo del no cierre', 'abrir': True}]
                if record.state in ('draft', 'sent') and record.order_line.product_id:
                    acciones.append({'id': 'revisar_cotizacion_comercial', 'label': 'Revisar esta cotización', 'icon': 'fa-check-square-o',
                                     'descripcion': 'Vigencia, líneas y consultas a Suministro y Cobranzas'})
                if not record.migal_seguimiento_cerrado and record.partner_id:
                    acciones.append({'id': 'preparar_recuperacion_cotizacion', 'label': 'Preparar seguimiento individual', 'icon': 'fa-comment-o',
                                     'descripcion': 'Borrador para revisar; no envía mensajes'})
                return acciones
        if record._name == 'res.partner':
            acciones = [{'id': 'consultar_contexto_comercial', 'label': 'Contexto comercial', 'icon': 'fa-folder-open-o',
                     'descripcion': 'Operaciones, maestros relacionados y próximas actividades'}]
            if record.migal_marcador_contacto != 'maestro':
                acciones.append({'id': 'cotizaciones_por_vencer', 'label': 'Cotizaciones por vencer',
                    'icon': 'fa-calendar', 'descripcion': 'Vencimientos del cliente y acceso al documento'})
            return acciones
        return []

    def _argumentos_widget(self, accion, record, params):
        if record._name == 'sale.order' and accion in ('revisar_cotizacion_comercial', 'preparar_recuperacion_cotizacion'):
            return {'cotizacion': record.name}
        if record._name == 'res.partner' and accion == 'cotizaciones_por_vencer':
            return {'cliente': str(record.id)}
        if record._name == 'res.partner' and accion == 'consultar_contexto_comercial':
            return {'persona': str(record.id)}
        return super()._argumentos_widget(accion, record, params)

    def _widget_desde_resultado(self, res):
        widget = super()._widget_desde_resultado(res)
        table = (res.get('datos') or {}).get('tabla') or {}
        es_vencimiento = (res.get('datos') or {}).get('tipo') == 'vencimientos_ventas'
        for fila in ([] if es_vencimiento else table.get('filas', [])[:5]):
            widget['pasos'].insert(-1, {'titulo': str(fila[0]), 'detalle': ' · '.join(map(str, fila[1:])), 'tipo': 'info'})
        if res.get('ok') and res.get('res_model') in ('migal.venta.seguimiento', 'migal.venta.cambios'):
            widget['documento'] = {'accion': 'ventas.abrir_propuesta', 'label': 'Revisar propuesta', 'icon': 'fa-external-link',
                                    'params': {'modelo': res['res_model'], 'id': res['res_id']}}
        if res.get('ok') and es_vencimiento and (res.get('datos') or {}).get('total'):
            widget['pasos'] = [{'titulo': r['referencia'], 'detalle': '%s · %s' % (r['cliente'], r['situacion']), 'tipo': 'info'}
                for r in res['datos']['cotizaciones_detalle'][:3]]
            if res['datos']['total'] > 3:
                widget['final'] += ' Abre la lista para ver todas.'
            widget['documento'] = {'accion': 'ventas.abrir_vencimientos', 'label': 'Abrir cotización' if res['datos']['total'] == 1 else 'Ver cotizaciones',
                'icon': 'fa-external-link', 'params': {'dias': res['datos']['dias'], 'consulta': res['datos'].get('consulta', 'por_vencer')}}
        return widget if es_vencimiento else self.env['migal.agente']._migal_widget_comercial(widget, res)


class PuenteVentas(models.AbstractModel):
    _inherit = 'migal.agente'

    @api.model
    def widget_ejecutar(self, accion, res_model=False, res_id=False, params=None):
        # El núcleo evalúa el modelo abstracto como un recordset vacío y omite
        # el despacho. Atendemos solo nuestro prefijo, conservando la validación
        # de contratos, roles y bitácora de ejecutar_desde_boton.
        codigo, separador, propia = (accion or '').partition('.')
        if codigo == 'ventas' and separador:
            if res_model in ('sale.order', 'res.partner') and isinstance(res_id, int) and not isinstance(res_id, bool) and res_id > 0:
                record = self.env[res_model].browse(res_id).exists()
                if record:
                    record.check_access('read')
                    resultado = self.env['migal.agente.ventas']._widget_ejecutar(propia, record, params or {})
                    if resultado is not None:
                        return resultado
            mensaje = 'Esta opción ya no corresponde al documento actual. Vuelve a abrir el agente desde la ficha guardada.'
            return {'ok': False, 'pasos': [{'titulo': 'Actualizar contexto', 'detalle': mensaje, 'tipo': 'aviso'}], 'final': mensaje}
        return super().widget_ejecutar(accion, res_model, res_id, params)

    def _widget_abrir(self, accion, record, params=None):
        if accion == 'ventas.contexto' and record._name == 'sale.order':
            return record.action_migal_contexto_comercial()
        if accion == 'ventas.abrir_propuesta':
            autorizar(self.env)
            params = params or {}
            if params.get('modelo') not in ('migal.venta.seguimiento', 'migal.venta.cambios') or not isinstance(params.get('id'), int):
                raise UserError('Propuesta no válida.')
            propuesta = self.env[params['modelo']].browse(params['id']).exists()
            propuesta.check_access('read')
            if not propuesta or propuesta.company_id != self.env.company:
                raise AccessError('No hay una propuesta accesible en esta compañía.')
            if record._name == 'sale.order' and propuesta.order_id != record:
                raise AccessError('La propuesta no corresponde a esta cotización.')
            if record._name == 'res.partner' and record not in (propuesta.order_id.partner_id | propuesta.order_id.migal_maestro_id):
                raise AccessError('La propuesta no corresponde a este contacto.')
            return abrir(propuesta, 'Revisar propuesta comercial')
        return super()._widget_abrir(accion, record, params=params)

    def render_resultado(self, res, **kwargs):
        html = super().render_resultado(res, **kwargs)
        if res.get('ok') and res.get('res_model') in ('migal.venta.seguimiento', 'migal.venta.cambios', 'migal.marketing.propuesta') and isinstance(res.get('res_id'), int):
            html += Markup('<p><a href="/odoo/%s/%s">Revisar propuesta en Odoo</a></p>') % (
                escape(res['res_model']), res['res_id'])
        return html
