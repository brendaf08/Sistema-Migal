"""Políticas definidas por Gerencia y propuestas que requieren una decisión humana."""
import hashlib
import math
import json
from datetime import timedelta
from markupsafe import Markup, escape
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


def autorizar(env, gerente=False):
    if not env.user.has_group('sales_team.group_sale_manager' if gerente else 'sales_team.group_sale_salesman'):
        raise AccessError('Se requiere Gerencia.' if gerente else 'Se requiere un rol de Ventas.')


def periodo(dias):
    if isinstance(dias, bool) or not isinstance(dias, int) or not 1 <= dias <= 730:
        raise UserError('Indica un periodo entre 1 y 730 días.')
    return dias


class Beneficio(models.Model):
    _name = 'migal.marketing.beneficio'
    _inherit = ['mail.thread']
    _description = 'Política de beneficios para maestros'
    name = fields.Char(required=True, tracking=True, string='Beneficio definido por Gerencia')
    condiciones = fields.Text(required=True, tracking=True, string='Beneficio y condiciones exactas')
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    desde = fields.Date(required=True, default=fields.Date.context_today)
    hasta = fields.Date(required=True)
    dias = fields.Integer(default=90, required=True, string='Periodo de evaluación (días)')
    min_clientes = fields.Integer(default=0, string='Mínimo de clientes con compra neta positiva')
    min_ventas = fields.Monetary(default=0, string='Mínimo de ventas netas atribuidas')
    intervalo_dias = fields.Integer(default=0, string='Días mínimos para repetir', help='Cero: una sola entrega bajo esta política.')
    state = fields.Selection([('draft', 'En preparación'), ('active', 'Vigente'), ('inactive', 'Retirada')], default='draft', readonly=True, tracking=True)

    def _huella(self):
        self.ensure_one()
        return hashlib.sha256(json.dumps([self.name, self.condiciones, self.company_id.id, str(self.desde),
            str(self.hasta), self.dias, self.min_clientes, self.min_ventas, self.intervalo_dias], default=str).encode()).hexdigest()

    @api.model_create_multi
    def create(self, vals_list):
        autorizar(self.env, gerente=True)
        for vals in vals_list:
            if vals.get('state', 'draft') != 'draft' or vals.get('company_id', self.env.company.id) != self.env.company.id:
                raise AccessError('La política comienza como borrador en la compañía activa.')
        return super().create(vals_list)

    def write(self, vals):
        autorizar(self.env, gerente=True)
        if 'state' in vals or any(p.state != 'draft' for p in self):
            raise AccessError('Una política activada conserva sus condiciones. Retírala y crea otra para modificarlas.')
        return super().write(vals)

    @api.constrains('desde', 'hasta', 'dias', 'min_clientes', 'min_ventas', 'intervalo_dias')
    def _check_condiciones(self):
        for p in self:
            periodo(p.dias)
            if not math.isfinite(p.min_ventas) or p.hasta < p.desde or min(p.min_clientes, p.min_ventas, p.intervalo_dias) < 0:
                raise ValidationError('Revisa las fechas y los mínimos; no se admiten valores negativos.')

    def action_activar(self):
        autorizar(self.env, gerente=True)
        self.check_access('write')
        for p in self:
            if p.company_id != self.env.company or p.state != 'draft' or not p.condiciones.strip() or not (p.min_clientes or p.min_ventas):
                raise UserError('Define el beneficio y al menos un criterio medible positivo antes de activar.')
        super().write({'state': 'active'})
        return True

    def action_retirar(self):
        autorizar(self.env, gerente=True)
        self.check_access('write')
        if any(p.company_id != self.env.company or p.state != 'active' for p in self):
            raise UserError('Solo se retiran políticas activas de esta compañía.')
        super().write({'state': 'inactive'})
        return True


class Propuesta(models.Model):
    _check_company_auto = True
    _name = 'migal.marketing.propuesta'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Propuesta comercial para revisión humana'
    _order = 'create_date desc, id desc'
    name = fields.Char(required=True)
    tipo = fields.Selection([('relacion', 'Contacto con maestro'), ('beneficio', 'Beneficio para maestro'), ('promocion', 'Promoción dirigida')], required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    user_id = fields.Many2one('res.users', required=True, default=lambda s: s.env.user)
    destinatario_id = fields.Many2one('res.partner', required=True, check_company=True, string='Persona a contactar')
    politica_id = fields.Many2one('migal.marketing.beneficio', check_company=True)
    politica_huella = fields.Char(readonly=True)
    producto_ids = fields.Many2many('product.product')
    dias = fields.Integer(required=True, default=90)
    hasta = fields.Date(required=True, string='Propuesta válida hasta')
    mensaje = fields.Text(required=True, string='Mensaje individual para revisar')
    fundamento = fields.Text(readonly=True, string='Datos de Odoo que sustentan la propuesta')
    condiciones = fields.Text(readonly=True, string='Condiciones del beneficio')
    state = fields.Selection([('draft', 'Por revisar'), ('submitted', 'Revisión de Gerencia'), ('approved', 'Aprobada'),
        ('agendado', 'Contacto programado'), ('contactado', 'Contacto realizado'), ('otorgado', 'Beneficio entregado'), ('descartado', 'Descartada')], default='draft', readonly=True, tracking=True)
    approved_by = fields.Many2one('res.users', readonly=True, string='Aprobada por')
    approved_at = fields.Datetime(readonly=True)
    otorgado_at = fields.Datetime(readonly=True, string='Entrega registrada')
    fecha_actividad = fields.Date(default=fields.Date.context_today)
    activity_id = fields.Many2one('mail.activity', readonly=True, ondelete='set null')
    resultado_contacto = fields.Text(string='Resultado / constancia de entrega')

    @api.model_create_multi
    def create(self, vals_list):
        autorizar(self.env)
        for vals in vals_list:
            periodo(vals.get('dias', 90))
            if vals.get('state', 'draft') != 'draft' or any(vals.get(k) for k in ('approved_by', 'approved_at', 'otorgado_at', 'activity_id')):
                raise AccessError('El agente y el usuario solo pueden crear borradores.')
            if vals.get('company_id', self.env.company.id) != self.env.company.id:
                raise AccessError('La propuesta corresponde a la compañía activa.')
            vals['user_id'] = self.env.uid
            person = self.env['res.partner'].browse(vals['destinatario_id'])
            person.check_access('read')
            if vals.get('tipo') in ('beneficio', 'relacion') and person.migal_marcador_contacto != 'maestro':
                raise UserError('Selecciona un contacto clasificado como Maestro de obra.')
            if vals.get('tipo') == 'beneficio':
                policy = self.env['migal.marketing.beneficio'].browse(vals.get('politica_id')).exists()
                policy.check_access('read')
                if not policy or policy.company_id != self.env.company:
                    raise UserError('Elige una política accesible de esta compañía.')
                vals.update(politica_huella=policy._huella(), condiciones=policy.condiciones, dias=policy.dias, hasta=policy.hasta)
        return super().create(vals_list)

    def write(self, vals):
        autorizar(self.env)
        if set(vals) - {'mensaje', 'fecha_actividad', 'resultado_contacto', 'message_follower_ids', 'activity_ids'}:
            raise AccessError('Los hechos y estados se conservan mediante las acciones de la propuesta.')
        if 'mensaje' in vals and any(p.state != 'draft' for p in self):
            raise AccessError('El mensaje revisado se conserva. Prepara otro borrador para cambiarlo.')
        if any(p.state in ('otorgado', 'descartado') or (p.state == 'contactado' and (p.tipo != 'beneficio' or set(vals) != {'resultado_contacto'})) for p in self):
            raise AccessError('La propuesta cerrada conserva su historial.')
        return super().write(vals)

    def _validar(self, gerente=False):
        self.ensure_one()
        autorizar(self.env, gerente)
        self.check_access('write')
        self.destinatario_id.check_access('read')
        if self.company_id != self.env.company:
            raise AccessError('Abre la compañía de esta propuesta.')
        if self.hasta < fields.Date.context_today(self):
            raise UserError('La propuesta venció. Prepara una nueva con datos actuales.')

    def action_solicitar_revision(self):
        self._validar()
        if self.tipo == 'relacion' or self.state != 'draft':
            raise UserError('Este borrador no requiere esta revisión o ya fue atendido.')
        super().write({'state': 'submitted'})
        return True

    def action_aprobar(self):
        self._validar(gerente=True)
        self.env.cr.execute('SELECT id FROM migal_marketing_propuesta WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset(['state'])
        if self.state != 'submitted' or self.tipo == 'relacion':
            raise UserError('Primero envía la propuesta a revisión de Gerencia.')
        agent = self.env['migal.agente.marketing']
        if self.tipo == 'beneficio':
            self.env.cr.execute('SELECT id FROM migal_marketing_beneficio WHERE id=%s FOR UPDATE', [self.politica_id.id])
            self.politica_id.invalidate_recordset()
            if self.politica_id._huella() != self.politica_huella:
                raise UserError('Las condiciones cambiaron. Prepara una propuesta nueva.')
            ok, motivo, _ = agent._evaluar_beneficio(self.destinatario_id, self.politica_id, omitir=self.id)
            if not ok:
                raise UserError(motivo)
        else:
            source = agent._consultar('consultar_baja_rotacion', {'dias': self.dias})
            candidatos = (source.get('datos') or {}).get('productos', [])
            if not self.producto_ids or not source.get('ok') or source.get('simulado') or any(not any(
                    c.get('producto_id') == p.id or c.get('producto') == p.display_name for c in candidatos) for p in self.producto_ids):
                raise UserError('Suministro ya no permite verificar todos los productos de la propuesta. Prepara otra.')
            credit = agent._consultar('consultar_situacion_credito', {'cliente': self.destinatario_id.vat or self.destinatario_id.name})
            if not credit.get('ok') or credit.get('simulado') or (credit.get('datos') or {}).get('excluir') is not False:
                raise UserError('Revisa al destinatario con Cobranzas antes de aprobar esta propuesta.')
        super().write({'state': 'approved', 'approved_by': self.env.uid, 'approved_at': fields.Datetime.now()})
        agent._emitir('EV-057', {'campana': self.name, 'productos': self.producto_ids.mapped('display_name'), 'vigencia': str(self.hasta)})
        return True

    def action_agendar(self):
        self._validar()
        if not ((self.tipo == 'relacion' and self.state == 'draft') or (self.tipo != 'relacion' and self.state == 'approved')):
            raise UserError('Revisa el borrador de contacto o espera la aprobación de Gerencia.')
        if not self.fecha_actividad or self.fecha_actividad < fields.Date.context_today(self) or self.fecha_actividad > self.hasta:
            raise UserError('Elige una fecha desde hoy y dentro de la vigencia.')
        activity = self.env['mail.activity'].create({'res_model_id': self.env['ir.model']._get_id('res.partner'),
            'res_id': self.destinatario_id.id, 'activity_type_id': self.env.ref('mail.mail_activity_data_call').id,
            'summary': self.name, 'note': str(Markup('<p>%s</p>') % escape(self.mensaje)),
            'date_deadline': self.fecha_actividad, 'user_id': self.env.uid})
        super().write({'state': 'agendado', 'activity_id': activity.id})
        return True

    def action_contactado(self):
        self._validar()
        if not (self.resultado_contacto or '').strip() or not (self.state == 'agendado' or (self.tipo == 'relacion' and self.state == 'draft') or self.state == 'approved'):
            raise UserError('Registra el resultado después de revisar la propuesta o contar con su aprobación.')
        if self.activity_id:
            self.activity_id.action_feedback(feedback=escape(self.resultado_contacto))
        super().write({'state': 'contactado'})
        return True

    def action_otorgado(self):
        self._validar(gerente=True)
        if self.tipo != 'beneficio' or self.state not in ('approved', 'agendado', 'contactado') or not self.approved_by or not (self.resultado_contacto or '').strip():
            raise UserError('Se requiere aprobación y constancia de la entrega del beneficio.')
        self.env.cr.execute('SELECT id FROM migal_marketing_beneficio WHERE id=%s FOR UPDATE', [self.politica_id.id])
        ok, motivo, _ = self.env['migal.agente.marketing']._evaluar_beneficio(self.destinatario_id, self.politica_id, omitir=self.id)
        if not ok:
            raise UserError(motivo)
        if self.activity_id:
            self.activity_id.action_feedback(feedback=escape(self.resultado_contacto))
        super().write({'state': 'otorgado', 'otorgado_at': fields.Datetime.now()})
        return True

    def action_descartar(self):
        self.ensure_one()
        autorizar(self.env)
        self.check_access('write')
        if self.state in ('otorgado', 'contactado'):
            raise UserError('El historial realizado no se descarta.')
        if self.activity_id:
            self.activity_id.unlink()
        super().write({'state': 'descartado'})
        return True
