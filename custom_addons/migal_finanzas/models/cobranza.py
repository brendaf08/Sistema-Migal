"""Adaptación de las consultas de cobranza a la fuente comercial vigente.

Las órdenes y los residuales anteriores se leen una sola vez. Los anticipos
sin aplicar se informan aparte: nunca se asignan a documentos por suposición.
"""
import re
from markupsafe import Markup
from odoo import fields, models
from odoo.exceptions import AccessError
from odoo.tools import format_amount, format_date


class CobranzaComercial(models.AbstractModel):
    _inherit = 'migal.agente.cobranzas'

    def _documentos_comerciales(self, partner=None):
        if not any(self.env.user.has_group(g) for g in (
                'account.group_account_invoice', 'sales_team.group_sale_manager')):
            raise AccessError('La gestión de cobranza requiere Finanzas o Gerencia.')
        fuente = self.env['migal.finanzas']
        docs = []
        for order in fuente._ventas(partner).filtered(lambda o: o.state == 'sale' and o.migal_saldo_cobro > 0):
            docs.append({'documento': order.name, 'partner': order.partner_id.commercial_partner_id,
                         'monto': fuente._importe(order, order.migal_saldo_cobro),
                         'vence': order.migal_fecha_vencimiento})
        for line in fuente._apuntes_cliente(partner).filtered(lambda l: l.amount_residual > 0):
            plazo = self.env['migal.agente.tool.estado.cuenta']._plazo(line, self._hoy())
            docs.append({'documento': line.move_id.name, 'partner': line.partner_id.commercial_partner_id,
                         'monto': line.amount_residual, 'vence': fields.Date.to_date(plazo['vencimiento']) if plazo.get('vencimiento') else line.date_maturity or line.move_id.invoice_date_due or line.date})
        return docs

    def _herramientas(self):
        tools = super()._herramientas()
        tools['lista_priorizada_cobranza'] = dict(tools['lista_priorizada_cobranza'],
            description='Ordena los saldos comerciales vencidos de órdenes y documentos anteriores por monto y días de atraso.')
        tools['borrador_recordatorio_pago'] = dict(tools['borrador_recordatorio_pago'],
            description='Prepara un recordatorio individual desde órdenes y documentos anteriores, incluyendo saldos sin fecha acordada. No envía mensajes.')
        return tools

    def lista_priorizada_cobranza(self, limite=20, dias_minimos=1):
        hoy = self._hoy()
        cuentas = []
        for doc in self._documentos_comerciales():
            dias = (hoy - doc['vence']).days if doc['vence'] else 0
            if dias < dias_minimos:
                continue
            cuentas.append(dict(documento=doc['documento'], cliente=doc['partner'].display_name,
                cliente_id=doc['partner'].id, fecha_vencimiento=str(doc['vence']),
                monto_vencido=round(doc['monto'], 2), dias_vencidos=dias,
                puntaje_prioridad=round(doc['monto'] * dias, 2)))
        cuentas.sort(key=lambda c: (-c['puntaje_prioridad'], -c['dias_vencidos'], -c['monto_vencido'], c['cliente'], c['documento']))
        mostradas = [dict(c, prioridad=i) for i, c in enumerate(cuentas[:limite], 1)]
        resumen = {'total_cuentas': len(cuentas), 'cuentas_mostradas': len(mostradas),
            'total_clientes': len({c['cliente_id'] for c in cuentas}),
            'total_vencido': round(sum(c['monto_vencido'] for c in cuentas), 2),
            'monto_mostrado': round(sum(c['monto_vencido'] for c in mostradas), 2),
            'puntaje_total': round(sum(c['puntaje_prioridad'] for c in cuentas), 2)}
        return self._resultado(True, 'alerta' if cuentas else 'ok', 'Lista priorizada de cobranza del día',
            '%s documentos vencidos; saldo %s.' % (len(cuentas), format_amount(self.env, resumen['total_vencido'], self.env.company.currency_id)),
            reglas=['RN-010', 'RN-014'],
            avisos=['Se incluyen órdenes sin factura interna. Los anticipos disponibles se revisan en el estado de cuenta antes de contactar al cliente. No se aplican automáticamente.'],
            datos={'fecha_corte': str(hoy), 'criterio_prioridad': 'monto_vencido * dias_vencidos',
                'limite': limite, 'dias_minimos': dias_minimos, 'cuentas': mostradas, 'resumen': resumen,
                'tabla': {'columnas': ['#', 'Cliente', 'Documento', 'Vencimiento', 'Monto vencido', 'Días vencidos', 'Puntaje'],
                    'filas': [[c['prioridad'], c['cliente'], c['documento'], c['fecha_vencimiento'], c['monto_vencido'], c['dias_vencidos'], c['puntaje_prioridad']] for c in mostradas]}})

    def borrador_recordatorio_pago(self, cliente, tono='cordial', incluir_detalle=True, incluir_por_vencer=True):
        if (cliente or '').strip().lower() in {'todos', 'todos los clientes', 'clientes', '*'} or 'masiv' in (cliente or '').lower():
            return self._resultado(False, 'bloqueado', 'Contacto individual', 'Selecciona un único cliente para preparar el mensaje.', reglas=['RN-022'], escalar_a=['GER'])
        partners = self._buscar_cliente_por_ref(cliente)
        if len(partners) != 1:
            return self._resultado(False, 'ambiguo' if partners else 'error', 'Identificar cliente',
                'Selecciona un cliente único.', datos={'candidatos_ids': partners[:8].ids, 'candidatos': partners[:8].mapped('display_name'), 'requiere_revision_humana': True, 'envio_automatico': False})
        partner, hoy = partners, self._hoy()
        docs = self._documentos_comerciales(partner)
        comprobantes = []
        for doc in docs:
            dias = max((hoy - doc['vence']).days, 0) if doc['vence'] else 0
            if not incluir_por_vencer and not dias:
                continue
            comprobantes.append({'documento': doc['documento'], 'fecha_vencimiento': str(doc['vence']) if doc['vence'] else '',
                'estado': 'vencida' if dias else 'por_vencer', 'dias_vencidos': dias,
                'monto': round(doc['monto'], 2)})
        comprobantes.sort(key=lambda d: (not d['dias_vencidos'], d['fecha_vencimiento'] or '9999', d['documento']))
        vencido = round(sum(d['monto'] for d in comprobantes if d['dias_vencidos']), 2)
        futuro = round(sum(d['monto'] for d in comprobantes if not d['dias_vencidos']), 2)
        situacion = self.env['migal.finanzas']._situacion(partner)
        telefono = re.sub(r'[^\d+]', '', partner.phone or '')
        valido = bool(re.fullmatch(r'\+[1-9]\d{7,14}', telefono))
        fmt = lambda amount: format_amount(self.env, amount, self.env.company.currency_id)
        texto = []
        if comprobantes:
            texto = ['%s %s, le saluda %s de %s.' % ('Hola' if tono == 'cordial' else 'Estimado/a', partner.name, self.env.user.name, self.env.company.name),
                     'Compartimos sus documentos con saldo pendiente de aplicación: %s.' % fmt(vencido + futuro)]
            if vencido:
                texto.append('Saldo con fecha vencida: %s.' % fmt(vencido))
            if incluir_detalle:
                for doc in comprobantes[:10]:
                    plazo = 'fecha acordada %s' % doc['fecha_vencimiento'] if doc['fecha_vencimiento'] else 'sin fecha acordada'
                    texto.append('%s: %s (%s).' % (doc['documento'], fmt(doc['monto']), plazo))
                if len(comprobantes) > 10:
                    texto.append('Hay %s documentos adicionales; adjunte el estado de cuenta completo.' % (len(comprobantes) - 10))
            if situacion['deuda_total'] < vencido + futuro:
                texto.append('Existen abonos o ajustes disponibles. Saldo comercial neto del cliente: %s. Revisaremos su aplicación antes de solicitar un pago.' % fmt(situacion['deuda_total']))
            metodos, titular = self.env['migal.agente.tool.estado.cuenta']._metodos_pago()
            for medio in metodos:
                texto.append('%s: %s' % (medio['metodo'], ' | '.join(medio['lineas'])))
            texto.append('Si ya realizó el abono, compártanos la constancia para revisarlo. Muchas gracias.')
        borrador = '\n'.join(texto)
        mensaje = ('Borrador individual preparado; revise los abonos y el texto antes del envío manual.' if comprobantes
                   else 'No hay documentos incluidos en este filtro. Consulte el estado de cuenta para revisar saldos y abonos.')
        return self._resultado(True, 'alerta' if vencido else 'ok', 'Borrador de recordatorio · ' + partner.display_name, mensaje,
            res=partner, reglas=['RN-010', 'RN-014', 'RN-022'],
            avisos=['No se envió ningún mensaje. Los documentos sin fecha acordada no se consideran vencidos.',
                    'El saldo de documentos y el saldo neto pueden diferir mientras existan anticipos sin aplicar.'],
            controles=[self._control('Revisión humana obligatoria', True, 'El propietario o Finanzas revisa y envía manualmente.'),
                       self._control('Teléfono del cliente', valido, 'Verifique el teléfono antes de contactar al cliente.')],
            datos={'cliente': partner.display_name, 'cliente_id': partner.id, 'telefono': telefono,
                'telefono_valido': valido, 'tono': tono, 'tipo_recordatorio': 'mixto' if vencido and futuro else 'vencido' if vencido else 'preventivo',
                'tiene_deuda': bool(comprobantes), 'fecha_corte': str(hoy), 'monto_vencido': vencido,
                'monto_por_vencer': futuro, 'monto_total': round(vencido + futuro, 2),
                'saldo_neto_cliente': situacion['deuda_total'], 'comprobantes': comprobantes, 'borrador': borrador,
                'requiere_revision_humana': True, 'envio_automatico': False,
                'tabla': {'columnas': ['Campo', 'Contenido'], 'filas': [
                    ['Cliente', partner.display_name], ['Saldo de documentos', fmt(vencido + futuro)],
                    ['Borrador WhatsApp', Markup('<div style="white-space:pre-line">%s</div>') % borrador]]}})
