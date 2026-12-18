"""Propuestas de despacho basadas en las salidas nativas de Odoo.

Las consultas de este archivo son de solo lectura. La persona de Almacén revisa
las cantidades y continúa el picking en Odoo.
"""
import re

from markupsafe import Markup

from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.float_utils import float_round


class AgenteSuministroLogistica(models.AbstractModel):
    _inherit = "migal.agente.suministro"

    def _herramientas(self):
        herramientas = super()._herramientas()
        herramientas["proponer_despacho_parcial"] = {
            "description": (
                "Prepara una propuesta de cantidades para una salida existente de una venta confirmada. "
                "También muestra el saldo y la recepción vinculada al consultar una compra. Solo calcula. "
                "No reserva, modifica ni valida movimientos de inventario."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "referencia": {"type": "string", "minLength": 3, "maxLength": 40},
                },
                "required": ["referencia"],
                "additionalProperties": False,
            },
            "roles": ["ALM"],
            "escritura": "Ninguna. Calcula una propuesta de lectura para revisión de Almacén.",
            "reglas": ["RN-018", "RN-015"],
            "metodo": "proponer_despacho_parcial",
        }
        return herramientas

    def _reconocer(self, texto):
        m = re.fullmatch(
            r"(?:propuesta de despacho|proponer despacho|revisar saldo de despacho)"
            r"(?: para| de) ([a-z0-9][a-z0-9/-]{2,39})",
            texto.rstrip(" ?."),
        )
        if m:
            return "proponer_despacho_parcial", {"referencia": m.group(1).upper()}
        return super()._reconocer(texto)

    def _acciones_widget(self, record):
        acciones = list(super()._acciones_widget(record) or [])
        autorizado = self.env.user.has_group("stock.group_stock_user")
        disponible = (
            record._name == "sale.order" and record.state == "sale"
        ) or (
            record._name == "purchase.order" and record.state in ("purchase", "done")
        ) or (
            record._name == "stock.picking"
            and (
                (record.picking_type_code == "outgoing" and record.state not in ("done", "cancel"))
                or (record.picking_type_code == "incoming" and record.state == "done" and record.purchase_id)
            )
        )
        if autorizado and disponible:
            acciones.append({
                "id": "proponer_despacho_parcial",
                "label": "Propuesta de despacho",
                "icon": "fa-truck",
                "descripcion": "Revisar reservado, disponible y saldo por entregar",
                "principal": True,
            })
        return acciones

    def _argumentos_widget(self, accion, record, params):
        if accion == "proponer_despacho_parcial" and record._name in (
            "sale.order", "purchase.order", "stock.picking",
        ):
            return {"referencia": record.name}
        return super()._argumentos_widget(accion, record, params)

    def proponer_despacho_parcial(self, referencia):
        referencia = (referencia or "").strip()
        titulo = "Propuesta preliminar de despacho"
        if not referencia:
            return self._resultado(False, "error", titulo, "Indica la venta, compra o salida que deseas revisar.")

        modelos = ("sale.order", "stock.picking", "stock.move", "stock.quant")
        if not all(self.env[modelo].has_access("read") for modelo in modelos):
            return self._resultado(
                False, "sin_permiso", titulo,
                "Se necesita acceso de lectura a Ventas e Inventario para calcular la propuesta.",
            )

        compra_legible = self.env["purchase.order"].has_access("read")
        dominio = [("name", "=", referencia), ("company_id", "=", self.env.company.id)]
        encontrados = []
        modelos_busqueda = ["sale.order", "stock.picking"]
        if compra_legible:
            modelos_busqueda.append("purchase.order")
        for modelo in modelos_busqueda:
            registro = self.env[modelo].search(dominio, limit=1)
            if registro:
                encontrados.append(registro)
        if not encontrados:
            if not compra_legible and re.fullmatch(r"[A-Za-z]{1,4}\d{3,}", referencia):
                return self._resultado(
                    False, "sin_permiso", titulo,
                    "No puedes consultar la orden de compra. Abre la recepción de Inventario o solicita lectura de Compras.",
                )
            return self._resultado(False, "error", titulo, f"No encontré {referencia} en esta compañía.")
        if len(encontrados) > 1:
            return self._resultado(
                False, "ambiguo", titulo,
                "La referencia coincide con más de un documento. Abre el documento desde su ficha.",
                datos={"candidatos_ids": [r.id for r in encontrados]},
            )

        origen = encontrados[0]
        try:
            origen.check_access("read")
        except AccessError:
            return self._resultado(False, "sin_permiso", titulo, "No tienes permiso para leer el documento.")

        compra = origen if origen._name == "purchase.order" else self.env["purchase.order"]
        salida_seleccionada = origen if origen._name == "stock.picking" else self.env["stock.picking"]
        recepcion_seleccionada = self.env["stock.picking"]
        referencia_compra = compra.name if compra else False
        if origen._name == "sale.order":
            venta = origen
        elif origen._name == "purchase.order":
            venta = origen.migal_origen_cotizacion_id
            if not venta and origen.origin:
                venta = self.env["sale.order"].search([
                    ("name", "=", origen.origin), ("company_id", "=", self.env.company.id),
                ], limit=1)
        elif origen.picking_type_code == "outgoing":
            venta = origen.sale_id or origen.move_ids.sale_line_id.order_id[:1]
        else:
            recepcion_seleccionada = origen
            salida_seleccionada = self.env["stock.picking"]
            referencia_compra = origen.origin or False
            if compra_legible and origen.purchase_id:
                compra = origen.purchase_id
                referencia_compra = compra.name
                venta = compra.migal_origen_cotizacion_id
            else:
                venta = origen.migal_origen_cotizacion_id
            if not venta and origen.origin:
                venta = self.env["sale.order"].search([
                    ("name", "=", origen.origin), ("company_id", "=", self.env.company.id),
                ], limit=1)

        if not venta:
            return self._resultado(
                False, "sin_resultados", titulo,
                "El documento no está vinculado a una cotización de este caso. No inferí una relación.",
                res=origen,
            )
        try:
            venta.check_access("read")
        except AccessError:
            return self._resultado(
                False, "sin_permiso", titulo,
                "El documento vinculado existe, pero tu usuario no puede consultar la cotización. Solicita acceso a Ventas.",
                res=origen,
            )
        if venta.company_id != self.env.company:
            return self._resultado(False, "bloqueado", titulo, "Cambia a la compañía de la venta.", res=venta)
        if venta.state != "sale":
            return self._resultado(
                False, "bloqueado", titulo,
                "La cotización todavía no está confirmada. No se propone una salida antes de la aceptación humana.",
                res=venta,
            )

        if salida_seleccionada and salida_seleccionada.picking_type_code == "outgoing":
            salidas = salida_seleccionada
        else:
            salidas = venta.picking_ids.filtered(
                lambda p: p.picking_type_code == "outgoing" and p.state not in ("done", "cancel")
            )
        if not salidas:
            return self._resultado(
                True, "sin_resultados", titulo,
                f"{venta.name} no tiene una salida pendiente. Revisa el historial de pickings.",
                reglas=["RN-018"], res=venta,
            )

        filas, propuestas = [], []
        libre_restante = {}
        for salida in salidas.sorted(lambda p: (p.scheduled_date or p.create_date, p.id)):
            try:
                salida.check_access("read")
            except AccessError:
                return self._resultado(
                    False, "sin_permiso", titulo,
                    "Tu usuario no puede consultar una de las salidas vinculadas. Solicita acceso a Inventario.",
                    res=venta,
                )
            for movimiento in salida.move_ids.filtered(
                lambda m: m.state not in ("done", "cancel") and m.product_id.is_storable
            ):
                producto = movimiento.product_id
                unidad = movimiento.product_uom
                pendiente = max(movimiento.product_uom_qty, 0.0)
                reservado = min(max(movimiento.quantity, 0.0), pendiente)
                clave = (movimiento.location_id.id, producto.id, unidad.id)
                if clave not in libre_restante:
                    libre_base = max(
                        producto.with_context(location=movimiento.location_id.id).free_qty, 0.0,
                    )
                    libre_restante[clave] = producto.uom_id._compute_quantity(
                        libre_base, unidad, round=False,
                    )
                adicional = min(max(pendiente - reservado, 0.0), libre_restante[clave])
                libre_restante[clave] = max(libre_restante[clave] - adicional, 0.0)
                propuesto = min(pendiente, reservado + adicional)
                saldo = max(pendiente - propuesto, 0.0)
                propuesto = float_round(propuesto, precision_rounding=unidad.rounding)
                saldo = float_round(saldo, precision_rounding=unidad.rounding)
                cantidad_base = unidad._compute_quantity(propuesto, producto.uom_id, round=False)
                peso = cantidad_base * (producto.weight or 0.0)
                propuestas.append({
                    "picking": salida.name,
                    "producto": producto.display_name,
                    "producto_id": producto.id,
                    "pendiente": pendiente,
                    "reservado": reservado,
                    "disponible_adicional": adicional,
                    "propuesto": propuesto,
                    "saldo": saldo,
                    "unidad": unidad.name,
                    "peso_kg": peso,
                })
                filas.append([
                    salida.name, producto.display_name, f"{pendiente:g} {unidad.name}",
                    f"{reservado:g} {unidad.name}", f"{propuesto:g} {unidad.name}",
                    f"{saldo:g} {unidad.name}", f"{peso:,.2f} kg",
                ])

        total_peso = sum(linea["peso_kg"] for linea in propuestas)
        cantidades_por_producto = {}
        for linea in propuestas:
            clave = (linea["producto"], linea["unidad"])
            cantidades_por_producto[clave] = cantidades_por_producto.get(clave, 0.0) + linea["propuesto"]
        resumen_cantidades = "; ".join(
            f"{producto}: {cantidad:g} {unidad}"
            for (producto, unidad), cantidad in cantidades_por_producto.items()
        ) or "sin cantidades disponibles para proponer"
        detalle_recepcion = []
        if compra and compra._name == "purchase.order":
            entradas = compra.picking_ids.filtered(
                lambda p: p.picking_type_code == "incoming" and p.state == "done"
            )
        elif recepcion_seleccionada:
            entradas = recepcion_seleccionada.filtered(lambda p: p.state == "done")
        else:
            entradas = self.env["stock.picking"]
        if entradas:
            detalle_recepcion = [{
                "referencia": entrada.name,
                "fecha": fields.Datetime.to_string(entrada.date_done) if entrada.date_done else False,
                "productos": [{
                    "producto": move.product_id.display_name,
                    "cantidad": move.quantity,
                    "unidad": move.product_uom.name,
                } for move in entrada.move_ids if move.product_id],
            } for entrada in entradas]

        faltante = any(linea["saldo"] > 0 for linea in propuestas)
        mensajes = [
            "Propuesta informativa. Almacén revisa las cantidades en el picking y decide si reserva y valida.",
            "No se modificó stock, reserva, cantidad hecha ni estado de ninguna transferencia.",
            "Flota [SIM]: ACT-02 volquete de 3 580 kg en mantenimiento preventivo alternado; ACT-01 baranda "
            "de 2 500 kg para la primera salida; ACT-06 eléctrico de 500 kg para una ruta cercana. "
            "Almacén/Transporte verifican volumen, ruta, carga útil y aptitud. El agente no asigna vehículo.",
        ]
        if detalle_recepcion:
            recibidas_por_producto = {}
            for entrada in detalle_recepcion:
                for linea in entrada["productos"]:
                    clave = (linea["producto"], linea["unidad"])
                    recibidas_por_producto[clave] = recibidas_por_producto.get(clave, 0.0) + linea["cantidad"]
            recibidas = [
                f"{producto}: {cantidad:g} {unidad}"
                for (producto, unidad), cantidad in recibidas_por_producto.items()
            ]
            mensajes.append(
                f"Recepción vinculada a {referencia_compra or 'la venta'}: {len(detalle_recepcion)} entrada(s) validada(s), "
                f"recibido por producto: {', '.join(recibidas) or 'sin cantidades recibidas'}."
            )
        saldo_venta_por_producto = {}
        for linea in venta.order_line.filtered(lambda l: l.product_id and not l.display_type):
            pendiente_venta = max(linea.product_uom_qty - linea.qty_delivered, 0.0)
            if pendiente_venta <= 0:
                continue
            clave = (linea.product_id.display_name, linea.product_uom.name)
            saldo_venta_por_producto[clave] = saldo_venta_por_producto.get(clave, 0.0) + pendiente_venta
        saldos_venta = [{
            "producto": producto, "cantidad": cantidad, "unidad": unidad,
        } for (producto, unidad), cantidad in saldo_venta_por_producto.items()]
        if saldos_venta:
            resumen_saldos = "; ".join(
                f"{linea['producto']}: {linea['cantidad']:g} {linea['unidad']}" for linea in saldos_venta
            )
            mensajes.append(f"Saldo aún pendiente de entregar en la venta: {resumen_saldos}.")
        return self._resultado(
            True, "alerta" if faltante else "ok", titulo,
            f"{venta.name}: {len(salidas)} salida(s) pendiente(s), "
            f"cantidades propuestas: {resumen_cantidades}; peso estimado {total_peso:,.2f} kg.",
            reglas=["RN-018", "RN-015"], res=salida_seleccionada or recepcion_seleccionada or venta,
            avisos=mensajes,
            datos={
                "cotizacion": venta.name,
                "compra": referencia_compra,
                "recepciones": detalle_recepcion,
                "propuestas": propuestas,
                "saldo_venta": saldos_venta,
                "peso_total_kg": total_peso,
                "tabla": {
                    "columnas": ["Salida", "Producto", "Pendiente", "Reservado", "Propuesta", "Saldo", "Peso estimado"],
                    "filas": filas,
                },
            },
        )


class PurchaseOrderAprobacionGerencia(models.Model):
    _inherit = "purchase.order"

    def _migal_puede_autorizar_compra(self):
        return self.env.user.has_group("migal_agente_suministro.group_compra_gerencia")

    def _migal_exigir_gerencia(self, mensaje):
        if self.filtered(lambda orden: orden.state in ("draft", "sent", "to approve", "purchase", "done")) \
                and not self._migal_puede_autorizar_compra():
            raise AccessError(mensaje)

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("state") in ("purchase", "done") for vals in vals_list) \
                and not self._migal_puede_autorizar_compra():
            raise AccessError("Solo Gerencia puede crear una orden de compra confirmada (RN-012).")
        return super().create(vals_list)

    def button_confirm(self):
        self._migal_exigir_gerencia(
            "Solo Gerencia puede confirmar una orden de compra con proveedor (RN-012)."
        )
        return super().button_confirm()

    def button_approve(self, force=False):
        self._migal_exigir_gerencia(
            "Solo Gerencia puede autorizar una orden de compra con proveedor (RN-012)."
        )
        return super().button_approve(force=force)

    def write(self, vals):
        if vals.get("state") in ("purchase", "done"):
            self._migal_exigir_gerencia(
                "Solo Gerencia puede cambiar una orden de compra a confirmada (RN-012)."
            )
        return super().write(vals)


class StockPickingConformidad(models.Model):
    _inherit = "stock.picking"

    migal_origen_cotizacion_id = fields.Many2one(
        "sale.order", related="purchase_id.migal_origen_cotizacion_id", store=True, readonly=True, index=True,
    )
    migal_conformidad_ids = fields.One2many(
        "migal.suministro.entrega.conformidad", "picking_id", string="Conformidad de obra",
    )
    migal_conformidad_count = fields.Integer(compute="_compute_migal_conformidad_count")

    @api.depends("migal_conformidad_ids")
    def _compute_migal_conformidad_count(self):
        for picking in self:
            picking.migal_conformidad_count = len(picking.migal_conformidad_ids)

    def action_migal_registrar_conformidad(self):
        self.ensure_one()
        if not self.env.user.has_group("stock.group_stock_user"):
            raise AccessError(_("Solo Almacén puede registrar la conformidad de obra."))
        self.check_access("read")
        if self.state != "done" or self.picking_type_code != "outgoing":
            raise UserError(_("La conformidad se registra después de validar una salida."))
        existente = self.migal_conformidad_ids[:1]
        if existente:
            existente.check_access("read")
            return {
                "type": "ir.actions.act_window", "name": _("Conformidad de obra"),
                "res_model": existente._name, "res_id": existente.id,
                "view_mode": "form", "views": [(False, "form")], "target": "current",
            }
        return {
            "type": "ir.actions.act_window", "name": _("Registrar conformidad de obra"),
            "res_model": "migal.suministro.entrega.conformidad", "view_mode": "form",
            "views": [(False, "form")], "target": "current",
            "context": {"default_picking_id": self.id},
        }


class ConformidadEntrega(models.Model):
    _name = "migal.suministro.entrega.conformidad"
    _description = "Constancia humana de recepción de una entrega"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "fecha desc, id desc"

    name = fields.Char(required=True, readonly=True, copy=False)
    picking_id = fields.Many2one("stock.picking", required=True, readonly=True, ondelete="restrict", index=True)
    sale_order_id = fields.Many2one(related="picking_id.sale_id", store=True, readonly=True)
    company_id = fields.Many2one(related="picking_id.company_id", store=True, readonly=True)
    fecha = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    receptor = fields.Char(required=True, tracking=True)
    documento_receptor = fields.Char(string="Documento (opcional)")
    observacion = fields.Text()
    saldo_pendiente = fields.Text(readonly=True)
    line_ids = fields.One2many("migal.suministro.entrega.conformidad.linea", "conformidad_id", readonly=True)

    _picking_unico = models.Constraint(
        "unique(picking_id)", "Esta salida ya tiene una constancia de recepción de obra.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.user.has_group("stock.group_stock_user"):
            raise AccessError(_("Solo Almacén puede registrar la conformidad de obra."))
        preparados = []
        for vals in vals_list:
            picking = self.env["stock.picking"].browse(vals.get("picking_id")).exists()
            if not picking:
                raise UserError(_("Selecciona una salida existente."))
            picking.check_access("read")
            receptor = str(vals.get("receptor") or "").strip()
            if not receptor:
                raise UserError(_("Indica el nombre de la persona que recibió la entrega."))
            if picking.company_id != self.env.company or picking.state != "done" \
                    or picking.picking_type_code != "outgoing":
                raise UserError(_("Solo se registra conformidad para una salida validada de esta compañía."))
            if picking.migal_conformidad_ids:
                raise UserError(_("La salida ya tiene una constancia. Abre el registro existente."))
            lineas = picking.move_ids.filtered(lambda m: m.state == "done" and m.quantity > 0)
            if not lineas:
                raise UserError(_("La salida no contiene cantidades validadas para certificar."))
            sale = picking.sale_id or picking.move_ids.sale_line_id.order_id[:1]
            saldos = defaultdict(float)
            if sale:
                for linea_venta in sale.order_line.filtered(lambda l: l.product_id and not l.display_type):
                    pendiente = max(linea_venta.product_uom_qty - linea_venta.qty_delivered, 0.0)
                    if pendiente:
                        clave = (linea_venta.product_id.display_name, linea_venta.product_uom.name)
                        saldos[clave] += pendiente
            saldo = "\n".join(
                f"{producto}: {cantidad:g} {unidad}"
                for (producto, unidad), cantidad in saldos.items()
            ) or "Sin saldo pendiente de venta asociado."
            vals.update({
                "name": vals.get("name") or _("Conformidad de %(picking)s", picking=picking.name),
                "receptor": receptor,
                "fecha": fields.Datetime.now(),
                "saldo_pendiente": saldo,
                "line_ids": [(0, 0, {
                    "product_id": move.product_id.id,
                    "cantidad": move.product_uom._compute_quantity(move.quantity, move.product_uom, round=False),
                    "uom_id": move.product_uom.id,
                }) for move in lineas],
            })
            preparados.append(vals)
        registros = super().create(preparados)
        for registro in registros:
            registro.picking_id.message_post(
                body=Markup(
                    "<p>Almacén registró conformidad de obra para <b>%s</b>.</p>"
                        "<p>Receptor: %s. Saldo pendiente de la venta al registrar:<br/>%s</p>"
                ) % (registro.picking_id.name, registro.receptor, registro.saldo_pendiente),
                subtype_xmlid="mail.mt_note",
            )
        return registros


class ConformidadEntregaLinea(models.Model):
    _name = "migal.suministro.entrega.conformidad.linea"
    _description = "Cantidad validada incluida en la constancia de entrega"
    _order = "id"

    conformidad_id = fields.Many2one(
        "migal.suministro.entrega.conformidad", required=True, ondelete="cascade", index=True,
    )
    product_id = fields.Many2one("product.product", required=True, readonly=True)
    cantidad = fields.Float(required=True, readonly=True, digits="Product Unit")
    uom_id = fields.Many2one("uom.uom", required=True, readonly=True)

