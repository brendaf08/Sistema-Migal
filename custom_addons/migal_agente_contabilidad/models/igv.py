"""Bloque 3: Cálculo referencial del IGV mensual por tipo de comprobante (RN-009).

El IGV se identifica solo a partir de las líneas de impuesto del comprobante
(``l10n_pe_edi_tax_code == '1000'`` o nombre/grupo que contenga «IGV»). Nunca se toma el
total de impuestos como si fuera IGV: los impuestos que no se pueden identificar se
informan por separado y el documento se marca como no identificado.
"""
import logging
import re

from odoo import fields, models
from odoo.tools import float_compare

from odoo.addons.migal_agente.agent.guardrails import normalize

_logger = logging.getLogger(__name__)

TIPOS_COMPROBANTE_MOVE = ("out_invoice", "out_refund", "in_invoice", "in_refund")
TIPOS_IMPUESTO_LINEA = ("tax", "non_deductible_tax")


def _soles(valor):
    return "S/ {:,.2f}".format(valor or 0.0)


class AgenteContabilidadIgv(models.AbstractModel):
    _inherit = "migal.agente.contabilidad"

    def _clasificar_comprobante_igv(self, move):
        """Determina operación, categoría fiscal, código y etiqueta del comprobante."""
        operacion = "venta" if move.move_type.startswith("out") else "compra"
        tiene_latam = "l10n_latam_document_type_id" in move._fields
        doc_type = move.l10n_latam_document_type_id if tiene_latam else False
        es_debito = bool("debit_origin_id" in move._fields and move.debit_origin_id)

        if doc_type:
            codigo = (doc_type.code or "").strip() or "LATAM"
            nombre = doc_type.name or doc_type.display_name
            internal = getattr(doc_type, "internal_type", False)
            if internal == "credit_note" or move.move_type in ("out_refund", "in_refund"):
                categoria = "nota_credito"
            elif internal == "debit_note" or es_debito:
                categoria = "nota_debito"
            else:
                categoria = "comprobante"
            return {
                "operacion": operacion,
                "categoria": categoria,
                "codigo": codigo,
                "nombre": "%s (%s)" % (nombre, "Venta" if operacion == "venta" else "Compra"),
                "con_latam": True,
            }

        if move.move_type in ("out_refund", "in_refund"):
            return {
                "operacion": operacion,
                "categoria": "nota_credito",
                "codigo": "NC",
                "nombre": "Nota de crédito de %s" % ("venta" if operacion == "venta" else "compra"),
                "con_latam": False,
            }
        if es_debito:
            return {
                "operacion": operacion,
                "categoria": "nota_debito",
                "codigo": "ND",
                "nombre": "Nota de débito de %s" % ("venta" if operacion == "venta" else "compra"),
                "con_latam": False,
            }
        return {
            "operacion": operacion,
            "categoria": "comprobante",
            "codigo": "FAC",
            "nombre": "Factura de venta" if operacion == "venta" else "Factura de proveedor",
            "con_latam": False,
        }

    def _es_impuesto_igv(self, tax):
        """Indica si un impuesto es IGV, sin depender de que la localización esté instalada."""
        if not tax:
            return False
        codigo = getattr(tax, "l10n_pe_edi_tax_code", False)
        if isinstance(codigo, str) and codigo.strip():
            return codigo.strip() == "1000"
        textos = [tax.name or "", tax.description or ""]
        normalizado = normalize(" ".join(textos))
        return bool(re.search(r"\bigv\b", normalizado)) or "impuesto general a las ventas" in normalizado

    def _lineas_impuesto_move(self, move):
        """Líneas que representan impuestos del comprobante (incluye ajustes de redondeo)."""
        return move.line_ids.filtered(
            lambda l: l.display_type in TIPOS_IMPUESTO_LINEA
            or (l.display_type == "rounding" and l.tax_repartition_line_id)
        )

    def _igv_del_move(self, move, signo):
        """Calcula base, IGV, otros impuestos y total de un comprobante.

        ``signo`` es +1 para ventas y -1 para compras, de modo que las notas de crédito
        reduzcan el total correspondiente. Devuelve además ``igv_identificado``: si hay
        impuestos pero ninguna línea se puede reconocer como IGV, no se atribuye IGV.
        """
        lineas = self._lineas_impuesto_move(move)
        igv_lineas = lineas.filtered(lambda l: self._es_impuesto_igv(l.tax_line_id))
        otras_lineas = lineas - igv_lineas

        precision = (move.currency_id.rounding if move.currency_id else 0.01) or 0.01
        base = signo * float(move.amount_untaxed_signed or 0.0)
        total_impuestos = signo * float(move.amount_tax_signed or 0.0)
        total = signo * float(move.amount_total_signed or 0.0)

        if igv_lineas:
            igv = signo * -sum(igv_lineas.mapped("balance"))
            otros = total_impuestos - igv
            identificado = True
        elif float_compare(total_impuestos, 0.0, precision_rounding=precision) == 0:
            igv = 0.0
            otros = 0.0
            identificado = True
        else:
            # Hay impuestos, pero no se puede afirmar que sean IGV.
            igv = 0.0
            otros = total_impuestos
            identificado = False

        # Cualquier diferencia de redondeo entre líneas y cabecera queda en "otros".
        return {
            "base": round(base, 2),
            "igv": round(igv, 2),
            "otros_impuestos": round(otros, 2),
            "impuestos_totales": round(total_impuestos, 2),
            "total": round(total, 2),
            "igv_identificado": identificado,
        }

    def _calcular_igv_periodo(self, company, inicio, fin):
        """Calcula el IGV referencial del periodo [inicio, fin] por tipo de comprobante.

        Solo incluye documentos ``posted`` de la compañía activa (borradores y cancelados
        se informan aparte en ``excluidos``). Nunca suma líneas junto con cabecera para
        evitar duplicar impuestos.
        """
        Move = self.env["account.move"]
        vacio = {
            "calculable": False,
            "sin_permiso": False,
            "motivo": False,
            "igv_ventas": 0.0,
            "igv_compras": 0.0,
            "igv_neto_periodo": 0.0,
            "igv_identificado": False,
            "documentos_sin_igv_identificado": 0,
            "impuestos_totales_ventas": 0.0,
            "impuestos_totales_compras": 0.0,
            "otros_impuestos_ventas": 0.0,
            "otros_impuestos_compras": 0.0,
            "por_tipo": [],
        }
        if not Move.has_access("read"):
            vacio.update({
                "sin_permiso": True,
                "motivo": "Sin permiso de lectura sobre account.move.",
            })
            return vacio
        requeridos = ("amount_tax_signed", "amount_untaxed_signed", "amount_total_signed", "invoice_date")
        faltantes = [c for c in requeridos if c not in Move._fields]
        if faltantes:
            vacio.update({
                "motivo": "Campos fiscales no disponibles en account.move: %s." % ", ".join(faltantes),
            })
            return vacio

        dominio_base = [
            ("company_id", "=", company.id),
            ("move_type", "in", TIPOS_COMPROBANTE_MOVE),
            ("invoice_date", ">=", inicio),
            ("invoice_date", "<=", fin),
        ]
        publicados = Move.search(dominio_base + [("state", "=", "posted")], order="invoice_date, id")
        borradores = Move.search_count(dominio_base + [("state", "=", "draft")])
        cancelados = Move.search_count(dominio_base + [("state", "=", "cancel")])

        latam_en_modelo = "l10n_latam_document_type_id" in Move._fields
        sin_tipo_latam = 0
        grupos = {}
        resumen_ventas = {
            "comprobantes": 0.0, "notas_debito": 0.0, "notas_credito": 0.0,
            "igv_neto": 0.0, "impuestos_totales": 0.0, "otros_impuestos": 0.0,
            "documentos_sin_igv_identificado": 0,
        }
        resumen_compras = {
            "comprobantes": 0.0, "notas_debito": 0.0, "notas_credito": 0.0,
            "igv_neto": 0.0, "impuestos_totales": 0.0, "otros_impuestos": 0.0,
            "documentos_sin_igv_identificado": 0,
        }

        for move in publicados:
            info = self._clasificar_comprobante_igv(move)
            if not info["con_latam"]:
                sin_tipo_latam += 1
            signo_op = 1.0 if info["operacion"] == "venta" else -1.0
            calculo = self._igv_del_move(move, signo_op)

            clave = (info["operacion"], info["codigo"], info["nombre"], info["categoria"])
            bucket = grupos.setdefault(clave, {
                "operacion": info["operacion"],
                "codigo_tipo": info["codigo"],
                "tipo_comprobante": info["nombre"],
                "categoria": info["categoria"],
                "cantidad": 0,
                "base_imponible": 0.0,
                "igv": 0.0,
                "otros_impuestos": 0.0,
                "impuestos_totales": 0.0,
                "total": 0.0,
                "documentos_sin_igv_identificado": 0,
            })
            bucket["cantidad"] += 1
            bucket["base_imponible"] = round(bucket["base_imponible"] + calculo["base"], 2)
            bucket["igv"] = round(bucket["igv"] + calculo["igv"], 2)
            bucket["otros_impuestos"] = round(bucket["otros_impuestos"] + calculo["otros_impuestos"], 2)
            bucket["impuestos_totales"] = round(
                bucket["impuestos_totales"] + calculo["impuestos_totales"], 2)
            bucket["total"] = round(bucket["total"] + calculo["total"], 2)

            destino = resumen_ventas if info["operacion"] == "venta" else resumen_compras
            destino["igv_neto"] = round(destino["igv_neto"] + calculo["igv"], 2)
            destino["impuestos_totales"] = round(
                destino["impuestos_totales"] + calculo["impuestos_totales"], 2)
            destino["otros_impuestos"] = round(
                destino["otros_impuestos"] + calculo["otros_impuestos"], 2)
            if not calculo["igv_identificado"]:
                bucket["documentos_sin_igv_identificado"] += 1
                destino["documentos_sin_igv_identificado"] += 1
            if info["categoria"] == "nota_credito":
                destino["notas_credito"] = round(destino["notas_credito"] + abs(calculo["igv"]), 2)
            elif info["categoria"] == "nota_debito":
                destino["notas_debito"] = round(destino["notas_debito"] + calculo["igv"], 2)
            else:
                destino["comprobantes"] = round(destino["comprobantes"] + calculo["igv"], 2)

        por_tipo = sorted(
            grupos.values(),
            key=lambda g: (0 if g["operacion"] == "venta" else 1, g["codigo_tipo"], g["tipo_comprobante"]),
        )
        igv_ventas = resumen_ventas["igv_neto"]
        igv_compras = resumen_compras["igv_neto"]
        igv_neto_periodo = round(igv_ventas - igv_compras, 2)
        documentos_sin_igv = (
            resumen_ventas["documentos_sin_igv_identificado"]
            + resumen_compras["documentos_sin_igv_identificado"]
        )

        return {
            "calculable": True,
            "sin_permiso": False,
            "motivo": False,
            "latam_en_modelo": latam_en_modelo,
            "documentos_sin_tipo_latam": sin_tipo_latam,
            "cantidad_documentos": len(publicados),
            "excluidos": {"borradores": borradores, "cancelados": cancelados},
            "ventas": resumen_ventas,
            "compras": resumen_compras,
            "igv_ventas": igv_ventas,
            "igv_compras": igv_compras,
            "igv_neto_periodo": igv_neto_periodo,
            "igv_identificado": documentos_sin_igv == 0,
            "documentos_sin_igv_identificado": documentos_sin_igv,
            "impuestos_totales_ventas": resumen_ventas["impuestos_totales"],
            "impuestos_totales_compras": resumen_compras["impuestos_totales"],
            "otros_impuestos_ventas": resumen_ventas["otros_impuestos"],
            "otros_impuestos_compras": resumen_compras["otros_impuestos"],
            "por_tipo": por_tipo,
        }

    def igv_mensual(self, periodo=None):
        """Calcula el IGV referencial del mes desglosado por tipo de comprobante (RN-009)."""
        from .agente import _rango_periodo

        titulo = "IGV del mes por tipo de comprobante"
        periodo_norm, inicio, fin, err = _rango_periodo(periodo, self._hoy())
        if err:
            return self._resultado(False, "error", titulo, err)

        company = self.env.company
        calc = self._calcular_igv_periodo(company, inicio, fin)
        if not calc["calculable"]:
            estado = "sin_permiso" if calc.get("sin_permiso") else "alerta"
            return self._resultado(
                not calc.get("sin_permiso"), estado, titulo, calc["motivo"],
                reglas=["RN-009"],
                controles=[self._control("Campos fiscales IGV", False, calc["motivo"])],
                avisos=[],
                datos={
                    "company_id": company.id,
                    "periodo": periodo_norm,
                    "fecha_desde": fields.Date.to_string(inicio),
                    "fecha_hasta": fields.Date.to_string(fin),
                    "calculable": False,
                    "caracter_referencial": True,
                    "keyfacil_emisor": True,
                    "igv_identificado": False,
                    "documentos_sin_igv_identificado": 0,
                    "por_tipo": [],
                },
            )

        filas = [
            [
                g["operacion"].capitalize(),
                g["tipo_comprobante"],
                g["codigo_tipo"],
                g["cantidad"],
                _soles(g["base_imponible"]),
                _soles(g["igv"]),
                _soles(g["otros_impuestos"]),
                _soles(g["impuestos_totales"]),
                _soles(g["total"]),
            ]
            for g in calc["por_tipo"]
        ]
        if calc["por_tipo"]:
            filas.append([
                "RESUMEN",
                "IGV ventas neto / compras neto / diferencia",
                "-",
                calc["cantidad_documentos"],
                "-",
                "%s / %s / %s" % (
                    _soles(calc["igv_ventas"]),
                    _soles(calc["igv_compras"]),
                    _soles(calc["igv_neto_periodo"]),
                ),
                _soles(calc["otros_impuestos_ventas"] + calc["otros_impuestos_compras"]),
                _soles(calc["impuestos_totales_ventas"] + calc["impuestos_totales_compras"]),
                "-",
            ])

        avisos = []
        if not calc["igv_identificado"]:
            avisos.append(
                "No se pudo identificar el IGV en %s comprobante(s); sus impuestos se muestran por separado."
                % calc["documentos_sin_igv_identificado"]
            )
        if not calc["latam_en_modelo"]:
            avisos.append(
                "El tipo de documento fiscal no está disponible en algunos comprobantes; se agruparon por tipo contable."
            )
        elif calc["documentos_sin_tipo_latam"]:
            avisos.append(
                "%s comprobante(s) no tienen tipo de documento fiscal asignado; se agruparon por tipo contable." % calc["documentos_sin_tipo_latam"]
            )
        excl = calc["excluidos"]
        if excl["borradores"] or excl["cancelados"]:
            avisos.append(
                "Se excluyeron %s borrador(es) y %s documento(s) cancelado(s) del periodo." % (excl["borradores"], excl["cancelados"])
            )

        if calc["cantidad_documentos"]:
            estado = "ok"
            mensaje = (
                f"Periodo {periodo_norm}: IGV de ventas {_soles(calc['igv_ventas'])}, "
                f"IGV de compras {_soles(calc['igv_compras'])}, diferencia {_soles(calc['igv_neto_periodo'])} "
                f"({calc['cantidad_documentos']} comprobante(s) contabilizado(s)). "
                "Este resumen es informativo y no sustituye la declaración fiscal."
            )
        else:
            estado = "sin_resultados"
            mensaje = (
                f"No se encontraron comprobantes contabilizados en el periodo {periodo_norm}. "
                "No hay importes de IGV que calcular para este periodo. "
                "Este resumen es informativo y no sustituye la declaración fiscal."
            )

        datos = {
                "company_id": company.id,
                "periodo": periodo_norm,
                "fecha_desde": fields.Date.to_string(inicio),
                "fecha_hasta": fields.Date.to_string(fin),
                "calculable": True,
                "caracter_referencial": True,
                "keyfacil_emisor": True,
                "latam_disponible": calc["latam_en_modelo"],
                "ventas": calc["ventas"],
                "compras": calc["compras"],
                "igv_ventas": calc["igv_ventas"],
                "igv_compras": calc["igv_compras"],
                "igv_neto_periodo": calc["igv_neto_periodo"],
                "igv_identificado": calc["igv_identificado"],
                "documentos_sin_igv_identificado": calc["documentos_sin_igv_identificado"],
                "impuestos_totales_ventas": calc["impuestos_totales_ventas"],
                "impuestos_totales_compras": calc["impuestos_totales_compras"],
                "otros_impuestos_ventas": calc["otros_impuestos_ventas"],
                "otros_impuestos_compras": calc["otros_impuestos_compras"],
                "cantidad_documentos": calc["cantidad_documentos"],
                "excluidos": calc["excluidos"],
                "por_tipo": calc["por_tipo"],
            }
        if filas:
            datos["tabla"] = {
                    "columnas": [
                        "Operación", "Tipo de comprobante", "Código", "Cant.", "Base imponible",
                        "IGV", "Otros impuestos", "Impuestos totales", "Total",
                    ],
                    "filas": filas,
                }
        return self._resultado(
            True, estado, titulo, mensaje,
            reglas=["RN-009"],
            avisos=avisos,
            datos=datos,
        )
