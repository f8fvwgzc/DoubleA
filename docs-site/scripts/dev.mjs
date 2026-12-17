// Runs `next dev` on :4000 with this Node first on PATH, so Turbopack's MDX workers use the same
// Node (fumadocs-mdx needs >= 22.15 for module.registerHooks) even when the shell default is older.
import { spawn } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const site = join(dirname(fileURLToPath(import.meta.url)), '..');
const env = { ...process.env, PATH: `${dirname(process.execPath)}:${process.env.PATH ?? ''}` };
const next = join(site, 'node_modules/next/dist/bin/next');
const child = spawn(process.execPath, [next, 'dev', '-p', '4000', ...process.argv.slice(2)], {
  cwd: site,
  env,
  stdio: 'inherit',
});
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => child.kill(sig));
child.on('exit', (code) => process.exit(code ?? 0));
