from datetime import timedelta
from unittest.mock import patch
from odoo import fields, Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestMarketingComercial(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['ir.config_parameter'].sudo().set_param('migal_agente.llm_enabled', 'False')
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.ger = new_test_user(cls.env, login='marketing_comercial_ger', groups='sales_team.group_sale_manager,point_of_sale.group_pos_manager,stock.group_stock_manager,account.group_account_manager')
        cls.ven = new_test_user(cls.env, login='marketing_comercial_ven', groups='sales_team.group_sale_salesman,point_of_sale.group_pos_user')
        cls.base = new_test_user(cls.env, login='marketing_comercial_base', groups='base.group_user')
        cls.maestro = cls.env['res.partner'].create({'name': '[PRUEBA] Maestro Emilio', 'migal_marcador_contacto': 'maestro'})
        cls.cliente = cls.env['res.partner'].create({'name': '[PRUEBA] Cliente referido'})
        cls.categoria = cls.env['product.category'].create({'name': '[PRUEBA] Materiales de construcción'})
        cls.producto = cls.env['product.product'].create({'categ_id': cls.categoria.id, 'name': '[PRUEBA] Cemento marketing', 'default_code': 'TEST-CEMENTO', 'list_price': 30, 'is_storable': True})

    def tool(self, name, args=None, user=None):
        return self.env['migal.agente'].with_user(user or self.ger).ejecutar_herramienta(name, args or {})

    def venta(self, **extra):
        vals = {'partner_id': self.cliente.id, 'migal_maestro_id': self.maestro.id, 'user_id': self.ven.id,
            'order_line': [Command.create({'product_id': self.producto.id, 'product_uom_qty': 2})]}
        vals.update(extra)
        o = self.env['sale.order'].create(vals)
        o.action_confirm()
        return o

    def politica(self):
        p = self.env['migal.marketing.beneficio'].with_user(self.ger).create({'name': '[PRUEBA] Kit de protección',
            'condiciones': 'Un par de guantes por maestro; recoger en tienda una sola vez. Sin descuento monetario.',
            'desde': self.hoy, 'hasta': self.hoy + timedelta(days=30), 'min_clientes': 1, 'dias': 90})
        p.action_activar()
        return p

    def test_aporte_no_atribuye_compras_sin_referencia(self):
        self.venta()
        self.venta()
        self.venta(migal_maestro_id=False)
        res = self.tool('aporte_maestros', {'maestro': str(self.maestro.id)})
        self.assertTrue(res['ok'], res['mensaje'])
        d = res['datos']['maestros'][0]
        self.assertEqual(d['clientes'], 1)
        self.assertEqual(d['operaciones'], 2)
        self.assertEqual(d['nuevos'], 1)
        self.assertTrue(res['datos']['completo'])

    def test_pos_neto_devuelve_al_maestro_de_origen(self):
        config = self.env['pos.config'].create({'name': '[PRUEBA] Caja aporte comercial'})
        session = self.env['pos.session'].create({'config_id': config.id, 'user_id': self.ger.id})
        vals = {'session_id': session.id, 'partner_id': self.cliente.id, 'migal_maestro_id': self.maestro.id,
            'amount_tax': 0, 'amount_total': 30, 'amount_paid': 30, 'amount_return': 0, 'state': 'paid',
            'lines': [Command.create({'product_id': self.producto.id, 'qty': 1, 'price_unit': 30,
                                     'price_subtotal': 30, 'price_subtotal_incl': 30})]}
        original = self.env['pos.order'].create(vals)
        refund = self.env['pos.order'].create(dict(vals, migal_maestro_id=False, amount_total=-30, amount_paid=-30,
            lines=[Command.create({'product_id': self.producto.id, 'qty': -1, 'price_unit': 30,
                'price_subtotal': -30, 'price_subtotal_incl': -30, 'refunded_orderline_id': original.lines.id})]))
        res = self.tool('aporte_maestros', {'maestro': str(self.maestro.id)})
        self.assertTrue(res['ok'], res['mensaje'])
        d = res['datos']['maestros'][0]
        self.assertEqual(d['clientes'], 0)
        self.assertEqual(d['importe'], 0)

    def test_seguimiento_no_cierre_real_y_contacto_individual(self):
        o = self.env['sale.order'].create({'partner_id': self.cliente.id, 'user_id': self.ven.id,
            'migal_maestro_id': self.maestro.id, 'validity_date': self.hoy - timedelta(days=1),
            'order_line': [Command.create({'product_id': self.producto.id})]})
        res = self.tool('seguimiento_maestros')
        self.assertTrue(res['ok'], res['mensaje'])
        self.assertIn(self.maestro.display_name, [r[0] for r in res['datos']['tabla']['filas']])
        analisis = self.tool('analizar_no_cierre')
        self.assertTrue(analisis['ok'], analisis['mensaje'])
        self.assertIn(o.name, [c['referencia'] for c in analisis['datos']['casos']])
        res = self.tool('preparar_seguimiento_maestro', {'maestro': str(self.maestro.id)})
        self.assertTrue(res['ok'], res['mensaje'])
        p = self.env[res['res_model']].with_user(self.ger).browse(res['res_id'])
        self.assertEqual(p.state, 'draft')
        self.assertFalse(p.activity_id)
        self.assertNotIn(self.cliente.name, p.mensaje)
        p.action_agendar()
        self.assertEqual(p.activity_id.res_id, self.maestro.id)

    def test_beneficio_sin_politica_no_inventa(self):
        # Aislar la condición sin borrar propuestas o políticas de la base usada.
        politicas = self.env['migal.marketing.beneficio'].with_user(self.ger).search([
            ('company_id', '=', self.env.company.id), ('state', '=', 'active')])
        politicas.action_retirar()
        propuestas_antes = self.env['migal.marketing.propuesta'].search_count([('tipo', '=', 'beneficio')])
        res = self.tool('proponer_beneficio_maestro', {'maestro': str(self.maestro.id)})
        self.assertFalse(res['ok'])
        self.assertEqual(res['estado'], 'bloqueado')
        self.assertEqual(self.env['migal.marketing.propuesta'].search_count([('tipo', '=', 'beneficio')]), propuestas_antes)
        self.assertFalse(self.env['migal.marketing.propuesta'].search_count([('tipo', '=', 'beneficio'), ('destinatario_id', '=', self.maestro.id)]))

    def test_beneficio_solo_humano_y_una_entrega(self):
        self.venta()
        policy = self.politica()
        res = self.tool('proponer_beneficio_maestro', {'maestro': str(self.maestro.id)}, self.ven)
        self.assertTrue(res['ok'], res['mensaje'])
        p = self.env[res['res_model']].with_user(self.ven).browse(res['res_id'])
        self.assertEqual(p.state, 'draft')
        with self.assertRaises(AccessError):
            p.write({'state': 'approved'})
        p.action_solicitar_revision()
        with self.assertRaises(AccessError):
            p.action_aprobar()
        eventos = []
        agent_class = type(self.env['migal.agente.marketing'])
        with patch.object(agent_class, '_emitir', lambda _s, e, d: eventos.append(e)):
            p.with_user(self.ger).action_aprobar()
        self.assertEqual(eventos, ['EV-057'])
        self.assertFalse(p.otorgado_at)
        p.resultado_contacto = 'Gerencia entregó el par de guantes en tienda; recibido por el maestro.'
        p.with_user(self.ger).action_otorgado()
        self.assertEqual(p.state, 'otorgado')
        nuevo = self.tool('proponer_beneficio_maestro', {'maestro': str(self.maestro.id)})
        self.assertFalse(nuevo['ok'], nuevo['mensaje'])
        self.assertEqual(policy.state, 'active')

    def test_politica_requiere_criterio_y_gerencia(self):
        with self.assertRaises(AccessError):
            self.env['migal.marketing.beneficio'].with_user(self.ven).create({'name': '[PRUEBA] Falso'})
        p = self.env['migal.marketing.beneficio'].with_user(self.ger).create({'name': '[PRUEBA] Sin criterios',
            'condiciones': 'Condiciones por completar.', 'hasta': self.hoy + timedelta(days=1)})
        with self.assertRaises(UserError):
            p.action_activar()
        p.min_clientes = 1
        p.action_activar()
        with self.assertRaises(AccessError):
            p.condiciones = 'Cambiar una condición ya activa'

    def test_promocion_dirigida_afinidad_y_stock_sin_descuento(self):
        order = self.venta()
        # Un producto de la misma categoría sin salidas puede ser candidato de Suministro.
        product = self.env['product.product'].create({'name': '[PRUEBA] Cemento alternativo', 'default_code': 'TEST-PROMO',
            'categ_id': self.producto.categ_id.id, 'is_storable': True})
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        self.env['stock.quant']._update_available_quantity(product, warehouse.lot_stock_id, 10)
        eventos, _, _ = self.env['migal.agente.marketing'].with_user(self.ger)._operaciones()
        self.assertTrue(any(e['cliente'].id == self.cliente.id and product.categ_id.id in e['categorias'] for e in eventos),
            [(e['ref'], e['cliente'].id, e['categorias'], e['importe']) for e in eventos])
        before = order.amount_total
        res = self.tool('preparar_promocion_dirigida', {'persona': str(self.cliente.id), 'producto': 'TEST-PROMO'})
        self.assertTrue(res['ok'], res['mensaje'])
        p = self.env[res['res_model']].browse(res['res_id'])
        self.assertEqual(p.state, 'draft')
        self.assertIn(product, p.producto_ids)
        self.assertEqual(order.amount_total, before)
        self.assertEqual(product.qty_available, 10)
        self.assertFalse(p.approved_by)

    def test_reactivacion_permiso_parcial_y_reconocimiento_de_chat(self):
        agent = self.env['migal.agente.marketing'].with_user(self.ger)
        nombres = ('aporte_maestros', 'seguimiento_maestros', 'preparar_seguimiento_maestro',
                   'proponer_beneficio_maestro', 'analizar_no_cierre', 'preparar_promocion_dirigida', 'clientes_inactivos')
        for name in nombres:
            args = {'preparar_seguimiento_maestro': {'maestro': str(self.maestro.id)},
                    'proponer_beneficio_maestro': {'maestro': str(self.maestro.id)},
                    'preparar_promocion_dirigida': {'persona': str(self.cliente.id), 'producto': 'TEST-PROMO'}}.get(name, {})
            self.assertEqual(self.tool(name, args, user=self.base)['estado'], 'sin_permiso')
        frases = ['aporte de maestros', 'seguimiento de maestros', 'prepara seguimiento al maestro emilio',
            'beneficio para maestro emilio', 'analiza motivos de no cierre',
            'promocion dirigida a cliente con producto TEST-PROMO', 'clientes inactivos']
        for frase, name in zip(frases, nombres):
            recognized = agent._reconocer(frase.lower())
            self.assertIsNotNone(recognized, frase)
            self.assertEqual(recognized[0], name)
        self.assertEqual(agent._herramientas()['clientes_inactivos']['metodo'], 'consultar_reactivacion_clientes')
        res = self.tool('clientes_inactivos')
        self.assertTrue(res['ok'], res['mensaje'])

    def test_chat_y_esquemas_ia_registrados_sin_llamadas_externas(self):
        core = self.env['migal.agente'].with_user(self.ger)
        specs = {s['name']: s for s in core._herramientas_para_usuario()}
        frases = [('aporte de maestros', 'aporte_maestros'), ('seguimiento de maestros', 'seguimiento_maestros'),
            ('prepara seguimiento al maestro ' + self.maestro.name, 'preparar_seguimiento_maestro'),
            ('beneficio para maestro ' + self.maestro.name, 'proponer_beneficio_maestro'),
            ('analiza motivos de no cierre', 'analizar_no_cierre'),
            ('promocion dirigida a %s con producto TEST-CEMENTO' % self.cliente.name, 'preparar_promocion_dirigida')]
        for frase, tool in frases:
            self.assertIn(tool, specs)
            _, log = core.procesar_mensaje(frase, canal='prueba')
            self.assertIn(tool, log.tools_invoked, (frase, log.tools_invoked))

    def test_no_duplica_orden_cobrada_por_pos(self):
        order = self.venta()
        config = self.env['pos.config'].create({'name': '[PRUEBA] Caja sin duplicar'})
        session = self.env['pos.session'].create({'config_id': config.id, 'user_id': self.ger.id})
        self.env['pos.order'].create({'session_id': session.id, 'partner_id': self.cliente.id,
            'migal_maestro_id': self.maestro.id, 'amount_tax': 0, 'amount_total': 60, 'amount_paid': 60,
            'amount_return': 0, 'state': 'paid', 'lines': [Command.create({'product_id': self.producto.id,
                'sale_order_line_id': order.order_line.id, 'sale_order_origin_id': order.id,
                'qty': 2, 'price_unit': 30, 'price_subtotal': 60, 'price_subtotal_incl': 60})]})
        res = self.tool('aporte_maestros', {'maestro': str(self.maestro.id)})
        metricas = res['datos']['maestros'][0]
        self.assertEqual(metricas['operaciones'], 1)
        self.assertAlmostEqual(metricas['importe'], order.currency_id._convert(order.amount_total, self.env.company.currency_id, self.env.company, self.hoy))

    def test_botones_publicos_llegan_a_herramientas_marketing(self):
        self.venta()
        self.politica()
        core = self.env['migal.agente'].with_user(self.ger)
        for accion in ('marketing.aporte_maestros', 'marketing.preparar_seguimiento_maestro',
                       'marketing.proponer_beneficio_maestro'):
            result = core.widget_ejecutar(accion, 'res.partner', self.maestro.id)
            self.assertTrue(result['ok'], (accion, result))
            self.assertNotIn('Acción no reconocida', str(result))
        self.assertEqual(core.widget_abrir('marketing.politicas', 'res.partner', self.maestro.id)['res_model'],
                         'migal.marketing.beneficio')
        denied = core.with_user(self.base).widget_ejecutar('marketing.aporte_maestros', 'res.partner', self.maestro.id)
        self.assertFalse(denied['ok'])
        self.assertNotIn('Acción no reconocida', str(denied))
        # Si cambia la clasificación mientras el chat sigue abierto, se explica el contexto inválido.
        outdated = core.widget_ejecutar('marketing.aporte_maestros', 'res.partner', self.cliente.id)
        self.assertFalse(outdated['ok'])
        self.assertNotIn('Acción no reconocida', str(outdated))
