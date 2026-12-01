"""Agente de contabilidad. Responsable: César Joaquín.

Ficha y tareas: producto/agentes/contabilidad.md
"""
import logging
import re

from odoo import models

_logger = logging.getLogger(__name__)

SIN_ENTRADA = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
DIAS = {"type": "integer", "description": "Días de la ventana de análisis.", "minimum": 1, "maximum": 730}
NOMBRE = {"type": "string", "minLength": 2, "maxLength": 120, "description": "Nombre, RUC/DNI o referencia."}


def _soles(valor):
    return "S/ {:,.2f}".format(valor or 0.0)


class AgenteContabilidad(models.AbstractModel):
    _name = "migal.agente.contabilidad"
    _inherit = "migal.agente.especialista"
    _description = "Agente MIGAL · Contabilidad"
    _agente_codigo = "contabilidad"
    _agente_nombre = "Contabilidad"

    def _herramientas(self):
        return {
            "pendientes_cierre": {
                "description": "Revisión de cierre del mes: documentos en borrador, pagos sin conciliar, facturas de "
                               "proveedor sin orden de compra, IGV referencial del mes y saldos por cobrar y por pagar.",
                "input_schema": SIN_ENTRADA,
                "roles": ["FCO", "GER"],
                "escritura": "Ninguna (solo bitácora).",
                "reglas": ["RN-009", "RN-014"],
                "metodo": "pendientes_cierre",
            },
        }

    def _eventos_escuchados(self):
        return {"EV-038": "_al_registrarse_documento", "EV-040": "_al_registrarse_documento",
                "EV-043": "_al_registrarse_documento", "EV-055": "_al_registrarse_documento"}

    def _reconocer(self, texto):
        if re.search(r"\b(pendientes de cierre|cierre (de|del) mes|como va la contabilidad|resumen contable|igv del mes)\b", texto):
            return "pendientes_cierre", {}
        return None

    @staticmethod
    def _estado_consulta(res, claves_numericas=()):
        """Clasifica la respuesta de una consulta interagente sin alterar su contrato.

        Estados posibles: real, simulado, fallido, contrato, excepcional.
        La información ausente o no confiable no se convierte en valores numéricos reales.
        """
        if not isinstance(res, dict):
            return {
                "estado_fuente": "excepcional",
                "disponible": False,
                "simulado": False,
                "ok": False,
                "estado": "excepcional",
                "mensaje": "La consulta devolvió una respuesta inválida.",
                "datos": {},
                "valores": {clave: None for clave in claves_numericas},
            }
        simulado = bool(res.get("simulado"))
        ok = bool(res.get("ok"))
        estado = res.get("estado")
        datos = res.get("datos") if isinstance(res.get("datos"), dict) else {}
        if simulado:
            estado_fuente = "simulado"
        elif ok:
            estado_fuente = "real"
        elif estado == "contrato":
            estado_fuente = "contrato"
        elif estado == "excepcional":
            estado_fuente = "excepcional"
        else:
            estado_fuente = "fallido"
        disponible = estado_fuente == "real"
        valores = {}
        for clave in claves_numericas:
            valor = datos.get(clave)
            valores[clave] = valor if disponible and isinstance(valor, (int, float)) else None
        if disponible and any(valores.get(clave) is None for clave in claves_numericas):
            disponible = False
            estado_fuente = "fallido"
            mensaje = "La consulta no devolvió los datos numéricos esperados."
            valores = {clave: None for clave in claves_numericas}
        else:
            mensaje = res.get("mensaje") or res.get("titulo") or ""
        return {
            "estado_fuente": estado_fuente,
            "disponible": disponible,
            "simulado": simulado,
            "ok": ok,
            "estado": estado,
            "mensaje": mensaje,
            "datos": datos,
            "valores": valores,
        }

    def _consultar_fuente(self, contrato, args, claves_numericas=()):
        """Ejecuta una consulta interagente y la normaliza para uso en cierre.

        Cualquier excepción se convierte en estado excepcional para no interrumpir
        el cálculo de indicadores locales.
        """
        try:
            res = self._consultar(contrato, args)
        except Exception as err:  # noqa: BLE001 - la consulta externa no debe tumbar el cierre
            _logger.exception("Agente contabilidad: error consultando %s", contrato)
            res = {"ok": False, "estado": "excepcional", "mensaje": str(err), "datos": {}}
        info = self._estado_consulta(res, claves_numericas=claves_numericas)
        info["contrato"] = contrato
        return info

    @staticmethod
    def _formato_monto_o_no_disponible(valor):
        if isinstance(valor, (int, float)):
            return _soles(valor)
        return "No disponible"

    def _indicador_pagos_sin_conciliar(self, company):
        """Cuenta pagos sin conciliar de la compañía activa.

        Si el campo is_reconciled no existe, el indicador se reporta como no calculable
        para evitar presentar un cero engañoso.
        """
        Payment = self.env["account.payment"]
        dominio = [
            ("company_id", "=", company.id),
            ("state", "not in", ("draft", "canceled", "cancel")),
        ]
        if "is_reconciled" not in Payment._fields:
            return None, {
                "calculable": False,
                "motivo": "El campo is_reconciled no está disponible en account.payment.",
            }
        cantidad = Payment.search_count(dominio + [("is_reconciled", "=", False)])
        return cantidad, {"calculable": True, "motivo": False}

    def _facturas_proveedor_sin_oc(self, company):
        """Cuenta facturas de proveedor posted sin ninguna línea vinculada a orden de compra.

        La semántica se conserva: una factura con líneas mixtas no se considera sin OC.
        Si el campo purchase_line_id no existe (módulo purchase no instalado), ninguna
        línea puede estar vinculada a OC.
        """
        compras = self.env["account.move"].search([
            ("move_type", "=", "in_invoice"),
            ("state", "=", "posted"),
            ("company_id", "=", company.id),
        ])
        Line = self.env["account.move.line"]
        tiene_po = "purchase_line_id" in Line._fields
        return len(compras.filtered(
            lambda f: not (tiene_po and f.invoice_line_ids.filtered("purchase_line_id"))
        ))

    def pendientes_cierre(self):
        hoy = self._hoy()
        inicio = hoy.replace(day=1)
        company = self.env.company
        Move = self.env["account.move"]
        tipos = ("out_invoice", "out_refund", "in_invoice", "in_refund")

        borradores = Move.search_count([
            ("move_type", "in", tipos),
            ("state", "=", "draft"),
            ("company_id", "=", company.id),
        ])

        sin_conciliar, pagos_info = self._indicador_pagos_sin_conciliar(company)
        sin_oc = self._facturas_proveedor_sin_oc(company)

        del_mes = Move.search([
            ("move_type", "in", tipos),
            ("state", "=", "posted"),
            ("invoice_date", ">=", inicio),
            ("company_id", "=", company.id),
        ])
        igv_ventas = sum(del_mes.filtered(lambda m: m.move_type.startswith("out")).mapped("amount_tax_signed"))
        igv_compras = -sum(del_mes.filtered(lambda m: m.move_type.startswith("in")).mapped("amount_tax_signed"))

        cartera = self._consultar_fuente("resumen_cartera", {}, claves_numericas=("por_cobrar", "vencido"))
        obligaciones = self._consultar_fuente(
            "resumen_obligaciones", {}, claves_numericas=("por_pagar", "vencido", "proximos_7_dias"))

        avisos = ["KeyFacil conserva la emisión fiscal; el IGV mostrado es referencial (RN-009)."]
        controles = []
        revisar = 0

        if borradores:
            revisar += 1
        if sin_conciliar is None:
            revisar += 1
            avisos.append("Pagos sin conciliar: no calculable; el campo is_reconciled no está disponible en account.payment.")
            controles.append(self._control("Pagos sin conciliar", False, pagos_info["motivo"]))
        elif sin_conciliar:
            revisar += 1
        if sin_oc:
            revisar += 1

        fuentes = {"resumen_cartera": cartera, "resumen_obligaciones": obligaciones}
        for nombre, fuente in fuentes.items():
            if fuente["disponible"]:
                continue
            detalle = "Consulta %s en estado %s." % (nombre, fuente["estado_fuente"])
            if fuente["mensaje"]:
                detalle = "%s %s" % (detalle, fuente["mensaje"])
            controles.append(self._control("Fuente %s" % nombre, False, detalle))
            if fuente["simulado"]:
                avisos.append("La consulta %s devolvió una respuesta simulada; no se usa como saldo real." % nombre)
            else:
                avisos.append("La consulta %s no está disponible (%s); no se usa como saldo real." % (
                    nombre, fuente["estado_fuente"]))

        estado_pagos = "No calculable" if sin_conciliar is None else ("Revisar" if sin_conciliar else "OK")
        valor_pagos = "No calculable" if sin_conciliar is None else sin_conciliar

        filas = [
            ["Documentos en borrador", borradores, "Revisar" if borradores else "OK"],
            ["Pagos sin conciliar", valor_pagos, estado_pagos],
            ["Facturas de proveedor sin orden de compra", sin_oc, "Revisar" if sin_oc else "OK"],
            ["IGV ventas del mes (referencial)", _soles(igv_ventas), ""],
            ["IGV compras del mes (referencial)", _soles(igv_compras), ""],
            [
                "Por cobrar / vencido",
                "%s / %s" % (
                    self._formato_monto_o_no_disponible(cartera["valores"].get("por_cobrar")),
                    self._formato_monto_o_no_disponible(cartera["valores"].get("vencido")),
                ),
                "Simulado" if cartera["simulado"] else ("No disponible" if not cartera["disponible"] else ""),
            ],
            [
                "Por pagar / vencido",
                "%s / %s" % (
                    self._formato_monto_o_no_disponible(obligaciones["valores"].get("por_pagar")),
                    self._formato_monto_o_no_disponible(obligaciones["valores"].get("vencido")),
                ),
                "Simulado" if obligaciones["simulado"] else ("No disponible" if not obligaciones["disponible"] else ""),
            ],
        ]

        hay_fuente_no_disponible = any(not f["disponible"] for f in fuentes.values())
        estado = "alerta" if revisar or hay_fuente_no_disponible else "ok"
        mensaje = "%s puntos por revisar antes del cierre del mes." % revisar
        if hay_fuente_no_disponible:
            mensaje = "%s Hay fuentes interagente no disponibles." % mensaje

        return self._resultado(
            True, estado, "Pendientes de cierre", mensaje,
            reglas=["RN-009", "RN-014"],
            avisos=avisos,
            controles=controles,
            datos={
                "company_id": company.id,
                "borradores": borradores,
                "pagos_sin_conciliar": sin_conciliar,
                "pagos_sin_conciliar_calculable": bool(pagos_info["calculable"]),
                "facturas_sin_oc": sin_oc,
                "igv_ventas": round(igv_ventas, 2),
                "igv_compras": round(igv_compras, 2),
                "fuentes": {
                    nombre: {
                        "contrato": fuente["contrato"],
                        "estado_fuente": fuente["estado_fuente"],
                        "disponible": fuente["disponible"],
                        "simulado": fuente["simulado"],
                        "ok": fuente["ok"],
                        "estado": fuente.get("estado"),
                        "mensaje": fuente["mensaje"],
                    }
                    for nombre, fuente in fuentes.items()
                },
                "tabla": {"columnas": ["Revisión", "Valor", "Estado"], "filas": filas},
            },
        )

    def _al_registrarse_documento(self, datos):
        """EV-038/040/043/055. Por hacer: acumular el movimiento para la conciliación del cierre."""
        _logger.info("Agente contabilidad: documento recibido %s.", datos.get("factura") or datos.get("pago"))
