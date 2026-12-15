"""Pruebas de robustez del agente de cuentas por pagar ante entradas hostiles o atípicas.

Cada caso reproduce una entrada que antes interrumpía la operación o producía un resultado engañoso.
"""
from datetime import timedelta

from odoo.tests import tagged

from ..models.agente import _importe_escrito
from ..models.factura_electronica import leer_factura_electronica
from .comun import ComunPagos

RUC = "20900000147"
XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"'
    ' xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"'
    ' xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
    "<cbc:ID>F001-00000777</cbc:ID><cbc:DocumentCurrencyCode>%s</cbc:DocumentCurrencyCode>"
    "<cac:LegalMonetaryTotal><cbc:PayableAmount>%s</cbc:PayableAmount></cac:LegalMonetaryTotal>"
    "<cac:InvoiceLine><cbc:InvoicedQuantity>%s</cbc:InvoicedQuantity>"
    "<cbc:LineExtensionAmount>1000.00</cbc:LineExtensionAmount></cac:InvoiceLine></Invoice>")


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestRobustezPagos(ComunPagos):

    def xml(self, total="1000.00", cantidad="10"):
        return (XML % (self.env.company.currency_id.name, total, cantidad)).encode()

    def recibir(self, orden, cantidad):
        picking = orden.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
        picking.move_ids.quantity = cantidad
        picking.with_context(skip_backorder=True).button_validate()

    def pulsar(self, accion, res_model, res_id, user=None):
        return self.env["migal.agente"].with_user(user or self.fco).widget_ejecutar(
            "pagos.%s" % accion, res_model, res_id)

    # Factura electrónica con importes no numéricos
    def test_xml_con_importes_no_finitos_no_se_considera_valido(self):
        self.assertTrue(leer_factura_electronica(self.xml()))
        for total, cantidad in (("NaN", "10"), ("Infinity", "10"), ("-inf", "10"), ("1e400", "10"),
                                ("1000.00", "nan")):
            self.assertIsNone(leer_factura_electronica(self.xml(total, cantidad)), (total, cantidad))

    def test_xml_no_finito_adjunto_no_interrumpe_la_revision(self):
        factura = self.factura(self.orden())
        self.env["ir.attachment"].create({"name": "comprobante.xml", "raw": self.xml("NaN"),
                                          "res_model": "account.move", "res_id": factura.id})
        with self.recepcion(10):
            cruce = self.ejecutar("cruzar_factura", {"factura": factura.ref})
            programa = self.ejecutar("proponer_programa_pagos", {})
        self.assertTrue(cruce["ok"], cruce["mensaje"])
        self.assertNotIn("Factura electrónica", [c["control"] for c in cruce["controles"]])
        self.assertTrue(programa["ok"], programa["mensaje"])
        self.assertIn(factura.name, programa["datos"]["programa"])

    # Fecha del comprobante
    def test_fecha_inexistente_se_rechaza_sin_crear_factura(self):
        orden = self.orden()
        self.recibir(orden, 10)
        res = self.ejecutar("preparar_factura_compra", {
            "orden_compra": orden.name, "numero": "F001-00000901", "fecha": "2026-02-30"})
        self.assertFalse(res["ok"])
        self.assertEqual(res["estado"], "entrada_invalida")
        self.assertIn("fecha", res["mensaje"].lower())
        self.assertFalse(orden.invoice_ids)

    def test_fecha_futura_se_rechaza_sin_crear_factura(self):
        orden = self.orden()
        self.recibir(orden, 10)
        res = self.ejecutar("preparar_factura_compra", {
            "orden_compra": orden.name, "numero": "F001-00000902", "fecha": str(self.hoy + timedelta(days=3))})
        self.assertFalse(res["ok"])
        self.assertIn("posterior", res["mensaje"])
        self.assertFalse(orden.invoice_ids)

    # Proveedor indicado por RUC
    def test_el_proveedor_se_puede_indicar_por_ruc(self):
        self.proveedor.vat = RUC
        factura = self.factura()
        programa = self.ejecutar("proponer_programa_pagos", {"proveedor": RUC})
        self.assertIn(factura.name, programa["datos"]["sin_orden"])
        revision = self.ejecutar("facturas_por_revisar", {"proveedor": RUC})
        self.assertIn(factura.name, revision["datos"]["facturas"])

    # Botones del asistente con datos manipulados desde el navegador
    def test_boton_con_identificador_manipulado_responde_sin_error(self):
        for res_id in ("abc", "1 OR 1=1", -5, 2 ** 40, 3.7):
            res = self.pulsar("facturas_por_vencer", "res.partner", res_id)
            self.assertIn("pasos", res, res_id)

    def test_boton_sobre_documento_sin_acceso_responde_sin_error(self):
        factura = self.factura(self.orden())
        res = self.pulsar("cruzar_factura", "account.move", factura.id, user=self.sin_rol)
        self.assertFalse(res["ok"])
        self.assertTrue(res["pasos"])

    def test_boton_de_proveedor_con_nombre_largo(self):
        proveedor = self.env["res.partner"].create({"name": "[PRUEBA] " + "Ferreteria " * 20, "supplier_rank": 1})
        res = self.pulsar("facturas_por_vencer", "res.partner", proveedor.id)
        self.assertTrue(res["ok"], res["final"])

    # Frases del chat
    def test_chat_reconoce_la_ventana_de_dias(self):
        agente = self.env["migal.agente.pagos"]
        self.assertEqual(agente._reconocer("facturas por vencer en 30 dias"), ("facturas_por_vencer", {"dias": 30}))
        self.assertEqual(agente._reconocer("facturas por vencer"), ("facturas_por_vencer", {}))
        self.assertEqual(agente._reconocer("facturas por vencer en 5000 dias"), ("facturas_por_vencer", {"dias": 730}))

    def test_importe_con_punto_de_miles_y_coma_decimal(self):
        self.assertEqual(_importe_escrito("1.481,44"), 1481.44)
        self.assertEqual(_importe_escrito("1,481.44"), 1481.44)
        self.assertEqual(_importe_escrito("1.481"), "1.481")
