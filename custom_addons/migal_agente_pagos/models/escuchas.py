"""Eventos que escucha el agente: recepción validada (EV-027) e inconsistencia contable (EV-058).

Cada escucha deja una nota interna en el documento afectado, sin modificarlo. Se ejecuta con los permisos
de quien origina el evento: sin acceso de lectura a las facturas, no deja nota.
"""
import logging

from markupsafe import Markup

from odoo import models

_logger = logging.getLogger(__name__)

# Códigos con los que contabilidad identifica cada inconsistencia. Un tipo desconocido se muestra tal cual llega.
TIPOS_INCONSISTENCIA = {
    "factura_sin_recepcion": "Factura de proveedor sin recepción",
    "pago_sin_factura": "Pago sin factura aplicada",
    "monto_no_cuadra": "Precio unitario distinto al de la orden de compra",
}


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

    def _documentos_observados(self, referencia):
        """Facturas y pagos de proveedor identificados por la referencia."""
        documentos = []
        if self.env["account.move"].has_access("read"):
            documentos += list(self._buscar_facturas(referencia))
        if self.env["account.payment"].has_access("read"):
            documentos += list(self.env["account.payment"].search(
                [("name", "=", referencia), ("partner_type", "=", "supplier"),
                 ("company_id", "=", self.env.company.id)]))
        return documentos

    def _al_detectarse_inconsistencia(self, datos):
        """EV-058: anota la observación de contabilidad en la factura o el pago al proveedor."""
        referencia = (datos.get("documento") or "").strip()
        documentos = self._documentos_observados(referencia) if len(referencia) >= 3 else []
        if len(documentos) != 1:
            # Los documentos de clientes no aparecen aquí; una referencia repetida no se adivina.
            _logger.info("Agente pagos: EV-058 sin nota (%s, %s coincidencias).", referencia, len(documentos))
            return
        tipo = TIPOS_INCONSISTENCIA.get(datos.get("tipo"), datos.get("tipo"))
        self._anotar(documentos[0], "observación de Contabilidad para revisar.",
                     [valor for valor in (tipo, datos.get("detalle")) if valor])
