"""Datos y utilidades compartidos por las pruebas del agente de cuentas por pagar."""
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, new_test_user


class ComunPagos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("migal_agente.llm_enabled", "False")
        cls.hoy = fields.Date.context_today(cls.env.user)
        cls.fco = new_test_user(cls.env, login="fco_cruce", groups="account.group_account_invoice")
        cls.ger = new_test_user(cls.env, login="ger_cruce",
                                groups="sales_team.group_sale_manager,account.group_account_manager")
        cls.sin_rol = new_test_user(cls.env, login="base_cruce", groups="base.group_user")
        cls.proveedor = cls.env["res.partner"].create({"name": "[PRUEBA] Proveedor cruce", "supplier_rank": 1})
        cls.producto = cls.env["product.product"].create({"name": "[PRUEBA] Producto cruce", "type": "consu"})
        cls.correlativo = 0

    def orden(self, cantidad=10, precio=100.0, proveedor=None, producto=None):
        orden = self.env["purchase.order"].create({
            "partner_id": (proveedor or self.proveedor).id,
            "order_line": [Command.create({"product_id": (producto or self.producto).id, "product_qty": cantidad,
                                           "price_unit": precio, "tax_ids": []})]})
        orden.button_confirm()
        return orden

    def factura(self, orden=None, cantidad=10, precio=100.0, proveedor=None, referencia=None,
                tipo="in_invoice", publicar=True):
        type(self).correlativo += 1
        producto = orden.order_line[:1].product_id if orden else self.producto
        linea = {"product_id": producto.id, "quantity": cantidad, "price_unit": precio, "tax_ids": []}
        if orden:
            linea["purchase_line_id"] = orden.order_line[:1].id
        factura = self.env["account.move"].create({
            "move_type": tipo, "partner_id": (proveedor or self.proveedor).id, "invoice_date": self.hoy,
            "ref": referencia or "PRUEBA-CRUCE-%s" % self.correlativo,
            "invoice_line_ids": [Command.create(linea)]})
        if "l10n_latam_document_number" in factura._fields and factura.l10n_latam_use_documents:
            factura.l10n_latam_document_number = "F077-%08d" % self.correlativo
        if publicar:
            factura.action_post()
        return factura

    def recepcion(self, recibido, simulado=False, ok=True):
        """Sustituye la consulta a suministro para no depender de su implementación."""
        def consultar(agente, herramienta, args):
            return {"ok": ok, "estado": "ok" if ok else "sin_permiso", "simulado": simulado,
                    "datos": {"orden_compra": args["orden_compra"], "productos": [
                        {"producto": self.producto.display_name, "pedido": 10, "recibido": recibido,
                         "pendiente": max(10 - recibido, 0)}]}}
        return patch.object(self.env.registry["migal.agente.pagos"], "_consultar", autospec=True,
                            side_effect=consultar)

    def ejecutar(self, herramienta, args, user=None):
        return self.env["migal.agente"].with_user(user or self.fco).ejecutar_herramienta(herramienta, args)
