"""Operación diaria de WhatsApp, sin alterar el contrato ni el núcleo del agente."""
from odoo import api, models
from odoo.addons.migal_agente.models.tool_whatsapp import E164_RE, normalizar_telefono


def telefono_migal(raw):
    """Aceptar móviles peruanos de nueve dígitos y números internacionales."""
    if not isinstance(raw, str) or len(raw) > 50:
        return ""
    tel = normalizar_telefono(raw)
    if len(tel) == 9 and tel.isascii() and tel.isdigit() and tel.startswith("9"):
        tel = "+51" + tel
    elif len(tel) == 11 and tel.isascii() and tel.isdigit() and tel.startswith("519"):
        tel = "+" + tel
    return tel if tel.isascii() and E164_RE.fullmatch(tel) else ""


class WhatsappOperacion(models.AbstractModel):
    _inherit = "migal.agente.tool.whatsapp"

    def _evaluar_envio(self, ref, requiere_telefono=True):
        if not requiere_telefono or "migal_telefono_envio" not in self.env.context:
            return super()._evaluar_envio(ref, requiere_telefono=requiere_telefono)
        # Los controles de estado, vigencia, revisión y autorización siguen siendo
        # los del agente. El teléfono puntual no modifica la ficha del cliente.
        order, controles, bloqueos, telefono = super()._evaluar_envio(
            ref, requiere_telefono=False)
        if not order or not requiere_telefono:
            return order, controles, bloqueos, telefono
        numero = telefono_migal(self.env.context.get("migal_telefono_envio"))
        detalle = (
            "Número de destino: %s." % numero if numero else
            "Ingresa un número de WhatsApp válido (ej. 987654321 o +51 987654321)."
        )
        controles.append(self._control("Número de WhatsApp", bool(numero), detalle))
        if not numero:
            bloqueos.append(detalle)
        return order, controles, bloqueos, numero


class AgenteOperacion(models.AbstractModel):
    _inherit = "migal.agente"

    @api.model
    def widget_contexto(self, res_model=False, res_id=False):
        ctx = super().widget_contexto(res_model, res_id)
        if res_model != "sale.order" or not res_id:
            return ctx
        principal = next((a for a in ctx.get("acciones", [])
                          if a["id"] == "procesar_cotizacion"), None)
        if not principal or not any(r in ("VEN", "GER") for r in ctx.get("roles", [])):
            return ctx
        order = self.env["sale.order"].browse(self._id_seguro(res_id)).exists()
        if not order:
            return ctx
        order.check_access("read")
        principal.update(label="Enviar por WhatsApp", descripcion="", principal=True)
        ctx["migal_cotizacion_simple"] = True
        ctx["migal_telefono"] = telefono_migal(order.partner_id.phone)
        return ctx

    @api.model
    def widget_ejecutar(self, accion, res_model=False, res_id=False, params=None):
        if res_model != "sale.order" or accion not in (
                "procesar_cotizacion", "whatsapp", "registrar_envio"):
            return super().widget_ejecutar(accion, res_model, res_id, params)
        params = params if isinstance(params, dict) else {}
        # Mantener el mismo número al registrar el envío, incluso si nunca se
        # guardó en el contacto. El contrato, roles y bitácora siguen en el núcleo.
        if "telefono" in params:
            agente = self.with_context(migal_telefono_envio=params["telefono"])
        else:
            agente = self
        res = super(AgenteOperacion, agente).widget_ejecutar(accion, res_model, res_id, params)
        if res.get("ok") and accion in ("procesar_cotizacion", "whatsapp"):
            if res.get("whatsapp"):
                res["whatsapp"]["order_id"] = self._id_seguro(res_id)
            res["final"] = "Cotización lista para enviar."
            res["avisos"] = [a for a in res.get("avisos", [])
                             if not a.startswith("El mensaje no incluye enlace al portal")]
        elif not res.get("ok") and accion in ("procesar_cotizacion", "whatsapp"):
            errores = [p["detalle"] for p in res.get("pasos", [])
                       if p.get("tipo") == "error" and p.get("detalle")]
            if errores:
                res["final"] = " ".join(errores)
            res.pop("pdf_url", None)
        elif res.get("registrado") and accion == "registrar_envio":
            res["final"] = "Envío registrado."
        return res
