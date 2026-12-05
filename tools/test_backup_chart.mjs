import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const tmp = join(root, '.tmp');
mkdirSync(tmp, { recursive: true });
const run = mkdtempSync(join(tmp, 'backup-compat-'));

function npm(...args) {
  // Invoke npm's JS entrypoint directly so Windows doesn't need a nested shell.
  const result = spawnSync(process.execPath, [process.env.npm_execpath, 'run', ...args], { cwd: root, stdio: 'inherit' });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}

npm('test', '--', '--basetemp', join(run, 'pytest'), ...[
  'vault_backups', 'living_package', 'overview', 'personal_finance',
].map(name => `backend/tests/test_${name}.py`));
npm('test:ui');
