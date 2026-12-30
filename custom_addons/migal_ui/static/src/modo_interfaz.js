/** @odoo-module **/
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { session } from "@web/session";

export const MODO_EVENTO = "MIGAL:MODO-INTERFAZ";
const key = () => `migal.interface.mode.v2.${session.db}.${user.userId}`;
let fallback = false;
let storageUnavailable = false;

export function modoAvanzado() {
    if (storageUnavailable) return fallback;
    try { return browser.localStorage.getItem(key()) === "advanced"; }
    catch { storageUnavailable = true; return fallback; }
}

function cambiarModo(env) {
    const avanzado = !modoAvanzado();
    fallback = avanzado;
    try { browser.localStorage.setItem(key(), avanzado ? "advanced" : "daily"); }
    catch { storageUnavailable = true; /* Mantener la selección durante la sesión. */ }
    env.bus.trigger(MODO_EVENTO, avanzado);
}

// Solo cambia la presentación de los menús ya autorizados por Odoo.
// Los XMLID no dependen del idioma ni alteran grupos, acciones o permisos.
const DAILY_APPS = new Set([
    "migal_reportes.menu_migal_reportes_root", "sale.sale_menu_root",
    "point_of_sale.menu_point_root", "contacts.menu_contacts",
    "purchase.menu_purchase_root", "stock.menu_stock_root", "account.menu_finance",
]);

const ADVANCED_MENUS = new Set([
    "sale.menu_sale_config",
    "purchase.menu_purchase_config", "purchase.purchase_report_main",
    "stock.menu_stock_config_settings", "stock.menu_warehouse_report",
    "contacts.res_partner_menu_config",
    "point_of_sale.menu_point_config_product", "point_of_sale.menu_point_rep",
    "account.menu_finance_configuration", "account.account_audit_menu",
    "account.menu_finance_reports",
]);

// Estos accesos usan las mismas tablas y permisos nativos; son solo vistas iniciales.
const DAILY_ONLY_MENUS = new Set([
    "migal_ui.compra_pedidos_diarios_menu",
    "migal_ui.compra_recepciones_diarias_menu",
]);

export function menusOperativos(apps) {
    return apps.filter((app) => DAILY_APPS.has(app.xmlid));
}

export function filtrarSecciones(sections, avanzado = false) {
    const compras = sections.some((menu) => DAILY_ONLY_MENUS.has(menu.xmlid));
    return sections.filter((menu) => {
        if (avanzado) return !DAILY_ONLY_MENUS.has(menu.xmlid);
        if (compras) return DAILY_ONLY_MENUS.has(menu.xmlid);
        return !ADVANCED_MENUS.has(menu.xmlid);
    }).flatMap((menu) => {
        const children = filtrarSecciones(menu.childrenTree || [], avanzado);
        // Un grupo sin hijos y sin acción no debe quedar como entrada vacía.
        if (menu.childrenTree?.length && !children.length && !menu.actionID) return [];
        return [{ ...menu, childrenTree: children }];
    });
}

registry.category("user_menuitems").add("migal_interface_mode", (env) => ({
    type: "item",
    id: "migal_interface_mode",
    description: modoAvanzado() ? "Volver al modo diario" : "Activar modo avanzado",
    callback: () => cambiarModo(env),
    sequence: 55,
}));
