// Puts the factory into a project, brings it up to date, and takes it out again.
//
// Two kinds of file. The factory's own (the scripts, the pages, the agents, the skills) are installed and updated from
// here, and factory/installed.json remembers what each was, so one the project changed is never written over. The
// project's (config.json, checks.sh, project.md) are made once and never touched again.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { detect, checksScript, baseBranch, git } from './detect.mjs';

export const HERE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const TEMPLATE = path.join(HERE, 'template');
export const VERSION = JSON.parse(fs.readFileSync(path.join(HERE, 'package.json'), 'utf8')).version;
const MANIFEST = 'factory/installed.json';
const MARK = ['# factory-floor: start', '# factory-floor: end'];
const OWN = ['factory/config.json', 'factory/checks.sh', 'factory/project.md'];
export class Stop extends Error {}
/** How it is run, in full. Never the bare name: it isn't on npm, so that would run whatever someone put there. */
export const RUN = 'npx git+https://github.com/PapaTemporal/factory-floor.git';

const sha = (buf) => crypto.createHash('sha256').update(buf).digest('hex');
const exists = (p) => { try { fs.lstatSync(p); return true; } catch { return false; } };
function write(file, data, mode) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.factory-tmp`;
  fs.writeFileSync(tmp, data); if (mode) fs.chmodSync(tmp, mode);
  fs.renameSync(tmp, file);
}
function walk(dir, rel = '') {
  return fs.readdirSync(path.join(dir, rel), { withFileTypes: true }).filter((d) => d.name !== '__pycache__' && !d.name.startsWith('.DS_'))
    .flatMap((d) => { const at = rel ? `${rel}/${d.name}` : d.name; return d.isDirectory() ? walk(dir, at) : [at]; });
}
/** A folder in the project is only ever written inside it: nothing goes through a link that leads out. */
function inside(root, rel) {
  let at = fs.realpathSync(root);
  for (const part of rel.split('/').slice(0, -1)) {
    at = path.join(at, part);
    if (exists(at) && fs.lstatSync(at).isSymbolicLink()) throw new Stop(`${rel}: ${path.relative(root, at)} is a link, so nothing is written through it.`);
  }
  if (exists(path.join(root, rel)) && fs.lstatSync(path.join(root, rel)).isSymbolicLink()) throw new Stop(`${rel} is a link, so it isn't written over.`);
}

const plain = (s) => String(s).replace(/["\\\r\n{}<>`$]/g, '').trim();
const vars = (cfg) => ({ name: plain(cfg.name) || 'this project', base: cfg.base || 'main', rebuild_name: plain(cfg.rebuild_name || 'the app') });
const render = (text, v) => text.replace(/\{\{(name|base|rebuild_name)\}\}/g, (_, k) => v[k]);

/** The factory's own files for a project: path in the project → what it holds. */
export function coreFiles(cfg) {
  const v = vars(cfg), out = new Map();
  for (const rel of walk(path.join(TEMPLATE, 'factory'))) {
    const to = rel === 'gitignore' ? 'factory/.gitignore' : `factory/${rel}`;             // npm leaves a .gitignore out of a package
    out.set(to, fs.readFileSync(path.join(TEMPLATE, 'factory', rel)));
  }
  for (const rel of walk(path.join(TEMPLATE, 'claude'))) out.set(`.claude/${rel}`, Buffer.from(render(fs.readFileSync(path.join(TEMPLATE, 'claude', rel), 'utf8'), v)));
  out.set('factory/VERSION', Buffer.from(`${VERSION}\n`));
  return out;
}
const runs = (rel) => (/\.(py|sh|command)$/.test(rel) && /^factory\/(factory|serve|usage)\.py$|\.sh$|\.command$/.test(rel) ? 0o755 : 0o644);

export function projectRoot(dir) {
  const top = git(dir, 'rev-parse', '--show-toplevel');
  if (!top) throw new Stop(`${dir} isn't in a git repository. The factory builds each job on a branch of its own: run "git init" and make a first commit, then try again.`);
  const common = path.resolve(dir, git(dir, 'rev-parse', '--git-common-dir')), own = path.resolve(dir, git(dir, 'rev-parse', '--git-dir'));
  if (fs.realpathSync(common) !== fs.realpathSync(own)) throw new Stop('This is a linked worktree. Run it in the main checkout, where the factory lives.');
  if (git(top, 'rev-parse', '--is-inside-work-tree') !== 'true') throw new Stop('This repository has no working files to install into.');
  if (!git(top, 'rev-parse', '--verify', '-q', 'HEAD')) throw new Stop('This repository has no commit yet, and a job starts from one. Make a first commit, then try again.');
  return fs.realpathSync(top);
}

/** A port of the project's own, so two projects' boards can be open at once: even, and the odd one above it is the
 * encrypted port. Clear of 8765 and 8766, the port a board without one set takes. */
export const portFor = (root) => 8800 + (parseInt(sha(root).slice(0, 6), 16) % 500) * 2;

function projectDoc(name, found) {
  const t = fs.readFileSync(path.join(TEMPLATE, 'project', 'project.md'), 'utf8');
  const parts = found.parts.map((p) => `- ${p.at || 'the top folder'}: ${p.says}${p.steps.length ? ` (${p.steps.map((s) => `\`${s.run}\``).join(', ')})` : ''}`).join('\n') || '- (nothing recognised yet)';
  return t.replaceAll('{{name}}', () => plain(name)).replaceAll('{{parts}}', () => parts);
}

function ignoreBlock(root, links) {
  const file = path.join(root, '.gitignore'), old = exists(file) ? fs.readFileSync(file, 'utf8') : '';
  // no slash at the end: a job's worktree has each of these as a link, which "folder/" doesn't match
  const block = [MARK[0], '/.claude/worktrees/', ...links.map((l) => `/${l}`), MARK[1]].join('\n');
  const at = old.indexOf(MARK[0]), end = old.indexOf(MARK[1]);
  const text = at >= 0 && end > at ? old.slice(0, at) + block + old.slice(end + MARK[1].length) : `${old}${old && !old.endsWith('\n') ? '\n' : ''}${old ? '\n' : ''}${block}\n`;
  return text === old ? null : text;
}

const readManifest = (root) => { try { const m = JSON.parse(fs.readFileSync(path.join(root, MANIFEST), 'utf8')); return m && m.files ? m : null; } catch { return null; } };
export const readConfig = (root) => { try { return JSON.parse(fs.readFileSync(path.join(root, 'factory/config.json'), 'utf8')); } catch (e) { throw new Stop(`factory/config.json can't be read (${e.message}).`); } };

export function init(dir, opts = {}) {
  const root = projectRoot(dir), dry = !!opts.dryRun;
  if (readManifest(root)) throw new Stop(`The factory is installed here already. To bring it up to date:  ${RUN} update`);
  if (git(root, 'rev-parse', '--verify', '-q', 'refs/heads/factory')) throw new Stop('There is a branch called "factory", and git can\'t then make the jobs\' branches (factory/<job>). Rename that branch, then try again.');
  const name = plain(opts.name || path.basename(root)) || 'project', base = opts.base || baseBranch(root);
  if (!base || !git(root, 'rev-parse', '--verify', '-q', `refs/heads/${base}`)) throw new Stop(`There is no local branch "${base}". Say which one everything merges into: --base <branch>.`);
  if (opts.port && !(Number.isInteger(+opts.port) && +opts.port > 1023 && +opts.port < 65535)) throw new Stop('--port is a number between 1024 and 65534.');
  const found = detect(root);
  const cfg = { name, base, port: +opts.port || portFor(root), ...JSON.parse(fs.readFileSync(path.join(TEMPLATE, 'project', 'config.json'), 'utf8')), links: found.links };
  const core = coreFiles(cfg);
  const own = new Map([['factory/config.json', Buffer.from(`${JSON.stringify(cfg, null, 2)}\n`)], ['factory/checks.sh', Buffer.from(checksScript(found))], ['factory/project.md', Buffer.from(projectDoc(name, found))]]);
  for (const rel of [...core.keys(), ...own.keys(), MANIFEST, '.gitignore']) inside(root, rel);
  const clash = [...core.keys(), ...own.keys()].filter((rel) => exists(path.join(root, rel)));
  if (clash.length) throw new Stop(`These are here already and the factory would write over them, so nothing was written:\n${clash.slice(0, 12).map((c) => `  ${c}`).join('\n')}${clash.length > 12 ? `\n  … and ${clash.length - 12} more` : ''}\nMove them first. (The factory needs the folder factory/ at the top of the project.)`);
  const others = exists(path.join(root, 'factory')) ? fs.readdirSync(path.join(root, 'factory')) : [];
  if (others.length) throw new Stop(`The project has a folder factory/ of its own (${others.slice(0, 4).join(', ')}…). The factory lives there, and a job may not change it, so the two can't share it.`);
  const ignore = ignoreBlock(root, found.links);
  const report = { root, name, base, port: cfg.port, found, wrote: [...core.keys(), ...own.keys(), MANIFEST], ignore: !!ignore, dry };
  if (dry) return report;
  for (const [rel, data] of core) write(path.join(root, rel), data, runs(rel));
  for (const [rel, data] of own) write(path.join(root, rel), data, runs(rel));
  if (ignore) write(path.join(root, '.gitignore'), ignore);
  write(path.join(root, MANIFEST), `${JSON.stringify({ version: VERSION, files: Object.fromEntries([...core].map(([r, d]) => [r, sha(d)])) }, null, 1)}\n`);
  return report;
}

export function update(dir, opts = {}) {
  const root = projectRoot(dir), m = readManifest(root);
  if (!m) throw new Stop(`The factory isn't installed here. To put it in:  ${RUN} init`);
  const core = coreFiles(readConfig(root)), out = { root, from: m.version, to: VERSION, changed: [], kept: [], removed: [], same: 0, dry: !!opts.dryRun };
  for (const rel of [...core.keys(), ...Object.keys(m.files)]) { if (path.isAbsolute(rel) || rel.split('/').includes('..')) throw new Stop(`${MANIFEST} names ${rel}, which isn't in the project.`); inside(root, rel); }
  const files = {};
  for (const [rel, data] of core) {
    const at = path.join(root, rel), now = exists(at) ? sha(fs.readFileSync(at)) : null, next = sha(data);
    files[rel] = next;
    if (now === next) { out.same++; continue; }
    if (now === null || now === m.files[rel]) { out.changed.push(rel); if (!out.dry) write(at, data, runs(rel)); continue; }
    out.kept.push(rel); files[rel] = m.files[rel] ?? next;                    // the project changed it: the new one is put beside it
    if (!out.dry) write(`${at}.new`, data, runs(rel));
  }
  for (const [rel, was] of Object.entries(m.files)) {
    if (core.has(rel)) continue;
    const at = path.join(root, rel);
    if (exists(at) && sha(fs.readFileSync(at)) === was) { out.removed.push(rel); if (!out.dry) fs.rmSync(at); }
  }
  if (!out.dry) write(path.join(root, MANIFEST), `${JSON.stringify({ version: VERSION, files }, null, 1)}\n`);
  return out;
}

/** Takes out what was put in and not changed since. The project's own files, and every job's, stay. */
export function remove(dir, opts = {}) {
  const root = projectRoot(dir), m = readManifest(root);
  if (!m) throw new Stop('The factory isn\'t installed here.');
  const out = { root, removed: [], kept: [], dry: !!opts.dryRun };
  for (const [rel, was] of Object.entries(m.files)) {
    if (path.isAbsolute(rel) || rel.split('/').includes('..')) throw new Stop(`${MANIFEST} names ${rel}, which isn't in the project.`);
    inside(root, rel);
    const at = path.join(root, rel);
    if (!exists(at)) continue;
    if (sha(fs.readFileSync(at)) !== was || rel === 'factory/.gitignore') { out.kept.push(rel); continue; }     // the jobs left behind stay out of git
    out.removed.push(rel);
    if (!out.dry) fs.rmSync(at);
  }
  for (const rel of OWN) if (exists(path.join(root, rel))) out.kept.push(rel);
  if (!out.dry) {
    fs.rmSync(path.join(root, MANIFEST), { force: true });
    for (const d of ['factory/vendor', '.claude/skills/factory', '.claude/skills/factory-setup', '.claude/skills', '.claude/agents']) { try { fs.rmdirSync(path.join(root, d)); } catch { /* not empty, or not there */ } }
  }
  return out;
}
export { readManifest, OWN, MANIFEST };
