"""Puente temporal para los botones del asistente flotante de este agente."""
from markupsafe import Markup, escape

from odoo import api, models

from odoo.addons.migal_agente.agent import errores


class AsistenteBotonesPagos(models.AbstractModel):
    """Solución temporal hasta que el núcleo ejecute los botones de los agentes especialistas.

    El orquestador comprueba `if agente and record`, y el modelo abstracto del agente es un conjunto
    vacío, que se evalúa como falso. Esta extensión atiende únicamente los botones de este agente.
    Al corregir el núcleo, esta clase se puede eliminar.

    Al cargarse después del núcleo, esta extensión recibe la llamada antes que la capa de robustez. Por
    eso valida el identificador enviado por el navegador y traduce cualquier fallo a una respuesta del
    asistente, igual que el núcleo, en lugar de dejar la pantalla con un error técnico.
    """

    _inherit = "migal.agente"

    @api.model
    def widget_ejecutar(self, accion, res_model=False, res_id=False, params=None):
        codigo, _separador, propia = (accion if isinstance(accion, str) else "").partition(".")
        res_id = self._id_seguro(res_id) if res_id else False
        if not (isinstance(res_model, str) and res_model in self.env):
            res_model = False
        if codigo == "pagos" and propia and res_model and res_id:
            try:
                with self.env.cr.savepoint():
                    record = self.env[res_model].browse(res_id).exists()
                    if record:
                        record.check_access("read")
                        res = self.env["migal.agente.pagos"]._widget_ejecutar(
                            propia, record, params if isinstance(params, dict) else {})
                        if res is not None:
                            return res
            except Exception as exc:  # noqa: BLE001 - un botón nunca debe dejar la pantalla sin respuesta
                _estado, titulo, mensaje, _escalar = errores.traducir(exc, "widget pagos.%s" % propia)
                return {"ok": False, "pasos": [{"titulo": titulo, "detalle": mensaje, "tipo": "error"}],
                        "final": mensaje, "avisos": [], "html": str(Markup("<p>%s</p>") % escape(mensaje))}
        return super().widget_ejecutar(accion, res_model, res_id, params)
