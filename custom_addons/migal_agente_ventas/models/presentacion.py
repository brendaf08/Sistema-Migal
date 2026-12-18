"""Presentación comercial: cada dato una vez y detalles bajo demanda."""
import re
from markupsafe import Markup
from odoo import fields, models
from odoo.tools import format_date


class ResultadosVentas(models.AbstractModel):
    _inherit = 'migal.agente.ventas'

    def _resultado(self, *args, **kwargs):
        return dict(super()._resultado(*args, **kwargs), _migal_presentacion='ventas')


class PresentacionComercial(models.AbstractModel):
    _inherit = 'migal.agente'

    def _responder(self, texto, canal, modo, session_id, traza, resultados, *, texto_llm='', aviso_llm=None, previo=None):
        if resultados and all(r.get('_migal_presentacion') in ('ventas', 'marketing') for r in resultados):
            texto_llm = ''
        return super()._responder(texto, canal, modo, session_id, traza, resultados,
            texto_llm=texto_llm, aviso_llm=aviso_llm, previo=previo)

    def _migal_fecha_breve(self, valor):
        if isinstance(valor, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', valor):
            fecha = fields.Date.to_date(valor)
            formato = 'd MMM' if fecha.year == fields.Date.context_today(self.env.user).year else 'd MMM y'
            return format_date(self.env, fecha, date_format=formato)
        return str(valor) if valor is not None and valor is not False and valor != '' else '—'

    def _migal_tabla_compacta(self, columnas, filas):
        if not filas:
            return Markup('')
        cabecera = Markup('').join(Markup('<th style="padding:5px 8px;white-space:nowrap">%s</th>') % c for c in columnas)
        def tabla(contenido):
            return Markup('<table class="table table-sm mb-1" style="width:100%%"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>') % (cabecera, Markup('').join(contenido))
        html = tabla(filas[:5])
        if len(filas) > 5:
            html += Markup('<details><summary style="cursor:pointer">Ver %s más</summary>%s</details>') % (len(filas) - 5, tabla(filas[5:]))
        return html

    def _migal_enlace_comercial(self, modelo, oid, texto):
        if modelo in ('sale.order', 'res.partner', 'migal.venta.seguimiento', 'migal.venta.cambios', 'migal.marketing.propuesta') and isinstance(oid, int) and not isinstance(oid, bool) and oid > 0:
            return Markup('<a href="/odoo/%s/%s" style="white-space:nowrap">%s</a>') % (modelo, oid, texto)
        return Markup('%s') % texto

    def _migal_widget_comercial(self, widget, res):
        tabla = (res.get('datos') or {}).get('tabla') or {}
        filas = tabla.get('filas') or []
        if not filas or res.get('controles'):
            return widget
        if res.get('res_model') in ('migal.venta.seguimiento', 'migal.venta.cambios', 'migal.marketing.propuesta'):
            widget['pasos'] = []
            widget['final'] = 'Propuesta preparada. Revisa el contenido en Odoo.'
            return widget
        columnas = tabla.get('columnas') or []
        widget['pasos'] = [{'titulo': str(fila[0]), 'detalle': ' · '.join('%s: %s' % (columnas[i], self._migal_fecha_breve(fila[i]))
            for i in range(1, min(3, len(fila), len(columnas)))), 'tipo': 'info'} for fila in filas[:3]]
        return widget

    def render_resultado(self, res, **kwargs):
        datos = res.get('datos') or {}
        if res.get('_migal_presentacion') == 'ventas' and datos.get('tipo') == 'revision_cotizacion_comercial':
            html = Markup('<p><strong>%s</strong></p>') % res.get('titulo', 'Revisión comercial')
            for paso in datos.get('resumen_revision') or []:
                html += Markup('<p><strong>%s · %s</strong><br/>%s</p>') % (
                    'Correcto' if paso['tipo'] == 'ok' else 'Revisar', paso['titulo'], paso['detalle'])
            html += Markup('<p><small>%s</small></p>') % res.get('mensaje', '')
            return html
        if res.get('_migal_presentacion') not in ('ventas', 'marketing') or datos.get('tipo') == 'vencimientos_ventas':
            return super().render_resultado(res, **kwargs)
        tabla = datos.get('tabla') or {}
        columnas, originales = list(tabla.get('columnas') or []), tabla.get('filas') or []
        html = Markup('<p><strong>%s</strong></p>') % res.get('titulo', 'Resultado comercial')
        propuesta = res.get('res_model') in ('migal.venta.seguimiento', 'migal.venta.cambios', 'migal.marketing.propuesta')
        mensaje = datos.get('mensaje')
        if propuesta and mensaje:
            destino = next((f[1] for f in originales if len(f) > 1 and f[0] == 'Destinatario'), datos.get('destinatario'))
            if destino:
                html += Markup('<p>Para %s</p>') % destino
            html += Markup('<blockquote style="margin:8px 0;padding:4px 10px;border-left:2px solid #00339f">%s</blockquote>') % mensaje
            columnas, originales = [], []
        elif res.get('mensaje'):
            html += Markup('<p>%s</p>') % res['mensaje']
        for c in res.get('controles') or []:
            html += Markup('<p><strong>%s:</strong> %s%s</p>') % (c['control'], 'Correcto' if c['ok'] else 'Revisar', ' · ' + c['detalle'] if not c['ok'] and c.get('detalle') else '')
        filas = []
        agenda = columnas == ['Cotización', 'Cliente', 'Maestro', 'Motivo', 'Responsable', 'Próxima actividad']
        contexto = columnas == ['Documento', 'Cliente responsable', 'Maestro referido', 'Entrega', 'Estado', 'Próxima actividad']
        aporte = columnas == ['Maestro', 'Clientes únicos', 'Nuevos en periodo', 'Operaciones', 'Importe comercial', 'Moneda']
        responsables = {str(f[4]) for f in originales} if agenda else set()
        motivos = {'Recepción registrada: revisar cobertura del faltante': 'Revisar stock recibido',
            'Actividad vencida o programada para hoy': 'Atender actividad pendiente',
            'Revisar vigencia y condiciones': 'Revisar vigencia', 'Sin próxima actividad registrada': 'Programar seguimiento'}
        for i, fila in enumerate(originales):
            celdas = [Markup('%s') % self._migal_fecha_breve(v) for v in fila]
            ids = datos.get('cotizaciones_ids') or []
            if (agenda or contexto) and i < len(ids):
                celdas[0] = self._migal_enlace_comercial('sale.order', ids[i], fila[0])
            if agenda:
                documento = celdas[0] + Markup('<br/><small>%s</small>') % fila[1]
                actividad = celdas[5] if fila[5] else Markup('—')
                if len(responsables) > 1:
                    actividad += Markup('<br/><small>%s</small>') % fila[4]
                celdas = [documento, Markup('%s') % motivos.get(fila[3], fila[3]), actividad]
            elif contexto:
                cliente = celdas[1]
                if fila[3] and fila[3] != fila[1]:
                    cliente += Markup('<br/><small>Entrega: %s</small>') % fila[3]
                celdas = [celdas[0] + Markup('<br/><small>%s</small>') % fila[4], cliente, celdas[2], celdas[5]]
            elif aporte:
                maestros = datos.get('maestros') or []
                if i < len(maestros):
                    celdas[0] = self._migal_enlace_comercial('res.partner', maestros[i]['maestro_id'], fila[0])
                importe = ('S/ {:,.2f}'.format(fila[4]) if fila[5] == 'PEN' else '{:,.2f} {}'.format(fila[4], fila[5]))
                celdas = [celdas[0], Markup('%s · %s nuevos') % (fila[1], fila[2]), celdas[3], Markup('%s') % importe]
            elif datos.get('perdidas') and i < len(datos['perdidas']):
                caso = datos['perdidas'][i]
                if caso.get('cotizacion_id'):
                    celdas[0] = self._migal_enlace_comercial('sale.order', caso['cotizacion_id'], fila[0])
            filas.append(Markup('<tr>%s</tr>') % Markup('').join(Markup('<td style="padding:4px 8px;vertical-align:top">%s</td>') % c for c in celdas))
        if agenda:
            columnas = ['Cotización / cliente', 'Pendiente', 'Próxima actividad']
        elif contexto:
            columnas = ['Documento', 'Cliente', 'Maestro', 'Próxima actividad']
        elif aporte:
            columnas = ['Maestro', 'Clientes', 'Operaciones', 'Venta comercial']
        html += self._migal_tabla_compacta(columnas, filas)
        if agenda and len(responsables) == 1:
            html += Markup('<p><small>Responsable: %s</small></p>') % next(iter(responsables))
        if propuesta:
            html += Markup('<p>%s</p>') % self._migal_enlace_comercial(res['res_model'], res.get('res_id'), 'Revisar propuesta')
        for aviso in dict.fromkeys(res.get('avisos') or []):
            html += Markup('<p><small>%s</small></p>') % aviso
        return html
