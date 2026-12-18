"""Eventos que emite el agente de cadena de suministro."""
from odoo import models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _action_done(self):
        res = super()._action_done()
        agente = self.env["migal.agente.suministro"]
        for picking in self.filtered(lambda p: p.picking_type_code == "incoming" and p.state == "done"):
            agente._emitir("EV-027", {
                "recepcion": picking.name,
                "recepcion_id": picking.id,
                "orden_compra": picking.origin or "",
                "orden_compra_id": picking.purchase_id.id or False,
                "proveedor": picking.partner_id.display_name or "",
                "lineas": [{"producto": m.product_id.display_name, "producto_id": m.product_id.id,
                            "recibido": m.quantity} for m in picking.move_ids],
            })
            propuesta = agente.proponer_despacho_parcial(picking.name)
            self.env["migal.agente"]._registrar_interno(
                "evento", "[propuesta EV-027] %s" % picking.name,
                [{"agente": "suministro", "tool": "proponer_despacho_parcial", "evento": "EV-027"}],
                propuesta, agente="suministro", res_model="stock.picking", res_id=picking.id,
            )
        return res
