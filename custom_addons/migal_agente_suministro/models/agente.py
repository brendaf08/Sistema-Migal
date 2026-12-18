"""Agente de cadena de suministro. Responsable: Alejandro Flores.

Punto de partida real (ya funciona): cobertura, compras pendientes y estado de recepción.
Por hacer (ficha producto/agentes/suministro.md): consultar_baja_rotacion (la usa marketing; hoy responde el
simulador), sugerir reposición con las reglas de stock mínimo, borrador de orden de compra, comparar
proveedores, despachos pendientes y recepción con OCR de la guía.
"""
from collections import defaultdict
import logging
from datetime import timedelta
from math import isfinite
import re

from markupsafe import Markup

from odoo import fields, models
from odoo.tools import format_date, format_datetime
from odoo.tools.float_utils import float_compare, float_round

from odoo.addons.migal_agente.agent.contracts import DATE, ORDER_REF
from odoo.addons.migal_agente.agent.guardrails import normalize

from .consulta import reconocer_consulta

_logger = logging.getLogger(__name__)

OC_REF = {"type": "string", "description": "Referencia de la orden de compra, p. ej. P00020.",
          "pattern": r"^[A-Za-z]{1,4}\d{3,}$", "maxLength": 20}


class AgenteSuministro(models.AbstractModel):
    _name = "migal.agente.suministro"
    _inherit = "migal.agente.especialista"
    _description = "Agente MIGAL · Cadena de suministro"
    _agente_codigo = "suministro"
    _agente_nombre = "Cadena de suministro"

    # ------------------------------------------------------------------
    # Contratos
    # ------------------------------------------------------------------
    def _herramientas(self):
        fecha_consulta = dict(
            DATE,
            description=f"Fecha requerida en formato AAAA-MM-DD. Hoy en Odoo es {self._hoy().isoformat()}.",
        )
        return {
            "consultar_disponibilidad_producto": {
                "description": (
                    "Consulta existencias, reservas y stock libre de un producto por ubicación. "
                    "Ejemplo: «¿Cuánto stock libre queda del producto 64?». Usa el código o nombre "
                    "indicado, incluso desde una cotización. Pide el producto si falta."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"producto": {"type": "string", "minLength": 1}},
                    "required": ["producto"],
                    "additionalProperties": False,
                },
                "roles": ["VEN", "ALM", "CMP", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-015"],
                "metodo": "consultar_disponibilidad_producto",
            },
            "evaluar_cobertura_preliminar": {
                "description": (
                    "Revisa por producto y cantidad si una cotización vigente puede cubrirse con el stock "
                    "disponible en tienda y las reposiciones previstas hasta la fecha solicitada. Aplica la "
                    "regla habitual para cementos, agregados, fierros y ladrillos. No reserva stock, no crea "
                    "SOV ni compras y no garantiza entregas."),
                "input_schema": {"type": "object", "properties": {"cotizacion": ORDER_REF, "fecha_requerida": DATE},
                                 "required": ["cotizacion"], "additionalProperties": False},
                "roles": ["VEN", "ALM", "CMP", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-011", "RN-015"],
                "metodo": "evaluar_cobertura_preliminar",
            },
            "diagnosticar_faltantes": {
                "description": (
                    "Identifica qué falta para una cotización abierta en la fecha de entrega requerida "
                    "y propone traslados. Ejemplo: «¿Qué nos falta para atender la cotización S00573 mañana?». "
                    "Solicita la referencia de la cotización y la fecha si no se pueden determinar."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"cotizacion": ORDER_REF, "fecha_requerida": fecha_consulta},
                    "required": ["cotizacion", "fecha_requerida"],
                    "additionalProperties": False,
                },
                "roles": ["VEN", "ALM", "CMP", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-011", "RN-015", "RN-016"],
                "metodo": "diagnosticar_faltantes",
            },
            "priorizar_entregas_en_riesgo": {
                "description": (
                    "Prioriza pedidos de venta atrasados o con riesgo de no despacharse a tiempo. "
                    "Ejemplo: «¿Qué pedidos podrían atrasarse en los próximos 10 días?». Interpreta el "
                    "horizonte indicado en días o usa el valor predeterminado de 7 días."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"dias": {"type": "integer", "minimum": 1, "maximum": 90}},
                    "required": [],
                    "additionalProperties": False,
                },
                "roles": ["ALM", "CMP", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-018"],
                "metodo": "priorizar_entregas_en_riesgo",
            },
            "listar_compras_pendientes": {
                "description": "Órdenes de compra por aprobar, por recibir y atrasadas.",
                "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
                "roles": ["CMP", "ALM", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-012"],
                "metodo": "listar_compras_pendientes",
            },
            "sugerir_reposicion_minimos": {
                "description": (
                    "Sugiere cuánto reponer según las reglas manuales de stock mínimo de Odoo. "
                    "Ejemplos: «¿Qué deberíamos reponer según el mínimo?» o "
                    "«¿Cuánto debo reponer del producto 64 según el mínimo?»."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"producto": {"type": "string", "minLength": 1, "maxLength": 120}},
                    "required": [],
                    "additionalProperties": False,
                },
                "roles": ["ALM", "CMP", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-011"],
                "metodo": "sugerir_reposicion_minimos",
            },
            "comparar_proveedores": {
                "description": (
                    "Compara tarifas vigentes de proveedores por precio y plazo para un producto y una "
                    "cantidad. Ejemplo: «¿Qué proveedores me ofrecen 50 kg del producto 17 para mañana?». "
                    "Si se indica una fecha, úsala para evaluar la llegada. Usa por_referencia si se "
                    "indica un código y unidad si la indican. Pide producto o cantidad cuando falten."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "producto": {"type": "string", "minLength": 1, "maxLength": 120},
                        "cantidad": {"type": "number", "minimum": 0, "maximum": 1000000000},
                        "fecha_requerida": fecha_consulta,
                        "unidad": {"type": "string", "minLength": 1, "maxLength": 40},
                        "por_referencia": {"type": "boolean"},
                    },
                    "required": ["producto", "cantidad"],
                    "additionalProperties": False,
                },
                "roles": ["CMP", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-012"],
                "metodo": "comparar_proveedores",
            },
            "proponer_borrador_compra": {
                "description": (
                    "Calcula una propuesta de compra para revisión a partir de una cotización abierta "
                    "y la fecha requerida. Ejemplo: «¿Puedes armar un borrador de compra para S00573 "
                    "para mañana?». Pide la referencia y la fecha si faltan. Muestra compras pendientes "
                    "y un proveedor sugerido. La propuesta se guarda desde Preparar borrador de compra."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"referencia": ORDER_REF, "fecha_requerida": fecha_consulta},
                    "required": ["referencia", "fecha_requerida"],
                    "additionalProperties": False,
                },
                "roles": ["CMP", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-011", "RN-012"],
                "metodo": "proponer_borrador_compra",
            },
            "consultar_recepcion": {
                "description": "Cantidades pedidas, recibidas y pendientes de una orden de compra.",
                "input_schema": {"type": "object", "properties": {"orden_compra": OC_REF},
                                 "required": ["orden_compra"], "additionalProperties": False},
                "roles": ["CMP", "ALM", "FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-013"],
                "metodo": "consultar_recepcion",
            },
            "consultar_baja_rotacion": {
                "description": (
                    "Muestra productos con stock y sin salidas de venta validadas durante un período. "
                    "Ejemplo: «¿Qué productos llevan 60 días sin venderse?». Interpreta el período en "
                    "días o usa el valor predeterminado de 90 días."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"dias": {"type": "integer", "minimum": 1, "maximum": 730}},
                    "required": [],
                    "additionalProperties": False,
                },
                "roles": ["VEN", "GER", "ALM"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-022"],
                "metodo": "consultar_baja_rotacion",
            },
        }

    def _eventos_escuchados(self):
        return {"EV-018": "_al_confirmarse_venta"}

    def _reconocer(self, texto):
        m = re.fullmatch(
            r"(?:disponibilidad de|cuanto stock hay de)\s+(.+)",
            texto.rstrip(" ?"),
        )
        if m:
            return "consultar_disponibilidad_producto", {"producto": m.group(1).strip()}
        m = re.fullmatch(
            r"comparar proveedores de (.+?) por (\d+(?:[.,]\d+)?)"
            r"(?: para (\d{4}-\d{2}-\d{2}))?",
            texto.rstrip(" ?"),
        )
        if m:
            args = {"producto": m.group(1), "cantidad": m.group(2).replace(",", ".")}
            if m.group(3):
                args["fecha_requerida"] = m.group(3)
            return "comparar_proveedores", args
        m = re.fullmatch(
            r"comparar proveedores por (\d+(?:[.,]\d+)?)(?: (unidad(?:es)?|unid\.?|kg|kilos?|kilogramos?))? "
            r"(del producto|de) (.+?)(?: para (\d{4}-\d{2}-\d{2}))?",
            texto.rstrip(" ?."),
        )
        if m:
            args = {
                "producto": m.group(4), "cantidad": m.group(1).replace(",", "."),
                "por_referencia": m.group(3) == "del producto",
            }
            if m.group(2):
                args["unidad"] = "kg" if m.group(2).startswith(("kg", "kilo")) else "unidades"
            if m.group(5):
                args["fecha_requerida"] = m.group(5)
            return "comparar_proveedores", args
        m = re.fullmatch(
            r"(?:preparar )?borrador de compra (?:de|para) ([a-z]{1,4}\d{3,}(?:-\d+)?) "
            r"para (\d{4}-\d{2}-\d{2})",
            texto.rstrip(" ?."),
        )
        if m:
            return "proponer_borrador_compra", {"referencia": m.group(1).upper(), "fecha_requerida": m.group(2)}
        m = re.search(r"\b(recepcion|recibido|llego)\b.*\b(p\d{5})\b", texto)
        if m:
            return "consultar_recepcion", {"orden_compra": m.group(2).upper()}
        m = re.fullmatch(
            r"(?:reposicion por minimos|sugerir reposicion)(?: de (.+))?",
            texto.rstrip(" ?"),
        )
        if m:
            args = {"producto": m.group(1)} if m.group(1) else {}
            return "sugerir_reposicion_minimos", args
        m = re.fullmatch(
            r"diagnostico de ([a-z]{1,4}\d{3,}(?:-\d+)?) para (\d{4}-\d{2}-\d{2})",
            texto.rstrip(" ?"),
        )
        if m:
            return "diagnosticar_faltantes", {"cotizacion": m.group(1).upper(), "fecha_requerida": m.group(2)}
        m = re.fullmatch(r"(?:priorizar )?entregas en riesgo(?: en (\d+) dias)?", texto.rstrip(" ?"))
        if m:
            args = {"dias": int(m.group(1))} if m.group(1) else {}
            return "priorizar_entregas_en_riesgo", args
        m = re.fullmatch(r"inventario sin ventas(?: (?:en )?(\d+) dias)?", texto.rstrip(" ?"))
        if m:
            dias = {"dias": int(m.group(1))} if m.group(1) else {}
            return "consultar_baja_rotacion", dias
        if re.search(r"\b(compras? pendientes?|ordenes? de compra|que falta recibir|por recibir|oc pendientes?)\b", texto):
            return "listar_compras_pendientes", {}
        return reconocer_consulta(texto, self._hoy())

    def _acciones_widget(self, record):
        if record._name == "purchase.order" and record.state == "purchase":
            return [{"id": "consultar_recepcion", "label": "Estado de recepción", "icon": "fa-truck",
                     "descripcion": "Pedido, recibido y pendiente por producto", "principal": True}]
        return []

    def _argumentos_widget(self, accion, record, params):
        if accion == "consultar_recepcion" and record._name == "purchase.order" and record.state == "purchase":
            return {"orden_compra": record.name}
        return None

    # ------------------------------------------------------------------
    # Herramientas
    # ------------------------------------------------------------------
    def evaluar_cobertura_preliminar(self, cotizacion, fecha_requerida=None):
        return self.env["migal.agente.tool.cobertura"].evaluar(cotizacion, fecha_requerida)

    def _buscar_producto_agente(self, consulta, filtros, solo_referencia=False):
        Producto = self.env["product.product"]
        dominio = [("company_id", "in", [False, self.env.company.id]), *filtros]
        patron = consulta.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        referencias = Producto.search(dominio + [("default_code", "=ilike", patron)], limit=10)
        if referencias or solo_referencia:
            return referencias
        return Producto.search(dominio + [("name", "ilike", patron)], limit=10)

    def consultar_disponibilidad_producto(self, producto):
        titulo = "Disponibilidad por ubicación"
        consulta = producto.strip()
        if not consulta:
            return self._resultado(False, "error", titulo, "Escribe el nombre o la referencia del producto.")

        compania = self.env.company
        coincidencias = self._buscar_producto_agente(consulta, [("is_storable", "=", True)])

        if not coincidencias:
            return self._resultado(False, "error", titulo, f"No encontré un producto inventariable para «{consulta}».")

        if len(coincidencias) > 1:
            return self._resultado(
                False, "ambiguo", titulo,
                "Hay varias coincidencias. Repite la consulta con una referencia o un nombre más específico.",
                datos={"tabla": {
                    "columnas": ["Producto", "Referencia"],
                    "filas": [[p.name, p.default_code or ""] for p in coincidencias],
                }},
            )

        articulo = coincidencias
        grupos = self.env["stock.quant"]._read_group(
            [
                ("product_id", "=", articulo.id),
                ("company_id", "=", compania.id),
                ("location_id.usage", "=", "internal"),
            ],
            groupby=["location_id"],
            aggregates=["quantity:sum", "reserved_quantity:sum"],
        )
        filas = [
            [ubicacion.complete_name, f"{existencia:g}", f"{reservada:g}", f"{existencia - reservada:g}"]
            for ubicacion, existencia, reservada in sorted(grupos, key=lambda grupo: grupo[0].complete_name)
        ]
        mensaje = f"{articulo.display_name} · Unidad: {articulo.uom_id.name}."
        if not filas:
            mensaje += " No hay existencias registradas en las ubicaciones internas consultadas."

        return self._resultado(
            True, "ok", titulo, mensaje, reglas=["RN-015"],
            datos={"tabla": {
                "columnas": ["Ubicación", "Existencia", "Reservada", "Libre"],
                "filas": filas,
            }},
        )

    def listar_compras_pendientes(self):
        hoy = self._hoy()
        PO = self.env["purchase.order"]
        por_aprobar = PO.search([("state", "in", ("draft", "sent"))], order="date_order")
        por_recibir = PO.search([("state", "=", "purchase"), ("receipt_status", "in", ("pending", "partial"))],
                                order="date_planned")
        atrasadas = por_recibir.filtered(lambda o: o.date_planned and o.date_planned.date() < hoy)
        filas = []
        for po in por_aprobar:
            filas.append([po.name, po.partner_id.display_name, "Por aprobar (GER)", "-", "S/ {:,.2f}".format(po.amount_total)])
        for po in por_recibir:
            estado = "Atrasada" if po in atrasadas else ("Parcial" if po.receipt_status == "partial" else "Por recibir")
            filas.append([po.name, po.partner_id.display_name, estado,
                          format_date(self.env, po.date_planned) if po.date_planned else "-",
                          "S/ {:,.2f}".format(po.amount_total)])
        mensaje = "%s por aprobar, %s por recibir (%s atrasadas)." % (len(por_aprobar), len(por_recibir), len(atrasadas))
        avisos = ["Confirmar una orden de compra lo autoriza Gerencia (RN-012)."] if por_aprobar else []
        if atrasadas:
            avisos.append("Hay recepciones atrasadas: incumplimiento de abastecimiento (EV-024).")
        return self._resultado(True, "ok", "Compras pendientes", mensaje, reglas=["RN-012"], avisos=avisos, datos={
            "por_aprobar": por_aprobar.mapped("name"), "por_recibir": por_recibir.mapped("name"),
            "atrasadas": atrasadas.mapped("name"),
            "tabla": {"columnas": ["Orden", "Proveedor", "Estado", "Fecha prevista", "Total"], "filas": filas}})

    def diagnosticar_faltantes(self, cotizacion, fecha_requerida):
        titulo = "Diagnóstico de faltantes"
        try:
            fecha = fields.Date.to_date(fecha_requerida)
        except ValueError:
            return self._resultado(False, "error", titulo, "Indica una fecha válida en formato AAAA-MM-DD.")

        hoy = self._hoy()
        if not fecha or fecha < hoy:
            return self._resultado(False, "error", titulo, "Indica una fecha requerida igual o posterior a hoy.")

        orden, vigente, error = self._buscar_cotizacion(cotizacion)
        if error:
            return self._resultado(False, "error", titulo, error)

        revision_valida, detalle = self._control_version(orden, vigente)
        if not revision_valida:
            return self._resultado(False, "bloqueado", titulo, detalle)
        if not orden.active or orden.state not in ("draft", "sent") or (
            orden.validity_date and orden.validity_date < hoy
        ):
            return self._resultado(False, "bloqueado", titulo, "Indica una cotización abierta y vigente.")

        origen = orden.warehouse_id.lot_stock_id
        if not origen:
            return self._resultado(False, "error", titulo, "La cotización necesita un almacén de atención.")

        requeridos = defaultdict(float)
        for linea in orden.order_line:
            producto = linea.product_id
            if producto.is_storable and not linea.display_type and linea.product_uom_qty > 0:
                requeridos[producto] += linea.product_uom_id._compute_quantity(
                    linea.product_uom_qty, producto.uom_id, round=False,
                )
        if not requeridos:
            return self._resultado(
                False, "error", titulo,
                "Agrega un producto del catálogo con inventario y cantidad positiva, y guarda la cotización.",
            )

        compania = orden.company_id
        almacenes = self.env["stock.warehouse"].search([("company_id", "=", compania.id)])
        ubicaciones = self.env["stock.location"].search([
            ("id", "child_of", almacenes.lot_stock_id.ids),
            ("company_id", "=", compania.id),
            ("usage", "=", "internal"),
        ])
        ids_productos = [p.id for p in requeridos]
        libres = defaultdict(dict)
        for producto, ubicacion, stock, reservada in self.env["stock.quant"]._read_group(
            [
                ("company_id", "=", compania.id),
                ("product_id", "in", ids_productos),
                ("location_id", "in", ubicaciones.ids),
                ("owner_id", "=", False),
            ],
            groupby=["product_id", "location_id"],
            aggregates=["quantity:sum", "reserved_quantity:sum"],
        ):
            libres[producto][ubicacion] = max(stock - reservada, 0.0)

        limite = self.env["migal.agente.tool.cobertura"]._fin_dia_utc(fecha)
        recepciones = dict(self.env["stock.move"]._read_group(
            [
                ("company_id", "=", compania.id),
                ("product_id", "in", ids_productos),
                ("location_id.usage", "=", "supplier"),
                ("location_dest_id", "=", origen.id),
                ("purchase_line_id", "!=", False),
                ("state", "in", ("waiting", "confirmed", "assigned", "partially_available")),
                ("date", ">=", fields.Datetime.now()),
                ("date", "<=", limite),
            ],
            groupby=["product_id"],
            aggregates=["product_qty:sum"],
        ))

        lineas, filas = [], []
        for producto, pedido in requeridos.items():
            precision = producto.uom_id.rounding
            libre = libres[producto].get(origen, 0.0)
            previsto = recepciones.get(producto, 0.0)
            sin_traslado = float_round(
                max(pedido - libre - previsto, 0.0), precision_rounding=precision,
            )

            saldo = sin_traslado
            traslados = []
            otras = sorted(libres[producto].items(), key=lambda item: item[0].complete_name)
            for ubicacion, stock in otras:
                if ubicacion == origen or stock <= 0 or saldo <= 0:
                    continue
                cantidad = min(stock, saldo)
                traslados.append({"ubicacion": ubicacion.complete_name, "cantidad": cantidad})
                saldo = float_round(max(saldo - cantidad, 0.0), precision_rounding=precision)

            lineas.append({
                "producto": producto.display_name,
                "producto_id": producto.id,
                "unidad": producto.uom_id.name,
                "pedido": pedido,
                "libre_origen": libre,
                "recepcion_en_plazo": previsto,
                "saldo_sin_traslado": sin_traslado,
                "traslados": traslados,
                "saldo_si_traslado": saldo,
            })
            alternativas = ", ".join(f"{t['cantidad']:g} desde {t['ubicacion']}" for t in traslados) or "—"
            datos_producto = [
                ("Pedido", f"{pedido:g} {producto.uom_id.name}"),
                ("Libre en origen", f"{libre:g}"),
                ("Recepción en plazo", f"{previsto:g}"),
                ("Saldo sin traslado", f"{sin_traslado:g}"),
                ("Traslado posible", alternativas),
                ("Saldo si se traslada", f"{saldo:g}"),
            ]
            filas.append(self._fila_vertical(producto.display_name, datos_producto))

        return self._resultado(
            True, "alerta" if any(l["saldo_sin_traslado"] > 0 for l in lineas) else "ok",
            titulo, f"{orden.name} · Fecha requerida {format_date(self.env, fecha)} · Origen {origen.complete_name}.",
            reglas=["RN-011", "RN-015", "RN-016"], res=orden,
            avisos=[
                "El stock libre refleja las reservas registradas. Confirma las recepciones y traslados antes de comprometer la fecha.",
            ],
            datos={
                "cotizacion": orden.name,
                "fecha_requerida": fields.Date.to_string(fecha),
                "ubicacion_origen": origen.complete_name,
                "detalle_faltantes": lineas,
                "tabla": {"columnas": ["Producto"], "filas": filas},
            },
        )

    def priorizar_entregas_en_riesgo(self, dias=7):
        """Lee saldos de despacho y posibles causas para las próximas entregas."""
        modelos = ("sale.order", "sale.order.line", "stock.move", "stock.move.line", "stock.quant")
        if not all(self.env[modelo].has_access("read") for modelo in modelos):
            return self._resultado(False, "sin_permiso", "Entregas en riesgo",
                                   "Se necesita acceso de lectura a Ventas e Inventario.")

        ahora = fields.Datetime.now()
        limite = self.env["migal.agente.tool.cobertura"]._fin_dia_utc(self._hoy() + timedelta(days=dias))
        lineas = self.env["sale.order.line"].search([
            ("company_id", "=", self.env.company.id),
            ("state", "=", "sale"),
            ("product_id.is_storable", "=", True),
            ("qty_delivered_method", "=", "stock_move"),
            ("product_uom_qty", ">", 0),
            "|", ("order_id.commitment_date", "=", False), ("order_id.commitment_date", "<=", limite),
        ])
        pendientes = lineas.filtered(lambda l: float_compare(
            l.product_uom_qty, l.qty_delivered, precision_rounding=l.product_uom_id.rounding,
        ) > 0)
        por_orden = pendientes.grouped("order_id")
        ordenes = sorted(por_orden, key=lambda o: (not o.commitment_date, o.commitment_date or ahora, o.name, o.id))
        recepciones = self.env["stock.move"].search([
            ("company_id", "=", self.env.company.id),
            ("product_id", "in", pendientes.product_id.ids),
            ("location_id.usage", "=", "supplier"),
            ("location_dest_id.usage", "=", "internal"),
            ("purchase_line_id", "!=", False),
            ("state", "in", ("waiting", "confirmed", "partially_available", "assigned")),
        ], order="date, id")
        por_abastecimiento = recepciones.grouped(lambda m: (m.location_dest_id.warehouse_id.id, m.product_id.id))
        libres = {}
        entregas, filas = [], []
        for orden in ordenes:
            fecha = orden.commitment_date
            fecha_texto = format_datetime(self.env, fecha) if fecha else "Sin fecha comprometida"
            hay_despacho = any(l.qty_delivered > 0 for l in (orden.order_line & lineas))
            detalles = []
            libre_por_producto = {}
            for linea in por_orden[orden]:
                unidad = linea.product_uom_id
                saldo = float_round(linea.product_uom_qty - linea.qty_delivered, precision_rounding=unidad.rounding)
                salidas = linea._get_outgoing_incoming_moves()[0]
                activas = salidas.filtered(lambda m: m.state not in ("done", "cancel", "draft"))
                reservadas = sum(m.product_uom._compute_quantity(m.quantity, unidad, round=False)
                                 for m in activas if m.location_id.usage == "internal")
                preparadas = sum(m.product_uom._compute_quantity(m._get_picked_quantity(), unidad, round=False)
                                 for m in activas if m.picked and m.location_id.usage == "internal")
                preparado = float_round(min(preparadas, saldo), precision_rounding=unidad.rounding)
                reservado = float_round(min(reservadas, saldo), precision_rounding=unidad.rounding)
                sin_reserva = float_round(max(saldo - reservado, 0), precision_rounding=unidad.rounding)
                faltante_stock = 0.0
                causas, responsables = [], set()
                if fecha and fecha < ahora:
                    causas.append("Fecha comprometida vencida")
                    responsables.update(("Almacén", "Ventas"))
                if hay_despacho:
                    causas.append("Despacho parcial")
                    responsables.add("Almacén")
                if not activas:
                    causas.append("Saldo sin salida activa")
                    responsables.add("Almacén")
                if fecha and any(m.date > fecha for m in activas):
                    causas.append("Salida programada después del compromiso")
                    responsables.update(("Almacén", "Ventas"))

                origen = orden.warehouse_id.lot_stock_id
                if sin_reserva and origen and (not activas or any(m.location_id.usage == "internal" for m in activas)):
                    clave = (origen.id, linea.product_id.id)
                    if clave not in libres:
                        libres[clave] = max(linea.product_id.with_context(location=origen.id).free_qty, 0)
                    base = linea.product_id.uom_id
                    disponible = libre_por_producto.get(linea.product_id.id, libres[clave])
                    libre = base._compute_quantity(disponible, unidad, round=False)
                    aplicado = unidad._compute_quantity(min(libre, sin_reserva), base, round=False)
                    libre_por_producto[linea.product_id.id] = max(disponible - aplicado, 0)
                    if float_compare(libre, sin_reserva, precision_rounding=unidad.rounding) < 0:
                        faltante_stock = float_round(sin_reserva - libre, precision_rounding=unidad.rounding)
                        causas.append(f"Stock libre insuficiente: faltan {faltante_stock:g} {unidad.name}")
                        responsables.update(("Almacén", "Compras"))
                        abastecimiento = por_abastecimiento.get((orden.warehouse_id.id, linea.product_id.id), ())
                        atrasadas = [m.picking_id.name for m in abastecimiento if m.date < ahora and m.picking_id]
                        tardias = [m.picking_id.name for m in abastecimiento
                                   if fecha and m.date >= ahora and m.date > fecha and m.picking_id]
                        if atrasadas:
                            refs = ", ".join(dict.fromkeys(atrasadas))
                            causas.append(f"Recepción atrasada del mismo producto en el almacén: {refs}")
                        if tardias:
                            refs = ", ".join(dict.fromkeys(tardias))
                            causas.append(f"Recepción prevista después del compromiso: {refs}")

                if not causas:
                    continue
                if not fecha:
                    causas.append("Sin fecha comprometida")
                    responsables.add("Ventas")
                detalles.append({
                    "producto": linea.product_id.display_name, "unidad": unidad.name,
                    "preparado": preparado, "reservado": reservado, "faltante_stock": faltante_stock,
                    "despachado": max(linea.qty_delivered, 0), "pendiente": saldo,
                    "recepcion_cliente": "Sin confirmación registrada",
                    "causas": causas, "responsables": sorted(responsables),
                })

            if not detalles:
                continue
            entregas.append({
                "orden": orden.name,
                "fecha_comprometida": fields.Datetime.to_string(fecha) if fecha else None,
                "lineas": detalles,
            })
            if len(entregas) <= 10:
                for detalle in detalles:
                    unidad = detalle["unidad"]
                    filas.append(self._fila_vertical(
                        f'{orden.name} · {detalle["producto"]}', [
                            ("Fecha comprometida", fecha_texto),
                            ("Pendiente de despacho", f'{detalle["pendiente"]:g} {unidad}'),
                            ("Reservado para despacho", f'{detalle["reservado"]:g} {unidad}'),
                            ("Preparado en la salida", f'{detalle["preparado"]:g} {unidad}'),
                            ("Despachado neto", f'{detalle["despachado"]:g} {unidad}'),
                            ("Recepción del cliente", detalle["recepcion_cliente"]),
                            ("Causas", "; ".join(detalle["causas"])),
                            ("Revisan", ", ".join(detalle["responsables"])),
                        ],
                    ))

        total = len(entregas)
        mensaje = f"Pedidos en riesgo: {total}. Incluye atrasados y compromisos hasta dentro de {dias} días."
        if total > 10:
            mensaje += " Se muestran los primeros 10 pedidos."
        return self._resultado(
            True, "alerta" if total else "ok", "Entregas en riesgo", mensaje, reglas=["RN-018"],
            avisos=[
                "Una salida validada acredita despacho. La recepción del cliente requiere evidencia separada.",
                "Las recepciones del mismo producto y almacén son posibles abastecimientos. "
                "Compras verifica si corresponden al pedido. El stock libre no se asigna desde esta consulta.",
            ] if total else [],
            datos={"dias": dias, "total": total, "entregas": entregas[:10],
                   "tabla": {"columnas": ["Pedido y producto"], "filas": filas}},
        )

    def sugerir_reposicion_minimos(self, producto=None):
        titulo = "Reposición por mínimos"
        OrdenMinima = self.env["stock.warehouse.orderpoint"]
        dominio = [
            ("company_id", "=", self.env.company.id),
            ("trigger", "=", "manual"),
        ]
        if producto:
            patron = producto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            reglas = OrdenMinima.search(dominio + [("product_id.default_code", "=ilike", patron)])
            if not reglas:
                reglas = OrdenMinima.search(dominio + [("product_id.name", "ilike", patron)])
        else:
            reglas = OrdenMinima.search(dominio)

        bajo_minimo = reglas.filtered(lambda r: float_compare(
            r.qty_forecast, r.product_min_qty, precision_rounding=r.product_uom.rounding,
        ) < 0)
        en_curso = bajo_minimo._quantity_in_progress() if bajo_minimo else {}
        sugerencias, filas = [], []
        for regla in bajo_minimo:
            cantidad = regla.qty_to_order_manual or regla._get_qty_to_order(
                qty_in_progress_by_orderpoint=en_curso,
            )
            if float_compare(cantidad, 0, precision_rounding=regla.product_uom.rounding) <= 0:
                continue

            nombre = regla.product_id.display_name
            ubicacion = regla.location_id.complete_name
            unidad = regla.product_uom.name
            sugerencias.append({
                "producto": nombre,
                "ubicacion": ubicacion,
                "unidad": unidad,
                "existencia": regla.qty_on_hand,
                "previsto": regla.qty_forecast,
                "minimo": regla.product_min_qty,
                "maximo": regla.product_max_qty,
                "sugerido": cantidad,
                "cantidad_manual": bool(regla.qty_to_order_manual),
            })
            campos = [
                ("Ubicación", ubicacion),
                ("Existencia actual", f"{regla.qty_on_hand:g} {unidad}"),
                ("Stock previsto", f"{regla.qty_forecast:g} {unidad}"),
                ("Mínimo y máximo", f"{regla.product_min_qty:g} / {regla.product_max_qty:g} {unidad}"),
                ("Sugerencia de reposición", f"{cantidad:g} {unidad}"),
            ]
            if regla.qty_to_order_manual:
                campos.append(("Origen de la cantidad", "Ajuste manual registrado en Odoo"))
            filas.append(self._fila_vertical(nombre, campos))

        if sugerencias:
            mensaje = f"Hay propuestas de reposición en {len(sugerencias)} de las reglas manuales consultadas."
        elif reglas:
            mensaje = "Las reglas consultadas no tienen una reposición pendiente de sugerir."
        else:
            mensaje = "No encontré reglas manuales de stock mínimo para la consulta."

        return self._resultado(
            True, "alerta" if sugerencias else "ok", titulo, mensaje, reglas=["RN-011"],
            datos={"sugerencias": sugerencias, "tabla": {"columnas": ["Producto"], "filas": filas}},
        )

    @staticmethod
    def _fila_vertical(encabezado, campos):
        detalle = Markup("").join(
            Markup("<div><strong>%s</strong> %s</div>") % campo for campo in campos
        )
        return [
            Markup('<div class="text-break" style="overflow-wrap: anywhere"><strong>%s</strong>%s</div>')
            % (encabezado, detalle),
        ]

    @staticmethod
    def _palabras_para_comparar_producto(nombre):
        palabras = re.findall(r"\d+(?:[.,]\d+)?|[a-z]+", normalize(nombre))
        return [p.replace(",", ".") for p in palabras if p not in ("de", "del")]

    def comparar_proveedores(self, producto, cantidad, fecha_requerida=None, unidad=None, por_referencia=False):
        titulo = "Comparación de proveedores"
        if not isfinite(cantidad) or not 0 < cantidad <= 1_000_000_000:
            return self._resultado(False, "error", titulo, "Indica una cantidad positiva de hasta 1 000 000 000.")

        hoy = self._hoy()
        try:
            fecha = fields.Date.to_date(fecha_requerida) if fecha_requerida else None
        except ValueError:
            return self._resultado(False, "error", titulo, "Indica una fecha válida en formato AAAA-MM-DD.")
        if fecha and fecha < hoy:
            return self._resultado(False, "error", titulo, "La fecha requerida debe ser igual o posterior a hoy.")

        compania = self.env.company
        filtros = [("purchase_ok", "=", True)]
        coincidencias = self._buscar_producto_agente(producto.strip(), filtros, solo_referencia=por_referencia)
        if not coincidencias and not por_referencia:
            palabras = self._palabras_para_comparar_producto(producto)
            if palabras:
                # El patrón encuentra candidatos con guiones, espacios y separadores distintos.
                patron = "%".join(p.replace(".", "_") for p in palabras)
                candidatos = self.env["product.product"].search([
                    ("company_id", "in", [False, compania.id]), *filtros, ("name", "ilike", patron),
                ])
                buscado = " " + " ".join(palabras) + " "
                coincidencias = candidatos.filtered(
                    lambda p: buscado in " " + " ".join(self._palabras_para_comparar_producto(p.name)) + " "
                )[:10]
        if not coincidencias:
            return self._resultado(False, "error", titulo, "No encontré un producto que se pueda comprar.")
        if len(coincidencias) > 1:
            return self._resultado(
                False, "ambiguo", titulo, "Hay varias coincidencias. Repite la consulta con la referencia interna.",
                datos={"tabla": {"columnas": ["Producto", "Referencia"],
                                "filas": [[p.name, p.default_code or ""] for p in coincidencias]}},
            )

        articulo = coincidencias
        if unidad and normalize(unidad) != normalize(articulo.uom_id.name):
            es_unidad = normalize(unidad) in ("unidad", "unidades", "unid", "unid.", "unit", "units")
            es_kg = normalize(unidad) in ("kg", "kilo", "kilos", "kilogramo", "kilogramos")
            if not (
                (es_unidad and articulo.uom_id == self.env.ref("uom.product_uom_unit"))
                or (es_kg and articulo.uom_id == self.env.ref("uom.product_uom_kgm"))
            ):
                return self._resultado(
                    False, "error", titulo,
                    f"{articulo.display_name} se compara en {articulo.uom_id.name}. "
                    "Repite la consulta con la cantidad en esa unidad.",
                )
        opciones = self._opciones_proveedores(articulo, cantidad, fecha)
        return self._resultado_comparacion(articulo, cantidad, fecha, opciones)

    def _opciones_proveedores(self, articulo, cantidad, fecha):
        compania = self.env.company
        hoy = self._hoy()
        unidad = articulo.uom_id
        tarifas = self.env["product.supplierinfo"].search([
            ("product_tmpl_id", "=", articulo.product_tmpl_id.id),
            ("product_id", "in", [False, articulo.id]),
            ("company_id", "in", [False, compania.id]),
            ("partner_id.active", "=", True),
            "|", ("date_start", "=", False), ("date_start", "<=", hoy),
            "|", ("date_end", "=", False), ("date_end", ">=", hoy),
        ])
        opciones = []
        for tarifa in tarifas:
            unidad_proveedor = tarifa.product_uom_id
            if not unidad._has_common_reference(unidad_proveedor):
                continue
            cantidad_proveedor = unidad._compute_quantity(cantidad, unidad_proveedor, round=False)
            minimo = unidad_proveedor._compute_quantity(tarifa.min_qty, unidad, round=False)
            precio = tarifa.price_discounted
            moneda = tarifa.currency_id
            llega = hoy + timedelta(days=tarifa.delay)
            supera_minimo = float_compare(cantidad_proveedor, tarifa.min_qty, precision_digits=6) >= 0
            precio_registrado = precio > 0
            aplica = supera_minimo and precio_registrado
            subtotal = moneda.round(precio * cantidad) if aplica else None
            avisos_tarifa = []
            if not supera_minimo:
                avisos_tarifa.append("Cantidad inferior al mínimo de esta tarifa")
            if not precio_registrado:
                avisos_tarifa.append("Falta confirmar el precio")
            if fecha and llega > fecha:
                avisos_tarifa.append("Llegaría después de la fecha requerida")
            opciones.append({
                "tarifa_id": tarifa.id,
                "proveedor": tarifa.partner_id.display_name,
                "moneda": moneda.name,
                "precio_unitario": precio if precio_registrado else None,
                "total_estimado": subtotal,
                "minimo": minimo,
                "cantidad_proveedor": cantidad_proveedor,
                "unidad_proveedor": unidad_proveedor.name,
                "plazo_dias": tarifa.delay,
                "llegada_estimada": fields.Date.to_string(llega),
                "vigente_hasta": fields.Date.to_string(tarifa.date_end) if tarifa.date_end else None,
                "aplica": aplica,
                "avisos": avisos_tarifa,
            })
        opciones.sort(key=lambda o: (
            o["moneda"], not o["aplica"],
            o["llegada_estimada"] > fecha.isoformat() if fecha else False,
            o["total_estimado"] if o["aplica"] else float("inf"),
            o["plazo_dias"], o["proveedor"],
        ))
        return opciones

    def _resultado_comparacion(self, articulo, cantidad, fecha, opciones):
        titulo = "Comparación de proveedores"
        unidad = articulo.uom_id
        filas = []
        for opcion in opciones[:20]:
            moneda = opcion["moneda"]
            precio = opcion["precio_unitario"]
            subtotal = opcion["total_estimado"]
            campos = [
                ("Cantidad en unidad del proveedor", f'{opcion["cantidad_proveedor"]:g} {opcion["unidad_proveedor"]}'),
                ("Precio por unidad consultada", f"{moneda} {precio:,.4f}" if precio is not None else "Por confirmar"),
                ("Subtotal estimado", f"{moneda} {subtotal:,.2f}" if subtotal is not None else "Por confirmar"),
                ("Mínimo de la tarifa", f'{opcion["minimo"]:g} {unidad.name}'),
                ("Plazo y llegada estimada", f'{opcion["plazo_dias"]} días · {opcion["llegada_estimada"]}'),
                ("Vigencia hasta", opcion["vigente_hasta"] or "Sin fecha de fin registrada"),
                ("Estado", " · ".join(opcion["avisos"]) or "Tarifa aplicable a la cantidad"),
            ]
            filas.append(self._fila_vertical(opcion["proveedor"], campos))

        mensaje = f"{articulo.display_name} · {cantidad:g} {unidad.name} · {len(opciones)} tarifas vigentes comparables."
        if fecha:
            mensaje += f" Fecha requerida: {format_date(self.env, fecha)}."
        if len(opciones) > 20:
            mensaje += " Se muestran las primeras 20 tarifas."
        return self._resultado(
            True, "ok" if opciones else "sin_resultados", titulo, mensaje, reglas=["RN-012"],
            avisos=[
                "Las tarifas se agrupan por moneda. Los subtotales no incluyen impuestos ni flete.",
                "Antes de elegir, Compras debe confirmar precio, stock, unidad o múltiplo de venta, "
                "flete, impuestos, condiciones de pago y fecha real. La llegada se estima si se confirma hoy.",
            ] if opciones else [],
            datos={
                "producto": articulo.display_name, "cantidad": cantidad, "unidad": unidad.name,
                "fecha_requerida": fields.Date.to_string(fecha) if fecha else None,
                "total_tarifas": len(opciones), "opciones": opciones[:20],
                "tabla": {"columnas": ["Proveedor"], "filas": filas},
            },
        )

    def consultar_recepcion(self, orden_compra):
        po = self.env["purchase.order"].search([("name", "=", orden_compra.upper())], limit=1)
        if not po:
            return self._resultado(False, "error", "Estado de recepción",
                                   "No encontré la orden de compra %s." % orden_compra)
        productos = []
        for linea in po.order_line.filtered(lambda l: l.product_id and not l.display_type):
            productos.append({"producto": linea.product_id.display_name, "pedido": linea.product_qty,
                              "recibido": linea.qty_received,
                              "pendiente": max(linea.product_qty - linea.qty_received, 0.0)})
        pendiente = sum(p["pendiente"] for p in productos)
        recibido = sum(p["recibido"] for p in productos)
        estado = "completa" if not pendiente else ("parcial" if recibido else "pendiente")
        texto = {"completa": "Recepción completa.", "parcial": "Recepción parcial: faltan %g unidades." % pendiente,
                 "pendiente": "Aún no se recibe nada."}[estado]
        return self._resultado(True, estado, "Recepción de %s" % po.name, "%s · %s" % (po.partner_id.display_name, texto),
                               res=po, reglas=["RN-013"], datos={
                                   "orden_compra": po.name, "estado_recepcion": estado, "productos": productos,
                                   "tabla": {"columnas": ["Producto", "Pedido", "Recibido", "Pendiente"],
                                             "filas": [["%s" % p["producto"], "{:g}".format(p["pedido"]),
                                                        "{:g}".format(p["recibido"]), "{:g}".format(p["pendiente"])]
                                                       for p in productos]}})
    def consultar_baja_rotacion(self, dias=90):
        compania = self.env.company
        existencias = self.env["stock.quant"]._read_group(
            [
                ("company_id", "=", compania.id),
                ("location_id.usage", "=", "internal"),
                ("product_id.active", "=", True),
                ("product_id.is_storable", "=", True),
            ],
            groupby=["product_id"],
            aggregates=["quantity:sum"],
            having=[("quantity:sum", ">", 0)],
        )
        ahora = fields.Datetime.now()
        salidas = self.env["stock.move"]._read_group(
            [
                ("company_id", "=", compania.id),
                ("state", "=", "done"),
                ("date", ">=", ahora - timedelta(days=dias)),
                ("date", "<=", ahora),
                ("quantity", ">", 0),
                ("product_id", "in", [producto.id for producto, _stock in existencias]),
                ("location_id.usage", "in", ["internal", "transit"]),
                ("location_dest_id.usage", "=", "customer"),
                "|",
                ("sale_line_id", "!=", False),
                ("picking_id.pos_session_id", "!=", False),
            ],
            groupby=["product_id"],
        )
        con_salidas = {producto.id for (producto,) in salidas}
        productos = [
            {
                "producto": producto.display_name,
                "stock": stock,
                "vendido": 0,
                "unidad": producto.uom_id.name,
            }
            for producto, stock in existencias
            if producto.id not in con_salidas
        ]
        productos.sort(key=lambda producto: producto["producto"])
        return self._resultado(
            True, "ok", "Inventario sin ventas",
            f"{len(productos)} productos con existencias y sin salidas de venta validadas en {dias} días.",
            reglas=["RN-022"],
            datos={
                "dias": dias,
                "productos": productos,
                "tabla": {
                    "columnas": ["Producto", "Stock", "Unidad", "Vendido"],
                    "filas": [[p["producto"], f"{p['stock']:g}", p["unidad"], p["vendido"]] for p in productos],
                },
            },
        )
    # ------------------------------------------------------------------
    # Eventos
    # ------------------------------------------------------------------
    def _al_confirmarse_venta(self, datos):
        """EV-018 registra el traspaso y calcula solo si el usuario tiene rol y lectura logística."""
        referencia = datos.get("orden")
        _logger.info("Agente suministro: EV-018 recibido para %s.", referencia)
        if not referencia:
            return
        tiene_rol_logistico = self.env.user.has_group("stock.group_stock_user")
        modelos = ("sale.order", "stock.picking", "stock.move", "stock.quant")
        tiene_lectura = all(self.env[modelo].has_access("read") for modelo in modelos)
        if tiene_rol_logistico and tiene_lectura:
            propuesta = self.proponer_despacho_parcial(referencia)
            traza = [{"agente": "suministro", "tool": "proponer_despacho_parcial", "evento": "EV-018"}]
        else:
            propuesta = self._resultado(
                True, "alerta", "Traspaso a Logística",
                "EV-018 recibido. Odoo generó la salida estándar; Almacén puede abrir la venta o el picking "
                "y consultar una propuesta preliminar. No se consultaron ni reservaron cantidades durante "
                "la confirmación de Ventas.",
                reglas=["RN-018", "RN-015"],
            )
            traza = []
        orden_id = datos.get("orden_id")
        if not isinstance(orden_id, int) or isinstance(orden_id, bool) or orden_id <= 0:
            orden_id = False
        self.env["migal.agente"]._registrar_interno(
            "evento", "[propuesta EV-018] %s" % referencia,
            traza, propuesta, agente="suministro",
            res_model="sale.order" if orden_id else False, res_id=orden_id,
        )
