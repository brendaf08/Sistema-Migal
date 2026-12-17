"""Análisis reproducible de Odoo; la IA elige herramientas y redacta con estos hechos."""
import re
from collections import Counter, defaultdict
from datetime import timedelta
from odoo import fields, models, Command
from .propuesta import autorizar, periodo
from odoo.exceptions import UserError

TEXTO = {'type': 'string', 'minLength': 2, 'maxLength': 120}
DIAS = {'type': 'integer', 'minimum': 1, 'maximum': 730}


def spec(descripcion, metodo, props=None, required=None, borrador=False):
    return {'description': descripcion, 'input_schema': {'type': 'object', 'properties': props or {},
        'required': required or [], 'additionalProperties': False}, 'roles': ['VEN', 'GER'],
        'escritura': 'Solo prepara un borrador individual revisable.' if borrador else 'Ninguna (solo bitácora).',
        'reglas': ['RN-022'], 'metodo': metodo}


class Marketing(models.AbstractModel):
    _inherit = 'migal.agente.marketing'

    def _herramientas(self):
        tools = {**super()._herramientas(),
            'aporte_maestros': spec('Aporte por referencias explícitas en órdenes y POS identificado. Clientes únicos y nuevos; importe confirmado más POS neto sin duplicar órdenes cobradas por POS. No son cobros ni ganancias.', 'aporte_maestros', {'dias': DIAS, 'maestro': TEXTO}),
            'seguimiento_maestros': spec('Maestros con cotizaciones sin cerrar y actividades registradas. No deduce abandono ni atribuye clientes por asociación genérica.', 'seguimiento_maestros', {'dias': DIAS}),
            'preparar_seguimiento_maestro': spec('Prepara un borrador de contacto individual con un maestro, sustentado en sus operaciones. No revela deudas de otros clientes ni envía mensajes.', 'preparar_seguimiento_maestro', {'maestro': TEXTO, 'dias': DIAS}, ['maestro'], True),
            'proponer_beneficio_maestro': spec('Evalúa únicamente políticas activas definidas por Gerencia y prepara un beneficio elegible para aprobación humana; nunca inventa descuentos ni comisiones.', 'proponer_beneficio_maestro', {'maestro': TEXTO}, ['maestro'], True),
            'analizar_no_cierre': spec('Analiza motivos registrados y vencimientos usando el contrato real de Ventas. Vencida no equivale a rechazada; no inventa motivos.', 'analizar_no_cierre', {'dias': DIAS}),
            'preparar_promocion_dirigida': spec('Prepara contacto individual sobre un producto de baja rotación de Suministro, con un cliente o maestro que tiene compras atribuidas en esa categoría. No promete stock libre, precio ni descuento; requiere Gerencia.', 'preparar_promocion_dirigida', {'persona': TEXTO, 'producto': TEXTO, 'dias': DIAS}, ['persona', 'producto'], True)}
        # El registro apunta a este método aunque otro módulo amplíe el método histórico.
        tools['clientes_inactivos'] = spec('Clientes con compras identificadas anteriores y sin compras positivas recientes. Consulta solo bandera de exclusión a Cobranzas; resultados parciales si no hay permiso POS.', 'consultar_reactivacion_clientes', {'dias': DIAS})
        return tools

    def _reconocer(self, texto):
        if re.search(r'aporte (?:de los |de )?maestros|maestros que mas (?:traen|aportan)|ranking de maestros', texto):
            return 'aporte_maestros', {}
        for patron, tool in [(r'(?:prepara|preparar).*seguimiento (?:al |del |con el )?maestro\s+(.+?)[?.!]*$', 'preparar_seguimiento_maestro'),
                             (r'(?:proponer|propon|beneficio para|beneficios para)\s+(?:el maestro |maestro )?(.+?)[?.!]*$', 'proponer_beneficio_maestro'),
                             (r'(?:aporte (?:del |de )maestro|aporte de)\s+(.+?)[?.!]*$', 'aporte_maestros')]:
            match = re.search(patron, texto)
            if match:
                return tool, {'maestro': match.group(1).strip()}
        if re.search(r'aporte (?:de los |de )?maestros|maestros que mas (?:traen|aportan)|ranking de maestros', texto):
            return 'aporte_maestros', {}
        if 'seguimiento de maestros' in texto or 'seguimiento a maestros' in texto:
            return 'seguimiento_maestros', {}
        if 'analiza' in texto and re.search(r'no cierre|cotizaciones perdidas|motivos', texto):
            return 'analizar_no_cierre', {}
        match = re.search(r'promocion dirigida a (.+?) con producto (.+?)[?.!]*$', texto)
        if match:
            return 'preparar_promocion_dirigida', {'persona': match.group(1).strip(), 'producto': match.group(2).strip()}
        return super()._reconocer(texto)

    def _persona(self, referencia, maestro=False):
        texto = str(referencia or '').strip()
        domain = [('company_id', 'in', [False, self.env.company.id])]
        if maestro:
            domain += [('migal_marcador_contacto', '=', 'maestro')]
        Partner = self.env['res.partner']
        if texto.isdigit():
            return Partner.search(domain + [('id', '=', int(texto))], limit=2)
        exactos = Partner.search(domain + ['|', ('name', '=ilike', texto), ('vat', '=', texto)], limit=2)
        return exactos or Partner.search(domain + [('name', 'ilike', texto)], limit=8)

    def _identificar(self, people):
        return self._resultado(False, 'ambiguo' if people else 'error', 'Identificar contacto',
            'Indica un único contacto por nombre exacto o ID; no se atribuyó ninguna compra.',
            datos={'tabla': {'columnas': ['ID', 'Contacto'], 'filas': [[p.id, p.display_name] for p in people]}})

    def _operaciones(self):
        """Fuentes accesibles; sin sudo. POS agrupa líneas y conserva el maestro del origen al devolver."""
        autorizar(self.env)
        company, hoy = self.env.company, self._hoy()
        eventos, avisos = [], []
        orders = self.env['sale.order'].with_context(active_test=False).search([
            ('company_id', '=', company.id), ('current_revision_id', '=', False), ('state', '=', 'sale'),
            ('date_order', '<', fields.Datetime.to_datetime(hoy + timedelta(days=1)))])
        for o in orders:
            eventos.append({'origen': 'sale.order', 'id': o.id, 'ref': o.name, 'cliente': o.partner_id.commercial_partner_id,
                'maestro': o.migal_maestro_id, 'fecha': fields.Date.to_date(o.date_order),
                'importe': o.currency_id._convert(o.amount_total, company.currency_id, company, fields.Date.to_date(o.date_order)),
                'categorias': set(o.order_line.product_id.categ_id.ids)})
        Pos = self.env['pos.order']
        completo = Pos.has_access('read') and self.env['pos.order.line'].has_access('read')
        if completo:
            tickets = Pos.search([('company_id', '=', company.id), ('state', 'in', ['paid', 'done', 'invoiced']),
                ('date_order', '<', fields.Datetime.to_datetime(hoy + timedelta(days=1)))])
            anonimos = 0
            for ticket in tickets:
                grupos = {}
                for l in ticket.lines:
                    original = l.refunded_orderline_id
                    linked = l.sale_order_line_id if 'sale_order_line_id' in l._fields else False
                    origen_sale = original.sale_order_line_id if original and 'sale_order_line_id' in original._fields else False
                    if linked and not original:
                        continue  # La orden ya está en la fuente anterior; POS solo la cobra.
                    ref = original.order_id if original else ticket
                    if not ref.partner_id:
                        anonimos += 1
                        continue
                    master = origen_sale.order_id.migal_maestro_id if origen_sale else ref.migal_maestro_id
                    cliente = origen_sale.order_id.partner_id.commercial_partner_id if origen_sale else ref.partner_id.commercial_partner_id
                    key = (master.id, cliente.id)
                    grupo = grupos.setdefault(key, {'cliente': cliente, 'maestro': master, 'importe': 0., 'categorias': set()})
                    grupo['importe'] += l.price_subtotal_incl
                    grupo['categorias'].add(l.product_id.categ_id.id)
                for grupo in grupos.values():
                    fecha = fields.Date.to_date(ticket.date_order)
                    eventos.append(dict(grupo, origen='pos.order', id=ticket.id, ref=ticket.name, fecha=fecha,
                        importe=ticket.currency_id._convert(grupo['importe'], company.currency_id, company, fecha)))
            if anonimos:
                avisos.append('Las líneas POS sin cliente identificado no se atribuyen a personas ni maestros.')
        else:
            avisos.append('Análisis parcial: tu usuario no tiene acceso a POS. No se puede asegurar inactividad global ni elegibilidad completa.')
        avisos.append('Importe comercial: órdenes confirmadas más POS neto y devoluciones POS, sin duplicar cobros de órdenes. No equivale a cobrado, utilidad o balance contable; otras devoluciones requieren revisar la operación de origen.')
        return eventos, completo, avisos

    def _metricas(self, eventos, maestro, dias):
        limite = self._hoy() - timedelta(days=dias)
        atribuidas = [e for e in eventos if e['maestro'] == maestro and e['fecha'] >= limite]
        por_cliente = defaultdict(float)
        primera = {}
        for e in eventos:
            if e['importe'] > 0:
                cid = e['cliente'].id
                primera[cid] = min(primera.get(cid, e['fecha']), e['fecha'])
        for e in atribuidas:
            por_cliente[e['cliente'].id] += e['importe']
        clientes = {c for c, monto in por_cliente.items() if monto > 0}
        nuevos = {c for c in clientes if primera.get(c, limite) >= limite}
        return {'maestro_id': maestro.id, 'maestro': maestro.display_name, 'clientes': len(clientes),
                'nuevos': len(nuevos), 'importe': self.env.company.currency_id.round(sum(e['importe'] for e in atribuidas)),
                'operaciones': len({(e['origen'], e['id']) for e in atribuidas if e['importe'] > 0}),
                'moneda': self.env.company.currency_id.name}

    def aporte_maestros(self, dias=90, maestro=None):
        periodo(dias)
        eventos, completo, avisos = self._operaciones()
        maestros = self._persona(maestro, True) if maestro else self.env['res.partner'].search([
            ('migal_marcador_contacto', '=', 'maestro'), ('company_id', 'in', [False, self.env.company.id])])
        if maestro and len(maestros) != 1:
            return self._identificar(maestros)
        datos = sorted([self._metricas(eventos, m, dias) for m in maestros], key=lambda d: (-d['clientes'], -d['importe'], d['maestro_id']))
        return self._resultado(True, 'ok' if completo else 'alerta', 'Aporte de maestros de obra',
            '%s maestros con referencias explícitas; periodo de %s días. Nuevo = primera compra positiva accesible en este periodo.' % (len(datos), dias),
            datos={'dias': dias, 'completo': completo, 'maestros': datos, 'tabla': {
                'columnas': ['Maestro', 'Clientes únicos', 'Nuevos en periodo', 'Operaciones', 'Importe comercial', 'Moneda'],
                'filas': [[d['maestro'], d['clientes'], d['nuevos'], d['operaciones'], d['importe'], d['moneda']] for d in datos[:25]]}}, avisos=avisos)

    def seguimiento_maestros(self, dias=90):
        autorizar(self.env)
        periodo(dias)
        result = self._consultar('consultar_cotizaciones_perdidas', {'dias': dias})
        if not result.get('ok') or result.get('simulado'):
            return self._resultado(False, 'alerta', 'Seguimiento no disponible', 'No hay datos reales verificables de Ventas.')
        cases = (result.get('datos') or {}).get('perdidas', [])
        counts = Counter(r['maestro_id'] for r in cases if r.get('maestro_id'))
        maestros = self.env['res.partner'].search([('id', 'in', list(counts))])
        rows = [[m.display_name, counts[m.id], str(m.activity_date_deadline or 'Sin próxima actividad')] for m in maestros]
        return self._resultado(True, 'ok', 'Seguimiento de maestros',
            '%s maestros asociados a casos sin cierre. Revisa el contexto antes de contactar; no se crearon tareas.' % len(maestros),
            datos={'tabla': {'columnas': ['Maestro', 'Casos a revisar', 'Próxima actividad registrada'], 'filas': rows}})

    def _borrador(self, vals):
        Model = self.env['migal.marketing.propuesta']
        domain = [('user_id', '=', self.env.uid), ('destinatario_id', '=', vals['destinatario_id']),
            ('company_id', '=', self.env.company.id), ('tipo', '=', vals['tipo']), ('state', 'in', ['draft', 'submitted', 'approved', 'agendado']), ('hasta', '>=', self._hoy())]
        if vals.get('politica_id'):
            domain += [('politica_id', '=', vals['politica_id'])]
        if vals.get('producto_ids'):
            domain += [('producto_ids', 'in', vals['producto_ids'][0][2])]
        proposal = Model.search(domain, limit=1) or Model.create(vals)
        return self._resultado(True, 'ok', 'Propuesta individual para revisar',
            'Propuesta %s preparada. Revisa sus datos y el mensaje en Odoo; no se envió ni se otorgó ningún beneficio.' % proposal.id,
            datos={'propuesta_id': proposal.id, 'mensaje': proposal.mensaje, 'envio_automatico': False,
                   'tabla': {'columnas': ['Dato', 'Contenido'], 'filas': [['Destinatario', proposal.destinatario_id.display_name], ['Fundamento', proposal.fundamento], ['Mensaje', proposal.mensaje]]}}, res=proposal)

    def preparar_seguimiento_maestro(self, maestro, dias=90):
        periodo(dias)
        people = self._persona(maestro, True)
        if len(people) != 1:
            return self._identificar(people)
        eventos, completo, avisos = self._operaciones()
        metricas = self._metricas(eventos, people, dias)
        pendientes = self.env['sale.order'].search([('company_id', '=', self.env.company.id), ('migal_maestro_id', '=', people.id),
            ('current_revision_id', '=', False), ('state', 'in', ['draft', 'sent']), ('migal_seguimiento_cerrado', '=', False)])
        hechos = '%s clientes con compra neta positiva; %s operaciones atribuidas; %s cotizaciones abiertas accesibles en %s días.' % (
            metricas['clientes'], metricas['operaciones'], len(pendientes), dias)
        if not completo:
            hechos += ' POS no accesible; contexto parcial.'
        # El mensaje no incluye nombres, importes ni deudas de clientes referidos.
        mensaje = 'Hola %s. Le saludamos de %s. Queríamos saber cómo van sus obras y si necesita que revisemos alguna lista de materiales o coordinación pendiente. ¿Cuándo le vendría bien conversar?' % (people.name, self.env.company.name)
        return self._borrador({'name': 'Contacto con ' + people.name, 'tipo': 'relacion', 'destinatario_id': people.id,
            'dias': dias, 'hasta': self._hoy() + timedelta(days=7), 'fundamento': hechos, 'mensaje': mensaje})

    def _evaluar_beneficio(self, maestro, politica, omitir=False):
        hoy = self._hoy()
        if not politica or politica.company_id != self.env.company or politica.state != 'active' or not politica.desde <= hoy <= politica.hasta:
            return False, 'No hay una política vigente de esta compañía.', {}
        eventos, completo, _ = self._operaciones()
        if not completo:
            return False, 'Falta acceso a POS para verificar elegibilidad completa; solicita revisión de Gerencia.', {}
        metrics = self._metricas(eventos, maestro, politica.dias)
        if metrics['clientes'] < politica.min_clientes or metrics['importe'] < politica.min_ventas:
            return False, 'No cumple los mínimos de clientes o importe definidos por Gerencia.', metrics
        # Solo GER aprueba: con acceso a todas las propuestas para detectar duplicados entre vendedores.
        propuestas = self.env['migal.marketing.propuesta'].search([
            ('politica_id', '=', politica.id), ('destinatario_id', '=', maestro.id), ('id', '!=', omitir or 0),
            ('state', 'in', ['approved', 'agendado', 'contactado', 'otorgado'])])
        if propuestas.filtered(lambda p: p.state != 'otorgado'):
            return False, 'Ya hay un beneficio aprobado pendiente de entrega para esta política.', metrics
        ultima = max(filter(None, propuestas.mapped('otorgado_at')), default=False)
        if ultima and (not politica.intervalo_dias or (hoy - fields.Date.to_date(ultima)).days < politica.intervalo_dias):
            return False, 'Ya se entregó el beneficio; no corresponde repetirlo según esta política.', metrics
        return True, 'Cumple los criterios registrados; requiere aprobación y entrega humana.', metrics

    def proponer_beneficio_maestro(self, maestro):
        autorizar(self.env)
        people = self._persona(maestro, True)
        if len(people) != 1:
            return self._identificar(people)
        policies = self.env['migal.marketing.beneficio'].search([('company_id', '=', self.env.company.id),
            ('state', '=', 'active'), ('desde', '<=', self._hoy()), ('hasta', '>=', self._hoy())], order='id')
        if not policies:
            return self._resultado(False, 'bloqueado', 'Primero definir el beneficio',
                'Gerencia debe definir y activar una política desde el agente en la ficha de un maestro. No se inventaron descuentos ni comisiones.')
        motivos = []
        for policy in policies:
            ok, motivo, metrics = self._evaluar_beneficio(people, policy)
            if not ok:
                motivos.append(policy.name + ': ' + motivo)
                continue
            return self._borrador({'name': policy.name + ' · ' + people.name, 'tipo': 'beneficio', 'politica_id': policy.id,
                'destinatario_id': people.id, 'dias': policy.dias, 'hasta': policy.hasta,
                'fundamento': '%s clientes · %.2f %s atribuidos en %s días. %s' % (metrics['clientes'], metrics['importe'], metrics['moneda'], policy.dias, motivo),
                'mensaje': 'Hola %s. En %s quisiéramos coordinar con usted el siguiente beneficio, sujeto a aprobación de Gerencia: %s. Condiciones: %s' % (people.name, self.env.company.name, policy.name, policy.condiciones)})
        return self._resultado(False, 'bloqueado', 'Sin beneficio elegible', ' '.join(motivos))

    def analizar_no_cierre(self, dias=90):
        periodo(dias)
        autorizar(self.env)
        result = self._consultar('consultar_cotizaciones_perdidas', {'dias': dias})
        if not result.get('ok') or result.get('simulado'):
            return self._resultado(False, 'alerta', 'Análisis no disponible', 'No hay datos reales verificables de Ventas.')
        cases = (result.get('datos') or {}).get('perdidas', [])
        counts = Counter(r['motivo'] for r in cases)
        return self._resultado(True, 'ok', 'Motivos de no cierre',
            '%s casos accesibles; vencimiento y cancelación sin motivo no se interpretan como rechazo del cliente.' % len(cases),
            datos={'casos': cases, 'tabla': {'columnas': ['Motivo o situación registrada', 'Casos'], 'filas': [[k, v] for k, v in counts.most_common()]}})

    def consultar_reactivacion_clientes(self, dias=60):
        periodo(dias)
        eventos, completo, avisos = self._operaciones()
        ultima = {}
        for e in eventos:
            if e['importe'] > 0:
                p = e['cliente']
                ultima[p] = max(ultima.get(p, e['fecha']), e['fecha'])
        inactivos = sorted([(p, f) for p, f in ultima.items() if f < self._hoy() - timedelta(days=dias)], key=lambda t: t[1])
        filas, elegibles, por_revisar = [], [], []
        for p, fecha in inactivos[:40]:
            credito = self._consultar('consultar_situacion_credito', {'cliente': p.vat or p.name})
            excluir = (credito.get('datos') or {}).get('excluir')
            if not credito.get('ok') or credito.get('simulado') or not isinstance(excluir, bool) or not completo:
                estado = 'Por revisar'; por_revisar.append(p.display_name)
            elif excluir:
                estado = 'Excluir (bandera de Cobranzas)'
            else:
                estado = 'Candidato para revisión'; elegibles.append(p.display_name)
            filas.append([p.display_name, str(fecha), (self._hoy() - fecha).days, estado])
        return self._resultado(True, 'ok' if completo else 'alerta', 'Clientes para revisar',
            '%s contactos sin compras positivas accesibles recientes. Se muestran hasta 40; no se creó ninguna campaña.' % len(inactivos),
            avisos=avisos, datos={'clientes': elegibles, 'por_revisar': por_revisar, 'tabla': {
                'columnas': ['Cliente', 'Última compra', 'Días', 'Revisión'], 'filas': filas}})

    def preparar_promocion_dirigida(self, persona, producto, dias=90):
        periodo(dias)
        people = self._persona(persona)
        if len(people) != 1:
            return self._identificar(people)
        productos = self.env['product.product'].search([('company_id', 'in', [False, self.env.company.id]),
            '|', ('default_code', '=ilike', producto), ('name', '=ilike', producto)], limit=2)
        if len(productos) != 1:
            raise UserError('Indica el código exacto de un producto; no se eligen sustitutos automáticamente.')
        source = self._consultar('consultar_baja_rotacion', {'dias': dias})
        if not source.get('ok') or source.get('simulado'):
            return self._resultado(False, 'alerta', 'Sin datos verificables', 'Suministro no pudo verificar los candidatos de baja rotación.')
        candidatos = (source.get('datos') or {}).get('productos', [])
        if not any(p.get('producto_id') == productos.id or p.get('producto') == productos.display_name for p in candidatos):
            return self._resultado(False, 'bloqueado', 'Producto no candidato', 'El producto no figura en los candidatos actuales de baja rotación de Suministro.')
        eventos, completo, _ = self._operaciones()
        vinculadas = [e for e in eventos if e['importe'] > 0 and (e['maestro'] == people if people.migal_marcador_contacto == 'maestro' else e['cliente'] == people.commercial_partner_id)
            and productos.categ_id.id in e['categorias']]
        if not vinculadas:
            return self._resultado(False, 'bloqueado', 'Sin afinidad registrada', 'No hay compras atribuidas en esta categoría. No se preparó un contacto genérico sin fundamento.')
        credito = self._consultar('consultar_situacion_credito', {'cliente': people.vat or people.name})
        if not credito.get('ok') or credito.get('simulado') or (credito.get('datos') or {}).get('excluir') is not False:
            return self._resultado(False, 'bloqueado', 'Revisar destinatario', 'Cobranzas no permitió verificar al destinatario como candidato para esta propuesta.')
        return self._borrador({'name': 'Propuesta dirigida · ' + productos.name, 'tipo': 'promocion', 'destinatario_id': people.id,
            'producto_ids': [Command.set(productos.ids)], 'dias': dias, 'hasta': self._hoy() + timedelta(days=7),
            'fundamento': 'Baja rotación verificada por Suministro y compras atribuidas en la categoría %s. El stock físico no garantiza disponibilidad libre.' % productos.categ_id.display_name,
            'mensaje': 'Hola %s. Le saludamos de %s. Queríamos consultar si necesita %s para sus próximos trabajos. Podemos revisar cantidades, disponibilidad y precio vigente con usted, sin compromiso.' % (people.name, self.env.company.name, productos.display_name)})
