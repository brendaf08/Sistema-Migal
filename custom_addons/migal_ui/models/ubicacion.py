"""Referencia física de mostrador, independiente de las ubicaciones de stock."""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class Mueble(models.Model):
    _name = 'migal.ubicacion.mueble'
    _description = 'Mueble de la tienda'
    _order = 'codigo, name'
    _rec_names_search = ['codigo', 'name']

    codigo = fields.Char('Código', required=True, index=True)
    name = fields.Char('Nombre', required=True)
    active = fields.Boolean('Activo', default=True)

    _codigo_unico = models.Constraint('unique(codigo)', 'Ya existe un mueble con ese código.')

    @api.model
    def _normalizar_codigo(self, codigo):
        codigo = (codigo or '').strip().upper()
        if not codigo:
            raise ValidationError('Indica un código para identificar el mueble.')
        return codigo

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([
            dict(vals, codigo=self._normalizar_codigo(vals.get('codigo'))) for vals in vals_list
        ])

    def write(self, vals):
        if 'codigo' in vals:
            vals = dict(vals, codigo=self._normalizar_codigo(vals['codigo']))
        return super().write(vals)

    @api.depends('codigo', 'name')
    def _compute_display_name(self):
        for mueble in self:
            mueble.display_name = f'{mueble.codigo} — {mueble.name}'


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    migal_mueble_id = fields.Many2one(
        'migal.ubicacion.mueble', string='Mueble / ubicación física',
        ondelete='restrict', index=True,
        help='Lugar donde encontrar el producto en la tienda. No modifica las existencias ni el almacén.',
    )
    migal_mueble_codigo = fields.Char(related='migal_mueble_id.codigo', readonly=True)
    migal_mueble_etiqueta = fields.Char(related='migal_mueble_id.display_name', readonly=True)

    @api.model
    def _load_pos_data_fields(self, config_id):
        return list(dict.fromkeys([
            *super()._load_pos_data_fields(config_id),
            'migal_mueble_codigo', 'migal_mueble_etiqueta',
        ]))
