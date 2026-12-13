"""Contrato de herramientas del Agente MIGAL.

Cada herramienta declara:
- ``description``: propósito (lo que se muestra al LLM si está activo).
- ``input_schema``: parámetros en JSON Schema (validados antes de ejecutar).
- ``roles``: roles funcionales MIGAL autorizados (modelo de autorización del repo).
- ``escritura``: qué escribe en Odoo (solo registros propios del agente).

Correspondencia rol MIGAL -> grupo Odoo (Odoo 19 Community):
- VEN: ``sales_team.group_sale_salesman``
- FCO: ``account.group_account_invoice``
- GER: ``sales_team.group_sale_manager``
"""
from . import errores

ROLE_GROUPS = {
    # Roles oficiales: arquitectura/seguridad/modelo-autorizacion.md
    "VEN": "sales_team.group_sale_salesman",
    "ALM": "stock.group_stock_user",
    "CMP": "purchase.group_purchase_user",
    "FCO": "account.group_account_invoice",
    "GER": "sales_team.group_sale_manager",
    "SIS": "base.group_system",
}

ORDER_REF = {
    "type": "string",
    "description": "Referencia de la cotización, por ejemplo S00573 (admite revisión S00573-01).",
    "pattern": r"^[A-Za-z]{1,4}\d{3,}(-\d+)?$",
    "maxLength": 30,
}

DATE = {"type": "string", "description": "Fecha ISO AAAA-MM-DD.", "pattern": r"^\d{4}-\d{2}-\d{2}$"}

TOOLS = {
    "buscar_cotizaciones": {
        "description": (
            "Busca las cotizaciones abiertas (borrador o enviadas) de los clientes que coinciden con un "
            "nombre, RUC/DNI o referencia. Devuelve una opción por cotización, agrupadas por cliente, con "
            "sus versiones disponibles (una versión anterior sigue disponible hasta que vence). Úsala "
            "cuando el usuario nombra al cliente en vez de la referencia; si hay varias opciones, "
            "muéstralas y pide al usuario que elija."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente": {"type": "string", "minLength": 2, "maxLength": 120,
                            "description": "Nombre, RUC/DNI o referencia interna del cliente."},
            },
            "required": ["cliente"],
            "additionalProperties": False,
        },
        "roles": ["VEN", "GER"],
        "escritura": "Ninguna (solo bitácora).",
    },
    "consultar_cotizacion": {
        "description": (
            "Muestra el detalle de una versión de cotización: cliente, estado, vigencia, productos, "
            "precios, total y las demás versiones disponibles de la misma cotización. Si la referencia "
            "no indica versión (S00637) y hay varias disponibles, pregunta cuál (S00637, S00637-01...)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"cotizacion": ORDER_REF},
            "required": ["cotizacion"],
            "additionalProperties": False,
        },
        "roles": ["VEN", "GER"],
        "escritura": "Ninguna (solo bitácora).",
    },
    "preparar_whatsapp_cotizacion": {
        "description": (
            "Prepara el enlace de WhatsApp (wa.me) con un mensaje editable para enviar una "
            "cotización. Comprueba que la versión siga disponible (la más reciente, o una anterior aún "
            "vigente), que no tenga aprobaciones "
            "pendientes y que el contacto tenga un número válido en formato internacional. "
            "No envía nada: VEN revisa, adjunta el PDF y envía desde WhatsApp."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"cotizacion": ORDER_REF},
            "required": ["cotizacion"],
            "additionalProperties": False,
        },
        "roles": ["VEN", "GER"],
        "escritura": "Ninguna (solo bitácora).",
    },
    "registrar_envio_whatsapp": {
        "description": (
            "Registra en Odoo que VEN confirmó el envío por WhatsApp de una cotización "
            "(fecha, destinatario y versión). Solo debe usarse después de que VEN envió el mensaje."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"cotizacion": ORDER_REF},
            "required": ["cotizacion"],
            "additionalProperties": False,
        },
        "roles": ["VEN", "GER"],
        "escritura": "migal.agente.whatsapp.envio y nota en el historial de la cotización.",
    },
    "compartir_estado_cuenta": {
        "description": (
            "Prepara el estado de cuenta de un cliente para compartirlo: congela una copia de solo lectura "
            "(válida 24 horas), genera un QR con su PDF y un mensaje de WhatsApp con el resumen del saldo. "
            "No envía nada: FCO/GER revisa, adjunta el PDF y envía."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente": {"type": "string", "minLength": 2, "maxLength": 120,
                            "description": "Nombre, RUC/DNI o referencia interna del cliente."},
                "fecha_desde": DATE,
                "fecha_hasta": DATE,
            },
            "required": ["cliente"],
            "additionalProperties": False,
        },
        "roles": ["FCO", "GER"],
        "escritura": "Copia del estado de cuenta (migal.agente.estado.cuenta.publicacion) con token y caducidad.",
    },
    "generar_qr_cotizacion": {
        "description": (
            "Atención presencial: genera un código QR que abre en el celular del cliente la versión "
            "digital (PDF, solo lectura) de la cotización, sin pedirle su número. Comprueba que la "
            "versión siga disponible, que esté vigente y sin autorizaciones pendientes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"cotizacion": ORDER_REF},
            "required": ["cotizacion"],
            "additionalProperties": False,
        },
        "roles": ["VEN", "GER"],
        "escritura": "Token de acceso del portal de la cotización (si aún no existe).",
    },
    "generar_estado_cuenta": {
        "description": (
            "Genera el estado de cuenta de un cliente para un período a partir de la contabilidad "
            "(facturas y pagos publicados): saldo anterior, movimientos del período, saldo por "
            "documento, pagos pendientes de aplicación y total pendiente. Las ventas y ventas POS "
            "sin factura se informan aparte para no duplicar importes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente": {"type": "string", "minLength": 2, "maxLength": 120,
                            "description": "Nombre, RUC/DNI o referencia interna del cliente."},
                "fecha_desde": DATE,
                "fecha_hasta": DATE,
            },
            "required": ["cliente"],
            "additionalProperties": False,
        },
        "roles": ["FCO", "GER"],
        "escritura": "Ninguna (solo bitácora).",
    },
}


class ToolInputError(ValueError):
    """Los argumentos no cumplen el contrato de la herramienta."""


def validate_args(tool_name, args, spec=None):
    """Validación estricta y sin dependencias del subconjunto de JSON Schema usado.

    ``spec``: contrato de la herramienta (las de los agentes llegan por el registro del orquestador).
    """
    import re

    spec = spec or TOOLS.get(tool_name)
    if not spec:
        raise ToolInputError("Herramienta no registrada: %s" % tool_name)
    schema = spec["input_schema"]
    if not isinstance(args, dict):
        raise ToolInputError("Los argumentos deben ser un objeto.")
    props = schema["properties"]
    unknown = set(args) - set(props)
    if unknown and not schema.get("additionalProperties", True):
        raise ToolInputError("Parámetros no permitidos: %s" % ", ".join(sorted(unknown)))
    def _vacio(valor):
        return valor in (None, "") or (isinstance(valor, str) and not errores.limpiar_texto(valor).strip())

    for req in schema.get("required", []):
        if _vacio(args.get(req)):
            raise ToolInputError("Falta el parámetro obligatorio «%s»." % req)
    clean = {}
    for key, value in args.items():
        if _vacio(value):
            continue
        spec = props[key]
        if spec["type"] in ("integer", "number"):
            try:
                value = int(value) if spec["type"] == "integer" else float(value)
            except (TypeError, ValueError, OverflowError):
                raise ToolInputError("«%s» debe ser un número." % key)
            if not errores.es_finito(float(value)):
                raise ToolInputError("«%s» debe ser un número finito." % key)
            if "minimum" in spec and value < spec["minimum"] or "maximum" in spec and value > spec["maximum"]:
                raise ToolInputError("Valor fuera de rango para «%s»." % key)
        elif spec["type"] == "boolean":
            value = value in (True, "true", "True", "1", 1, "si", "sí")
        elif spec["type"] == "string":
            if not isinstance(value, str):
                raise ToolInputError("«%s» debe ser texto." % key)
            value = errores.limpiar_texto(value, maximo=10 ** 6).strip()
            if len(value) > spec.get("maxLength", 500) or len(value) < spec.get("minLength", 0):
                raise ToolInputError("Longitud no válida para «%s»." % key)
            if spec.get("pattern") and not re.match(spec["pattern"], value):
                raise ToolInputError("Formato no válido para «%s»: %s" % (key, value))
        clean[key] = value
    return clean


def llm_tool_specs(herramientas=None):
    """Definición de herramientas en el formato de tool use de la API de mensajes.

    ``herramientas``: lista ya filtrada por el orquestador (registro + roles del usuario).
    """
    if herramientas is not None:
        return herramientas
    return [
        {"name": name, "description": spec["description"], "input_schema": spec["input_schema"]}
        for name, spec in TOOLS.items()
    ]
