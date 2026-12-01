#!/usr/bin/env node
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { init, update, remove, projectRoot, readManifest, readConfig, Stop, VERSION } from '../lib/install.mjs';

const HELP = `factory-floor ${VERSION}: a software factory for Claude Code

  factory-floor init [folder]      put the factory into a project (a git repository)
      --name <name>                what the project is called (its folder's name unless said)
      --base <branch>              the branch everything merges into (found unless said)
      --port <number>              the board's port (the project's own unless said)
  factory-floor update [folder]    bring it up to date; a file the project changed is never written over
  factory-floor doctor [folder]    see whether everything it needs is there
  factory-floor board [folder]     open the board
  factory-floor remove [folder]    take it out; your settings and every job's files stay

  --dry-run    say what would happen and write nothing (init, update, remove)
  --version    --help
`;
const py = (root, script, ...args) => spawnSync('python3', [path.join(root, 'factory', script), ...args], { cwd: root, stdio: 'inherit' }).status ?? 1;
const installed = (dir) => { const root = projectRoot(dir); if (!readManifest(root)) throw new Stop('The factory isn\'t installed here. "factory-floor init" puts it in.'); return root; };
const list = (title, l) => { if (l.length) console.log(`${title}\n${l.map((x) => `  ${x}`).join('\n')}`); };

function main() {
  const { values: o, positionals } = parseArgs({ allowPositionals: true, options: { name: { type: 'string' }, base: { type: 'string' }, port: { type: 'string' }, 'dry-run': { type: 'boolean' }, help: { type: 'boolean', short: 'h' }, version: { type: 'boolean', short: 'v' } } });
  if (o.version) return console.log(VERSION);
  const [what, folder = '.'] = positionals;
  if (o.help || !what) return console.log(HELP);
  if (process.platform === 'win32') throw new Stop('The factory runs on macOS and Linux. On Windows, use it inside WSL.');
  const dir = path.resolve(folder), opts = { ...o, dryRun: o['dry-run'] };
  if (what === 'init') {
    const v = spawnSync('python3', ['-c', 'import sys; print(sys.version_info >= (3, 9))'], { encoding: 'utf8' });
    if (v.status !== 0 || !/True/.test(v.stdout)) throw new Stop('Python 3.9 or later is needed (as python3). It needs nothing installed beside it.');
    const r = init(dir, opts);
    console.log(`${r.dry ? 'Would put' : 'Put'} the factory into ${r.root}\n\n  project   ${r.name}\n  merges to ${r.base}\n  board     http://127.0.0.1:${r.port}\n  found     ${r.found.parts.map((p) => `${p.says}${p.at ? ` in ${p.at}/` : ''}`).join(', ') || 'nothing it recognises'}\n  checks    ${r.found.checked ? 'written from what was found: read factory/checks.sh' : 'a placeholder that fails until it is filled in'}`);
    if (r.dry) return list('\nFiles:', r.wrote);
    if (spawnSync('claude', ['--version'], { stdio: 'ignore' }).status !== 0) console.log('\nClaude Code wasn\'t found on this computer: https://claude.com/claude-code');
    console.log(`
Next:
  1. Open Claude Code here and run  /factory-setup
     It reads the project, fills in factory/project.md and factory/checks.sh with you, and tries them.
  2. Commit what it made (factory/, .claude/agents/factory-*, .claude/skills/factory*, .gitignore) on ${r.base}.
     Jobs start from the last commit there.
  3. Open the board:  python3 factory/serve.py --open      or ask for something:  /factory <what you want>`);
    return;
  }
  if (what === 'update') {
    const r = update(dir, opts);
    console.log(`${r.dry ? 'Would go' : 'Went'} from ${r.from} to ${r.to}: ${r.changed.length} changed, ${r.removed.length} taken out, ${r.same} as they were.`);
    list('Changed:', r.changed); list('Taken out:', r.removed);
    list('Changed by this project, so left as they are (the new one is beside each, as .new):', r.kept);
    if (!r.dry && r.changed.length + r.removed.length) console.log('Commit it. While jobs are running, do it on a branch and land it: python3 factory/factory.py land <branch>');
    return;
  }
  if (what === 'remove') {
    const r = remove(dir, opts);
    console.log(`${r.dry ? 'Would take' : 'Took'} out ${r.removed.length} files.`); list('Left as they are:', r.kept);
    if (!r.dry) console.log('Also still there: factory/jobs and the rest of what it did, the jobs\' branches and worktrees (git worktree list), and its lines in .gitignore.');
    return;
  }
  if (what === 'doctor') { const root = installed(dir); readConfig(root); process.exitCode = py(root, 'factory.py', 'doctor'); return; }
  if (what === 'board') { const root = installed(dir); process.exitCode = py(root, 'serve.py', '--open'); return; }
  throw new Stop(`"${what}" isn't something it does.\n\n${HELP}`);
}
try { main(); } catch (e) {
  if (e instanceof Stop || String(e.code || '').startsWith('ERR_PARSE_ARGS')) { console.error(e.message); process.exitCode = 1; } else throw e;
}
