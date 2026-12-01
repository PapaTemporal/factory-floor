import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { FILES, pathOf, read, scripts, functionText } from './pages.mjs';

const text = Object.fromEntries(FILES.map((f) => [f, read(f)]));

test('every script parses', () => {
  const dir = mkdtempSync(join(tmpdir(), 'pages-'));
  try {
    for (const f of FILES) {
      const parts = f.endsWith('.html') ? scripts(text[f]) : [text[f]];
      assert.ok(parts.length, `${f} has a script`);
      for (const [i, source] of parts.entries()) {
        const at = join(dir, `${f}-${i}.${f === 'floor.js' ? 'mjs' : 'cjs'}`);      // only the floor is a module
        writeFileSync(at, source);
        execFileSync(process.execPath, ['--check', at], { stdio: 'pipe' });
      }
    }
  } finally { rmSync(dir, { recursive: true }); }
});

test('nothing is loaded from another host: the board works with no internet', () => {
  for (const [f, source] of Object.entries(text)) {
    assert.doesNotMatch(source, /https?:\/\/(?!127\.0\.0\.1)[a-z0-9]/i, `${f} names another host`);
    assert.doesNotMatch(source, /(?:src|href|action)\s*=\s*["']?(?:https?:)?\/\//i, f);
    assert.doesNotMatch(source, /@import|url\(\s*["']?(?:https?:)?\/\//i, f);
    assert.doesNotMatch(source, /sendBeacon|XMLHttpRequest|WebSocket|EventSource|\beval\(|new Function\(/, f);
    for (const [, from] of source.matchAll(/(?:\bfrom|\bimport\()\s*'([^']+)'/g)) {
      assert.match(from, /^\.\//, `${f} imports ${from}`);
      assert.ok(existsSync(join(dirname(pathOf(f)), from)), `${f} imports ${from}, which isn't here`);
    }
  }
});

test("no project's own words are in the pages", () => {
  for (const [f, source] of Object.entries(text)) assert.doesNotMatch(source, /unsung|teacher|karaoke|school|classroom|\/Users\/|the user, \d|20\d\d-\d\d-\d\d/i, f);
});

test('the pages shown without the state name no project, and stand on their own', () => {
  for (const f of ['signin.html', 'offline.html']) {
    assert.match(text[f], /<title>[^<]*Factory<\/title>/);
    assert.doesNotMatch(text[f], /<script[^>]+src|<link/);
  }
  assert.match(text['sw.js'], /offline\.html/);
});

test('the ids the script asks for are in the page or written by it', () => {
  const html = text['dashboard.html'], asked = new Set([...html.matchAll(/(?:\$|\bon|\bdraw)\('([\w-]+)'/g)].map((m) => m[1]));
  for (const id of asked) assert.ok(html.includes(`id="${id}"`), `no element with the id ${id}`);
});

test('the names come from the server, with plain words until it has said them', () => {
  const source = scripts(text['dashboard.html'])[0];
  const run = (api) => new Function('api', `const us = { name: '', base: 'main', app: 'the app', rebuilds: null };
    ${/const orElse = .*/.exec(source)[0]}\n${functionText(source, 'learnNames')}\nlearnNames(); return us;`)(api);
  assert.deepEqual(run(null), { name: '', base: 'main', app: 'the app', rebuilds: null });
  assert.deepEqual(run({}), { name: '', base: 'main', app: 'the app', rebuilds: false });
  assert.deepEqual(run({ name: ' Tasklight ', base: 'trunk', rebuild_name: 'the site', can_rebuild: true }), { name: 'Tasklight', base: 'trunk', app: 'the site', rebuilds: true });
  assert.deepEqual(run({ name: 7, base: {}, rebuild_name: '', can_rebuild: false, rebuild: true }), { name: '', base: 'main', app: 'the app', rebuilds: false });
});

test('a round is drawn whatever its reviewers are called, and however many there are', () => {
  const source = scripts(text['dashboard.html'])[0];
  const pick = (re) => re.exec(source)[0];
  const strip = new Function(`${pick(/const UNSAFE = .*/)}\n${pick(/function esc\(.*/)}\n${pick(/const table = .*/)}\n${pick(/const SHORT = .*/)}\n${pick(/const short = .*/)}\n${functionText(source, 'strip')}\nreturn strip;`)();
  const draw = (verdicts) => strip({ n: 1, gate: 'PASS', verdicts, last: true, live: true }, { agents: { 'review-a': '<b>' } });
  assert.equal((draw({}).match(/stamp-cell/g) || []).length, 1);
  assert.match(draw({ performance: 'PASS' }), /class="stamp-cell PASS" title="performance: PASS">perf</);
  assert.match(draw({ constructor: 'odd' }), /stamp-cell pending/);
  const many = draw(Object.fromEntries('security code accessibility performance docs data i18n'.split(' ').map((n) => [n, 'PASS'])));
  assert.match(many, /round live many/); assert.equal((many.match(/stamp-cell PASS/g) || []).length, 7);
  const odd = draw({ '"><img src=x onerror=a()>': 'PASS', a: '"><script>' });
  assert.doesNotMatch(odd, /<img|<script|<b>/);
});

test('the floor seats any reviewer: its own name, a free seat, or the code reviewer when none is left', () => {
  const source = text['floor.js'];
  const seat = (jobs) => new Function('jobs', `const REVIEWERS = ['security', 'code', 'ux', 'ui'];
    ${/const seats = new Map.*/.exec(source)[0]}\n${functionText(source, 'seatReviewers')}\nseatReviewers(jobs); return [...seats];`)(jobs);
  assert.deepEqual(seat([]), []);
  assert.deepEqual(seat([{ id: '1', reviewers: ['code'] }]), [['code', 'code']]);
  const five = new Map(seat([{ id: '1', reviewers: ['security', 'performance', 'docs'], rounds: [null, {}, { reviews: { data: 'PASS', licence: 'pending' } }] }, { id: '2', reviewers: null, rounds: 'x' }]));
  assert.equal(five.get('security'), 'security');
  assert.deepEqual(['performance', 'docs', 'data', 'licence'].map((n) => five.get(n)), ['code', 'ux', 'ui', 'code']);
  assert.ok([...seat([{ id: '1', reviewers: ['constructor', '__proto__', '<b>'] }])].every(([, s]) => ['security', 'code', 'ux', 'ui'].includes(s)));
});

test("the floor's signs fit a name of any length", () => {
  const fitText = new Function(`${functionText(text['floor.js'], 'fitText')}\nreturn fitText;`)();
  const g = { font: '', measureText(s) { return { width: [...s].length * parseInt(/(\d+)px/.exec(this.font)[1], 10) * 0.6 }; } };
  const fit = (s) => fitText(g, s, 468, 86, 40, (px) => `700 ${px}px x`);
  assert.equal(fit('APP'), 'APP'); assert.match(g.font, /86px/);
  assert.equal(fit('TASKLIGHTER'), 'TASKLIGHTER'); assert.ok(parseInt(g.font.slice(4), 10) < 86);
  for (const long of ['A very long project name that goes on and on', 'x'.repeat(5000), '🙂'.repeat(100)]) { const said = fit(long); assert.match(said, /…$/); assert.ok(g.measureText(said).width <= 468); }
  assert.equal(fit(''), '');
});
