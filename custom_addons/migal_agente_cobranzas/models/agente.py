"""Agente de cuentas por cobrar. Responsable: Gabriel Martínez.

Ficha y tareas: producto/agentes/cobranzas.md
"""
import logging
import re
from datetime import timedelta

from markupsafe import Markup

from odoo import fields, models
from odoo.exceptions import AccessError
from odoo.tools import format_date

_logger = logging.getLogger(__name__)

SIN_ENTRADA = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
DIAS = {"type": "integer", "description": "Días de la ventana de análisis.", "minimum": 1, "maximum": 730}
NOMBRE = {"type": "string", "minLength": 2, "maxLength": 120, "description": "Nombre, RUC/DNI o referencia."}
LIMITE = {
    "type": "integer",
    "description": "Cantidad máxima de cuentas vencidas a mostrar (por defecto 20).",
    "minimum": 1,
    "maximum": 100,
}
DIAS_MINIMOS = {
    "type": "integer",
    "description": "Antigüedad mínima de vencimiento en días para incluir una cuenta (por defecto 1).",
    "minimum": 1,
    "maximum": 730,
}
E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
CLIENTE_UNICO = {
    "type": "string",
    "minLength": 1,
    "maxLength": 120,
    "description": "Nombre, RUC/DNI, referencia o ID numérico de un único cliente.",
}
TONO_RECORDATORIO = {
    "type": "string",
    "enum": ["cordial", "formal", "firme"],
    "pattern": r"^(cordial|formal|firme)$",
    "description": "Tono del mensaje: cordial (por defecto), formal o firme.",
}


def _soles(valor):
    return "S/ {:,.2f}".format(valor or 0.0)


def _normalizar_telefono(raw):
    """Limpia separadores comunes de un número telefónico y convierte el prefijo 00 en +."""
    if not raw:
        return ""
    tel = re.sub(r"[\s\-\.\(\)]", "", raw)
    if tel.startswith("00"):
        tel = "+" + tel[2:]
    return tel


class AgenteCobranzas(models.AbstractModel):
    _name = "migal.agente.cobranzas"
    _inherit = "migal.agente.especialista"
    _description = "Agente MIGAL · Cuentas por cobrar"
    _agente_codigo = "cobranzas"
    _agente_nombre = "Cuentas por cobrar"

    def _herramientas(self):
        return {
            "consultar_situacion_credito": {
                "description": "Deuda total y vencida de un cliente frente a su límite de crédito. No otorga ni modifica "
                               "crédito (RN-004).",
                "input_schema": {"type": "object", "properties": {"cliente": NOMBRE}, "required": ["cliente"],
                                 "additionalProperties": False},
                "roles": ["VEN", "FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-004"],
                "metodo": "consultar_situacion_credito",
            },
            "resumen_cartera": {
                "description": "Total por cobrar y vencido por tramos de antigüedad.",
                "input_schema": SIN_ENTRADA,
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-010", "RN-014"],
                "metodo": "resumen_cartera",
            },
            "lista_priorizada_cobranza": {
                "description": (
                    "Genera la lista priorizada de cobranza del día con las cuentas por cobrar vencidas "
                    "ordenadas de mayor a menor prioridad según la fórmula monto vencido × días vencidos. "
                    "Permite limitar la cantidad de resultados y filtrar por antigüedad mínima en días. "
                    "Solo lectura: no registra pagos, no modifica crédito ni envía mensajes masivos "
                    "(RN-010, RN-014, RN-022)."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "limite": LIMITE,
                        "dias_minimos": DIAS_MINIMOS,
                    },
                    "required": [],
                    "additionalProperties": False,
                },
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-010", "RN-014"],
                "metodo": "lista_priorizada_cobranza",
            },
            "borrador_recordatorio_pago": {
                "description": (
                    "Redacta un borrador individual de recordatorio de pago por WhatsApp para un único cliente "
                    "a partir de sus facturas vencidas o por vencer. Nunca envía mensajes automáticamente ni "
                    "permite envíos masivos: requiere revisión y envío manual por FCO o GER "
                    "(RN-010, RN-014, RN-022)."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "cliente": CLIENTE_UNICO,
                        "tono": TONO_RECORDATORIO,
                        "incluir_detalle": {
                            "type": "boolean",
                            "description": "Incluye un detalle breve de los comprobantes pendientes (por defecto true).",
                        },
                        "incluir_por_vencer": {
                            "type": "boolean",
                            "description": "Incluye también facturas próximas a vencer cuando corresponda (por defecto true).",
                        },
                    },
                    "required": ["cliente"],
                    "additionalProperties": False,
                },
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora; borrador para revisión humana).",
                "reglas": ["RN-010", "RN-014", "RN-022"],
                "metodo": "borrador_recordatorio_pago",
            },
        }

    def _eventos_escuchados(self):
        return {"EV-018": "_al_confirmarse_venta", "EV-058": "_al_detectarse_inconsistencia"}

    def _reconocer(self, texto):
        m = re.search(r"\b(?:situacion de credito|limite de credito|credito)\s+(?:de|del)\s+(?:cliente\s+)?(.+)$", texto)
        if m:
            return "consultar_situacion_credito", {"cliente": m.group(1).strip(" ?.!")}
        m = re.search(
            r"\b(?:(?:borrador|mensaje)\s+de\s+)?recordatorio\s+de\s+(?:pago|cobranza|cobro)"
            r"(?:\s+(?:por|de|para)\s+whatsapp)?"
            r"\s+(?:para|a|al|de|del)\s+(?:(?:el|la)\s+)?(?:cliente\s+)?(.+)$",
            texto,
        )
        if m:
            resto = m.group(1).strip(" ?.!")
            args = {}
            m_tono = re.search(r"\b(?:en\s+)?tono\s+(cordial|formal|firme)\b", resto)
            if m_tono:
                args["tono"] = m_tono.group(1)
                resto = re.sub(r"\s*\b(?:en\s+)?tono\s+(?:cordial|formal|firme)\b", "", resto)
            if re.search(r"\bsin\s+detalle(?:\s+de\s+facturas?)?\b", resto):
                args["incluir_detalle"] = False
                resto = re.sub(r"\s*\bsin\s+detalle(?:\s+de\s+facturas?)?\b", "", resto)
            resto = re.sub(r"\s*\b(?:por|via|en)\s+whatsapp\b", "", resto)
            resto = re.sub(r"\s+", " ", resto).strip(" ,;?.!")
            if resto:
                args["cliente"] = resto
            return "borrador_recordatorio_pago", args
        if re.search(
            r"\b("
            r"lista\s+(?:priorizada\s+)?de\s+cobranzas?"
            r"|cobranzas?\s+priorizadas?"
            r"|prioriz\w*\s+(?:la\s+)?cobranzas?"
            r"|prioridad\s+de\s+cobranzas?"
            r"|cobranzas?\s+del\s+dia"
            r"|a\s+quien\s+cobrar(?:\s+hoy)?"
            r"|cuentas?\s+vencidas?\s+priorizadas?"
            r")\b",
            texto,
        ):
            args = {}
            m_lim = re.search(r"\b(?:top|limite|primer[oa]s?)\s+(\d{1,3})\b", texto)
            if m_lim:
                args["limite"] = int(m_lim.group(1))
            m_dias = re.search(r"\b(?:mas de|desde|minimo|mayor(?:es)? a)\s+(\d{1,3})\s+dias\b", texto)
            if m_dias:
                args["dias_minimos"] = int(m_dias.group(1))
            return "lista_priorizada_cobranza", args
        if re.search(r"\b(cartera|resumen de cobranzas?|cuanto nos deben)\b", texto):
            return "resumen_cartera", {}
        return None

    def _acciones_widget(self, record):
        if record._name == "res.partner" and record.customer_rank:
            return [{"id": "consultar_situacion_credito", "label": "Situación de crédito", "icon": "fa-credit-card",
                     "descripcion": "Deuda vencida frente al límite de crédito"}]
        return []

    def _argumentos_widget(self, accion, record, params):
        if accion == "consultar_situacion_credito":
            cliente = record.commercial_partner_id
            return {"cliente": cliente.vat or cliente.name}
        return None

    def _por_cobrar(self, partner=None):
        dominio = [("account_id.account_type", "=", "asset_receivable"), ("parent_state", "=", "posted"),
                   ("reconciled", "=", False), ("company_id", "=", self.env.company.id)]
        if partner:
            dominio.append(("partner_id", "child_of", partner.id))
        return self.env["account.move.line"].search(dominio).filtered(lambda l: l.amount_residual)

    def consultar_situacion_credito(self, cliente):
        partners = self.env["migal.agente.tool.estado.cuenta"]._buscar_cliente(cliente)
        if not partners:
            return self._resultado(False, "error", "Situación de crédito",
                                   "No encontré un cliente que coincida con «%s»." % cliente)
        if len(partners) > 1:
            return self._resultado(False, "ambiguo", "Situación de crédito",
                                   "Hay varios clientes que coinciden con «%s»." % cliente,
                                   datos={"cliente": cliente, "candidatos": partners[:8].mapped("display_name"),
                                          "candidatos_ids": partners[:8].ids})
        partner, hoy = partners, self._hoy()
        lineas = self._por_cobrar(partner)
        total = sum(lineas.mapped("amount_residual"))
        vencidas = lineas.filtered(lambda l: l.date_maturity and l.date_maturity < hoy)
        vencido = sum(vencidas.mapped("amount_residual"))
        dias = max([(hoy - l.date_maturity).days for l in vencidas], default=0)
        limite = partner.credit_limit if "credit_limit" in partner._fields else 0.0
        excede = bool(limite) and total > limite
        excluir = bool(vencido > 0 and dias > 30)
        partes = ["Debe %s" % _soles(total)]
        if vencido:
            partes.append("%s vencido (hasta %s días)" % (_soles(vencido), dias))
        if limite:
            partes.append("límite %s%s" % (_soles(limite), ", EXCEDIDO" if excede else ""))
        return self._resultado(
            True, "alerta" if (excede or dias > 30) else "ok", "Situación de crédito · %s" % partner.display_name,
            "; ".join(partes) + ".", res=partner, reglas=["RN-004"],
            avisos=["Cualquier crédito adicional lo decide Gerencia (RN-004)."] if (excede or vencido) else [],
            datos={"cliente": partner.display_name, "deuda_total": round(total, 2), "deuda_vencida": round(vencido, 2),
                   "dias_max_vencido": dias, "limite_credito": limite, "excede_limite": excede, "excluir": excluir})

    def resumen_cartera(self):
        hoy = self._hoy()
        tramos = {"por_vencer": 0.0, "0-30": 0.0, "31-60": 0.0, "61-90": 0.0, "+90": 0.0}
        for linea in self._por_cobrar():
            dias = (hoy - linea.date_maturity).days if linea.date_maturity else 0
            clave = ("por_vencer" if dias <= 0 else "0-30" if dias <= 30 else "31-60" if dias <= 60
                     else "61-90" if dias <= 90 else "+90")
            tramos[clave] += linea.amount_residual
        por_cobrar = sum(tramos.values())
        vencido = por_cobrar - tramos["por_vencer"]
        return self._resultado(True, "ok", "Cartera por cobrar", "Por cobrar %s, vencido %s." % (
            _soles(por_cobrar), _soles(vencido)), reglas=["RN-010", "RN-014"], datos={
            "por_cobrar": round(por_cobrar, 2), "vencido": round(vencido, 2),
            "tramos": {k: round(v, 2) for k, v in tramos.items()},
            "tabla": {"columnas": ["Tramo", "Monto"], "filas": [[k.replace("_", " "), _soles(v)] for k, v in tramos.items()]}})

    def lista_priorizada_cobranza(self, limite=20, dias_minimos=1):
        """Calcula y ordena las cuentas por cobrar vencidas para la gestión diaria de cobranza.

        La prioridad se calcula de forma determinista con la fórmula ``monto_vencido * dias_vencidos``
        (en orden descendente). Solo considera apuntes contables publicados de cuentas por cobrar con
        saldo residual positivo (``amount_residual > 0``) y vencimiento estricto igual o superior a
        ``dias_minimos``, excluyendo cuentas por vencer y saldos acreedores (notas de crédito o abonos
        pendientes de conciliación).

        Herramienta de solo lectura (RN-010, RN-014, RN-022): no registra pagos, no modifica límites
        de crédito ni envía comunicaciones masivas.

        :param int limite: cantidad máxima de cuentas a listar en ``cuentas`` y ``tabla`` (1..100).
        :param int dias_minimos: antigüedad mínima en días de vencimiento para filtrar cuentas (1..730).
        :return: diccionario estándar ``_resultado`` con ``cuentas``, ``resumen`` y ``tabla``.
        """
        hoy = self._hoy()
        cuentas = []
        for linea in self._por_cobrar():
            if linea.amount_residual <= 0:
                continue
            vencimiento = linea.date_maturity or linea.move_id.invoice_date_due
            if not vencimiento:
                continue
            dias_vencidos = (hoy - vencimiento).days
            if dias_vencidos < dias_minimos:
                continue
            monto_vencido = round(linea.amount_residual, 2)
            puntaje = round(linea.amount_residual * dias_vencidos, 2)
            partner = linea.partner_id.commercial_partner_id or linea.partner_id
            cuentas.append({
                "documento": linea.move_id.name or linea.name or "-",
                "cliente": partner.display_name or "Sin cliente",
                "cliente_id": partner.id,
                "vencimiento_date": vencimiento,
                "fecha_vencimiento": fields.Date.to_string(vencimiento),
                "monto_vencido": monto_vencido,
                "dias_vencidos": dias_vencidos,
                "puntaje_prioridad": puntaje,
            })

        cuentas.sort(
            key=lambda c: (
                -c["puntaje_prioridad"],
                -c["dias_vencidos"],
                -c["monto_vencido"],
                c["cliente"],
                c["documento"],
            )
        )

        total_cuentas = len(cuentas)
        total_clientes = len({c["cliente_id"] for c in cuentas if c["cliente_id"]})
        total_vencido = round(sum(c["monto_vencido"] for c in cuentas), 2)
        puntaje_total = round(sum(c["puntaje_prioridad"] for c in cuentas), 2)

        mostradas = cuentas[:limite]
        monto_mostrado = round(sum(c["monto_vencido"] for c in mostradas), 2)

        detalle = []
        filas = []
        for idx, c in enumerate(mostradas, 1):
            detalle.append({
                "prioridad": idx,
                "documento": c["documento"],
                "cliente": c["cliente"],
                "fecha_vencimiento": c["fecha_vencimiento"],
                "monto_vencido": c["monto_vencido"],
                "dias_vencidos": c["dias_vencidos"],
                "puntaje_prioridad": c["puntaje_prioridad"],
            })
            filas.append([
                idx,
                c["cliente"],
                c["documento"],
                format_date(self.env, c["vencimiento_date"]),
                _soles(c["monto_vencido"]),
                c["dias_vencidos"],
                "{:,.2f}".format(c["puntaje_prioridad"]),
            ])

        if cuentas:
            filtro_txt = (" con al menos %s días de atraso" % dias_minimos) if dias_minimos > 1 else ""
            mensaje = "%s cuenta(s) vencida(s)%s de %s cliente(s) por %s (puntaje total %s)." % (
                total_cuentas, filtro_txt, total_clientes, _soles(total_vencido), "{:,.2f}".format(puntaje_total))
            if total_cuentas > len(mostradas):
                mensaje += " Se muestran las %s de mayor prioridad." % len(mostradas)
            estado = "alerta"
            avisos = [
                "Lista informativa ordenada por monto vencido × días vencidos. "
                "El registro de pagos lo ejecuta FCO (RN-014) y cualquier envío masivo requiere "
                "aprobación de Gerencia (RN-022).",
            ]
        else:
            estado = "ok"
            mensaje = (
                ("No hay cuentas por cobrar vencidas con al menos %s días de atraso al %s."
                 % (dias_minimos, format_date(self.env, hoy)))
                if dias_minimos > 1
                else ("No hay cuentas por cobrar vencidas al %s." % format_date(self.env, hoy))
            )
            avisos = []

        return self._resultado(
            True,
            estado,
            "Lista priorizada de cobranza del día",
            mensaje,
            reglas=["RN-010", "RN-014"],
            avisos=avisos,
            datos={
                "fecha_corte": fields.Date.to_string(hoy),
                "criterio_prioridad": "monto_vencido * dias_vencidos",
                "limite": limite,
                "dias_minimos": dias_minimos,
                "cuentas": detalle,
                "resumen": {
                    "total_cuentas": total_cuentas,
                    "cuentas_mostradas": len(detalle),
                    "total_clientes": total_clientes,
                    "total_vencido": total_vencido,
                    "monto_mostrado": monto_mostrado,
                    "puntaje_total": puntaje_total,
                },
                "tabla": {
                    "columnas": ["#", "Cliente", "Documento", "Vencimiento", "Monto vencido", "Días vencidos", "Puntaje"],
                    "filas": filas,
                },
            },
        )

    def _buscar_cliente_por_ref(self, cliente):
        """Resuelve un único cliente por ID numérico o delega la búsqueda por nombre/RUC/DNI."""
        texto = (cliente or "").strip()
        if texto.isdigit():
            cid = int(texto)
            if 0 < cid <= 2147483647:
                partner = self.env["res.partner"].search([("id", "=", cid)], limit=1)
                if partner:
                    return partner.commercial_partner_id
        return self.env["migal.agente.tool.estado.cuenta"]._buscar_cliente(texto)

    def _redactar_recordatorio_whatsapp(self, partner, hoy, vencidas, por_vencer, monto_vencido,
                                         monto_por_vencer, tono, incluir_detalle):
        """Compone el texto del recordatorio individual para copiar y pegar en WhatsApp."""
        company = self.env.company
        empresa = company.name or "Ferre & Inversiones MIGAL"
        saludo = "Estimado/a %s," % partner.name if tono != "cordial" else "Hola %s," % partner.name
        lineas = ["%s le saluda %s de *%s*." % (saludo, self.env.user.name, empresa)]

        if vencidas:
            if tono == "formal":
                lineas.append(
                    "Por medio de la presente le recordamos que a la fecha (%s) mantiene saldo vencido "
                    "pendiente de cancelación." % format_date(self.env, hoy)
                )
            elif tono == "firme":
                lineas.append(
                    "Le informamos que al %s presenta comprobantes con plazo vencido que requieren "
                    "regularización a la brevedad." % format_date(self.env, hoy)
                )
            else:
                lineas.append(
                    "Le escribimos cordialmente para recordarle que al %s mantiene comprobantes "
                    "vencidos pendientes de pago." % format_date(self.env, hoy)
                )
        else:
            lineas.append(
                "Le compartimos un recordatorio preventivo de sus comprobantes próximos a vencer "
                "al %s." % format_date(self.env, hoy)
            )

        resumen_montos = []
        if vencidas:
            resumen_montos.append("*Monto vencido:* %s" % _soles(monto_vencido))
        if por_vencer:
            resumen_montos.append("*Monto por vencer:* %s" % _soles(monto_por_vencer))
        if vencidas and por_vencer:
            resumen_montos.append("*Total pendiente:* %s" % _soles(monto_vencido + monto_por_vencer))
        if resumen_montos:
            lineas.append("")
            lineas.extend(resumen_montos)

        if incluir_detalle:
            items = vencidas + por_vencer
            lineas.append("")
            lineas.append("*Detalle de comprobantes:*")
            for item in items[:10]:
                fecha_txt = format_date(self.env, item["vencimiento_date"]) if item["vencimiento_date"] else "Sin fecha"
                if item["estado"] == "vencida":
                    lineas.append(
                        "- %s · Venció %s (%s día(s) de atraso): %s"
                        % (item["documento"], fecha_txt, item["dias_vencidos"], _soles(item["monto"]))
                    )
                else:
                    lineas.append(
                        "- %s · Vence %s: %s" % (item["documento"], fecha_txt, _soles(item["monto"]))
                    )
            if len(items) > 10:
                lineas.append("... y %s comprobante(s) adicional(es)." % (len(items) - 10))

        metodos, titular = self.env["migal.agente.tool.estado.cuenta"]._metodos_pago()
        if metodos:
            lineas.append("")
            titulo_pago = "*Medios de pago (%s):*" % titular if titular else "*Medios de pago disponibles:*"
            lineas.append(titulo_pago)
            for m in metodos:
                lineas.append("- %s: %s" % (m["metodo"], " | ".join(m["lineas"])))

        contacto = [c for c in (company.phone, company.email) if c]
        lineas.append("")
        if contacto:
            lineas.append("Para confirmar su abono o coordinar su pago, contáctenos al %s." % " / ".join(contacto))
        else:
            lineas.append("Por favor compártanos su constancia por este medio una vez realizado el abono.")
        lineas.append("Si ya efectuó el pago, por favor omitir este mensaje. Muchas gracias.")
        return "\n".join(lineas)

    def borrador_recordatorio_pago(self, cliente, tono="cordial", incluir_detalle=True, incluir_por_vencer=True):
        """Redacta un borrador individual de recordatorio de pago por WhatsApp para un único cliente.

        Política estricta (RN-010, RN-014, RN-022): esta herramienta es de solo lectura y NUNCA
        envía mensajes automáticamente ni permite envíos masivos. El borrador generado requiere
        revisión y envío manual por parte de FCO o GER (``requiere_revision_humana=True``,
        ``envio_automatico=False``).

        :param str cliente: nombre, RUC/DNI, referencia o ID numérico de un único cliente.
        :param str tono: tono del mensaje (``cordial``, ``formal`` o ``firme``).
        :param bool incluir_detalle: incluye detalle breve de comprobantes en el mensaje.
        :param bool incluir_por_vencer: incluye facturas por vencer si existen o como preventivo.
        :return: diccionario estándar ``_resultado`` con el borrador listo para copiar/pegar.
        """
        cliente_norm = (cliente or "").strip().lower()
        if cliente_norm in {"todos", "todos los clientes", "masivo", "masivos", "clientes", "*"} or "masiv" in cliente_norm:
            return self._resultado(
                False,
                "bloqueado",
                "Envío masivo no permitido",
                "El borrador de recordatorio solo puede prepararse para un único cliente; los envíos "
                "masivos requieren aprobación de Gerencia (RN-022).",
                reglas=["RN-022"],
                escalar_a=["GER"],
                datos={"requiere_revision_humana": True, "envio_automatico": False},
            )

        partners = self._buscar_cliente_por_ref(cliente)
        if not partners:
            return self._resultado(
                False,
                "error",
                "Borrador de recordatorio de pago",
                "No encontré un cliente que coincida con «%s»." % cliente,
                reglas=["RN-010", "RN-022"],
                datos={
                    "cliente_buscado": cliente,
                    "requiere_revision_humana": True,
                    "envio_automatico": False,
                },
            )
        if len(partners) > 1:
            return self._resultado(
                False,
                "ambiguo",
                "Borrador de recordatorio de pago",
                "Hay varios clientes que coinciden con «%s». Indique un único cliente por nombre "
                "completo, RUC/DNI o ID." % cliente,
                reglas=["RN-022"],
                datos={
                    "cliente": cliente,
                    "candidatos": partners[:8].mapped("display_name"),
                    "candidatos_ids": partners[:8].ids,
                    "requiere_revision_humana": True,
                    "envio_automatico": False,
                },
            )

        partner = partners
        hoy = self._hoy()
        vencidas = []
        por_vencer = []
        for linea in self._por_cobrar(partner):
            if linea.amount_residual <= 0:
                continue
            vencimiento = linea.date_maturity or linea.move_id.invoice_date_due
            monto = round(linea.amount_residual, 2)
            documento = linea.move_id.name or linea.name or "-"
            dias = (hoy - vencimiento).days if vencimiento else 0
            if vencimiento and vencimiento < hoy:
                vencidas.append({
                    "documento": documento,
                    "vencimiento_date": vencimiento,
                    "fecha_vencimiento": fields.Date.to_string(vencimiento),
                    "estado": "vencida",
                    "dias_vencidos": dias,
                    "monto": monto,
                })
            else:
                por_vencer.append({
                    "documento": documento,
                    "vencimiento_date": vencimiento,
                    "fecha_vencimiento": fields.Date.to_string(vencimiento) if vencimiento else "",
                    "estado": "por_vencer",
                    "dias_vencidos": 0,
                    "monto": monto,
                })

        vencidas.sort(key=lambda c: (-(c["monto"] * c["dias_vencidos"]), -c["dias_vencidos"], c["documento"]))
        por_vencer.sort(key=lambda c: (c["fecha_vencimiento"] or "9999-12-31", c["documento"]))

        monto_vencido = round(sum(c["monto"] for c in vencidas), 2)
        por_vencer_incluidas = por_vencer if incluir_por_vencer else []
        monto_por_vencer = round(sum(c["monto"] for c in por_vencer_incluidas), 2)
        monto_total = round(monto_vencido + monto_por_vencer, 2)

        if not vencidas and not por_vencer_incluidas:
            sin_deuda_msg = (
                "%s no registra deuda vencida al %s (tiene %s por vencer no incluido en este filtro)."
                % (partner.display_name, format_date(self.env, hoy), _soles(sum(c["monto"] for c in por_vencer)))
                if por_vencer
                else "%s no registra facturas vencidas ni saldo por cobrar al %s."
                % (partner.display_name, format_date(self.env, hoy))
            )
            return self._resultado(
                True,
                "ok",
                "Borrador de recordatorio · %s" % partner.display_name,
                sin_deuda_msg,
                res=partner,
                reglas=["RN-010", "RN-014", "RN-022"],
                datos={
                    "cliente": partner.display_name,
                    "cliente_id": partner.id,
                    "tiene_deuda": False,
                    "fecha_corte": fields.Date.to_string(hoy),
                    "monto_vencido": 0.0,
                    "monto_por_vencer": 0.0,
                    "monto_total": 0.0,
                    "comprobantes": [],
                    "borrador": "",
                    "requiere_revision_humana": True,
                    "envio_automatico": False,
                },
            )

        tipo_recordatorio = (
            "mixto" if (vencidas and por_vencer_incluidas)
            else ("vencido" if vencidas else "preventivo")
        )
        borrador = self._redactar_recordatorio_whatsapp(
            partner, hoy, vencidas, por_vencer_incluidas, monto_vencido, monto_por_vencer, tono, incluir_detalle,
        )
        telefono = _normalizar_telefono(partner.phone)
        tel_ok = bool(E164_RE.match(telefono))

        controles = [
            self._control(
                "Revisión humana obligatoria",
                True,
                "Borrador individual para un único cliente; no se envió ningún mensaje automáticamente (RN-022).",
            ),
            self._control(
                "Teléfono del cliente",
                tel_ok,
                ("Número %s." % telefono) if tel_ok else (
                    "Sin teléfono en formato internacional (ej. +51 987 654 321): verifique antes de enviar manualmente."
                ),
            ),
        ]
        avisos = [
            "BORRADOR PARA REVISIÓN HUMANA: el agente no envía mensajes automáticamente ni realiza envíos "
            "masivos (RN-022). Revise el texto y envíelo manualmente por WhatsApp.",
        ]
        if not tel_ok:
            avisos.append("Verifique el número telefónico del cliente antes de copiar y enviar el mensaje.")

        comprobantes = [
            {
                "documento": c["documento"],
                "fecha_vencimiento": c["fecha_vencimiento"],
                "estado": c["estado"],
                "dias_vencidos": c["dias_vencidos"],
                "monto": c["monto"],
            }
            for c in (vencidas + por_vencer_incluidas)
        ]

        resumen_msg = (
            "Borrador preparado para %s: %s vencido (%s comprobante(s))"
            % (partner.display_name, _soles(monto_vencido), len(vencidas))
            if vencidas
            else "Borrador preventivo preparado para %s: %s por vencer (%s comprobante(s))"
            % (partner.display_name, _soles(monto_por_vencer), len(por_vencer_incluidas))
        )
        if vencidas and por_vencer_incluidas:
            resumen_msg += " y %s por vencer" % _soles(monto_por_vencer)
        resumen_msg += ". Requiere revisión humana antes de enviarlo manualmente."

        filas = [
            ["Cliente", partner.display_name],
            ["Teléfono", telefono if tel_ok else (partner.phone or "No registrado")],
            ["Estado", "Requiere revisión humana (sin envío automático)"],
            ["Monto vencido", _soles(monto_vencido)],
        ]
        if por_vencer_incluidas:
            filas.append(["Monto por vencer", _soles(monto_por_vencer)])
        filas.append(["Borrador WhatsApp", Markup("<div style='white-space:pre-line'>%s</div>") % borrador])

        return self._resultado(
            True,
            "alerta" if vencidas else "ok",
            "Borrador de recordatorio · %s" % partner.display_name,
            resumen_msg,
            controles=controles,
            avisos=avisos,
            res=partner,
            reglas=["RN-010", "RN-014", "RN-022"],
            datos={
                "cliente": partner.display_name,
                "cliente_id": partner.id,
                "telefono": telefono if tel_ok else (partner.phone or ""),
                "telefono_valido": tel_ok,
                "tono": tono,
                "tipo_recordatorio": tipo_recordatorio,
                "tiene_deuda": True,
                "fecha_corte": fields.Date.to_string(hoy),
                "monto_vencido": monto_vencido,
                "monto_por_vencer": monto_por_vencer,
                "monto_total": monto_total,
                "comprobantes": comprobantes,
                "borrador": borrador,
                "requiere_revision_humana": True,
                "envio_automatico": False,
                "tabla": {"columnas": ["Campo", "Contenido"], "filas": filas},
            },
        )

    def _al_confirmarse_venta(self, datos):
        """Evalúa el evento EV-018 (Orden de venta confirmada) frente al límite de crédito (RN-004).

        Contrato de entrada (emitido por ``ventas``): ``{"orden": str, "cliente": str, "monto": float,
        "lineas": list}``. Consulta la situación de crédito actual del cliente, suma el monto de la
        nueva venta (``total_proyectado = deuda_actual + monto_venta``) y verifica si supera
        ``limite_credito``.

        Política (RN-004): el agente solo analiza y alerta. Nunca cancela, bloquea ni modifica la
        orden de venta. Si existe exceso, registra una alerta escalada a ``FCO`` y ``GER`` mediante
        la bitácora oficial del orquestador (``migal.agente._registrar``); si está dentro del límite,
        solo deja traza informativa sin emitir falsa alerta.

        :param dict datos: payload del evento ``EV-018``.
        :return: diccionario estándar ``_resultado`` con el detalle de la evaluación crediticia.
        """
        orden = (datos.get("orden") or "").strip()
        cliente = (datos.get("cliente") or "").strip()
        try:
            monto_venta = round(float(datos.get("monto") or 0.0), 2)
        except (TypeError, ValueError):
            monto_venta = 0.0

        if not cliente:
            _logger.warning("Agente cobranzas: EV-018 (%s) recibido sin cliente.", orden or "-")
            return self._resultado(
                False,
                "error",
                "Evaluación de crédito (EV-018)",
                "El evento EV-018 no incluyó cliente para evaluar el límite de crédito.",
                reglas=["RN-004"],
                datos={"evento": "EV-018", "orden": orden, "excede_limite": False},
            )

        try:
            situacion = self.consultar_situacion_credito(cliente)
        except AccessError:
            _logger.warning(
                "Agente cobranzas: EV-018 (%s) omitido por falta de acceso contable del usuario %s.",
                orden or "-",
                self.env.user.login,
            )
            # Quien confirma la venta no lee datos contables: no se eleva el acceso (sin sudo), pero el control de
            # crédito (RN-004) no debe quedar en silencio; se escala a Finanzas y Gerencia para su revisión manual.
            pendiente = self._resultado(
                False,
                "alerta",
                "Crédito pendiente de revisión (EV-018) · %s" % cliente,
                "La orden %s de %s por %s se confirmó sin evaluar el límite de crédito, porque quien la confirmó "
                "no tiene acceso a los datos contables. Finanzas o Gerencia debe revisar el crédito del cliente (RN-004); "
                "la orden no fue modificada ni cancelada." % (orden or "-", cliente, _soles(monto_venta)),
                reglas=["RN-004"],
                escalar_a=["FCO", "GER"],
                datos={"evento": "EV-018", "orden": orden, "cliente": cliente, "monto_venta": monto_venta,
                       "excede_limite": False, "evaluacion_pendiente": True, "roles_notificados": ["FCO", "GER"]},
            )
            agente_core = self.env["migal.agente"]
            agente_core._registrar(
                "[alerta] EV-018 %s · %s (RN-004, revisión pendiente)" % (orden or "-", cliente),
                "evento",
                "reglas",
                [{"tool": "ev018_credito_pendiente", "agente": self._agente_codigo, "evento": "EV-018",
                  "orden": orden, "cliente": cliente}],
                agente_core.render_resultado(pendiente),
                resultado="ok",
                reglas=["RN-004"],
                escalar=["FCO", "GER"],
                agente=self._agente_codigo,
            )
            return pendiente

        if not situacion.get("ok"):
            _logger.warning(
                "Agente cobranzas: EV-018 (%s) no pudo evaluar crédito de «%s»: %s",
                orden or "-",
                cliente,
                situacion.get("mensaje"),
            )
            return self._resultado(
                False,
                situacion.get("estado", "error"),
                "Evaluación de crédito (EV-018)",
                situacion.get("mensaje", "No se pudo consultar la situación de crédito."),
                reglas=["RN-004"],
                datos={"evento": "EV-018", "orden": orden, "cliente": cliente, "excede_limite": False},
            )

        credito = situacion.get("datos") or {}
        nombre_cliente = credito.get("cliente") or cliente
        deuda_actual = round(float(credito.get("deuda_total") or 0.0), 2)
        deuda_vencida = round(float(credito.get("deuda_vencida") or 0.0), 2)
        limite_credito = round(float(credito.get("limite_credito") or 0.0), 2)
        total_proyectado = round(deuda_actual + monto_venta, 2)
        excede = bool(limite_credito > 0 and total_proyectado > limite_credito)
        exceso = round(total_proyectado - limite_credito, 2) if excede else 0.0
        partner = self.env["res.partner"].browse(situacion["res_id"]).exists() if situacion.get("res_id") else self.env["res.partner"]
        if not partner:
            try:
                encontrados = self._buscar_cliente_por_ref(cliente)
                if len(encontrados) == 1:
                    partner = encontrados
            except AccessError:
                _logger.debug("Agente cobranzas: EV-018 sin acceso a res.partner para %s.", cliente)

        if not excede:
            _logger.info(
                "Agente cobranzas: EV-018 (%s) dentro del límite de crédito para %s (proyectado %s / límite %s).",
                orden or "-",
                nombre_cliente,
                _soles(total_proyectado),
                _soles(limite_credito),
            )
            mensaje_ok = (
                "Orden %s de %s por %s dentro del límite de crédito (%s): deuda actual %s, proyectado %s."
                % (orden or "-", nombre_cliente, _soles(monto_venta), _soles(limite_credito),
                   _soles(deuda_actual), _soles(total_proyectado))
                if limite_credito > 0
                else "Orden %s de %s por %s evaluada sin límite de crédito configurado (deuda actual %s)."
                % (orden or "-", nombre_cliente, _soles(monto_venta), _soles(deuda_actual))
            )
            return self._resultado(
                True,
                "ok",
                "Evaluación de crédito (EV-018) · %s" % nombre_cliente,
                mensaje_ok,
                res=partner or None,
                reglas=["RN-004"],
                datos={
                    "evento": "EV-018",
                    "orden": orden,
                    "cliente": nombre_cliente,
                    "cliente_id": partner.id if partner else False,
                    "monto_venta": monto_venta,
                    "deuda_actual": deuda_actual,
                    "deuda_vencida": deuda_vencida,
                    "total_proyectado": total_proyectado,
                    "limite_credito": limite_credito,
                    "exceso": 0.0,
                    "excede_limite": False,
                },
            )

        mensaje_alerta = (
            "La orden %s de %s por %s supera el límite de crédito (%s): deuda actual %s, "
            "total proyectado %s, exceso %s. Requiere revisión de Gerencia (RN-004); la orden no "
            "fue modificada ni cancelada."
            % (
                orden or "-",
                nombre_cliente,
                _soles(monto_venta),
                _soles(limite_credito),
                _soles(deuda_actual),
                _soles(total_proyectado),
                _soles(exceso),
            )
        )
        alerta = self._resultado(
            True,
            "alerta",
            "Alerta de límite de crédito (EV-018) · %s" % nombre_cliente,
            mensaje_alerta,
            res=partner or None,
            reglas=["RN-004"],
            escalar_a=["FCO", "GER"],
            avisos=[
                "Solo alerta informativa: el agente no cancela, bloquea ni modifica la orden de venta. "
                "Cualquier crédito adicional o excepción lo decide Gerencia (RN-004).",
            ],
            datos={
                "evento": "EV-018",
                "orden": orden,
                "cliente": nombre_cliente,
                "cliente_id": partner.id if partner else False,
                "monto_venta": monto_venta,
                "deuda_actual": deuda_actual,
                "deuda_vencida": deuda_vencida,
                "total_proyectado": total_proyectado,
                "limite_credito": limite_credito,
                "exceso": exceso,
                "excede_limite": True,
                "roles_notificados": ["FCO", "GER"],
                "tabla": {
                    "columnas": ["Concepto", "Valor"],
                    "filas": [
                        ["Orden confirmada", orden or "-"],
                        ["Cliente", nombre_cliente],
                        ["Monto de la venta", _soles(monto_venta)],
                        ["Deuda actual", _soles(deuda_actual)],
                        ["Total proyectado", _soles(total_proyectado)],
                        ["Límite de crédito", _soles(limite_credito)],
                        ["Exceso calculado", _soles(exceso)],
                    ],
                },
            },
        )
        agente_core = self.env["migal.agente"]
        html = agente_core.render_resultado(alerta)
        agente_core._registrar(
            "[alerta] EV-018 %s · %s (RN-004)" % (orden or "-", nombre_cliente),
            "evento",
            "reglas",
            [{
                "tool": "ev018_alerta_limite_credito",
                "agente": self._agente_codigo,
                "evento": "EV-018",
                "orden": orden,
                "cliente": nombre_cliente,
                "exceso": exceso,
            }],
            html,
            resultado="ok",
            reglas=["RN-004"],
            escalar=["FCO", "GER"],
            res_model=partner._name if partner else None,
            res_id=partner.id if partner else None,
            agente=self._agente_codigo,
        )
        _logger.warning(
            "Agente cobranzas: EV-018 (%s) excede límite de crédito para %s por %s (RN-004).",
            orden or "-",
            nombre_cliente,
            _soles(exceso),
        )
        return alerta

    def _al_detectarse_inconsistencia(self, datos):
        """Registra la observación contable recibida por el evento EV-058 sin ejecutar ajustes.

        Contrato de entrada (emitido por ``contabilidad`` según ``catalogo.py`` / ``INT-02``):
        ``{"tipo": str, "documento": str, "detalle": str}`` y claves opcionales de contexto como
        ``cliente``, ``monto``, ``referencia``, ``fecha`` y ``origen``.

        Maneja payloads incompletos o con tipos inesperados de forma defensiva para no interrumpir
        la operación contable. Enriquece el cliente y el documento en modo solo lectura cuando es
        posible, y persiste la observación en la bitácora oficial del orquestador
        (``migal.agente._registrar``) escalada a ``FCO`` y ``GER``.

        Regla de oro (RN-010, RN-014, CT-004): solo registra la observación contable para revisión
        humana; nunca genera asientos de ajuste, notas ni pagos automáticos.

        :param dict datos: payload del evento ``EV-058``.
        :return: diccionario estándar ``_resultado`` con los datos de la observación registrada.
        """
        payload = datos if isinstance(datos, dict) else {}

        def _texto(valor):
            return str(valor).strip() if valor not in (None, False) else ""

        tipo_raw = _texto(payload.get("tipo"))
        documento_raw = _texto(payload.get("documento"))
        detalle_raw = _texto(payload.get("detalle"))
        cliente_raw = _texto(payload.get("cliente"))
        referencia = _texto(payload.get("referencia"))
        fecha = _texto(payload.get("fecha")) or fields.Date.to_string(self._hoy())
        origen = _texto(payload.get("origen")) or "contabilidad"

        monto = None
        monto_raw = payload.get("monto")
        if monto_raw not in (None, "", False):
            try:
                monto = round(float(monto_raw), 2)
            except (TypeError, ValueError):
                monto = None

        incompleto = not (tipo_raw and documento_raw and detalle_raw)
        tipo = tipo_raw or "no_especificado"
        documento = documento_raw or "sin_documento"
        detalle = detalle_raw or "Sin detalle registrado."

        move = self.env["account.move"]
        partner = self.env["res.partner"]
        if documento_raw:
            try:
                base_dom = [
                    ("company_id", "=", self.env.company.id),
                    ("move_type", "in", ("out_invoice", "out_refund")),
                ]
                move = self.env["account.move"].search(base_dom + [("name", "=", documento_raw)], limit=1)
                if not move:
                    move = self.env["account.move"].search(base_dom + [("ref", "=", documento_raw)], limit=1)
                if move:
                    partner = move.partner_id.commercial_partner_id
            except AccessError:
                _logger.debug("Agente cobranzas: EV-058 sin acceso a account.move para enriquecer %s.", documento_raw)

        if not partner and cliente_raw:
            try:
                encontrados = self._buscar_cliente_por_ref(cliente_raw)
                if len(encontrados) == 1:
                    partner = encontrados
            except AccessError:
                _logger.debug("Agente cobranzas: EV-058 sin acceso a res.partner para %s.", cliente_raw)

        nombre_cliente = partner.display_name if partner else cliente_raw

        filas = [
            ["Origen", origen],
            ["Fecha", fecha],
            ["Tipo de inconsistencia", tipo],
            ["Documento afectado", documento],
        ]
        if nombre_cliente:
            filas.append(["Cliente", nombre_cliente])
        if monto is not None:
            filas.append(["Monto observado", _soles(monto)])
        if referencia:
            filas.append(["Referencia", referencia])
        filas.append(["Detalle", detalle])

        partes_msg = ["Inconsistencia contable (%s) en %s" % (tipo, documento)]
        if nombre_cliente:
            partes_msg.append("cliente %s" % nombre_cliente)
        if monto is not None:
            partes_msg.append("monto %s" % _soles(monto))
        mensaje = "%s: %s No se ejecutaron ajustes contables ni pagos automáticos (RN-014)." % (
            ", ".join(partes_msg),
            detalle.rstrip(".") + ".",
        )

        avisos = [
            "Observación registrada para revisión manual de FCO/GER. "
            "El agente no ejecuta ajustes contables ni pagos automáticos (RN-014).",
        ]
        if incompleto:
            avisos.append(
                "El evento EV-058 llegó con datos incompletos; verifique el documento de origen antes de regularizar."
            )

        observacion = self._resultado(
            True,
            "alerta",
            "Observación contable (EV-058) · %s" % documento,
            mensaje,
            res=partner or None,
            reglas=["RN-010", "RN-014", "CT-004"],
            escalar_a=["FCO", "GER"],
            avisos=avisos,
            datos={
                "evento": "EV-058",
                "tipo": tipo,
                "documento": documento,
                "detalle": detalle,
                "cliente": nombre_cliente,
                "cliente_id": partner.id if partner else False,
                "documento_id": move.id if move else False,
                "monto": monto,
                "referencia": referencia,
                "fecha": fecha,
                "origen": origen,
                "payload_incompleto": incompleto,
                "ajuste_automatico": False,
                "roles_notificados": ["FCO", "GER"],
                "tabla": {"columnas": ["Campo", "Detalle"], "filas": filas},
            },
        )

        agente_core = self.env["migal.agente"]
        html = agente_core.render_resultado(observacion)
        agente_core._registrar(
            "[observacion] EV-058 %s · %s" % (tipo, documento),
            "evento",
            "reglas",
            [{
                "tool": "ev058_observacion_contable",
                "agente": self._agente_codigo,
                "evento": "EV-058",
                "tipo": tipo,
                "documento": documento,
                "cliente": nombre_cliente,
                "monto": monto,
                "origen": origen,
                "fecha": fecha,
            }],
            html,
            resultado="ok",
            reglas=["RN-010", "RN-014", "CT-004"],
            escalar=["FCO", "GER"],
            res_model=partner._name if partner else None,
            res_id=partner.id if partner else None,
            agente=self._agente_codigo,
        )
        _logger.warning(
            "Agente cobranzas: EV-058 observación registrada (%s · %s · origen=%s).",
            tipo,
            documento,
            origen,
        )
        return observacion
