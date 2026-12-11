from datetime import timedelta
from unittest.mock import patch
from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestVencimientos(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['ir.config_parameter'].sudo().set_param('migal_agente.llm_enabled', 'False')
        cls.ven = new_test_user(cls.env, login='vencimiento_ven', groups='sales_team.group_sale_salesman')
        cls.otro = new_test_user(cls.env, login='vencimiento_otro', groups='sales_team.group_sale_salesman')
        cls.base = new_test_user(cls.env, login='vencimiento_base', groups='base.group_user')
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.cliente = cls.env['res.partner'].create({'name': '[PRUEBA] Cliente Vencimientos <script>'})
        cls.segundo = cls.env['res.partner'].create({'name': '[PRUEBA] Otro Cliente Vencimientos'})
        cls.producto = cls.env['product.product'].create({'name': '[PRUEBA] Producto Vencimientos', 'list_price': 10})

    def orden(self, dias=3, **extra):
        vals = {'partner_id': self.cliente.id, 'user_id': self.ven.id,
            'validity_date': self.hoy + timedelta(days=dias),
            'order_line': [Command.create({'product_id': self.producto.id, 'product_uom_qty': 2})]}
        vals.update(extra)
        return self.env['sale.order'].create(vals)

    def tool(self, args=None, user=None):
        return self.env['migal.agente'].with_user(user or self.ven).ejecutar_herramienta('cotizaciones_por_vencer', args or {})

    def test_filtro_dias_cliente_limites_y_enlaces(self):
        hoy = self.orden(0)
        siete = self.orden(7)
        ocho = self.orden(8)
        vencida = self.orden(-1)
        otra = self.orden(partner_id=self.segundo.id)
        res = self.tool({'cliente': str(self.cliente.id)})
        self.assertEqual(set(res['datos']['cotizaciones']), {hoy.name, siete.name})
        self.assertEqual({r['dias_restantes'] for r in res['datos']['cotizaciones_detalle']}, {0, 7})
        for o in (ocho, vencida, otra):
            self.assertNotIn(o.name, res['datos']['cotizaciones'])
        html = str(self.env['migal.agente'].with_user(self.ven).render_resultado(res))
        self.assertIn('/odoo/sale.order/%s' % hoy.id, html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>', html)

    def test_codigo_muestra_estado_aunque_no_este_por_vencer(self):
        for dias, estado in [(-2, 'draft'), (30, 'draft'), (3, 'cancel'), (3, 'sale')]:
            o = self.orden(dias, state="draft" if estado == "sale" else estado)
            if estado == "sale":
                o.action_confirm()
            res = self.tool({'referencia': o.name.lower()})
            self.assertTrue(res['ok'], res)
            row = res['datos']['cotizaciones_detalle'][0]
            self.assertEqual(row['id'], o.id)
            self.assertEqual(row['dias_restantes'], dias)
            if dias < 0:
                self.assertIn('Vencida', row['situacion'])
            if estado == 'cancel':
                self.assertEqual(row['situacion'], 'Cancelada')
            if estado == 'sale':
                self.assertEqual(row['situacion'], 'Orden de venta confirmada')
            self.assertEqual(o.state, estado)

    def test_revision_reemplazada_usa_actual(self):
        anterior = self.orden()
        actual = self.orden(4)
        anterior.current_revision_id = actual
        res = self.tool({'referencia': anterior.name})
        self.assertEqual(res['datos']['cotizaciones'], [actual.name])
        self.assertTrue(res['avisos'])
        self.assertNotIn(anterior.name, self.tool()['datos']['cotizaciones'])

    def test_no_resultados_y_coincidencias_no_eligen_automaticamente(self):
        self.assertEqual(self.tool({'cliente': 'CLIENTE-QUE-NO-EXISTE'})['datos']['total'], 0)
        self.assertEqual(self.tool({'referencia': 'S999999999'})['datos']['total'], 0)
        uno = self.orden()
        dos = self.orden(partner_id=self.segundo.id)
        res = self.tool({'cliente': 'Cliente Vencimientos'})
        self.assertEqual(set(res['datos']['cotizaciones']), {uno.name, dos.name})
        self.assertFalse(res['res_id'])
        self.assertTrue(res['avisos'])

    def test_permisos_y_filtro_no_revelan_otras_ventas(self):
        oculta = self.orden(user_id=self.otro.id)
        self.assertEqual(self.tool(user=self.base)['estado'], 'sin_permiso')
        res = self.tool({'referencia': oculta.name})
        self.assertEqual(res['datos']['total'], 0)
        self.assertNotIn(oculta.name, res['mensaje'])
        otra_empresa = self.env['res.company'].create({'name': '[PRUEBA] Otra compañía Vencimientos'})
        otra = self.orden(company_id=otra_empresa.id)
        self.assertEqual(self.tool({'referencia': otra.name})['datos']['total'], 0)

    def test_plazos_y_parametros_invalidos(self):
        for args in ({'dias': 0}, {'dias': 731}, {'referencia': 'S1%'}):
            self.assertFalse(self.tool(args)['ok'], args)
        with self.assertRaises(UserError):
            self.env['migal.agente.ventas'].with_user(self.ven).cotizaciones_por_vencer(dias=True)
        o = self.orden()
        self.assertEqual(self.tool({'referencia': o.name, 'cliente': str(self.segundo.id)})['datos']['total'], 0)

    def test_chat_reconoce_codigo_cliente_y_plazo_sin_ia(self):
        o = self.orden()
        agent = self.env['migal.agente.ventas'].with_user(self.ven)
        casos = [
            ('cotizaciones por vencer de cliente vencimientos', {'cliente': 'cliente vencimientos'}),
            ('cotizaciones del cliente cliente vencimientos por vencer', {'cliente': 'cliente vencimientos'}),
            ('cotizaciones por vencer de cliente vencimientos en los proximos 14 dias', {'cliente': 'cliente vencimientos', 'dias': 14}),
            ('cuando vence la cotizacion de cliente vencimientos', {'cliente': 'cliente vencimientos'}),
            ('cuando vence ' + o.name.lower(), {'referencia': o.name}),
            ('cotizaciones por vencer en 3 dias', {'dias': 3})]
        for texto, args in casos:
            self.assertEqual(agent._reconocer(texto), ('cotizaciones_por_vencer', args), texto)
        self.assertIsNone(agent._reconocer('facturas por vencer del proveedor'))
        core = self.env['migal.agente'].with_user(self.ven)
        for texto in ('cuando vence ' + o.name, 'cotizaciones por vencer de cliente vencimientos'):
            html, log = core.procesar_mensaje(texto, canal='prueba')
            self.assertIn('cotizaciones_por_vencer', log.tools_invoked)
            self.assertIn('/odoo/sale.order/%s' % o.id, str(html))

    def test_widget_cliente_abre_formulario_o_lista_sin_aceptar_ids(self):
        o = self.orden()
        core = self.env['migal.agente'].with_user(self.ven)
        ctx = core.widget_contexto('res.partner', self.cliente.id)
        self.assertIn('ventas.cotizaciones_por_vencer', [a['id'] for a in ctx['acciones']])
        res = core.widget_ejecutar('ventas.cotizaciones_por_vencer', 'res.partner', self.cliente.id)
        self.assertTrue(res['ok'], res)
        self.assertEqual(res['documento']['label'], 'Abrir cotización')
        action = core.widget_abrir('ventas.abrir_vencimientos', 'res.partner', self.cliente.id,
                                  {'id': self.orden(partner_id=self.segundo.id).id})
        self.assertEqual(action['res_id'], o.id)
        self.orden()
        action = core.widget_abrir('ventas.abrir_vencimientos', 'res.partner', self.cliente.id)
        self.assertEqual(action['views'][0][1], 'list')
        with self.assertRaises(AccessError):
            self.env['migal.agente'].with_user(self.base).widget_abrir('ventas.abrir_vencimientos', 'res.partner', self.cliente.id)

    def test_lista_larga_indica_total_y_limite(self):
        for _ in range(22):
            self.orden()
        res = self.tool({'cliente': str(self.cliente.id)})
        self.assertEqual(res['datos']['total'], 22)
        self.assertEqual(len(res['datos']['cotizaciones_detalle']), 20)
        self.assertTrue(res['avisos'])
        widget = self.env['migal.agente.ventas'].with_user(self.ven)._widget_desde_resultado(res)
        self.assertEqual(len(widget['pasos']), 3)
        self.assertIn('Abre la lista', widget['final'])

    def test_respuesta_ia_una_sola_tabla_sin_lista_repetida(self):
        o = self.orden()
        core = self.env['migal.agente'].with_user(self.ven)
        res = self.tool({'referencia': o.name})
        html, log = core._responder('cuándo vence ' + o.name, 'prueba', 'llm', 'vencimientos-formato', [], [res],
            texto_llm='LISTA REPETIDA DE LA IA: ' + o.name)
        html = str(html)
        self.assertNotIn('LISTA REPETIDA', html)
        self.assertNotIn('Detalle:', html)
        self.assertNotIn('✅', html)
        self.assertEqual(html.count('<table'), 1)
        self.assertEqual(html.count('href="/odoo/sale.order/%s"' % o.id), 1)
        self.assertNotIn(str(o.validity_date), html)
        self.assertIn('S/ ', html)
        self.assertNotIn(' PEN', html)
        self.assertNotIn('<br', html)
        self.assertEqual(log.modo, 'llm')

    def test_formato_no_suprime_respuestas_de_otras_funciones(self):
        core = self.env['migal.agente'].with_user(self.ven)
        otro = self.env['migal.agente.tool.base']._resultado(True, 'ok', 'Otra consulta', 'Otro resultado')
        html, _ = core._responder('consulta', 'prueba', 'llm', 'otra-respuesta-formato', [], [otro],
            texto_llm='Explicación de otra función')
        self.assertIn('Explicación de otra función', str(html))

    def test_vencidas_no_incluye_hoy_futuro_canceladas_ni_revisiones(self):
        vencida = self.orden(-4)
        hoy = self.orden(0)
        futura = self.orden(2)
        cancelada = self.orden(-3, state='cancel')
        anterior = self.orden(-2)
        anterior.current_revision_id = futura
        core = self.env['migal.agente'].with_user(self.ven)
        res = core.ejecutar_herramienta('cotizaciones_vencidas', {'cliente': str(self.cliente.id)})
        self.assertEqual(res['datos']['cotizaciones'], [vencida.name])
        self.assertEqual(res['datos']['consulta'], 'vencidas')
        html = str(core.render_resultado(res))
        self.assertIn('cotización vencida', html)
        self.assertNotIn('próximos', html)
        self.assertNotIn('Vencida no significa', html)
        for o in (hoy, futura, cancelada, anterior):
            self.assertNotIn(o.name, res['datos']['cotizaciones'])
        self.assertNotIn(vencida.name, self.tool({'cliente': str(self.cliente.id)})['datos']['cotizaciones'])
        action = core.widget_abrir('ventas.abrir_vencimientos', 'res.partner', self.cliente.id, {'consulta': 'vencidas'})
        self.assertEqual(action['res_id'], vencida.id)

    def test_vencidas_y_por_vencer_se_distinguen_incluso_con_ia_activa(self):
        vencida = self.orden(-4)
        futura = self.orden(2)
        parametros = self.env['ir.config_parameter'].sudo()
        for key, value in {'llm_enabled': 'True', 'llm_data_ack': 'True', 'llm_api_key': 'PRUEBA-sin-llamadas-externas'}.items():
            parametros.set_param('migal_agente.' + key, value)
        core = self.env['migal.agente'].with_user(self.ven)
        self.assertTrue(core._llm_config()['activo'])
        with patch('odoo.addons.migal_agente.models.migal_agente.llm.run', side_effect=AssertionError('Esta consulta no se delega a la IA')) as run:
            for texto, tool, incluida, excluida in [
                ('cotizaciones vencidas de cliente vencimientos', 'cotizaciones_vencidas', vencida, futura),
                ('cotizaciones x vencer de cliente vencimientos', 'cotizaciones_por_vencer', futura, vencida)]:
                html, log = core.procesar_mensaje(texto, canal='prueba')
                self.assertIn(tool, log.tools_invoked)
                self.assertIn(incluida.name, str(html))
                self.assertNotIn(excluida.name, str(html))
            run.assert_not_called()
        self.assertTrue(core._llm_config()['activo'], 'La preferencia global de IA debe permanecer intacta')
        denegada = core.with_user(self.base).ejecutar_herramienta('cotizaciones_vencidas', {})
        self.assertEqual(denegada['estado'], 'sin_permiso')

    def test_consulta_vencidas_conserva_guardarrailes(self):
        html, log = self.env['migal.agente'].with_user(self.ven).procesar_mensaje(
            'confirma la venta de las cotizaciones vencidas', canal='prueba')
        self.assertEqual(log.resultado, 'bloqueado')

    def test_agenda_compacta_con_acceso_y_detalle_desplegable(self):
        from odoo.tools import html_sanitize
        ordenes = self.env['sale.order']
        for _ in range(6):
            ordenes |= self.orden()
        core = self.env['migal.agente'].with_user(self.ven)
        res = core.ejecutar_herramienta('agenda_comercial', {'persona': str(self.cliente.id)})
        html, _ = core._responder('agenda comercial', 'prueba', 'llm', 'agenda-formato', [], [res],
            texto_llm='NARRACION DUPLICADA DE TODOS LOS PENDIENTES')
        html = str(html_sanitize(str(html)))
        self.assertNotIn('NARRACION DUPLICADA', html)
        self.assertNotIn('Detalle:', html)
        self.assertIn('<details>', html)
        self.assertIn('Ver 1 más', html)
        self.assertIn('Cotización / cliente', html)
        self.assertNotIn('<th>Maestro</th>', html)
        self.assertNotIn('<script>', html)
        for o in ordenes:
            self.assertIn('/odoo/sale.order/%s' % o.id, html)
        self.assertEqual(html.count('Responsable:'), 1)

    def test_propuesta_comercial_un_mensaje_y_un_acceso(self):
        o = self.orden()
        core = self.env['migal.agente'].with_user(self.ven)
        res = core.ejecutar_herramienta('preparar_recuperacion_cotizacion', {'cotizacion': o.name})
        html, _ = core._responder('recuperar ' + o.name, 'prueba', 'llm', 'propuesta-formato', [], [res],
            texto_llm='NARRACION DUPLICADA DEL BORRADOR')
        html = str(html)
        self.assertNotIn('NARRACION DUPLICADA', html)
        self.assertNotIn('<table', html)
        self.assertEqual(html.count('href="/odoo/migal.venta.seguimiento/%s"' % res['res_id']), 1)
        widget = self.env['migal.agente.ventas'].with_user(self.ven)._widget_desde_resultado(res)
        self.assertFalse(widget['pasos'])
        self.assertIn('Revisa', widget['final'])

    def test_marketing_mismo_formato_y_ceros_visibles(self):
        core = self.env['migal.agente'].with_user(self.ven)
        res = core.ejecutar_herramienta('aporte_maestros', {})
        self.assertTrue(res['ok'], res)
        html, _ = core._responder('aporte de maestros', 'prueba', 'llm', 'marketing-formato', [], [res],
            texto_llm='NARRACION DUPLICADA DE APORTES')
        self.assertNotIn('NARRACION DUPLICADA', str(html))
        self.assertIn('Venta comercial', str(html))
        self.assertIn('Clientes', str(html))
        self.assertEqual(core._migal_fecha_breve(0), '0')
        self.assertEqual(core._migal_fecha_breve(False), '—')
