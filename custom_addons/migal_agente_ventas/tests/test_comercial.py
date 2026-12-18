from datetime import timedelta
from unittest.mock import patch
from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestComercial(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['ir.config_parameter'].sudo().set_param('migal_agente.llm_enabled', 'False')
        cls.ven = new_test_user(cls.env, login='comercial_ven', groups='sales_team.group_sale_salesman')
        cls.otro = new_test_user(cls.env, login='comercial_otro', groups='sales_team.group_sale_salesman')
        cls.base = new_test_user(cls.env, login='comercial_base', groups='base.group_user')
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.cliente = cls.env['res.partner'].create({'name': '[PRUEBA] Cliente comercial'})
        cls.maestro = cls.env['res.partner'].create({'name': '[PRUEBA] Maestro Arturo', 'migal_marcador_contacto': 'maestro'})
        cls.producto = cls.env['product.product'].create({'name': '[PRUEBA] Tubo agua', 'default_code': 'TEST-TUBO', 'list_price': 12})

    def orden(self, **extra):
        vals = {'partner_id': self.cliente.id, 'user_id': self.ven.id, 'migal_maestro_id': self.maestro.id,
            'validity_date': self.hoy + timedelta(days=5), 'order_line': [Command.create({'product_id': self.producto.id, 'product_uom_qty': 2})]}
        vals.update(extra)
        return self.env['sale.order'].create(vals)

    def tool(self, name, args=None, user=None):
        return self.env['migal.agente'].with_user(user or self.ven).ejecutar_herramienta(name, args or {})

    def test_casos_reales_vencimiento_no_es_rechazo(self):
        vencida = self.orden(validity_date=self.hoy - timedelta(days=1))
        stock = self.orden(migal_motivo_no_cierre='stock', migal_producto_faltante_ids=[Command.set(self.producto.ids)])
        antigua = self.orden(validity_date=self.hoy - timedelta(days=2))
        antigua.current_revision_id = stock
        res = self.tool('consultar_cotizaciones_perdidas')
        cases = {r['referencia']: r for r in res['datos']['perdidas']}
        self.assertEqual(cases[vencida.name]['situacion'], 'vencimiento')
        self.assertEqual(cases[stock.name]['situacion'], 'stock')
        self.assertNotIn(antigua.name, cases)
        self.assertFalse(res.get('simulado'))

    def test_contexto_agenda_solo_atribucion_explicita(self):
        order = self.orden()
        otra = self.orden(migal_maestro_id=False)
        contexto = self.tool('consultar_contexto_comercial', {'persona': str(self.maestro.id)})
        self.assertIn(order.id, contexto['datos']['cotizaciones_ids'])
        self.assertNotIn(otra.id, contexto['datos']['cotizaciones_ids'])
        agenda = self.tool('agenda_comercial', {'persona': str(self.maestro.id)})
        self.assertIn(order.id, agenda['datos']['cotizaciones_ids'])

    def test_recuperacion_no_envia_y_agenda_solo_humano(self):
        order = self.orden()
        args = {'cotizacion': order.name, 'destinatario': 'maestro'}
        res = self.tool('preparar_recuperacion_cotizacion', args)
        self.assertTrue(res['ok'], res['mensaje'])
        proposal = self.env[res['res_model']].with_user(self.ven).browse(res['res_id'])
        self.assertEqual(proposal.state, 'draft')
        self.assertFalse(proposal.activity_id)
        self.assertEqual(self.tool('preparar_recuperacion_cotizacion', args)['res_id'], proposal.id)
        proposal.action_agendar()
        self.assertEqual(proposal.state, 'agendado')
        self.assertEqual(proposal.activity_id.res_id, order.id)
        with self.assertRaises(AccessError):
            proposal.with_user(self.otro).read(['mensaje'])
        with self.assertRaises(UserError):
            proposal.action_contactado()
        proposal.resultado_contacto = 'El maestro pidió revisar cantidades la próxima semana.'
        proposal.action_contactado()
        self.assertTrue(proposal.fecha_contacto)
        self.assertEqual(order.state, 'draft')

    def test_cambios_solo_diferencias_hasta_revision_humana(self):
        order = self.orden()
        line = order.order_line
        line.write({'price_unit': 8, 'discount': 5})
        antes = (line.product_uom_qty, line.price_unit, line.discount)
        res = self.tool('preparar_cambios_cotizacion', {'cotizacion': order.name, 'cambios': [
            {'accion': 'cantidad', 'linea_id': line.id, 'cantidad': 6}]})
        self.assertTrue(res['ok'], res['mensaje'])
        self.assertEqual((line.product_uom_qty, line.price_unit, line.discount), antes)
        proposal = self.env[res['res_model']].with_user(self.ven).browse(res['res_id'])
        proposal.action_aplicar()
        self.assertEqual((line.product_uom_qty, line.price_unit, line.discount), (6, 8, 5))
        proposal.action_aplicar()
        self.assertEqual(len(order.order_line), 1)
        self.assertEqual(order.state, 'draft')

    def test_propuesta_caducada_y_argumentos_no_permitidos(self):
        order = self.orden()
        args = {'cotizacion': order.name, 'cambios': [{'accion': 'cantidad', 'linea_id': order.order_line.id, 'cantidad': 3}]}
        res = self.tool('preparar_cambios_cotizacion', args)
        self.assertTrue(res['ok'], res['mensaje'])
        p = self.env[res['res_model']].with_user(self.ven).browse(res['res_id'])
        order.order_line.price_unit = 15
        with self.assertRaises(UserError):
            p.action_aplicar()
        self.assertEqual(order.order_line.product_uom_qty, 2)
        for cambio in [{'accion': 'agregar', 'producto': 'TEST-TUBO', 'cantidad': 1, 'price_unit': 0},
                       {'accion': 'cantidad', 'linea_id': order.order_line.id, 'cantidad': float('nan')},
                       {'accion': 'agregar', 'producto': '', 'cantidad': 1}]:
            res = self.tool('preparar_cambios_cotizacion', {'cotizacion': order.name, 'cambios': [cambio]})
            self.assertFalse(res['ok'])

    def test_agregar_usa_tarifa_no_precio_ia(self):
        order = self.orden()
        res = self.tool('preparar_cambios_cotizacion', {'cotizacion': order.name, 'cambios': [
            {'accion': 'agregar', 'producto': 'TEST-TUBO', 'cantidad': 3}]})
        self.assertTrue(res['ok'], res['mensaje'])
        self.env[res['res_model']].with_user(self.ven).browse(res['res_id']).action_aplicar()
        self.assertEqual(sum(order.order_line.mapped('product_uom_qty')), 5)

    def test_revision_y_widget_no_paneles_permanentes(self):
        order = self.orden()
        res = self.tool('revisar_cotizacion_comercial', {'cotizacion': order.name})
        self.assertTrue(res['ok'], res['mensaje'])
        agent = self.env['migal.agente.ventas'].with_user(self.ven)
        actions = agent._acciones_widget(order)
        self.assertIn('contexto', [a['id'] for a in actions])
        for name in ('consultar_contexto_comercial', 'consultar_cotizaciones_perdidas', 'agenda_comercial',
                     'preparar_recuperacion_cotizacion', 'revisar_cotizacion_comercial', 'preparar_cambios_cotizacion'):
            args = {'consultar_contexto_comercial': {'persona': str(self.cliente.id)},
                    'preparar_recuperacion_cotizacion': {'cotizacion': order.name},
                    'revisar_cotizacion_comercial': {'cotizacion': order.name},
                    'preparar_cambios_cotizacion': {'cotizacion': order.name, 'cambios': []}}.get(name, {})
            self.assertEqual(self.tool(name, args, user=self.base)['estado'], 'sin_permiso')
        frases = ['contexto de ' + self.cliente.name, 'cotizaciones perdidas', 'agenda comercial',
                  'recuperar ' + order.name, 'revisa ' + order.name,
                  'en %s cambia linea %s a 4' % (order.name, order.order_line.id)]
        for frase in frases:
            self.assertIsNotNone(agent._reconocer(frase.lower()), frase)

    def test_revision_widget_resume_alertas_de_otros_agentes(self):
        order = self.orden()
        agent = self.env['migal.agente.ventas'].with_user(self.ven)
        cobertura = {'ok': True, 'estado': 'faltantes', 'datos': {
            'fecha_requerida': str(self.hoy), 'lineas': [
                {'producto': self.producto.display_name, 'estado': 'faltante', 'faltante': 2, 'uom': 'unidades'}]}}
        credito = {'ok': True, 'estado': 'alerta', 'datos': {
            'deuda_total': 120, 'deuda_vencida': 30, 'limite_credito': 100, 'excede_limite': True}}
        with patch.object(type(agent), '_consultar', side_effect=[cobertura, credito]):
            res = agent.revisar_cotizacion_comercial(order.name)
        self.assertEqual(res['estado'], 'alerta')
        widget = agent._widget_desde_resultado(res)
        self.assertFalse(widget['ok'])
        self.assertEqual(len(widget['pasos']), 4)
        self.assertIn('faltan 2 unidades', widget['pasos'][2]['detalle'])
        self.assertIn('Límite excedido', widget['pasos'][3]['detalle'])
        self.assertFalse(widget['avisos'])
        self.assertNotIn('ID de línea', str(widget['pasos']))
        html = str(self.env['migal.agente'].with_user(self.ven).render_resultado(res))
        self.assertIn('Límite excedido', html)
        self.assertEqual(html.count('faltan 2 unidades'), 1)

    def test_revision_no_presenta_simulaciones_como_datos_reales(self):
        order = self.orden()
        agent = self.env['migal.agente.ventas'].with_user(self.ven)
        simulada = {'ok': True, 'estado': 'ok', 'simulado': True, 'datos': {'deuda_total': 123456}}
        with patch.object(type(agent), '_consultar', side_effect=[simulada, simulada]):
            res = agent.revisar_cotizacion_comercial(order.name)
        widget = agent._widget_desde_resultado(res)
        self.assertEqual(res['estado'], 'alerta')
        self.assertIn('sin verificar', widget['pasos'][2]['titulo'])
        self.assertIn('sin verificar', widget['pasos'][3]['titulo'])
        self.assertNotIn('123,456', str(widget['pasos']))

    def test_maestro_debe_ser_clasificado(self):
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.orden(migal_maestro_id=self.cliente.id)

    def test_chat_y_registro_ia_sin_proveedor_externo(self):
        order = self.orden()
        core = self.env['migal.agente'].with_user(self.ven)
        casos = [('contexto de ' + self.cliente.name, 'consultar_contexto_comercial'),
                 ('cotizaciones perdidas', 'consultar_cotizaciones_perdidas'), ('agenda comercial', 'agenda_comercial'),
                 ('recuperar ' + order.name, 'preparar_recuperacion_cotizacion'),
                 ('revisa ' + order.name, 'revisar_cotizacion_comercial'),
                 ('en %s cambia linea %s a 4' % (order.name, order.order_line.id), 'preparar_cambios_cotizacion')]
        specs = {s['name']: s for s in core._herramientas_para_usuario()}
        for frase, tool in casos:
            self.assertIn(tool, specs)
            self.assertFalse(specs[tool]['input_schema']['additionalProperties'])
            _, log = core.procesar_mensaje(frase, canal='prueba')
            self.assertIn(tool, log.tools_invoked, (frase, log.tools_invoked))

    def test_compania_activa_no_mezcla_operaciones(self):
        company = self.env['res.company'].create({'name': '[PRUEBA] Otra compañía comercial'})
        other = self.env['sale.order'].with_company(company).create({'partner_id': self.cliente.id,
            'company_id': company.id, 'user_id': self.ven.id, 'migal_maestro_id': self.maestro.id,
            'validity_date': self.hoy - timedelta(days=1)})
        user = self.ven
        user.company_ids = [Command.link(company.id)]
        core = self.env['migal.agente'].with_user(user).with_context(allowed_company_ids=[self.env.company.id, company.id])
        res = core.ejecutar_herramienta('consultar_cotizaciones_perdidas', {})
        self.assertNotIn(other.name, [r['referencia'] for r in res['datos']['perdidas']])
        self.assertFalse(core.ejecutar_herramienta('preparar_recuperacion_cotizacion', {'cotizacion': other.name})['ok'])

    def test_botones_publicos_llegan_a_herramientas_ventas(self):
        order = self.orden()
        core = self.env['migal.agente'].with_user(self.ven)
        for accion, model, rid in [
                ('ventas.consultar_contexto_comercial', 'res.partner', self.cliente.id),
                ('ventas.revisar_cotizacion_comercial', 'sale.order', order.id),
                ('ventas.preparar_recuperacion_cotizacion', 'sale.order', order.id)]:
            result = core.widget_ejecutar(accion, model, rid)
            self.assertTrue(result['ok'], (accion, result))
            self.assertNotIn('Acción no reconocida', str(result))
        denied = core.with_user(self.base).widget_ejecutar(
            'ventas.consultar_contexto_comercial', 'res.partner', self.cliente.id)
        self.assertFalse(denied['ok'])
        self.assertNotIn('Acción no reconocida', str(denied))
        unavailable = core.widget_ejecutar('ventas.consultar_contexto_comercial', 'res.partner', 2147483647)
        self.assertFalse(unavailable['ok'])
        self.assertNotIn('Acción no reconocida', str(unavailable))
