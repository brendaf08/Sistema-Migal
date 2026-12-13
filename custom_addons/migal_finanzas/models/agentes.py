from datetime import date, timedelta
from odoo import api, fields, models
from odoo.exceptions import AccessError


class Credito(models.AbstractModel):
    _inherit='migal.agente.cobranzas'

    def consultar_situacion_credito(self, cliente):
        partners=self.env['migal.agente.tool.estado.cuenta']._buscar_cliente(cliente)
        if len(partners)!=1:
            return self._resultado(False,'ambiguo' if partners else 'no_encontrado','Identificar cliente',
                ('Hay %s clientes con ese nombre; indique el nombre completo o el RUC.' % len(partners)) if partners
                else 'No encontré ningún cliente con «%s». Revise el nombre o use el RUC.' % cliente,
                datos={'candidatos_ids':partners.ids})
        d=self.env['migal.finanzas']._situacion(partners)
        limite=partners.credit_limit if 'credit_limit' in partners._fields else 0
        d.update(cliente=partners.display_name,limite_credito=limite,excede_limite=bool(limite and d['deuda_total']>limite),
                 excluir=d['dias_max_vencido']>30 and d['deuda_vencida']>0)
        return self._resultado(True,'alerta' if d['excluir'] or d['excede_limite'] else 'ok','Saldo comercial del cliente',
            'Saldo por órdenes confirmadas: S/ %.2f; vencido: S/ %.2f.'%(d['deuda_total'],d['deuda_vencida']),
            datos=d,avisos=['No es un balance contable ni autoriza crédito. Solo se considera vencido un plazo acordado.'])

    def resumen_cartera(self):
        if not any(self.env.user.has_group(g) for g in (
                'account.group_account_invoice', 'sales_team.group_sale_manager')):
            raise AccessError('El resumen de cartera requiere Finanzas o Gerencia.')
        f = self.env['migal.finanzas']
        hoy = self._hoy()
        tramos = {'por_vencer': 0., '0-30': 0., '31-60': 0., '61-90': 0., '+90': 0.}

        def sumar(importe, dias):
            clave = ('por_vencer' if dias <= 0 else '0-30' if dias <= 30
                     else '31-60' if dias <= 60 else '61-90' if dias <= 90 else '+90')
            tramos[clave] += importe

        orders = f._ventas()
        for order in orders.filtered(lambda o: o.state == 'sale'):
            dias = (hoy - order.migal_fecha_vencimiento).days if order.migal_fecha_vencimiento else 0
            sumar(f._importe(order, order.migal_saldo_cobro), dias)
        lines = f._apuntes_cliente()
        tool = self.env['migal.agente.tool.estado.cuenta']
        for line in lines.filtered(lambda l: l.amount_residual > 0):
            plazo = tool._plazo(line, hoy)
            sumar(line.amount_residual, plazo['dias'] if plazo['con_plazo'] else 0)
        partners = orders.partner_id.commercial_partner_id | lines.partner_id.commercial_partner_id
        situaciones = [f._situacion(p) for p in partners]
        total = sum(d['deuda_total'] for d in situaciones)
        favor = sum(d['saldo_a_favor'] for d in situaciones)
        bruto = sum(tramos.values())
        vencido = bruto - tramos['por_vencer']
        etiquetas = {'por_vencer': 'Por vencer', '0-30': 'Vencido de 0 a 30 días', '31-60': 'Vencido de 31 a 60 días',
                     '61-90': 'Vencido de 61 a 90 días', '+90': 'Vencido hace más de 90 días'}
        return self._resultado(True, 'ok', 'Cartera por cobrar',
            'Por cobrar S/ {:,.2f}; vencido S/ {:,.2f}.'.format(total, vencido),
            datos={'por_cobrar': round(total, 2), 'vencido': round(vencido, 2),
                   'tramos': {k: round(v, 2) for k, v in tramos.items()},
                   'saldo_a_favor': round(favor, 2), 'saldo_ordenes_antes_anticipos': round(bruto, 2),
                   'tabla': {'columnas': ['Tramo', 'Saldo'],
                             'filas': [[etiquetas[k], 'S/ {:,.2f}'.format(v)] for k, v in tramos.items()]}},
            avisos=['Incluye órdenes comerciales y saldos contables anteriores sin duplicar pagos. '
                    'Los tramos se muestran antes de compensar anticipos; los créditos no se compensan entre clientes.'])


class EstadoCuenta(models.AbstractModel):
    _inherit='migal.agente.tool.estado.cuenta'

    def generar(self, cliente, fecha_desde=None, fecha_hasta=None):
        if not any(self.env.user.has_group(g) for g in (
                'account.group_account_invoice', 'sales_team.group_sale_manager')):
            raise AccessError('El estado de cuenta requiere Finanzas o Gerencia.')
        partners = self._buscar_cliente(cliente)
        if len(partners) != 1:
            return self._resultado(False, 'ambiguo' if partners else 'no_encontrado', 'Identificar cliente',
                ('Hay %s clientes con ese nombre; indique el nombre completo o el RUC.' % len(partners)) if partners
                else 'No encontré ningún cliente con «%s». Revise el nombre o use el RUC.' % cliente,
                datos={'candidatos_ids': partners.ids})
        partner = partners
        f = self.env['migal.finanzas']
        company = self.env.company
        currency = company.currency_id
        hoy = self._hoy()
        hasta = fields.Date.to_date(fecha_hasta) if fecha_hasta else hoy
        desde = fields.Date.to_date(fecha_desde) if fecha_desde else date(hasta.year, hasta.month, 1)
        if desde > hasta:
            desde, hasta = hasta, desde
        orders = f._ventas(partner)
        lines = f._apuntes_cliente(partner)
        rows = []
        docs = []
        sin_aplicar = []
        for order in orders:
            fecha = fields.Datetime.context_timestamp(self, order.date_order).date()
            if order.state == 'sale':
                rows.append((fecha, 0, order.name, 'Orden confirmada', f._importe(order, order.amount_total), 0, 'Ventas'))
                if order.migal_saldo_cobro > 0:
                    venc = order.migal_fecha_vencimiento
                    dias = (hoy - venc).days if venc else 0
                    docs.append({'documento': order.name, 'tipo': 'Orden de venta', 'tipo_cliente': 'Orden',
                        'fecha': str(fecha), 'fecha_txt': self._fmt(fecha), 'origen': 'Ventas',
                        'operacion': order.migal_codigo_comprobante or order.name,
                        'vencimiento': str(venc) if venc else '', 'vencimiento_txt': self._fmt(venc),
                        'dias_vencido': max(dias, 0), 'dias': dias, 'con_plazo': bool(venc),
                        'plazo': self._fmt(venc) if venc else 'Sin fecha acordada',
                        'estado_plazo': 'Vencido' if dias > 0 else 'Por vencer' if venc else 'Sin fecha acordada',
                        'excedido': dias > 0, 'antiguedad': self._antiguedad(dias),
                        'importe': f._importe(order, order.amount_total),
                        'pendiente': f._importe(order, order.migal_saldo_cobro)})
            for pago in order.migal_cobro_ids.filtered(lambda p: p.state in ('paid', 'in_process')
                    and p.move_id.state == 'posted' and not p.move_id.reversal_move_ids.filtered(lambda m: m.state == 'posted')):
                importe = pago.currency_id._convert(pago.amount, currency, company, pago.date)
                rows.append((pago.date, 1, pago.name or order.name, 'Abono a ' + order.name, 0, importe, 'Cobranza'))
                if order.state == 'cancel':
                    sin_aplicar.append({'documento': pago.name, 'fecha': str(pago.date),
                        'tipo': 'Venta cancelada: revisar devolución', 'referencia': order.name,
                        'importe': importe, 'por_aplicar': importe})
        # Apuntes previos y anticipos verdaderamente disponibles. El importe
        # aplicado a una factura queda conciliado: no se resta otra vez.
        for line in lines:
            tipo, referencia, origen = self._origen(line)
            rows.append((line.date, 1 if line.credit else 0, line.move_id.name,
                         tipo, line.debit, line.credit, origen))
            if line.amount_residual > 0:
                vence = line.date_maturity or line.move_id.invoice_date_due or line.date
                dias = (hoy - vence).days if vence else 0
                docs.append(dict(self._plazo(line, hoy), **{
                    'documento': line.move_id.name, 'tipo': tipo, 'tipo_cliente': self._tipo_cliente(tipo),
                    'fecha': str(line.move_id.invoice_date or line.date),
                    'fecha_txt': self._fmt(line.move_id.invoice_date or line.date),
                    'origen': 'Contabilidad anterior', 'operacion': referencia,
                    'vencimiento': str(vence) if vence else '', 'dias_vencido': max(dias, 0),
                    'antiguedad': self._antiguedad(dias), 'importe': line.balance,
                    'pendiente': line.amount_residual}))
            elif line.amount_residual < 0:
                sin_aplicar.append({'documento': line.move_id.name, 'fecha': str(line.date),
                    'tipo': tipo, 'referencia': referencia, 'importe': -line.balance,
                    'por_aplicar': -line.amount_residual})
        rows.sort(key=lambda x: (x[0], x[1], x[2]))
        anterior = sum(cargo - abono for fecha, _, _, _, cargo, abono, _ in rows if fecha < desde)
        saldo = anterior
        movimientos = []
        for fecha, _, ref, tipo, cargo, abono, origen in rows:
            if desde <= fecha <= hasta:
                saldo += cargo - abono
                movimientos.append({'fecha': str(fecha), 'fecha_txt': self._fmt(fecha),
                    'documento': ref, 'referencia': tipo, 'tipo': tipo,
                    'tipo_cliente': 'Orden' if tipo == 'Orden confirmada' else self._tipo_cliente(tipo),
                    'importe': cargo - abono, 'origen': origen,
                    'cargo': cargo, 'abono': abono, 'saldo': currency.round(saldo)})
        total = sum(doc['pendiente'] for doc in docs)
        anticipos = sum(pago['por_aplicar'] for pago in sin_aplicar)
        vencido = sum(doc['pendiente'] for doc in docs if doc['excedido'])
        por_origen = {}
        for doc in docs:
            por_origen[doc['origen']] = por_origen.get(doc['origen'], 0) + doc['pendiente']
        metodos, titular = self._metodos_pago()
        datos = {'cliente': partner.display_name, 'cliente_id': partner.id,
            'documento_identidad': partner.vat or '', 'company_id': company.id, 'company_name': company.name,
            'moneda': currency.name, 'simbolo': currency.symbol,
            'fecha_desde': str(desde), 'fecha_hasta': str(hasta), 'fecha_consulta': str(hoy),
            'fecha_desde_txt': self._fmt(desde), 'fecha_hasta_txt': self._fmt(hasta), 'fecha_consulta_txt': self._fmt(hoy),
            'saldo_anterior': currency.round(anterior), 'movimientos': movimientos, 'saldo_periodo': currency.round(saldo),
            'documentos_pendientes': docs, 'pagos_sin_aplicar': sin_aplicar,
            'total_documentos': currency.round(total), 'total_sin_aplicar': currency.round(anticipos),
            'total_pendiente': currency.round(total - anticipos), 'total_vencido': currency.round(vencido),
            'informativo': [], 'antiguedad': [{'tramo': tramo, 'importe': sum(
                doc['pendiente'] for doc in docs if doc['antiguedad'] == tramo)} for tramo in (
                    'Por vencer', '1-30 días', '31-60 días', '61-90 días', 'Más de 90 días')],
            'pendiente_por_origen': por_origen, 'telefono': partner.phone or '',
            'metodos_pago': metodos, 'pago_titular': titular,
            'tabla': {'columnas': ['Documento', 'Saldo', 'Vencimiento'],
                      'filas': [[doc['documento'], round(doc['pendiente'], 2), doc['plazo']] for doc in docs]}}
        return self._resultado(True, 'generado', 'Estado de cuenta · ' + partner.display_name,
            'Saldo pendiente %s %.2f; vencido %s %.2f.' % (
                currency.symbol, datos['total_pendiente'], currency.symbol, vencido),
            datos=datos, res=partner, avisos=[
                'Las órdenes sin factura interna generan deuda comercial desde su confirmación. '
                'Los documentos contables anteriores conservan su saldo y sus conciliaciones. '
                'Este informe no emite comprobantes ni reconoce ingresos contables.'])


class Obligaciones(models.AbstractModel):
    _inherit='migal.agente.pagos'

    def _herramientas(self):
        tools=super()._herramientas()
        tools['facturas_por_vencer']=dict(tools['facturas_por_vencer'],description='Compras confirmadas con saldo pendiente de pago; no requiere facturas internas.')
        return tools

    def _acciones_widget(self,record):
        actions=super()._acciones_widget(record)
        return [dict(a,label='Compras por pagar',descripcion='Compromisos comerciales con este proveedor') if a.get('id')=='facturas_por_vencer' else a for a in actions]

    def resumen_obligaciones(self):
        f = self.env['migal.finanzas']
        lines = f._apuntes_proveedor()
        orders = f._compras()
        hoy = self._hoy()
        saldos = {}
        vencido = proximos = 0.
        for order in orders:
            partner = order.partner_id.commercial_partner_id.id
            saldo = f._importe(order, order.migal_saldo)
            saldos[partner] = saldos.get(partner, 0) + saldo
            if order.migal_fecha_pago and order.migal_fecha_pago < hoy:
                vencido += saldo
            elif order.migal_fecha_pago and order.migal_fecha_pago <= hoy + timedelta(days=7):
                proximos += saldo
        for line in lines:
            partner = line.partner_id.commercial_partner_id.id
            saldo = -line.amount_residual
            saldos[partner] = saldos.get(partner, 0) + saldo
            if saldo > 0 and line.date_maturity and line.date_maturity < hoy:
                vencido += saldo
            elif saldo > 0 and line.date_maturity and line.date_maturity <= hoy + timedelta(days=7):
                proximos += saldo
        total = sum(max(saldo, 0) for saldo in saldos.values())
        return self._resultado(True, 'ok', 'Compromisos con proveedores',
            'Por pagar %.2f; vencido %.2f.' % (total, vencido),
            datos={'por_pagar': round(total, 2), 'vencido': round(vencido, 2),
                   'proximos_7_dias': round(proximos, 2)},
            avisos=['Compras nuevas y saldos contables anteriores sin duplicar pagos. '
                    'Los vencimientos se muestran antes de compensar anticipos de cada proveedor.'])

    def facturas_por_vencer(self, dias=7, proveedor=None):
        f = self.env['migal.finanzas']
        hoy = self._hoy()
        limite = hoy + timedelta(days=dias)
        lines = f._apuntes_proveedor().filtered(lambda l: l.amount_residual < 0
            and (not l.date_maturity or l.date_maturity <= limite))
        orders = f._compras().filtered(lambda o: o.migal_saldo > 0
            and (not o.migal_fecha_pago or o.migal_fecha_pago <= limite))
        if proveedor:
            orders = orders.filtered(lambda o: proveedor.casefold() in o.partner_id.display_name.casefold())
            lines = lines.filtered(lambda l: proveedor.casefold() in l.partner_id.display_name.casefold())
        filas = [[o.name, o.partner_id.display_name, str(o.migal_fecha_pago or 'Sin acordar'),
                  round(o.migal_saldo, 2), 'Vencido' if o.migal_fecha_pago and o.migal_fecha_pago < hoy else 'Pendiente'] for o in orders]
        filas += [[l.move_id.name, l.partner_id.display_name, str(l.date_maturity or 'Sin acordar'),
                   round(-l.amount_residual, 2), 'Vencido' if l.date_maturity and l.date_maturity < hoy else 'Pendiente'] for l in lines]
        return self._resultado(True, 'ok', 'Documentos pendientes de pago',
            '%s documentos requieren seguimiento.' % len(filas),
            datos={'facturas': list(dict.fromkeys(fila[0] for fila in filas)),
                   'vencidas': list(dict.fromkeys(fila[0] for fila in filas if fila[-1] == 'Vencido')),
                   'tabla': {'columnas': ['Documento', 'Proveedor', 'Fecha acordada', 'Saldo', 'Estado'], 'filas': filas}},
            avisos=['El contrato conserva su nombre técnico. Incluye compras nuevas y documentos anteriores; no genera facturas.'])


class Privacidad(models.AbstractModel):
    _inherit='migal.agente'

    def _sanear_credito_marketing(self,res):
        res=dict(res)
        res.pop('para_llm',None)
        res['datos']={k:v for k,v in (res.get('datos') or {}).items() if k in ('cliente','excluir')}
        res['titulo']='Elegibilidad comercial'
        res['mensaje']='Revisar elegibilidad antes de proponer una campaña.'
        res['controles']=[]
        res['avisos']=['Una consulta fallida no acredita elegibilidad.'] if not res.get('ok') else []
        return res

    def _registrar_interno(self,canal,texto,traza,res,agente=None):
        if agente=='marketing' and 'consultar_situacion_credito' in texto:
            res=self._sanear_credito_marketing(res)
        return super()._registrar_interno(canal,texto,traza,res,agente=agente)

    @api.model
    def consultar(self,desde,herramienta,args,*,traza=None):
        res=super().consultar(desde,herramienta,args,traza=traza)
        if desde=='marketing' and herramienta=='consultar_situacion_credito':
            res=self._sanear_credito_marketing(res)
        return res


class Marketing(models.AbstractModel):
    _inherit='migal.agente.marketing'

    def clientes_inactivos(self,dias=60):
        hoy=self._hoy(); ultima={}
        for o in self.env['sale.order'].search([('state','=','sale')]):
            p=o.partner_id.commercial_partner_id
            fecha=o.date_order.date()
            ultima[p]=max(ultima.get(p,fecha),fecha)
        filas=[]; revisar=[]
        for p,fecha in sorted(ultima.items(),key=lambda x:x[1]):
            if (hoy-fecha).days<dias: continue
            r=self._consultar('consultar_situacion_credito',{'cliente':p.vat or p.name})
            if not r.get('ok') or r.get('simulado') or 'excluir' not in (r.get('datos') or {}):
                elegible='Por revisar'; revisar.append(p.display_name)
            else: elegible='Excluir' if r['datos']['excluir'] else 'Candidato'
            filas.append([p.display_name,str(fecha),(hoy-fecha).days,elegible])
        return self._resultado(True,'alerta' if revisar else 'ok','Clientes inactivos',
            '%s clientes sin compras recientes; %s requieren verificar crédito.'%(len(filas),len(revisar)),
            datos={'clientes':[f[0] for f in filas],'por_revisar':revisar,'tabla':{
                'columnas':['Cliente','Última compra','Días','Elegibilidad'],'filas':filas}},
            avisos=['Solo propuestas. Gerencia debe aprobar las campañas; no se envían mensajes.'])


class ResumenFinanciero(models.AbstractModel):
    _inherit='migal.agente.contabilidad'

    def _enriquecer_pendientes_cierre(self, resultado, contexto):
        resultado = super()._enriquecer_pendientes_cierre(resultado, contexto)
        anterior = resultado if isinstance(resultado, dict) else {}
        datos_base = dict(anterior.get('datos') or {})
        fuentes = datos_base.get('fuentes') if isinstance(datos_base.get('fuentes'), dict) else {}

        def _fuente(nombre, claves):
            info = fuentes.get(nombre) if isinstance(fuentes.get(nombre), dict) else {}
            disponible = bool(info.get('disponible')) and info.get('estado_fuente') == 'real' and not info.get('simulado')
            valores = {}
            for clave in claves:
                valor = datos_base.get(clave)
                valores[clave] = valor if disponible and isinstance(valor, (int, float)) and not isinstance(valor, bool) else None
            return {
                'info': info,
                'disponible': disponible,
                'simulado': bool(info.get('simulado')),
                'ok': bool(info.get('ok')),
                'estado': info.get('estado'),
                'mensaje': info.get('mensaje') or '',
                'valores': valores,
            }

        cartera = _fuente('resumen_cartera', ('por_cobrar', 'vencido_cobrar'))
        obligaciones = _fuente('resumen_obligaciones', ('por_pagar', 'vencido_pagar', 'proximos_7_dias_pagar'))

        pagos = self.env['account.payment'].search([
            ('company_id', '=', self.env.company.id),
            ('state', 'in', ('paid', 'in_process')),
        ])
        pagos = pagos.filtered(
            lambda p: p.move_id.state == 'posted'
            and not p.move_id.reversal_move_ids.filtered(lambda m: m.state == 'posted')
        )

        def importe(p):
            return p.currency_id._convert(p.amount, self.env.company.currency_id, self.env.company, p.date)

        cobros = sum(importe(p) for p in pagos if p.payment_type == 'inbound' and p.partner_type == 'customer')
        salidas = sum(importe(p) for p in pagos if p.payment_type == 'outbound' and p.partner_type == 'supplier')

        revisar_calculable = bool(datos_base.get('pagos_sin_conciliar_calculable'))
        revisar = datos_base.get('pagos_sin_conciliar') if revisar_calculable else None
        if revisar_calculable and (isinstance(revisar, bool) or not isinstance(revisar, int)):
            revisar = None
            revisar_calculable = False

        avisos = list(anterior.get('avisos') or [])
        controles = list(anterior.get('controles') or [])
        contexto_base = contexto if isinstance(contexto, dict) else {}
        hay_info_igv = bool(contexto_base.get('igv_calculable', datos_base.get('igv_calculable')))
        if hay_info_igv:
            aviso_fiscal = 'Este resumen es informativo y no sustituye la declaración fiscal.'
            if aviso_fiscal not in avisos:
                avisos.append(aviso_fiscal)

        hay_movimientos_pago = bool(cobros or salidas)
        hay_revision_conciliacion = bool(revisar_calculable and revisar)
        if hay_movimientos_pago or hay_revision_conciliacion:
            aviso_conciliacion = 'Un pago registrado no significa que ya esté conciliado con el banco.'
            if aviso_conciliacion not in avisos:
                avisos.append(aviso_conciliacion)

        fuentes_no_disponibles = []
        for nombre, fuente in (('resumen_cartera', cartera), ('resumen_obligaciones', obligaciones)):
            if not fuente['disponible']:
                fuentes_no_disponibles.append(nombre)

        contabilidad_alerta = bool(anterior.get('estado') == 'alerta' or not anterior.get('ok'))
        hay_alerta = contabilidad_alerta or bool(fuentes_no_disponibles) or not revisar_calculable or bool(revisar)
        estado = 'alerta' if hay_alerta else 'ok'
        ok = bool(anterior.get('ok')) and not contabilidad_alerta and not fuentes_no_disponibles and revisar_calculable and not bool(revisar)

        def _fmt_monto(valor):
            return round(valor, 2) if isinstance(valor, (int, float)) and not isinstance(valor, bool) else 'No disponible'

        filas = [
            ['Por cobrar', _fmt_monto(cartera['valores'].get('por_cobrar'))],
            ['Por pagar', _fmt_monto(obligaciones['valores'].get('por_pagar'))],
            ['Cobros registrados', round(cobros, 2)],
            ['Pagos registrados', round(salidas, 2)],
            ['Conciliación por revisar', revisar if revisar_calculable else 'No calculable'],
        ]

        mensaje = anterior.get('mensaje') or 'Revise saldos comerciales, anticipos y conciliación de caja/banco.'
        if revisar_calculable and revisar:
            mensaje = '%s %s pago(s) por revisar.' % (mensaje, revisar)

        datos = dict(datos_base)
        datos.update({
            'por_cobrar': cartera['valores'].get('por_cobrar'),
            'por_pagar': obligaciones['valores'].get('por_pagar'),
            'vencido_cobrar': cartera['valores'].get('vencido_cobrar'),
            'vencido_pagar': obligaciones['valores'].get('vencido_pagar'),
            'proximos_7_dias_pagar': obligaciones['valores'].get('proximos_7_dias_pagar'),
            'cobros_registrados': round(cobros, 2),
            'pagos_registrados': round(salidas, 2),
            'conciliacion_por_revisar': revisar,
            'conciliacion_por_revisar_calculable': revisar_calculable,
            'tabla': {'columnas': ['Concepto', 'Valor'], 'filas': filas},
        })

        return self._resultado(
            ok,
            estado,
            anterior.get('titulo') or 'Control financiero operativo',
            mensaje,
            datos=datos,
            avisos=avisos,
            controles=controles,
            reglas=anterior.get('reglas') or ['RN-009', 'RN-014'],
        )
