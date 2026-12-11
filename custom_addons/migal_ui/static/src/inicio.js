/** @odoo-module **/
import { Component, onWillStart, useState } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { useService } from '@web/core/utils/hooks';
import { user } from '@web/core/user';

export class InicioMigal extends Component {
    static template = 'migal_ui.Inicio';
    static props = ['*'];
    setup() {
        this.orm = useService('orm');
        this.action = useService('action');
        this.state = useState({ tasks: [], pending: [], loading: true, error: false });
        onWillStart(() => this.load());
    }
    async load() {
        this.state.loading = true;
        this.state.error = false;
        const [ventas, almacen, compras, finanzas, pos] = await Promise.all([
            user.hasGroup('sales_team.group_sale_salesman'), user.hasGroup('stock.group_stock_user'),
            user.hasGroup('purchase.group_purchase_user'), user.hasGroup('account.group_account_invoice'),
            user.hasGroup('point_of_sale.group_pos_user'),
        ]);
        const tasks = [];
        const pending = [];
        const link = (title, model, domain = [], extra = {}) => ({title, model, domain, ...extra});
        const addPending = (title, model, domain) => pending.push(link(title, model, domain, {total: null}));
        if (ventas || pos) {
            const links = [];
            if (ventas) {
                links.push(link('Nueva cotización', 'sale.order', [], {create: true}),
                    link('Continuar una venta', 'sale.order'), link('Clientes', 'res.partner'));
                addPending('Cotizaciones abiertas', 'sale.order', [['state','in',['draft','sent']]]);
                addPending('Solicitudes por confirmar', 'sale.order.request', [['state','=','approved']]);
            }
            if (pos) links.push(link('Abrir mostrador', 'pos.config', [], {kanban: true}));
            tasks.push({title: 'Vender o cotizar', description: 'Venta rápida, propuesta o pedido existente.', icon: 'fa-shopping-cart', links});
        }
        if (compras) {
            tasks.push({title: 'Comprar mercadería', description: 'Preparar una compra y seguir al proveedor.', icon: 'fa-cubes', links: [
                link('Nueva compra', 'purchase.order', [], {create: true}), link('Continuar una compra', 'purchase.order')]});
            addPending('Compras por confirmar', 'purchase.order', [['state','in',['draft','sent','to approve']]]);
        }
        if (almacen) {
            const incoming = [['picking_type_code','=','incoming'],['state','not in',['done','cancel']]];
            const outgoing = [['picking_type_code','=','outgoing'],['state','not in',['done','cancel']]];
            tasks.push({title: 'Recibir o entregar', description: 'Registrar únicamente la cantidad que llegó o salió.', icon: 'fa-truck', links: [
                link('Recibir mercadería', 'stock.picking', incoming), link('Preparar una entrega', 'stock.picking', outgoing),
                link('Consultar existencias', 'product.product', [['is_storable','=',true]])]});
            addPending('Recepciones pendientes', 'stock.picking', incoming);
            addPending('Entregas pendientes', 'stock.picking', outgoing);
        }
        if (finanzas) {
            tasks.push({title: 'Cobrar o pagar', description: 'Busca la operación para registrar el dinero una sola vez.', icon: 'fa-money', links: [
                link('Buscar venta para cobrar', 'sale.order', [['state','=','sale']]),
                link('Buscar compra para pagar', 'purchase.order', [['state','in',['purchase','done']]]),
                link('Revisar movimientos de dinero', 'account.payment')]});
        }
        if (ventas) addPending('Solicitudes en revisión', 'sale.order.request', [['state','=','pending_approval']]);
        this.state.tasks = tasks;
        this.state.pending = pending;
        await Promise.all(pending.map(async (item) => {
            try { item.total = await this.orm.searchCount(item.model, item.domain); }
            catch { this.state.error = true; }
        }));
        this.state.loading = false;
    }
    open(item) {
        return this.action.doAction({type: 'ir.actions.act_window', name: item.title, res_model: item.model,
            views: item.create ? [[false, 'form']] : [[false, item.kanban ? 'kanban' : 'list'], [false, 'form']],
            domain: item.domain, target: 'current', context: {search_default_my_quotation: 0}});
    }
}
registry.category('actions').add('migal_ui.inicio', InicioMigal);
