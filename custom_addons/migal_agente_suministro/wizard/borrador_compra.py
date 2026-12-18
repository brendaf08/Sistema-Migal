from datetime import timedelta

from markupsafe import Markup
from psycopg2 import errors

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_date


class MigalSuministroBorradorCompra(models.TransientModel):
    _name = "migal.suministro.borrador.compra"
    _description = "Preparar borrador de compra MIGAL"

    cotizacion_id = fields.Many2one("sale.order", required=True, readonly=True)
    productos_ids = fields.Many2many("product.product", compute="_compute_productos_ids")
    producto_id = fields.Many2one("product.product", required=True, string="Producto")
    fecha_requerida = fields.Date(required=True, default=fields.Date.context_today)
    propuesta_html = fields.Html(readonly=True)
    tarifa_id = fields.Many2one("product.supplierinfo", string="Tarifa de proveedor")
    tarifas_ids = fields.Many2many("product.supplierinfo")
    cantidad = fields.Float(readonly=True, digits="Product Unit", string="Cantidad en inventario")
    validar_compras = fields.Boolean(string="Revisé los traslados, la llegada y las compras abiertas")
    revisado = fields.Boolean(readonly=True)
    detalle_revisado = fields.Json(readonly=True)

    @api.model
    def default_get(self, fields_list):
        valores = super().default_get(fields_list)
        if "fecha_requerida" in fields_list and valores.get("cotizacion_id"):
            cotizacion = self.env["sale.order"].browse(valores["cotizacion_id"]).exists()
            if cotizacion and cotizacion.commitment_date:
                valores["fecha_requerida"] = fields.Date.to_date(cotizacion.commitment_date)
        return valores

    @api.depends("cotizacion_id.order_line.product_id")
    def _compute_productos_ids(self):
        for wizard in self:
            wizard.productos_ids = wizard.cotizacion_id.order_line.product_id.filtered(
                lambda p: p.is_storable and p.purchase_ok,
            )

    @api.onchange("producto_id", "fecha_requerida")
    def _limpiar_propuesta(self):
        self.update({
            "propuesta_html": False, "tarifa_id": False, "tarifas_ids": [Command.clear()],
            "cantidad": 0, "validar_compras": False, "revisado": False, "detalle_revisado": False,
        })

    def _propuesta(self):
        self.ensure_one()
        self.check_access("write")
        if not self.env.user.has_group("purchase.group_purchase_user"):
            raise AccessError(_("Se necesita el rol de Compras para preparar un borrador."))
        self.cotizacion_id.check_access("read")
        if not self.producto_id or self.producto_id not in self.productos_ids:
            raise UserError(_("Elige un producto comprable de la cotización."))
        resultado = self.env["migal.agente.suministro"]._evaluar_borrador_compra(
            self.cotizacion_id.name, self.fecha_requerida, self.producto_id,
        )
        if resultado["ok"] and resultado["res_id"] != self.cotizacion_id.id:
            raise UserError(_("La referencia ya pertenece a otra revisión. Abre la cotización vigente."))
        return resultado

    def action_revisar(self):
        resultado = self._propuesta()
        propuesta = next(iter(resultado["datos"].get("propuestas", [])), None)
        if propuesta and propuesta["borrador_id"]:
            return self._abrir_compra(propuesta["borrador_id"])

        agente = self.env["migal.agente.suministro"]
        opciones = agente._opciones_proveedores(self.producto_id, propuesta["cantidad_propuesta"], self.fecha_requerida) \
            if propuesta else []
        aplicables = [o for o in opciones if o["aplica"]]
        sugerida = propuesta["proveedor_sugerido"] if propuesta else None
        html = self.env["migal.agente"].render_resultado(resultado)
        if opciones:
            html += self.env["migal.agente"].render_resultado(agente._resultado_comparacion(
                self.producto_id, propuesta["cantidad_propuesta"], self.fecha_requerida, opciones,
            ))
        self.write({
            "propuesta_html": html, "cantidad": propuesta["cantidad_propuesta"] if propuesta else 0,
            "tarifa_id": sugerida["tarifa_id"] if sugerida else False,
            "tarifas_ids": [Command.set([o["tarifa_id"] for o in aplicables])],
            "validar_compras": False, "revisado": bool(aplicables),
            "detalle_revisado": self._detalle_revision(propuesta, aplicables) if propuesta else False,
        })
        return {
            "type": "ir.actions.act_window", "name": self._description, "res_model": self._name,
            "res_id": self.id, "view_mode": "form", "views": [(False, "form")], "target": "new",
        }

    def action_guardar_borrador(self):
        self.ensure_one()
        resultado = self._propuesta()
        propuesta = next(iter(resultado["datos"].get("propuestas", [])), None)
        if propuesta and propuesta["borrador_id"]:
            return self._abrir_compra(propuesta["borrador_id"])
        if not (self.revisado and self.validar_compras and propuesta):
            raise UserError(_("Vuelve a calcular y revisa la propuesta antes de guardar."))

        articulo = self.producto_id
        saldo = propuesta["cantidad_propuesta"]
        tarifa = self.tarifa_id
        agente = self.env["migal.agente.suministro"]
        candidatas = [o for o in agente._opciones_proveedores(articulo, saldo, self.fecha_requerida) if o["aplica"]]
        if self.detalle_revisado != self._detalle_revision(propuesta, candidatas):
            raise UserError(_("Cambió el faltante, las compras abiertas o las tarifas. Calcula y revisa la propuesta nuevamente."))
        opcion = next((o for o in candidatas if o["tarifa_id"] == tarifa.id), None)
        if not opcion:
            raise UserError(_("La tarifa ya no está disponible para esta cantidad. Vuelve a calcular la propuesta."))

        orden = self.cotizacion_id
        compra = self.env["purchase.order"]
        try:
            with self.env.cr.savepoint():
                borrador = compra.create({
                    "partner_id": tarifa.partner_id.id,
                    "company_id": orden.company_id.id,
                    "picking_type_id": orden.warehouse_id.in_type_id.id,
                    "currency_id": tarifa.currency_id.id,
                    "state": "draft",
                    "origin": orden.name,
                    "migal_origen_cotizacion_id": orden.id,
                    "migal_producto_borrador_id": articulo.id,
                    "order_line": [Command.create({
                        "product_id": articulo.id,
                        "product_uom_id": tarifa.product_uom_id.id,
                        "product_qty": opcion["cantidad_proveedor"],
                        "price_unit": tarifa.price,
                        "discount": tarifa.discount,
                        "date_planned": fields.Datetime.now() + timedelta(days=tarifa.delay),
                    })],
                })
                borrador.message_post(
                    body=Markup(
                        "<p>Propuesta de Suministro para %s · Fecha requerida %s.</p>"
                        "<p>Faltante calculado: %s %s. Recepción en plazo: %s. Traslado posible: %s. "
                        "Compras abiertas revisadas: %s.</p>"
                        "<p>Compras revisa los términos. Gerencia autoriza el compromiso (RN-012).</p>"
                    ) % (
                        orden.name, format_date(self.env, self.fecha_requerida), f"{saldo:g}", articulo.uom_id.name,
                        f'{propuesta["recepcion_en_plazo"]:g}',
                        f'{sum(t["cantidad"] for t in propuesta["traslados"]):g}',
                        ", ".join(dict.fromkeys(c["referencia"] for c in propuesta["compras_abiertas"])) or "ninguna",
                    ),
                    subtype_xmlid="mail.mt_note",
                )
        except errors.UniqueViolation as exc:
            if exc.diag.constraint_name != "purchase_order_migal_borrador_compra_activo_uniq":
                raise
            raise UserError(_("Ya se creó una solicitud para este producto y cotización. Vuelve a calcular.")) from exc
        return self._abrir_compra(borrador.id)

    def _detalle_revision(self, propuesta, tarifas):
        return {"cotizacion_id": self.cotizacion_id.id, "fecha": self.fecha_requerida.isoformat(),
                "propuesta": propuesta, "tarifas": tarifas}

    def _abrir_compra(self, compra_id):
        return {
            "type": "ir.actions.act_window", "name": "Solicitud de cotización",
            "res_model": "purchase.order", "res_id": compra_id,
            "view_mode": "form", "views": [(False, "form")], "target": "current",
        }
