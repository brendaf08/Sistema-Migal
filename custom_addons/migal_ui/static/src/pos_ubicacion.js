/** @odoo-module **/

import { ProductCard } from "@point_of_sale/app/components/product_card/product_card";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { patch } from "@web/core/utils/patch";

patch(ProductCard.prototype, {
    setup() {
        super.setup(...arguments);
        this.migalPos = usePos();
    },

    get migalUbicacion() {
        return this.props.product?.product_tmpl_id || this.props.product || {};
    },

    get migalDetalle() {
        const product = this.props.product || {};
        const template = this.migalUbicacion;
        const order = this.migalPos?.getOrder?.();
        const config = this.migalPos?.config || {};
        const opts = {
            overridedValues: {
                pricelist: order?.pricelist_id || config.pricelist_id || false,
                fiscalPosition: order?.fiscal_position_id || false,
            },
        };
        const variants = template.product_variant_ids || [];
        const reference = product.product_tmpl_id ? product : variants.length === 1 ? variants[0] : template;
        const configurable = !product.product_tmpl_id &&
            (Boolean(template.attribute_line_ids?.length) || variants.length > 1 || template.type === "combo");
        let price = "";
        try {
            const details = template.type === "combo"
                ? template.getComboTaxDetails(opts)
                : reference.getTaxDetails(opts);
            const value = config.iface_tax_included === "total"
                ? details?.total_included
                : details?.total_excluded;
            if (Number.isFinite(value)) {
                price = this.env.utils.formatCurrency(value);
            }
        } catch {
            // Una combinación sin configurar no debe bloquear la caja.
        }
        const detalle = {
            name: this.props.name || product.display_name || "",
            price,
            priceLabel: configurable ? "Precio orientativo" : "Precio unitario",
            location: template.migal_mueble_etiqueta || "Sin ubicación asignada",
        };
        // OWL resuelve JSON como variable del contexto, no como global.
        return { ...detalle, tooltip: JSON.stringify(detalle) };
    },

});
