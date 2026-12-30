/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { browser } from "@web/core/browser/browser";
import { patch } from "@web/core/utils/patch";
import { useBus } from "@web/core/utils/hooks";
import { MODO_EVENTO, modoAvanzado } from "./modo_interfaz";
import { ControlPanel } from "@web/search/control_panel/control_panel";

class MigalConfigurarVistas extends Component {
    static template = "migal_ui.ConfigurarVistas";
    static components = { Dialog };
    static props = { views: Array, preference: Object, onSave: Function, close: Function };

    setup() {
        this.state = useState({
            default: this.props.preference.default,
            hidden: [...this.props.preference.hidden],
            saving: false,
        });
    }

    cambiarVisible(type, visible) {
        if (type === this.state.default) {
            return;
        }
        const hidden = this.state.hidden.filter((mode) => mode !== type);
        this.state.hidden = visible ? hidden : [...hidden, type];
    }

    cambiarInicial(type) {
        this.state.default = type;
        this.state.hidden = this.state.hidden.filter((mode) => mode !== type);
    }

    async guardar() {
        this.state.saving = true;
        try {
            await this.props.onSave({ default: this.state.default, hidden: [...this.state.hidden] });
            this.props.close();
        } finally {
            this.state.saving = false;
        }
    }
}

patch(ControlPanel.prototype, {
    setup() {
        super.setup(...arguments);
        this.migalModo = useState({ avanzado: modoAvanzado() });
        useBus(this.env.bus, MODO_EVENTO, ({ detail }) => {
            this.migalModo.avanzado = detail;
        });
        const entries = this.env.config.viewSwitcherEntries || [];
        this.migalViews = useState({
            default: entries.find((view) => view.type === "list")?.type || entries[0]?.type,
            hidden: [],
        });
        onWillStart(async () => {
            if (this.env.config.actionId && entries.length > 1) {
                const preference = await this.orm.call("ir.actions.act_window", "migal_configuracion_vistas", [[this.env.config.actionId]]);
                Object.assign(this.migalViews, preference);
            }
        });
    },

    get migalVistaPrincipal() {
        const entries = this.env.config.viewSwitcherEntries || [];
        return entries.find((view) => view.type === this.migalViews.default) || entries[0];
    },

    get migalOtrasVistas() {
        const primary = this.migalVistaPrincipal;
        return (this.env.config.viewSwitcherEntries || []).filter(
            (view) => view.type !== primary?.type && (!this.migalViews.hidden.includes(view.type) || view.active)
        );
    },

    migalPersonalizarVistas() {
        this.dialogService.add(MigalConfigurarVistas, {
            views: (this.env.config.viewSwitcherEntries || []).map(({ type, name }) => ({ type, name })),
            preference: { default: this.migalVistaPrincipal.type, hidden: [...this.migalViews.hidden] },
            onSave: async (preference) => {
                await this.orm.call("ir.actions.act_window", "migal_guardar_vistas", [
                    [this.env.config.actionId], preference.default, preference.hidden,
                ]);
                // Recargar también descarta las acciones que Odoo tenía en caché.
                const url = new URL(browser.location.href);
                url.searchParams.set("view_type", preference.default);
                browser.location.assign(url.href);
            },
        });
    },
});
