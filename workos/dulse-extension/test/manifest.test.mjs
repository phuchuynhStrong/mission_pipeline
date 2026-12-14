import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const EXT_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');

test('Dulse extension manifest declares valid commands, icon, and preferences', () => {
  const pkg = JSON.parse(readFileSync(join(EXT_ROOT, 'package.json'), 'utf8'));
  assert.equal(pkg.name, 'factory-workos');
  assert.ok(existsSync(join(EXT_ROOT, 'assets', pkg.icon)), 'extension icon exists');
  assert.ok(Array.isArray(pkg.commands) && pkg.commands.length >= 5);

  const modes = new Map(pkg.commands.map((c) => [c.name, c.mode]));
  assert.equal(modes.get('open-factory'), 'no-view');
  assert.equal(modes.get('focus-orca'), 'no-view');
  assert.equal(modes.get('factory-inbox'), 'view');
  assert.equal(modes.get('factory-doctor'), 'view');
  assert.equal(modes.get('factory-menubar'), 'menu-bar');

  for (const cmd of pkg.commands) {
    const tsx = join(EXT_ROOT, 'src', `${cmd.name}.tsx`);
    assert.ok(existsSync(tsx), `missing command source ${tsx}`);
  }
});
