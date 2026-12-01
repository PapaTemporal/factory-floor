import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { detect, checksScript } from '../../lib/detect.mjs';
import { coreFiles, portFor, HERE, VERSION } from '../../lib/install.mjs';

const BIN = path.join(HERE, 'bin/factory-floor.mjs');
const made = [];
test.after(() => { for (const d of made) fs.rmSync(d, { recursive: true, force: true }); });
const tmp = () => { const d = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'ff-'))); made.push(d); return d; };
const put = (root, files) => { for (const [f, s] of Object.entries(files)) { fs.mkdirSync(path.dirname(path.join(root, f)), { recursive: true }); fs.writeFileSync(path.join(root, f), s); } };
const git = (root, ...a) => execFileSync('git', ['-C', root, ...a], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
function repo(files = { 'README.md': 'hi\n' }, branch = 'main') {
  const d = tmp(); git(d, 'init', '-q', '-b', branch); git(d, 'config', 'user.email', 'a@example.invalid'); git(d, 'config', 'user.name', 'a');
  put(d, files); git(d, 'add', '-A'); git(d, 'commit', '-qm', 'first'); return d;
}
const ff = (dir, ...a) => { const r = spawnSync('node', [BIN, ...a], { cwd: dir, encoding: 'utf8' }); return { code: r.status, out: r.stdout, err: r.stderr }; };
const rd = (d, f) => fs.readFileSync(path.join(d, f), 'utf8');

test('init puts everything in, and only its own', () => {
  const d = repo({ 'package.json': JSON.stringify({ scripts: { test: 'node --test' }, devDependencies: { svelte: '5.0.0' } }), '.gitignore': 'dist/' });
  const r = ff(d, 'init', '--name', 'My "App"'); assert.equal(r.code, 0, r.err);
  for (const f of ['factory/factory.py', 'factory/serve.py', 'factory/dashboard.html', 'factory/.gitignore', 'factory/vendor/three.module.min.js', 'factory/config.json', 'factory/checks.sh', 'factory/project.md', 'factory/VERSION', 'factory/installed.json', '.claude/agents/factory-builder.md', '.claude/agents/factory-producer.md', '.claude/skills/factory/SKILL.md', '.claude/skills/factory-setup/SKILL.md']) assert.ok(fs.existsSync(path.join(d, f)), f);
  const c = JSON.parse(rd(d, 'factory/config.json'));
  assert.equal(c.name, 'My App'); assert.equal(c.base, 'main'); assert.equal(c.port, portFor(d)); assert.deepEqual(c.links, ['node_modules']); assert.equal(c.share, false);
  assert.match(rd(d, '.gitignore'), /^dist\/\n\n# factory-floor: start\n\/\.claude\/worktrees\/\n\/node_modules\n# factory-floor: end\n$/);
  assert.ok(fs.statSync(path.join(d, 'factory/checks.sh')).mode & 0o100, 'checks.sh can be run');
  assert.equal(git(d, 'log', '--oneline').split('\n').length, 1, 'it commits nothing');
  for (const f of git(d, 'ls-files', '-o', '--exclude-standard').split('\n')) assert.match(f, /^(factory\/|\.claude\/(agents\/factory-|skills\/factory))/, f);
});

test('nothing is left to fill in but the project document', () => {
  const d = repo({ a: '1' }, 'trunk'); assert.equal(ff(d, 'init').code, 0);
  for (const f of [...coreFiles({ name: 'x', base: 'trunk' }).keys()]) if (f.startsWith('.claude/')) assert.doesNotMatch(rd(d, f), /\{\{/, f);
  assert.match(rd(d, '.claude/agents/factory-review-code.md'), /git -C <worktree> diff trunk\.\.\.HEAD/);
  assert.doesNotMatch(rd(d, '.claude/agents/factory-review-code.md'), /diff main/);
  assert.equal(JSON.parse(rd(d, 'factory/config.json')).base, 'trunk');
});

test('the frontmatter of every agent and skill reads, and each is named for its file', () => {
  for (const [f, data] of coreFiles({ name: 'A: b "c" #d', base: 'main' })) {
    if (!f.startsWith('.claude/')) continue;
    const m = data.toString().match(/^---\n([\s\S]*?)\n---\n/); assert.ok(m, f);
    const name = m[1].match(/^name: (\S+)$/m)[1];
    assert.equal(name, f.includes('/agents/') ? path.basename(f, '.md') : path.basename(path.dirname(f)), f);
    assert.match(m[1], /^description: \S/m, f);
  }
});

test('what is there already is never written over', () => {
  const d = repo({ '.claude/agents/factory-builder.md': 'mine' });
  let r = ff(d, 'init'); assert.equal(r.code, 1); assert.match(r.err, /factory-builder\.md/); assert.ok(!fs.existsSync(path.join(d, 'factory')));
  const e = repo({ 'factory/views.py': 'x = 1\n' });
  r = ff(e, 'init'); assert.equal(r.code, 1); assert.match(r.err, /folder factory\/ of its own/); assert.ok(!fs.existsSync(path.join(e, '.claude')));
  const f = repo({ '.claude/agents/builder.md': 'mine' }); assert.equal(ff(f, 'init').code, 0); assert.equal(rd(f, '.claude/agents/builder.md'), 'mine');
  assert.equal(ff(f, 'init').code, 1, 'not twice');
});

test('it stops plainly where it cannot work', () => {
  const bare = tmp(); let r = ff(bare, 'init'); assert.equal(r.code, 1); assert.match(r.err, /isn't in a git repository/);
  git(bare, 'init', '-q'); r = ff(bare, 'init'); assert.match(r.err, /no commit yet/);
  const d = repo(); git(d, 'branch', 'factory'); r = ff(d, 'init'); assert.match(r.err, /branch called "factory"/);
  const e = repo(); r = ff(e, 'init', '--base', 'nope'); assert.match(r.err, /no local branch "nope"/);
  r = ff(e, 'init', '--port', '80'); assert.match(r.err, /--port/);
  const w = path.join(tmp(), 'w'); git(e, 'worktree', 'add', '-q', w, '-b', 'x'); r = ff(w, 'init'); assert.match(r.err, /linked worktree/);
  r = ff(e, 'frobnicate'); assert.equal(r.code, 1); r = ff(e, 'init', '--wat'); assert.equal(r.code, 1); assert.doesNotMatch(r.err, /at .*\.mjs/);
});

test('nothing is written through a link that leads out of the project', () => {
  const out = tmp(), d = repo(); fs.symlinkSync(out, path.join(d, '.claude'));
  const r = ff(d, 'init'); assert.equal(r.code, 1); assert.match(r.err, /is a link/); assert.deepEqual(fs.readdirSync(out), []); assert.ok(!fs.existsSync(path.join(d, 'factory')));
});

test('a dry run writes nothing', () => {
  const d = repo(); const r = ff(d, 'init', '--dry-run'); assert.equal(r.code, 0); assert.equal(git(d, 'status', '--porcelain'), '');
});

test('update brings the factory up to date and leaves what the project changed', () => {
  const d = repo(); ff(d, 'init');
  const m = JSON.parse(rd(d, 'factory/installed.json')), crypto = (s) => execFileSync('shasum', ['-a', '256'], { input: s, encoding: 'utf8' }).split(' ')[0];
  fs.writeFileSync(path.join(d, 'factory/talk.py'), 'old\n'); m.files['factory/talk.py'] = crypto('old\n');                 // an earlier version's
  fs.writeFileSync(path.join(d, 'factory/gone.py'), 'was\n'); m.files['factory/gone.py'] = crypto('was\n');                  // one no longer shipped
  fs.writeFileSync(path.join(d, 'factory/kept.py'), 'edited\n'); m.files['factory/kept.py'] = crypto('was\n');              // the same, but changed
  fs.writeFileSync(path.join(d, 'factory/installed.json'), JSON.stringify(m));
  fs.appendFileSync(path.join(d, '.claude/agents/factory-builder.md'), '\nours\n');
  fs.writeFileSync(path.join(d, 'factory/checks.sh'), '#!/bin/sh\nexit 0\n'); fs.writeFileSync(path.join(d, 'factory/project.md'), 'ours');
  const r = ff(d, 'update'); assert.equal(r.code, 0, r.err);
  assert.notEqual(rd(d, 'factory/talk.py'), 'old\n'); assert.ok(!fs.existsSync(path.join(d, 'factory/gone.py'))); assert.equal(rd(d, 'factory/kept.py'), 'edited\n');
  assert.match(rd(d, '.claude/agents/factory-builder.md'), /ours/); assert.ok(fs.existsSync(path.join(d, '.claude/agents/factory-builder.md.new')));
  assert.equal(rd(d, 'factory/checks.sh'), '#!/bin/sh\nexit 0\n'); assert.equal(rd(d, 'factory/project.md'), 'ours');
  assert.match(ff(d, 'update').out, /0 changed/);
});

test('update follows a new name or branch in config.json', () => {
  const d = repo(); ff(d, 'init'); git(d, 'branch', 'next');
  const c = JSON.parse(rd(d, 'factory/config.json')); c.base = 'next'; c.name = 'Other'; fs.writeFileSync(path.join(d, 'factory/config.json'), JSON.stringify(c));
  assert.equal(ff(d, 'update').code, 0); assert.match(rd(d, '.claude/agents/factory-review-code.md'), /diff next\.\.\.HEAD/); assert.match(rd(d, '.claude/agents/factory-approver.md'), /Other's factory/);
});

test('a manifest that names something outside the project is refused', () => {
  const d = repo(); ff(d, 'init'); const m = JSON.parse(rd(d, 'factory/installed.json')); m.files['../evil'] = 'x'; fs.writeFileSync(path.join(d, 'factory/installed.json'), JSON.stringify(m));
  for (const what of ['update', 'remove']) { const r = ff(d, what); assert.equal(r.code, 1, what); assert.match(r.err, /isn't in the project/); }
});

test('remove takes out what was put in, and leaves settings and jobs', () => {
  const d = repo(); ff(d, 'init'); put(d, { 'factory/jobs/001-x/request.md': 'r', '.claude/agents/mine.md': 'm' });
  const r = ff(d, 'remove'); assert.equal(r.code, 0, r.err);
  assert.ok(!fs.existsSync(path.join(d, 'factory/factory.py'))); assert.ok(!fs.existsSync(path.join(d, '.claude/skills')));
  for (const f of ['factory/config.json', 'factory/checks.sh', 'factory/project.md', 'factory/jobs/001-x/request.md', '.claude/agents/mine.md']) assert.ok(fs.existsSync(path.join(d, f)), f);
});

test('what a project is made of', () => {
  const d = tmp(); put(d, { 'web/package.json': JSON.stringify({ scripts: { lint: 'eslint --fix .', check: 'tsc', test: 'vitest run', build: 'vite build' }, dependencies: { react: '1' } }), 'web/pnpm-lock.yaml': '', 'api/pyproject.toml': '[tool.ruff]\n', 'api/tests/test_a.py': '', 'core/Cargo.toml': '', 'node_modules/x/package.json': '{"scripts":{"test":"x"}}' });
  const f = detect(d); assert.deepEqual(f.parts.map((p) => p.at), ['api', 'core', 'web']); assert.equal(f.ui, true); assert.deepEqual(f.links, ['web/node_modules']);
  const s = checksScript(f); assert.doesNotMatch(s, /PLACEHOLDER/); assert.match(s, /pnpm run check/); assert.doesNotMatch(s, /run lint/, 'a linter that rewrites files is left out'); assert.match(s, /\(cd core && heavy cargo test/);
  execFileSync('bash', ['-n'], { input: s });
});

test('the checks made run: they pass, fail, and only look at what was touched', () => {
  const d = repo({ 'a/package.json': JSON.stringify({ scripts: { test: 'node -e "process.exit(require(\'fs\').existsSync(\'bad\')?1:0)"' } }), 'b/package.json': JSON.stringify({ scripts: { test: 'node -e "process.exit(1)"' } }) });
  const s = path.join(tmp(), 'checks.sh'); fs.writeFileSync(s, checksScript(detect(d)), { mode: 0o755 });
  const run = (env = {}) => spawnSync('bash', [s], { cwd: d, encoding: 'utf8', env: { ...process.env, FACTORY_BASE: 'main', FACTORY_MAIN: '', FACTORY_FULL: '', ...env } });
  git(d, 'checkout', '-qb', 'job'); put(d, { 'a/x': '1' }); git(d, 'add', '-A'); git(d, 'commit', '-qm', 'x');
  let r = run(); assert.equal(r.status, 0, r.stdout + r.stderr); assert.match(r.stdout, /== a: tests/); assert.doesNotMatch(r.stdout, /== b/);
  assert.notEqual(run({ FACTORY_FULL: '1' }).status, 0, 'everything before a merge');
  put(d, { 'a/bad': '1' }); assert.notEqual(run().status, 0);
});

test('a project nothing is known of gets a placeholder that fails', () => {
  const d = repo(); const s = checksScript(detect(d)); assert.match(s, /# FACTORY-PLACEHOLDER/);
  assert.equal(spawnSync('bash', ['-c', s], { cwd: d, encoding: 'utf8' }).status, 1);
});

test('a folder with a hostile name cannot run anything', () => {
  const bad = 'x$(touch pwned)`touch pwned2`"; touch pwned3 #', d = repo({ [`${bad}/package.json`]: JSON.stringify({ scripts: { test: 'true' } }) });
  const s = checksScript(detect(d)); execFileSync('bash', ['-n'], { input: s });
  spawnSync('bash', ['-c', s], { cwd: d, env: { ...process.env, FACTORY_FULL: '1', FACTORY_MAIN: '' } });
  assert.deepEqual(fs.readdirSync(d).filter((f) => f.startsWith('pwned')), []);
});

test('the package carries what it needs, under one version', () => {
  const pack = JSON.parse(execFileSync('npm', ['pack', '--dry-run', '--json', '--ignore-scripts'], { cwd: HERE, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }));
  const files = (Array.isArray(pack) ? pack[0] : Object.values(pack)[0]).files.map((f) => f.path);
  for (const f of ['template/factory/gitignore', 'template/factory/factory.py', 'template/claude/agents/factory-builder.md', 'skills/install/SKILL.md', '.claude-plugin/plugin.json', 'lib/install.mjs']) assert.ok(files.includes(f), f);
  assert.ok(!files.some((f) => /__pycache__|\.pyc|test\//.test(f)));
  assert.equal(JSON.parse(rd(HERE, '.claude-plugin/plugin.json')).version, VERSION);
});

test('nothing of the project it came from is in it', () => {
  const files = execFileSync('git', ['-C', HERE, 'ls-files', '-co', '--exclude-standard'], { encoding: 'utf8' }).trim().split('\n').filter((f) => fs.existsSync(path.join(HERE, f)) && !/vendor\/|\.png$/.test(f) && !f.startsWith('test/'));
  const bad = /\bunsung\b|\bteacher\b|karaoke|\/Users\/|@gmail|the user, 20\d\d/i;
  for (const f of files) { const hit = rd(HERE, f).split('\n').findIndex((l) => bad.test(l)); assert.equal(hit, -1, `${f}:${hit + 1}`); }
});

test('a port is even, steady, and clear of the default board\'s two', () => {
  for (let i = 0; i < 2000; i++) { const p = portFor(`/x/${i}`); assert.ok(p % 2 === 0 && p >= 8800 && p < 9800 && p === portFor(`/x/${i}`)); }
});

test('the board\'s address follows config.json, and no instruction has one written into it', () => {
  const d = repo(); ff(d, 'init'); const c = JSON.parse(rd(d, 'factory/config.json')); c.port = 9000; fs.writeFileSync(path.join(d, 'factory/config.json'), JSON.stringify(c));
  assert.equal(execFileSync('python3', ['factory/factory.py', 'url'], { cwd: d, encoding: 'utf8' }).trim(), 'http://127.0.0.1:9000/dashboard.html');
  for (const [f, data] of coreFiles(c)) if (f.startsWith('.claude/')) assert.doesNotMatch(data.toString(), /127\.0\.0\.1:\d/, f);
});

test('nothing tells anyone to run the bare name, which npm would look up', () => {
  const files = execFileSync('git', ['-C', HERE, 'ls-files', '-co', '--exclude-standard', 'bin', 'lib', 'template', 'skills', 'README.md'], { encoding: 'utf8' }).trim().split('\n').filter((f) => fs.existsSync(path.join(HERE, f)) && !/vendor\//.test(f));
  for (const f of files) for (const l of rd(HERE, f).split('\n')) if (/(npx|npm (exec|i|install)) (--\S+ )*factory-floor/.test(l)) assert.match(l, /a bare `npx factory-floor`/, `${f}: ${l}`);
  const p = JSON.parse(rd(HERE, 'package.json'));
  assert.equal(p.private, true); assert.match(p.scripts.prepublishOnly, /exit 1$/); assert.match(p.publishConfig.registry, /\.invalid\//); assert.equal(p.license, 'GPL-3.0-only');
  assert.ok(!p.dependencies && !p.devDependencies && !p.optionalDependencies, 'nothing else comes with it');
  for (const s of ['preinstall', 'install', 'postinstall', 'prepare', 'prepack']) assert.ok(!(s in p.scripts), s);
});

test('the licence goes with the files', () => {
  const d = repo(); ff(d, 'init'); assert.match(rd(d, 'factory/LICENSE'), /GNU GENERAL PUBLIC LICENSE\s+Version 3/); assert.match(rd(d, 'factory/NOTICE'), /ZazenCodes/); assert.equal(rd(HERE, 'LICENSE'), rd(d, 'factory/LICENSE'));
});
