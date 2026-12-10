from odoo import models, Command
from odoo.exceptions import UserError
from odoo.addons.migal_ocr.lib import matcher
from .comercial import huella, validar_borrador
from .cambios import Linea


def linea_nueva(order, product, cantidad):
    return order.env['sale.order.line'].new({'order_id': order.id, 'product_id': product.id,
                                           'product_uom_qty': cantidad})


class Propuestas(models.AbstractModel):
    _inherit = 'migal.agente.ventas'

    def _producto_cambio(self, referencia):
        if not isinstance(referencia, str) or not referencia.strip() or len(referencia) > 120:
            raise UserError('Indica un producto con su código exacto o ID como texto.')
        referencia = referencia.strip()
        Product = self.env['product.product']
        domain = [('sale_ok', '=', True), ('company_id', 'in', [False, self.env.company.id])]
        if referencia.isdigit():
            result = Product.search(domain + [('id', '=', int(referencia))], limit=2)
        else:
            result = Product.search(domain + [('default_code', '=ilike', referencia)], limit=2)
            if not result:
                result = Product.search(domain + [('name', '=ilike', referencia)], limit=2)
        if len(result) == 1:
            return result, None
        # El fuzzy orienta; una coincidencia aproximada nunca decide la sustitución por sí sola.
        products = Product.search(domain)
        catalogo = matcher.preparar_catalogo([(p.id, p.display_name) for p in products])
        opciones = matcher.coincidencias(referencia, catalogo)[:5]
        names = {p.id: p for p in products}
        return Product.browse(), self._resultado(False, 'ambiguo', 'Elegir producto',
            'Indica el código exacto o ID de una alternativa. No se creó ni aplicó una propuesta.',
            datos={'tabla': {'columnas': ['ID', 'Código', 'Producto', 'Coincidencia'], 'filas': [
                [c.producto_id, names[c.producto_id].default_code or '', names[c.producto_id].display_name,
                 round(c.confianza * 100)] for c in opciones]}})

    def preparar_cambios_cotizacion(self, cotizacion, cambios):
        order, vigente, error = self._buscar_cotizacion(cotizacion)
        if error:
            return self._resultado(False, 'error', 'Identificar cotización', error)
        validar_borrador(order)
        if not isinstance(cambios, list) or not 1 <= len(cambios) <= 20:
            raise UserError('Indica entre 1 y 20 cambios en una lista.')
        vals, tocadas, total = [], set(), order.amount_total
        for item in cambios:
            if not isinstance(item, dict) or set(item) - {'accion', 'linea_id', 'producto', 'cantidad'}:
                raise UserError('Los cambios solo admiten acción, línea, producto y cantidad; no precios ni descuentos.')
            accion = item.get('accion')
            if accion not in ('cantidad', 'agregar', 'quitar', 'sustituir'):
                raise UserError('Acción no válida para una propuesta de cambios.')
            line = self.env['sale.order.line'].browse()
            if accion != 'agregar':
                lid = item.get('linea_id')
                if isinstance(lid, bool) or not isinstance(lid, int) or lid in tocadas:
                    raise UserError('Identifica una sola vez cada línea a modificar. Puedes obtener sus IDs con la revisión comercial.')
                line = order.order_line.filtered(lambda l: l.id == lid and not l.display_type and l.product_id)
                if len(line) != 1:
                    raise UserError('La línea no pertenece a esta cotización.')
                tocadas.add(lid)
            qty = 0 if accion == 'quitar' else Linea._cantidad(item.get('cantidad'))
            if accion in ('agregar', 'sustituir'):
                product, error = self._producto_cambio(item.get('producto'))
                if error:
                    return error
                estimada = linea_nueva(order, product, qty)
                importe = estimada.price_total
            elif accion == 'cantidad':
                product = line.product_id
                # Conserva el precio y descuento negociados; solo cambia la cantidad solicitada.
                estimada = self.env['sale.order.line'].new({'order_id': order.id, 'product_id': product.id,
                    'product_uom_id': line.product_uom_id.id, 'product_uom_qty': qty, 'price_unit': line.price_unit,
                    'discount': line.discount, 'tax_ids': [Command.set(line.tax_ids.ids)]})
                importe = estimada.price_total
            else:
                product, importe = line.product_id, 0
            total += importe - (line.price_total if line else 0)
            antes = '%g %s · %s · %.2f' % (line.product_uom_qty, line.product_uom_id.name, line.product_id.display_name, line.price_total) if line else 'Sin línea'
            despues = 'Retirar línea' if accion == 'quitar' else '%g · %s · %.2f %s' % (qty, product.display_name, importe, order.currency_id.name)
            vals.append(Command.create({'order_line_id': line.id, 'accion': accion, 'product_id': product.id,
                                         'cantidad': qty, 'antes': antes, 'despues': despues}))
        proposal = self.env['migal.venta.cambios'].create({'name': 'Cambios de ' + order.name,
            'order_id': order.id, 'snapshot': huella(order), 'linea_ids': vals,
            'importe_anterior': order.amount_total, 'importe_propuesto': order.currency_id.round(total)})
        return self._resultado(True, 'ok', 'Cambios preparados para revisión',
            'Propuesta %s: total anterior %.2f; previsto %.2f %s. Abre la propuesta desde el agente para revisar y aplicar.' % (
                proposal.id, order.amount_total, proposal.importe_propuesto, order.currency_id.name),
            datos={'propuesta_id': proposal.id, 'aplicado': False, 'tabla': {'columnas': ['Antes', 'Propuesto'],
                   'filas': [[l.antes, l.despues] for l in proposal.linea_ids]}}, res=proposal,
            avisos=['La cotización permanece intacta hasta la revisión humana. Las cantidades conservan el precio negociado; los productos nuevos usan la tarifa vigente.'])
