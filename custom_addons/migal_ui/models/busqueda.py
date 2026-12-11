"""Búsqueda de contactos por teléfono sin ampliar permisos de lectura."""
import re
from odoo import api, fields, models
from odoo.fields import Domain


class Contacto(models.Model):
    _inherit = 'res.partner'
    migal_telefono_digitos = fields.Char(compute='_compute_migal_telefono_digitos', store=True, index=True)

    @api.depends('phone')
    def _compute_migal_telefono_digitos(self):
        for partner in self:
            partner.migal_telefono_digitos = re.sub(r'\D', '', partner.phone or '')

    def _search_display_name(self, operator, value):
        original = super()._search_display_name(operator, value)
        if isinstance(value, str) and operator in ('ilike', 'like', '='):
            digits = re.sub(r'\D', '', value)
            if len(digits) >= 4:
                return Domain.OR([original, Domain('migal_telefono_digitos', 'ilike', digits)])
        return original
