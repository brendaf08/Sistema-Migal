from odoo import api, models

from odoo.addons.migal_agente.agent.guardrails import normalize


class MigalAgenteWidgetSuministro(models.AbstractModel):
    _inherit = "migal.agente"

    @api.model
    def widget_mensaje(self, texto, res_model=False, res_id=False):
        if res_model == "sale.order" and res_id:
            reconocido = self.env["migal.agente.suministro"]._reconocer(normalize(texto))
            if reconocido and reconocido[0] == "consultar_disponibilidad_producto":
                # Evita que el widget agregue la referencia de la cotización a la del producto.
                return super().widget_mensaje(texto)
        return super().widget_mensaje(texto, res_model, res_id)

    @api.model
    def widget_ejecutar(self, accion, res_model=False, res_id=False, params=None):
        if accion == "suministro.consultar_recepcion" and res_model == "purchase.order" and res_id:
            compra = self.env["purchase.order"].browse(res_id).exists()
            if compra:
                compra.check_access("read")
                # El núcleo evalúa el modelo abstracto como un recordset vacío.
                resultado = self.env["migal.agente.suministro"]._widget_ejecutar(
                    "consultar_recepcion", compra, params or {},
                )
                if resultado is not None:
                    return resultado
        return super().widget_ejecutar(accion, res_model, res_id, params)
