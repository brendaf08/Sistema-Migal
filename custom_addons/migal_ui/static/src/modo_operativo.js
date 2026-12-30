/** @odoo-module **/
import { useState } from "@odoo/owl";
import { useBus } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { FormController } from "@web/views/form/form_controller";
import { ListRenderer } from "@web/views/list/list_renderer";
import { X2ManyField } from "@web/views/fields/x2many/x2many_field";
import { MODO_EVENTO, modoAvanzado } from "./modo_interfaz";
import { columnasAutomaticas, controlesOperativos } from "./reglas_operativas";

function observarModo(componente) {
    componente.migalModoOperativo = useState({ avanzado: modoAvanzado() });
    useBus(componente.env.bus, MODO_EVENTO, ({ detail }) => {
        componente.migalModoOperativo.avanzado = detail;
    });
}

function esAvanzado(componente) {
    return componente.migalModoOperativo?.avanzado ?? modoAvanzado();
}

patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        observarModo(this);
    },
    get className() {
        return {
            ...super.className,
            o_migal_modo_diario: !esAvanzado(this),
            o_migal_compra_formulario: this.props.resModel === "purchase.order",
        };
    },
});

patch(ListRenderer.prototype, {
    setup() {
        super.setup(...arguments);
        observarModo(this);
    },
    // Conservar la configuración nativa, sin mutar archInfo ni preferencias.
    set controls(value) { this.migalControlesBase = value; },
    get controls() {
        return controlesOperativos(this.props.list.resModel, this.migalControlesBase || [], esAvanzado(this));
    },
    get migalColumnasAutomaticas() {
        return this.isX2Many
            ? columnasAutomaticas(this.props.list.resModel, this.props.list.records, esAvanzado(this))
            : {};
    },
    getActiveColumns() {
        const activas = super.getActiveColumns(...arguments);
        const reglas = this.migalColumnasAutomaticas;
        if (!Object.keys(reglas).length) return activas;
        return this.allColumns.filter((col) =>
            Object.hasOwn(reglas, col.name)
                ? reglas[col.name] && !this.evalColumnInvisible(col.column_invisible)
                : activas.includes(col)
        );
    },
    get optionalFieldGroups() {
        const reglas = this.migalColumnasAutomaticas;
        return super.optionalFieldGroups.map((grupo) => ({
            ...grupo,
            optionalFields: grupo.optionalFields.filter((campo) => !Object.hasOwn(reglas, campo.name)),
        })).filter((grupo) => grupo.optionalFields.length);
    },
});

patch(X2ManyField.prototype, {
    // El formulario móvil utiliza controles del kanban en lugar del list renderer.
    setup() {
        super.setup(...arguments);
        observarModo(this);
    },
    set controls(value) { this.migalControlesBase = value; },
    get controls() {
        return controlesOperativos(this.list.resModel, this.migalControlesBase || [], esAvanzado(this));
    },
});
