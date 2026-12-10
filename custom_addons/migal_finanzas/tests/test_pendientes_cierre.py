from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install', 'migal_finanzas')
class TestFinanzasPendientesCierreIntegracion(AccountTestInvoicingCommon):

    def _agente(self):
        return self.env['migal.agente.contabilidad']

    def _consultar_simulado(self, contrato, args):
        if contrato == 'resumen_cartera':
            return {
                'ok': True, 'estado': 'ok', 'simulado': True,
                'titulo': 'Cartera (simulada)', 'mensaje': 'Simulada.',
                'datos': {'por_cobrar': 0.0, 'vencido': 0.0, 'tramos': {'0-30': 0.0, '31-60': 0.0, '61-90': 0.0, '+90': 0.0}},
                'avisos': ['Respuesta SIMULADA.'],
            }
        if contrato == 'resumen_obligaciones':
            return {
                'ok': True, 'estado': 'ok', 'simulado': True,
                'titulo': 'Obligaciones (simuladas)', 'mensaje': 'Simulada.',
                'datos': {'por_pagar': 0.0, 'vencido': 0.0, 'proximos_7_dias': 0.0},
                'avisos': ['Respuesta SIMULADA.'],
            }
        return {'ok': False, 'estado': 'error', 'mensaje': 'no esperado', 'datos': {}}

    def _consultar_fallido(self, contrato, args):
        if contrato == 'resumen_cartera':
            return {'ok': False, 'estado': 'error', 'simulado': False, 'titulo': 'Cartera', 'mensaje': 'No disponible.', 'datos': {}}
        if contrato == 'resumen_obligaciones':
            raise RuntimeError('boom obligaciones')
        return {'ok': False, 'estado': 'error', 'mensaje': 'no esperado', 'datos': {}}

    def _consultar_real(self, contrato, args):
        if contrato == 'resumen_cartera':
            return {
                'ok': True, 'estado': 'ok', 'simulado': False,
                'titulo': 'Cartera', 'mensaje': 'Ok.',
                'datos': {'por_cobrar': 1500.0, 'vencido': 200.0, 'tramos': {}},
                'avisos': [],
            }
        if contrato == 'resumen_obligaciones':
            return {
                'ok': True, 'estado': 'ok', 'simulado': False,
                'titulo': 'Obligaciones', 'mensaje': 'Ok.',
                'datos': {'por_pagar': 800.0, 'vencido': 50.0, 'proximos_7_dias': 100.0},
                'avisos': [],
            }
        return {'ok': False, 'estado': 'error', 'mensaje': 'no esperado', 'datos': {}}

    def test_usa_indicador_contable_de_pagos_sin_conciliar_calculable(self):
        agente = self._agente()
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(3, {'calculable': True, 'motivo': False})):
            res = agente.pendientes_cierre()
        datos = res.get('datos') or {}
        self.assertEqual(datos.get('pagos_sin_conciliar'), 3)
        self.assertTrue(datos.get('pagos_sin_conciliar_calculable'))
        self.assertEqual(datos.get('conciliacion_por_revisar'), 3)
        self.assertTrue(datos.get('conciliacion_por_revisar_calculable'))

    def test_indicador_no_calculable_se_conserva(self):
        agente = self._agente()
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(None, {'calculable': False, 'motivo': 'no disponible'})):
            res = agente.pendientes_cierre()
        datos = res.get('datos') or {}
        self.assertIsNone(datos.get('pagos_sin_conciliar'))
        self.assertFalse(datos.get('pagos_sin_conciliar_calculable'))
        self.assertIsNone(datos.get('conciliacion_por_revisar'))
        self.assertFalse(datos.get('conciliacion_por_revisar_calculable'))
        self.assertEqual(res.get('estado'), 'alerta')
        self.assertFalse(res.get('ok'))

    def test_no_usa_is_matched_para_conciliacion(self):
        agente = self._agente()
        Payment = type(self.env['account.payment'])
        original = Payment._fields

        class _Fields(dict):
            def __contains__(self, key):
                if key == 'is_matched':
                    return False
                return dict.__contains__(self, key)

        fake = _Fields(original)
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(2, {'calculable': True, 'motivo': False})), \
             patch.object(Payment, '_fields', fake):
            res = agente.pendientes_cierre()
        datos = res.get('datos') or {}
        self.assertEqual(datos.get('conciliacion_por_revisar'), 2)
        self.assertTrue(datos.get('conciliacion_por_revisar_calculable'))

    def test_fuentes_simuladas_no_se_presentan_como_saldos_reales(self):
        agente = self._agente()
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_simulado):
            res = agente.pendientes_cierre()
        datos = res.get('datos') or {}
        self.assertIsNone(datos.get('por_cobrar'))
        self.assertIsNone(datos.get('vencido_cobrar'))
        self.assertIsNone(datos.get('por_pagar'))
        self.assertIsNone(datos.get('vencido_pagar'))
        self.assertIsNone(datos.get('proximos_7_dias_pagar'))
        tabla = (datos.get('tabla') or {}).get('filas') or []
        self.assertEqual([f[1] for f in tabla if f[0] == 'Por cobrar'][0], 'No disponible')
        self.assertEqual([f[1] for f in tabla if f[0] == 'Por pagar'][0], 'No disponible')
        self.assertFalse(res.get('ok'))
        self.assertEqual(res.get('estado'), 'alerta')

    def test_fuentes_fallidas_y_excepcion_no_interrumpen(self):
        agente = self._agente()
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_fallido):
            res = agente.pendientes_cierre()
        datos = res.get('datos') or {}
        self.assertIsNone(datos.get('por_cobrar'))
        self.assertIsNone(datos.get('por_pagar'))
        self.assertFalse(res.get('ok'))
        self.assertEqual(res.get('estado'), 'alerta')

    def test_no_duplica_avisos_ni_controles_de_fuentes(self):
        agente = self._agente()
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_simulado):
            res = agente.pendientes_cierre()
        avisos = [str(a) for a in (res.get('avisos') or [])]
        controles = res.get('controles') or []
        cartera_avisos = [a for a in avisos if 'resumen_cartera' in a.lower() or 'cartera' in a.lower()]
        obligaciones_avisos = [a for a in avisos if 'resumen_obligaciones' in a.lower() or 'obligaciones' in a.lower()]
        self.assertLessEqual(len(cartera_avisos), 1)
        self.assertLessEqual(len(obligaciones_avisos), 1)
        controles_cartera = [c for c in controles if 'cartera' in str(c.get('control', '')).lower()]
        controles_oblig = [c for c in controles if 'obligaciones' in str(c.get('control', '')).lower()]
        self.assertLessEqual(len(controles_cartera), 1)
        self.assertLessEqual(len(controles_oblig), 1)

    def test_conserva_avisos_controles_y_diagnostico_contable(self):
        self.init_invoice('out_invoice', partner=self.partner_a, invoice_date=fields.Date.today(), amounts=[10], taxes=[], post=False)
        agente = self._agente()
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_simulado):
            res = agente.pendientes_cierre()
        datos = res.get('datos') or {}
        self.assertEqual(datos.get('estado_contabilidad'), 'alerta')
        self.assertTrue(datos.get('avisos_contabilidad'))
        self.assertIn('tabla_contabilidad', datos)
        self.assertGreater(datos.get('borradores', 0), 0)
        avisos = [str(a) for a in (res.get('avisos') or [])]
        # La aclaración fiscal se muestra cuando hay información de IGV presentada.
        # B3 expone igv_calculable en contexto (no en datos); la señal observable
        # en datos es que el impuesto no haya quedado como no calculable.
        igv_no_calculable = any(
            'no se pudo calcular el impuesto del periodo' in str(a).lower()
            for a in (datos.get('avisos_contabilidad') or []) + avisos
        )
        if not igv_no_calculable:
            self.assertTrue(any('declaración fiscal' in a.lower() for a in avisos))
        else:
            self.assertFalse(any('declaración fiscal' in a.lower() for a in avisos))
        self.assertTrue(any('borrador' in str(c.get('control', '')).lower() or 'borrador' in str(c.get('detalle', '')).lower() for c in (res.get('controles') or [])) or any('borrador' in a.lower() for a in (datos.get('avisos_contabilidad') or [])) or datos.get('borradores', 0) > 0)

    def test_indicadores_financieros_con_fuentes_reales(self):
        agente = self._agente()
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(0, {'calculable': True, 'motivo': False})):
            res = agente.pendientes_cierre()
        datos = res.get('datos') or {}
        self.assertEqual(datos.get('por_cobrar'), 1500.0)
        self.assertEqual(datos.get('por_pagar'), 800.0)
        self.assertEqual(datos.get('vencido_cobrar'), 200.0)
        self.assertEqual(datos.get('vencido_pagar'), 50.0)
        self.assertEqual(datos.get('proximos_7_dias_pagar'), 100.0)
        self.assertEqual(datos.get('conciliacion_por_revisar'), 0)
        self.assertTrue(datos.get('conciliacion_por_revisar_calculable'))
        self.assertIn('cobros_registrados', datos)
        self.assertIn('pagos_registrados', datos)
        self.assertIsInstance(datos.get('cobros_registrados'), (int, float))
        self.assertIsInstance(datos.get('pagos_registrados'), (int, float))

    def test_no_duplica_consultas_interagente(self):
        agente = self._agente()
        llamadas = []

        def _consultar(contrato, args):
            llamadas.append(contrato)
            return self._consultar_real(contrato, args)

        with patch.object(type(agente), '_consultar', side_effect=_consultar):
            res = agente.pendientes_cierre()
        self.assertEqual(llamadas.count('resumen_cartera'), 1)
        self.assertEqual(llamadas.count('resumen_obligaciones'), 1)
        datos = res.get('datos') or {}
        self.assertIn('tabla_contabilidad', datos)
        self.assertIn('cobros_registrados', datos)

    def test_sin_pagos_cobros_ni_revision_no_muestra_aviso_conciliacion(self):
        agente = self._agente()
        pagos_vacios = self.env['account.payment'].browse([])
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(0, {'calculable': True, 'motivo': False})), \
             patch.object(type(self.env['account.payment']), 'search', return_value=pagos_vacios):
            res = agente.pendientes_cierre()
        avisos = [str(a).lower() for a in (res.get('avisos') or [])]
        self.assertFalse(any('conciliado con el banco' in a for a in avisos))

    def test_con_revision_conciliacion_muestra_aviso_breve(self):
        agente = self._agente()
        pagos_vacios = self.env['account.payment'].browse([])
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(2, {'calculable': True, 'motivo': False})), \
             patch.object(type(self.env['account.payment']), 'search', return_value=pagos_vacios):
            res = agente.pendientes_cierre()
        avisos = [str(a).lower() for a in (res.get('avisos') or [])]
        self.assertTrue(any('conciliado con el banco' in a for a in avisos))

    def test_con_pagos_registrados_muestra_aviso_breve(self):
        agente = self._agente()
        # crear un pago registrado real para que el resumen tenga movimientos
        pago = self.env['account.payment'].create({
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': self.partner_a.id,
            'amount': 10.0,
            'date': fields.Date.today(),
            'journal_id': self.company_data['default_journal_bank'].id,
        })
        pago.action_post()
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(0, {'calculable': True, 'motivo': False})):
            res = agente.pendientes_cierre()
        avisos = [str(a).lower() for a in (res.get('avisos') or [])]
        self.assertTrue(any('conciliado con el banco' in a for a in avisos))

    def test_con_info_fiscal_relevante_muestra_aclaracion_fiscal(self):
        agente = self._agente()
        pagos_vacios = self.env['account.payment'].browse([])
        resultado_contable = {
            'ok': True,
            'estado': 'ok',
            'titulo': 'Pendientes de cierre',
            'mensaje': 'Sin puntos pendientes.',
            'datos': {
                'igv_ventas': 10.0,
                'igv_compras': 5.0,
                'pagos_sin_conciliar': 0,
                'pagos_sin_conciliar_calculable': True,
                'borradores': 0,
                'facturas_sin_oc': 0,
                'facturas_sin_oc_calculable': True,
                'fuentes': {
                    'resumen_cartera': {'contrato': 'resumen_cartera', 'estado_fuente': 'real', 'disponible': True, 'simulado': False, 'ok': True, 'estado': 'ok', 'mensaje': ''},
                    'resumen_obligaciones': {'contrato': 'resumen_obligaciones', 'estado_fuente': 'real', 'disponible': True, 'simulado': False, 'ok': True, 'estado': 'ok', 'mensaje': ''},
                },
                'avisos_contabilidad': [],
                'controles_contabilidad': [],
                'estado_contabilidad': 'ok',
            },
            'avisos': [],
            'controles': [],
            'reglas': ['RN-009', 'RN-014'],
        }
        # Estructura real B3: igv_calculable viaja en contexto, no en datos.
        contexto = {'company': self.env.company, 'igv_calculable': True}
        with patch.object(type(self.env['account.payment']), 'search', return_value=pagos_vacios):
            res = agente._enriquecer_pendientes_cierre(resultado_contable, contexto)
        avisos = [str(a).lower() for a in (res.get('avisos') or [])]
        self.assertTrue(any('declaración fiscal' in a for a in avisos))

    def test_con_info_fiscal_relevante_real_b3_muestra_aclaracion_fiscal(self):
        agente = self._agente()
        pagos_vacios = self.env['account.payment'].browse([])
        igv_ok = {
            "calculable": True, "sin_permiso": False, "motivo": False,
            "igv_ventas": 10.0, "igv_compras": 5.0, "igv_neto_periodo": 5.0,
            "igv_identificado": True, "documentos_sin_igv_identificado": 0,
            "impuestos_totales_ventas": 10.0, "impuestos_totales_compras": 5.0,
            "otros_impuestos_ventas": 0.0, "otros_impuestos_compras": 0.0,
            "por_tipo": [],
        }
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(0, {'calculable': True, 'motivo': False})), \
             patch.object(type(self.env['account.payment']), 'search', return_value=pagos_vacios), \
             patch.object(type(agente), '_calcular_igv_periodo', return_value=igv_ok):
            res = agente.pendientes_cierre()
        # El contrato real B3 expone igv_calculable en contexto (no en datos);
        # el enriquecimiento B2 debe detectarlo y mostrar el aviso fiscal.
        avisos = [str(a).lower() for a in (res.get('avisos') or [])]
        self.assertTrue(any('declaración fiscal' in a for a in avisos))

    def test_sin_info_fiscal_relevante_no_muestra_aclaracion_fiscal(self):
        agente = self._agente()
        pagos_vacios = self.env['account.payment'].browse([])
        igv_no = {
            "calculable": False, "sin_permiso": False, "motivo": "sin datos",
            "igv_ventas": 0.0, "igv_compras": 0.0, "igv_neto_periodo": 0.0,
            "igv_identificado": False, "documentos_sin_igv_identificado": 0,
            "impuestos_totales_ventas": 0.0, "impuestos_totales_compras": 0.0,
            "otros_impuestos_ventas": 0.0, "otros_impuestos_compras": 0.0,
            "por_tipo": [],
        }
        with patch.object(type(agente), '_consultar', side_effect=self._consultar_real), \
             patch.object(type(agente), '_indicador_pagos_sin_conciliar', return_value=(0, {'calculable': True, 'motivo': False})), \
             patch.object(type(self.env['account.payment']), 'search', return_value=pagos_vacios), \
             patch.object(type(agente), '_calcular_igv_periodo', return_value=igv_no):
            res = agente.pendientes_cierre()
        avisos = [str(a).lower() for a in (res.get('avisos') or [])]
        self.assertFalse(any('declaración fiscal' in a for a in avisos))
        self.assertFalse(any('keyfacil' in a for a in avisos))
        self.assertFalse(any('campos igv de compatibilidad' in a for a in avisos))
