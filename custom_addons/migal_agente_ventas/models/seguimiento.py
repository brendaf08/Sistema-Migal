"""Herramientas de contexto, agenda y recuperación con fuentes de Odoo."""
import re
from datetime import timedelta

from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_amount
from .comercial import autorizar, abrir, huella, validar_borrador, MOTIVOS
from .revision import resumir_revision

TEXTO = {'type': 'string', 'minLength': 2, 'maxLength': 120}
DIAS = {'type': 'integer', 'minimum': 1, 'maximum': 730}
REF = {'type': 'string', 'minLength': 3, 'maxLength': 60}


def spec(descripcion, metodo, props=None, requeridos=None, escritura='Ninguna (solo bitácora).'):
    return {'description': descripcion, 'input_schema': {'type': 'object', 'properties': props or {},
            'required': requeridos or [], 'additionalProperties': False}, 'roles': ['VEN', 'GER'],
            'escritura': escritura, 'reglas': ['RN-001', 'RN-002'], 'metodo': metodo}


class Ventas(models.AbstractModel):
    _inherit = 'migal.agente.ventas'

    def _herramientas(self):
        return {**super()._herramientas(),
            'consultar_contexto_comercial': spec('Busca un cliente o maestro y sus operaciones accesibles, destinatarios y actividades. No atribuye compras por asociación.', 'consultar_contexto_comercial', {'persona': TEXTO}, ['persona']),
            'consultar_cotizaciones_perdidas': spec('Cotizaciones sin cerrar por faltantes, vencimiento o rechazo registrado y oportunidades perdidas. Distingue vencidas de rechazadas y omite revisiones reemplazadas.', 'consultar_cotizaciones_perdidas', {'dias': DIAS}),
            'agenda_comercial': spec('Seguimientos pendientes con motivo, responsable y próxima actividad. Prioriza faltantes con recepciones registradas y vencimientos; no interpreta silencio en WhatsApp.', 'agenda_comercial', {'dias': DIAS, 'persona': TEXTO}),
            'preparar_recuperacion_cotizacion': spec('Prepara un único borrador individual para recuperar una cotización. Usa destinatario cliente o maestro registrado. No envía ni confirma. Devuelve ID de propuesta para revisar desde el agente.', 'preparar_recuperacion_cotizacion', {'cotizacion': REF, 'destinatario': {'type': 'string', 'enum': ['cliente', 'maestro']}}, ['cotizacion'], 'Crea un borrador individual de seguimiento; requiere revisión humana.'),
            'revisar_cotizacion_comercial': spec('Revisa cotización abierta: versión, cantidades, productos repetidos, vigencia, cobertura y consulta de crédito permitida. No autoriza condiciones ni confirma.', 'revisar_cotizacion_comercial', {'cotizacion': REF}, ['cotizacion']),
            'preparar_cambios_cotizacion': spec('Prepara diferencias para revisión humana; nunca aplica. cambios es una lista de hasta 20 objetos: accion cantidad/agregar/quitar/sustituir; linea_id para líneas existentes; producto (código exacto o ID) para agregar/sustituir; cantidad positiva salvo quitar. No admite precios ni descuentos.', 'preparar_cambios_cotizacion', {'cotizacion': REF, 'cambios': {'type': 'array', 'minItems': 1, 'maxItems': 20, 'items': {'type': 'object', 'properties': {'accion': {'type': 'string', 'enum': ['cantidad', 'agregar', 'quitar', 'sustituir']}, 'linea_id': {'type': 'integer'}, 'producto': TEXTO, 'cantidad': {'type': 'number'}}, 'required': ['accion'], 'additionalProperties': False}}}, ['cotizacion', 'cambios'], 'Crea una propuesta de diferencias; solo la persona puede aplicarla.')}

    def _reconocer(self, texto):
        m = re.search(r'\b(s\d+(?:-\d+)?)\b', texto, re.I)
        cambio = re.search(r'cambia(?:r)? (?:la )?linea (\d+) a (\d+(?:[.,]\d+)?)', texto)
        if m and cambio:
            return 'preparar_cambios_cotizacion', {'cotizacion': m.group(1).upper(), 'cambios': [
                {'accion': 'cantidad', 'linea_id': int(cambio.group(1)), 'cantidad': float(cambio.group(2).replace(',', '.'))}]}
        if m and re.search(r'\b(recuperar|retomar|prepara.*seguimiento)\b', texto):
            return 'preparar_recuperacion_cotizacion', {'cotizacion': m.group(1).upper(), 'destinatario': 'maestro' if 'al maestro' in texto else 'cliente'}
        if m and re.search(r'\b(revisa|revisar|revision comercial)\b', texto):
            return 'revisar_cotizacion_comercial', {'cotizacion': m.group(1).upper()}
        if re.search(r'cotizaciones?.*(perdidas|rechazadas|vencidas|faltantes)|oportunidades? perdidas', texto):
            return 'consultar_cotizaciones_perdidas', {}
        if re.search(r'agenda comercial|que (ventas|cotizaciones).*retomar|seguimientos pendientes', texto):
            return 'agenda_comercial', {}
        m = re.search(r'(?:contexto (?:comercial )?de|pendientes con|historial de)\s+(.+?)[?.!]*$', texto)
        if m:
            return 'consultar_contexto_comercial', {'persona': m.group(1).strip()}
        return super()._reconocer(texto)

    def cotizaciones_por_vencer(self, dias=7):
        autorizar(self.env)
        if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= 730:
            raise UserError('Indica un periodo entre 1 y 730 días.')
        orders = self._vigentes([('active', '=', True), ('state', 'in', ['draft', 'sent']),
            ('validity_date', '>=', self._hoy()), ('validity_date', '<=', self._hoy() + timedelta(days=dias))])
        return self._resultado(True, 'ok', 'Cotizaciones por vencer', '%s cotizaciones vigentes vencen en los próximos %s días.' % (len(orders), dias),
            datos={'cotizaciones': orders.mapped('name'), 'tabla': {'columnas': ['Cotización', 'Cliente', 'Vence', 'Total', 'Moneda'],
                'filas': [[o.name, o.partner_id.display_name, str(o.validity_date), o.amount_total, o.currency_id.name] for o in orders]}})

    def _buscar_cotizacion(self, ref):
        order, vigente, error = super()._buscar_cotizacion(ref)
        if order and order.company_id != self.env.company:
            return self.env['sale.order'].browse(), self.env['sale.order'].browse(), 'Abre la compañía de esta cotización.'
        return order, vigente, error

    def _persona(self, texto, maestro=False):
        Partner = self.env['res.partner']
        domain = [('company_id', 'in', [False, self.env.company.id])]
        if maestro:
            domain.append(('migal_marcador_contacto', '=', 'maestro'))
        texto = str(texto or '').strip()
        if texto.isdigit():
            return Partner.search(domain + [('id', '=', int(texto))], limit=2)
        exactos = Partner.search(domain + [('name', '=ilike', texto)], limit=2)
        return exactos or Partner.search(domain + ['|', ('name', 'ilike', texto), ('vat', '=', texto)], limit=8)

    def _ambiguo(self, records, titulo='Identificar contacto'):
        return self._resultado(False, 'ambiguo' if records else 'error', titulo,
            'Indica un único contacto por nombre exacto o ID.' if records else 'No encontré un contacto accesible con esa referencia.',
            datos={'tabla': {'columnas': ['ID', 'Contacto'], 'filas': [[p.id, p.display_name] for p in records]}})

    def _vigentes(self, extra=None):
        return self.env['sale.order'].with_context(active_test=False).search([
            ('company_id', '=', self.env.company.id), ('current_revision_id', '=', False)] + (extra or []), order='date_order desc, id desc')

    def _situacion(self, order):
        if order.state == 'sale' or order.current_revision_id or order.migal_seguimiento_cerrado:
            return False
        if order.migal_motivo_no_cierre:
            return order.migal_motivo_no_cierre
        if order.state in ('draft', 'sent') and order.validity_date and order.validity_date < self._hoy():
            return 'vencimiento'
        return 'cancelada_sin_motivo' if order.state == 'cancel' else False

    def _recepcion_posterior(self, order):
        if order.migal_motivo_no_cierre != 'stock' or not order.migal_producto_faltante_ids:
            return False
        desde = fields.Datetime.to_datetime(order.migal_fecha_no_cierre or fields.Date.to_date(order.date_order))
        return bool(self.env['migal.venta.recepcion.aviso'].search_count([
            ('company_id', '=', order.company_id.id), ('producto_ids', 'in', order.migal_producto_faltante_ids.ids), ('fecha', '>=', desde)]))

    def _fila_cotizacion(self, order):
        situacion = self._situacion(order)
        etiquetas = dict(MOTIVOS, vencimiento='Vencida; decisión del cliente no registrada', cancelada_sin_motivo='Cancelada sin motivo registrado')
        return {'referencia': order.name, 'cliente': order.partner_id.display_name,
            'monto': order.amount_total, 'moneda': order.currency_id.name,
            'motivo': etiquetas.get(situacion, 'Seguimiento abierto'), 'situacion': situacion or 'abierta',
            'cotizacion_id': order.id, 'maestro': order.migal_maestro_id.display_name or '',
            'maestro_id': order.migal_maestro_id.id or False,
            'productos_faltantes': order.migal_producto_faltante_ids.mapped('display_name'),
            'recepcion_posterior': self._recepcion_posterior(order),
            'comentario': order.migal_detalle_no_cierre or '', 'fuente': 'sale.order'}

    def consultar_contexto_comercial(self, persona):
        autorizar(self.env)
        people = self._persona(persona)
        if len(people) != 1:
            return self._ambiguo(people)
        person = people
        if person.migal_marcador_contacto == 'maestro':
            domain = [('migal_maestro_id', '=', person.id)]
        else:
            domain = [('partner_id', 'child_of', person.commercial_partner_id.id)]
        orders = self._vigentes(domain)
        filas = [[o.name, o.partner_id.display_name, o.migal_maestro_id.display_name or 'Sin referencia',
                  o.partner_shipping_id.display_name, dict(o._fields['state']._description_selection(self.env))[o.state],
                  str(o.activity_date_deadline or 'Sin próxima actividad')] for o in orders[:25]]
        asociados = person.related_contact_ids.filtered(lambda p: not p.company_id or p.company_id == self.env.company)
        return self._resultado(True, 'ok', 'Contexto de ' + person.display_name,
            '%s operaciones accesibles. Las asociaciones de contactos no atribuyen compras.' % len(orders),
            datos={'persona_id': person.id, 'cotizaciones_ids': orders[:25].ids,
                   'contactos_asociados': asociados.mapped('display_name'), 'tabla': {
                    'columnas': ['Documento', 'Cliente responsable', 'Maestro referido', 'Entrega', 'Estado', 'Próxima actividad'], 'filas': filas}},
            avisos=['Solo se muestran registros permitidos al usuario y de la compañía activa.'], res=person)

    def consultar_cotizaciones_perdidas(self, dias=90):
        autorizar(self.env)
        if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= 730:
            raise UserError('Indica un periodo entre 1 y 730 días.')
        limite = self._hoy() - timedelta(days=dias)
        orders = self._vigentes([('state', 'in', ['draft', 'sent', 'cancel'])])
        result = []
        for order in orders:
            situacion = self._situacion(order)
            if not situacion:
                continue
            fecha = order.migal_fecha_no_cierre or (order.validity_date if situacion == 'vencimiento' else fields.Date.to_date(order.write_date))
            if fecha and fecha >= limite:
                result.append(self._fila_cotizacion(order))
        leads = self.env['crm.lead'].with_context(active_test=False).search([
            ('company_id', 'in', [False, self.env.company.id]), ('active', '=', False), ('probability', '=', 0),
            ('lost_reason_id', '!=', False), ('write_date', '>=', fields.Datetime.to_datetime(limite))])
        # Una oportunidad con cotización ya incluida no se vuelve a contar.
        cotizados = set(orders.filtered(lambda o: o.id in [r['cotizacion_id'] for r in result]).mapped('opportunity_id').ids)
        cotizados.update(self._vigentes([('state', '=', 'sale')]).mapped('opportunity_id').ids)
        for lead in leads.filtered(lambda l: l.id not in cotizados):
            result.append({'referencia': lead.name, 'cliente': lead.partner_id.display_name or lead.contact_name or '',
                'monto': lead.expected_revenue, 'motivo': lead.lost_reason_id.name,
                'situacion': 'oportunidad_perdida', 'fuente': 'crm.lead', 'cotizacion_id': False})
        return self._resultado(True, 'ok', 'Cotizaciones sin cierre y oportunidades perdidas',
            '%s casos con motivo o vencimiento verificable. Vencida no significa rechazada.' % len(result),
            datos={'dias': dias, 'perdidas': result, 'tabla': {'columnas': ['Referencia', 'Cliente', 'Situación', 'Maestro'],
                   'filas': [[r['referencia'], r['cliente'], r['motivo'], r.get('maestro', '')] for r in result[:40]]}})

    def agenda_comercial(self, dias=7, persona=None):
        autorizar(self.env)
        if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= 730:
            raise UserError('Indica un periodo entre 1 y 730 días.')
        domain = [('state', 'in', ['draft', 'sent', 'cancel']), ('migal_seguimiento_cerrado', '=', False)]
        if persona:
            person = self._persona(persona)
            if len(person) != 1:
                return self._ambiguo(person)
            domain += ['|', ('partner_id', 'child_of', person.commercial_partner_id.id), ('migal_maestro_id', '=', person.id)]
        orders = self._vigentes(domain)
        pendientes = []
        for order in orders:
            if order.state == 'cancel' and not order.migal_motivo_no_cierre:
                continue
            fecha = order.activity_date_deadline
            recepcion = self._recepcion_posterior(order)
            if recepcion: prioridad, motivo = 0, 'Recepción registrada: revisar cobertura del faltante'
            elif fecha and fecha <= self._hoy(): prioridad, motivo = 1, 'Actividad vencida o programada para hoy'
            elif order.validity_date and order.validity_date <= self._hoy() + timedelta(days=dias): prioridad, motivo = 2, 'Revisar vigencia y condiciones'
            elif not fecha: prioridad, motivo = 3, 'Sin próxima actividad registrada'
            else: continue
            pendientes.append((prioridad, order.id, order, motivo))
        pendientes.sort(key=lambda p: (p[0], p[1]))
        rows = [[o.name, o.partner_id.display_name, o.migal_maestro_id.display_name or '', motivo,
                 o.user_id.display_name or '', str(o.activity_date_deadline or '')] for _, _, o, motivo in pendientes[:25]]
        return self._resultado(True, 'ok', 'Agenda comercial', '%s casos para revisar; no se crearon actividades automáticamente.' % len(pendientes),
            datos={'cotizaciones_ids': [o.id for _, _, o, _ in pendientes[:25]], 'tabla': {
                'columnas': ['Cotización', 'Cliente', 'Maestro', 'Motivo', 'Responsable', 'Próxima actividad'], 'filas': rows}})

    def preparar_recuperacion_cotizacion(self, cotizacion, destinatario='cliente'):
        autorizar(self.env)
        if destinatario not in ('cliente', 'maestro'):
            raise UserError('El destinatario debe ser cliente o maestro.')
        order, vigente, error = self._buscar_cotizacion(cotizacion)
        if error:
            return self._resultado(False, 'error', 'Identificar cotización', error)
        if order != vigente or order.current_revision_id or order.state == 'sale' or order.migal_seguimiento_cerrado:
            return self._resultado(False, 'bloqueado', 'Seguimiento cerrado', 'Usa una cotización vigente cuyo seguimiento continúe abierto.')
        if order.company_id != self.env.company:
            raise AccessError('Selecciona la compañía de esta cotización.')
        target = order.migal_maestro_id if destinatario == 'maestro' else order.partner_id
        if not target:
            raise UserError('La cotización no tiene maestro referido. Regístralo o selecciona al cliente.')
        situacion = self._situacion(order)
        if order.state == 'cancel' and not order.migal_motivo_no_cierre:
            raise UserError('Registra el motivo de la cancelación antes de preparar su recuperación.')
        cobertura = None
        if situacion == 'stock' and order.state in ('draft', 'sent') and (not order.validity_date or order.validity_date >= self._hoy()):
            cobertura = self._consultar('evaluar_cobertura_preliminar', {'cotizacion': order.name})
        asunto = {'stock': 'revisar la disponibilidad de los materiales pendientes',
                  'vencimiento': 'actualizar los precios y condiciones de la propuesta vencida',
                  'precio': 'revisar alternativas para su propuesta', 'fecha': 'revisar la fecha de atención',
                  'rechazo': 'consultar si cambió alguna condición de su solicitud',
                  'otro': 'retomar la coordinación registrada'}.get(situacion, 'dar seguimiento a su propuesta')
        mensaje = 'Hola %s. Le contactamos de %s por la cotización %s, para %s. ¿Desea que revisemos una propuesta actualizada?' % (
            target.name, self.env.company.name, order.name, asunto)
        fundamento = (order.migal_detalle_no_cierre or 'Seguimiento de cotización abierta.')
        if cobertura and cobertura.get('ok') and not cobertura.get('simulado'):
            fundamento += '\nCobertura consultada: ' + cobertura.get('mensaje', 'No disponible')
        elif cobertura:
            fundamento += '\nCobertura pendiente de verificar con Suministro.'
        existente = self.env['migal.venta.seguimiento'].search([
            ('order_id', '=', order.id), ('user_id', '=', self.env.uid), ('destinatario_id', '=', target.id),
            ('state', 'in', ['draft', 'agendado'])], limit=1)
        proposal = existente or self.env['migal.venta.seguimiento'].create({
            'name': 'Retomar ' + order.name, 'order_id': order.id, 'destinatario_id': target.id,
            'mensaje': mensaje, 'fundamento': fundamento})
        return self._resultado(True, 'ok', 'Seguimiento para revisar',
            'Borrador %s preparado para %s. Revisa el mensaje y programa o registra el contacto desde el agente.' % (proposal.id, target.display_name),
            datos={'propuesta_id': proposal.id, 'mensaje': proposal.mensaje, 'destinatario': target.display_name,
                   'envio_automatico': False, 'cobertura': cobertura or {}, 'tabla': {
                   'columnas': ['Dato', 'Contenido'], 'filas': [['Propuesta', proposal.id], ['Destinatario', target.display_name], ['Mensaje', proposal.mensaje]]}},
            avisos=['No se envió ningún mensaje ni se modificaron precios o aprobaciones.'], res=proposal)

    def revisar_cotizacion_comercial(self, cotizacion):
        autorizar(self.env)
        order, vigente, error = self._buscar_cotizacion(cotizacion)
        if error:
            return self._resultado(False, 'error', 'Identificar cotización', error)
        lines = order.order_line.filtered(lambda l: l.product_id and not l.display_type)
        controles = [self._control('Cotización vigente y abierta', order == vigente and order.state in ('draft', 'sent') and order.active, order.name),
            self._control('Productos y cantidades', bool(lines) and all(l.product_uom_qty > 0 for l in lines), 'Se requieren productos con cantidades positivas.'),
            self._control('Precios revisables', all(l.price_unit > 0 for l in lines), 'Un precio cero requiere revisión del vendedor.'),
            self._control('Vigencia', not order.validity_date or order.validity_date >= self._hoy(), str(order.validity_date or 'Sin fecha registrada'))]
        repetidos = len(lines.product_id) < len(lines)
        avisos = ['Hay productos repetidos; comprueba si son líneas intencionales.'] if repetidos else []
        cobertura = self._consultar('evaluar_cobertura_preliminar', {'cotizacion': order.name}) if all(c['ok'] for c in controles[:2]) else {}
        credito = self._consultar('consultar_situacion_credito', {'cliente': order.partner_id.commercial_partner_id.vat or order.partner_id.commercial_partner_id.name})
        credito_real = credito.get('ok') and not credito.get('simulado')
        cobertura_real = cobertura.get('ok') and not cobertura.get('simulado')
        if not credito_real:
            avisos.append('El crédito no pudo verificarse. Solicita una revisión de Finanzas o Gerencia.')
        if not cobertura_real:
            avisos.append('La cobertura no pudo verificarse. Revisa disponibilidad con Suministro.')
        resumen, estado = resumir_revision(
            referencia=order.name, version_vigente=order == vigente,
            abierta=order.state in ('draft', 'sent') and order.active,
            vigencia=order.validity_date, hoy=self._hoy(),
            total=format_amount(self.env, order.amount_total, order.currency_id),
            lineas=[{'producto_id': l.product_id.id, 'producto': l.product_id.display_name,
                     'cantidad': l.product_uom_qty, 'precio': l.price_unit} for l in lines],
            cobertura=cobertura, credito=credito)
        return self._resultado(True, estado,
            'Revisión comercial de %s' % order.name,
            'Consulta informativa. Las autorizaciones y reservas requieren revisión humana.',
            controles=controles, avisos=avisos, datos={'tipo': 'revision_cotizacion_comercial',
            'resumen_revision': resumen, 'cobertura': cobertura, 'credito': credito,
            'lineas_cotizacion': [{'linea_id': l.id, 'producto': l.product_id.display_name, 'cantidad': l.product_uom_qty} for l in lines],
            'tabla': {'columnas': ['ID de línea', 'Producto', 'Cantidad'],
                'filas': [[l.id, l.product_id.display_name, l.product_uom_qty] for l in lines]}}, res=order)

    def _al_validarse_recepcion(self, datos):
        Pick = self.env['stock.picking']
        if not Pick.has_access('read'):
            return
        picking = Pick.search([('name', '=', datos.get('recepcion', '')), ('company_id', '=', self.env.company.id),
                               ('state', '=', 'done'), ('picking_type_code', '=', 'incoming')], limit=1)
        if picking and not self.env['migal.venta.recepcion.aviso'].search_count([('picking_id', '=', picking.id)]):
            self.env['migal.venta.recepcion.aviso'].create({'picking_id': picking.id})
