import { readFileSync, writeFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

const projectLicense = readFileSync('LICENSE', 'utf8');
const packages = { react: '19.3.0', 'react-dom': '19.3.0', scheduler: '0.28.0' };
const sections = Object.entries(packages).map(([name, version]) => {
  const pkg = JSON.parse(readFileSync(`node_modules/${name}/package.json`, 'utf8'));
  if (pkg.version !== version || pkg.license !== 'MIT') throw new Error(`Unreviewed dependency: ${name}`);
  return `${name} ${version}\n${readFileSync(`node_modules/${name}/LICENSE`, 'utf8').trim()}\n`;
});
const sidebar = 'React Bits BranchedMenu · source revision d9085a5d6cb62a1c7512d8fa05a4f966736b575c\n'
  + 'https://github.com/DavidHDev/react-bits/tree/d9085a5d6cb62a1c7512d8fa05a4f966736b575c\n'
  + 'Adapted for controlled FC page/section navigation, keyboard buttons, reduced motion and desktop layout. No Hugeicons dependency.\n'
  + readFileSync('public/REACT-BITS-LICENSE.txt', 'utf8').trim() + '\n';
if (!sidebar.includes('MIT + Commons Clause') || !sidebar.includes('Copyright (c) 2026 David Haz')) throw new Error('Reviewed sidebar license missing.');
const galaxy = 'React Bits Galaxy · source revision c11eb578ae1c50f0cc04116554a4f23d58ccb24f\n'
  + 'https://github.com/DavidHDev/react-bits/tree/c11eb578ae1c50f0cc04116554a4f23d58ccb24f\n'
  + 'Used only as the Finance Core Overview balance summary background. Pointer redraws are bounded to that surface. No new runtime dependency.\n'
  + readFileSync('tools/react-bits-galaxy-LICENSE.txt', 'utf8').trim() + '\n';
if (!galaxy.includes('MIT + Commons Clause') || !galaxy.includes('Copyright (c) 2026 David Haz')) throw new Error('Galaxy license missing.');
const notice = `Finance Core frontend third-party notices\n\n${[...sections, sidebar, galaxy].join('\n---\n\n')}`;
if (process.argv.includes('--check')) {
  const version = JSON.parse(readFileSync('package.json', 'utf8')).version;
  const root = `dist/v${version}`;
  if (readFileSync('public/LICENSE.txt', 'utf8') !== projectLicense || readFileSync(join(root, 'LICENSE.txt'), 'utf8') !== projectLicense) throw new Error('Project MIT license is missing or stale.');
  if (readFileSync(join(root, 'THIRD-PARTY-NOTICES.txt'), 'utf8') !== notice) throw new Error('Distribution notices are missing or stale.');
  const inspect = (dir) => {
    for (const item of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, item.name);
      if (item.isDirectory()) inspect(path);
      else if (/\.(ttf|woff2?|sqlite3?|csv|env)$|AGENTS|\.rules$/.test(item.name)) throw new Error(`Unexpected distribution file: ${item.name}`);
    }
  };
  inspect(root);
  for (const name of readdirSync(join(root, 'assets')).filter(name => name.endsWith('.js'))) {
    const bundle = readFileSync(join(root, 'assets', name), 'utf8');
    if (bundle.includes('/api/v2') || bundle.includes('localStorage') || bundle.includes('sessionStorage')) throw new Error(`Legacy route or browser storage in runtime chunk: ${name}`);
  }
  if (readFileSync(join(root, 'REACT-BITS-LICENSE.txt'), 'utf8') !== readFileSync('public/REACT-BITS-LICENSE.txt', 'utf8')) throw new Error('Sidebar distribution license missing.');
  console.log('Frontend distribution: project MIT license, pinned React MIT and approved React Bits MIT + Commons Clause notices present; no legacy routes, browser storage or font/data/rule assets.');
} else {
  writeFileSync('public/LICENSE.txt', projectLicense, 'utf8');
  writeFileSync('public/THIRD-PARTY-NOTICES.txt', notice, 'utf8');
  console.log('Pinned frontend dependency notices generated.');
}
