from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class PreferenciasUsuario(models.Model):
    _inherit = 'res.users'

    migal_vistas_preferidas = fields.Json(default=dict, copy=False)

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['migal_vistas_preferidas']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['migal_vistas_preferidas']


class AccionesLista(models.Model):
    _inherit = 'ir.actions.act_window'

    @api.depends('view_ids.view_id', 'view_ids.view_mode', 'view_ids.sequence', 'view_mode', 'view_id')
    @api.depends_context('uid')
    def _compute_views(self):
        super()._compute_views()
        for action in self:
            # Los formularios directos y asistentes conservan su recorrido original.
            if not action.res_id and action.target != 'new' and action.views:
                views = list(action.views)
                preference = action._migal_preferencia()
                preferred = preference.get('default') or ('kanban' if action.res_model == 'pos.config' else 'list')
                action.views = [v for v in views if v[1] == preferred] + [v for v in views if v[1] != preferred]

    def _migal_preferencia(self):
        self.ensure_one()
        preferences = self.env.user.migal_vistas_preferidas or {}
        value = preferences.get(str(self.id), {}) if isinstance(preferences, dict) else {}
        return value if isinstance(value, dict) else {}

    def migal_configuracion_vistas(self):
        action = self._migal_accion_accesible()
        available = [mode for _, mode in action.views if mode != 'form']
        preference = self._migal_preferencia()
        default = preference.get('default')
        if default not in available:
            default = available[0] if available else False
        hidden = preference.get('hidden', [])
        hidden = hidden if isinstance(hidden, list) else []
        return {'default': default, 'hidden': [mode for mode in hidden if mode in available and mode != default]}

    def migal_guardar_vistas(self, default, hidden):
        action = self._migal_accion_accesible()
        available = {mode for _, mode in action.views if mode != 'form'}
        if not isinstance(default, str) or default not in available or not isinstance(hidden, list) or any(not isinstance(mode, str) or mode not in available for mode in hidden) or default in hidden:
            raise ValidationError('La vista inicial debe estar disponible y visible.')
        preferences = self.env.user.migal_vistas_preferidas or {}
        preferences = dict(preferences) if isinstance(preferences, dict) else {}
        preferences[str(self.id)] = {'default': default, 'hidden': list(dict.fromkeys(hidden))}
        self.env.user.write({'migal_vistas_preferidas': preferences})
        self.invalidate_recordset(['views'])
        return True

    def _migal_accion_accesible(self):
        self.ensure_one()
        if not self.env.user._is_internal():
            raise AccessError('Solo los usuarios internos pueden personalizar vistas.')
        # Odoo reserva ir.actions.act_window a administradores. Solo leemos los
        # metadatos de la acción; los permisos del modelo se verifican sin sudo.
        action = self.sudo().exists()
        action.ensure_one()
        self.env[action.res_model].check_access('read')
        return action
