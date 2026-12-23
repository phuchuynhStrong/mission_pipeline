import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { STATIONS } from '../lib/items.mjs';

const read = (p) => readFileSync(new URL(p, import.meta.url), 'utf8');
const html = read('../public/index.html');

// The text rules are plain functions inside the page script: run that block alone.
const from = html.indexOf('// ---------- early choices (pure text rules');
const to = html.indexOf('// ---------- end of early choices text rules');
assert.ok(from > 0 && to > from);
const { choicesOf, pickedFrom, withChoice, KEEP_CHOICES } = new Function(
  html.slice(from, to) + '; return { choicesOf, pickedFrom, withChoice, KEEP_CHOICES };')();
const choices = [
  { id: 'A2', topic: 'Buttons', marked: 'Add to a More menu', others: ['Leave out'] },
  { id: 'A5', topic: 'Summary', marked: 'Above', others: ['In a column'] },
];

test('a pick adds one line, the marked answer takes it away, own words stay', () => {
  let t = withChoice(choices, 'as the web does', 'A5', 'In a column');
  assert.equal(t, 'A5: In a column\nas the web does');
  t = withChoice(choices, t, 'A2', 'Leave out');
  assert.equal(t, 'A2: Leave out\nA5: In a column\nas the web does');
  assert.deepEqual(pickedFrom(choices, t).picked, { A2: 'Leave out', A5: 'In a column' });
  t = withChoice(choices, withChoice(choices, t, 'A5', 'Above'), 'A2', 'Add to a More menu');
  assert.equal(t, 'as the web does');
  assert.equal(withChoice(choices, KEEP_CHOICES, 'A2', 'Add to a More menu'), '');
});

test('only a card with choices is an early choices card', () => {
  assert.equal(choicesOf({ choices }).length, 2);
  assert.equal(choicesOf({}).length, 0);
  assert.equal(choicesOf({ choices: [{ id: 'A1' }, null] }).length, 0);
});

test('page, server and script know the station, and use the same words', () => {
  assert.ok(STATIONS.includes('early_choices'));
  assert.ok(STATIONS.includes('bench'));
  assert.match(html, /early_choices: "Early choices"/);
  const py = /STATIONS = \[([^\]]+)\]/.exec(read('../../scripts/state.py'))[1];
  assert.deepEqual([...py.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]), STATIONS);
  assert.ok(read('../../scripts/flow_rules.py').includes('KEEP = "' + KEEP_CHOICES + '"'));
  assert.ok(read('../../mobile/lib/models/fleet_models.dart').includes("'" + KEEP_CHOICES + "'"));
});
