/** @odoo-module **/
import { Component, onWillStart, useState } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { useService } from '@web/core/utils/hooks';
import { user } from '@web/core/user';

class InicioMigal extends Component {
    static template = 'migal_ui.Inicio';
    static props = ['*'];
    setup() {
        this.orm = useService('orm');
        this.action = useService('action');
        this.state = useState({ cards: [], error: false });
        onWillStart(async () => {
            const [ventas, almacen, compras, finanzas] = await Promise.all([
                user.hasGroup('sales_team.group_sale_salesman'), user.hasGroup('stock.group_stock_user'),
                user.hasGroup('purchase.group_purchase_user'), user.hasGroup('account.group_account_invoice'),
            ]);
            const cards = [];
            const add = (title, description, model, domain, icon) => cards.push({title, description, model, domain, icon, total: null});
            if (ventas) {
                add('Cotizaciones abiertas', 'Preparar y dar seguimiento a propuestas.', 'sale.order', [['state','in',['draft','sent']]], 'fa-file-text-o');
                add('Por aprobar', 'Solicitudes que esperan revisión interna.', 'sale.order.request', [['state','=','pending_approval']], 'fa-clock-o');
                add('Por confirmar', 'Solicitud aprobada; falta confirmar la venta.', 'sale.order.request', [['state','=','approved']], 'fa-check-square-o');
                add('Órdenes confirmadas', 'Continuar con entrega y seguimiento.', 'sale.order', [['state','=','sale']], 'fa-shopping-cart');
            }
            if (almacen) {
                add('Recepciones pendientes', 'Registrar cantidades recibidas del proveedor.', 'stock.picking', [['picking_type_code','=','incoming'],['state','not in',['done','cancel']]], 'fa-sign-in');
                add('Entregas pendientes', 'Preparar y validar la entrega efectiva.', 'stock.picking', [['picking_type_code','=','outgoing'],['state','not in',['done','cancel']]], 'fa-truck');
            }
            if (compras) add('Compras por confirmar', 'Revisar propuestas antes de comprometer una compra.', 'purchase.order', [['state','in',['draft','sent','to approve']]], 'fa-cubes');
            if (finanzas) {
                add('Cobros registrados', 'Consultar pagos y su aplicación comercial.', 'account.payment', [['payment_type','=','inbound'],['partner_type','=','customer']], 'fa-money');
                add('Pagos a proveedores', 'Consultar salidas registradas.', 'account.payment', [['payment_type','=','outbound'],['partner_type','=','supplier']], 'fa-credit-card');
            }
            this.state.cards = cards;
            await Promise.all(this.state.cards.map(async (card) => {
                try { card.total = await this.orm.searchCount(card.model, card.domain); }
                catch { this.state.error = true; }
            }));
        });
    }
    open(card) {
        this.action.doAction({type: 'ir.actions.act_window', name: card.title, res_model: card.model,
            views: [[false, 'list'], [false, 'form']], domain: card.domain, target: 'current'});
    }
}
registry.category('actions').add('migal_ui.inicio', InicioMigal);
