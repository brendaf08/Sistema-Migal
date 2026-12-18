from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    migal_demo_integrado_key = fields.Char(copy=False, readonly=True, index=True)

    _migal_demo_integrado_uniq = models.Constraint(
        "unique(company_id, migal_demo_integrado_key)",
        "Ya existe una cotización para este escenario y compañía.",
    )

    def action_create_sale_order_request_from_quotation(self):
        self.ensure_one()
        accion = super().action_create_sale_order_request_from_quotation()
        if self.migal_demo_integrado_key == "GE703-CASO-INTEGRADO" \
                and isinstance(accion, dict) and accion.get("res_id"):
            solicitud = self.env["sale.order.request"].browse(accion["res_id"]).exists()
            if solicitud:
                solicitud.check_access("write")
                solicitud.write({"delivery_mode": "delivery"})
        return accion
