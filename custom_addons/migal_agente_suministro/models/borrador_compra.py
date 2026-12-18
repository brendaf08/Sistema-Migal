"""Propuesta de compra a partir del diagnóstico y las tarifas de Suministro."""
from collections import defaultdict

from odoo import api, fields, models
from odoo.tools import float_compare, format_date


class AgenteSuministro(models.AbstractModel):
    _inherit = "migal.agente.suministro"

    def _evaluar_borrador_compra(self, cotizacion, fecha_requerida, producto=None):
        titulo = "Borrador de compra"
        compra = self.env["purchase.order"]
        if not compra.has_access("read") or not self.env["sale.order"].has_access("read"):
            return self._resultado(False, "sin_permiso", titulo, "Se necesita acceso a Compras y a la cotización.")

        diagnostico = self.diagnosticar_faltantes(cotizacion, fecha_requerida)
        if not diagnostico["ok"]:
            return self._resultado(False, diagnostico["estado"], titulo, diagnostico["mensaje"])

        orden = self.env["sale.order"].browse(diagnostico["res_id"])
        if orden.company_id != self.env.company:
            return self._resultado(False, "bloqueado", titulo, "Cambia a la compañía de la cotización.")

        fecha = fields.Date.to_date(fecha_requerida)
        detalle = diagnostico["datos"]["detalle_faltantes"]
        productos = self.env["product.product"].browse([linea["producto_id"] for linea in detalle])
        productos = productos.filtered("purchase_ok")
        if producto:
            productos &= producto
        detalle = [d for d in detalle if d["producto_id"] in productos.ids and d["saldo_si_traslado"] > 0]
        if not detalle:
            return self._resultado(
                True, "sin_resultados", titulo, "No queda un faltante de compra tras considerar la cobertura y los posibles traslados.",
                reglas=["RN-011", "RN-012"], res=orden,
            )

        abiertas = defaultdict(list)
        lineas_compra = self.env["purchase.order.line"].search([
            ("company_id", "=", orden.company_id.id),
            ("order_id.picking_type_id.warehouse_id", "=", orden.warehouse_id.id),
            ("state", "in", ("draft", "sent", "to approve", "purchase")),
            ("product_id", "in", [d["producto_id"] for d in detalle]),
            ("display_type", "=", False),
        ], order="date_planned, id")
        for linea in lineas_compra:
            articulo = linea.product_id
            pendiente = linea.product_uom_id._compute_quantity(
                linea.product_qty - linea.qty_received, articulo.uom_id, round=False,
            )
            if float_compare(pendiente, 0, precision_rounding=articulo.uom_id.rounding) <= 0:
                continue
            abierta = linea.order_id
            planificada = fields.Datetime.context_timestamp(self, linea.date_planned).date() if linea.date_planned else None
            abiertas[articulo.id].append({
                "referencia": abierta.name,
                "estado": abierta.state,
                "cantidad": pendiente,
                "fecha": planificada.isoformat() if planificada else None,
            })

        propuestas, filas = [], []
        for datos in detalle:
            articulo = self.env["product.product"].browse(datos["producto_id"])
            saldo = datos["saldo_si_traslado"]
            compras = abiertas[articulo.id]
            existente = compra.search([
                ("migal_origen_cotizacion_id", "=", orden.id),
                ("migal_producto_borrador_id", "=", articulo.id),
                ("state", "!=", "cancel"),
            ], limit=1)
            candidatas = [o for o in self._opciones_proveedores(articulo, saldo, fecha) if o["aplica"]]
            en_plazo = [o for o in candidatas if o["llegada_estimada"] <= fecha.isoformat()]
            proveedor = (en_plazo or candidatas or [None])[0]
            propuestas.append({
                **datos,
                "cantidad_propuesta": saldo,
                "compras_abiertas": compras,
                "proveedor_sugerido": proveedor,
                "borrador_id": existente.id or False,
            })
            estados_compra = dict(compra._fields["state"]._description_selection(self.env))
            pendientes = ", ".join(
                f'{c["referencia"]} ({estados_compra[c["estado"]]}, {c["cantidad"]:g} {datos["unidad"]}, '
                f'{c["fecha"] or "sin fecha"})' for c in compras
            ) or "Sin compras abiertas para el producto en este almacén."
            campos = [
                ("Cantidad propuesta", f'{saldo:g} {datos["unidad"]}'),
                ("Motivo", f'Pedido {datos["pedido"]:g} · Libre {datos["libre_origen"]:g} · '
                 f'Recepción en plazo {datos["recepcion_en_plazo"]:g} · '
                 f'Traslado posible {sum(t["cantidad"] for t in datos["traslados"]):g}'),
                ("Compras abiertas", pendientes),
                ("Proveedor sugerido", proveedor["proveedor"] if proveedor else "Sin tarifa vigente aplicable"),
            ]
            if proveedor:
                campos.append(("Llegada estimada", proveedor["llegada_estimada"] + (
                    " (fuera de plazo)" if not en_plazo else ""
                )))
            if existente:
                campos.append(("Solicitud existente", existente.name))
            filas.append(self._fila_vertical(articulo.display_name, campos))

        return self._resultado(
            True, "ok", titulo,
            f"{orden.name} · Fecha requerida {format_date(self.env, fecha)}. "
            "Abre la cotización y pulsa «Preparar borrador de compra» para revisar y guardar la solicitud.",
            reglas=["RN-011", "RN-012"], res=orden,
            avisos=[
                "El saldo supone que los traslados propuestos se concretan. "
                "Las recepciones confirmadas en plazo ya están descontadas. "
                "Valida las demás compras abiertas, la tarifa y la llegada antes de guardar.",
            ],
            datos={"propuestas": propuestas, "tabla": {"columnas": ["Producto"], "filas": filas}},
        )

    def proponer_borrador_compra(self, referencia, fecha_requerida):
        return self._evaluar_borrador_compra(referencia, fecha_requerida)


class MigalAgenteSuministroWidget(models.AbstractModel):
    _inherit = "migal.agente"

    @api.model
    def widget_contexto(self, res_model=False, res_id=False):
        ctx = super().widget_contexto(res_model, res_id)
        res_id = self._id_seguro(res_id)
        if res_model == "sale.order" and res_id and self.env.user.has_group("purchase.group_purchase_user"):
            orden = self.env[res_model].browse(res_id).exists()
            if orden and orden.has_access("read") and orden.state in ("draft", "sent"):
                accion = {
                    "id": "suministro_borrador_compra", "label": "Preparar borrador de compra",
                    "icon": "fa-shopping-cart", "descripcion": "Revisar el faltante y el proveedor", "abrir": True,
                }
                ctx["acciones"].append(accion)
                if ctx.get("pestanas"):
                    ctx["pestanas"].append({
                        "id": "suministro-compra", "label": "Abastecimiento",
                        "icon": accion["icon"], "acciones": [accion],
                    })
        return ctx

    def _widget_abrir(self, accion, record, params=None):
        if accion == "suministro_borrador_compra" and record._name == "sale.order":
            if self.env.user.has_group("purchase.group_purchase_user") and record.state in ("draft", "sent"):
                return {
                    "type": "ir.actions.act_window", "name": "Preparar borrador de compra",
                    "res_model": "migal.suministro.borrador.compra",
                    "view_mode": "form", "views": [(False, "form")], "target": "new",
                    "context": {"default_cotizacion_id": record.id},
                }
            return False
        return super()._widget_abrir(accion, record, params=params)


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    migal_origen_cotizacion_id = fields.Many2one("sale.order", copy=False, readonly=True, ondelete="set null")
    migal_producto_borrador_id = fields.Many2one("product.product", copy=False, readonly=True)
    _migal_borrador_compra_activo_uniq = models.UniqueIndex(
        "(migal_origen_cotizacion_id, migal_producto_borrador_id) WHERE state <> 'cancel'",
        "Ya existe una solicitud de compra de MIGAL para este producto y cotización.",
    )
