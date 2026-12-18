"""Envoltorios de robustez del Agente MIGAL.

Se cargan al final para quedar como capa externa de los puntos de entrada del usuario (chat y asistente
flotante). Garantizan que una entrada hostil, un registro inexistente, una falta de permiso o un fallo
interno nunca interrumpan la pantalla del usuario: siempre se devuelve una respuesta entendible, con
código de referencia cuando el fallo es inesperado, y se deja traza en la bitácora.
"""
import logging

from markupsafe import Markup, escape

from odoo import api, models

from ..agent import errores

_logger = logging.getLogger(__name__)


def _paso(titulo, detalle, tipo="error"):
    return {"titulo": titulo, "detalle": detalle, "tipo": tipo}


class MigalAgenteRobusto(models.AbstractModel):
    _inherit = "migal.agente"

    # ------------------------------------------------------------------
    # Identificadores recibidos desde el navegador
    # ------------------------------------------------------------------
    @api.model
    def _id_seguro(self, valor):
        """Entero positivo o False. El navegador puede enviar texto, nulos o valores fuera de rango."""
        try:
            numero = int(valor)
        except (TypeError, ValueError, OverflowError):
            return False
        return numero if 0 < numero < 2 ** 31 else False

    # ------------------------------------------------------------------
    # Chat
    # ------------------------------------------------------------------
    @api.model
    def procesar_mensaje_seguro(self, texto, *, canal="chat", session_id=None):
        """Punto de entrada del chat y del asistente: delega en ``procesar_mensaje`` (con todas las extensiones
        de los agentes) y garantiza una respuesta aunque cualquier capa falle."""
        texto_limpio = errores.limpiar_texto(texto if isinstance(texto, str) else "" if texto is None else str(texto))
        # El identificador de sesión también llega del navegador: sin NUL, acotado y solo texto.
        session_id = errores.limpiar_texto(session_id, 64) if isinstance(session_id, str) else None
        try:
            with self.env.cr.savepoint():
                return self.procesar_mensaje(texto_limpio, canal=canal, session_id=session_id)
        except Exception as exc:  # noqa: BLE001 - el chat nunca debe cerrarse por un fallo
            estado, titulo, mensaje, escalar = errores.traducir(exc, "chat «%s»" % texto_limpio[:60])
            html = Markup("<p><strong>%s</strong></p><p>%s</p>") % (titulo, mensaje)
            try:
                with self.env.cr.savepoint():
                    log = self._registrar(texto_limpio, canal, "reglas", [], html, resultado="error",
                                          escalar=escalar, session_id=session_id)
            except Exception:  # noqa: BLE001 - la bitácora nunca interrumpe
                _logger.exception("Agente MIGAL: no se pudo registrar el error del chat")
                log = self.env["migal.agente.log"]
            return html, log

    # ------------------------------------------------------------------
    # Asistente flotante
    # ------------------------------------------------------------------
    @api.model
    def widget_contexto(self, res_model=False, res_id=False):
        res_id = self._id_seguro(res_id) if res_id else False
        if not isinstance(res_model, str) or res_model not in self.env:
            res_model = False
        try:
            with self.env.cr.savepoint():
                return super().widget_contexto(res_model, res_id)
        except Exception as exc:  # noqa: BLE001
            estado, titulo, mensaje, _escalar = errores.traducir(exc, "widget_contexto %s" % res_model)
            return {"usuario": self.env.user.name.split(" ")[0], "roles": [], "modo": "reglas",
                    "titulo": titulo, "subtitulo": mensaje, "acciones": [], "registro": False}

    @api.model
    def widget_ejecutar(self, accion, res_model=False, res_id=False, params=None):
        accion = errores.limpiar_texto(accion if isinstance(accion, str) else "", 120)
        res_id = self._id_seguro(res_id) if res_id else False
        if not isinstance(params, dict):
            params = {}
        if not isinstance(res_model, str) or res_model not in self.env:
            res_model = False
        try:
            with self.env.cr.savepoint():
                return super().widget_ejecutar(accion, res_model, res_id, params)
        except Exception as exc:  # noqa: BLE001 - un botón nunca debe dejar la pantalla sin respuesta
            estado, titulo, mensaje, escalar = errores.traducir(exc, "widget %s" % accion)
            return {"ok": False, "pasos": [_paso(titulo, mensaje)], "final": mensaje, "avisos": [],
                    "html": str(Markup("<p>%s</p>") % escape(mensaje))}
