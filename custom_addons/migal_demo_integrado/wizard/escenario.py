from datetime import timedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError


class EscenarioIntegrado(models.TransientModel):
    _name = "migal.demo.integrado.escenario"
    _description = "Preparar escenario integrado MIGAL"

    company_id = fields.Many2one(
        "res.company", required=True, readonly=True, default=lambda self: self.env.company,
    )
    warehouse_id = fields.Many2one("stock.warehouse", required=True, string="Almacén de la demo")
    vendedor_id = fields.Many2one("res.users", required=True, string="Vendedor responsable")
    cotizacion_id = fields.Many2one("sale.order", readonly=True)
    mensaje = fields.Text(readonly=True)

    @api.model
    def default_get(self, fields_list):
        valores = super().default_get(fields_list)
        almacen = self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], order="sequence, id", limit=1,
        )
        grupo_vendedores = self.env.ref("sale_order_request.group_sale_order_request_salesperson")
        vendedor = self.env["res.users"].search([
            ("active", "=", True), ("share", "=", False),
            ("company_ids", "in", self.env.company.id),
            ("group_ids", "in", grupo_vendedores.id),
        ], order="id", limit=1)
        if "warehouse_id" in fields_list:
            valores["warehouse_id"] = almacen.id
        if "vendedor_id" in fields_list:
            valores["vendedor_id"] = vendedor.id
        return valores

    def action_cargar_escenario(self):
        self.ensure_one()
        if not self.env.user.has_group("migal_demo_integrado.group_migal_demo_preparador"):
            raise AccessError(_("Solo Administración puede preparar el escenario demostrativo."))
        if self.company_id != self.env.company:
            raise UserError(_("Cambia a la compañía del escenario antes de cargarlo."))
        orden = self._cargar_escenario()
        self.write({
            "cotizacion_id": orden.id,
            "mensaje": _(
                "Escenario sintético listo. Se crearon o reutilizaron productos, contactos, tarifas y una "
                "cotización abierta. No se generaron SOV, órdenes de compra ni transferencias."
            ),
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Cotización del escenario MIGAL"),
            "res_model": "sale.order",
            "res_id": orden.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }

    def _cargar_escenario(self):
        self.ensure_one()
        almacen = self.warehouse_id
        almacen.check_access("read")
        if almacen.company_id != self.company_id or not almacen.lot_stock_id:
            raise UserError(_("Selecciona un almacén de la compañía con ubicación de existencias."))
        vendedor = self.vendedor_id
        vendedor.check_access("read")
        if not vendedor.active or vendedor.share or self.company_id not in vendedor.company_ids:
            raise UserError(_("Selecciona un vendedor interno activo con acceso a la compañía del caso."))
        if not vendedor.has_group("sale_order_request.group_sale_order_request_salesperson"):
            raise UserError(_("El vendedor elegido necesita el rol de Vendedor de solicitudes de venta."))

        orden = self.env["sale.order"].search([
            ("company_id", "=", self.company_id.id),
            ("migal_demo_integrado_key", "=", "GE703-CASO-INTEGRADO"),
        ], limit=1)
        if orden and orden.warehouse_id != almacen:
            raise UserError(_(
                "El caso ya existe en el almacén %(warehouse)s. No lo moví ni cambié sus existencias.",
                warehouse=orden.warehouse_id.display_name,
            ))
        if orden and orden.state not in ("draft", "sent"):
            raise UserError(_(
                "La cotización de este escenario ya fue confirmada. Restaura la base demostrativa antes "
                "de volver a prepararla. No modifiqué productos, existencias ni documentos existentes."
            ))
        if orden and orden.migal_solicitud_activa:
            raise UserError(_(
                "La cotización ya tiene una SOV en revisión. No cambié el escenario ni las existencias. "
                "Continúa con las revisiones humanas."
            ))
        if orden:
            if orden.user_id != vendedor:
                raise UserError(_(
                    "La cotización del escenario ya está asignada a %(vendedor)s. No cambié su responsable.",
                    vendedor=orden.user_id.display_name,
                ))
            if not orden.sale_request_subject:
                orden.with_user(vendedor).action_mark_sale_request_subject()
            return orden

        partner = self._partner_empresa()
        direccion = self._partner_direccion(partner)
        maestro = self._partner_maestro(partner)
        proveedores = self._proveedores()
        productos = self._productos()
        self._tarifas(proveedores, productos)

        for clave, producto, cantidad in (
            ("cemento", productos["cemento"], 80.0),
            ("fierro", productos["fierro"], 20.0),
            ("pvc", productos["pvc"], 35.0),
        ):
            self._fijar_existencia_demo(producto, almacen.lot_stock_id, cantidad)

        hoy = fields.Date.context_today(self)
        compromiso = fields.Datetime.now() + timedelta(days=1)
        valores = {
            "migal_demo_integrado_key": "GE703-CASO-INTEGRADO",
            "company_id": self.company_id.id,
            "warehouse_id": almacen.id,
            "partner_id": partner.id,
            "partner_invoice_id": partner.id,
            "partner_shipping_id": direccion.id,
            "migal_maestro_id": maestro.id,
            "user_id": vendedor.id,
            "validity_date": hoy + timedelta(days=7),
            "commitment_date": compromiso,
            "note": _(
                "[PRUEBA] Escenario sintético GE703. Los datos representan una demostración y no corresponden "
                "a operaciones reales. La cotización permanece abierta hasta completar las revisiones humanas. "
                "Los impuestos se calculan según la configuración de la compañía."
            ),
            "order_line": [
                Command.create({
                    "product_id": productos[codigo].id,
                    "product_uom_qty": cantidad,
                    "price_unit": precio,
                })
                for codigo, cantidad, precio in (
                    ("cemento", 50.0, 31.0),
                    ("fierro", 60.0, 40.5),
                    ("pvc", 20.0, 20.0),
                )
            ],
        }
        orden = self.env["sale.order"].create(valores)
        orden.with_user(vendedor).action_mark_sale_request_subject()
        impuestos = ", ".join(dict.fromkeys(orden.order_line.mapped("tax_ids.display_name")))
        detalle_impuestos = impuestos or _("No hay impuesto de venta aplicado por la configuración actual.")
        orden.message_post(
            body=_(
                "Escenario [PRUEBA] preparado con stock sintético y dos tarifas de acero. "
                "Suma de líneas: %(lineas).2f %(moneda)s. Impuestos aplicados: %(impuestos)s. "
                "Impuestos: %(monto_impuesto).2f %(moneda)s. Total calculado por Odoo: %(total).2f %(moneda)s. "
                "La consulta de cobertura no reserva inventario."
            ) % {
                "lineas": sum(linea.price_unit * linea.product_uom_qty for linea in orden.order_line),
                "moneda": orden.currency_id.name,
                "impuestos": detalle_impuestos,
                "monto_impuesto": orden.amount_tax,
                "total": orden.amount_total,
            },
            subtype_xmlid="mail.mt_note",
        )
        return orden

    def _partner_empresa(self):
        Partner = self.env["res.partner"]
        nombre = "[PRUEBA] Constructora Horizonte S.A.C."
        partner = Partner.search([
            ("name", "=", nombre), ("is_company", "=", True),
            ("company_id", "in", [False, self.company_id.id]),
        ], limit=1)
        if not partner:
            partner = Partner.create({
                "name": nombre,
                "is_company": True,
                "customer_rank": 1,
                "company_id": self.company_id.id,
                "street": "[PRUEBA] Dirección comercial",
                "city": "San Martín de Porres",
                "country_id": self.env.ref("base.pe").id,
                "migal_marcador_contacto": "cliente",
            })
        return partner

    def _partner_direccion(self, empresa):
        Partner = self.env["res.partner"]
        direccion = Partner.search([
            ("parent_id", "=", empresa.id), ("type", "=", "delivery"),
            ("name", "=", "[PRUEBA] Obra SMP - Constructora Horizonte"),
        ], limit=1)
        if not direccion:
            direccion = Partner.create({
                "name": "[PRUEBA] Obra SMP - Constructora Horizonte",
                "parent_id": empresa.id,
                "type": "delivery",
                "company_id": self.company_id.id,
                "street": "[PRUEBA] Dirección de entrega, San Martín de Porres",
                "city": "San Martín de Porres",
                "country_id": self.env.ref("base.pe").id,
                "migal_marcador_contacto": "obra",
            })
        return direccion

    def _partner_maestro(self, empresa):
        Partner = self.env["res.partner"]
        maestro = Partner.search([
            ("parent_id", "=", empresa.id), ("migal_marcador_contacto", "=", "maestro"),
            ("name", "=", "[PRUEBA] Luis Fernando Salcedo"),
        ], limit=1)
        if not maestro:
            maestro = Partner.create({
                "name": "[PRUEBA] Luis Fernando Salcedo",
                "parent_id": empresa.id,
                "type": "contact",
                "company_id": self.company_id.id,
                "migal_marcador_contacto": "maestro",
                "function": "Maestro de obra",
            })
        return maestro

    def _proveedores(self):
        Partner = self.env["res.partner"]
        nombres = {
            "rapido": "[PRUEBA] Distribuidora Aceros del Norte",
            "alterno": "[PRUEBA] Suministros del Centro",
        }
        return {
            clave: Partner.search([
                ("name", "=", nombre), ("is_company", "=", True),
                ("company_id", "in", [False, self.company_id.id]),
            ], limit=1)
            or Partner.create({
                "name": nombre, "is_company": True, "supplier_rank": 1,
                "company_id": self.company_id.id,
            })
            for clave, nombre in nombres.items()
        }

    def _productos(self):
        Product = self.env["product.product"]
        unidades = {
            clave: self._uom_demo(nombre)
            for clave, nombre in (("bolsa", "Bolsa"), ("varilla", "Varilla"), ("unidad", "Unidad"))
        }
        datos = {
            "cemento": ("PRU-GE703-CEM", "[PRUEBA] Cemento Sol (42,5 kg/bolsa)", 42.5, 31.0, unidades["bolsa"]),
            "fierro": ("PRU-GE703-FIE-12", '[PRUEBA] Fierro 1/2" (9 kg/varilla)', 9.0, 40.5, unidades["varilla"]),
            "pvc": ("PRU-GE703-PVC-2", "[PRUEBA] PVC 2\" (1,5 kg/unidad)", 1.5, 20.0, unidades["unidad"]),
        }
        productos = {}
        for clave, (codigo, nombre, peso, precio, unidad) in datos.items():
            producto = Product.search([("default_code", "=", codigo)], limit=1)
            valores = {
                "name": nombre,
                "default_code": codigo,
                "is_storable": True,
                "sale_ok": True,
                "purchase_ok": True,
                "weight": peso,
                "list_price": precio,
                "uom_id": unidad.id,
                "company_id": self.company_id.id,
            }
            if producto:
                if producto.company_id and producto.company_id != self.company_id:
                    raise UserError(_("El producto %(code)s pertenece a otra compañía.", code=codigo))
                producto.write(valores)
            else:
                producto = Product.create(valores)
            productos[clave] = producto
        return productos

    def _uom_demo(self, nombre):
        Unidad = self.env["uom.uom"]
        unidad_base = self.env.ref("uom.product_uom_unit")
        etiqueta = _("[PRUEBA] %(unidad)s", unidad=nombre.lower())
        unidad = Unidad.search([
            ("name", "=", etiqueta), ("relative_uom_id", "=", unidad_base.id),
        ], limit=1)
        if not unidad:
            unidad = Unidad.create({
                "name": etiqueta,
                "relative_uom_id": unidad_base.id,
                "relative_factor": 1.0,
            })
        return unidad

    def _tarifas(self, proveedores, productos):
        Tarifa = self.env["product.supplierinfo"]
        hoy = fields.Date.context_today(self)
        datos = (
            (productos["fierro"], proveedores["rapido"], 34.5, 1),
            (productos["fierro"], proveedores["alterno"], 35.8, 2),
        )
        for producto, proveedor, precio, plazo in datos:
            tarifa = Tarifa.search([
                ("product_id", "=", producto.id), ("partner_id", "=", proveedor.id),
                ("company_id", "in", [False, self.company_id.id]),
            ], limit=1)
            valores = {
                "product_id": producto.id,
                "product_tmpl_id": producto.product_tmpl_id.id,
                "partner_id": proveedor.id,
                "company_id": self.company_id.id,
                "price": precio,
                "min_qty": 1.0,
                "delay": plazo,
                "product_uom_id": producto.uom_id.id,
                "date_start": hoy,
                "date_end": False,
            }
            if tarifa:
                tarifa.write(valores)
            else:
                Tarifa.create(valores)

    def _fijar_existencia_demo(self, producto, ubicacion, objetivo):
        Move = self.env["stock.move"]
        movimientos_abiertos = Move.search_count([
            ("product_id", "=", producto.id),
            ("state", "not in", ("done", "cancel")),
            "|", ("location_id", "child_of", ubicacion.id), ("location_dest_id", "child_of", ubicacion.id),
        ])
        if movimientos_abiertos:
            raise UserError(_(
                "El producto %(product)s tiene transferencias abiertas. Cierra la operación antes de "
                "restablecer cantidades del escenario.", product=producto.display_name,
            ))
        Quants = self.env["stock.quant"]
        quants = Quants.search([
            ("product_id", "=", producto.id), ("location_id", "child_of", ubicacion.id),
            ("company_id", "=", self.company_id.id),
        ])
        actual = sum(quants.mapped("quantity"))
        reservado = sum(quants.mapped("reserved_quantity"))
        if reservado:
            raise UserError(_(
                "El producto %(product)s tiene unidades reservadas. No ajusté existencias del escenario.",
                product=producto.display_name,
            ))
        diferencia = objetivo - actual
        if abs(diferencia) > 1e-6:
            Quants._update_available_quantity(producto, ubicacion, diferencia)
