"""Botones del asistente flotante en la factura de proveedor y en la orden de compra.

Los botones ejecutan las mismas herramientas que el chat, con sus permisos y su bitácora.
El asistente no dibuja las tablas de los resultados de un botón; las filas se presentan como pasos.
"""
from odoo import models

# Cantidad máxima de filas que se muestran como pasos.
MAXIMO_FILAS = 8


class AgentePagosBotones(models.AbstractModel):
    _inherit = "migal.agente.pagos"

    def _atiende_al_usuario(self):
        return any(self.env.user.has_group(g) for g in (
            "account.group_account_invoice", "sales_team.group_sale_manager"))

    def _referencia_factura(self, factura):
        """Número o referencia con que cruzar_factura localiza la factura, o False si no tiene."""
        for valor in (factura.name, factura.ref):
            if valor and valor != "/" and 3 <= len(valor) <= 60:
                return valor
        return False

    def _factura_de_la_orden(self, orden):
        """La única factura vigente de la orden; vacío si no hay una sola o no se puede leer."""
        vacio = self.env["account.move"]
        if not (self._atiende_al_usuario() and vacio.has_access("read")):
            return vacio
        facturas = orden.invoice_ids.filtered(lambda f: f.move_type == "in_invoice" and f.state != "cancel")
        return facturas if len(facturas) == 1 and self._referencia_factura(facturas) else vacio

    def _boton(self, accion, etiqueta, icono, descripcion):
        permitido = self._atiende_al_usuario()
        return {"id": accion, "label": etiqueta, "icon": icono, "principal": True, "bloqueada": not permitido,
                "descripcion": descripcion if permitido else "Solo FCO o GER"}

    def _acciones_widget(self, record):
        acciones = super()._acciones_widget(record)
        if record._name == "account.move":
            if record.move_type == "in_invoice" and record.state != "cancel" and self._referencia_factura(record):
                acciones.append(self._boton("cruzar_factura", "Revisar antes de pagar", "fa-check-square-o",
                                            "Orden, recepción, precio y pagos sin aplicar"))
        elif record._name == "purchase.order" and record.state == "purchase":
            if self._factura_de_la_orden(record):
                acciones.append(self._boton("cruzar_factura", "Revisar su factura", "fa-check-square-o",
                                            "Orden, recepción, precio y pagos sin aplicar"))
            acciones.append(self._boton("facturas_por_revisar", "Pendientes del proveedor", "fa-list-ul",
                                        "Facturas observadas y compras sin factura"))
        return acciones

    def _argumentos_widget(self, accion, record, params):
        if accion == "cruzar_factura":
            factura = record if record._name == "account.move" else self._factura_de_la_orden(record)
            referencia = factura and self._referencia_factura(factura)
            if not referencia:
                return None
            return {"factura": referencia, "proveedor": factura.commercial_partner_id.name[:120]}
        if accion == "facturas_por_revisar":
            return {"proveedor": record.partner_id.commercial_partner_id.name[:120]}
        return super()._argumentos_widget(accion, record, params)

    def _pasos_de_tabla(self, tabla):
        columnas, filas = tabla["columnas"], tabla["filas"]
        titulo = columnas.index("Documento") if "Documento" in columnas else 0
        pasos = []
        for fila in filas[:MAXIMO_FILAS]:
            detalle = " · ".join(
                "%s: %s" % (columna, "{:,.2f}".format(valor) if isinstance(valor, float) else valor)
                for i, (columna, valor) in enumerate(zip(columnas, fila)) if i != titulo)
            requiere_atencion = "Motivo" in columnas or "Sin orden" in fila or "Vencido" in fila
            pasos.append({"titulo": fila[titulo], "detalle": detalle,
                          "tipo": "aviso" if requiere_atencion else "info"})
        if len(filas) > MAXIMO_FILAS:
            pasos.append({"titulo": "%s documentos más" % (len(filas) - MAXIMO_FILAS),
                          "detalle": "El listado completo se obtiene al escribir la consulta en este chat.",
                          "tipo": "info"})
        return pasos

    def _widget_desde_resultado(self, res):
        widget = super()._widget_desde_resultado(res)
        if not res.get("ok") or not widget["pasos"]:
            return widget
        if res.get("estado") == "alerta":
            widget["pasos"][-1]["tipo"] = "aviso"
        tabla = (res.get("datos") or {}).get("tabla") or {}
        # Con controles, el detalle ya está en los pasos; la tabla solo los repetiría.
        if not res.get("controles") and tabla.get("filas"):
            widget["pasos"][-1:-1] = self._pasos_de_tabla(tabla)
        return widget
