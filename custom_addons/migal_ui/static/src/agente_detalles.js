/** @odoo-module **/

import { onPatched } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { AgenteMigalWidget } from "@migal_agente/agente_widget/agente_widget";

patch(AgenteMigalWidget.prototype, {
    setup() {
        super.setup();
        let ultimoResultado = null;
        onPatched(() => {
            const resultado = this.state.resultado;
            if (!resultado) {
                ultimoResultado = null;
                return;
            }
            if (this.state.ocupado || resultado === ultimoResultado) {
                return;
            }
            ultimoResultado = resultado;
            // El asistente desplaza los pasos durante la consulta. Al terminar,
            // deja el inicio del resultado a la vista para facilitar su lectura.
            requestAnimationFrame(() => {
                const cuerpo = this.cuerpo.el;
                const pasos = cuerpo?.querySelector(".o_migal_pasos");
                if (pasos && this.state.resultado === resultado) {
                    cuerpo.scrollTop += pasos.getBoundingClientRect().top - cuerpo.getBoundingClientRect().top - 12;
                }
            });
        });
    },
});
