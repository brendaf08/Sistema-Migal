"""Puente temporal para los botones del asistente flotante de este agente."""
from odoo import api, models


class AsistenteBotonesPagos(models.AbstractModel):
    """Solución temporal hasta que el núcleo ejecute los botones de los agentes especialistas.

    El orquestador comprueba `if agente and record`, y el modelo abstracto del agente es un conjunto
    vacío, que se evalúa como falso. Esta extensión atiende únicamente los botones de este agente.
    Al corregir el núcleo, esta clase se puede eliminar.
    """

    _inherit = "migal.agente"

    @api.model
    def widget_ejecutar(self, accion, res_model=False, res_id=False, params=None):
        codigo, _separador, propia = (accion or "").partition(".")
        if codigo == "pagos" and propia and res_model in self.env and res_id:
            record = self.env[res_model].browse(res_id).exists()
            if record:
                record.check_access("read")
                res = self.env["migal.agente.pagos"]._widget_ejecutar(propia, record, params or {})
                if res is not None:
                    return res
        return super().widget_ejecutar(accion, res_model, res_id, params)
