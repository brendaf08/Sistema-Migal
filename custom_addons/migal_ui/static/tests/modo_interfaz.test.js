/** @odoo-module **/
import { test, expect } from "@odoo/hoot";
import { filtrarSecciones, menusOperativos } from "@migal_ui/modo_interfaz";

test("El menú diario conserva las siete áreas y excluye aplicaciones extra", () => {
    const allowed = [
        "migal_reportes.menu_migal_reportes_root", "sale.sale_menu_root",
        "point_of_sale.menu_point_root", "contacts.menu_contacts",
        "purchase.menu_purchase_root", "stock.menu_stock_root", "account.menu_finance",
    ].map((xmlid) => ({ xmlid }));
    const available = [...allowed, { xmlid: "base.menu_administration" }, { xmlid: "crm.crm_menu_root" }];
    expect(menusOperativos(available)).toEqual(allowed);
    expect(menusOperativos([])).toEqual([]);
});

test("La configuración se oculta sin mutar los menús autorizados", () => {
    const leaf = (xmlid) => ({ xmlid, actionID: 1, childrenTree: [] });
    const daily = leaf("sale.menu_sale_quotations");
    const config = leaf("sale.menu_sale_config");
    const finance = { xmlid: "account.menu_finance_receivables", childrenTree: [
        leaf("migal_finanzas.cartera_menu"), leaf("account.menu_finance_configuration"),
    ] };
    const original = [daily, config, finance];
    const result = filtrarSecciones(original);
    expect(result.map((m) => m.xmlid)).toEqual([daily.xmlid, finance.xmlid]);
    expect(result[1].childrenTree.map((m) => m.xmlid)).toEqual(["migal_finanzas.cartera_menu"]);
    expect(original.length).toBe(3);
    expect(finance.childrenTree.length).toBe(2);
});
