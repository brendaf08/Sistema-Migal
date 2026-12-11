// Regresión de los getters del inicio sin navegador: node custom_addons/migal_tema/tests/inicio.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

const ruta = process.argv[2] || resolve(dirname(fileURLToPath(import.meta.url)), '../static/src/inicio.js');
const fuente = readFileSync(ruta, 'utf8').replace(/^import .*;\r?\n/gm, '').replace('export class InicioPlano', 'class InicioPlano');
const registro = { get: () => class {}, add: () => {} };
const contexto = { registry: { category: () => registro }, Intl, Date };
vm.runInNewContext(fuente + '\nglobalThis.InicioPlano = InicioPlano;', contexto);
const inicio = (state) => Object.assign(Object.create(contexto.InicioPlano.prototype), { state });
const pendiente = { title: 'Solicitudes por confirmar', total: 2, model: 'sale.order.request', domain: [['state', '=', 'approved']] };
const actual = inicio({ pending: [pendiente, { title: 'Solicitudes en revisión', total: 1 }], tasks: [] });
assert.equal(actual.flujos[0].id, 'ventas');
assert.equal(actual.flujos[0].cards[0], actual.state.pending[1]);
assert.equal(actual.flujos[0].cards[1], pendiente);
assert.match(actual.resumen, /Hay 3 documentos esperando una acción/);
const anterior = inicio({ cards: [{ title: 'Por confirmar', total: 1 }] });
assert.equal(anterior.flujos[0].id, 'ventas');
assert.match(anterior.resumen, /Hay 1 documento esperando una acción/);
const vacio = inicio({ pending: [], cards: [{ title: 'Por confirmar', total: 99 }] });
assert.equal(vacio.flujos.length, 0);
assert.match(vacio.resumen, /No hay documentos esperando una acción/);
const nuevo = inicio({ pending: [{ title: 'Pendiente nuevo', total: 4 }] });
assert.equal(nuevo.flujos[0].id, 'otros');
assert.equal(nuevo.flujos[0].cards[0].total, 4);
console.log('OK: inicio actual, inicio anterior, rol sin contadores y contador nuevo.');
