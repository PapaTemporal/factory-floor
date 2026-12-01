// The board's pages as text, and the parts of dashboard.html's script that can be run on their own (between its
// `>>> name` and `<<< name` marks).
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const folder = new URL('../../template/factory/', import.meta.url);
export const FILES = ['dashboard.html', 'floor.js', 'signin.html', 'offline.html', 'sw.js'];
export const pathOf = (name) => fileURLToPath(new URL(name, folder));
export const read = (name) => readFileSync(pathOf(name), 'utf8');

export function scripts(html) {
  return [...html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
}
function part(source, name) {
  const from = source.indexOf(`/* >>> ${name}`), to = source.indexOf(`/* <<< ${name}`);
  if (from < 0 || to < from) throw new Error(`dashboard.html has no part marked ${name}`);
  return source.slice(from, to);
}
export function helpers() {
  const source = read('dashboard.html');
  const names = ['esc', 'safeHref', 'inline', 'markdown', 'splitLines', 'under', 'summaryOf', 'lineKind'];
  return new Function(`${part(source, 'escaping')}\n${part(source, 'markdown')}\nreturn { ${names.join(', ')} };`)();
}
// a top-level function of a script, by name, as text
export function functionText(source, name) {
  const from = source.search(new RegExp(`^ *(?:async )?function ${name}\\(`, 'm'));
  if (from < 0) throw new Error(`no function ${name}`);
  const indent = /^ */.exec(source.slice(from))[0], end = source.indexOf(`\n${indent}}\n`, from);
  return source.slice(from, end + indent.length + 2);
}

// every tag in a piece of HTML, as a browser would cut it: name, attributes, closing or not
const ALLOWED = { p: ['class'], b: [], code: [], pre: [], a: ['href', 'target', 'rel'], strong: [], em: [], h1: [], h2: [], h3: [], hr: [], blockquote: [], ul: [], ol: ['start'], li: [], table: [], tr: [], th: [], td: [] };
export function checkHtml(html, assert) {
  const rest = html.replace(/<(\/?)([a-z][a-z0-9]*)((?: [a-z]+="[^"<>]*")*)>/g, (whole, shut, tag, attributes) => {
    assert.ok(tag in ALLOWED, `a <${tag}> in ${html.slice(0, 200)}`);
    for (const [, name, value] of attributes.matchAll(/ ([a-z]+)="([^"]*)"/g)) {
      assert.ok(ALLOWED[tag].includes(name), `${name} on <${tag}>`);
      if (name === 'href') assert.doesNotMatch(value, /^\s*(?:javascript|data|vbscript|file)|^\/\//i);
    }
    return '';
  });
  assert.doesNotMatch(rest, /[<>]/, `a stray angle bracket in ${html.slice(0, 300)}`);
  // and every tag is closed, in order
  const open = [];
  for (const [, shut, tag] of html.matchAll(/<(\/?)([a-z][a-z0-9]*)[^>]*>/g)) {
    if (tag === 'hr') continue;
    if (!shut) open.push(tag); else assert.equal(open.pop(), tag, `tags out of order in ${html.slice(0, 300)}`);
  }
  assert.deepEqual(open, []);
}
