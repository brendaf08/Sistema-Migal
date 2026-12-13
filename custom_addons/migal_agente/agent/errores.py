"""Manejo uniforme de errores del Agente MIGAL.

Objetivo: que ningún fallo interrumpa el proceso del usuario ni le muestre mensajes técnicos.
Toda excepción se traduce a un estado y a un mensaje en español, con una acción sugerida, y los
fallos inesperados reciben un código de referencia (ERR-xxxxxxxx) que se registra con el detalle
técnico para que Sistemas lo localice.

Estados devueltos: ``sin_permiso``, ``no_encontrado``, ``entrada_invalida``, ``ocupado``,
``error`` (con ``escalar_a`` = SIS cuando es inesperado).
"""
import logging
import math
import re
import uuid

from odoo.exceptions import AccessDenied, AccessError, MissingError, UserError, ValidationError

_logger = logging.getLogger(__name__)

MAX_TEXTO = 2000
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Texto técnico que no debe llegar al usuario (mensajes del ORM o de la base de datos).
_TECNICO = re.compile(
    r"Traceback|psycopg|Operation:|User: \d+|enough rights|not allowed to access|Odoo Server Error|"
    r"NoneType|has no attribute|KeyError|IntegrityError|duplicate key|violates|LINE \d+:|\bSELECT\b|\bINSERT\b",
    re.I)


def limpiar_texto(texto, maximo=MAX_TEXTO):
    """Quita caracteres de control (incluido NUL, que PostgreSQL rechaza) y limita la longitud."""
    if not isinstance(texto, str):
        return texto
    return _CONTROL.sub("", texto)[:maximo]


def es_finito(valor):
    """False para infinito o NaN: no son cantidades válidas y rompen la aritmética y las consultas SQL."""
    return not isinstance(valor, float) or math.isfinite(valor)


def referencia():
    return "ERR-%s" % uuid.uuid4().hex[:8].upper()


def _primer_texto(exc):
    return str(exc.args[0]) if exc.args else str(exc)


def traducir(exc, contexto=""):
    """Devuelve ``(estado, titulo, mensaje, escalar_a)`` entendible por el usuario para la excepción.

    ``contexto``: qué se intentaba hacer, para el registro técnico (p. ej. el nombre de la herramienta).
    """
    if isinstance(exc, (AccessError, AccessDenied)):
        _logger.info("Agente MIGAL: acceso denegado en %s: %s", contexto, _primer_texto(exc)[:200])
        return ("sin_permiso", "Sin acceso a esta información",
                "Su usuario no tiene permiso para ver o modificar parte de estos datos. "
                "Solicite la consulta al rol responsable (Finanzas o Gerencia).", ["GER"])
    if isinstance(exc, MissingError):
        return ("no_encontrado", "Documento no disponible",
                "El documento ya no existe o fue eliminado. Actualice la pantalla e inténtelo de nuevo.", [])
    if isinstance(exc, (UserError, ValidationError)):
        texto = _primer_texto(exc)
        if not _TECNICO.search(texto):
            return ("error", "No se pudo completar la operación", texto, [])
        _logger.warning("Agente MIGAL: mensaje técnico de negocio en %s: %s", contexto, texto[:300])
        return ("error", "No se pudo completar la operación",
                "La operación no cumple una regla del sistema. Revise los datos e inténtelo de nuevo.", [])
    nombre = type(exc).__name__
    if nombre in ("SerializationFailure", "DeadlockDetected", "LockNotAvailable", "QueryCanceled"):
        return ("ocupado", "Sistema ocupado",
                "Otro usuario está modificando los mismos datos. Espere unos segundos y vuelva a intentarlo.", [])
    if nombre in ("DataError", "InvalidTextRepresentation", "NumericValueOutOfRange", "StringDataRightTruncation",
                  "InvalidDatetimeFormat", "DatetimeFieldOverflow") or isinstance(exc, (ValueError, OverflowError)):
        _logger.warning("Agente MIGAL: dato no válido en %s: %r", contexto, exc)
        return ("entrada_invalida", "Dato no válido",
                "Alguno de los datos indicados no tiene un formato válido. Revíselos e inténtelo de nuevo.", [])
    codigo = referencia()
    _logger.exception("Agente MIGAL: error inesperado [%s] en %s", codigo, contexto)
    return ("error", "Error inesperado",
            "No se pudo completar la acción, pero su trabajo no se perdió. Puede reintentar; si se repite, "
            "informe a Sistemas la referencia %s." % codigo, ["SIS"])
