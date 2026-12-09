import assert from 'node:assert/strict';
import test from 'node:test';
import {termRange} from './src/term-locate.js';

const yaml = `version: 1
models:
  ventas:
    dataset: ventas
    time_dimension: fecha
    dimensions:
      región:
        column: región
      "canal de venta":
        column: canal
    metrics:
      importe: SUM(importe)
      región_count:
        expr: COUNT(DISTINCT región)
  stock:
    dataset: stock
    metrics:
      importe: SUM(valor)
`;
const lineOf = (r) => yaml.slice(r[0], r[1]);

test('each role finds its own line inside its own model', () => {
  assert.equal(lineOf(termRange(yaml, 'ventas', 'model', 'ventas')), '  ventas:');
  assert.equal(lineOf(termRange(yaml, 'ventas', 'dimension', 'región')), '      región:');
  assert.equal(lineOf(termRange(yaml, 'ventas', 'dimension', 'canal de venta')), '      "canal de venta":');
  assert.equal(lineOf(termRange(yaml, 'ventas', 'metric', 'importe')), '      importe: SUM(importe)');
  assert.equal(lineOf(termRange(yaml, 'stock', 'metric', 'importe')), '      importe: SUM(valor)');
  assert.equal(lineOf(termRange(yaml, 'ventas', 'time_dimension', 'fecha')), '    time_dimension: fecha');
});

test('a nested key or a missing term is not mistaken for a member', () => {
  assert.equal(termRange(yaml, 'ventas', 'dimension', 'column'), null);
  assert.equal(termRange(yaml, 'ventas', 'metric', 'región'), null);
  assert.equal(termRange(yaml, 'nada', 'model', 'nada'), null);
  assert.equal(termRange('', 'ventas', 'model', 'ventas'), null);
  const crlf = yaml.replaceAll('\n', '\r\n');
  const r = termRange(crlf, 'ventas', 'metric', 'importe');
  assert.equal(crlf.slice(r[0], r[1]), '      importe: SUM(importe)');
});
