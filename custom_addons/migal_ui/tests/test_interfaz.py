from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.exceptions import AccessError, UserError, ValidationError


@tagged('post_install', '-at_install')
class TestInterfazMigal(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['res.lang']._activate_lang('es_PE')
        cls.sales = new_test_user(cls.env, login='test_migal_ui_ventas', groups='sales_team.group_sale_salesman')
        cls.other = new_test_user(cls.env, login='test_migal_ui_otro', groups='base.group_user')
        cls.action = cls.env['ir.actions.act_window'].create({
            'name': 'Prueba vistas', 'res_model': 'res.partner', 'view_mode': 'list,kanban,form',
        })

    def test_cotizaciones_sin_filtro_personal_inicial(self):
        from odoo.tools.safe_eval import safe_eval

        for xmlid in ('sale.action_quotations_with_onboarding', 'sale.action_quotations'):
            action = self.env.ref(xmlid)
            context = safe_eval(action.context or '{}')
            self.assertFalse(context.get('search_default_my_quotation'), xmlid)
            self.assertEqual(action.res_model, 'sale.order')

    def _cotizacion_directa(self):
        from odoo import Command
        partner = self.env['res.partner'].create({'name': '[PRUEBA] Cliente venta directa'})
        product = self.env['product.product'].create({'name': '[PRUEBA] Producto venta directa', 'type': 'service'})
        return self.env['sale.order'].with_user(self.sales).create({
            'partner_id': partner.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 2})],
        })

    def test_confirmacion_directa_mismo_documento_y_comprobante(self):
        order = self._cotizacion_directa()
        original_id, original_name = order.id, order.name
        requests = self.env['sale.order.request']
        before = requests.search_count([('sale_order_id', '=', order.id)])
        action = order.action_migal_confirmar_venta()
        self.assertEqual(action['res_model'], 'migal.venta.confirmar.wizard')
        wizard = self.env[action['res_model']].with_user(self.sales).with_context(**action['context']).create({
            'tipo_emision': 'invoice_pending',
        })
        wizard.action_confirmar()
        self.assertEqual(order.state, 'sale')
        self.assertEqual((order.id, order.name), (original_id, original_name))
        self.assertEqual(order.migal_comprobante_externo, 'invoice_pending')
        self.assertEqual(requests.search_count([('sale_order_id', '=', order.id)]), before)
        self.assertFalse(order.invoice_ids)
        with self.assertRaises(UserError):
            wizard.action_confirmar()

    def test_cotizacion_marcada_en_proceso_anterior_no_exige_solicitud(self):
        order = self._cotizacion_directa()
        # Simular una cotización heredada; solo en la base de pruebas.
        order.flush_recordset(['sale_request_subject', 'sale_request_applicable'])
        self.env.cr.execute(
            "UPDATE sale_order SET sale_request_subject = TRUE, sale_request_applicable = TRUE WHERE id = %s",
            (order.id,),
        )
        order.invalidate_recordset(['sale_request_subject', 'sale_request_applicable'])
        self.assertTrue(order.sale_request_subject)
        self.assertFalse(order._is_sale_request_subject())
        order.action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertTrue(order.sale_request_subject)  # conservar el dato histórico
        self.assertFalse(order.migal_solicitud_activa)

    def test_no_se_crean_solicitudes_nuevas_y_menu_oculto(self):
        order = self._cotizacion_directa()
        self.assertFalse(self.env.ref('sale_order_request.menu_sale_order_request').active)
        with self.assertRaises(UserError):
            order.action_migal_crear_solicitud()
        with self.assertRaises(UserError):
            order.action_mark_sale_request_subject()
        with self.assertRaises(UserError):
            self.env['sale.order.request'].create({'sale_order_id': order.id})

    def test_confirmacion_directa_rechaza_una_cotizacion_sin_productos(self):
        partner = self.env['res.partner'].create({'name': '[PRUEBA] Cliente sin líneas'})
        order = self.env['sale.order'].with_user(self.sales).create({'partner_id': partner.id})
        with self.assertRaises(UserError):
            order.action_migal_confirmar_venta()

    def test_preferencia_personal_sin_alterar_otro_usuario(self):
        action = self.action.with_user(self.sales)
        action.migal_guardar_vistas('kanban', ['list'])
        self.assertEqual(action.migal_configuracion_vistas(), {'default': 'kanban', 'hidden': ['list']})
        self.assertEqual(action.views[0][1], 'kanban')
        # Ocultar un botón no elimina vistas ni impide abrir los registros.
        self.assertEqual({mode for _, mode in action.views}, {'list', 'kanban', 'form'})
        self.assertEqual(self.action.with_user(self.other).migal_configuracion_vistas(), {'default': 'list', 'hidden': []})
        with self.assertRaises(AccessError):
            self.other.with_user(self.sales).write({'migal_vistas_preferidas': {}})

    def test_no_ocultar_inicial_ni_guardar_vista_inexistente(self):
        action = self.action.with_user(self.sales)
        with self.assertRaises(ValidationError):
            action.migal_guardar_vistas('kanban', ['kanban'])
        with self.assertRaises(ValidationError):
            action.migal_guardar_vistas('calendar', [])

    def test_tablero_pos_kanban_y_asistente_sin_cambio(self):
        pos = self.action.copy({'res_model': 'pos.config', 'view_mode': 'list,kanban,form'})
        self.assertEqual(pos.with_user(self.sales).views[0][1], 'kanban')
        wizard = pos.copy({'target': 'new'})
        self.assertEqual(wizard.with_user(self.sales).views[0][1], 'list')

    def test_chat_visible_sin_acceso_a_auditoria(self):
        visible = self.env['ir.ui.menu'].with_user(self.sales)._visible_menu_ids()
        self.assertIn(self.env.ref('migal_agente.menu_migal_agente_chat').id, visible)
        self.assertNotIn(self.env.ref('migal_agente.menu_migal_agente_log').id, visible)
        self.assertFalse(self.env['ir.model.access'].with_user(self.sales).check('migal.agente.log', 'read', False))

    def test_catalogo_central_sin_perder_acceso_a_productos(self):
        user = new_test_user(self.env, login='test_migal_ui_areas', groups=(
            'sales_team.group_sale_manager,stock.group_stock_manager,'
            'purchase.group_purchase_user,point_of_sale.group_pos_user,account.group_account_invoice'
        ))
        menus = self.env['ir.ui.menu'].with_user(user).load_menus(False)
        for xmlid in (
            'sale.product_menu_catalog', 'sale.menu_product_template_action',
            'point_of_sale.pos_config_menu_catalog', 'point_of_sale.menu_pos_products',
            'account.product_product_menu_sellable', 'account.product_product_menu_purchasable',
            'sale.sale_order_menu', 'migal_ocr.menu_migal_ocr_documento',
        ):
            self.assertNotIn(self.env.ref(xmlid).id, menus, xmlid)
        for xmlid in ('stock.menu_product_variant_config_stock', 'sale.menu_sale_order',
                      'purchase.menu_procurement_management_supplier_name', 'purchase.menu_purchase_products',
                      'purchase.menu_procurement_partner_contact_form', 'migal_ui.clientes_menu'):
            self.assertIn(self.env.ref(xmlid).id, menus, xmlid)
        self.env['product.product'].with_user(user).check_access('read')

    def test_recorridos_comerciales_y_catalogo_reubicados(self):
        destinations = {
            'sale.menu_sale_report': 'migal_ui.reportes_menu_root',
            'sale_order_request.menu_sale_order_request_history': 'sale.menu_sale_report',
            'sale.menu_product_pricelist_main': 'sale.menu_sale_config',
            'sale.menu_product_tags': 'stock.menu_product_in_config_stock',
            'sale.menu_product_combos': 'stock.menu_product_in_config_stock',
        }
        hidden = self.env['ir.ui.menu']._load_menus_blacklist()
        for xmlid, parent in destinations.items():
            menu = self.env.ref(xmlid)
            self.assertEqual(menu.parent_id, self.env.ref(parent))
            if xmlid != 'sale.menu_sale_report':
                self.assertTrue(menu.action)
            self.assertNotIn(menu.id, hidden)

    def test_etiquetas_en_el_idioma_de_la_empresa(self):
        labels = {
            'account.menu_finance': 'Finanzas',
            'account.menu_finance_receivables': 'Cobros',
            'account.menu_finance_payables': 'Pagos a proveedores',
            'sale.menu_reporting_product': 'Ventas por producto',
            'sale.menu_reporting_sales': 'Resumen de ventas',
            'sale_order_request.menu_sale_order_request_history': 'Historial de solicitudes',
        }
        for xmlid, label in labels.items():
            self.assertEqual(self.env.ref(xmlid).with_context(lang='es_PE').name, label)

    def test_ventas_operacion_y_reportes_accesibles_aparte(self):
        manager = new_test_user(self.env, login='test_migal_ui_reportes', groups=(
            'sales_team.group_sale_manager,account.group_account_invoice'
        ))
        menus = self.env['ir.ui.menu'].with_user(manager).load_menus(False)
        sales_id = self.env.ref('sale.sale_menu_root').id
        children = menus[sales_id]['children']
        self.assertNotIn(self.env.ref('sale.menu_sale_report').id, children)
        self.assertNotIn(self.env.ref('migal_ocr.menu_migal_ocr_documento').id, menus)
        reports_id = self.env.ref('migal_ui.reportes_menu_root').id
        self.assertIn(reports_id, menus['root']['children'])
        self.assertIn(self.env.ref('sale.menu_sale_report').id, menus[reports_id]['children'])
        self.assertIn(self.env.ref('sale.menu_reporting_sales').id, menus)
        balance = self.env.ref('migal_finanzas.cartera_menu', raise_if_not_found=False)
        if balance:
            self.assertNotIn(balance.id, children)
            self.assertEqual(balance.parent_id, self.env.ref('account.menu_finance_receivables'))
            self.assertIn(balance.id, menus)

    def test_traduccion_reemplaza_la_etiqueta_anterior(self):
        menu = self.env.ref('account.menu_finance').with_context(lang='es_PE')
        menu.name = 'Facturación'
        self.env['ir.module.module'].search([('name', '=', 'migal_ui')])._update_translations(
            filter_lang='es_PE', overwrite=True)
        menu.invalidate_recordset(['name'])
        self.assertEqual(menu.name, 'Finanzas')

    def test_buscar_contacto_por_telefono_sin_cambiar_identidad(self):
        partner = self.env['res.partner'].create({'name': '[PRUEBA] Contacto por teléfono', 'phone': '+51 987 654 321'})
        result = self.env['res.partner'].with_user(self.sales).name_search('987654321')
        self.assertIn(partner.id, [id for id, label in result])
        self.assertEqual(partner.phone, '+51 987 654 321')
        self.assertEqual(partner.name, '[PRUEBA] Contacto por teléfono')
        partner.phone = '+51 955 111 222'
        self.assertNotIn(partner.id, [id for id, label in self.env['res.partner'].with_user(self.sales).name_search('987654321')])

    def test_catalogo_habitual_no_agrega_lineas_automaticas(self):
        from odoo import Command
        from odoo.fields import Domain
        partner = self.env['res.partner'].create({'name': '[PRUEBA] Cliente de catálogo'})
        product = self.env['product.product'].create({'name': '[PRUEBA] Material habitual', 'type': 'service'})
        previous = self.env['sale.order'].with_user(self.sales).create({'partner_id': partner.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 2})]})
        previous.action_confirm()
        draft = self.env['sale.order'].with_user(self.sales).create({'partner_id': partner.id})
        action = draft.action_migal_productos_habituales()
        self.assertFalse(draft.order_line)
        self.assertEqual(draft.state, 'draft')
        self.assertIn(product, self.env['product.product'].search(action['domain']))

    def test_guardar_borrador_conserva_estado_y_productos(self):
        partner = self.env['res.partner'].create({'name': '[PRUEBA] Cliente borrador'})
        order = self.env['sale.order'].with_user(self.sales).create({'partner_id': partner.id})
        action = order.action_migal_guardar_borrador()
        self.assertEqual(action['tag'], 'display_notification')
        self.assertEqual(order.state, 'draft')
        self.assertFalse(order.order_line)

    def test_cabecera_en_dos_columnas_sin_desplegable_vacio(self):
        from lxml import etree
        from odoo.tools.safe_eval import safe_eval
        arch = etree.fromstring(self.env['sale.order'].with_user(self.sales).get_view(view_type='form')['arch'])
        self.assertFalse(arch.xpath("//details[@name='migal_condiciones_venta']"))
        self.assertTrue(arch.xpath("//group[@name='sale_header']/group[@name='migal_pago_vigencia']/field[@name='payment_term_id']"))
        self.assertTrue(arch.xpath("//group[@name='migal_pago_vigencia']/field[@name='validity_date']"))
        self.assertTrue(arch.xpath("//page[@name='other_information']//group[@name='order_details']"))
        cliente = arch.xpath("//group[@name='partner_details']/field[@name='partner_id']")[0]
        self.assertIn("'show_address': False", cliente.get('context'))
        toggle = arch.xpath("//group[@name='partner_details']/field[@name='migal_entrega_habilitada']")[0]
        self.assertEqual(toggle.get('widget'), 'boolean_toggle')
        address = arch.xpath("//group[@name='partner_details']/field[@name='migal_direccion_entrega']")[0]
        invisible = address.get('invisible')
        self.assertTrue(safe_eval(invisible, {'migal_entrega_habilitada': False, 'migal_direccion_entrega': False}))
        self.assertFalse(safe_eval(invisible, {'migal_entrega_habilitada': True, 'migal_direccion_entrega': False}))
        self.assertFalse(safe_eval(invisible, {'migal_entrega_habilitada': False, 'migal_direccion_entrega': 'Dirección existente'}))

    def test_columnas_operativas_con_ancho_nativo(self):
        for xmlid, quantity, unit, line in (
            ('sale.view_order_form', 'product_uom_qty', 'product_uom_id', 'order_line'),
            ('purchase.purchase_order_form', 'product_qty', 'product_uom_id', 'order_line'),
            ('stock.view_picking_form', 'product_uom_qty', 'product_uom', 'move_ids'),
        ):
            arch = self.env.ref(xmlid)._get_combined_arch()
            for field in (quantity, unit):
                cols = arch.xpath(f"//field[@name='{line}']/list/field[@name='{field}']")
                self.assertTrue(cols, (xmlid, field))
                self.assertGreaterEqual(int(cols[0].get('width').removesuffix('px')), 110)
            if line == 'order_line':
                for field in ('tax_ids', 'discount', 'price_subtotal'):
                    col = arch.xpath(f"//field[@name='{line}']/list/field[@name='{field}']")[0]
                    self.assertGreaterEqual(int(col.get('width').removesuffix('px')), 120)

    def test_direccion_entrega_opcional_no_modifica_cliente(self):
        partner = self.env['res.partner'].create({
            'name': '[PRUEBA] Dirección de entrega', 'street': 'Calle habitual 123',
        })
        order = self.env['sale.order'].with_user(self.sales).create({'partner_id': partner.id})
        self.assertFalse(order.migal_direccion_entrega)
        self.assertFalse(order.migal_entrega_habilitada)
        shipping = order.partner_shipping_id
        order.write({'migal_direccion_entrega': 'Av. de prueba 456, Lima'})
        self.assertEqual(order.migal_direccion_entrega, 'Av. de prueba 456, Lima')
        self.assertTrue(order.migal_entrega_habilitada)
        self.assertEqual(partner.street, 'Calle habitual 123')
        self.assertEqual(order.partner_shipping_id, shipping)
        self.assertEqual(self.env['stock.picking']._fields['migal_direccion_entrega'].related,
                         'sale_id.migal_direccion_entrega')
        draft = self.env['sale.order'].new({'migal_direccion_entrega': 'Dirección existente'})
        self.assertTrue(draft.migal_entrega_habilitada)
        draft.migal_entrega_habilitada = False
        draft._onchange_migal_entrega_habilitada()
        self.assertFalse(draft.migal_direccion_entrega)
        self.assertEqual(order.migal_direccion_entrega, 'Av. de prueba 456, Lima')

    def test_venta_no_muestra_controles_de_versiones(self):
        from lxml import etree
        arch = etree.fromstring(self.env['sale.order'].with_user(self.sales).get_view(view_type='form')['arch'])
        for name in ('create_revision', 'action_view_revisions', 'action_back_to_current'):
            buttons = arch.xpath("//button[@name='%s']" % name)
            for button in buttons:
                self.assertIn(button.get('invisible'), ('True', '1'), name)
        # Los campos técnicos conservan el historial de cotizaciones existente.
        self.assertIn('old_revision_ids', self.env['sale.order']._fields)

    def test_estado_operativo_agrupa_cotizaciones_sin_alterar_historico(self):
        order = self._cotizacion_directa()
        self.assertEqual(order.migal_estado_operativo, 'draft')
        order.write({'state': 'sent'})
        self.assertEqual(order.state, 'sent')
        self.assertEqual(order.migal_estado_operativo, 'draft')
        # La confirmación directa sigue usando el estado nativo de la venta.
        order.action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertEqual(order.migal_estado_operativo, 'sale')
        cancelada = self.env['sale.order'].new({'state': 'cancel'})
        self.assertEqual(cancelada.migal_estado_operativo, 'cancel')

    def test_estado_operativo_visible_en_formulario_y_listado(self):
        form = self.env.ref('sale.view_order_form')._get_combined_arch()
        actual = form.xpath("//header/field[@name='state'][@widget='statusbar']")[0]
        self.assertIn(actual.get('invisible'), ('1', 'True'))
        barra = form.xpath("//header/field[@name='migal_estado_operativo']")[0]
        self.assertEqual(barra.get('statusbar_visible'), 'draft,sale')
        self.assertEqual(barra.get('readonly'), '1')
        for xmlid in ('sale.view_quotation_tree', 'sale.view_quotation_tree_with_onboarding', 'sale.view_order_tree'):
            arch = self.env.ref(xmlid)._get_combined_arch()
            self.assertEqual(arch.xpath("//list/field[@name='state']")[0].get('column_invisible'), 'True')
            self.assertTrue(arch.xpath("//list/field[@name='migal_estado_operativo'][@widget='badge']"))
