/** @odoo-module **/
import { Component, useEffect, useState } from '@odoo/owl';
import { Dialog } from '@web/core/dialog/dialog';
import { patch } from '@web/core/utils/patch';
import { browser } from '@web/core/browser/browser';
import { user } from '@web/core/user';
import { session } from '@web/session';
import { NavBar } from '@web/webclient/navbar/navbar';
import { useBus } from '@web/core/utils/hooks';
import { MODO_EVENTO, modoAvanzado, filtrarSecciones, menusOperativos } from './modo_interfaz';
import { appKey, normalizarMenu, agruparMenu } from './menu_organizacion';

class MigalOrganizarMenu extends Component {
    static template = 'migal_ui.OrganizarMenu';
    static components = { Dialog };
    static props = { apps: Array, layout: Object, hidden: Array, onSave: Function, close: Function };

    setup() {
        this.state = useState({ ...normalizarMenu(this.props.apps, this.props.layout), hidden: [...this.props.hidden], newSection: '', error: '' });
    }
    get grupos() {
        return agruparMenu(this.props.apps, this.state);
    }
    moverSeccion(id, delta) {
        const index = this.state.sections.findIndex((section) => section.id === id);
        const target = index + delta;
        if (target < 0 || target >= this.state.sections.length) return;
        const sections = [...this.state.sections];
        [sections[index], sections[target]] = [sections[target], sections[index]];
        this.state.sections = sections;
    }
    agregarSeccion() {
        const name = this.state.newSection.trim();
        if (!name) return;
        let number = 1;
        while (this.state.sections.some((section) => section.id === `personal-${number}`)) number++;
        this.state.sections.push({ id: `personal-${number}`, name });
        this.state.newSection = '';
    }
    quitarSeccion(id) {
        if (this.state.sections.length === 1) return;
        this.state.sections = this.state.sections.filter((section) => section.id !== id);
        const fallback = (this.state.sections.find((section) => section.id === 'extras') || this.state.sections[0]).id;
        this.state.entries = this.state.entries.map((entry) => entry.section === id ? { ...entry, section: fallback } : entry);
    }
    cambiarSeccion(key, section) {
        if (!this.state.sections.some((item) => item.id === section)) return;
        this.state.entries = this.state.entries.filter((entry) => entry.key !== key).concat({ key, section });
    }
    moverApp(key, delta) {
        const entry = this.state.entries.find((item) => item.key === key);
        const siblings = this.state.entries.filter((item) => item.section === entry.section);
        const sibling = siblings[siblings.findIndex((item) => item.key === key) + delta];
        if (!sibling) return;
        const entries = [...this.state.entries];
        const index = entries.findIndex((item) => item.key === key);
        const target = entries.findIndex((item) => item.key === sibling.key);
        [entries[index], entries[target]] = [entries[target], entries[index]];
        this.state.entries = entries;
    }
    cambiarVisible(key, visible) {
        const hidden = this.state.hidden.filter((item) => item !== key);
        this.state.hidden = visible ? hidden : [...hidden, key];
    }
    restablecer() {
        Object.assign(this.state, normalizarMenu(this.props.apps));
        this.state.error = '';
    }
    guardar() {
        const names = this.state.sections.map((section) => section.name.trim());
        if (names.some((name) => !name) || new Set(names.map((name) => name.toLocaleLowerCase())).size !== names.length) {
            this.state.error = 'Cada sección debe tener un nombre distinto y no puede quedar vacía.';
            return;
        }
        this.props.onSave(normalizarMenu(this.props.apps, this.state), [...this.state.hidden]);
        this.props.close();
    }
}

patch(NavBar.prototype, {
    setup() {
        super.setup(...arguments);
        this.migalSidebarKey = `migal.sidebar.${session.db}.${user.userId}`;
        let open = !this.ui.isSmall;
        try {
            const saved = browser.localStorage.getItem(this.migalSidebarKey);
            if (saved !== null) open = saved === '1';
        } catch { /* memoria de sesión */ }
        this.migalNavigation = useState({ open, full: modoAvanzado() });
        useBus(this.env.bus, MODO_EVENTO, ({ detail }) => {
            // El modo es presentación; no navega ni abandona un formulario en edición.
            this.currentAppSectionsExtra = [];
            this.migalNavigation.full = detail;
            this.render();
        });
        useEffect(() => { this.adapt(); }, () => [this.migalNavigation.full]);
        this.migalLayoutKey = `migal.menu.layout.${session.db}.${user.userId}`;
        let layout = {};
        try { layout = JSON.parse(browser.localStorage.getItem(this.migalLayoutKey) || '{}'); } catch { /* configuración inicial */ }
        this.migalMenu = useState({ layout: normalizarMenu(this.menuService.getApps(), layout) });
    },
    get migalSeccionesMenu() {
        const available = this.menuService.getApps();
        const apps = this.migalNavigation.full ? available : menusOperativos(available);
        return agruparMenu(apps, this.migalMenu.layout, this.migalAppsPreference.hidden);
    },
    get migalAppsVisibles() {
        return this.migalSeccionesMenu.flatMap((section) => section.apps);
    },
    get currentAppSections() {
        const sections = super.currentAppSections;
        return filtrarSecciones(sections, this.migalNavigation?.full);
    },
    // Odoo conserva este setter para otras extensiones de NavBar.
    set currentAppSections(value) { super.currentAppSections = value; },
    get migalAccesosMovil() {
        const leaves = (sections) => sections.flatMap((s) => s.childrenTree.length ? leaves(s.childrenTree) : [s]);
        return leaves(this.currentAppSections);
    },
    migalEditarAplicaciones() {
        this.migalDialog.add(MigalOrganizarMenu, {
            apps: this.menuService.getApps().map((app) => ({ id: app.id, xmlid: app.xmlid, key: appKey(app), name: app.name })),
            layout: this.migalMenu.layout,
            hidden: [...this.migalAppsPreference.hidden],
            onSave: (layout, hidden) => {
                this.migalMenu.layout = layout;
                this.migalAppsPreference.hidden = hidden;
                try {
                    browser.localStorage.setItem(this.migalLayoutKey, JSON.stringify(layout));
                    browser.localStorage.setItem(this.migalAppsPreferenceKey, JSON.stringify(hidden));
                } catch { /* Los cambios permanecen durante esta sesión. */ }
            },
        });
    },
    migalAlternarSidebar() {
        this.migalNavigation.open = !this.migalNavigation.open;
        try { browser.localStorage.setItem(this.migalSidebarKey, this.migalNavigation.open ? '1' : '0'); } catch { /* memoria de sesión */ }
    },
    migalElegirMenu(menu) {
        // La selección nativa conserva los permisos y el panel permanece abierto.
        // Abrir Pedidos al entrar a Compras en modo diario (no el menú nativo oculto).
        const destino = menu.xmlid === "purchase.menu_purchase_root" && !this.migalNavigation.full
            ? filtrarSecciones(menu.childrenTree || [])[0] || menu
            : menu;
        this.onNavBarDropdownItemSelection(destino);
        if (this.ui.isSmall && this.migalNavigation.open) this.migalAlternarSidebar();
    },
});
