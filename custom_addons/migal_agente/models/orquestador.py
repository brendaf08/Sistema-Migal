"""Orquestador multiagente: registro de agentes, consultas entre agentes, eventos y simulador.

- Registro: cualquier modelo que herede de `migal.agente.especialista` con `_agente_codigo` queda
  registrado al instalar su módulo. No hay listas que editar a mano.
- consultar(desde, herramienta, args): un agente pregunta a otro. Solo lo permitido por el catálogo
  (agent/catalogo.py). Si el agente dueño aún no la implementa, responde el SIMULADOR con la salida de
  ejemplo del contrato, marcada como simulada.
- emitir(evento, datos, desde): un agente avisa un evento EV del que es dueño; se entrega a los agentes
  que lo escuchan. Un oyente que falla no afecta a los demás ni a la operación de Odoo.
Todo queda en la bitácora (migal.agente.log) con el agente que actuó.
"""
import copy
import json
import logging
import uuid

from odoo import api, models

from ..agent import catalogo, contracts, guardrails

_logger = logging.getLogger(__name__)


class MigalAgenteOrquestador(models.AbstractModel):
    _inherit = "migal.agente"

    # ------------------------------------------------------------------
    # Registro
    # ------------------------------------------------------------------
    @api.model
    def _agentes(self):
        """{codigo: modelo} de los agentes especialistas instalados."""
        agentes = {}
        for nombre in self.env.registry.models:
            clase = self.env.registry[nombre]
            codigo = getattr(clase, "_agente_codigo", False)
            if codigo and nombre != "migal.agente.especialista" and not getattr(clase, "_abstract_base", False):
                agentes[codigo] = self.env[nombre]
        return agentes

    @api.model
    def _herramientas_registradas(self):
        """{nombre: contrato} con las herramientas del núcleo y las de cada agente instalado."""
        registro = {}
        for nombre, spec in contracts.TOOLS.items():
            registro[nombre] = dict(spec, agente=catalogo.DUENO_HERRAMIENTAS_NUCLEO.get(nombre, "orquestador"),
                                    nucleo=True)
        for codigo, agente in self._agentes().items():
            for nombre, spec in (agente._herramientas() or {}).items():
                if nombre in registro:
                    _logger.error("Agente MIGAL: la herramienta %s de %s ya existe en %s; se ignora.",
                                  nombre, codigo, registro[nombre]["agente"])
                    continue
                spec = dict(spec, agente=codigo, modelo=agente._name, nucleo=False)
                spec.setdefault("description", spec.get("descripcion", ""))
                registro[nombre] = spec
        return registro

    @api.model
    def _spec(self, nombre):
        if not isinstance(nombre, str):
            return None
        return self._herramientas_registradas().get(nombre)

    @api.model
    def _herramientas_para_usuario(self):
        """Contratos que el usuario actual puede usar (lo único que se le muestra a la IA)."""
        roles = set(guardrails.user_roles(self.env.user, contracts.ROLE_GROUPS))
        return [{"name": n, "description": s["description"], "input_schema": s["input_schema"]}
                for n, s in self._herramientas_registradas().items() if roles & set(s.get("roles", ()))]

    @api.model
    def _ejecutar_registrada(self, nombre, spec, limpio):
        modelo = self.env[spec["modelo"]]
        return getattr(modelo, spec["metodo"])(**limpio)

    # ------------------------------------------------------------------
    # Consultas entre agentes
    # ------------------------------------------------------------------
    @api.private
    @api.model
    def consultar(self, desde, herramienta, args, *, traza=None):
        traza = traza if traza is not None else []
        base = self.env["migal.agente.tool.base"]
        contrato = catalogo.CONSULTAS.get(herramienta) if isinstance(herramienta, str) else None
        if not contrato:
            res = base._resultado(False, "contrato", "Consulta no acordada",
                                  "«%s» no figura en el catálogo de contratos entre agentes." % herramienta)
        elif desde not in contrato["consumidores"]:
            res = base._resultado(False, "contrato", "Consulta no permitida",
                                  "El agente «%s» no está autorizado a consultar «%s» (catálogo de contratos)." % (
                                      desde, herramienta))
        else:
            spec = self._spec(herramienta)
            if spec and spec["agente"] == contrato["proveedor"]:
                res = self.ejecutar_herramienta(herramienta, args, traza=traza)
            else:
                res = self._simular_consulta(herramienta, contrato, args, traza)
            campos = (contrato.get("campos_por_consumidor") or {}).get(desde)
            if campos is not None:
                res = self._limitar_respuesta_consulta(res, campos)
        self._registrar_interno("consulta", "[consulta] %s → %s %s" % (desde, herramienta, json.dumps(
            args, ensure_ascii=False, default=str)), traza, res, agente=desde)
        return res

    def _simular_consulta(self, herramienta, contrato, args, traza):
        base = self.env["migal.agente.tool.base"]
        roles, propiedades, requeridos = catalogo.CONSULTAS_SIMULADAS[herramienta]
        spec = {
            "roles": roles,
            "input_schema": {
                "type": "object", "properties": propiedades, "required": requeridos,
                "additionalProperties": False,
            },
        }
        permitido, _roles_usuario = guardrails.check_permission(self.env.user, spec, contracts.ROLE_GROUPS)
        if not permitido:
            return base._resultado(False, "sin_permiso", "Consulta no permitida para su rol",
                                   "Su usuario no está autorizado para esta consulta.", reglas=["AUT-ROL"])
        try:
            limpio = contracts.validate_args(herramienta, args, spec=spec)
        except contracts.ToolInputError as exc:
            return base._resultado(False, "entrada_invalida", "Datos incompletos o inválidos", str(exc))
        res = copy.deepcopy(contrato["ejemplo_salida"])
        res.setdefault("controles", [])
        res.setdefault("reglas", [])
        res.setdefault("escalar_a", [])
        res["simulado"] = True
        res["avisos"] = list(res.get("avisos") or []) + [
            "Respuesta simulada: %s no está disponible." % herramienta,
        ]
        traza.append({"tool": herramienta, "arguments": limpio, "simulado": True})
        return res

    def _limitar_respuesta_consulta(self, resultado, campos):
        # Los detalles de acceso, textos libres y enlaces pueden contener datos
        # que el consumidor no tiene permitido recibir.
        datos = resultado.get("datos") or {}
        res = self.env["migal.agente.tool.base"]._resultado(
            resultado["ok"], resultado["estado"], "Consulta con acceso limitado",
            "Se muestran los campos autorizados." if resultado["ok"] else "No se pudo verificar la información.",
            datos={campo: datos[campo] for campo in campos if campo in datos},
        )
        if resultado.get("simulado"):
            res["simulado"] = True
            res["avisos"] = ["Respuesta simulada. La fuente operativa no está disponible."]
        return res

    # ------------------------------------------------------------------
    # Eventos
    # ------------------------------------------------------------------
    @api.private
    @api.model
    def emitir(self, evento, datos, desde=None):
        """Entrega el evento a los agentes que lo escuchan. Devuelve la lista de agentes que lo recibieron."""
        definicion = catalogo.EVENTOS.get(evento) if isinstance(evento, str) else None
        if not definicion:
            _logger.warning("Agente MIGAL: evento %s no figura en el catálogo.", evento)
            return []
        if desde != definicion["emisor"]:
            _logger.warning("Agente MIGAL: %s intentó emitir %s, cuyo dueño es %s.", desde, evento, definicion["emisor"])
            return []
        if not isinstance(datos, dict):
            _logger.warning("Agente MIGAL: datos no válidos para %s.", evento)
            return []
        entregados, fallidos = [], []
        agentes = self._agentes()
        for codigo in definicion["escuchan"]:
            agente = agentes.get(codigo)
            if agente is None:
                continue
            try:
                with self.env.cr.savepoint():
                    metodo = (agente._eventos_escuchados() or {}).get(evento)
                    if not metodo:
                        continue
                    getattr(agente, metodo)(copy.deepcopy(datos))
                entregados.append(codigo)
            except Exception:  # noqa: BLE001 - un oyente no debe romper la operación
                _logger.exception("Agente MIGAL: el agente %s falló al procesar %s", codigo, evento)
                fallidos.append(codigo)
        res = self.env["migal.agente.tool.base"]._resultado(
            not fallidos, "ok" if not fallidos else "error", "%s %s" % (evento, definicion["nombre"]),
            "Entregado a: %s%s" % (", ".join(entregados) or "ningún agente instalado",
                                   (". Falló en: %s" % ", ".join(fallidos)) if fallidos else ""))
        modelo_origen, id_origen = {
            "EV-018": ("sale.order", datos.get("orden_id")),
            "EV-027": ("stock.picking", datos.get("recepcion_id")),
        }.get(evento, (False, False))
        if not isinstance(id_origen, int) or isinstance(id_origen, bool) or id_origen <= 0:
            modelo_origen, id_origen = False, False
        self._registrar_interno(
            "evento", "[evento] %s %s" % (evento, json.dumps(datos, ensure_ascii=False, default=str)),
            [], res, agente=definicion["emisor"], res_model=modelo_origen, res_id=id_origen,
        )
        return entregados

    # ------------------------------------------------------------------
    # Bitácora de consultas y eventos
    # ------------------------------------------------------------------
    def _registrar_interno(self, canal, texto, traza, res, agente=None, res_model=None, res_id=None):
        try:
            with self.env.cr.savepoint():
                self.sudo()._registrar(texto, canal, "reglas", traza, self.render_resultado(res),
                                       resultado="ok" if res.get("ok") else "error",
                                       session_id="%s-%s" % (canal, uuid.uuid4().hex[:8]), agente=agente,
                                       res_model=res_model, res_id=res_id)
        except Exception:  # noqa: BLE001 - la bitácora nunca interrumpe
            _logger.exception("Agente MIGAL: no se pudo registrar %s", canal)

    # ------------------------------------------------------------------
    # Asistente flotante: botones de los agentes
    # ------------------------------------------------------------------
    @api.model
    def widget_contexto(self, res_model=False, res_id=False):
        record = self.env[res_model].browse(res_id).exists() if res_model in self.env and res_id else None
        if not record:
            return super().widget_contexto(res_model, res_id)
        record.check_access("read")
        ctx = super().widget_contexto(res_model, res_id)
        pestanas_agentes = []
        for codigo, agente in self._agentes().items():
            acciones = []
            for accion in agente._acciones_widget(record) or []:
                accion = dict(accion, id="%s.%s" % (codigo, accion["id"]))
                acciones.append(accion)
            if acciones:
                pestanas_agentes.append({"id": "agente-%s" % codigo, "label": agente._agente_nombre,
                                         "icon": acciones[0].get("icon", "fa-bolt"), "acciones": acciones})
        if not pestanas_agentes:
            return ctx
        if ctx.get("pestanas"):
            ctx["pestanas"] += pestanas_agentes
            ctx["acciones"] = ctx.get("acciones", []) + [a for p in pestanas_agentes for a in p["acciones"]]
        else:
            ctx["acciones"] = ctx.get("acciones", []) + [a for p in pestanas_agentes for a in p["acciones"]]
            if res_model not in ("sale.order", "res.partner"):
                ctx["titulo"] = record.display_name
                ctx["subtitulo"] = "Esto es lo que puedo hacer aquí."
                ctx["registro"] = record.display_name
        return ctx

    @api.model
    def widget_ejecutar(self, accion, res_model=False, res_id=False, params=None):
        codigo, separador, propia = (accion or "").partition(".")
        if not separador:
            return super().widget_ejecutar(accion, res_model, res_id, params)

        agente = self._agentes().get(codigo)
        record = self.env[res_model].browse(res_id).exists() if res_model in self.env and res_id else None
        if agente is not None and record:
            record.check_access("read")
            acciones = agente._acciones_widget(record) or []
            if any(a["id"] == propia and not (a.get("abrir") or a.get("bloqueada")) for a in acciones):
                resultado = agente._widget_ejecutar(propia, record, params or {})
                if resultado is not None:
                    return resultado

        mensaje = "Esta opción no está disponible para el documento actual. Abre de nuevo el asistente desde su ficha."
        return {"ok": False, "pasos": [{"titulo": "Actualizar contexto", "detalle": mensaje, "tipo": "aviso"}],
                "final": mensaje, "avisos": []}
