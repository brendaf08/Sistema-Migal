/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { AgenteMigalWidget } from "@migal_agente/agente_widget/agente_widget";

patch(AgenteMigalWidget.prototype, {
    setup() {
        super.setup(...arguments);
        Object.assign(this.state, { migalTelefono: "", migalTelefonoRegistro: false, migalMasOpciones: false });
    },
    async cargarContexto() {
        const previous = this.state.migalTelefonoRegistro;
        const current = this.registroActual;
        const previousPhone = this.state.migalTelefono;
        await super.cargarContexto(...arguments);
        this.state.migalMasOpciones = false;
        this.state.migalTelefono = this.state.ctx?.migal_cotizacion_simple && previous === current.resId && current.model === "sale.order"
            ? previousPhone : (this.state.ctx?.migal_telefono || "");
        this.state.migalTelefonoRegistro = this.state.ctx?.migal_cotizacion_simple ? current.resId : false;
        this.state.pestana = "enviar";
        this.state.incluirDisp = false;
    },
    get accionesVisibles() {
        if (this.state.ctx?.migal_cotizacion_simple && !this.state.migalMasOpciones) {
            return (this.state.ctx.acciones || []).filter((a) => a.id === "procesar_cotizacion");
        }
        return super.accionesVisibles;
    },
    migalAlternarOpciones() {
        this.state.migalMasOpciones = !this.state.migalMasOpciones;
        this.state.pestana = "enviar";
    },
    async animarPasos(pasos) {
        // Los controles se ejecutan y quedan en bitácora; no retrasan el resultado.
        this.state.pasos = pasos;
        this.state.visibles = pasos.length;
        this.state.corriendo = false;
    },
    async ejecutarAccion(acc) {
        if (acc.id === "procesar_cotizacion" && this.state.ctx?.migal_cotizacion_simple) {
            if (this.formularioSinGuardar()) {
                this.state.sinGuardar = true;
                return;
            }
            return this.ejecutar(acc.id, {
                telefono: this.state.migalTelefono.trim(),
                incluir_disponibilidad: this.state.migalMasOpciones && this.state.incluirDisp,
            });
        }
        return super.ejecutarAccion(...arguments);
    },
    async registrarEnvio() {
        const wa = this.state.resultado?.whatsapp;
        if (!this.state.ctx?.migal_cotizacion_simple || !wa || wa.accion_registro) {
            return super.registrarEnvio(...arguments);
        }
        if (this.state.ocupado || this.formularioSinGuardar()) {
            return;
        }
        const { model, resId } = this.registroActual;
        if (model !== "sale.order" || Number(resId) !== Number(wa.order_id)) {
            await this.volver();
            return;
        }
        this.state.ocupado = true;
        this.state.pensando = true;
        try {
            const res = await this.orm.call("migal.agente", "widget_ejecutar", [
                "registrar_envio", model, resId, { telefono: wa.telefono, mensaje: this.state.mensajeWa },
            ]);
            await this.animarPasos(res.pasos || []);
            this.state.resultado = { ...this.state.resultado, registrado: res.registrado, final: res.final, ok: res.ok };
        } finally {
            this.state.pensando = false;
            this.state.ocupado = false;
        }
    },
});
