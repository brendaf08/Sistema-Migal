"""Evento que escucha el agente: recepción validada (EV-027).

La escucha deja una nota interna en la factura afectada, sin modificarla. Se ejecuta con los permisos
de quien origina el evento: sin acceso de lectura a las facturas, no deja nota.
"""
import logging

from markupsafe import Markup

from odoo import models

_logger = logging.getLogger(__name__)


class AgentePagosEscuchas(models.AbstractModel):
    _inherit = "migal.agente.pagos"

    def _anotar(self, registro, titulo, detalles=()):
        """Nota interna en el historial del documento."""
        cuerpo = Markup("<p><b>Cuentas por pagar:</b> %s</p>") % titulo
        if detalles:
            cuerpo += Markup("<ul>%s</ul>") % Markup().join(Markup("<li>%s</li>") % d for d in detalles)
        registro.message_post(body=cuerpo, message_type="comment", subtype_xmlid="mail.mt_note")

    def _al_validarse_recepcion(self, datos):
        """EV-027: cruza de nuevo las facturas pendientes de la orden recibida y anota el resultado."""
        referencia = datos.get("orden_compra")
        if not referencia or not self.env["account.move"].has_access("read"):
            _logger.info("Agente pagos: EV-027 sin nota (%s, %s).", datos.get("recepcion"), referencia)
            return
        orden = self.env["purchase.order"].search(
            [("name", "=", referencia), ("company_id", "in", self.env.companies.ids)], limit=1)
        pendientes = orden.invoice_ids.filtered(
            lambda f: f.move_type == "in_invoice" and (
                f.state == "draft" or (f.state == "posted" and f.payment_state in ("not_paid", "partial"))))
        for factura in pendientes:
            revision = self._revisar(factura)
            if revision["diferencias"]:
                titulo = "recepción %s validada. Revisar antes de pagar:" % datos.get("recepcion")
            else:
                titulo = "recepción %s validada. Sin diferencias en el cruce." % datos.get("recepcion")
            self._anotar(factura, titulo, revision["diferencias"])
