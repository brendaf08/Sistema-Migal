"""Consulta de vigencia con acceso al documento, sin ejecutar decisiones comerciales."""
import re
from datetime import timedelta

from markupsafe import Markup
from odoo import api, fields, models
from odoo.addons.migal_agente.agent.guardrails import normalize
from odoo.tools import format_date
from odoo.exceptions import AccessError, UserError
from .comercial import autorizar


class VencimientosVentas(models.AbstractModel):
    _inherit = 'migal.agente.ventas'

    def _herramientas(self):
        tools = super()._herramientas()
        spec = dict(tools['cotizaciones_por_vencer'])
        schema = dict(spec['input_schema'])
        schema['properties'] = {**schema['properties'],
            'cliente': {'type': 'string', 'minLength': 2, 'maxLength': 120,
                        'description': 'Nombre, documento o ID del cliente; opcional.'},
            'referencia': {'type': 'string', 'minLength': 3, 'maxLength': 60,
                           'description': 'Código exacto de cotización, por ejemplo S00798. Informa su estado incluso si ya venció, fue cancelada o confirmada.'}}
        spec.update(input_schema=schema, description='Lista cotizaciones por vencer, opcionalmente de un cliente, con códigos, fechas, días restantes y enlaces para abrirlas. Con referencia exacta consulta su estado actual aunque no esté por vencer. Nunca confirma ni cambia documentos.')
        tools['cotizaciones_por_vencer'] = spec
        tools['cotizaciones_vencidas'] = {**spec, 'description': 'Cotizaciones abiertas que YA vencieron: fecha de vigencia anterior a hoy. Excluye las que vencen hoy o en el futuro, las canceladas, las confirmadas y revisiones reemplazadas. Permite filtrar por cliente o referencia y abrir cada documento.',
            'metodo': 'cotizaciones_vencidas', 'input_schema': {**schema, 'properties': {k: v for k, v in schema['properties'].items() if k != 'dias'}}}
        return tools

    def _reconocer(self, texto):
        texto = re.sub(r'\bx vencer\b', 'por vencer', texto)
        vencidas = bool(re.search(r'\b(vencidas?|caducadas?|ya vencieron|ya vencio)\b', texto))
        patron = r'\b(por vencer|vencen pronto|por caducar|que cotizaciones vencen|cuando vence|cuando vencen|vencimiento de|vencimiento s\d)'
        es_cotizacion = re.search(r'\bcotizacion(?:es)?\b|\bs\d+(?:-\d+)?\b', texto)
        if not es_cotizacion and texto.strip(' ?.!') not in ('vencen pronto', 'por caducar'):
            return super()._reconocer(texto)
        if not vencidas and not re.search(patron, texto):
            return super()._reconocer(texto)
        args = {}
        dias = re.search(r'\b(?:proximos|en|dentro de)\s+(\d+)\s+dias?\b', texto)
        if dias and not vencidas:
            args['dias'] = int(dias.group(1))
        ref = re.search(r'\b(s\d+(?:-\d+)?)\b', texto, re.I)
        if ref:
            args['referencia'] = ref.group(1).upper()
        else:
            # Separar el nombre del plazo; no confundir «de los próximos 10 días» con un cliente.
            limpio = re.sub(r'\b(?:en los |en |los |dentro de los |dentro de )?proximos \d+ dias?\b|\b(?:en|dentro de) \d+ dias?\b', '', texto).strip(' ?.!')
            cliente = re.search(r'(?:cotizacion(?:es)?|vencimiento)(?:\s+(?:por\s+vencer|vencidas?|caducadas?))?\s+(?:del cliente|de|para)\s+(.+?)(?:\s+(?:por vencer|vencidas?|caducadas?))?$', limpio)
            if not cliente:
                cliente = re.search(r'(?:por vencer|por caducar|vencen pronto)\s+(?:del cliente|de|para)\s+(.+)$', limpio)
            if cliente:
                nombre = cliente.group(1).strip(' ?.!')
                if nombre and not re.match(r'(los? |las? )?proximos?\b', nombre):
                    args['cliente'] = nombre
        return 'cotizaciones_vencidas' if vencidas else 'cotizaciones_por_vencer', args

    def cotizaciones_por_vencer(self, dias=7, cliente=None, referencia=None):
        return self._consultar_vencimientos(dias, cliente, referencia)

    def cotizaciones_vencidas(self, cliente=None, referencia=None):
        return self._consultar_vencimientos(7, cliente, referencia, vencidas=True)

    def _consultar_vencimientos(self, dias, cliente, referencia, vencidas=False):
        autorizar(self.env)
        if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= 730:
            raise UserError('Indica un periodo entre 1 y 730 días.')
        for valor in (cliente, referencia):
            if valor is not None and (not isinstance(valor, str) or not valor.strip() or len(valor) > 120):
                raise UserError('Indica un nombre de cliente o código de cotización válido.')
        Orders = self.env['sale.order'].with_context(active_test=False)
        domain = [('company_id', '=', self.env.company.id)]
        avisos = []
        titulo = 'Cotizaciones vencidas' if vencidas else 'Cotizaciones por vencer'
        if vencidas:
            domain += [('active', '=', True), ('current_revision_id', '=', False), ('state', 'in', ['draft', 'sent']), ('validity_date', '<', self._hoy())]
        if cliente:
            personas = self._persona(cliente)
            if not personas:
                return self._resultado(True, 'sin_resultados', titulo,
                    'No encontré un cliente accesible con ese nombre o documento.',
                    datos={'tipo': 'vencimientos_ventas', 'cotizaciones': [], 'cotizaciones_detalle': [], 'total': 0})
            domain += [('partner_id', 'child_of', personas.commercial_partner_id.ids)]
            if len(personas.commercial_partner_id) > 1:
                avisos.append('Coinciden varios clientes. Comprueba el cliente de cada cotización o escribe un nombre más completo; no se eligió una cotización automáticamente.')
        if referencia:
            ref = referencia.strip().upper()
            if not re.fullmatch(r'S\d+(?:-\d+)?', ref):
                raise UserError('Indica el código exacto, por ejemplo S00798 o S00805-01.')
            ordenes = Orders.search(domain + [('name', '=', ref)], limit=1)
            if ordenes and ordenes.current_revision_id:
                anterior = ordenes.name
                vistos = set()
                while ordenes and ordenes.current_revision_id and ordenes.id not in vistos:
                    vistos.add(ordenes.id)
                    ordenes = Orders.search(domain + [('id', '=', ordenes.current_revision_id.id)], limit=1)
                avisos.append('%s fue reemplazada. Se muestra únicamente la revisión actual accesible.' % anterior)
        elif not vencidas:
            domain += [('active', '=', True), ('current_revision_id', '=', False), ('state', 'in', ['draft', 'sent']),
                ('validity_date', '>=', self._hoy()), ('validity_date', '<=', self._hoy() + timedelta(days=dias))]
            ordenes = Orders.search(domain, order='validity_date, id')
        else:
            ordenes = Orders.search(domain, order='validity_date desc, id')
        detalle = []
        for o in ordenes[:20]:
            restantes = (o.validity_date - self._hoy()).days if o.validity_date else None
            if o.state == 'sale':
                situacion, accion = 'Orden de venta confirmada', 'Consultar orden de venta'
            elif o.state == 'cancel':
                situacion, accion = 'Cancelada', 'Revisar cancelación'
            elif not o.active or o.current_revision_id:
                situacion, accion = 'Archivada o reemplazada', 'Consultar documento'
            elif restantes is None:
                situacion, accion = 'Sin fecha de vencimiento', 'Revisar vigencia'
            elif restantes < 0:
                situacion, accion = 'Vencida hace %s días' % -restantes, 'Actualizar condiciones'
            elif restantes == 0:
                situacion, accion = 'Vence hoy', 'Abrir cotización'
            else:
                situacion, accion = 'Vence en %s días' % restantes, 'Abrir cotización'
            detalle.append({'id': o.id, 'referencia': o.name, 'cliente': o.partner_id.display_name,
                'vence': str(o.validity_date) if o.validity_date else '', 'dias_restantes': restantes,
                'situacion': situacion, 'accion': accion, 'importe': o.amount_total, 'moneda': o.currency_id.name,
                'url': '/odoo/sale.order/%s' % o.id})
        if referencia:
            mensaje = 'Consulta el estado actual y abre el documento para continuar.' if detalle else 'No encontré una cotización accesible con ese código y cliente en la compañía activa.'
        elif vencidas:
            mensaje = '%s cotizaciones vencidas%s.' % (len(ordenes), ' para el cliente consultado' if cliente else '')
        else:
            mensaje = '%s cotizaciones vencen en los próximos %s días%s.' % (len(ordenes), dias, ' para el cliente consultado' if cliente else '')
        if len(ordenes) > 20:
            avisos.append('Se muestran las primeras 20 de %s. Acota por cliente o abre la lista desde su ficha.' % len(ordenes))
        datos = {'tipo': 'vencimientos_ventas', 'consulta': 'vencidas' if vencidas else 'por_vencer', 'dias': dias, 'cliente_consultado': cliente or '',
            'cotizaciones': [r['referencia'] for r in detalle], 'cotizaciones_detalle': detalle, 'total': len(ordenes),
            'tabla': {'columnas': ['Cotización', 'Cliente', 'Vence', 'Situación', 'Total'], 'filas': [
                [r['referencia'], r['cliente'], r['vence'] or 'Sin fecha', r['situacion'], '%.2f %s' % (r['importe'], r['moneda'])] for r in detalle]}}
        return self._resultado(True, 'ok' if detalle else 'sin_resultados',
            'Vigencia de la cotización' if referencia else titulo, mensaje,
            datos=datos, avisos=avisos, res=ordenes if len(ordenes) == 1 else None)


class AccesosVencimientos(models.AbstractModel):
    _inherit = 'migal.agente'

    @api.model
    def procesar_mensaje(self, texto, **kwargs):
        # Las consultas explícitas de vigencia tienen significado determinista.
        # Mantener el flujo del núcleo (guardarraíles, permisos y bitácora) sin
        # delegar al LLM la elección entre «ya venció» y «va a vencer».
        reconocido = self.env['migal.agente.ventas']._reconocer(normalize(texto))
        if reconocido and reconocido[0] in ('cotizaciones_por_vencer', 'cotizaciones_vencidas'):
            return super(AccesosVencimientos, self.with_context(migal_vigencia_por_reglas=True)).procesar_mensaje(texto, **kwargs)
        return super().procesar_mensaje(texto, **kwargs)

    @api.model
    def _llm_config(self):
        cfg = super()._llm_config()
        if self.env.context.get('migal_vigencia_por_reglas'):
            cfg = dict(cfg, activo=False)
        return cfg

    def _responder(self, texto, canal, modo, session_id, traza, resultados, *, texto_llm="", aviso_llm=None, previo=None):
        # Esta consulta ya tiene una presentación completa y enlazada. No repetir
        # la enumeración de la IA encima de los mismos documentos.
        if resultados and all((r.get('datos') or {}).get('tipo') == 'vencimientos_ventas' for r in resultados):
            texto_llm = ''
        return super()._responder(texto, canal, modo, session_id, traza, resultados,
            texto_llm=texto_llm, aviso_llm=aviso_llm, previo=previo)

    def render_resultado(self, res, **kwargs):
        datos = res.get('datos') or {}
        if datos.get('tipo') != 'vencimientos_ventas':
            return super().render_resultado(res, **kwargs)
        if not res.get('ok'):
            return super().render_resultado(res, **kwargs)
        total = datos.get('total', 0)
        if res.get('titulo') == 'Vigencia de la cotización':
            resumen = 'Vigencia de la cotización'
        elif datos.get('consulta') == 'vencidas':
            resumen = '%s %s' % (total, 'cotización vencida' if total == 1 else 'cotizaciones vencidas')
        elif total:
            resumen = '%s %s · próximos %s días' % (total, 'cotización' if total == 1 else 'cotizaciones', datos['dias'])
        else:
            resumen = res.get('mensaje') or 'No hay cotizaciones por vencer.'
        html = Markup('<p><strong>%s</strong></p>') % resumen
        filas = []
        for r in datos.get('cotizaciones_detalle', []):
            oid = r.get('id')
            if isinstance(oid, bool) or not isinstance(oid, int) or oid <= 0:
                continue
            importe = 'S/ {:,.2f}'.format(r['importe']) if r['moneda'] == 'PEN' else '{:,.2f} {}'.format(r['importe'], r['moneda'])
            fecha = fields.Date.to_date(r['vence']) if r['vence'] else None
            restantes = r['dias_restantes']
            if r['situacion'] in ('Cancelada', 'Orden de venta confirmada', 'Archivada o reemplazada'):
                vigencia = r['situacion']
            elif not fecha:
                vigencia = 'Sin fecha'
            else:
                fecha_txt = format_date(self.env, fecha, date_format='d MMM' if fecha.year == fields.Date.context_today(self.env.user).year else 'd MMM y')
                plazo = 'hoy' if restantes == 0 else 'mañana' if restantes == 1 else '%s días' % restantes if restantes > 1 else 'hace %s días' % -restantes
                vigencia = '%s · %s' % (fecha_txt, plazo)
            filas.append(Markup('<tr><td style="padding:4px 8px;vertical-align:top"><a href="/odoo/sale.order/%s">%s</a></td><td style="padding:4px 8px;vertical-align:top">%s</td><td style="padding:4px 8px;vertical-align:top;white-space:nowrap">%s</td><td style="padding:4px 8px;vertical-align:top;text-align:right;white-space:nowrap">%s</td></tr>') % (
                oid, r['referencia'], r['cliente'], vigencia, importe))
        if filas:
            html += self._migal_tabla_compacta(['Cotización', 'Cliente', 'Vence', 'Total'], filas)
        for aviso in res.get('avisos') or []:
            html += Markup('<p><small>%s</small></p>') % aviso
        return html

    def _widget_abrir(self, accion, record, params=None):
        if accion != 'ventas.abrir_vencimientos':
            return super()._widget_abrir(accion, record, params=params)
        autorizar(self.env)
        if record._name != 'res.partner' or record.company_id and record.company_id != self.env.company:
            raise AccessError('Abre la ficha de un cliente accesible de la compañía activa.')
        record.check_access('read')
        dias = (params or {}).get('dias', 7)
        vencidas = (params or {}).get('consulta') == 'vencidas'
        if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= 730:
            raise UserError('Indica un periodo entre 1 y 730 días.')
        # Reconstruir el dominio en el servidor; no aceptar IDs ni dominios del navegador.
        domain = [('company_id', '=', self.env.company.id), ('partner_id', 'child_of', record.commercial_partner_id.id),
            ('active', '=', True), ('current_revision_id', '=', False), ('state', 'in', ['draft', 'sent'])]
        hoy = self.env['migal.agente.ventas']._hoy()
        domain += [('validity_date', '<', hoy)] if vencidas else [
            ('validity_date', '>=', hoy), ('validity_date', '<=', hoy + timedelta(days=dias))]
        ordenes = self.env['sale.order'].search(domain, order='validity_date, id')
        action = {'type': 'ir.actions.act_window', 'name': ('Cotizaciones vencidas de ' if vencidas else 'Cotizaciones por vencer de ') + record.display_name,
            'res_model': 'sale.order', 'views': [(False, 'list'), (False, 'form')], 'domain': domain,
            'context': {'default_partner_id': record.id}, 'target': 'current'}
        if len(ordenes) == 1:
            action.update(views=[(False, 'form')], res_id=ordenes.id)
        return action
