"""Contexto comercial y borradores revisables; nunca confirma ni envía una venta."""
import hashlib
import json

from markupsafe import Markup, escape
from odoo import api, fields, models, Command
from odoo.exceptions import AccessError, UserError, ValidationError

MOTIVOS = [('stock', 'Faltan productos'), ('precio', 'Precio'), ('fecha', 'Fecha de atención'),
           ('rechazo', 'Rechazo del cliente'), ('otro', 'Otro motivo registrado')]


def autorizar(env, gerente=False):
    group = 'sales_team.group_sale_manager' if gerente else 'sales_team.group_sale_salesman'
    if not env.user.has_group(group):
        raise AccessError('Se requiere Gerencia.' if gerente else 'Se requiere un rol de Ventas.')


def abrir(record, nombre=None):
    record.ensure_one()
    record.check_access('read')
    return {'type': 'ir.actions.act_window', 'name': nombre or record.display_name,
            'res_model': record._name, 'res_id': record.id, 'views': [(False, 'form')], 'target': 'new'}


def validar_maestro(record, maestro):
    if maestro:
        maestro.check_access('read')
        if maestro.migal_marcador_contacto != 'maestro':
            raise ValidationError('Selecciona un contacto clasificado como Maestro de obra.')
        if maestro.company_id and maestro.company_id != record.company_id:
            raise ValidationError('El maestro debe pertenecer a la misma compañía o ser compartido.')


def huella(order):
    """Detecta cambios simultáneos, de versión o de condiciones sin guardar precios de la IA."""
    data = [order.state, order.active, order.current_revision_id.id, order.partner_id.id,
            order.pricelist_id.id, order.fiscal_position_id.id, order.company_id.id,
            str(order.validity_date), order.migal_maestro_id.id,
            [(l.id, l.product_id.id, l.product_uom_qty, l.product_uom_id.id, l.price_unit,
              l.discount, sorted(l.tax_ids.ids), l.display_type, l.name) for l in order.order_line]]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, default=str).encode()).hexdigest()


def validar_borrador(order):
    autorizar(order.env)
    order.check_access('write')
    if order.company_id != order.env.company:
        raise AccessError('Abre la compañía de esta cotización antes de continuar.')
    if order.state not in ('draft', 'sent') or not order.active or order.current_revision_id:
        raise UserError('Los cambios requieren una cotización abierta y vigente. Usa el flujo de revisión del documento.')
    if order.migal_solicitud_activa:
        raise UserError('Hay una solicitud activa: termina su revisión antes de modificar los productos.')


class Venta(models.Model):
    _inherit = 'sale.order'

    migal_maestro_id = fields.Many2one('res.partner', string='Maestro / referido por', tracking=True,
        domain="[('migal_marcador_contacto','=','maestro')]", check_company=True,
        help='Referencia confirmada de esta operación. No atribuye otras compras del cliente.')
    migal_motivo_no_cierre = fields.Selection(MOTIVOS, string='Motivo registrado', tracking=True, copy=False)
    migal_detalle_no_cierre = fields.Text('Detalle del motivo', tracking=True, copy=False)
    migal_fecha_no_cierre = fields.Date('Fecha del motivo', copy=False, readonly=True)
    migal_producto_faltante_ids = fields.Many2many('product.product', 'migal_venta_producto_faltante_rel',
        string='Productos que faltaron', copy=False)
    migal_seguimiento_cerrado = fields.Boolean('No continuar seguimiento', tracking=True, copy=False)
    migal_seguimiento_ids = fields.One2many('migal.venta.seguimiento', 'order_id')
    migal_ultimo_contacto = fields.Datetime(compute='_compute_migal_ultimo_contacto', string='Último contacto registrado')

    @api.depends('migal_seguimiento_ids.fecha_contacto')
    def _compute_migal_ultimo_contacto(self):
        for order in self:
            fechas = order.migal_seguimiento_ids.mapped('fecha_contacto')
            order.migal_ultimo_contacto = max(filter(None, fechas), default=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('migal_motivo_no_cierre'):
                vals['migal_fecha_no_cierre'] = fields.Date.context_today(self)
        return super().create(vals_list)

    @api.constrains('migal_maestro_id', 'company_id')
    def _check_migal_maestro(self):
        for order in self:
            validar_maestro(order, order.migal_maestro_id)

    def write(self, vals):
        vals = dict(vals)
        if 'migal_maestro_id' in vals and any(o.state not in ('draft', 'sent') for o in self):
            autorizar(self.env, gerente=True)
        if vals.get('migal_motivo_no_cierre'):
            vals['migal_fecha_no_cierre'] = fields.Date.context_today(self)
        elif 'migal_motivo_no_cierre' in vals:
            vals.update(migal_fecha_no_cierre=False, migal_producto_faltante_ids=[Command.clear()])
        return super().write(vals)

    def action_migal_contexto_comercial(self):
        self.ensure_one()
        autorizar(self.env)
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': 'Maestro y seguimiento',
            'res_model': 'migal.venta.contexto.wizard', 'views': [(False, 'form')], 'target': 'new',
            'context': {'default_order_id': self.id, 'default_maestro_id': self.migal_maestro_id.id,
                        'default_motivo': self.migal_motivo_no_cierre,
                        'default_detalle': self.migal_detalle_no_cierre,
                        'default_producto_ids': [Command.set(self.migal_producto_faltante_ids.ids)],
                        'default_cerrar': self.migal_seguimiento_cerrado}}


class Pos(models.Model):
    _inherit = 'pos.order'
    migal_maestro_id = fields.Many2one('res.partner', string='Maestro / referido por',
        domain="[('migal_marcador_contacto','=','maestro')]", check_company=True, copy=False)

    @api.constrains('migal_maestro_id', 'company_id', 'partner_id')
    def _check_migal_referencia(self):
        for order in self:
            validar_maestro(order, order.migal_maestro_id)
            if order.migal_maestro_id and not order.partner_id:
                raise ValidationError('Identifica al cliente antes de atribuir una compra al maestro.')


class Contexto(models.TransientModel):
    _name = 'migal.venta.contexto.wizard'
    _description = 'Registrar contexto de una operación comercial'
    order_id = fields.Many2one('sale.order', required=True, readonly=True)
    maestro_id = fields.Many2one('res.partner', string='Maestro / referido por', domain="[('migal_marcador_contacto','=','maestro')]")
    motivo = fields.Selection(MOTIVOS, string='¿Por qué no continuó?')
    detalle = fields.Text('Observación del vendedor')
    producto_ids = fields.Many2many('product.product', string='Productos que faltaron')
    cerrar = fields.Boolean('No continuar seguimiento')

    def action_guardar(self):
        self.ensure_one()
        autorizar(self.env)
        order = self.order_id
        order.check_access('write')
        if order.company_id != self.env.company or order.current_revision_id:
            raise UserError('Registra el contexto en la revisión vigente y en su compañía.')
        if self.motivo == 'stock' and not self.producto_ids:
            raise UserError('Indica los productos que faltaron; no se deducen del stock actual.')
        if self.producto_ids - order.order_line.product_id:
            raise UserError('Los faltantes deben pertenecer a esta cotización.')
        vals = {'migal_motivo_no_cierre': self.motivo, 'migal_detalle_no_cierre': self.detalle,
                'migal_producto_faltante_ids': [Command.set(self.producto_ids.ids if self.motivo == 'stock' else [])],
                'migal_seguimiento_cerrado': self.cerrar}
        if self.maestro_id != order.migal_maestro_id:
            vals['migal_maestro_id'] = self.maestro_id.id
        order.write(vals)
        return {'type': 'ir.actions.act_window_close'}


class Seguimiento(models.Model):
    _name = 'migal.venta.seguimiento'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Borrador individual de seguimiento comercial'
    _order = 'create_date desc, id desc'
    name = fields.Char(required=True)
    order_id = fields.Many2one('sale.order', required=True, ondelete='cascade', check_company=True)
    company_id = fields.Many2one(related='order_id.company_id', store=True)
    user_id = fields.Many2one('res.users', default=lambda s: s.env.user, required=True)
    destinatario_id = fields.Many2one('res.partner', required=True, string='Persona a contactar')
    mensaje = fields.Text(required=True, string='Borrador editable')
    fundamento = fields.Text(readonly=True)
    state = fields.Selection([('draft', 'Por revisar'), ('agendado', 'Actividad programada'),
                              ('contactado', 'Contacto realizado'), ('descartado', 'Descartado')], default='draft', readonly=True)
    fecha_contacto = fields.Datetime(readonly=True)
    fecha_actividad = fields.Date(default=fields.Date.context_today, string='Fecha de seguimiento')
    resultado_contacto = fields.Text('Resultado de la conversación')
    activity_id = fields.Many2one('mail.activity', readonly=True, ondelete='set null')

    def write(self, vals):
        autorizar(self.env)
        if any(s.state in ('contactado', 'descartado') for s in self):
            raise AccessError('El seguimiento cerrado conserva su historial.')
        if 'destinatario_id' in vals:
            for s in self:
                if s.state != 'draft' or vals['destinatario_id'] not in (s.order_id.partner_id | s.order_id.migal_maestro_id).ids:
                    raise UserError('Selecciona al cliente o maestro de esta operación en un borrador.')
        if set(vals) & {'state', 'fecha_contacto', 'activity_id', 'fundamento', 'order_id', 'user_id'}:
            raise AccessError('Los datos del seguimiento se actualizan mediante sus acciones.')
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        autorizar(self.env)
        for vals in vals_list:
            if vals.get('state', 'draft') != 'draft' or vals.get('fecha_contacto') or vals.get('activity_id'):
                raise AccessError('El seguimiento comienza como borrador.')
            vals['user_id'] = self.env.uid
            order = self.env['sale.order'].browse(vals['order_id'])
            order.check_access('read')
            if order.company_id != self.env.company:
                raise AccessError('La operación pertenece a otra compañía.')
            target = self.env['res.partner'].browse(vals['destinatario_id'])
            if target not in (order.partner_id | order.migal_maestro_id):
                raise UserError('Elige al cliente o al maestro registrado en esta operación.')
        return super().create(vals_list)

    def _validar_accion(self):
        self.ensure_one()
        autorizar(self.env)
        self.check_access('write')
        self.order_id.check_access('read')
        if self.company_id != self.env.company:
            raise AccessError('Selecciona la compañía de esta operación.')

    def action_agendar(self):
        self._validar_accion()
        if self.state != 'draft':
            raise UserError('La propuesta ya fue atendida.')
        if not self.fecha_actividad or self.fecha_actividad < fields.Date.context_today(self):
            raise UserError('Selecciona una fecha de seguimiento desde hoy.')
        if self.order_id.state == 'sale' or self.order_id.current_revision_id or self.order_id.migal_seguimiento_cerrado:
            raise UserError('Esta cotización ya cerró su seguimiento o tiene una revisión posterior.')
        activity = self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('sale.order'), 'res_id': self.order_id.id,
            'activity_type_id': self.env.ref('mail.mail_activity_data_call').id,
            'summary': 'Seguimiento comercial · ' + self.destinatario_id.display_name,
            'note': str(Markup('<p>%s</p>') % escape(self.mensaje)),
            'date_deadline': self.fecha_actividad, 'user_id': self.env.uid})
        super().write({'activity_id': activity.id, 'state': 'agendado'})
        return {'type': 'ir.actions.act_window_close'}

    def action_contactado(self):
        self._validar_accion()
        if self.state not in ('draft', 'agendado') or not (self.resultado_contacto or '').strip():
            raise UserError('Registra el resultado del contacto antes de marcarlo como realizado.')
        if self.activity_id and self.activity_id.exists():
            self.activity_id.action_feedback(feedback=escape(self.resultado_contacto))
        super().write({'state': 'contactado', 'fecha_contacto': fields.Datetime.now()})
        return {'type': 'ir.actions.act_window_close'}

    def action_descartar(self):
        self._validar_accion()
        if self.state == 'contactado':
            raise UserError('El contacto realizado conserva su historial.')
        if self.activity_id:
            self.activity_id.unlink()
        super().write({'state': 'descartado'})
        return {'type': 'ir.actions.act_window_close'}


class Recepcion(models.Model):
    _name = 'migal.venta.recepcion.aviso'
    _description = 'Recepción real para revisión de cotizaciones'
    picking_id = fields.Many2one('stock.picking', required=True, ondelete='cascade', check_company=True)
    company_id = fields.Many2one(related='picking_id.company_id', store=True)
    producto_ids = fields.Many2many('product.product')
    fecha = fields.Datetime(readonly=True)
    _picking_unico = models.Constraint('unique(picking_id)', 'Esta recepción ya fue registrada.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            picking = self.env['stock.picking'].browse(vals['picking_id'])
            picking.check_access('read')
            if picking.company_id != self.env.company or picking.state != 'done' or picking.picking_type_code != 'incoming':
                raise UserError('Solo se consideran recepciones entrantes validadas de esta compañía.')
            vals.update(producto_ids=[Command.set(picking.move_ids.filtered(lambda m: m.quantity > 0).product_id.ids)],
                        fecha=picking.date_done)
        return super().create(vals_list)
