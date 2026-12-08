"""Bloque 2: Conciliación bancaria asistida (solo lectura, sin conciliar ni modificar registros)."""
from datetime import timedelta
import re

from odoo import fields, models
from odoo.tools import float_compare, format_date

from odoo.addons.migal_agente.agent.guardrails import normalize

DIAS_PROBABLE = 5
DIAS_POTENCIAL = 30
TOLERANCIA_DIF_MONTO_PCT = 0.02
TOLERANCIA_DIF_MONTO_MIN = 1.0

_STOPWORDS_REF = frozenset({
    "pago", "pagos", "cobro", "cobros", "banco", "bancario", "transferencia",
    "deposito", "factura", "facturas", "nota", "cliente", "proveedor", "prueba",
})

_CLASIFICACION_ETIQUETA = {
    "probable": "Coincidencia probable",
    "potencial": "Coincidencia potencial",
    "sin_candidato": "Sin candidato suficiente",
    "info_insuficiente": "Información insuficiente",
}


def _soles(valor):
    return "S/ {:,.2f}".format(valor or 0.0)


def _limpiar_html(texto):
    return re.sub(r"<[^>]+>", " ", str(texto or "")).strip()


def _tokens_referencia(*textos):
    tokens = set()
    for txt in textos:
        if not txt:
            continue
        norm = normalize(_limpiar_html(txt))
        for tok in re.findall(r"[a-z0-9]{4,}", norm):
            if tok not in _STOPWORDS_REF and any(c.isdigit() for c in tok):
                tokens.add(tok)
    return tokens


def _solo_alfanum(texto):
    return re.sub(r"[^a-z0-9]", "", normalize(texto or ""))


class AgenteContabilidadConciliacion(models.AbstractModel):
    _inherit = "migal.agente.contabilidad"

    def _pagos_pendientes_conciliacion_bancaria(self, company, dias=None, diario=None):
        """Devuelve (pagos_recordset, info_dict) sin usar sudo()."""
        Payment = self.env["account.payment"]
        if not Payment.has_access("read"):
            return Payment.browse(), {"calculable": False, "sin_permiso": True,
                                     "motivo": "Sin permiso de lectura sobre account.payment."}
        if "is_reconciled" not in Payment._fields:
            return Payment.browse(), {"calculable": False, "sin_permiso": False,
                                     "motivo": "No se pudo verificar la conciliación de pagos."}

        dominio = [
            ("company_id", "=", company.id),
            ("state", "not in", ("draft", "canceled", "cancel", "rejected")),
        ]
        if dias:
            desde = self._hoy() - timedelta(days=int(dias))
            dominio.append(("date", ">=", desde))
        if diario:
            diario_txt = diario.strip()
            dominio += ["|", ("journal_id.name", "ilike", diario_txt), ("journal_id.code", "=ilike", diario_txt)]

        pagos = Payment.search(dominio, order="date desc, id desc")
        tiene_matched = "is_matched" in Payment._fields
        tiene_stmt_rel = "reconciled_statement_line_ids" in Payment._fields

        pendientes = pagos.filtered(
            lambda p: (not tiene_stmt_rel or not p.reconciled_statement_line_ids)
            and (not p.is_reconciled or (tiene_matched and not p.is_matched and p.state != "paid"))
        )
        return pendientes, {"calculable": True, "sin_permiso": False, "motivo": False}

    def _extractos_pendientes(self, company, diario=None):
        """Obtiene líneas de extracto bancario sin conciliar de la compañía activa."""
        if "account.bank.statement.line" not in self.env:
            return None, {"calculable": False, "sin_permiso": False,
                          "motivo": "El modelo account.bank.statement.line no está disponible."}
        StLine = self.env["account.bank.statement.line"]
        if not StLine.has_access("read"):
            return StLine.browse(), {"calculable": False, "sin_permiso": True,
                                    "motivo": "Sin permiso de lectura sobre account.bank.statement.line."}
        dominio = [
            ("company_id", "=", company.id),
            ("move_id.state", "!=", "cancel"),
        ]
        if "is_reconciled" in StLine._fields:
            dominio.append(("is_reconciled", "=", False))
        elif "amount_residual" in StLine._fields:
            dominio.append(("amount_residual", "!=", 0))
        if diario:
            diario_txt = diario.strip()
            dominio += ["|", ("journal_id.name", "ilike", diario_txt), ("journal_id.code", "=ilike", diario_txt)]
        return StLine.search(dominio, order="date desc, id desc"), {"calculable": True, "sin_permiso": False, "motivo": False}

    def _referencia_pago(self, pago):
        partes = []
        for campo in ("bank_reference", "cheque_reference", "payment_reference", "memo"):
            if campo in pago._fields and pago[campo]:
                partes.append(str(pago[campo]).strip())
        return " · ".join(dict.fromkeys(p for p in partes if p)) or (pago.name or "")

    def _referencia_extracto(self, linea):
        partes = []
        if linea.payment_ref:
            partes.append(linea.payment_ref.strip())
        if linea.move_id and linea.move_id.ref:
            partes.append(linea.move_id.ref.strip())
        return " · ".join(dict.fromkeys(p for p in partes if p)) or (linea.move_id.name if linea.move_id else "")

    def _evaluar_candidato_extracto(self, pago, linea, company):
        """Evalúa compatibilidad determinista entre un pago y una línea de extracto."""
        if linea.company_id != pago.company_id:
            return None
        moneda_pago = pago.currency_id or company.currency_id
        moneda_ext = linea.currency_id or (linea.journal_id.currency_id or company.currency_id)
        if moneda_pago and moneda_ext and moneda_pago != moneda_ext:
            return None
        if not linea.amount:
            return None
        if pago.payment_type == "inbound" and linea.amount <= 0:
            return None
        if pago.payment_type == "outbound" and linea.amount >= 0:
            return None

        monto_pago = float(pago.amount or 0.0)
        monto_ext = abs(float(linea.amount or 0.0))
        rounding = moneda_pago.rounding or 0.01
        diff_importe = round(abs(monto_ext - monto_pago), 2)
        monto_exacto = float_compare(monto_ext, monto_pago, precision_rounding=rounding) == 0
        tolerancia = max(TOLERANCIA_DIF_MONTO_MIN, round(monto_pago * TOLERANCIA_DIF_MONTO_PCT, 2))
        monto_cercano = (not monto_exacto) and (diff_importe <= tolerancia)

        diff_dias = abs((linea.date - pago.date).days) if (pago.date and linea.date) else None
        mismo_diario = bool(pago.journal_id and linea.journal_id and pago.journal_id == linea.journal_id)

        refs_pago = _tokens_referencia(
            pago.name,
            pago.memo if "memo" in pago._fields else "",
            pago.payment_reference if "payment_reference" in pago._fields else "",
            pago.bank_reference if "bank_reference" in pago._fields else "",
            pago.cheque_reference if "cheque_reference" in pago._fields else "",
        )
        refs_ext = _tokens_referencia(
            linea.payment_ref,
            linea.move_id.ref if linea.move_id else "",
            linea.move_id.narration if linea.move_id and "narration" in linea.move_id._fields else "",
        )
        tokens_comunes = sorted(refs_pago & refs_ext)
        ref_texto_pago = normalize(self._referencia_pago(pago))
        ref_texto_ext = normalize(self._referencia_extracto(linea))
        ref_directa = bool(
            tokens_comunes
            or (len(ref_texto_pago) >= 4 and len(ref_texto_ext) >= 4
                and (ref_texto_pago in ref_texto_ext or ref_texto_ext in ref_texto_pago)
                and ref_texto_pago != normalize(pago.name or ""))
        )

        cta_pago = _solo_alfanum(pago.partner_bank_id.acc_number) if pago.partner_bank_id else ""
        cta_ext = _solo_alfanum(linea.account_number) if "account_number" in linea._fields else ""
        cuenta_match = bool(len(cta_pago) >= 4 and cta_pago == cta_ext)

        partner_pago = pago.partner_id.commercial_partner_id if pago.partner_id else False
        partner_ext = linea.partner_id.commercial_partner_id if linea.partner_id else False
        tercero_conflicto = False
        tercero_match = False
        if partner_pago and partner_ext:
            if partner_pago == partner_ext:
                tercero_match = True
            else:
                tercero_conflicto = True
        elif partner_pago and "partner_name" in linea._fields and linea.partner_name:
            p_norm = normalize(partner_pago.name)
            e_norm = normalize(linea.partner_name)
            if len(p_norm) >= 4 and (p_norm in e_norm or e_norm in p_norm):
                tercero_match = True

        # Filtro de elegibilidad mínimo.
        en_ventana_amplia = diff_dias is None or diff_dias <= DIAS_POTENCIAL
        elegible = (
            (monto_exacto and en_ventana_amplia)
            or (monto_cercano and en_ventana_amplia and (ref_directa or tercero_match or cuenta_match or mismo_diario))
            or (ref_directa and (diff_dias is None or diff_dias <= 60))
        )
        if not elegible:
            return None

        motivos = []
        if monto_exacto:
            motivos.append("Importe exacto")
        else:
            motivos.append("Diferencia de importe (%s)" % _soles(diff_importe))
        if diff_dias is not None:
            motivos.append("Misma fecha" if diff_dias == 0 else "Diferencia de %s día(s)" % diff_dias)
        if ref_directa:
            if tokens_comunes:
                motivos.append("Referencia coincidente (%s)" % ", ".join(tokens_comunes[:2]))
            else:
                motivos.append("Referencia coincidente")
        if tercero_match:
            motivos.append("Tercero coincidente")
        elif tercero_conflicto:
            motivos.append("Tercero distinto en extracto")
        if cuenta_match:
            motivos.append("Cuenta bancaria coincidente")
        if mismo_diario:
            motivos.append("Mismo diario (%s)" % pago.journal_id.name)
        elif pago.journal_id and linea.journal_id:
            motivos.append("Diario distinto (%s)" % linea.journal_id.name)

        puntaje = (
            1 if not monto_exacto else 0,
            diff_importe,
            0 if ref_directa else 1,
            1 if tercero_conflicto else (0 if tercero_match else 0.5),
            0 if cuenta_match else 1,
            0 if mismo_diario else 1,
            diff_dias if diff_dias is not None else 9999,
        )
        senal_extra = ref_directa or tercero_match or cuenta_match or (
            mismo_diario and diff_dias is not None and diff_dias <= 2
        )
        es_probable = (
            monto_exacto
            and not tercero_conflicto
            and diff_dias is not None
            and diff_dias <= DIAS_PROBABLE
            and (mismo_diario or cuenta_match or ref_directa)
            and senal_extra
        )
        return {
            "extracto_id": linea.id,
            "extracto": (linea.move_id.name if linea.move_id else "") or self._referencia_extracto(linea),
            "fecha_extracto": fields.Date.to_string(linea.date) if linea.date else None,
            "importe_extracto": round(linea.amount, 2),
            "referencia_extracto": self._referencia_extracto(linea),
            "diferencia_importe": diff_importe,
            "diferencia_dias": diff_dias,
            "motivos": motivos,
            "es_probable": es_probable,
            "ref_directa": ref_directa,
            "tercero_match": tercero_match,
            "cuenta_match": cuenta_match,
            "mismo_diario": mismo_diario,
            "_puntaje": puntaje,
        }

    def _evaluar_conciliacion_pago(self, pago, extractos, company):
        """Genera la propuesta de conciliación asistida para un pago sin modificar registros."""
        ref_pago = self._referencia_pago(pago)
        base = {
            "pago_id": pago.id,
            "pago": pago.name or ("Pago #%s" % pago.id),
            "company_id": pago.company_id.id,
            "moneda": (pago.currency_id or company.currency_id).name or "",
            "fecha_pago": fields.Date.to_string(pago.date) if pago.date else None,
            "importe_pago": round(float(pago.amount or 0.0), 2),
            "payment_type": pago.payment_type,
            "tercero": pago.partner_id.display_name if pago.partner_id else "Sin tercero",
            "referencia_pago": ref_pago,
            "diario": pago.journal_id.name if pago.journal_id else "",
            "estado_propuesta": "Propuesta pendiente de revisión (FCO)",
        }

        if not pago.date or not pago.amount or float(pago.amount) <= 0 or not (pago.currency_id or company.currency_id):
            return dict(
                base,
                extracto=None,
                extracto_id=None,
                fecha_extracto=None,
                importe_extracto=None,
                referencia_extracto=None,
                diferencia_importe=None,
                diferencia_dias=None,
                motivos=["Faltan datos mínimos del pago (fecha, importe positivo o moneda)."],
                clasificacion="info_insuficiente",
                clasificacion_etiqueta=_CLASIFICACION_ETIQUETA["info_insuficiente"],
                candidatos=[],
            )

        evaluados = []
        for linea in extractos:
            cand = self._evaluar_candidato_extracto(pago, linea, company)
            if cand:
                evaluados.append(cand)
        evaluados.sort(key=lambda c: c["_puntaje"])

        if not evaluados:
            motivo = (
                "No hay movimientos bancarios disponibles para comparar."
                if not extractos
                else "No se encontró un movimiento bancario compatible por importe, fecha o referencia."
            )
            return dict(
                base,
                extracto=None,
                extracto_id=None,
                fecha_extracto=None,
                importe_extracto=None,
                referencia_extracto=None,
                diferencia_importe=None,
                diferencia_dias=None,
                motivos=[motivo],
                clasificacion="sin_candidato",
                clasificacion_etiqueta=_CLASIFICACION_ETIQUETA["sin_candidato"],
                candidatos=[],
            )

        mejor = evaluados[0]
        probables = [c for c in evaluados if c["es_probable"]]
        empate_top = len(evaluados) > 1 and evaluados[0]["_puntaje"] == evaluados[1]["_puntaje"]
        if mejor["es_probable"] and not empate_top and len(probables) == 1:
            clasif = "probable"
        else:
            clasif = "potencial"
            if len(evaluados) > 1 and (empate_top or len(probables) > 1):
                mejor["motivos"].append("Hay %s candidatos compatibles; se requiere confirmación." % len(evaluados))

        candidatos_limpios = [
            {k: v for k, v in c.items() if k != "_puntaje"}
            for c in evaluados[:5]
        ]
        mejor_limpio = candidatos_limpios[0]
        return dict(
            base,
            extracto=mejor_limpio["extracto"],
            extracto_id=mejor_limpio["extracto_id"],
            fecha_extracto=mejor_limpio["fecha_extracto"],
            importe_extracto=mejor_limpio["importe_extracto"],
            referencia_extracto=mejor_limpio["referencia_extracto"],
            diferencia_importe=mejor_limpio["diferencia_importe"],
            diferencia_dias=mejor_limpio["diferencia_dias"],
            motivos=mejor_limpio["motivos"],
            clasificacion=clasif,
            clasificacion_etiqueta=_CLASIFICACION_ETIQUETA[clasif],
            candidatos=candidatos_limpios,
        )

    def conciliacion_bancaria_asistida(self, dias=None, diario=None):
        """Propone coincidencias entre pagos sin conciliar y líneas de extractos bancarios (solo lectura)."""
        titulo = "Conciliación bancaria asistida"
        if dias not in (None, False, ""):
            if isinstance(dias, bool) or not isinstance(dias, (int, float)) or int(dias) != dias:
                return self._resultado(False, "error", titulo, "Los días deben ser un número entero.")
            if not 1 <= int(dias) <= 730:
                return self._resultado(False, "error", titulo, "Los días deben estar entre 1 y 730.")
            dias = int(dias)
        if diario not in (None, False, ""):
            if not isinstance(diario, str):
                return self._resultado(False, "error", titulo, "El diario debe ser texto.")
            diario = diario.strip()
            if len(diario) > 120:
                return self._resultado(False, "error", titulo, "El nombre del diario es demasiado largo.")
        company = self.env.company
        pagos, info_pagos = self._pagos_pendientes_conciliacion_bancaria(company, dias=dias, diario=diario)
        if not info_pagos["calculable"]:
            estado = "sin_permiso" if info_pagos.get("sin_permiso") else "alerta"
            return self._resultado(
                not info_pagos.get("sin_permiso"), estado, titulo, info_pagos["motivo"],
                reglas=["RN-014"],
                controles=[self._control("Pagos sin conciliar", False, info_pagos["motivo"])],
                datos={"company_id": company.id, "calculable": False, "propuestas": []},
            )

        extractos, info_ext = self._extractos_pendientes(company, diario=diario)
        if not info_ext["calculable"]:
            estado = "sin_permiso" if info_ext.get("sin_permiso") else "alerta"
            return self._resultado(
                not info_ext.get("sin_permiso"), estado, titulo, info_ext["motivo"],
                reglas=["RN-014"],
                controles=[self._control("Extractos bancarios", False, info_ext["motivo"])],
                datos={"company_id": company.id, "calculable": False, "propuestas": []},
            )

        propuestas = [self._evaluar_conciliacion_pago(p, extractos, company) for p in pagos]
        resumen = {
            "total_pagos_pendientes": len(propuestas),
            "total_extractos_pendientes": len(extractos),
            "probable": sum(1 for p in propuestas if p["clasificacion"] == "probable"),
            "potencial": sum(1 for p in propuestas if p["clasificacion"] == "potencial"),
            "sin_candidato": sum(1 for p in propuestas if p["clasificacion"] == "sin_candidato"),
            "info_insuficiente": sum(1 for p in propuestas if p["clasificacion"] == "info_insuficiente"),
        }
        filas = [
            [
                p["pago"],
                format_date(self.env, fields.Date.to_date(p["fecha_pago"])) if p["fecha_pago"] else "-",
                _soles(p["importe_pago"]),
                p["tercero"],
                p["extracto"] or "Sin candidato",
                _soles(p["diferencia_importe"]) if p["diferencia_importe"] is not None else "-",
                str(p["diferencia_dias"]) if p["diferencia_dias"] is not None else "-",
                p["clasificacion_etiqueta"],
                "; ".join(p["motivos"]),
            ]
            for p in propuestas
        ]
        if not propuestas:
            estado = "ok"
            mensaje = "No hay pagos pendientes de conciliación en la compañía activa."
        else:
            estado = "alerta"
            mensaje = (
                f"Se revisaron {len(propuestas)} pago(s) pendiente(s): "
                f"{resumen['probable']} con coincidencia probable, {resumen['potencial']} con coincidencia potencial, "
                f"{resumen['sin_candidato']} sin candidato y {resumen['info_insuficiente']} con información insuficiente."
            )

        avisos = []
        datos = {
                "company_id": company.id,
                "calculable": True,
                "resumen": resumen,
                "propuestas": propuestas,
            }
        if filas:
            datos["tabla"] = {
                    "columnas": [
                        "Pago", "Fecha", "Importe", "Tercero", "Extracto candidato",
                        "Diferencia importe", "Diferencia días", "Clasificación", "Motivos",
                    ],
                    "filas": filas,
                }
        return self._resultado(
            True, estado, titulo, mensaje,
            reglas=["RN-014"],
            avisos=avisos,
            datos=datos,
        )
