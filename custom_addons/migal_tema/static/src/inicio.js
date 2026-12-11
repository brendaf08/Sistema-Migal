/** @odoo-module **/
import { onWillStart, useState } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { user } from '@web/core/user';
import { deserializeDateTime } from '@web/core/l10n/dates';
import { formatMonetary } from '@web/views/fields/formatters';
import '@migal_ui/inicio';

const acciones = registry.category('actions');
// La pantalla original conserva la carga de contadores y los permisos; aquí
// solo se agrupan por etapas y se añade la lista de documentos por revisar.
const InicioBase = acciones.get('migal_ui.inicio');

const FLUJOS = [
    { id: 'ventas', nombre: 'Ventas', detalle: 'De la cotización a la entrega',
      etapas: ['Cotizaciones abiertas', 'Solicitudes en revisión', 'Solicitudes por confirmar', 'Por aprobar', 'Por confirmar', 'Órdenes confirmadas', 'Entregas pendientes'] },
    { id: 'compras', nombre: 'Compras', detalle: 'Del pedido al almacén',
      etapas: ['Compras por confirmar', 'Recepciones pendientes'] },
    { id: 'finanzas', nombre: 'Finanzas', detalle: 'Cobros y pagos registrados',
      etapas: ['Cobros registrados', 'Pagos a proveedores'] },
];
const ESPERAN_ACCION = new Set([
    'Cotizaciones abiertas', 'Solicitudes en revisión', 'Solicitudes por confirmar', 'Por aprobar', 'Por confirmar', 'Entregas pendientes',
    'Compras por confirmar', 'Recepciones pendientes',
]);

export class InicioPlano extends InicioBase {
    static template = 'migal_tema.Inicio';

    setup() {
        super.setup();
        this.tema = useState({ filas: [], puedeCotizar: false });
        onWillStart(async () => {
            const [ventas, almacen, finanzas] = await Promise.all([
                user.hasGroup('sales_team.group_sale_salesman'),
                user.hasGroup('stock.group_stock_user'),
                user.hasGroup('account.group_account_invoice'),
            ]);
            this.tema.puedeCotizar = ventas;
            const consultas = [];
            if (finanzas) consultas.push(this.facturasEnBorrador());
            if (almacen) consultas.push(this.movimientosPendientes());
            const resultados = await Promise.all(consultas);
            this.tema.filas = resultados.flat();
        });
    }

    async facturasEnBorrador() {
        try {
            const facturas = await this.orm.searchRead('account.move',
                [['move_type', '=', 'in_invoice'], ['state', '=', 'draft']],
                ['name', 'ref', 'partner_id', 'amount_total', 'currency_id'],
                { limit: 3, order: 'create_date desc' });
            return facturas.map((f) => ({
                clave: `account.move-${f.id}`, modelo: 'account.move', id: f.id,
                numero: f.ref || (f.name && f.name !== '/' ? f.name : 'Sin número'),
                tercero: f.partner_id ? f.partner_id[1] : 'Sin proveedor',
                etiqueta: 'Factura en borrador', atrasada: false,
                valor: formatMonetary(f.amount_total, { currencyId: f.currency_id && f.currency_id[0] }),
            }));
        } catch {
            this.state.error = true;
            return [];
        }
    }

    async movimientosPendientes() {
        try {
            const movimientos = await this.orm.searchRead('stock.picking',
                [['picking_type_code', 'in', ['incoming', 'outgoing']], ['state', 'not in', ['done', 'cancel']]],
                ['name', 'partner_id', 'scheduled_date', 'picking_type_code'],
                { limit: 5, order: 'scheduled_date asc' });
            const hoy = luxon.DateTime.now().startOf('day');
            return movimientos.map((m) => {
                const fecha = m.scheduled_date ? deserializeDateTime(m.scheduled_date) : null;
                const atrasada = Boolean(fecha && fecha < hoy);
                const accion = m.picking_type_code === 'incoming' ? 'Por recibir' : 'Por entregar';
                return {
                    clave: `stock.picking-${m.id}`, modelo: 'stock.picking', id: m.id,
                    numero: m.name,
                    tercero: m.partner_id ? m.partner_id[1] : 'Sin contacto',
                    etiqueta: atrasada ? `${accion}, atrasada` : accion, atrasada,
                    valor: fecha ? fecha.toFormat('dd/MM/yyyy') : '',
                };
            });
        } catch {
            this.state.error = true;
            return [];
        }
    }

    get tarjetas() {
        // La pantalla actual separa accesos (tasks) y contadores (pending).
        // cards conserva compatibilidad con la versión anterior de migal_ui.
        return this.state.pending ?? this.state.cards ?? [];
    }

    get flujos() {
        const restantes = new Map(this.tarjetas.map((card) => [card.title, card]));
        const flujos = FLUJOS.map((flujo) => ({
            ...flujo,
            cards: flujo.etapas.map((titulo) => {
                const card = restantes.get(titulo);
                restantes.delete(titulo);
                return card;
            }).filter(Boolean),
        }));
        // Un contador nuevo en migal_ui se muestra aunque no tenga etapa asignada.
        flujos.push({ id: 'otros', nombre: 'Otros', detalle: 'Más pendientes', cards: [...restantes.values()] });
        return flujos.filter((flujo) => flujo.cards.length);
    }

    get resumen() {
        const fecha = new Intl.DateTimeFormat('es-PE', { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date());
        const total = this.tarjetas
            .filter((card) => ESPERAN_ACCION.has(card.title))
            .reduce((suma, card) => suma + (card.total || 0), 0);
        const pendiente = total === 1 ? 'Hay 1 documento esperando una acción.'
            : total ? `Hay ${total} documentos esperando una acción.`
            : 'No hay documentos esperando una acción.';
        return `${fecha.charAt(0).toUpperCase()}${fecha.slice(1)}. ${pendiente}`;
    }

    abrirFila(fila) {
        this.action.doAction({
            type: 'ir.actions.act_window', res_model: fila.modelo, res_id: fila.id,
            views: [[false, 'form']], target: 'current',
        });
    }

    nuevaCotizacion() {
        this.action.doAction({
            type: 'ir.actions.act_window', name: 'Nueva cotización', res_model: 'sale.order',
            views: [[false, 'form']], target: 'current',
        });
    }
}

acciones.add('migal_ui.inicio', InicioPlano, { force: true });
