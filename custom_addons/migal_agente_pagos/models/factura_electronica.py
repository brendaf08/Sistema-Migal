"""Lectura e importación de la factura electrónica del proveedor (UBL 2.1 con el formato de SUNAT).

La importación estándar de Odoo no reconoce el RUC declarado solo como identificación de la parte ni
completa el número del comprobante. Este módulo cubre ambos casos; la factura permanece en borrador.
"""
import math
import re

from lxml import etree

from odoo import models

ESPACIOS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
RAIZ_FACTURA = "{urn:oasis:names:specification:ubl:schema:xsd:Invoice-2}Invoice"
# Identificación de tipo 6 del catálogo 06 de SUNAT: RUC.
RUTA_RUC = ".//{*}AccountingSupplierParty//{*}PartyIdentification/{*}ID[@schemeID='6']"
# Serie de cuatro caracteres y correlativo de hasta ocho dígitos.
FORMATO_NUMERO = r"[A-Z0-9]{4}-\d{1,8}"


def leer_factura_electronica(contenido):
    """Datos de una factura UBL, o None si el contenido no es una."""
    if not contenido:
        return None

    def numero(nodo, ruta):
        return finito(nodo.findtext(ruta, "0", ESPACIOS) or 0)

    def finito(texto):
        # NaN o infinito no son importes: un XML con esos valores no se usa para comparar.
        valor = float(texto)
        if not math.isfinite(valor):
            raise ValueError("Importe no finito en la factura electrónica: %r" % texto)
        return valor

    try:
        arbol = etree.fromstring(contenido, etree.XMLParser(resolve_entities=False, no_network=True))
        if arbol.tag != RAIZ_FACTURA:
            return None
        total = arbol.findtext("cac:LegalMonetaryTotal/cbc:PayableAmount", None, ESPACIOS)
        datos = {
            "numero": (arbol.findtext("cbc:ID", "", ESPACIOS) or "").strip(),
            "moneda": (arbol.findtext("cbc:DocumentCurrencyCode", "", ESPACIOS) or "").strip(),
            # El total del comprobante incluye los anticipos ya descontados del importe por pagar.
            "total": None if total is None else finito(total) + numero(
                arbol, "cac:LegalMonetaryTotal/cbc:PrepaidAmount"),
            "lineas": [(numero(l, "cbc:InvoicedQuantity"), numero(l, "cbc:LineExtensionAmount"))
                       for l in arbol.findall("cac:InvoiceLine", ESPACIOS)],
            "cargos_generales": arbol.find("cac:AllowanceCharge", ESPACIOS) is not None,
        }
        if datos["total"] is not None:
            finito(datos["total"])
        return datos
    except (etree.XMLSyntaxError, ValueError):
        return None


class FacturaElectronicaProveedor(models.AbstractModel):
    _inherit = "account.edi.xml.ubl_20"

    def _import_retrieve_partner_vals(self, tree, role):
        valores = super()._import_retrieve_partner_vals(tree, role)
        if role != "AccountingSupplier":
            return valores
        ruc = (valores.get("vat") or tree.findtext(RUTA_RUC) or "").strip()
        if not re.fullmatch(r"\d{11}", ruc):
            return valores
        # Solo se usa un RUC ya registrado y sin ambigüedad: la importación no crea proveedores nuevos.
        proveedores = self.env["res.partner"].search(
            [("vat", "=", ruc), ("company_id", "in", (False, self.env.company.id))]).commercial_partner_id
        if len(proveedores) == 1:
            valores.update(vat=ruc, migal_proveedor_id=proveedores.id)
        return valores

    def _import_partner(self, company_id, name, phone, email, vat, **kwargs):
        if kwargs.get("migal_proveedor_id"):
            # Odoo completa la dirección vacía del proveedor y, sin permiso sobre los contactos, la
            # importación completa falla. El proveedor registrado se asigna sin modificar su ficha.
            return self.env["res.partner"].browse(kwargs["migal_proveedor_id"]), []
        return super()._import_partner(company_id, name, phone, email, vat, **kwargs)


class AccountMove(models.Model):
    _inherit = "account.move"

    def _extend_with_attachments(self, files_data, new=False):
        resultado = super()._extend_with_attachments(files_data, new)
        # Se completa al final, cuando el proveedor ya está definido por el RUC o por la orden de compra.
        self._migal_completar_numero_documento()
        return resultado

    def _migal_completar_numero_documento(self):
        """Copia al borrador el número del comprobante que declara su factura electrónica."""
        if "l10n_latam_document_number" not in self._fields:
            return
        for factura in self:
            if not (factura.move_type == "in_invoice" and factura.state == "draft"
                    and factura.l10n_latam_use_documents and factura.l10n_latam_document_type_id
                    and not factura.l10n_latam_document_number):
                continue
            factura.invalidate_recordset(["ubl_cii_xml_id", "ubl_cii_xml_file"])
            datos = leer_factura_electronica(factura.ubl_cii_xml_id.raw)
            if datos and re.fullmatch(FORMATO_NUMERO, datos["numero"]):
                factura.l10n_latam_document_number = datos["numero"]
