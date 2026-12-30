"""Accesos al flujo de solicitudes desde la cotización."""
from lxml import etree

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    migal_solicitud_id = fields.Many2one(
        "sale.order.request", compute="_compute_migal_solicitud"
    )
    migal_solicitud_activa = fields.Boolean(compute="_compute_migal_solicitud")

    migal_solicitudes_revision_ids = fields.One2many(
        "sale.order.request", "sale_order_revision_id", string="Solicitudes de la revisión"
    )

    @api.model
    def _sale_request_flow_enabled(self):
        # MIGAL usa confirmación directa; las solicitudes anteriores son históricas.
        return False

    @api.depends(
        "current_revision_id",
        "company_id",
        "migal_solicitudes_revision_ids.state",
        "migal_solicitudes_revision_ids.company_id",
        "current_revision_id.migal_solicitudes_revision_ids.state",
        "current_revision_id.migal_solicitudes_revision_ids.company_id",
    )
    @api.depends_context("uid", "company")
    def _compute_migal_solicitud(self):
        Request = self.env["sale.order.request"]
        for order in self:
            revision = order.current_revision_id or order
            domain = [
                ("sale_order_revision_id", "=", revision.id),
                ("company_id", "=", order.company_id.id),
            ]
            order.migal_solicitud_id = False
            order.migal_solicitud_activa = False
            if not revision.id:
                continue
            active = Request.search(
                domain + [("state", "not in", ("cancel", "superseded", "confirmed"))],
                order="id desc",
                limit=1,
            )
            order.migal_solicitud_activa = False  # Las solicitudes históricas no bloquean una cotización.
            order.migal_solicitud_id = active or Request.search(domain, order="id desc", limit=1)

    def action_migal_crear_solicitud(self):
        raise UserError(_("Las solicitudes ya no se utilizan. Confirma la cotización directamente."))

    def action_migal_abrir_solicitud(self):
        self.ensure_one()
        self.check_access("read")
        request = self.migal_solicitud_id
        if not request:
            return self.env["ir.actions.actions"]._for_xml_id(
                "sale_order_request.action_sale_order_request_history"
            )
        request.check_access("read")
        return {
            "type": "ir.actions.act_window",
            "name": _("Solicitud"),
            "res_model": request._name,
            "res_id": request.id,
            "views": [(self.env.ref("sale_order_request.view_sale_order_request_history_form").id, "form")],
            "target": "current",
        }

    def _migal_abrir_documento_venta(self, nombre, cotizacion=False):
        self.ensure_one()
        self.check_access("read")
        return {
            "type": "ir.actions.act_window",
            "name": nombre,
            "res_model": "sale.order",
            "res_id": self.id,
            "views": [(self.env.ref("sale.view_order_form").id, "form")],
            "context": {"migal_ver_como_cotizacion": cotizacion},
            "target": "current",
        }

    def action_migal_ir_cotizacion(self):
        self.ensure_one()
        self.check_access("read")
        quotation = self.migal_solicitud_id.sale_order_id or self
        return quotation._migal_abrir_documento_venta(_("Cotización"), cotizacion=True)

    def action_migal_ir_orden(self):
        self.ensure_one()
        self.check_access("read")
        order = self.current_revision_id or self
        if order.state == "sale":
            return order._migal_abrir_documento_venta(_("Orden de venta"))
        return self.env["ir.actions.actions"]._for_xml_id(
            "migal_reportes.action_migal_ordenes_confirmadas"
        )


class SaleOrderRequest(models.Model):
    _inherit = "sale.order.request"
    _tier_validation_manual_config = True  # No insertar controles de aprobación en el historial.

    @api.model_create_multi
    def create(self, vals_list):
        raise UserError(_("Las solicitudes de orden de venta son históricas. Confirma la cotización directamente."))

    def _migal_solicitud_historica(self):
        raise UserError(_("Esta solicitud pertenece al proceso anterior. Confirma la cotización directamente desde Ventas."))

    def _migal_validar_apertura_confirmacion(self):
        self._migal_solicitud_historica()

    def action_migal_elegir_comprobante(self):
        self._migal_solicitud_historica()

    def action_request_validation(self):
        self._migal_solicitud_historica()

    def action_accept(self):
        self._migal_solicitud_historica()

    def action_cancel(self):
        self._migal_solicitud_historica()

    def action_coordinated_revision(self):
        self._migal_solicitud_historica()

    def validate_tier(self):
        self._migal_solicitud_historica()

    def reject_tier(self):
        self._migal_solicitud_historica()

    def restart_validation(self):
        self._migal_solicitud_historica()

    def action_migal_ir_cotizacion(self):
        self.ensure_one()
        self.check_access("read")
        return self.sale_order_id._migal_abrir_documento_venta(
            _("Cotización"), cotizacion=True
        )

    def action_migal_ir_orden(self):
        self.ensure_one()
        self.check_access("read")
        return self.sale_order_revision_id.action_migal_ir_orden()

    def _add_tier_validation_label(self, node, params):
        if "o_migal_solicitud" not in node.getparent().get("class", "").split():
            return super()._add_tier_validation_label(node, params)
        return etree.fromstring(
            self.env["ir.qweb"]._render("migal_reportes.solicitud_aviso_aprobacion", params)
        )

    def _add_tier_validation_reviews(self, node, params):
        reviews = super()._add_tier_validation_reviews(node, params)
        if "o_migal_solicitud" not in node.getparent().get("class", "").split():
            return reviews
        details = etree.Element("details", {"class": "mt-3", "invisible": "not review_ids"})
        etree.SubElement(details, "summary").text = _("Detalle de aprobaciones")
        details.append(reviews)
        return details
