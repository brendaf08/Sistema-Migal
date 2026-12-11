"""Próximos pasos y navegación con los permisos del operador actual."""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_amount


def _abrir(registros, titulo, modal=False):
    registros.check_access('read')
    if not registros:
        raise UserError('Todavía no hay un documento vinculado. Revisa el estado de la operación antes de continuar.')
    action = {'type': 'ir.actions.act_window', 'name': titulo, 'res_model': registros._name,
              'views': [(False, 'form')] if len(registros) == 1 else [(False, 'list'), (False, 'form')],
              'target': 'new' if modal and len(registros) == 1 else 'current'}
    if len(registros) == 1:
        action['res_id'] = registros.id
    else:
        action['domain'] = [('id', 'in', registros.ids)]
    return action


def _ayuda(record, titulo, texto):
    record.ensure_one()
    record.check_access('read')
    wizard = record.env['migal.operacion.ayuda'].create({'titulo': titulo, 'texto': texto})
    return _abrir(wizard, titulo, modal=True)


class Ayuda(models.TransientModel):
    _name = 'migal.operacion.ayuda'
    _description = 'Ayuda de la operación actual'
    titulo = fields.Char(readonly=True)
    texto = fields.Text(readonly=True)


class Venta(models.Model):
    _inherit = 'sale.order'
    migal_paso_actual = fields.Char(compute='_compute_migal_recorrido')
    migal_entrega_pendiente = fields.Char(compute='_compute_migal_recorrido')
    migal_dinero_indicacion = fields.Char(compute='_compute_migal_recorrido')
    migal_documento_indicacion = fields.Char(compute='_compute_migal_recorrido')
    migal_tiene_entregas = fields.Boolean(compute='_compute_migal_recorrido')
    migal_entrega_abierta = fields.Boolean(compute='_compute_migal_recorrido')

    @api.depends('state', 'migal_cobrado', 'migal_saldo_cobro', 'migal_fecha_vencimiento',
                 'migal_comprobante_externo', 'migal_codigo_comprobante', 'migal_solicitudes_revision_ids.state',
                 'current_revision_id.migal_solicitudes_revision_ids.state',
                 'order_line.product_uom_qty', 'order_line.qty_delivered', 'picking_ids.state')
    @api.depends_context('uid', 'company')
    def _compute_migal_recorrido(self):
        for order in self:
            pendientes = order.order_line.filtered(lambda l: not l.display_type and l.product_id.type != 'service'
                and l.product_uom_qty > l.qty_delivered)
            detalle = ['%g %s de %s' % (l.product_uom_qty - l.qty_delivered, l.product_uom_id.name, l.product_id.name) for l in pendientes[:3]]
            order.migal_entrega_pendiente = ('Falta entregar: ' + '; '.join(detalle) + (' y otros productos.' if len(pendientes) > 3 else '.')) if detalle else 'Sin cantidades pendientes de entrega.'
            order.migal_tiene_entregas = bool(order.picking_ids)
            order.migal_entrega_abierta = bool(order.picking_ids.filtered(lambda p: p.state not in ('done','cancel')))
            order.migal_dinero_indicacion = ('Falta cobrar %s.' % format_amount(order.env, order.migal_saldo_cobro, order.currency_id)
                if order.migal_saldo_cobro else 'Total de la orden cobrado.')
            order.migal_documento_indicacion = ('Comprobante de Key Fácil registrado: %s.' % order.migal_codigo_comprobante
                if order.migal_codigo_comprobante else 'Falta registrar el código de Key Fácil.' if order.migal_comprobante_externo in ('invoice_pending', 'receipt_pending')
                else 'Sin comprobante externo solicitado.')
            request = order.migal_solicitud_id
            if order.state == 'cancel':
                step = 'Venta cancelada. Revisa los cobros existentes antes de gestionar una devolución.' if order.migal_cobrado else 'Venta cancelada. Su historial permanece disponible.'
            elif order.state in ('draft', 'sent'):
                if not order.partner_id: step = 'Selecciona el cliente y agrega los productos.'
                elif not order.order_line.filtered(lambda l: not l.display_type): step = 'Agrega los productos y revisa las cantidades.'
                elif request.state == 'approved': step = 'Evaluación aprobada. El vendedor solicitante puede confirmar la venta.'
                elif request.state == 'pending_approval': step = 'La solicitud está en revisión. Consulta quién debe evaluarla.'
                elif request.state == 'rejected': step = 'La solicitud fue rechazada. Revisa el motivo antes de renegociar.'
                else: step = 'Revisa precios, cantidades y condiciones con el cliente antes de continuar.'
            elif pendientes:
                step = order.migal_entrega_pendiente
            elif order.migal_saldo_cobro:
                step = order.migal_dinero_indicacion
            else:
                step = order.migal_documento_indicacion if not order.migal_codigo_comprobante and order.migal_comprobante_externo in ('invoice_pending','receipt_pending') else 'Entrega y cobro completos. Puedes consultar el historial.'
            order.migal_paso_actual = step

    def action_migal_entregas_operacion(self):
        self.ensure_one()
        self.check_access('read')
        return _abrir(self.picking_ids, 'Entregas de ' + self.name, modal=True)

    def action_migal_que_falta(self):
        self.ensure_one()
        texto = self.migal_paso_actual
        if self.state == 'sale':
            texto += '\n\nEntrega: ' + self.migal_entrega_pendiente + '\nCobro: ' + self.migal_dinero_indicacion + '\nComprobante: ' + self.migal_documento_indicacion
        texto += '\n\nContinúa desde esta ficha. Los accesos de entrega, cobro y comprobante abren los documentos vinculados. Las aprobaciones y los movimientos los realiza la persona autorizada.'
        return _ayuda(self, '¿Qué falta en esta venta?', texto)

    def action_migal_explicar_saldo(self):
        self.ensure_one()
        if not any(self.env.user.has_group(g) for g in ('account.group_account_invoice', 'sales_team.group_sale_manager')):
            raise AccessError('La explicación de abonos del cliente requiere Finanzas o Gerencia.')
        self.check_access('read')
        situacion = self.env['migal.finanzas']._situacion(self.partner_id)
        fmt = lambda amount: format_amount(self.env, amount, self.currency_id)
        texto = 'Esta orden: total %s; cobros aplicados %s; saldo %s.' % (fmt(self.amount_total), fmt(self.migal_cobrado), fmt(self.migal_saldo_cobro))
        texto += '\n\nCliente (todas sus órdenes y documentos anteriores, en %s): deuda neta %.2f; saldo a favor %.2f.' % (self.env.company.currency_id.name, situacion['deuda_total'], situacion['saldo_a_favor'])
        texto += '\n\nUn anticipo todavía sin aplicar puede reducir el saldo neto del cliente y mantener pendiente esta orden. Consulta los cobros y aplica el anticipo existente; no registres el mismo dinero otra vez.'
        return _ayuda(self, 'Cómo se calcula el saldo', texto)

    def action_migal_resumen_keyfacil(self):
        self.ensure_one()
        self.check_access('read')
        if not any(self.env.user.has_group(g) for g in ('sales_team.group_sale_salesman', 'account.group_account_invoice')):
            raise AccessError('El resumen requiere Ventas o Finanzas.')
        texto = '%s · %s\nDocumento del cliente: %s\n' % (self.name, self.partner_id.display_name, self.partner_id.vat or 'Por revisar')
        for line in self.order_line.filtered(lambda l: not l.display_type):
            texto += '\n%g %s · %s · Precio unitario %s · Importe %s' % (line.product_uom_qty, line.product_uom_id.name, line.name,
                format_amount(self.env, line.price_unit, self.currency_id), format_amount(self.env, line.price_total, self.currency_id))
        texto += '\n\nTotal de la operación: %s.\nEste resumen no emite un comprobante. Revisa los importes en Key Fácil y registra su código en esta misma venta.' % format_amount(self.env, self.amount_total, self.currency_id)
        return _ayuda(self, 'Resumen para revisar y copiar a Key Fácil', texto)

    def action_migal_preparar_contacto(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('sales_team.group_sale_salesman'):
            raise AccessError('La preparación de mensajes comerciales requiere Ventas.')
        if self.state in ('draft', 'sent'):
            res = self.env['migal.agente'].ejecutar_herramienta('preparar_whatsapp_cotizacion', {'cotizacion': self.name})
            datos = res.get('datos') or {}
            return _ayuda(self, 'Preparar contacto', res.get('mensaje', '') + '\n\n' + str(datos.get('mensaje_whatsapp') or datos.get('mensaje') or datos.get('texto') or '') + '\n\nRevisa el número y la versión de la cotización. No se registró ni se envió un mensaje.')
        texto = 'Hola %s. Le contactamos de %s por su pedido %s.\n%s\nQuedamos atentos para coordinar la atención.' % (self.partner_id.name, self.company_id.name, self.name, self.migal_entrega_resumen)
        return _ayuda(self, 'Mensaje para revisar y copiar', texto + '\n\nNo se envió ningún mensaje. Verifica los datos y el destinatario antes del contacto manual.')


class Compra(models.Model):
    _inherit = 'purchase.order'
    migal_compra_paso = fields.Char(compute='_compute_migal_compra_paso')

    @api.depends('state', 'order_line.product_qty', 'order_line.qty_received', 'migal_saldo', 'picking_ids.state')
    def _compute_migal_compra_paso(self):
        for order in self:
            if order.state == 'cancel': step = 'Compra cancelada. Revisa recepciones y pagos antes de gestionar su regularización.'
            elif order.state in ('draft', 'sent', 'to approve'): step = 'Revisa proveedor, cantidades, precios y fecha de llegada antes de autorizar la compra.'
            elif any(l.product_id.type != 'service' and l.product_qty > l.qty_received for l in order.order_line if not l.display_type): step = 'Falta recibir mercadería. Abre la recepción y registra solo lo que llegó.'
            elif order.migal_saldo: step = 'Recepción registrada. Consulta el saldo y los pagos antes de registrar otra salida de dinero.'
            else: step = 'Recepción y pagos completos. Conserva los documentos del proveedor vinculados.'
            order.migal_compra_paso = step

    def action_migal_recepciones_operacion(self):
        self.ensure_one()
        self.check_access('read')
        return _abrir(self.picking_ids, 'Recepciones de ' + self.name, modal=True)

    def action_migal_ayuda_compra(self):
        return _ayuda(self, '¿Qué falta en esta compra?', self.migal_compra_paso + '\n\nCompra, recepción y pago son registros diferentes y permanecen vinculados. Una compra confirmada todavía puede tener productos por recibir. Un pago no confirma su recepción.')


class Entrega(models.Model):
    _inherit = 'stock.picking'

    def action_migal_volver_operacion(self):
        self.ensure_one()
        self.check_access('read')
        order = self.sale_id or self.purchase_id
        return _abrir(order, 'Operación de origen')

    def action_migal_ayuda_movimiento(self):
        texto = 'Revisa origen, destino y productos. Registra únicamente las cantidades que recibiste o entregaste físicamente.\n\nSi la cantidad es menor a la prevista, conserva el pendiente para otra recepción o entrega. Validar registra el movimiento; no registra un cobro ni un pago.'
        return _ayuda(self, 'Cómo registrar este movimiento', texto)
