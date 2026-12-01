import test from 'node:test';
import assert from 'node:assert/strict';
import { helpers, checkHtml } from './pages.mjs';

const { esc, safeHref, inline, markdown, summaryOf, under, splitLines } = helpers();
const is = (source, html) => { assert.equal(markdown(source), html); checkHtml(html, assert); };

test('escaping: nothing that could end a text run or an attribute gets through', () => {
  assert.equal(esc(`<img src="x" onerror='a()'>&\``), '&#60;img src=&#34;x&#34; onerror=&#39;a()&#39;&#62;&#38;&#96;');
  assert.equal(esc('a & b'), 'a &#38; b');
  assert.equal(esc('&lt;'), '&#38;lt;');
  assert.equal(esc(null), ''); assert.equal(esc(undefined), ''); assert.equal(esc(0), '0'); assert.equal(esc(false), 'false');
  assert.equal(esc({ toString: () => '<b>' }), '&#60;b&#62;');
  assert.equal(esc(['<', '>']), '&#60;,&#62;');
  assert.equal(esc('naïve 日本 🙂'), 'naïve 日本 🙂');
});

test('links go to http, https or this server, and nowhere else', () => {
  for (const fine of ['https://example.com', 'HTTP://example.com/a?b=c#d', 'spec.md', 'round-1/checks.md', '/jobs/001/', '#top', '?a=b:c', './a:b', 'a/b:c', '&#106;avascript:x']) assert.equal(safeHref(fine), fine);
  for (const bad of ['javascript:alert(1)', 'JavaScript:alert(1)', 'java\tscript:alert(1)', '\u0001javascript:alert(1)', ' javascript:alert(1)', 'data:text/html,x', 'vbscript:x', 'file:///etc/passwd', 'mailto:a@b',
    '//example.com', '\\\\example.com', '/\\example.com', 'https:example.com', 'https:///x', 'x:y', '', null, undefined]) assert.equal(safeHref(bad), null, String(bad));
});

test('text in a line', () => {
  assert.equal(inline('a **bold** and *slanted* word'), 'a <strong>bold</strong> and <em>slanted</em> word');
  assert.equal(inline('**bold with `code` and *both* in it**'), '<strong>bold with <code>code</code> and <em>both</em> in it</strong>');
  assert.equal(inline('***all of it***'), '<strong><em>all of it</em></strong>');
  assert.equal(inline('`**not bold** <b>`'), '<code>**not bold** &#60;b&#62;</code>');
  assert.equal(inline('``a ` b``'), '<code>a ` b</code>'.replace('` b', '&#96; b'));
  assert.equal(inline('an open ` and **never closed'), 'an open &#96; and **never closed');
  assert.equal(inline('2 * 3 * 4 and src/**/*.ts and test/**/*.ts'), '2 * 3 * 4 and src/**/*.ts and test/**/*.ts');
  assert.equal(inline('snake_case_name __init__'), 'snake_case_name __init__');
  assert.equal(inline('**a *b** c'), '<strong>a *b</strong> c');
  assert.equal(inline(null), ''); assert.equal(inline(undefined), '');
});

test('links in a line', () => {
  assert.equal(inline('[the *docs*](https://example.com/?a=1&b=2)'), '<a href="https://example.com/?a=1&#38;b=2" target="_blank" rel="noopener noreferrer">the <em>docs</em></a>');
  assert.equal(inline('[spec](spec.md)'), '<a href="spec.md" target="_blank" rel="noopener noreferrer">spec</a>');
  for (const no of ['[x](javascript:alert(1))', '[x](javascript:alert)', '[x](//evil.example)', '[x]()', '[](https://a.b)', '[x](data:text/html;base64,AA)', '[x] (https://a.b)', '[x](https://a b)']) assert.doesNotMatch(inline(no), /<a /, no);
  assert.equal(inline('[a](https://x.y/"onmouseover=pwned())'), '<a href="https://x.y/&#34;onmouseover=pwned(" target="_blank" rel="noopener noreferrer">a</a>)');
});

test('blocks', () => {
  is('# One\n## Two ##\n#### Four\n\nA line\nand the next.\n\n---\n* * *', '<h1>One</h1>\n<h2>Two</h2>\n<h3>Four</h3>\n<p>A line and the next.</p>\n<hr>\n<hr>');
  is('> said\n> **twice**\n>\n> - a', '<blockquote><p>said <strong>twice</strong></p>\n<ul><li>a</li></ul></blockquote>');
  is('```js\nif (a < b) **no**\n# no\n```\nafter', '<pre><code>if (a &#60; b) **no**\n# no</code></pre>\n<p>after</p>');
  is('```\nnever closed <b>', '<pre><code>never closed &#60;b&#62;</code></pre>');
  is('', ''); is('\r\n\r\n', ''); is('a\r\nb\rc', '<p>a b c</p>');
  is('#hash', '<p>#hash</p>');
});

test('lists, inside one another, with a line that goes on and boxes', () => {
  is('- a\n- b\n  goes on\n\n- c', '<ul><li>a</li><li>b goes on</li><li>c</li></ul>');
  is('1. a\n   - b\n   - c\n2. d', '<ol><li>a<ul><li>b</li><li>c</li></ul></li><li>d</li></ol>');
  is('3) a\n4) b', '<ol start="3"><li>a</li><li>b</li></ol>');
  is('- [ ] to do\n- [x] done', '<ul><li>☐ to do</li><li>☑ done</li></ul>');
  is('- a\n1. b', '<ul><li>a</li></ul>\n<ol><li>b</li></ol>');
  is('- a\n\t- b\n- c', '<ul><li>a<ul><li>b</li></ul></li><li>c</li></ul>');
  is('- a\n  - b\n  1. c\n- d', '<ul><li>a<ul><li>b</li></ul><ol><li>c</li></ol></li><li>d</li></ul>');
  is('- a\n\nafter', '<ul><li>a</li></ul>\n<p>after</p>');
  is('-5 degrees\n\n-not an item', '<p>-5 degrees</p>\n<p>-not an item</p>');
});

test('tables', () => {
  is('| a | b |\n|---|:-:|\n| `x|y` | 1 \\| 2 |', '<table><tr><th>a</th><th>b</th></tr><tr><td><code>x|y</code></td><td>1 | 2</td></tr></table>');
  is('| not | a table |', '<p>| not | a table |</p>');
  is('| a |\n| - |', '<table><tr><th>a</th></tr></table>');
});

test("a station's file: its verdict as a stamp, and the lines the factory reads", () => {
  is('VERDICT: CHANGES\nLABELS: type-check, <b>\n\n## Summary\nNo.', '<p class="stamp bad">VERDICT: CHANGES</p>\n<p class="head"><b>labels</b> type-check, &#60;b&#62;</p>\n<h2>Summary</h2>\n<p>No.</p>');
  assert.match(markdown('APPROVE\n'), /class="stamp good"/);
  assert.match(markdown('DECISION: NEEDS-INFO'), /class="stamp ask"/);
  assert.match(markdown('DECISION: HOLD\nAFTER: 004'), /class="stamp hold"/);
  assert.doesNotMatch(markdown('APPROVED by all'), /stamp/);
  assert.doesNotMatch(markdown('> VERDICT: PASS'), /stamp/);
});

test('what a file says first', () => {
  assert.deepEqual(summaryOf('VERDICT: PASS — fine\n\n# Review\n\n## Summary\n\nAll of it.\nAnd more.\n\n### Detail\nstill\n\n## Next\nno'), { stamp: 'PASS', body: 'All of it.\nAnd more.\n\n### Detail\nstill' });
  assert.deepEqual(summaryOf('# Request\n\nWrite it.\nSoon.\n\nLater.'), { stamp: '', body: 'Write it.\nSoon.' });
  assert.deepEqual(summaryOf('DECISION: ACCEPT\nSIZE: small\nThe first words.'), { stamp: 'ACCEPT', body: 'The first words.' });
  assert.deepEqual(summaryOf(''), { stamp: '', body: '' });
  assert.deepEqual(summaryOf('VERDICT: PASS'), { stamp: 'PASS', body: '' });
  assert.deepEqual(under(splitLines('## Questions\n1. a\n2. b\n# End'), /^questions?$/i), ['1. a', '2. b']);
  assert.equal(under(['nothing'], /x/), null);
});

const ATTACKS = ['<script>pwned()</script>', '<img src=x onerror=pwned()>', '"><svg onload=pwned()>', "'onmouseover='pwned()", '[x](javascript:pwned())', '[<img src=x onerror=pwned()>](https://a.b)', '[x](https://a.b/"><script>)',
  '`<b>`', '```\n</code></pre><script>\n```', '**<i>**', '*<i>*', '| <b> | ` |\n|---|---|\n| </td><script> | [x](javascript:y) |', '> > <iframe>', '- <a href=x>\n  - "<', '# </h1><script>', 'VERDICT: <script>\nLABELS: <img>',
  '[a[b](https://c.d)](javascript:x)', '![x](x" onerror=pwned())', '<!-- -->', '&lt;script&gt;', '\u0000<b>0\u0000', '`0`\u00000\u0000', '[x](java\nscript:pwned())', '</p>', '1. <li>', '&#x3C;b'];
test('no markup of the source is ever markup of the page', () => {
  for (const a of ATTACKS) {
    for (const source of [a, `- ${a}`, `> ${a}`, `# ${a}`, `**${a}**`, `*${a}*`, `| ${a} |\n|---|\n| ${a} |`, `VERDICT: PASS\n${a}`, `\`\`\`\n${a}\n\`\`\``]) checkHtml(markdown(source), assert);
    checkHtml(inline(a), assert);
  }
});

test('any mix of its marks still gives whole, safe HTML', () => {
  const bits = ['*', '**', '***', '`', '``', '```', '[', '](', ')', 'https://a.b', 'javascript:x', '<b>', '"', "'", '&', '\n', '\n\n', '> ', '- ', '  - ', '1. ', '| ', ' |\n', '|---|\n', '# ', 'word', ' ', '\\', '\\|', 'VERDICT: PASS\n', '\t', '\u0000', '---\n'];
  let seed = 20;
  const next = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  for (let i = 0; i < 4000; i++) {
    let source = '';
    for (let n = 1 + Math.floor(next() * 30); n; n--) source += bits[Math.floor(next() * bits.length)];
    checkHtml(markdown(source), assert);
  }
});

test('a very long file is read in reasonable time, and deep nesting does not overflow', () => {
  const long = 60000;
  const sources = ['*a '.repeat(long), '**a '.repeat(long), 'a** *'.repeat(long), '`'.repeat(long), '` `` '.repeat(long / 2), '['.repeat(long), '[a]('.repeat(long), '[a](b '.repeat(long), '>'.repeat(long), '> '.repeat(long), '- a\n'.repeat(long), '|'.repeat(long),
    '| a |\n|---|\n'.repeat(long / 4), '#'.repeat(long), '\n'.repeat(long), 'word '.repeat(long), Array.from({ length: 2000 }, (_, i) => `${' '.repeat(i)}- a`).join('\n'), '<'.repeat(long), '- '.repeat(long), '* '.repeat(long), '-'.repeat(long), '- - '.repeat(long)];
  for (const source of sources) {
    const began = performance.now(), html = markdown(source), took = performance.now() - began;
    assert.ok(took < 3000, `${source.slice(0, 12)}… took ${Math.round(took)} ms`);
    if (html.length < 300000) checkHtml(html, assert);
  }
});
