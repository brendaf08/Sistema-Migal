"""Descuentos globales por importe final, sin impuestos en la fila."""

from lxml import etree

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_repr


class DescuentoVenta(models.TransientModel):
    _inherit = 'sale.order.discount'

    def _prepare_global_discount_so_lines(self, base_lines):
        self.ensure_one()
        if not base_lines:
            return []

        # El motor nativo calcula el descuento sobre el total, incluidos los
        # impuestos. Conservamos ese importe al quitar los impuestos de la fila.
        impuestos = self.env['account.tax']
        moneda = self.currency_id
        totales = impuestos._get_tax_totals_summary(
            base_lines, moneda, self.company_id,
        )
        valores = super()._prepare_global_discount_so_lines(base_lines)[0]
        if self.discount_type == 'so_discount':
            precision = self.env['decimal.precision'].precision_get('Discount')
            nombre = self.env._(
                "Discount %(percent)s%%",
                percent=float_repr(self.discount_percentage * 100, precision),
            )
        else:
            nombre = self.env._("Discount")

        valores.update({
            'name': nombre,
            'price_unit': totales['total_amount_currency'],
            'product_uom_qty': 1,
            'tax_ids': [fields.Command.clear()],
            # Conserva la identificación nativa sin arrastrar importes de IGV.
            'extra_tax_data': {
                'computation_key': base_lines[0]['computation_key'],
            },
        })
        return [valores]


class LineaVenta(models.Model):
    _inherit = 'sale.order.line'

    migal_descuento_fijo = fields.Boolean(compute='_compute_migal_descuento_fijo')

    @api.depends('product_id', 'company_id.sale_discount_product_id', 'extra_tax_data')
    def _compute_migal_descuento_fijo(self):
        for linea in self:
            linea.migal_descuento_fijo = bool(
                linea._is_global_discount() or linea._is_discount_line()
            )

    def write(self, vals):
        campos = {
            'product_id', 'product_template_id', 'name', 'product_uom_qty',
            'product_uom_id', 'price_unit', 'discount', 'tax_ids',
            'analytic_distribution', 'customer_lead',
        }
        if campos.intersection(vals):
            for linea in self.filtered('migal_descuento_fijo'):
                for campo in campos.intersection(vals):
                    valor = vals[campo]
                    if campo == 'tax_ids':
                        cambio = self._migal_cambia_impuestos(linea, valor)
                    elif linea._fields[campo].type == 'many2one':
                        cambio = linea[campo].id != (valor or False)
                    else:
                        cambio = linea[campo] != valor
                    if cambio:
                        raise UserError(self.env._(
                            "El descuento es fijo. Elimina la fila y crea otro descuento."
                        ))
        return super().write(vals)

    @api.model
    def _migal_cambia_impuestos(self, linea, comandos):
        actuales = set(linea.tax_ids.ids)
        nuevos = set(actuales)
        for comando in comandos:
            operacion = comando[0]
            if operacion == fields.Command.SET:
                nuevos = set(comando[2])
            elif operacion == fields.Command.CLEAR:
                nuevos.clear()
            elif operacion == fields.Command.LINK:
                nuevos.add(comando[1])
            elif operacion == fields.Command.UNLINK:
                nuevos.discard(comando[1])
            else:
                return True
        return actuales != nuevos


class VentaDescuentos(models.Model):
    _inherit = 'sale.order'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type != 'form':
            return arch, view

        campos = {
            'product_id', 'product_template_id', 'name', 'product_uom_qty',
            'product_uom_id', 'price_unit', 'discount', 'tax_ids',
            'analytic_distribution', 'customer_lead',
        }
        for subvista in arch.xpath("//field[@name='order_line']/list | //field[@name='order_line']/form"):
            if not subvista.xpath("./field[@name='migal_descuento_fijo']"):
                indicador = etree.SubElement(subvista, 'field', name='migal_descuento_fijo')
                indicador.set('column_invisible' if subvista.tag == 'list' else 'invisible', '1')
            for campo in subvista.xpath(".//field[@name]"):
                if campo.get('name') not in campos:
                    continue
                anterior = campo.get('readonly')
                campo.set('readonly', f"({anterior}) or migal_descuento_fijo" if anterior
                          else 'migal_descuento_fijo')
        return arch, view
