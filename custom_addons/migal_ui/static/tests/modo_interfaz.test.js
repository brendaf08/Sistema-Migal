/** @odoo-module **/
import { test, expect } from "@odoo/hoot";
import { columnasAutomaticas, controlesOperativos } from "@migal_ui/reglas_operativas";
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

test("Compras tiene únicamente Pedidos y Recepciones en modo diario", () => {
    const leaf = (xmlid) => ({ xmlid, actionID: 1, childrenTree: [] });
    const pedidos = leaf("migal_ui.compra_pedidos_diarios_menu");
    const recepciones = leaf("migal_ui.compra_recepciones_diarias_menu");
    const original = [leaf("purchase.menu_procurement_management"),
        leaf("purchase.menu_purchase_products"), pedidos, recepciones];
    expect(filtrarSecciones(original)).toEqual([pedidos, recepciones]);
    expect(filtrarSecciones(original, true)).toEqual(original.slice(0, 2));
});

test("La columna de descuento aparece solo cuando algún producto tiene descuento", () => {
    const registros = [{ data: { discount: 0 } }, { data: { discount: 0 } }];
    expect(columnasAutomaticas("sale.order.line", registros, false)).toEqual({ discount: false });
    registros[1].data.discount = 10;
    expect(columnasAutomaticas("sale.order.line", registros, false)).toEqual({ discount: true });
    expect(columnasAutomaticas("sale.order.line", registros, true)).toEqual({});
    expect(columnasAutomaticas("purchase.order.line", registros, false)).toEqual({ discount: true, qty_invoiced: false });
    expect(columnasAutomaticas("stock.move", registros, false)).toEqual({});
});

test("Controles de catálogo y anotaciones siguen disponibles en avanzado", () => {
    const add = { type: "create", context: "{}" };
    const note = { type: "create", context: "{'default_display_type': 'line_note'}" };
    const catalog = { type: "button", clickParams: { name: "action_add_from_catalog" } };
    const original = [add, note, catalog];
    expect(controlesOperativos("sale.order.line", original, false)).toEqual([add]);
    expect(controlesOperativos("sale.order.line", original, true)).toEqual(original);
    expect(controlesOperativos("stock.move", original, false)).toEqual(original);
});
