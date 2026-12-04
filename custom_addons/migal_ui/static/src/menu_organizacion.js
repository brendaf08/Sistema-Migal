/** @odoo-module **/

export const appKey = (app) => app.xmlid || String(app.id);

const DEFAULT_SECTIONS = [
    { id: "inicio", name: "Inicio" },
    { id: "ventas", name: "Ventas" },
    { id: "compras", name: "Compras" },
    { id: "almacen", name: "Almacén" },
    { id: "finanzas", name: "Finanzas" },
    { id: "extras", name: "Extras" },
    { id: "sistema", name: "Sistema" },
];

function defaultSection(app) {
    const key = appKey(app);
    if (key === "migal_reportes.menu_migal_reportes_root") return "inicio";
    if (/^(sale|crm|contacts|point_of_sale)\./.test(key)) return "ventas";
    if (key.startsWith("purchase.")) return "compras";
    if (key.startsWith("stock.")) return "almacen";
    if (key.startsWith("account.")) return "finanzas";
    if (["base.menu_administration", "base.menu_management"].includes(key)) return "sistema";
    return "extras";
}

// Incorporar aplicaciones nuevas sin duplicar entradas ni recuperar permisos ausentes.
export function normalizarMenu(apps, saved = {}) {
    const sections = [];
    for (const section of Array.isArray(saved?.sections) ? saved.sections : DEFAULT_SECTIONS) {
        if (typeof section?.id === "string" && typeof section.name === "string" && section.name.trim() && !sections.some((s) => s.id === section.id)) {
            sections.push({ id: section.id, name: section.name.trim() });
        }
    }
    if (!sections.length) sections.push(...DEFAULT_SECTIONS.map((section) => ({ ...section })));
    const available = new Map(apps.map((app) => [appKey(app), app]));
    const entries = [];
    for (const entry of Array.isArray(saved?.entries) ? saved.entries : []) {
        if (available.has(entry?.key) && sections.some((section) => section.id === entry.section) && !entries.some((item) => item.key === entry.key)) {
            entries.push({ key: entry.key, section: entry.section });
        }
    }
    for (const app of apps) {
        const key = appKey(app);
        if (!entries.some((entry) => entry.key === key)) {
            const section = defaultSection(app);
            entries.push({ key, section: sections.some((item) => item.id === section) ? section : (sections.find((item) => item.id === "extras") || sections.at(-1)).id });
        }
    }
    return { sections, entries };
}

export function agruparMenu(apps, layout, hidden = []) {
    const normalized = normalizarMenu(apps, layout);
    const available = new Map(apps.map((app) => [appKey(app), app]));
    return normalized.sections.map((section) => ({
        ...section,
        apps: normalized.entries.filter((entry) => entry.section === section.id && !hidden.includes(entry.key)).map((entry) => ({ ...available.get(entry.key), key: entry.key, section: entry.section })),
    })).filter((section) => section.apps.length);
}
