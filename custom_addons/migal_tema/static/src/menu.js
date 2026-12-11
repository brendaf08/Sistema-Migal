/** @odoo-module **/
import { patch } from '@web/core/utils/patch';
import { NavBar } from '@web/webclient/navbar/navbar';
import '@migal_ui/navegacion';

// Icono y área de cada aplicación del menú lateral.
const ICONOS = {
    'migal_reportes.menu_migal_reportes_root': ['fa-home', 'inicio'],
    'contacts.menu_contacts': ['fa-users', 'ventas'],
    'crm.crm_menu_root': ['fa-handshake-o', 'ventas'],
    'sale.sale_menu_root': ['fa-shopping-cart', 'ventas'],
    'point_of_sale.menu_point_root': ['fa-calculator', 'ventas'],
    'purchase.menu_purchase_root': ['fa-shopping-bag', 'compras'],
    'stock.menu_stock_root': ['fa-cubes', 'almacen'],
    'account.menu_finance': ['fa-money', 'finanzas'],
    'migal_ui.reportes_menu_root': ['fa-line-chart', 'otros'],
    'spreadsheet_dashboard.spreadsheet_dashboard_menu_root': ['fa-pie-chart', 'otros'],
    'mail.menu_root_discuss': ['fa-comments', 'otros'],
    'calendar.mail_menu_calendar': ['fa-calendar', 'otros'],
    'migal_agente.menu_migal_agente_root': ['fa-magic', 'otros'],
    'utm.menu_link_tracker_root': ['fa-link', 'otros'],
    'base.menu_management': ['fa-th-large', 'otros'],
    'base.menu_administration': ['fa-cog', 'otros'],
    'base.menu_tests': ['fa-flask', 'otros'],
};

const esPantallaPequena = () => window.matchMedia('(max-width: 767px)').matches;

patch(NavBar.prototype, {
    setup() {
        super.setup(...arguments);
        // En un celular la página abre con el menú cerrado.
        if (esPantallaPequena()) this.migalNavigation.open = false;
    },
    migalIcono(app) {
        const [icono, area] = ICONOS[app.xmlid] || ['fa-folder-o', 'otros'];
        return { icono, area };
    },
    migalElegirMenu(menu) {
        super.migalElegirMenu(menu);
        // En pantallas pequeñas el menú cubre el contenido; se cierra al elegir.
        if (esPantallaPequena()) this.migalNavigation.open = false;
    },
});
