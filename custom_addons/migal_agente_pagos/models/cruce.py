"""Cruce de una factura de proveedor con la orden de compra, la recepción y los pagos (RN-013, RN-014, CT-007).

La herramienta solo lee: no publica, concilia, paga ni modifica documentos.
"""
from odoo import models
from odoo.tools.float_utils import float_compare

# Diferencia máxima de precio unitario neto atribuible a redondeo.
TOLERANCIA_PRECIO = 0.01


def _cantidad(valor):
    return ("%.3f" % valor).rstrip("0").rstrip(".")


def _importe(moneda, valor):
    return "%s %s" % (moneda.symbol, "{:,.2f}".format(valor))


class AgentePagosCruce(models.AbstractModel):
    _inherit = "migal.agente.pagos"

    def _buscar_facturas(self, referencia, proveedor=None):
        """Facturas de proveedor cuyo número o referencia coincide, completo o como última palabra."""
        patron = referencia.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        facturas = self.env["account.move"].search([
            ("move_type", "=", "in_invoice"), ("state", "!=", "cancel"), ("company_id", "=", self.env.company.id),
            "|", "|", "|", ("name", "=ilike", patron), ("name", "=ilike", "% " + patron),
            ("ref", "=ilike", patron), ("ref", "=ilike", "% " + patron)])
        if proveedor:
            facturas = facturas.filtered(lambda f: proveedor.casefold() in (f.partner_id.display_name or "").casefold())
        return facturas

    def _recibido_por_producto(self, orden):
        """Cantidades recibidas según suministro, o None si la consulta no permite verificarlas."""
        res = self._consultar("consultar_recepcion", {"orden_compra": orden.name})
        if not res.get("ok") or res.get("simulado"):
            return None
        recibido = {}
        for fila in res["datos"].get("productos", []):
            recibido[fila["producto"]] = recibido.get(fila["producto"], 0.0) + fila["recibido"]
        return recibido

    def _cruzar_lineas(self, factura):
        """Compara las líneas vinculadas a órdenes de compra, agrupadas por orden y producto."""
        lineas = factura.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        vinculadas = lineas.filtered("purchase_line_id")
        filas, de_orden, de_recepcion, de_precio = [], [], [], []
        for linea in lineas - vinculadas:
            de_orden.append("%s: sin orden de compra." % (linea.product_id.display_name or linea.name))

        for orden in vinculadas.purchase_line_id.order_id:
            recibido = self._recibido_por_producto(orden)
            if recibido is None:
                de_recepcion.append("No se pudo verificar la recepción de %s." % orden.name)
            propias = vinculadas.filtered(lambda l: l.purchase_line_id.order_id == orden)
            for producto in propias.purchase_line_id.product_id:
                pedidas = orden.order_line.filtered(lambda l: l.product_id == producto and not l.display_type)
                unidad = pedidas[:1].product_uom_id
                actuales = propias.filtered(lambda l: l.purchase_line_id.product_id == producto)
                publicadas = pedidas.invoice_lines.filtered(
                    lambda l: l.parent_state == "posted" and l.move_id.move_type in ("in_invoice", "in_refund"))

                def en_unidad(linea):
                    if not linea.product_uom_id:
                        return linea.quantity
                    return linea.product_uom_id._compute_quantity(linea.quantity, unidad, round=False)

                pedido = sum(pedidas.mapped("product_qty"))
                en_factura = sum(en_unidad(l) for l in actuales)
                # Incluye la factura revisada aunque siga en borrador y descuenta las notas de crédito.
                facturado = sum(en_unidad(l) * (-1 if l.move_id.move_type == "in_refund" else 1)
                                for l in publicadas | actuales)
                nombre = producto.display_name

                if float_compare(facturado, pedido, precision_digits=3) > 0:
                    de_orden.append("%s: facturado %s, pedido %s (%s)." % (
                        nombre, _cantidad(facturado), _cantidad(pedido), orden.name))

                if producto.type == "service":
                    texto_recibido = "No aplica"
                elif recibido is None:
                    texto_recibido = "Sin verificar"
                else:
                    cantidad = recibido.get(nombre, 0.0)
                    texto_recibido = _cantidad(cantidad)
                    if float_compare(facturado, cantidad, precision_digits=3) > 0:
                        de_recepcion.append("%s: facturado %s, recibido %s (%s)." % (
                            nombre, _cantidad(facturado), _cantidad(cantidad), orden.name))

                precio_orden, precio_factura = "-", "-"
                if factura.currency_id != orden.currency_id:
                    de_precio.append("%s: la factura y %s usan monedas distintas; el precio no se compara." % (
                        nombre, orden.name))
                else:
                    for linea in actuales:
                        pedida, cantidad = linea.purchase_line_id, en_unidad(linea)
                        if not pedida.product_qty or not cantidad:
                            continue
                        # Precios netos sin impuestos y con descuento aplicado.
                        acordado = pedida.price_subtotal / pedida.product_qty
                        cobrado = linea.price_subtotal / cantidad
                        precio_orden = _importe(orden.currency_id, acordado)
                        precio_factura = _importe(factura.currency_id, cobrado)
                        if float_compare(abs(cobrado - acordado), TOLERANCIA_PRECIO, precision_digits=4) > 0:
                            de_precio.append("%s: precio facturado %s, acordado %s (%s)." % (
                                nombre, precio_factura, precio_orden, orden.name))

                filas.append([nombre, _cantidad(pedido), texto_recibido, _cantidad(facturado),
                              _cantidad(en_factura), precio_orden, precio_factura])
        return vinculadas.purchase_line_id.order_id, filas, de_orden, de_recepcion, de_precio

    def _pagos_sin_aplicar(self, factura):
        """Pagos y notas de crédito del proveedor pendientes de conciliar, en moneda de la compañía."""
        if factura.payment_state in ("paid", "in_payment", "reversed"):
            return 0.0
        apuntes = self.env["account.move.line"].search([
            ("company_id", "=", factura.company_id.id), ("parent_state", "=", "posted"),
            ("account_id.account_type", "=", "liability_payable"),
            ("partner_id", "child_of", factura.commercial_partner_id.id),
            ("reconciled", "=", False), ("amount_residual", ">", 0)])
        return round(sum(apuntes.mapped("amount_residual")), 2)

    def _revisar(self, factura):
        """Aplica los cuatro controles a una factura, sin modificarla."""
        ordenes, filas, de_orden, de_recepcion, de_precio = self._cruzar_lineas(factura)
        sin_aplicar = self._pagos_sin_aplicar(factura)
        de_pagos = []
        if sin_aplicar:
            de_pagos.append("El proveedor tiene %s en pagos o notas de crédito sin aplicar: revisar antes de pagar." % (
                _importe(factura.company_id.currency_id, sin_aplicar)))

        sin_orden = "No se puede verificar sin una orden de compra."
        controles = [
            self._control("Orden de compra", ordenes and not de_orden,
                          " ".join(de_orden) or ", ".join(ordenes.mapped("name")) or sin_orden),
            self._control("Recepción", ordenes and not de_recepcion,
                          " ".join(de_recepcion) or ("Lo facturado no supera lo recibido." if ordenes else sin_orden)),
            self._control("Precio", ordenes and not de_precio,
                          " ".join(de_precio) or ("Coincide con la orden de compra." if ordenes else sin_orden)),
            self._control("Pagos sin aplicar", not de_pagos, " ".join(de_pagos) or "Ninguno pendiente."),
        ]
        return {"controles": controles, "ordenes": ordenes, "filas": filas, "sin_aplicar": sin_aplicar,
                "diferencias": de_orden + de_recepcion + de_precio + de_pagos,
                # Las diferencias de compra requieren a Gerencia; los pagos sin aplicar los resuelve Finanzas.
                "escalar": bool(de_orden or de_recepcion or de_precio)}

    def cruzar_factura(self, factura, proveedor=None):
        facturas = self._buscar_facturas(factura, proveedor)
        if not facturas:
            return self._resultado(False, "error", "Cruce de factura",
                                   "No encontré la factura de proveedor %s." % factura)
        if len(facturas) > 1:
            opciones = ["%s de %s" % (f.name, f.partner_id.display_name) for f in facturas]
            return self._resultado(False, "ambiguo", "Cruce de factura",
                                   "Hay varias facturas con esa referencia: %s. Indique el proveedor." % (
                                       "; ".join(opciones)), datos={"candidatas": opciones})
        documento = facturas
        revision = self._revisar(documento)
        controles = revision["controles"]
        ordenes, sin_aplicar = revision["ordenes"], revision["sin_aplicar"]
        observados = [c["control"] for c in controles if not c["ok"]]
        saldo = documento.amount_residual
        resumen = "%s · total %s, saldo %s." % (documento.partner_id.display_name,
                                                _importe(documento.currency_id, documento.amount_total),
                                                _importe(documento.currency_id, saldo))
        resumen += (" Revisar: %s." % ", ".join(observados).lower()) if observados else " Sin diferencias."
        avisos = ["El agente no aprueba ni ejecuta pagos; FCO decide (RN-014)."]
        if documento.state == "draft":
            avisos.insert(0, "La factura está en borrador: revisarla antes de publicarla.")
        return self._resultado(
            True, "alerta" if observados else "ok", "Cruce de la factura %s" % documento.name, resumen,
            res=documento, controles=controles, reglas=["RN-013", "RN-014"], avisos=avisos,
            escalar_a=["GER"] if revision["escalar"] else [],
            datos={"factura": documento.name, "proveedor": documento.partner_id.display_name,
                   "ordenes": ordenes.mapped("name"), "saldo": round(saldo, 2), "pagos_sin_aplicar": sin_aplicar,
                   "diferencias": revision["diferencias"],
                   "tabla": {"columnas": ["Producto", "Pedido", "Recibido", "Facturado", "En esta factura",
                                          "Precio orden", "Precio factura"], "filas": revision["filas"]}})
