"""Modelos persistentes locales del agente de contabilidad.

Incluyen:
- ``migal.contabilidad.movimiento``: acumulación idempotente de eventos EV-038, EV-040, EV-043 y EV-055.
- ``migal.contabilidad.inconsistencia.emision``: registro idempotente de emisiones de EV-058.

Los registros se crean con el usuario que ejecuta la operación de Odoo que originó el evento
(por ejemplo, quien publica la factura o el pago). No se usa ``sudo()``: las ACL y las reglas
de compañía se aplican igual que en cualquier modelo de negocio. Para evitar creaciones
directas por RPC, la creación exige un centinela de contexto que solo coloca el receptor de
eventos del propio módulo; el centinela es un objeto Python y no puede serializarse por RPC.

La identidad de un movimiento se basa en el registro real de Odoo que originó el evento
(``res_model`` + ``res_id``), no en una combinación de campos del payload. El payload de INT-02
no incluye compañía ni un identificador único de evento, por lo que la compañía se resuelve
contra el documento y, si no es única, el evento se rechaza en vez de atribuirlo a la compañía
activa.
"""
import hashlib

from odoo import api, fields, models
from odoo.exceptions import AccessError

_INTERNAL_EVENT_SENTINEL = object()
_INTERNAL_EMISION_SENTINEL = object()

EVENTO_META = {
    "EV-038": {
        "origen": "cobranzas",
        "tipo": "venta",
        "etiqueta": "Comprobante de venta emitido",
        "campo_doc": "factura",
        "campo_tercero": "cliente",
    },
    "EV-040": {
        "origen": "pagos",
        "tipo": "compra",
        "etiqueta": "Comprobante de compra recibido",
        "campo_doc": "factura",
        "campo_tercero": "proveedor",
    },
    "EV-043": {
        "origen": "cobranzas",
        "tipo": "cobro",
        "etiqueta": "Pago de cliente aplicado",
        "campo_doc": "pago",
        "campo_tercero": "cliente",
    },
    "EV-055": {
        "origen": "pagos",
        "tipo": "pago_proveedor",
        "etiqueta": "Pago a proveedor aplicado",
        "campo_doc": "pago",
        "campo_tercero": "proveedor",
    },
}


class MigalContabilidadMovimiento(models.Model):
    """Movimiento contable acumulado a partir de eventos de Cobranzas y Pagos."""

    _name = "migal.contabilidad.movimiento"
    _description = "Movimiento contable acumulado por evento MIGAL"
    _order = "fecha_evento desc, id desc"
    _rec_name = "documento"
    _check_company_auto = True

    company_id = fields.Many2one(
        "res.company", string="Compañía", required=True, readonly=True, index=True,
    )
    currency_id = fields.Many2one(
        "res.currency", string="Moneda del documento", required=True, readonly=True,
    )
    evento = fields.Selection(
        [
            ("EV-038", "EV-038 Comprobante de venta emitido"),
            ("EV-040", "EV-040 Comprobante de compra recibido"),
            ("EV-043", "EV-043 Pago aplicado a deuda"),
            ("EV-055", "EV-055 Pago a proveedor aplicado a obligación"),
        ],
        string="Evento", required=True, readonly=True, index=True,
    )
    origen_agente = fields.Selection(
        [("cobranzas", "Cobranzas"), ("pagos", "Pagos")],
        string="Agente origen", required=True, readonly=True, index=True,
    )
    tipo_movimiento = fields.Selection(
        [
            ("venta", "Comprobante de venta"),
            ("compra", "Comprobante de compra"),
            ("cobro", "Pago de cliente"),
            ("pago_proveedor", "Pago a proveedor"),
        ],
        string="Tipo de movimiento", required=True, readonly=True, index=True,
    )
    documento = fields.Char(string="Documento", required=True, readonly=True, index=True)
    tercero = fields.Char(string="Tercero", required=True, readonly=True)
    monto = fields.Float(
        string="Monto en moneda del documento", digits=(16, 2), required=True, readonly=True,
    )
    fecha_evento = fields.Date(string="Fecha del evento", required=True, readonly=True, index=True)
    periodo = fields.Char(string="Periodo (AAAA-MM)", size=7, required=True, readonly=True, index=True)
    fecha_origen = fields.Selection(
        [
            ("invoice_date", "Fecha del comprobante"),
            ("date", "Fecha contable"),
            ("payment_date", "Fecha del pago"),
        ],
        string="Origen de la fecha", required=True, readonly=True,
    )
    fecha_vencimiento = fields.Date(string="Fecha de vencimiento", readonly=True)
    orden_compra = fields.Char(string="Orden de compra", readonly=True)
    tipo_documento = fields.Char(
        string="Tipo de documento origen", readonly=True,
        help="move_type de account.move o payment_type de account.payment. Permite distinguir "
             "facturas, notas de crédito y pagos sin depender del nombre del evento.",
    )
    res_model = fields.Char(string="Modelo de origen", required=True, readonly=True, index=True)
    res_id = fields.Integer(string="ID de origen", required=True, readonly=True, index=True)
    contexto_detalle = fields.Char(
        string="Contexto resuelto", readonly=True,
        help="Detalle de cómo se resolvieron compañía, fecha y moneda desde el documento de origen.",
    )
    payload_json = fields.Text(string="Payload recibido", readonly=True)
    clave_idempotencia = fields.Char(string="Clave de idempotencia", required=True, readonly=True, index=True)

    _clave_idempotencia_uniq = models.Constraint(
        "UNIQUE(clave_idempotencia)",
        "Este movimiento de evento ya fue acumulado.",
    )

    @staticmethod
    def _calcular_clave(company_id, evento, res_model, res_id):
        """Clave basada en el registro real de Odoo que originó el evento.

        El payload de INT-02 no incluye un identificador único de evento ni la compañía.
        Por eso, una vez resuelto el documento contra ``account.move``/``account.payment``,
        la identidad se toma del modelo y del ID reales. Así un reintento del mismo evento
        no duplica y dos documentos distintos nunca colisionan.

        Limitación documentada: un mismo registro que se vuelve a publicar tras una
        modificación se considera el mismo evento y no se acumula dos veces.
        """
        base = "|".join([
            str(int(company_id)),
            (evento or "").strip().upper(),
            (res_model or "").strip(),
            str(int(res_id)),
        ])
        return hashlib.sha256(base.encode("utf-8")).hexdigest()

    @api.model
    def _validar_compania_interna(self, company_id):
        company = self.env["res.company"].browse(int(company_id)).exists()
        if not company:
            raise AccessError("Compañía inválida para registrar el movimiento.")
        if not self.env.su and company not in self.env.companies:
            raise AccessError("No tiene acceso a la compañía del evento.")
        return company

    @api.model
    def _registrar_desde_evento(self, vals):
        """Registra un movimiento de forma idempotente desde el receptor de eventos.

        Retorna ``(record, creado_bool)``. Debe invocarse con el centinela de contexto que
        coloca ``_acumular_evento``; no es un método pensado para RPC.
        """
        if self.env.context.get("_migal_cont_event_internal") is not _INTERNAL_EVENT_SENTINEL:
            raise AccessError("El movimiento solo se registra desde el receptor de eventos autorizado.")
        vals = dict(vals)
        company = self._validar_compania_interna(vals.get("company_id"))
        vals["company_id"] = company.id
        clave = vals.get("clave_idempotencia")
        if not clave:
            raise AccessError("El movimiento acumulado requiere clave de idempotencia.")
        dominio = [("company_id", "=", company.id), ("clave_idempotencia", "=", clave)]
        existente = self.search(dominio, limit=1)
        if existente:
            return existente, False
        try:
            with self.env.cr.savepoint():
                rec = self.create(vals)
        except Exception:
            # Otra transacción pudo crear la misma clave entre la búsqueda y el create.
            existente = self.search(dominio, limit=1)
            if existente:
                return existente, False
            raise
        return rec, True

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get("_migal_cont_event_internal") is not _INTERNAL_EVENT_SENTINEL:
            raise AccessError(
                "Los movimientos acumulados de contabilidad solo se registran mediante eventos autorizados."
            )
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError("Los movimientos contables acumulados son de solo lectura.")

    def unlink(self):
        if self.env.su or self.env.user.has_group("base.group_system"):
            return super().unlink()
        raise AccessError("No se permite eliminar movimientos contables acumulados.")


class MigalContabilidadInconsistenciaEmision(models.Model):
    """Registro inmutable de emisiones EV-058 entregadas.

    Diseño create-only (aprobado): se crea un registro solo cuando el evento fue entregado
    a al menos un receptor aceptado. No hay estados mutables ni transiciones write.
    La idempotencia es best-effort por clave única: evita duplicados normales; bajo
    concurrencia o caída post-entrega/pre-commit puede ocurrir at-least-once. No se
    garantiza exactly-once. Si no hay receptor o la emisión falla, no se crea registro
    bloqueante y la siguiente detección puede reintentar.
    """

    _name = "migal.contabilidad.inconsistencia.emision"
    _description = "Registro de emisiones EV-058 de Contabilidad"
    _order = "create_date desc, id desc"
    _rec_name = "documento"
    _check_company_auto = True

    company_id = fields.Many2one(
        "res.company", string="Compañía", required=True, readonly=True, index=True,
    )
    tipo = fields.Char(string="Tipo de inconsistencia", required=True, readonly=True, index=True)
    documento = fields.Char(string="Documento", required=True, readonly=True, index=True)
    detalle = fields.Text(string="Detalle emitido", required=True, readonly=True)
    estado = fields.Selection(
        [("entregado", "Entregado")],
        string="Estado de emisión", required=True, readonly=True, default="entregado", index=True,
    )
    receptores = fields.Char(string="Receptores entregados", readonly=True)
    res_model = fields.Char(string="Modelo de origen", required=True, readonly=True, index=True)
    res_id = fields.Integer(string="ID de origen", required=True, readonly=True, index=True)
    clave_idempotencia = fields.Char(string="Clave de idempotencia", required=True, readonly=True, index=True)

    _clave_emision_uniq = models.Constraint(
        "UNIQUE(clave_idempotencia)",
        "La inconsistencia EV-058 ya fue emitida.",
    )

    @staticmethod
    def _calcular_clave(company_id, tipo, documento, res_model, res_id):
        """Clave estable por compañía, tipo de inconsistencia y documento de origen."""
        base = "|".join([
            str(int(company_id)),
            (tipo or "").strip().lower(),
            (documento or "").strip().upper(),
            (res_model or "").strip(),
            str(int(res_id)),
        ])
        return hashlib.sha256(base.encode("utf-8")).hexdigest()

    @api.model
    def _ya_emitido(self, company_id, clave):
        """True cuando existe registro de entrega para la clave."""
        return bool(self.search_count([
            ("company_id", "=", int(company_id)),
            ("clave_idempotencia", "=", clave),
        ]))

    @api.model
    def _obtener_emision(self, company_id, clave):
        return self.search([
            ("company_id", "=", int(company_id)),
            ("clave_idempotencia", "=", clave),
        ], limit=1)

    @api.model
    def _registrar_entrega(self, vals):
        """Crea el registro inmutable de entrega después de confirmar receptores.

        Debe llamarse solo con centinela interno y solo tras emisión exitosa con
        receptores aceptados. Ante unique constraint, trata como ya emitido.
        """
        if self.env.context.get("_migal_cont_emision_internal") is not _INTERNAL_EMISION_SENTINEL:
            raise AccessError("La emisión EV-058 solo se registra desde la detección autorizada.")
        vals = dict(vals)
        company = self.env["res.company"].browse(int(vals.get("company_id"))).exists()
        if not company:
            raise AccessError("Compañía inválida para registrar la emisión EV-058.")
        if not self.env.su and company not in self.env.companies:
            raise AccessError("No tiene acceso a la compañía de la emisión EV-058.")
        vals["company_id"] = company.id
        clave = vals.get("clave_idempotencia")
        if not clave:
            raise AccessError("La emisión EV-058 requiere clave de idempotencia.")
        dominio = [("company_id", "=", company.id), ("clave_idempotencia", "=", clave)]
        existente = self.search(dominio, limit=1)
        if existente:
            return existente, "ya_entregado"
        try:
            with self.env.cr.savepoint():
                rec = self.create(dict(vals, estado="entregado"))
        except Exception as err:
            existente = self.search(dominio, limit=1)
            if existente:
                return existente, "ya_entregado"
            constraint = getattr(getattr(err, "diag", None), "constraint_name", "") or ""
            msg = str(err).lower()
            if "clave_emision_uniq" in constraint or "clave_emision_uniq" in msg or "unique" in msg:
                # REPEATABLE READ puede impedir ver la fila ganadora en la misma tx.
                # No reemitir: devolver conflicto seguro para reintento en nueva transacción.
                return self.browse(), "conflicto"
            raise
        return rec, "creado"

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get("_migal_cont_emision_internal") is not _INTERNAL_EMISION_SENTINEL:
            raise AccessError(
                "El historial de emisiones EV-058 solo se registra desde la detección controlada."
            )
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError("El historial de emisiones EV-058 es inmutable.")

    def unlink(self):
        if self.env.su or self.env.user.has_group("base.group_system"):
            return super().unlink()
        raise AccessError("No se permite eliminar el historial de emisiones EV-058.")
