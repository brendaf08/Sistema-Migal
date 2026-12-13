from datetime import timedelta
from odoo import Command, fields
from odoo.tests import new_test_user, tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError, AccessError


@tagged('post_install','-at_install','migal_finanzas')
class TestFinanzasComerciales(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= (cls.env.ref('sales_team.group_sale_manager')
            | cls.env.ref('purchase.group_purchase_manager') | cls.env.ref('stock.group_stock_manager'))
        cls.fco=new_test_user(cls.env,login='test_finanzas_migal',groups='account.group_account_invoice')
        cls.sin_rol=new_test_user(cls.env,login='test_finanzas_sin_rol',groups='base.group_user')
        cls.cliente=cls.partner_a.copy({'name':'[PRUEBA] Finanzas cliente'})
        cls.producto=cls.env['product.product'].create({'name':'[PRUEBA] Servicio financiero','type':'service','list_price':100,'taxes_id':[Command.clear()]})
        cls.orden=cls.env['sale.order'].create({'partner_id':cls.cliente.id,'order_line':[Command.create({
            'product_id':cls.producto.id,'price_unit':100,'product_uom_qty':1,'tax_ids':[Command.clear()]})]})
        cls.orden.action_confirm()
        cls.medio=cls.env['migal.medio.pago'].search([('company_id','=',cls.env.company.id)],limit=1)
        if not cls.medio:
            pendiente=cls.env['account.account'].create({'name':'[PRUEBA] Cobros pendientes','code':'MGT9001','account_type':'asset_current','reconcile':True})
            caja=cls.env['account.account'].create({'name':'[PRUEBA] Caja','code':'MGT9002','account_type':'asset_cash','reconcile':True})
            journal=cls.env['account.journal'].create({'name':'[PRUEBA] Caja test','code':'MGT01','type':'cash','default_account_id':caja.id})
            method=journal.inbound_payment_method_line_ids[:1]
            method.payment_account_id=pendiente
            cls.medio=cls.env['migal.medio.pago'].create({'name':'[PRUEBA] Efectivo','journal_id':journal.id,'entrada_id':method.id})
        salida = cls.medio.journal_id.outbound_payment_method_line_ids[:1]
        salida.payment_account_id = cls.medio.entrada_id.payment_account_id
        cls.medio.salida_id = salida

    def saldo(self):
        return self.env['migal.agente.tool.estado.cuenta'].with_user(self.fco).generar(self.cliente.name)['datos']['total_pendiente']

    def cobrar(self,amount):
        w=self.env['migal.venta.cobro.wizard'].with_user(self.fco).create({'order_id':self.orden.id,
            'amount':amount,'medio_id':self.medio.id,'date':fields.Date.today()})
        w.action_registrar()
        return w

    def test_vendedor_lee_limite_de_credito_pero_no_la_deuda(self):
        ven=new_test_user(self.env,login='test_finanzas_vendedor',groups='sales_team.group_sale_salesman')
        self.cliente.credit_limit=1500.0
        cliente=self.cliente.with_user(ven)
        self.assertEqual(cliente.credit_limit,1500.0)
        with self.assertRaises(AccessError):
            cliente.credit

    def test_deuda_sin_factura_y_abonos(self):
        self.assertFalse(self.orden.invoice_ids)
        self.assertAlmostEqual(self.saldo(),100)
        self.cobrar(30)
        self.assertAlmostEqual(self.saldo(),70)
        self.cobrar(70)
        self.assertAlmostEqual(self.saldo(),0)
        self.assertAlmostEqual(self.orden.migal_saldo_cobro,0)

    def test_reintento_no_duplica(self):
        w=self.cobrar(30)
        pago=w.payment_id
        w.action_registrar()
        self.assertEqual(w.payment_id,pago)
        self.assertAlmostEqual(self.saldo(),70)

    def test_sobrepago_rechazado(self):
        with self.assertRaises(UserError), self.env.cr.savepoint(): self.cobrar(101)
        self.assertAlmostEqual(self.saldo(),100)

    def test_fecha_futura_rechazada(self):
        with self.assertRaises(UserError), self.env.cr.savepoint():
            w=self.env['migal.venta.cobro.wizard'].with_user(self.fco).create({'order_id':self.orden.id,'amount':10,
                'medio_id':self.medio.id,'date':fields.Date.today()+timedelta(days=1)})
            w.action_registrar()

    def test_estado_cuenta_sin_rol(self):
        with self.assertRaises(AccessError):
            self.env['migal.agente.tool.estado.cuenta'].with_user(self.sin_rol).generar(self.cliente.name)

    def test_vencimiento_exige_fecha_acordada(self):
        self.orden.date_order=fields.Datetime.now()-timedelta(days=50)
        d=self.env['migal.finanzas'].with_user(self.fco)._situacion(self.cliente)
        self.assertEqual(d['deuda_vencida'],0)
        self.orden.migal_fecha_vencimiento=fields.Date.today()-timedelta(days=3)
        self.assertAlmostEqual(self.env['migal.finanzas'].with_user(self.fco)._situacion(self.cliente)['deuda_vencida'],100)

    def test_anticipo_se_aplica_sin_nuevo_pago(self):
        antes=self.env['migal.agente.cobranzas'].with_user(self.fco).resumen_cartera()['datos']['por_cobrar']
        pago=self.env['account.payment'].create({'partner_id':self.cliente.id,'partner_type':'customer','payment_type':'inbound',
            'amount':20,'journal_id':self.medio.journal_id.id,'payment_method_line_id':self.medio.entrada_id.id,'date':fields.Date.today()})
        pago.action_post()
        self.assertAlmostEqual(self.saldo(),80)
        despues=self.env['migal.agente.cobranzas'].with_user(self.fco).resumen_cartera()['datos']['por_cobrar']
        self.assertAlmostEqual(antes-despues,20)
        self.env['migal.anticipo.aplicar'].with_user(self.fco).create({'payment_id':pago.id,'order_id':self.orden.id}).action_aplicar()
        self.assertAlmostEqual(self.saldo(),80)
        self.assertEqual(pago.migal_orden_cobro_id,self.orden)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.env['migal.anticipo.aplicar'].with_user(self.fco).create({'payment_id':pago.id,'order_id':self.orden.id}).action_aplicar()

    def test_cancelacion_con_cobro_informa_credito(self):
        self.cobrar(30)
        self.orden.action_cancel()
        self.assertAlmostEqual(self.saldo(),-30)
        self.assertAlmostEqual(self.env['migal.finanzas'].with_user(self.fco)._situacion(self.cliente)['saldo_a_favor'],30)

    def test_marketing_no_recibe_montos_en_respuesta(self):
        r=self.env['migal.agente'].with_user(self.fco).consultar('marketing','consultar_situacion_credito',{'cliente':self.cliente.name})
        self.assertTrue(r['ok'])
        self.assertEqual(set(r['datos']),{'cliente','excluir'})
        self.assertNotIn('para_llm',r)
        self.assertNotIn('100.00',r['mensaje'])

    def test_pago_proveedor_reduce_compromiso(self):
        proveedor=self.cliente.copy({'name':'[PRUEBA] Proveedor Finanzas','supplier_rank':1})
        po=self.env['purchase.order'].create({'partner_id':proveedor.id,'order_line':[Command.create({
            'product_id':self.producto.id,'product_qty':1,'price_unit':100,'tax_ids':[Command.clear()],'date_planned':fields.Datetime.now()})]})
        po.button_confirm()
        salida=self.medio.journal_id.outbound_payment_method_line_ids[:1]
        if not salida.payment_account_id: salida.payment_account_id=self.medio.entrada_id.payment_account_id
        self.medio.salida_id=salida
        w=self.env['migal.pago.proveedor.wizard'].with_user(self.fco).create({'order_id':po.id,'amount':25,'medio_id':self.medio.id})
        w.action_pagar()
        self.assertAlmostEqual(po.migal_saldo,75)
        self.assertFalse(po.invoice_ids)
        w.action_pagar()
        self.assertAlmostEqual(po.migal_saldo,75)

    def factura_anterior(self, amount=1000):
        return self.init_invoice('out_invoice', partner=self.cliente,
            invoice_date=fields.Date.today() - timedelta(days=10),
            amounts=[amount], taxes=[], post=True)

    def pago_anterior(self, factura, amount):
        wizard = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=factura.ids).create({
                'amount': amount, 'payment_date': fields.Date.today(),
                'journal_id': self.medio.journal_id.id,
                'payment_method_line_id': (self.medio.salida_id if factura.move_type == 'in_invoice' else self.medio.entrada_id).id})
        return wizard._create_payments()

    def test_factura_anterior_no_convierte_su_pago_en_anticipo(self):
        factura = self.factura_anterior()
        self.pago_anterior(factura, 400)
        self.assertAlmostEqual(factura.amount_residual, 600)
        # La orden nueva de 100 convive con 600 de deuda anterior.
        self.assertAlmostEqual(self.saldo(), 700)
        self.assertAlmostEqual(self.env['migal.finanzas'].with_user(self.fco)._situacion(
            self.cliente)['deuda_total'], 700)
        self.cobrar(30)
        self.assertAlmostEqual(self.saldo(), 670)

    def test_orden_facturada_anterior_no_duplica_el_cargo(self):
        factura = self.factura_anterior(100)
        # Vinculación histórica del documento a la orden ya existente.
        factura.button_draft()
        factura.invoice_line_ids.sale_line_ids = [Command.set(self.orden.order_line.ids)]
        factura.action_post()
        self.pago_anterior(factura, 40)
        self.assertAlmostEqual(self.saldo(), 60)
        self.assertNotIn(self.orden, self.env['migal.finanzas']._ventas(self.cliente))

    def test_pago_factura_ya_aplicado_no_se_puede_reutilizar(self):
        factura = self.factura_anterior()
        pago = self.pago_anterior(factura, 400)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.env['migal.anticipo.aplicar'].with_user(self.fco).create({
                'payment_id': pago.id, 'order_id': self.orden.id}).action_aplicar()
        self.assertFalse(pago.migal_orden_cobro_id)

    def test_pago_parcialmente_conciliado_solo_descuenta_su_residual(self):
        factura = self.factura_anterior(100)
        pago = self.env['account.payment'].create({'partner_id': self.cliente.id,
            'partner_type': 'customer', 'payment_type': 'inbound', 'amount': 120,
            'journal_id': self.medio.journal_id.id, 'payment_method_line_id': (self.medio.salida_id if factura.move_type == 'in_invoice' else self.medio.entrada_id).id})
        pago.action_post()
        lineas = (factura.line_ids | pago.move_id.line_ids).filtered(
            lambda l: l.account_id.account_type == 'asset_receivable')
        lineas.reconcile()
        self.assertAlmostEqual(factura.amount_residual, 0)
        self.assertAlmostEqual(self.saldo(), 80)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.env['migal.anticipo.aplicar'].with_user(self.fco).create({
                'payment_id': pago.id, 'order_id': self.orden.id}).action_aplicar()

    def test_reversion_cobro_no_agrega_deuda_ficticia(self):
        wizard = self.cobrar(30)
        wizard.payment_id.move_id._reverse_moves([{'date': fields.Date.today()}], cancel=True)
        self.assertAlmostEqual(self.saldo(), 100)
        self.assertAlmostEqual(self.env['migal.finanzas'].with_user(self.fco)._situacion(
            self.cliente)['deuda_total'], 100)

    def test_estado_cuenta_identifica_la_compania_de_la_consulta(self):
        datos = self.env['migal.agente.tool.estado.cuenta'].with_user(self.fco).generar(
            self.cliente.name)['datos']
        self.assertEqual(datos['company_id'], self.env.company.id)
        self.assertEqual(datos['company_name'], self.env.company.name)

    def test_obligaciones_conserva_facturas_previas_y_compras_nuevas(self):
        proveedor = self.cliente.copy({'name': '[PRUEBA] Proveedor anterior', 'supplier_rank': 1})
        factura = self.init_invoice('in_invoice', partner=proveedor,
            invoice_date=fields.Date.today() - timedelta(days=10), amounts=[1000], taxes=[], post=True)
        self.pago_anterior(factura, 400)
        compra = self.env['purchase.order'].create({'partner_id': proveedor.id,
            'order_line': [Command.create({'product_id': self.producto.id, 'product_qty': 1,
                'price_unit': 100, 'tax_ids': [Command.clear()], 'date_planned': fields.Datetime.now()})]})
        compra.button_confirm()
        agente = self.env['migal.agente.pagos'].with_user(self.fco)
        antes = agente.resumen_obligaciones()['datos']['por_pagar']
        self.assertAlmostEqual(antes, 700)
        self.env['migal.pago.proveedor.wizard'].with_user(self.fco).create({
            'order_id': compra.id, 'amount': 25, 'medio_id': self.medio.id}).action_pagar()
        self.assertAlmostEqual(agente.resumen_obligaciones()['datos']['por_pagar'], 675)

    def test_recordatorio_incluye_orden_sin_factura_y_abono(self):
        self.cobrar(30)
        agente = self.env['migal.agente.cobranzas'].with_user(self.fco)
        datos = agente.borrador_recordatorio_pago(str(self.cliente.id))['datos']
        self.assertTrue(datos['tiene_deuda'])
        self.assertAlmostEqual(datos['monto_total'], 70)
        self.assertEqual(datos['comprobantes'][0]['documento'], self.orden.name)
        self.assertFalse(datos['envio_automatico'])
        self.assertIn('sin fecha acordada', datos['borrador'])
        self.assertAlmostEqual(datos['saldo_neto_cliente'], self.saldo())

    def test_prioridad_comercial_fecha_vencida_y_sin_fecha(self):
        agente = self.env['migal.agente.cobranzas'].with_user(self.fco)
        self.assertNotIn(self.orden.name, [c['documento'] for c in agente.lista_priorizada_cobranza()['datos']['cuentas']])
        self.orden.migal_fecha_vencimiento = fields.Date.today() - timedelta(days=5)
        cuenta = next(c for c in agente.lista_priorizada_cobranza()['datos']['cuentas'] if c['documento'] == self.orden.name)
        self.assertAlmostEqual(cuenta['monto_vencido'], 100)
        self.assertEqual(cuenta['dias_vencidos'], 5)
        self.cobrar(100)
        self.assertNotIn(self.orden.name, [c['documento'] for c in agente.lista_priorizada_cobranza()['datos']['cuentas']])

    def test_recordatorio_conserva_residual_anterior_y_no_duplica_orden(self):
        factura = self.factura_anterior(100)
        factura.button_draft()
        factura.invoice_line_ids.sale_line_ids = [Command.set(self.orden.order_line.ids)]
        factura.action_post()
        self.pago_anterior(factura, 40)
        datos = self.env['migal.agente.cobranzas'].with_user(self.fco).borrador_recordatorio_pago(str(self.cliente.id))['datos']
        self.assertAlmostEqual(datos['monto_total'], 60)
        self.assertEqual(len(datos['comprobantes']), 1)

    def test_recordatorio_sin_rol_y_cancelacion(self):
        with self.assertRaises(AccessError):
            self.env['migal.agente.cobranzas'].with_user(self.sin_rol)._documentos_comerciales(self.cliente)
        self.cobrar(30)
        self.orden.action_cancel()
        datos = self.env['migal.agente.cobranzas'].with_user(self.fco).borrador_recordatorio_pago(str(self.cliente.id))['datos']
        self.assertFalse(datos['tiene_deuda'])
        self.assertEqual(datos['monto_total'], 0)

    def test_recordatorio_masivo_sigue_bloqueado(self):
        res = self.env['migal.agente.cobranzas'].with_user(self.fco).borrador_recordatorio_pago('todos')
        self.assertEqual(res['estado'], 'bloqueado')

    def test_ayuda_no_confirma_ni_registra_dinero(self):
        before = self.env['account.payment'].search_count([])
        action = self.orden.action_migal_que_falta()
        self.assertEqual(action['target'], 'new')
        ayuda = self.env[action['res_model']].browse(action['res_id'])
        self.assertIn('100', ayuda.texto)
        self.assertEqual(self.orden.state, 'sale')
        self.assertEqual(self.env['account.payment'].search_count([]), before)
        self.assertFalse(self.orden.invoice_ids)

    def test_siguiente_paso_distingue_cobro_y_documento(self):
        self.assertIn('Falta cobrar', self.orden.migal_paso_actual)
        self.cobrar(100)
        self.assertIn('completos', self.orden.migal_paso_actual)
        self.orden.migal_comprobante_externo = 'receipt_pending'
        self.assertIn('Key Fácil', self.orden.migal_paso_actual)
        self.assertEqual(self.orden.migal_entrega_pendiente, 'Sin cantidades pendientes de entrega.')

    def test_explicacion_saldo_restringida_y_sin_pagos_nuevos(self):
        with self.assertRaises(AccessError):
            self.orden.with_user(self.sin_rol).action_migal_explicar_saldo()
        action = self.orden.with_user(self.fco).action_migal_explicar_saldo()
        self.assertIn('100', self.env[action['res_model']].browse(action['res_id']).texto)

    def test_recepcion_desde_compra_abre_documento_existente(self):
        producto = self.env['product.product'].create({'name': '[PRUEBA] Producto recibido', 'type': 'consu', 'is_storable': True})
        compra = self.env['purchase.order'].create({'partner_id': self.cliente.id,
            'order_line': [Command.create({'product_id': producto.id, 'product_qty': 4,
                'price_unit': 10, 'tax_ids': [Command.clear()], 'date_planned': fields.Datetime.now()})]})
        compra.button_confirm()
        action = compra.action_migal_recepciones_operacion()
        self.assertEqual(action['res_id'], compra.picking_ids.id)
        self.assertEqual(action['target'], 'new')
        self.assertIn('Falta recibir', compra.migal_compra_paso)
        self.assertNotEqual(compra.picking_ids.state, 'done')
        self.assertTrue(compra.migal_recepcion_abierta)
        compra.picking_ids.action_cancel()
        self.assertFalse(compra.migal_recepcion_abierta)
        self.assertTrue(compra.picking_ids)  # El historial no se elimina.

    def test_cobro_muestra_adelanto_y_vuelve_sin_duplicar(self):
        w = self.env['migal.venta.cobro.wizard'].with_user(self.fco).create({
            'order_id': self.orden.id, 'amount': 30, 'medio_id': self.medio.id})
        self.assertAlmostEqual(w.saldo_anterior, 100)
        self.assertAlmostEqual(w.saldo_despues, 70)
        action = w.action_registrar()
        self.assertEqual(action['res_id'], self.orden.id)
        self.assertEqual(self.fco.migal_medio_habitual_id, self.medio)
        payment = w.payment_id
        w.action_registrar()
        self.assertEqual(w.payment_id, payment)
        self.assertAlmostEqual(self.saldo(), 70)

    def test_resumen_keyfacil_es_solo_texto(self):
        count = self.env['account.move'].search_count([])
        action = self.orden.action_migal_resumen_keyfacil()
        texto = self.env[action['res_model']].browse(action['res_id']).texto
        self.assertIn(self.orden.name, texto)
        self.assertIn('Total de la operación', texto)
        self.assertEqual(self.env['account.move'].search_count([]), count)
        self.assertFalse(self.orden.invoice_ids)

    def test_formularios_sin_bloques_de_ayuda_ni_productos_habituales(self):
        from lxml import etree
        for model in ('sale.order', 'purchase.order', 'stock.picking'):
            arch = etree.fromstring(self.env[model].get_view(view_type='form')['arch'])
            for method in ('action_migal_que_falta', 'action_migal_preparar_contacto',
                           'action_migal_explicar_saldo', 'action_migal_productos_habituales',
                           'action_migal_ayuda_compra', 'action_migal_ayuda_movimiento',
                           'action_migal_guardar_borrador'):
                self.assertFalse(arch.xpath("//button[@name='%s']" % method), (model, method))
            self.assertFalse(arch.xpath("//strong[normalize-space()='Siguiente paso']"))

    def test_acciones_visibles_solo_en_la_etapa_correspondiente(self):
        from lxml import etree
        from odoo.tools.safe_eval import safe_eval
        arch = self.env.ref('sale.view_order_form')._get_combined_arch()
        data = {'id': False, 'state': 'draft', 'migal_cotizacion_lista': False,
                'migal_solicitud_activa': False, 'context': {}, 'migal_solicitud_id': False}
        def hidden(name):
            node = arch.xpath("//button[@name='%s']" % name)[0]
            return safe_eval(node.get('invisible'), data)
        for name in ('action_migal_crear_solicitud','action_migal_whatsapp','action_migal_escanear_lista','action_migal_imprimir',
                     'action_migal_abrir_solicitud','action_migal_ir_orden'):
            self.assertTrue(hidden(name),name)
        data.update(id=1,migal_cotizacion_lista=True)
        self.assertFalse(hidden('action_migal_crear_solicitud'))
        self.assertTrue(hidden('action_migal_whatsapp'))
        self.assertTrue(hidden('action_migal_escanear_lista'))
        data['migal_solicitud_activa']=True
        self.assertTrue(hidden('action_migal_crear_solicitud'))
        self.assertTrue(hidden('action_migal_whatsapp'))
        data.update(state='sale',migal_solicitud_id=1)
        self.assertTrue(hidden('action_migal_crear_solicitud'))
        self.assertFalse(hidden('action_migal_abrir_solicitud'))
        summary=arch.xpath("//section[@name='migal_venta_seguimiento']")[0]
        self.assertFalse(safe_eval(summary.get('invisible'),data))
        data['state']='draft'
        self.assertTrue(safe_eval(summary.get('invisible'),data))

    def test_cotizacion_lista_no_considera_notas_o_cantidades_cero(self):
        self.assertTrue(self.orden.migal_cotizacion_lista)
        self.orden.action_cancel()
        self.orden.action_draft()
        self.orden.order_line.product_uom_qty=0
        self.assertFalse(self.orden.migal_cotizacion_lista)

    def test_acciones_operativas_se_conservan_con_su_etapa(self):
        from odoo.tools.safe_eval import safe_eval
        partner = self.env.ref('base.view_partner_form')._get_combined_arch()
        for button in partner.xpath("//button[@name='action_migal_estado_cuenta']"):
            self.assertTrue(safe_eval(button.get('invisible', 'False'), {}))
        compra = self.env.ref('purchase.purchase_order_form')._get_combined_arch()
        pago = compra.xpath("//header/button[@name='action_migal_pagar']")[0]
        for state, saldo, hidden in [('draft', 100, True), ('purchase', 100, False),
                                      ('purchase', 0, True), ('cancel', 100, True)]:
            self.assertEqual(safe_eval(pago.get('invisible'), {'state': state, 'migal_saldo': saldo}), hidden)
        self.assertEqual(pago.get('groups'), 'account.group_account_invoice')
