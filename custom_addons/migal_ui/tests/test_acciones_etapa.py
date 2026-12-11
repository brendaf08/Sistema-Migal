from odoo import Command
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


@tagged('post_install', '-at_install')
class TestAccionesPorEtapa(TransactionCase):
    def arch(self, xmlid):
        return self.env.ref(xmlid)._get_combined_arch()

    def visibles(self, arch, xpath, valores):
        return [b for b in arch.xpath(xpath)
                if not safe_eval(b.get('invisible', 'False'), valores)]

    def test_contactos_consultas_en_agente_y_pdf_proveedor_conservado(self):
        arch = self.arch('base.view_partner_form')
        for xpath in ("//div[@name='button_box']/button[@name='action_migal_estado_cuenta']",
                      "//button[@name='action_migal_estado_vista']",
                      "//page[@name='customer_statement_page']//button[@name='action_migal_contacto_whatsapp']"):
            self.assertTrue(arch.xpath(xpath), xpath)
            self.assertFalse(self.visibles(arch, xpath, {}), xpath)
        # El PDF del proveedor y la mensajería general no tienen equivalente en el agente.
        self.assertTrue(self.visibles(arch, "//button[@name='action_vendor_print_pdf']", {}))
        self.assertTrue(self.visibles(arch, "//page[@name='supplier_statement']//button[@name='action_migal_contacto_whatsapp']", {'phone': '999111222'}))
        partner = self.env['res.partner'].create({'name': '[PRUEBA] Accesos agente'})
        ctx = self.env['migal.agente'].widget_contexto('res.partner', partner.id)
        self.assertIn('estado_cuenta', [a['id'] for a in ctx['acciones']])
        self.assertIn('estado_cuenta_compartir', [a['id'] for a in ctx['acciones']])

    def test_compra_vacia_lista_aprobacion_y_recepcion_sin_duplicados(self):
        arch = self.arch('purchase.purchase_order_form')
        v = {'id': 1, 'state': 'draft', 'migal_compra_lista': False,
             'migal_recepcion_abierta': False, 'is_shipped': False, 'incoming_picking_count': 0}
        for name in ('button_confirm', 'action_rfq_send', 'print_quotation'):
            self.assertFalse(self.visibles(arch, "//header/button[@name='%s']" % name, v), name)
        for state in ('draft', 'sent'):
            v.update(state=state, migal_compra_lista=True)
            self.assertEqual(len(self.visibles(arch, "//header/button[@name='button_confirm']", v)), 1)
            self.assertEqual(len(self.visibles(arch, "//header/button[@name='action_rfq_send']", v)), 1)
        v.update(state='to approve')
        self.assertEqual(len(self.visibles(arch, "//header/button[@name='button_approve']", v)), 1)
        self.assertFalse(self.visibles(arch, "//header/button[@name='button_confirm']", v))
        # Una recepción pendiente tiene un acceso operativo; al acabar queda el historial.
        v.update(state='purchase', incoming_picking_count=1, migal_recepcion_abierta=True)
        self.assertEqual(len(self.visibles(arch, "//button[@name='action_view_picking']", v)), 1)
        self.assertTrue(self.visibles(arch, "//header/button[@name='action_view_picking']", v))
        v.update(migal_recepcion_abierta=False, is_shipped=True)
        self.assertEqual(len(self.visibles(arch, "//button[@name='action_view_picking']", v)), 1)
        self.assertFalse(self.visibles(arch, "//header/button[@name='action_view_picking']", v))
        v.update(is_shipped=False)  # Todas canceladas: aún se conserva el historial.
        self.assertEqual(len(self.visibles(arch, "//button[@name='action_view_picking']", v)), 1)

    def test_compra_lista_exige_proveedor_y_cantidad_positiva(self):
        product = self.env['product.product'].create({'name': '[PRUEBA] Producto de compras', 'type': 'consu'})
        order = self.env['purchase.order'].new({})
        self.assertFalse(order.migal_compra_lista)
        order.partner_id = self.env['res.partner'].create({'name': '[PRUEBA] Proveedor de compras'})
        order.order_line = [Command.create({'display_type': 'line_note', 'name': 'Nota de prueba'})]
        self.assertFalse(order.migal_compra_lista)
        order.order_line = [Command.create({'product_id': product.id, 'product_qty': 0})]
        self.assertFalse(order.migal_compra_lista)
        order.order_line.product_qty = 2
        self.assertTrue(order.migal_compra_lista)

    def test_almacen_una_impresion_y_devolucion_solo_al_final(self):
        arch = self.arch('stock.view_picking_form')
        retorno = self.env.ref('stock.act_stock_return_picking').id
        reporte = self.env.ref('stock.action_report_delivery').id
        for state in ('draft', 'waiting', 'confirmed', 'assigned', 'done', 'cancel'):
            v = {'id': 1, 'state': state, 'sale_id': 1, 'purchase_id': 1}
            prints = self.visibles(arch, "//header/button[@name='do_print_picking' or @name='%s' or @name='action_migal_vista_previa']" % reporte, v)
            self.assertEqual(len(prints), int(state in ('assigned', 'done')), state)
            returns = self.visibles(arch, "//header/button[@name='%s']" % retorno, v)
            self.assertEqual(bool(returns), state == 'done', state)
        # Reservar stock es diferente de consultar cobertura; validar registra el movimiento.
        self.assertTrue(arch.xpath("//header/button[@name='action_assign']"))
        self.assertTrue(arch.xpath("//header/button[@name='button_validate']"))

    def test_recibo_solo_para_pagos_registrados(self):
        arch = self.arch('account.view_account_payment_form')
        for state in ('draft', 'in_process', 'paid', 'canceled', 'rejected'):
            self.assertEqual(bool(self.visibles(arch, "//header/button[@name='action_migal_vista_previa']", {'id': 1, 'state': state})), state in ('in_process', 'paid'), state)
        self.assertTrue(arch.xpath("//header/button[@name='action_post']"))

    def test_crm_cotiza_opciones_activas_y_abre_solo_cotizaciones_existentes(self):
        arch = self.arch('crm.crm_lead_view_form')
        v = {'type': 'opportunity', 'active': True, 'probability': 40, 'won_status': 'pending', 'quotation_count': 0}
        self.assertTrue(self.visibles(arch, "//button[@name='action_sale_quotations_new']", v))
        self.assertFalse(self.visibles(arch, "//button[@name='action_view_sale_quotation']", v))
        v['quotation_count'] = 1
        self.assertTrue(self.visibles(arch, "//button[@name='action_view_sale_quotation']", v))
        v.update(active=False, won_status='lost')
        self.assertFalse(self.visibles(arch, "//button[@name='action_sale_quotations_new']", v))
