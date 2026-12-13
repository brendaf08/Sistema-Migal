"""Saldos comerciales sin facturas. No reconoce ingresos ni modifica asientos de venta.

Las lecturas agregadas de ventas/compras usan sudo SOLO tras comprobar rol y compañía,
para que Finanzas pueda consultar cartera sin permisos para editar Ventas o Compras.
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class Finanzas(models.AbstractModel):
    _name = 'migal.finanzas'
    _description = 'Fuente de saldos comerciales MIGAL'

    def _autorizar(self):
        if not any(self.env.user.has_group(g) for g in ('sales_team.group_sale_salesman', 'account.group_account_invoice')):
            raise AccessError('Se requiere un rol comercial o financiero.')

    def _ventas(self, partner=None):
        self._autorizar()
        domain = [('company_id', '=', self.env.company.id), ('state', 'in', ('sale', 'cancel'))]
        if partner: domain.append(('partner_id', 'child_of', partner.commercial_partner_id.id))
        orders = self.env['sale.order'].sudo().search(domain, order='date_order,id')
        # Una orden con factura interna publicada conserva su tratamiento contable
        # anterior; no se vuelve a cargar como deuda comercial.
        return orders.filtered(lambda o: not o.invoice_ids.filtered(
            lambda m: m.state == 'posted' and m.move_type in ('out_invoice', 'out_refund')))

    def _apuntes_cliente(self, partner=None):
        """Apuntes previos y anticipos, sin pagos ya incluidos en una orden.

        balance/amount_residual están expresados en moneda de la compañía.
        Un cobro conciliado con una factura aporta solo su residual, nunca
        su importe original como un segundo anticipo.
        """
        self._autorizar()
        domain = [('company_id', '=', self.env.company.id),
                  ('parent_state', '=', 'posted'),
                  ('account_id.account_type', '=', 'asset_receivable')]
        if partner:
            domain.append(('partner_id', 'child_of', partner.commercial_partner_id.id))
        lines = self.env['account.move.line'].sudo().search(domain, order='date, move_name, id')
        return lines.filtered(lambda l: not (
            l.payment_id or l.move_id.origin_payment_id
            or l.move_id.reversed_entry_id.origin_payment_id).migal_orden_cobro_id)

    def _compras(self):
        if not any(self.env.user.has_group(g) for g in ('account.group_account_invoice', 'purchase.group_purchase_user', 'sales_team.group_sale_manager')):
            raise AccessError('Se requiere un rol financiero, de compras o de gerencia.')
        orders = self.env['purchase.order'].sudo().search([
            ('company_id', '=', self.env.company.id), ('state', 'in', ('purchase', 'done'))])
        return orders.filtered(lambda o: not o.invoice_ids.filtered(
            lambda m: m.state == 'posted' and m.move_type in ('in_invoice', 'in_refund')))

    def _apuntes_proveedor(self):
        if not any(self.env.user.has_group(g) for g in (
                'account.group_account_invoice', 'sales_team.group_sale_manager')):
            raise AccessError('La cartera de proveedores requiere Finanzas o Gerencia.')
        lines = self.env['account.move.line'].sudo().search([
            ('company_id', '=', self.env.company.id), ('parent_state', '=', 'posted'),
            ('account_id.account_type', '=', 'liability_payable')])
        return lines.filtered(lambda l: not (
            l.payment_id or l.move_id.origin_payment_id
            or l.move_id.reversed_entry_id.origin_payment_id).migal_compra_pago_id)

    def _importe(self, record, amount):
        return record.currency_id._convert(amount, self.env.company.currency_id, self.env.company, fields.Date.context_today(self))

    def _situacion(self, partner):
        hoy=fields.Date.context_today(self)
        orders=self._ventas(partner)
        total=vencido=0.0
        dias=0
        for o in orders:
            saldo=(o.amount_total if o.state=='sale' else 0)-o.migal_cobrado
            total+=self._importe(o,saldo)
            if o.state=='sale' and saldo>0 and o.migal_fecha_vencimiento and o.migal_fecha_vencimiento<hoy:
                vencido+=self._importe(o,saldo)
                dias=max(dias,(hoy-o.migal_fecha_vencimiento).days)
        tool = self.env['migal.agente.tool.estado.cuenta']
        for line in self._apuntes_cliente(partner):
            total += line.amount_residual
            plazo = tool._plazo(line, hoy)
            if line.amount_residual > 0 and plazo['excedido']:
                vencido += line.amount_residual
                dias = max(dias, plazo['dias'])
        return {'deuda_total':round(max(total,0),2),'saldo_a_favor':round(max(-total,0),2),
                'deuda_vencida':round(vencido,2),'dias_max_vencido':dias}


class MedioPago(models.Model):
    _name='migal.medio.pago'
    _description='Medio de pago MIGAL'
    _check_company_auto=True
    name=fields.Char(required=True)
    active=fields.Boolean(default=True)
    company_id=fields.Many2one('res.company',required=True,default=lambda s:s.env.company)
    journal_id=fields.Many2one('account.journal',required=True,check_company=True,domain="[('type','in',('cash','bank')),('company_id','=',company_id)]")
    entrada_id=fields.Many2one('account.payment.method.line',required=True)
    salida_id=fields.Many2one('account.payment.method.line')
    referencia_obligatoria=fields.Boolean(default=False)

    @api.constrains('journal_id','entrada_id','salida_id')
    def _validar(self):
        for r in self:
            if r.entrada_id not in r.journal_id.inbound_payment_method_line_ids or not r.entrada_id.payment_account_id:
                raise ValidationError('El medio necesita un método de entrada del diario con cuenta de cobros pendientes.')
            if r.salida_id and (r.salida_id not in r.journal_id.outbound_payment_method_line_ids or not r.salida_id.payment_account_id):
                raise ValidationError('El método de salida debe pertenecer al diario y tener cuenta de pagos pendientes.')


class SaleOrder(models.Model):
    _inherit='sale.order'
    migal_comprobante_externo=fields.Selection(selection_add=[
        ('order','Sin comprobante registrado'),('receipt_pending','Boleta por emitir en KeyFacil'),
        ('invoice_pending','Factura por emitir en KeyFacil'),('receipt','Boleta externa registrada'),('invoice','Factura externa registrada')])
    migal_estado_cobro=fields.Selection(selection_add=[('pending','Sin cobro registrado'),('partial','Cobro parcial'),('paid','Total cobrado')])
    migal_fecha_vencimiento=fields.Date('Fecha acordada de pago',tracking=True,copy=False)
    migal_entrega_resumen=fields.Char('Entrega',compute='_compute_migal_entrega')

    @api.depends('state','picking_ids.state','order_line.qty_delivered','order_line.product_uom_qty')
    def _compute_migal_entrega(self):
        for o in self:
            lines=o.order_line.filtered(lambda l:not l.display_type and l.product_id.type!='service')
            if o.state!='sale': o.migal_entrega_resumen='Venta sin confirmar'
            elif not lines: o.migal_entrega_resumen='Sin entrega física'
            elif all(l.qty_delivered>=l.product_uom_qty for l in lines): o.migal_entrega_resumen='Entrega completa'
            elif any(l.qty_delivered>0 for l in lines): o.migal_entrega_resumen='Entrega parcial'
            elif o.picking_ids.filtered(lambda p:p.state=='assigned'): o.migal_entrega_resumen='Lista para despachar'
            else: o.migal_entrega_resumen='Pendiente de preparación / abastecimiento'


class CobroWizard(models.TransientModel):
    _inherit='migal.venta.cobro.wizard'
    medio_id=fields.Many2one('migal.medio.pago',string='Medio de cobro',required=True,
        default=lambda s:s.env['migal.medio.pago'].search([('company_id','=',s.env.company.id)],limit=1))
    journal_id=fields.Many2one(default=lambda s:s.env['migal.medio.pago'].search([('company_id','=',s.env.company.id)],limit=1).journal_id)
    payment_method_line_id=fields.Many2one(default=lambda s:s.env['migal.medio.pago'].search([('company_id','=',s.env.company.id)],limit=1).entrada_id)

    @api.onchange('medio_id')
    def _onchange_medio(self):
        self.journal_id=self.medio_id.journal_id
        self.payment_method_line_id=self.medio_id.entrada_id

    def action_registrar(self):
        self.ensure_one()
        if self.medio_id.company_id!=self.order_id.company_id:
            raise UserError('El medio debe pertenecer a la compañía de la venta.')
        if self.medio_id.referencia_obligatoria and not (self.reference or '').strip():
            raise UserError('Ingresa el número de operación para este medio de cobro.')
        self.journal_id=self.medio_id.journal_id
        self.payment_method_line_id=self.medio_id.entrada_id
        return super().action_registrar()


class PurchaseOrder(models.Model):
    _inherit='purchase.order'
    migal_fecha_pago=fields.Date('Fecha acordada de pago',tracking=True,copy=False)
    migal_pago_ids=fields.One2many('account.payment','migal_compra_pago_id',groups='account.group_account_invoice')
    migal_pagado=fields.Monetary('Pagado',compute='_compute_migal_pago',compute_sudo=True)
    migal_saldo=fields.Monetary('Saldo por pagar',compute='_compute_migal_pago',compute_sudo=True)

    @api.depends('amount_total','migal_pago_ids.amount','migal_pago_ids.state','migal_pago_ids.move_id.state','migal_pago_ids.move_id.reversal_move_ids.state')
    def _compute_migal_pago(self):
        for o in self:
            pagos=o.migal_pago_ids.filtered(lambda p:p.state in ('paid','in_process') and p.move_id.state=='posted' and not p.move_id.reversal_move_ids.filtered(lambda m:m.state=='posted'))
            o.migal_pagado=sum(p.currency_id._convert(p.amount,o.currency_id,o.company_id,p.date) for p in pagos)
            o.migal_saldo=max(o.amount_total-o.migal_pagado,0)

    def action_migal_pagar(self):
        self.ensure_one()
        return {'type':'ir.actions.act_window','name':'Registrar pago a proveedor','res_model':'migal.pago.proveedor.wizard',
                'view_mode':'form','target':'new','context':{'default_order_id':self.id,'default_amount':self.migal_saldo}}


class AccountPayment(models.Model):
    _inherit='account.payment'
    migal_compra_pago_id=fields.Many2one('purchase.order',readonly=True,copy=False,check_company=True,ondelete='restrict')

    @api.model_create_multi
    def create(self, vals_list):
        if any(v.get('migal_compra_pago_id') for v in vals_list):
            raise AccessError('Registra el pago desde la compra.')
        return super().create(vals_list)

    def write(self, vals):
        if 'migal_compra_pago_id' in vals: raise AccessError('El vínculo del pago se registra desde la compra.')
        return super().write(vals)

    def _vincular_compra(self, compra):
        return super().write({'migal_compra_pago_id':compra.id})

    def action_migal_asignar_anticipo(self):
        self.ensure_one()
        if not self.env.user.has_group('account.group_account_invoice'): raise AccessError('Se requiere Finanzas.')
        return {'type':'ir.actions.act_window','name':'Aplicar anticipo a una orden','res_model':'migal.anticipo.aplicar',
            'view_mode':'form','target':'new','context':{'default_payment_id':self.id}}


class AplicarAnticipo(models.TransientModel):
    _name='migal.anticipo.aplicar'
    _description='Aplicar un anticipo existente sin duplicar el pago'
    payment_id=fields.Many2one('account.payment',required=True,readonly=True)
    order_id=fields.Many2one('sale.order',required=True,string='Orden de destino')

    def action_aplicar(self):
        self.ensure_one()
        if not self.env.user.has_group('account.group_account_invoice'): raise AccessError('Se requiere Finanzas.')
        p=self.payment_id; o=self.order_id
        p.check_access('write'); o.check_access('read')
        self.env.cr.execute('SELECT id FROM sale_order WHERE id=%s FOR UPDATE',[o.id])
        self.env.cr.execute('SELECT id FROM account_payment WHERE id=%s FOR UPDATE',[p.id])
        p.invalidate_recordset(); o.invalidate_recordset()
        self.env.cr.execute('SELECT id FROM account_move_line WHERE move_id=%s FOR UPDATE', [p.move_id.id])
        receivables = p.move_id.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
        receivables.invalidate_recordset(['matched_debit_ids', 'matched_credit_ids'])
        if not receivables or any(l.matched_debit_ids or l.matched_credit_ids for l in receivables):
            raise UserError('Este pago ya tiene aplicaciones contables. Solo se puede aplicar un anticipo completo sin conciliar con otra deuda.')
        if p.migal_orden_cobro_id: raise UserError('El anticipo ya fue aplicado.')
        if p.company_id!=o.company_id or p.partner_id.commercial_partner_id!=o.partner_id.commercial_partner_id:
            raise UserError('El anticipo y la orden deben pertenecer al mismo cliente y compañía.')
        if p.payment_type!='inbound' or p.partner_type!='customer' or p.state not in ('paid','in_process') or p.move_id.state!='posted' or p.move_id.reversal_move_ids.filtered(lambda m:m.state=='posted'):
            raise UserError('Selecciona un cobro válido y contabilizado.')
        if p.currency_id!=o.currency_id or o.state!='sale' or o.current_revision_id:
            raise UserError('Usa una orden confirmada y vigente en la misma moneda.')
        if o.currency_id.compare_amounts(p.amount,o.migal_saldo_cobro)>0:
            raise UserError('El anticipo supera el saldo. Este formulario aplica el pago completo a una sola orden.')
        p._migal_vincular_cobro(o)
        o.message_post(body='Anticipo %s aplicado comercialmente a esta orden. No se creó otro pago.'%p.name)
        return {'type':'ir.actions.act_window_close'}


class Partner(models.Model):
    _inherit='res.partner'
    # El vendedor necesita el límite de crédito para que la revisión comercial y las propuestas de campaña
    # verifiquen la exclusión por morosidad (RN-004). Solo se amplía la lectura de este campo; la deuda y los
    # saldos siguen restringidos a Finanzas y Gerencia.
    credit_limit=fields.Float(groups='account.group_account_invoice,account.group_account_readonly,sales_team.group_sale_salesman')
    migal_moneda=fields.Many2one('res.currency',compute='_compute_migal_saldo_cliente')
    migal_deuda=fields.Monetary('Saldo comercial neto',currency_field='migal_moneda',compute='_compute_migal_saldo_cliente',groups='account.group_account_invoice,sales_team.group_sale_manager')
    migal_vencido=fields.Monetary('Con plazo vencido',currency_field='migal_moneda',compute='_compute_migal_saldo_cliente',groups='account.group_account_invoice,sales_team.group_sale_manager')
    migal_favor=fields.Monetary('Saldo a favor',currency_field='migal_moneda',compute='_compute_migal_saldo_cliente',groups='account.group_account_invoice,sales_team.group_sale_manager')

    @api.depends_context('company')
    def _compute_migal_saldo_cliente(self):
        for p in self:
            p.migal_moneda=self.env.company.currency_id
            if self.env.user.has_group('account.group_account_invoice') or self.env.user.has_group('sales_team.group_sale_manager'):
                d=self.env['migal.finanzas']._situacion(p)
                p.migal_deuda=d['deuda_total']; p.migal_vencido=d['deuda_vencida']; p.migal_favor=d['saldo_a_favor']
            else: p.migal_deuda=p.migal_vencido=p.migal_favor=0


class PagoProveedor(models.TransientModel):
    _name='migal.pago.proveedor.wizard'
    _description='Pago de una compra sin factura interna'
    order_id=fields.Many2one('purchase.order',required=True,readonly=True)
    currency_id=fields.Many2one(related='order_id.currency_id')
    amount=fields.Monetary('Monto pagado',required=True)
    date=fields.Date('Fecha',required=True,default=fields.Date.context_today)
    medio_id=fields.Many2one('migal.medio.pago',string='Medio de pago',required=True,
        default=lambda s:s.env['migal.medio.pago'].search([('company_id','=',s.env.company.id),('salida_id','!=',False)],limit=1))
    reference=fields.Char('Número de operación',size=100)
    payment_id=fields.Many2one('account.payment',readonly=True)

    def action_pagar(self):
        self.ensure_one()
        if not self.env.user.has_group('account.group_account_invoice'): raise AccessError('Se requiere Finanzas.')
        self.env.cr.execute('SELECT id FROM migal_pago_proveedor_wizard WHERE id=%s FOR UPDATE',[self.id])
        self.invalidate_recordset(['payment_id'])
        if self.payment_id: return {'type':'ir.actions.act_window_close'}
        o=self.order_id
        o.check_access('read')
        # Bloqueo para evitar sobrepago entre dos usuarios concurrentes.
        self.env.cr.execute('SELECT id FROM purchase_order WHERE id=%s FOR UPDATE',[o.id])
        o.invalidate_recordset()
        if o.state not in ('purchase','done'): raise UserError('La compra debe estar confirmada.')
        if o.invoice_ids.filtered(lambda m:m.state=='posted'): raise UserError('Esta compra tiene una factura interna: revisar con Finanzas antes de pagar.')
        amount=o.currency_id.round(self.amount)
        if o.currency_id.compare_amounts(amount,0)<=0 or o.currency_id.compare_amounts(amount,o.migal_saldo)>0: raise UserError('El importe debe ser positivo y no superar el saldo.')
        if self.date>fields.Date.context_today(self): raise UserError('La fecha no puede ser futura.')
        medio=self.medio_id
        if medio.company_id!=o.company_id or not medio.salida_id: raise UserError('Configura un medio de salida de la misma compañía.')
        if medio.journal_id.currency_id and medio.journal_id.currency_id!=o.currency_id: raise UserError('La moneda del diario no coincide con la compra.')
        if medio.referencia_obligatoria and not (self.reference or '').strip(): raise UserError('Ingresa el número de operación.')
        p=self.env['account.payment'].create({'payment_type':'outbound','partner_type':'supplier','partner_id':o.partner_id.commercial_partner_id.id,
            'journal_id':medio.journal_id.id,'payment_method_line_id':medio.salida_id.id,'currency_id':o.currency_id.id,
            'amount':o.currency_id.round(self.amount),'date':self.date,'memo':' | '.join(filter(None,[o.name,self.reference]))})
        p.action_post()
        if p.move_id.state!='posted': raise UserError('El diario no generó el asiento del pago.')
        p._vincular_compra(o)
        self.payment_id=p
        return {'type':'ir.actions.act_window_close'}
