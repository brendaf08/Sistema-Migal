/** @odoo-module **/

import { FormController } from "@web/views/form/form_controller";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";

patch(FormController.prototype, {
    get migalFormularioVenta() {
        return this.props.resModel === "sale.order" && !this.env.inDialog;
    },

    get migalFormularioCompra() {
        return this.props.resModel === "purchase.order" && !this.env.inDialog;
    },

    get migalBarraCotizacion() {
        const record = this.model.root;
        // Solo quitar los iconos si la cotización tiene su Guardar propio
        // y el menú de acciones permite descartar sin guardar.
        return this.migalFormularioVenta && this.canEdit &&
            !!this.props.info.actionMenus && ["draft", "sent"].includes(record.data.state) &&
            !record.data.locked;
    },

    get className() {
        return {
            ...super.className,
            o_migal_venta_formulario: this.migalFormularioVenta,
            o_migal_venta_nueva: this.migalFormularioVenta && this.model.root.isNew,
        };
    },

    getStaticActionMenuItems() {
        const items = super.getStaticActionMenuItems(...arguments);
        if (this.migalBarraCotizacion) {
            items.migalDescartarCambios = {
                sequence: 5,
                description: _t("Descartar cambios"),
                icon: "fa fa-times",
                skipSave: true,
                isAvailable: () => this.model.root.isInEdition,
                callback: () => this.discard(),
            };
        }
        return items;
    },
});
