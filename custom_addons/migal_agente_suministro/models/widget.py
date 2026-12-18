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
