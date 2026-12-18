from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDescuentosVenta(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.igv = cls.env['account.tax'].create({
            'name': '[PRUEBA] IGV 18%',
            'amount': 18,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
            'price_include_override': 'tax_excluded',
            'company_id': cls.env.company.id,
        })
        cls.cliente = cls.env['res.partner'].create({'name': '[PRUEBA] Cliente descuento'})
        cls.producto = cls.env['product.product'].create({
            'name': '[PRUEBA] Producto descuento',
            'taxes_id': [fields.Command.set(cls.igv.ids)],
        })

    def _crear_venta(self):
        return self.env['sale.order'].create({
            'partner_id': self.cliente.id,
            'order_line': [fields.Command.create({
                'product_id': self.producto.id,
                'product_uom_qty': 1000,
                'price_unit': 5.5,
                'tax_ids': [fields.Command.set(self.igv.ids)],
            })],
        })

    def _aplicar(self, venta, tipo, **valores):
        self.env['sale.order.discount'].create({
            'sale_order_id': venta.id, 'discount_type': tipo, **valores,
        }).action_apply_discount()
        return venta.order_line.filtered(lambda linea: linea._is_global_discount())

    def test_importe_fijo_sin_igv_y_fila_borrable(self):
        venta = self._crear_venta()
        producto = venta.order_line
        self.assertAlmostEqual(venta.amount_total, 6490)
        descuento = self._aplicar(venta, 'amount', discount_amount=500)
        self.assertEqual(len(descuento), 1)
        self.assertFalse(descuento.tax_ids)
        self.assertAlmostEqual(descuento.price_unit, -500)
        self.assertAlmostEqual(venta.amount_total, 5990)
        self.assertEqual(producto.tax_ids, self.igv)
        self.assertAlmostEqual(venta.amount_tax, 990)
        for valores in ({'product_uom_qty': 2}, {'price_unit': -20},
                        {'tax_ids': [fields.Command.set(self.igv.ids)]}):
            with self.assertRaises(UserError):
                descuento.write(valores)
        descuento.unlink()
        self.assertAlmostEqual(venta.amount_total, 6490)
        producto.write({'product_uom_qty': 2})

    def test_descuento_global_porcentual(self):
        venta = self._crear_venta()
        descuento = self._aplicar(venta, 'so_discount', discount_percentage=0.1)
        self.assertEqual(len(descuento), 1)
        self.assertFalse(descuento.tax_ids)
        self.assertAlmostEqual(descuento.price_unit, -649)
        self.assertAlmostEqual(venta.amount_total, 5841)
        self.assertAlmostEqual(venta.amount_tax, 990)

    def test_descuento_por_producto_conserva_igv(self):
        venta = self._crear_venta()
        self._aplicar(venta, 'sol_discount', discount_percentage=0.1)
        self.assertEqual(venta.order_line.tax_ids, self.igv)
        self.assertFalse(venta.order_line.migal_descuento_fijo)
        self.assertAlmostEqual(venta.amount_total, 5841)

    def test_vista_bloquea_solo_campos_de_descuento(self):
        arch, _view = self.env['sale.order']._get_view(
            self.env.ref('sale.view_order_form').id, 'form')
        lista = arch.xpath("//field[@name='order_line']/list")
        self.assertTrue(lista)
        self.assertTrue(lista[0].xpath("./field[@name='migal_descuento_fijo']"))
        self.assertIn('migal_descuento_fijo', lista[0].xpath(
            "./field[@name='price_unit']")[0].get('readonly', ''))
