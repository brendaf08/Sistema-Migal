"""Pruebas de la importación de la factura electrónica del proveedor."""
from odoo.tests import tagged

from .comun import ComunPagos

RUC = "20900000121"
RUC_DESCONOCIDO = "20900000139"


@tagged("post_install", "-at_install", "migal_agente", "migal_agente_pagos")
class TestXmlProveedor(ComunPagos):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.proveedor.vat = RUC

    def xml(self, numero, lineas, ruc=RUC, orden=None, moneda=None, cargo=None):
        """Factura UBL 2.1 sin impuestos con el formato de SUNAT; lineas es [(cantidad, precio)]."""
        moneda = moneda or self.env.company.currency_id.name
        subtotal = sum(cantidad * precio for cantidad, precio in lineas)
        total = subtotal + (cargo or 0.0)
        detalle = "".join(
            '<cac:InvoiceLine><cbc:ID>%s</cbc:ID><cbc:InvoicedQuantity unitCode="NIU">%s</cbc:InvoicedQuantity>'
            '<cbc:LineExtensionAmount currencyID="%s">%.2f</cbc:LineExtensionAmount>'
            "<cac:Item><cbc:Description>[PRUEBA] Item %s</cbc:Description></cac:Item>"
            '<cac:Price><cbc:PriceAmount currencyID="%s">%.4f</cbc:PriceAmount></cac:Price></cac:InvoiceLine>' % (
                i, cantidad, moneda, cantidad * precio, i, moneda, precio)
            for i, (cantidad, precio) in enumerate(lineas, 1))
        referencia = "<cac:OrderReference><cbc:ID>%s</cbc:ID></cac:OrderReference>" % orden.name if orden else ""
        general = ('<cac:AllowanceCharge><cbc:ChargeIndicator>true</cbc:ChargeIndicator>'
                   '<cbc:Amount currencyID="%s">%.2f</cbc:Amount></cac:AllowanceCharge>' % (moneda, cargo)
                   if cargo else "")
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"'
            ' xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"'
            ' xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
            "<cbc:UBLVersionID>2.1</cbc:UBLVersionID><cbc:CustomizationID>2.0</cbc:CustomizationID>"
            "<cbc:ID>%s</cbc:ID><cbc:IssueDate>%s</cbc:IssueDate><cbc:InvoiceTypeCode>01</cbc:InvoiceTypeCode>"
            "<cbc:DocumentCurrencyCode>%s</cbc:DocumentCurrencyCode>%s"
            '<cac:AccountingSupplierParty><cac:Party><cac:PartyIdentification><cbc:ID schemeID="6">%s</cbc:ID>'
            "</cac:PartyIdentification><cac:PartyLegalEntity><cbc:RegistrationName>RAZON SOCIAL DE PRUEBA SAC"
            "</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingSupplierParty>%s"
            '<cac:LegalMonetaryTotal><cbc:LineExtensionAmount currencyID="%s">%.2f</cbc:LineExtensionAmount>'
            '<cbc:PayableAmount currencyID="%s">%.2f</cbc:PayableAmount></cac:LegalMonetaryTotal>%s</Invoice>' % (
                numero, self.hoy, moneda, referencia, ruc, general, moneda, subtotal, moneda, total, detalle)
        ).encode()

    def adjunto(self, contenido, nombre, factura=None):
        valores = {"name": nombre, "raw": contenido, "mimetype": "application/xml"}
        if factura:
            valores.update(res_model="account.move", res_id=factura.id)
        return self.env["ir.attachment"].with_user(self.fco).create(valores)

    def importar(self, numero, lineas, **opciones):
        diario = self.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", self.env.company.id)], limit=1)
        adjunto = self.adjunto(self.xml(numero, lineas, **opciones), "%s.xml" % numero)
        factura = diario.with_user(self.fco).with_context(
            default_move_type="in_invoice")._create_document_from_attachment(adjunto.ids)
        return self.env["account.move"].browse(factura.ids)

    def test_reconoce_al_proveedor_por_el_ruc(self):
        factura = self.importar("F001-00000011", [(10, 100.0)])
        self.assertEqual(factura.partner_id, self.proveedor)
        self.assertEqual(len(factura.invoice_line_ids), 1)

    def test_no_modifica_la_ficha_del_proveedor(self):
        """El usuario de Finanzas no edita contactos y el proveedor no tiene dirección."""
        self.assertFalse(self.env["res.partner"].with_user(self.fco).has_access("write"))
        antes = self.proveedor.write_date
        factura = self.importar("F001-00000017", [(10, 100.0)])
        self.assertEqual(factura.partner_id, self.proveedor)
        self.assertFalse(self.proveedor.street or self.proveedor.country_id)
        self.assertEqual(self.proveedor.write_date, antes)

    def test_ruc_desconocido_no_crea_proveedor(self):
        antes = self.env["res.partner"].search_count([])
        factura = self.importar("F001-00000012", [(10, 100.0)], ruc=RUC_DESCONOCIDO)
        self.assertFalse(factura.partner_id)
        self.assertEqual(self.env["res.partner"].search_count([]), antes)

    def test_completa_el_numero_de_documento(self):
        factura = self.importar("F001-00000013", [(10, 100.0)])
        if not factura.l10n_latam_use_documents:
            self.skipTest("El diario de compras no usa tipos de documento.")
        self.assertEqual(factura.l10n_latam_document_number, "F001-00000013")
        factura.action_post()
        self.assertEqual(factura.state, "posted")
        self.assertIn("F001-00000013", factura.name)

    def test_numero_con_otro_formato_no_se_copia(self):
        factura = self.importar("REF PRUEBA 14", [(10, 100.0)])
        if not factura.l10n_latam_use_documents:
            self.skipTest("El diario de compras no usa tipos de documento.")
        self.assertFalse(factura.l10n_latam_document_number)

    def test_numero_repetido_no_impide_importar(self):
        primera = self.importar("F001-00000016", [(10, 100.0)])
        if not primera.l10n_latam_use_documents:
            self.skipTest("El diario de compras no usa tipos de documento.")
        primera.action_post()
        segunda = self.importar("F001-00000016", [(10, 100.0)])
        self.assertEqual(segunda.state, "draft")
        self.assertEqual(segunda.partner_id, self.proveedor)
