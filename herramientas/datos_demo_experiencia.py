"""Datos sintéticos opcionales. Solo bases migal_demo* o migal_preparacion*.

Ejecutar desde odoo shell después de instalar los módulos y el plan contable.
No crea usuarios ni contraseñas. No borra registros. Una segunda ejecución
conserva exactamente el mismo conjunto de demostración.
"""
from datetime import timedelta
from odoo import Command, fields


MARCA = 'migal_demo.experiencia_1'


def cargar_demo(env):
    if not env.cr.dbname.startswith(('migal_demo', 'migal_preparacion')):
        raise RuntimeError('La carga sintética solo se permite en una base migal_demo* o migal_preparacion*.')
    for nombre in ('migal_ui', 'migal_finanzas'):
        if env['ir.module.module'].search([('name', '=', nombre)], limit=1).state != 'installed':
            raise RuntimeError('Instalar %s antes de cargar datos.' % nombre)
    if not env.company.chart_template:
        raise RuntimeError('Configurar el plan contable de la empresa de demostración antes de cargar datos.')
    if env.company.currency_id != env.ref('base.PEN'):
        raise RuntimeError('El conjunto de demostración utiliza soles; configurar PEN en esta base de prueba.')
    parametros = env['ir.config_parameter'].sudo()
    clave = '%s.%s' % (MARCA, env.company.id)
    if parametros.get_param(clave):
        print('El conjunto de demostración ya existe; no se duplican registros.')
        return
    if env['sale.order'].search_count([('client_order_ref', 'like', 'MIGAL-EXP/%'), ('company_id', '=', env.company.id)]):
        raise RuntimeError('Existen escenarios con este prefijo sin la marca de carga; revisar la base antes de continuar.')
    with env.cr.savepoint():
        hoy = fields.Date.context_today(env.user)
        tag = '[PRUEBA] '
        warehouse = env['stock.warehouse'].search([('company_id', '=', env.company.id)], limit=1)
        if not warehouse:
            raise RuntimeError('Falta un almacén para la compañía de demostración.')
        impuesto = env['account.tax'].search([('company_id', '=', env.company.id),
            ('type_tax_use', '=', 'sale'), ('amount_type', '=', 'percent'), ('amount', '=', 18)]).filtered(lambda tax: not tax.price_include)[:1]
        if not impuesto:
            raise RuntimeError('El escenario requiere un impuesto de venta de 18% de la empresa de demostración.')
        pendiente = env['account.account'].create({'name': tag + 'Cobros y pagos demo',
            'code': 'MEXP9001', 'account_type': 'asset_current', 'reconcile': True})
        caja = env['account.account'].create({'name': tag + 'Caja demo experiencia',
            'code': 'MEXP9002', 'account_type': 'asset_cash', 'reconcile': True})
        journal = env['account.journal'].create({'name': tag + 'Caja experiencia', 'code': 'MEXP',
            'type': 'cash', 'default_account_id': caja.id})
        entrada = journal.inbound_payment_method_line_ids[:1]
        salida = journal.outbound_payment_method_line_ids[:1]
        entrada.payment_account_id = pendiente
        salida.payment_account_id = pendiente
        medio = env['migal.medio.pago'].create({'name': tag + 'Efectivo experiencia',
            'company_id': env.company.id, 'journal_id': journal.id,
            'entrada_id': entrada.id, 'salida_id': salida.id})
        ciudad = {'city': 'Lima', 'country_id': env.ref('base.pe').id, 'company_id': env.company.id}
        cliente = env['res.partner'].create(dict(ciudad, name=tag + 'Daniela Torres Demo', customer_rank=1))
        constructora = env['res.partner'].create(dict(ciudad,
            name=tag + 'Constructora Costa Demo', is_company=True, customer_rank=1))
        proveedor = env['res.partner'].create(dict(ciudad,
            name=tag + 'Distribuidora Materiales Demo', is_company=True, supplier_rank=1))
        acero_proveedor = env['res.partner'].create(dict(ciudad,
            name=tag + 'Aceros del Valle Demo', is_company=True, supplier_rank=1))
        lista = env['product.pricelist'].create({'name': tag + 'Precios experiencia',
            'currency_id': env.company.currency_id.id, 'company_id': env.company.id})
        productos = {}
        for codigo, nombre, precio, costo, stock in (
                ('PVC', 'Tubo PVC agua 1/2 pulgada de 5 m', 12, 8.5, 30),
                ('CLA', 'Clavo para madera de 3 pulgadas por kg', 6, 4, 40),
                ('CEM', 'Cemento Tipo I bolsa de 42.5 kg', 29, 22, 15),
                ('ACE', 'Barra corrugada 1/2 pulgada de 9 m', 32.5, 24, 0)):
            producto = env['product.product'].create({'name': tag + nombre,
                'default_code': 'MEXP-' + codigo, 'is_storable': True, 'company_id': env.company.id,
                'uom_id': env.ref('uom.product_uom_kgm' if codigo == 'CLA' else 'uom.product_uom_unit').id,
                'list_price': precio, 'standard_price': costo, 'taxes_id': [Command.set(impuesto.ids)]})
            productos[codigo] = producto
            if stock:
                env['stock.quant']._update_available_quantity(producto, warehouse.lot_stock_id, stock)

        def venta(numero, comprador, items, confirmar=False):
            order = env['sale.order'].create({'partner_id': comprador.id, 'warehouse_id': warehouse.id,
                'client_order_ref': 'MIGAL-EXP/%02d' % numero, 'pricelist_id': lista.id,
                'note': tag + 'Escenario sintético; comprobantes y dinero de demostración.',
                'order_line': [Command.create({'product_id': productos[codigo].id,
                    'product_uom_qty': qty, 'price_unit': productos[codigo].list_price,
                    'tax_ids': [Command.set(impuesto.ids)]}) for codigo, qty in items]})
            if confirmar:
                order.action_confirm()
            return order

        def cobro(order, amount):
            env['migal.venta.cobro.wizard'].create({'order_id': order.id,
                'amount': amount, 'date': hoy, 'medio_id': medio.id}).action_registrar()

        cotizacion = venta(1, cliente, [('PVC', 6), ('CLA', 2)])
        mostrador = venta(2, cliente, [('CEM', 4)], True)
        cobro(mostrador, mostrador.amount_total)
        for picking in mostrador.picking_ids:
            picking.action_assign()
            for move in picking.move_ids:
                move.quantity = move.product_uom_qty
                move.picked = True
            picking.button_validate()
            if picking.state != 'done':
                raise RuntimeError('La entrega de demostración requiere revisión; no se guarda una carga incompleta.')
        abastecer = venta(3, constructora, [('ACE', 60)], True)
        abastecer.migal_fecha_vencimiento = hoy + timedelta(days=7)
        cobro(abastecer, abastecer.currency_id.round(abastecer.amount_total * .9))
        env['migal.venta.comprobante.wizard'].create({'order_id': abastecer.id,
            'status': 'invoice', 'code': 'PRUEBA-EXP-F001-000001'}).action_registrar()
        credito = venta(4, constructora, [('PVC', 10)], True)
        credito.migal_fecha_vencimiento = hoy + timedelta(days=7)
        for seller, codigo, qty, costo, confirmar in (
                (acero_proveedor, 'ACE', 60, 24, True),
                (proveedor, 'PVC', 80, 8.5, False)):
            compra = env['purchase.order'].create({'partner_id': seller.id,
                'partner_ref': tag + 'MIGAL-EXP-' + codigo, 'currency_id': env.company.currency_id.id,
                'order_line': [Command.create({'product_id': productos[codigo].id,
                    'product_qty': qty, 'price_unit': costo,
                    'date_planned': fields.Datetime.now() + timedelta(days=3)})]})
            if confirmar:
                compra.button_confirm()
                compra.migal_fecha_pago = hoy + timedelta(days=10)
        parametros.set_param(clave, '1')
    env.cr.commit()
    print('Datos sintéticos creados: cotización %s; venta entregada y cobrada %s; '
          'venta sin stock con 90%% pagado %s; venta a crédito %s; 2 proveedores y 2 compras.' % (
              cotizacion.name, mostrador.name, abastecer.name, credito.name))


if 'env' in globals():
    cargar_demo(env)
else:
    raise SystemExit('Ejecutar desde el shell de Odoo.')
