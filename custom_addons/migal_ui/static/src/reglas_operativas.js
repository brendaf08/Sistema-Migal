/** @odoo-module **/

// Política de presentación inicial. El modo avanzado conserva los controles,
// las columnas opcionales, los permisos y las acciones de Odoo sin cambios.
const LINEAS_OPERATIVAS = new Set(["sale.order.line", "purchase.order.line"]);

export function controlesOperativos(modelo, controles, avanzado) {
    if (avanzado || !LINEAS_OPERATIVAS.has(modelo)) return controles;
    return controles.filter((control) => {
        if (control.type === "button" && control.clickParams?.name === "action_add_from_catalog") return false;
        if (control.type === "create" &&
            (typeof control.context === "string" ? control.context.includes("default_display_type")
                : Boolean(control.context?.default_display_type))) return false;
        return true;
    });
}

export function columnasAutomaticas(modelo, registros, avanzado) {
    if (avanzado || !LINEAS_OPERATIVAS.has(modelo)) return {};
    const hayDescuento = registros.some((registro) => Number(registro.data.discount || 0) !== 0);
    return modelo === "purchase.order.line"
        ? { discount: hayDescuento, qty_invoiced: false, qty_received: false }
        : { discount: hayDescuento };
}
