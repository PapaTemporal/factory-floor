// What a project is made of: how it is checked, what a worktree needs linked, which files people see.
// Only looks (reads files and git); never runs the project's own code.
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

const SKIP = new Set(['node_modules', '.git', 'vendor', 'dist', 'build', 'target', '.venv', 'venv', '.claude', 'factory', 'coverage', '__pycache__']);
const read = (p) => { try { return fs.readFileSync(p, 'utf8'); } catch { return ''; } };
const has = (p) => fs.existsSync(p);

/** The project's top folder and the folders inside it, two deep: where a part of it may live. */
function places(root) {
  const out = [''];
  const walk = (rel, depth) => {
    if (depth === 0) return;
    let list = [];
    try { list = fs.readdirSync(path.join(root, rel), { withFileTypes: true }); } catch { return; }
    for (const d of list.sort((a, b) => (a.name < b.name ? -1 : 1))) {
      if (!d.isDirectory() || SKIP.has(d.name) || d.name.startsWith('.')) continue;
      const at = rel ? `${rel}/${d.name}` : d.name;
      out.push(at);
      walk(at, depth - 1);
    }
  };
  walk('', 2);
  return out;
}

const sh = (s) => (/^[\w@%+=:,./-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`);

function node(root, at) {
  const dir = path.join(root, at);
  let pkg;
  try { pkg = JSON.parse(read(path.join(dir, 'package.json'))); } catch { return null; }
  if (!pkg || typeof pkg !== 'object') return null;
  const up = (f) => has(path.join(dir, f)) || has(path.join(root, f));
  const pm = up('pnpm-lock.yaml') ? 'pnpm' : up('yarn.lock') ? 'yarn' : up('bun.lockb') || up('bun.lock') ? 'bun' : 'npm';
  const scripts = pkg.scripts && typeof pkg.scripts === 'object' ? pkg.scripts : {};
  const run = (name) => `${pm} run ${pm === 'npm' ? '--silent ' : ''}${sh(name)}`;
  const steps = [];
  for (const [name, what, when] of [['lint', 'lint', 'each'], ['typecheck', 'type check', 'each'], ['type-check', 'type check', 'each'], ['check', 'check', 'each'], ['test', 'tests', 'each'], ['build', 'build', 'full']]) {
    const s = scripts[name];
    if (typeof s !== 'string' || /no test specified/.test(s)) continue;
    if (/--fix\b|--write\b|--watch\b/.test(s)) continue;                 // rewrites files, or never ends
    steps.push({ what, when, run: run(name), heavy: name === 'build' });
  }
  const deps = { ...pkg.dependencies, ...pkg.devDependencies };
  const ui = ['react', 'vue', 'svelte', '@angular/core', 'solid-js', 'preact', 'lit', 'next', 'nuxt', 'astro', '@sveltejs/kit', 'react-native', 'electron'].some((d) => d in deps);
  return { kind: 'node', at, steps, links: has(path.join(dir, 'node_modules')) || pkg.dependencies || pkg.devDependencies ? [at ? `${at}/node_modules` : 'node_modules'] : [], ui, says: `Node (${pm})` };
}

function python(root, at) {
  const dir = path.join(root, at), toml = read(path.join(dir, 'pyproject.toml'));
  const any = toml || has(path.join(dir, 'setup.py')) || has(path.join(dir, 'setup.cfg')) || has(path.join(dir, 'requirements.txt'));
  if (!any) return null;
  const venv = ['.venv', 'venv'].find((v) => has(path.join(dir, v, 'bin', 'python'))) || (at && ['.venv', 'venv'].find((v) => has(path.join(root, v, 'bin', 'python'))) ? null : undefined);
  const rootVenv = at ? ['.venv', 'venv'].find((v) => has(path.join(root, v, 'bin', 'python'))) : undefined;
  const ups = at ? `${at.split('/').map(() => '..').join('/')}/` : '';
  const py = venv ? `${venv}/bin/python` : rootVenv ? `${ups}${rootVenv}/bin/python` : 'python3';
  const tests = ['tests', 'test'].some((t) => has(path.join(dir, t))) || /\[tool\.pytest/.test(toml) || has(path.join(dir, 'pytest.ini'));
  const steps = [];
  if (/\[tool\.ruff/.test(toml) || has(path.join(dir, 'ruff.toml'))) steps.push({ what: 'lint', when: 'each', run: `${py} -m ruff check .` });
  if (/\[tool\.mypy/.test(toml) || has(path.join(dir, 'mypy.ini'))) steps.push({ what: 'type check', when: 'each', run: `${py} -m mypy .` });
  if (tests) steps.push({ what: 'tests', when: 'each', run: has(path.join(dir, 'manage.py')) && !/pytest/.test(toml) ? `${py} manage.py test` : `${py} -m pytest -q` });
  return { kind: 'python', at, steps, links: venv ? [at ? `${at}/${venv}` : venv] : rootVenv ? [rootVenv] : [], ui: false, says: 'Python' };
}

const simple = (kind, file, says, steps, links = () => []) => (root, at) => (has(path.join(root, at, file)) ? { kind, at, says, steps, links: links(at), ui: false } : null);
const FINDERS = [
  node, python,
  simple('rust', 'Cargo.toml', 'Rust', [{ what: 'tests', when: 'each', run: 'cargo test --quiet', heavy: true }]),
  simple('go', 'go.mod', 'Go', [{ what: 'vet', when: 'each', run: 'go vet ./...' }, { what: 'tests', when: 'each', run: 'go test ./...' }]),
  simple('ruby', 'Gemfile', 'Ruby', []),
  simple('elixir', 'mix.exs', 'Elixir', [{ what: 'tests', when: 'each', run: 'mix test' }]),
  simple('maven', 'pom.xml', 'Java (Maven)', [{ what: 'tests', when: 'each', run: 'mvn -q test', heavy: true }]),
  simple('swift', 'Package.swift', 'Swift', [{ what: 'tests', when: 'each', run: 'swift test', heavy: true }]),
];

export function detect(root) {
  const parts = [];
  for (const at of places(root)) for (const f of FINDERS) { const p = f(root, at); if (p && (p.steps.length || !at)) parts.push(p); }
  for (const p of parts) if (p.kind === 'ruby' && has(path.join(root, p.at, 'spec'))) p.steps = [{ what: 'tests', when: 'each', run: 'bundle exec rspec' }];
  if (has(path.join(root, 'gradlew'))) parts.push({ kind: 'gradle', at: '', says: 'Java or Kotlin (Gradle)', steps: [{ what: 'tests', when: 'each', run: './gradlew test', heavy: true }], links: [], ui: false });
  if (!parts.some((p) => p.steps.length) && /^test:/m.test(read(path.join(root, 'Makefile')))) parts.push({ kind: 'make', at: '', says: 'Make', steps: [{ what: 'tests', when: 'each', run: 'make test' }], links: [], ui: false });
  const links = [...new Set(parts.flatMap((p) => p.links))];
  return { parts, links, ui: parts.some((p) => p.ui), checked: parts.some((p) => p.steps.length) };
}

/** factory/checks.sh for what was found, or a placeholder that fails until it is filled in. */
export function checksScript(found) {
  const head = `#!/usr/bin/env bash
# This project's checks, as the factory's gate runs them. Exit 0 only when the branch is fit to review.
# It is yours: change it as the project changes (by hand, never by a job).
#
# The gate runs the main checkout's copy of this file with a job's worktree as the working directory, so what judges a
# branch is never the branch's own copy. It must ask nothing and rewrite nothing.
#
#   each round       what the branch touched: quick enough to run every time the builder comes back
#   FACTORY_FULL=1   before a merge: everything the project can check
#
# Each step prints "== <name>": a failure is remembered by that name.
set -euo pipefail
export CI=1

base=\${FACTORY_BASE:-main} full=\${FACTORY_FULL:-}
changed=$(git diff --name-only "$base...HEAD")
touched() { [ -n "$full" ] || [ -z "$1" ] || awk -v p="$1/" 'index($0, p) == 1 { f = 1 } END { exit !f }' <<<"$changed"; }
say() { printf '\\n== %s\\n' "$*"; }
# a compile or a whole suite waits until this computer has room for it
heavy() { if [ -n "\${FACTORY_MAIN:-}" ]; then python3 "$FACTORY_MAIN/factory/factory.py" heavy "$@"; else "$@"; fi; }
`;
  const parts = found.parts.filter((p) => p.steps.length);
  if (!parts.length) {
    return `${head}
# FACTORY-PLACEHOLDER
# Nothing here knows how to check this project yet. Run /factory-setup in Claude Code, or write the commands below and
# take this block out. Until then every job fails its checks, rather than merging unchecked.
say "checks are not set up"
echo "factory/checks.sh is still the placeholder: say how this project is checked (its linter, its tests, its build)."
exit 1
`;
  }
  const body = parts.map((p) => {
    const name = p.at || 'project';
    const lines = p.steps.map((s) => {
      const cmd = `${s.heavy ? 'heavy ' : ''}${s.run}`;
      const line = `say ${JSON.stringify(`${name}: ${s.what}`).replace(/[$`]/g, '\\$&')}; ${p.at ? `(cd ${sh(p.at)} && ${cmd})` : cmd}`;
      return s.when === 'full' ? `  if [ -n "$full" ]; then ${line}; fi` : `  ${line}`;
    });
    return `if touched ${sh(p.at) || "''"}; then    # ${p.says}\n${lines.join('\n')}\nfi\n`;
  });
  return `${head}\n${body.join('\n')}\nsay "checks passed"\n`.replace(/touched ; then/g, "touched ''; then");
}

const git = (root, ...args) => { try { return execFileSync('git', ['-C', root, ...args], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim(); } catch { return ''; } };
export { git };

/** The branch everything merges into: what the remote calls its default, else main or master, else the one checked out. */
export function baseBranch(root) {
  const remote = git(root, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD').replace(/^origin\//, '');
  if (remote && git(root, 'rev-parse', '--verify', '-q', `refs/heads/${remote}`)) return remote;
  for (const b of ['main', 'master', 'trunk']) if (git(root, 'rev-parse', '--verify', '-q', `refs/heads/${b}`)) return b;
  return git(root, 'branch', '--show-current');
}
