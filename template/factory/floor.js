// The floor: the board's jobs as a little backstage office, drawn with three.js (vendor/, MIT), seen from the front.
//
// It shows nothing the lanes above it don't: who is at work on which jobs, and what waits for a person.
// One of each kind of agent is always in the room, whatever number of sessions of that kind are running: in reality
// several jobs at one station are several sessions of the same agent, and here they're one person with more paperwork.
//   Jules, the orchestrator  at the desk between your desk and the floor. Every result is walked to Jules, Jules walks
//                            it on to whoever is next, and Jules is the only one who comes to you
//   Riley, intake            at the podium by the entrance in the back wall; with nothing to read, leans by the door
//                            with a coffee, looking out for what comes in (a new request is fetched from the door)
//   Morgan, spec-writer      Sam, builder        Taylor, approver (the stamp)        at desks of their own
//   Jordan, Alex, Casey, Jamie   the reviewers, side by side at the mixing desk: security, code, ux and ui, or whatever
//                            else the project's config.json calls its own (one with another name takes a seat that
//                            isn't in use; when there is none left, the code reviewer reads for it too)
//   a job                    a folder of paperwork in the job's own colour, on the desk of whoever has it: several
//                            jobs are a stack (six drawn at most), the one on top the one touched last. With a
//                            folder on the desk an agent works there; with none, it hangs out in the lounge or at the
//                            cooler at the front of the room. Jules stays at the desk, and Riley by the door, for IDLE (two minutes) after the
//                            last thing that happened, then hang out too until something comes in
//   it moves on              whoever had it walks it to Jules (a high five), and Jules walks it on to the next desk
//                            (another). Jules does one errand at a time; past three waiting, a folder just goes
//   the checks               no agent: the job's case on the rollers in front of the rack
//   it waits for a person    you sit at your desk. Jules drops the folder in your INBOX (the amber lamp comes on) and
//                            goes straight back to work; once answered, you move it to your OUTBOX, and Jules fetches
//                            it from there in turn. Jules never waits anywhere: on hold, it's left on the lounge's table
//   on hold                  its folder on the lounge's table (on hold for another job, or put on hold by you)
//   merged                   a flight case on the stack by the door with the branch's name over it, and everyone cheers
//   nobody's on it           whoever has only jobs nobody is working on dozes at the desk; only jobs the usage
//                            limit stopped, and its tag says so, and until when
//   sent back                the cat: when the checks fail or a reviewer wants changes, it knocks the mug off
//                            Sam's desk, and says why
//   Quinn, the producer      in the corner at the front right, by a whiteboard: talks an idea through with you on the
//                            board's Talk (talk.py). While an answer is being thought out, at the whiteboard, marker in
//                            hand; otherwise on the pouf beside it with a notebook. When lines from a talk go on the
//                            To do list, Quinn walks the sheet to the tray by the door and comes back
// The neon sign says the project's name and the door's sign its branch: the board's server says both (api.name, api.base).
// mount(host, { open, todo, talk }) returns { update(board, api) }. Nothing here writes anything.
import * as THREE from './vendor/three.module.min.js';

const QUIET = 10 * 60000;                 // without the board's server to say who is really at work: a stage unchanged for this long, and the job is nobody's
const A1 = -1.45, A2 = 0.75;              // the two aisles: in front of the back row, and in front of the middle row
const LINKS = [-9.6, -7.0, -3.4, 1.0, 3.6, 5.6, 9.8];        // where one can cross from one aisle to the other
const DOOR = { x: -10.1, z: -4.2 }, RACK = { x: 6.1, z: -3.4 }, BELT_Z = -2.45, YOU = { x: -6.0, z: -3.1 }, LOUNGE = { x: -9.2, z: 2.6 }, MAINX = 9.4;
// what has no prototype: a name out of board.json is looked up in it
const ROLES = Object.assign(Object.create(null), {
  orchestrator: { color: 0x56617c, dark: 0x2b3142, hat: 'headset', short: 'orchestrator', name: 'orchestrator', who: 'Jules' },
  intake: { color: 0x3fb8ae, dark: 0x1f6f69, hat: 'cap', short: 'intake', name: 'intake', who: 'Riley' },
  'spec-writer': { color: 0x62a7ea, dark: 0x2f5f97, hat: 'beret', short: 'spec', name: 'spec-writer', who: 'Morgan' },
  builder: { color: 0xd8603f, dark: 0x8a3a25, hat: 'hard', short: 'builder', name: 'builder', who: 'Sam' },
  security: { color: 0x5f6fd6, dark: 0x343f8a, hat: 'phones', shades: true, short: 'security', name: 'security reviewer', who: 'Jordan' },
  code: { color: 0x6aa86f, dark: 0x3a6a40, hat: 'phones', short: 'code', name: 'code reviewer', who: 'Alex' },
  ux: { color: 0xe186ad, dark: 0x96486c, hat: 'phones', short: 'ux', name: 'ux reviewer', who: 'Casey' },
  ui: { color: 0xa884e6, dark: 0x5f469a, hat: 'phones', short: 'ui', name: 'ui reviewer', who: 'Jamie' },
  approver: { color: 0xe8e2d2, dark: 0x8d8778, hat: 'top', short: 'approver', name: 'approver', who: 'Taylor' },
  producer: { color: 0xb5704a, dark: 0x5e3a26, collar: 0xe9e6dc, hat: 'beanie', short: 'producer', name: 'producer', who: 'Quinn' },
});
const YOU_LOOK = { color: 0x7d8494, dark: 0x3c414c, collar: 0xf0a73b, hat: 'hood' };        // the person: a plain hoodie, an amber collar (amber means you)
const REVIEWERS = ['security', 'code', 'ux', 'ui'];
const SKIN = [0xf1c9a5, 0xd9a273, 0xa9714b, 0x7a4e32];
const FLOW = [0x38c6d9, 0xe05cc2, 0x8f7bf5, 0x5aa9ff, 0xff8fc7, 0xf2f2ee];        // a job's colour. Never amber: that means you
const BRIGHT = [0xff8fc7, 0x7fd6ff, 0xb49bff, 0x7ff0c8, 0xff9a76, 0x5aa9ff];
const CASE = 0x39445a, TRIM = 0xaab3c2, WARM = 0xffd9a0, AMBER = 0xf0a73b, PASS = 0x5fd38d, FAIL = 0xf07a6e, LEAF = 0x4f9a63;
const PILE = 6;                                                                   // folders drawn on one desk at most
const num = (id) => String(id).slice(0, 3);
const hash = (s) => { let h = 7; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; };
const flowOf = (id) => FLOW[(parseInt(num(id), 10) || hash(id)) % FLOW.length];
const ease = (a, b, k) => a + (b - a) * Math.min(1, k);
const esc = (said) => String(said ?? '').replace(/[<>&"'`]/g, (character) => `&#${character.codePointAt(0)};`);
const P = (x, z, face) => ({ x, z, face });
const toward = (x, z, tx, tz) => Math.atan2(tx - x, tz - z);

export function mount(host, opts = {}) {
  const canvas = host.querySelector('canvas'), tags = host.querySelector('.tags'), cap = host.querySelector('.cap');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene(), camera = new THREE.OrthographicCamera(-10, 10, 5, -5, 0.1, 140);
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  // seconds of nothing happening before Jules leaves the desk, or Riley the door, to hang out; ?floor-idle=<seconds> to try it sooner
  const IDLE = (() => { try { const q = +new URLSearchParams(location.search).get('floor-idle'); return q > 0 ? q : 120; } catch { return 120; } })();
  const sec = () => performance.now() / 1000;

  // ── the makings ─────────────────────────────────────────────────────────────
  const mats = new Map();
  const mat = (color) => mats.get(color) || mats.set(color, new THREE.MeshStandardMaterial({ color, flatShading: true, roughness: 0.86, metalness: 0 })).get(color);
  const lit = (color, on = 0) => new THREE.MeshStandardMaterial({ color: 0x15171b, emissive: color, emissiveIntensity: on, flatShading: true, roughness: 0.6 });
  const put = (parent, geo, material, x, y, z, shadow = true) => {
    const m = new THREE.Mesh(geo, typeof material === 'number' ? mat(material) : material);
    m.position.set(x, y, z); m.castShadow = shadow; m.receiveShadow = true; parent.add(m); return m;
  };
  const box = (p, w, h, d, c, x, y, z, shadow) => put(p, new THREE.BoxGeometry(w, h, d), c, x, y, z, shadow);
  const cyl = (p, rt, rb, h, seg, c, x, y, z, shadow) => put(p, new THREE.CylinderGeometry(rt, rb, h, seg), c, x, y, z, shadow);
  const ball = (p, r, detail, c, x, y, z, shadow) => put(p, new THREE.IcosahedronGeometry(r, detail), c, x, y, z, shadow);
  const group = (p, x = 0, y = 0, z = 0) => { const g = new THREE.Group(); g.position.set(x, y, z); p.add(g); return g; };
  const glow = (p, r, color, x, z) => {
    const m = new THREE.Mesh(new THREE.CircleGeometry(r, 20), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending }));
    m.rotation.x = -Math.PI / 2; m.position.set(x, 0.015, z); p.add(m); return m;
  };
  const paint = (w, h, draw) => { const c = document.createElement('canvas'); c.width = w; c.height = h; draw(c.getContext('2d'), w, h); const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t; };
  // a line of text in the room there is: at its own size, smaller when it is long, and at last cut short with an ellipsis
  function fitText(g, text, wide, size, least, font) {
    let said = String(text), px = size;
    for (;; px -= 2) { g.font = font(px); if (px <= least || g.measureText(said).width <= wide) break; }
    if (g.measureText(said).width > wide) {
      const letters = [...said].slice(0, 60);
      while (letters.length > 1 && g.measureText(`${letters.join('').trimEnd()}…`).width > wide) letters.pop();
      said = `${letters.join('').trimEnd()}…`;
    }
    return said;
  }
  const words = (text, w, h, fg, bg) => paint(256, Math.round(256 * h / w), (g, W, H) => {
    if (bg) { g.fillStyle = bg; g.fillRect(0, 0, W, H); }
    g.fillStyle = fg; g.font = `700 ${Math.round(H * 0.62)}px ui-monospace, Menlo, monospace`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(text, W / 2, H / 2 + H * 0.04);
  });
  const sign = (text, w, h, fg = '#d7dbe2', bg = '#20232a') => new THREE.MeshStandardMaterial({ map: words(text, w, h, fg, bg), roughness: 0.9, flatShading: true });
  const css = (hex) => `#${hex.toString(16).padStart(6, '0')}`;

  // ── light ───────────────────────────────────────────────────────────────────
  const sky = new THREE.HemisphereLight(0xa9b8e0, 0x1a1b20, 1.5); scene.add(sky);
  const key = new THREE.DirectionalLight(0xffe6c4, 2.4);
  key.position.set(6, 15, 11); key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -0.0006; key.shadow.normalBias = 0.03;
  Object.assign(key.shadow.camera, { left: -16, right: 16, top: 11, bottom: -11, near: 1, far: 60 }); key.shadow.camera.updateProjectionMatrix();
  scene.add(key);

  // ── the room: a stage set, open to the front ────────────────────────────────
  const room = group(scene), W0 = -11.9, W1 = 11.4, WIDE = W1 - W0, MID = (W0 + W1) / 2;
  const planks = new THREE.MeshStandardMaterial({ roughness: 0.95, flatShading: true, map: paint(512, 256, (g) => {      // a stage floor: dark boards, a little worn
    g.fillStyle = '#353a45'; g.fillRect(0, 0, 512, 256);
    for (let i = 0; i < 16; i++) {
      g.fillStyle = i % 2 ? 'rgba(255,255,255,.024)' : 'rgba(0,0,0,.05)'; g.fillRect(0, i * 16, 512, 16);
      g.fillStyle = 'rgba(0,0,0,.28)'; g.fillRect(0, i * 16, 512, 1);
      for (let k = 0; k < 3; k++) g.fillRect((hash(`p${i}${k}`) % 512), i * 16, 1, 16);
    }
  }) });
  planks.map.wrapS = planks.map.wrapT = THREE.RepeatWrapping; planks.map.repeat.set(4, 2);
  put(room, new THREE.BoxGeometry(WIDE, 0.4, 8.6), [mat(0x1b1d22), mat(0x1b1d22), planks, mat(0x1b1d22), mat(0x202329), mat(0x1b1d22)], MID, -0.2, 0, false);
  const WALL = 0x343a46, H = 2.7, DW = 1.4;
  // the back wall, with the entrance toward its left end and a painted band
  const L0 = W0, L1 = DOOR.x - DW / 2 - 0.05, R0 = DOOR.x + DW / 2 + 0.05;
  box(room, L1 - L0, H, 0.2, WALL, (L0 + L1) / 2, H / 2, -4.2); box(room, W1 - R0, H, 0.2, WALL, (R0 + W1) / 2, H / 2, -4.2);
  box(room, R0 - L1, H - 2.22, 0.2, WALL, DOOR.x, 2.22 + (H - 2.22) / 2, -4.2);
  for (const [a, b] of [[L0, L1], [R0, W1]]) { box(room, b - a, 0.07, 0.03, 0x2f8f8a, (a + b) / 2, 0.62, -4.09, false); box(room, b - a, 0.12, 0.04, 0x262a32, (a + b) / 2, 0.06, -4.08, false); }
  for (const sx of [-1, 1]) box(room, 0.1, 2.24, 0.26, TRIM, DOOR.x + sx * (DW / 2 + 0.02), 1.12, -4.2, false);       // the frame
  box(room, DW + 0.14, 0.1, 0.26, TRIM, DOOR.x, 2.24, -4.2, false);
  box(room, DW + 0.4, 2.4, 0.1, 0x101216, DOOR.x, 1.1, -4.75, false);                // what's beyond the door: a dark corridor
  box(room, DW + 0.4, 0.06, 0.6, 0x1b1d22, DOOR.x, -0.03, -4.45, false);
  const door = group(room, DOOR.x - DW / 2, 0, -4.14);                               // hinged at its left edge, opens into the room
  box(door, DW, 2.15, 0.07, 0x3f7f8f, DW / 2, 1.08, 0); box(door, 0.08, 0.08, 0.1, TRIM, DW - 0.14, 1.05, 0.06, false);
  const exitLamp = box(room, 0.5, 0.2, 0.06, lit(PASS, 0.9), DOOR.x, 2.45, -4.08, false);
  // the side walls: tall only at the back, so they frame the room and hide nothing
  for (const x of [W0 + 0.1, W1 - 0.1]) { box(room, 0.2, H, 1.6, WALL, x, H / 2, -3.5); box(room, 0.2, 0.42, 7.0, WALL, x, 0.21, 0.8); }
  for (const z of [A1, A2]) for (let i = 0; i < 46; i++) if (i % 2 === 0) box(room, 0.32, 0.012, 0.05, 0x3f8f96, W0 + 0.6 + i * 0.5, 0.006, z, false);   // the aisles, taped on the floor

  const bulbs = [];                                                                    // party lights along the wall
  for (let i = 0; i < 15; i++) { const c = [WARM, 0xff8fc7, 0x7fd6ff, 0xb49bff, 0x7ff0c8][i % 5]; bulbs.push(ball(room, 0.075, 0, lit(c, 1), -8.6 + i * 1.12, 2.55 - Math.sin((i % 4) / 4 * Math.PI) * 0.16, -4.02, false)); }
  const clock = group(room, -8.55, 2.0, -4.08);
  cyl(clock, 0.34, 0.34, 0.05, 12, 0xdfe2e8, 0, 0, 0).rotation.x = Math.PI / 2;
  const hands = [group(clock, 0, 0, 0.04), group(clock, 0, 0, 0.05)];
  box(hands[0], 0.05, 0.2, 0.02, 0x20232a, 0, 0.09, 0, false); box(hands[1], 0.035, 0.3, 0.02, 0x20232a, 0, 0.14, 0, false);
  const neonArt = (name) => paint(512, 134, (g, W, Hh) => {
    const said = fitText(g, name.toUpperCase(), W - 44, 86, 40, (px) => `700 ${px}px ui-rounded, "Arial Rounded MT Bold", system-ui, sans-serif`);
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.shadowColor = '#ff5fb7'; g.shadowBlur = 22; g.fillStyle = '#ffb3de'; g.fillText(said, W / 2, Hh / 2 - 8); g.fillText(said, W / 2, Hh / 2 - 8);
    g.shadowColor = '#5fe0ff'; g.strokeStyle = '#b8f2ff'; g.lineWidth = 6; g.lineCap = 'round'; g.beginPath(); g.moveTo(96, Hh - 20); g.lineTo(W - 96, Hh - 20); g.stroke();
  });
  const neon = put(room, new THREE.PlaneGeometry(3.0, 0.78), new THREE.MeshBasicMaterial({ transparent: true, map: neonArt('Factory') }), -0.75, 1.8, -4.07, false);
  const poster = (x, w, h, draw) => { box(room, w + 0.1, h + 0.1, 0.04, 0x17181c, x, 1.68, -4.09, false); put(room, new THREE.PlaneGeometry(w, h), new THREE.MeshStandardMaterial({ map: paint(120, Math.round(120 * h / w), draw), roughness: 0.9 }), x, 1.68, -4.06, false); };
  poster(-3.85, 0.74, 1.0, (g, W, Hh) => { g.fillStyle = '#2b2d6e'; g.fillRect(0, 0, W, Hh); for (let i = 0; i < 9; i++) { g.fillStyle = ['#ff5fb7', '#5fe0ff', '#b49bff'][i % 3]; g.beginPath(); g.arc(W / 2, Hh * 0.62, 78 - i * 9, Math.PI, 0); g.fill(); } g.fillStyle = '#f2f2ee'; g.fillRect(14, Hh - 26, W - 28, 6); });
  // the running order, between the neon and the rack, as a backstage wall has one: about when each job on the
  // line is done (the board's api.eta, worked out again as things change)
  const orderCanvas = document.createElement('canvas'); orderCanvas.width = 1280; orderCanvas.height = 560;
  const orderTex = new THREE.CanvasTexture(orderCanvas); orderTex.colorSpace = THREE.SRGBColorSpace; orderTex.anisotropy = 4;
  const ORDERX = 2.75;
  box(room, 3.52, 1.62, 0.05, 0x5a4030, ORDERX, 1.72, -4.09, false);
  const orderBoard = put(room, new THREE.PlaneGeometry(3.4, 1.5), new THREE.MeshBasicMaterial({ map: orderTex }), ORDERX, 1.72, -4.06, false);
  orderBoard.name = 'running order';
  for (const x of [ORDERX - 1.5, ORDERX + 1.5]) ball(room, 0.035, 0, 0xd9d4c7, x, 2.46, -4.04, false);          // the two pins it hangs from
  let orderKey = null;
  function drawRunningOrder(board, api) {
    const now = Date.now(), etas = (api && api.eta) || {}, jobs = ((board && board.jobs) || []).filter((j) => etas[j.id]);
    const at = (iso) => { const d = new Date(iso); return (d.toDateString() === new Date().toDateString() ? '' : d.toLocaleDateString([], { weekday: 'short' }) + ' ') + d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); };
    const rows = jobs.map((j) => { const e = etas[j.id];
      return { id: j.id, t: e.likely ? Date.parse(e.likely) : Infinity, time: e.waits === 'you' ? 'YOU' : e.likely ? at(e.likely) : 'later',
        more: e.waits === 'you' ? `then ~${Math.round(e.minutes)} min` : e.likely && e.longer ? `or ${at(e.longer)}` : e.after ? `after ${e.after.map(num).join(', ')}` : '',
        you: e.waits === 'you', hold: j.stage === 'on-hold' }; })
      .sort((a, b) => (a.you !== b.you ? (a.you ? -1 : 1) : a.t - b.t || String(a.id).localeCompare(String(b.id))));
    const key = JSON.stringify([rows, api && api.estimates && api.estimates.accuracy, Math.floor(now / 60000)]);
    if (key === orderKey) return;
    orderKey = key;
    const g = orderCanvas.getContext('2d'), W = orderCanvas.width, H = orderCanvas.height, hand = '"Marker Felt", "Chalkboard SE", "Comic Sans MS", system-ui, sans-serif';
    g.fillStyle = '#23292b'; g.fillRect(0, 0, W, H);
    for (let i = 0; i < 60; i++) { g.fillStyle = `rgba(255,255,255,${0.012 + (hash(`c${i}`) % 10) / 900})`; g.fillRect(hash(`x${i}`) % W, hash(`y${i}`) % H, 60 + hash(`w${i}`) % 140, 3); }      // chalk dust
    g.textBaseline = 'middle'; g.textAlign = 'left';
    g.fillStyle = '#f2efe6'; g.font = `700 64px ${hand}`; g.fillText('RUNNING ORDER', 44, 58);
    g.fillStyle = '#9fa8a6'; g.font = `38px ${hand}`; g.textAlign = 'right'; g.fillText('done about', W - 44, 62); g.textAlign = 'left';
    g.strokeStyle = 'rgba(242,239,230,.55)'; g.lineWidth = 3; g.beginPath(); g.moveTo(44, 112); g.lineTo(W - 44, 114); g.stroke();
    if (!rows.length) { g.fillStyle = '#c9cfcd'; g.font = `40px ${hand}`; g.fillText('nothing on the line', 40, 190); orderTex.needsUpdate = true; return; }
    const shown = rows.slice(0, 4);
    shown.forEach((r, i) => {
      const y = 178 + i * 96, colour = css(flowOf(r.id));
      g.fillStyle = colour; g.fillRect(44, y - 24, 40, 48);
      g.fillStyle = '#f2efe6'; g.font = `700 58px ${hand}`; g.fillText(num(r.id), 104, y);
      g.fillStyle = r.hold ? '#b9aee6' : '#d8dcda'; g.font = `44px ${hand}`;
      let name = String(r.id).replace(/^\d+-?/, '').replace(/-/g, ' ');
      while (name.length > 4 && g.measureText(name).width > 400) name = name.slice(0, -2);
      g.fillText(name === String(r.id).replace(/^\d+-?/, '').replace(/-/g, ' ') ? name : `${name.trimEnd()}…`, 250, y);
      g.textAlign = 'right';
      g.fillStyle = r.you ? '#f0a73b' : '#f2efe6'; g.font = `700 60px ${hand}`; g.fillText(r.time, W - 290, y);
      g.fillStyle = '#9fa8a6'; g.font = `36px ${hand}`; g.fillText(r.more, W - 44, y + 2);
      g.textAlign = 'left';
    });
    const acc = (api && api.estimates && api.estimates.accuracy) || {};
    g.fillStyle = '#9fa8a6'; g.font = `30px ${hand}`;
    g.fillText(rows.length > shown.length ? `+ ${rows.length - shown.length} more on the board` : '', 104, H - 34);
    g.textAlign = 'right'; g.fillText(acc.last ? `last ${acc.last}: ${acc.within} within 30%` : 'still learning', W - 44, H - 34); g.textAlign = 'left';
    orderTex.needsUpdate = true;
  }
  for (const x of [-2.15, 0.6]) { box(room, 0.7, 0.16, 0.2, 0x8a5a3c, x, 0.98, -3.98, false); for (let i = 0; i < 4; i++) { const l = put(room, new THREE.ConeGeometry(0.07, 0.42, 4), LEAF, x - 0.24 + i * 0.16, 0.86 - (i % 2) * 0.08, -3.9, false); l.rotation.x = Math.PI; } ball(room, 0.07, 0, [0xff8fc7, 0xb49bff][x > 0 ? 1 : 0], x + 0.05, 1.14, -3.96, false); ball(room, 0.06, 0, 0x7fd6ff, x - 0.18, 1.12, -3.96, false); }

  // the door to the branch everything merges into, its name over it: where what's merged is stacked
  box(room, 2.7, 2.15, 0.08, 0x3d434e, MAINX, 1.08, -4.08);
  for (let i = 0; i < 7; i++) box(room, 2.7, 0.03, 0.1, 0x4c535f, MAINX, 0.25 + i * 0.3, -4.07, false);
  const doorArt = (branch) => paint(512, 126, (g, W, Hh) => {
    g.fillStyle = '#1b1d22'; g.fillRect(0, 0, W, Hh);
    const said = fitText(g, branch.toUpperCase(), W - 44, 78, 34, (px) => `700 ${px}px ui-monospace, Menlo, monospace`);
    g.fillStyle = '#e4e6ea'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(said, W / 2, Hh / 2 + 4);
  });
  const doorSign = put(room, new THREE.PlaneGeometry(1.7, 0.42), new THREE.MeshStandardMaterial({ map: doorArt('main'), roughness: 0.9, flatShading: true }), MAINX - 0.15, 2.42, -4.08, false);
  // both signs are painted again when the server has said the names, and kept when it stops answering
  let signsSay = JSON.stringify(['Factory', 'main']);
  let base = 'main';
  function drawSigns(api) {
    if (!api) return;
    const word = (said, plain) => (typeof said === 'string' && said.trim() ? said.trim() : plain);
    base = word(api.base, 'main');
    const name = word(api.name, 'Factory'), key = JSON.stringify([name, base]);
    if (key === signsSay) return;
    signsSay = key;
    for (const [on, art] of [[neon, neonArt(name)], [doorSign, doorArt(base)]]) { on.material.map.dispose(); on.material.map = art; on.material.needsUpdate = true; }
  }
  cyl(room, 0.06, 0.08, 0.1, 6, 0x3d434e, MAINX + 1.15, 2.3, -4.02, false);
  const beacon = ball(room, 0.1, 0, lit(AMBER, 0), MAINX + 1.15, 2.42, -4.02, false);
  const stack = group(room);

  // furniture: a road case on casters; a stool; plants
  const roadCase = (p, w, h, d, x, z, color = CASE) => {
    const g = group(p, x, 0, z);
    box(g, w, h, d, color, 0, 0.1 + h / 2, 0);
    for (const sx of [-1, 1]) { box(g, 0.04, h + 0.02, d + 0.02, TRIM, sx * w / 2, 0.1 + h / 2, 0, false); for (const sz of [-1, 1]) ball(g, 0.055, 0, 0x17181c, sx * (w / 2 - 0.1), 0.055, sz * (d / 2 - 0.08), false); }
    box(g, w + 0.02, 0.04, d + 0.02, TRIM, 0, 0.1 + h, 0, false);
    return g;
  };
  const stool = (p, x, z, color = 0x555d6b) => { cyl(p, 0.17, 0.15, 0.06, 8, color, x, 0.33, z); cyl(p, 0.03, 0.05, 0.3, 5, 0x30343c, x, 0.15, z, false); };
  const plant = (kind, x, z, pot = 0x8a5a3c, s = 1) => {
    const g = group(room, x, 0, z); g.scale.setScalar(s);
    cyl(g, 0.2, 0.15, 0.3, 7, pot, 0, 0.15, 0);
    if (kind === 'fern') for (let i = 0; i < 6; i++) { const l = put(g, new THREE.ConeGeometry(0.1, 0.62, 4), i % 2 ? 0x5fb074 : LEAF, Math.cos(i * 1.05) * 0.12, 0.56, Math.sin(i * 1.05) * 0.12); l.rotation.set(Math.sin(i * 1.05) * 0.55, 0, -Math.cos(i * 1.05) * 0.55); }
    if (kind === 'tree') { cyl(g, 0.045, 0.06, 1.0, 5, 0x6b4a34, 0, 0.8, 0); ball(g, 0.36, 0, 0x4f9a63, 0, 1.45, 0); ball(g, 0.27, 0, 0x5fb074, 0.24, 1.2, 0.1); ball(g, 0.25, 0, 0x3f8553, -0.22, 1.22, -0.08); ball(g, 0.2, 0, 0x6fc487, 0.05, 1.75, 0.05); }
    if (kind === 'snake') for (let i = 0; i < 5; i++) { const l = box(g, 0.07, 0.5 + (i % 3) * 0.18, 0.03, i % 2 ? 0x5fb074 : 0x3f8553, Math.cos(i * 1.3) * 0.08, 0.55 + (i % 3) * 0.09, Math.sin(i * 1.3) * 0.08); l.rotation.y = i * 0.7; l.rotation.z = Math.cos(i * 1.3) * 0.14; }
    if (kind === 'flower') { for (let i = 0; i < 5; i++) { cyl(g, 0.015, 0.015, 0.34, 4, 0x3f8553, Math.cos(i * 1.26) * 0.09, 0.46, Math.sin(i * 1.26) * 0.09, false); ball(g, 0.075, 0, BRIGHT[i % BRIGHT.length], Math.cos(i * 1.26) * 0.11, 0.66 + (i % 2) * 0.06, Math.sin(i * 1.26) * 0.11); } }
    if (kind === 'cactus') { cyl(g, 0.11, 0.12, 0.5, 6, 0x5fb074, 0, 0.55, 0); cyl(g, 0.06, 0.06, 0.22, 5, 0x5fb074, 0.16, 0.6, 0); ball(g, 0.05, 0, 0xff8fc7, 0, 0.83, 0, false); }
    return g;
  };

  // where people go. A place has a spot, the way it faces, its aisle, and its way out to that aisle (`out`, from the
  // spot outwards, ending on the aisle), so nobody walks through the furniture; `hand` is where someone stands to
  // hand its owner a folder, or fetch one
  const tmp = new THREE.Vector3();
  const place = (x, z, face, aisle, out = null, more = {}) => ({ x, z, face, aisle, out: (out || [P(x, aisle)]).map((q) => P(q.x, q.z)), sit: false, by: null, ...more });
  const handOf = (s) => {
    const side = s.out.length > 1;                                                   // its owner is reached from the side, or from behind
    const x = side ? s.out[0].x : s.x, z = side ? s.out[0].z : (s.z + s.aisle) / 2;
    return place(x, z, toward(x, z, s.x, s.z), s.aisle, side ? s.out.slice(1) : null);
  };
  const desks = [];
  const deskAt = (s) => { s.hand = handOf(s); desks.push(s); return s; };

  // the entrance in the back wall: the podium by it, where intake reads what comes in, and the tray of requests
  const DOORIN = place(DOOR.x, -3.55, Math.PI, A1), LEAN = place(-9.05, -3.62, -Math.PI / 2, A1, null, { pose: 'lean' });
  const POD = { x: -8.3, z: -2.45 };
  box(room, 0.62, 0.95, 0.42, 0x3f7f8f, POD.x, 0.475, POD.z); box(room, 0.7, 0.05, 0.5, TRIM, POD.x, 0.97, POD.z, false);
  put(room, new THREE.PlaneGeometry(0.46, 0.15), sign('INTAKE', 0.46, 0.15, '#bfe9e5', '#1f4f4a'), POD.x, 0.72, POD.z + 0.215, false);
  const podium = deskAt(place(POD.x, POD.z - 0.55, 0, A1, [P(POD.x + 0.75, POD.z - 0.55), P(POD.x + 0.75, A1)], { pool: glow(room, 0.95, WARM, POD.x, POD.z - 0.3), tray: (i) => tmp.set(POD.x, 1.01 + i * 0.045, POD.z) }));
  const TRAY = { x: -11.3, z: -3.55 };
  roadCase(room, 0.8, 0.5, 0.6, TRAY.x, TRAY.z, 0x4a5262);
  box(room, 0.5, 0.05, 0.4, 0x8b93a1, TRAY.x, 0.67, TRAY.z, false);
  const papers = []; for (let i = 0; i < 12; i++) { const p = box(room, 0.4, 0.022, 0.3, 0xe9e6dc, TRAY.x, 0.71 + i * 0.024, TRAY.z, false); p.rotation.y = ((hash(`s${i}`) % 9) - 4) * 0.035; p.visible = false; papers.push(p); }

  // your desk, with you at it: Jules drops a job that needs you in the INBOX and goes back to work; when you've
  // answered, you put it in the OUTBOX, and Jules picks it up from there when free
  box(room, 1.9, 0.08, 0.8, 0x9a6b45, YOU.x, 0.74, YOU.z); for (const sx of [-1, 1]) box(room, 0.1, 0.7, 0.7, 0x6b4a34, YOU.x + sx * 0.85, 0.35, YOU.z);
  box(room, 1.6, 0.5, 0.05, 0x6b4a34, YOU.x, 0.43, YOU.z + 0.3, false);
  put(room, new THREE.PlaneGeometry(0.62, 0.2), new THREE.MeshBasicMaterial({ map: words('YOU', 0.62, 0.2, '#f0a73b', '#2a2723') }), YOU.x, 0.48, YOU.z + 0.33, false);
  box(room, 0.62, 0.1, 0.6, 0x8a3a4a, YOU.x, 0.4, YOU.z - 0.72); box(room, 0.62, 0.9, 0.1, 0x8a3a4a, YOU.x, 0.85, YOU.z - 1.0); cyl(room, 0.05, 0.05, 0.36, 5, 0x30343c, YOU.x, 0.18, YOU.z - 0.72, false);
  cyl(room, 0.09, 0.11, 0.03, 8, 0x30343c, YOU.x - 0.8, 0.795, YOU.z - 0.28, false); cyl(room, 0.015, 0.015, 0.3, 4, 0x30343c, YOU.x - 0.8, 0.94, YOU.z - 0.28, false);
  const shade = cyl(room, 0.07, 0.17, 0.14, 7, new THREE.MeshStandardMaterial({ color: 0x5a4a30, emissive: AMBER, emissiveIntensity: 0, flatShading: true, roughness: 0.8 }), YOU.x - 0.8, 1.13, YOU.z - 0.28, false);
  const INBOX = { x: YOU.x - 0.5, z: YOU.z + 0.1 }, OUTBOX = { x: YOU.x + 0.5, z: YOU.z + 0.1 };
  for (const [b, word] of [[INBOX, 'INBOX'], [OUTBOX, 'OUTBOX']]) {                  // two wire trays, labelled on their fronts
    box(room, 0.44, 0.025, 0.34, 0x30343c, b.x, 0.79, b.z, false);
    for (const sz of [-1, 1]) box(room, 0.44, 0.07, 0.02, 0x4c535f, b.x, 0.82, b.z + sz * 0.17, false);
    for (const sx of [-1, 1]) box(room, 0.02, 0.07, 0.34, 0x4c535f, b.x + sx * 0.22, 0.82, b.z, false);
    put(room, new THREE.PlaneGeometry(0.36, 0.08), sign(word, 0.36, 0.08, '#f0c27a', '#2a2723'), b.x, 0.82, b.z + 0.185, false);
  }
  box(room, 0.36, 0.022, 0.24, 0x8b93a1, YOU.x, 0.79, YOU.z - 0.2, false);           // your laptop, its back to the room
  const yourLid = group(room, YOU.x, 0.8, YOU.z - 0.08); yourLid.rotation.x = 0.4; box(yourLid, 0.36, 0.2, 0.02, 0x8b93a1, 0, 0.1, 0, false);
  const amberPool = glow(room, 2.0, AMBER, YOU.x, YOU.z + 0.7);
  const YOUR = place(YOU.x, YOU.z + 0.85, Math.PI, A1);                               // where Jules stands to leave a folder, or fetch it
  // over your desk, a screen with the plan's usage, drawn as /usage draws it in the terminal (the board's api.usage)
  const usageCanvas = document.createElement('canvas'); usageCanvas.width = 1024; usageCanvas.height = 330;
  const usageTex = new THREE.CanvasTexture(usageCanvas); usageTex.colorSpace = THREE.SRGBColorSpace; usageTex.anisotropy = 4;
  box(room, 3.12, 1.08, 0.06, 0x17181c, YOU.x, 1.95, -4.08, false);
  const usageScreen = put(room, new THREE.PlaneGeometry(3.0, 0.97), new THREE.MeshBasicMaterial({ map: usageTex }), YOU.x, 1.95, -4.045, false);
  usageScreen.name = 'usage';
  let usageKey = null;
  function drawUsageScreen(u) {
    const now = Date.now(), ws = Object.entries((u && u.windows) || {}).filter(([k]) => k === 'five_hour' || k === 'seven_day')
      .sort(([a], [b]) => (a === 'five_hour' ? -1 : 1)).map(([k, w]) => ({ k, used: w.resets * 1000 <= now ? null : w.used, resets: w.resets * 1000, over: w.resets * 1000 <= now }));
    const key = JSON.stringify([u && u.at, ws, Math.floor(now / 60000)]);
    if (key === usageKey) return;
    usageKey = key;
    const g = usageCanvas.getContext('2d'), W = usageCanvas.width, H = usageCanvas.height, mono = 'ui-monospace, "SF Mono", Menlo, monospace';
    g.fillStyle = '#0c0e11'; g.fillRect(0, 0, W, H); g.textBaseline = 'top'; g.textAlign = 'left';
    g.fillStyle = '#7d8590'; g.font = `500 30px ${mono}`; g.fillText('> /usage', 34, 24);
    const at = (t) => { const d = new Date(t); return (d.toDateString() === new Date().toDateString() ? '' : d.toLocaleDateString([], { weekday: 'short' }) + ' ') + d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); };
    if (u && now - u.at * 1000 > 30 * 60000) { g.textAlign = 'right'; g.fillText(`as of ${Math.max(1, Math.round((now - u.at * 1000) / 3600000))} h ago`, W - 34, 24); g.textAlign = 'left'; }
    if (!ws.length) { g.fillStyle = '#c3c7ce'; g.font = `600 44px ${mono}`; g.fillText('no figures yet', 34, 120); g.fillStyle = '#9da3ad'; g.font = `30px ${mono}`; g.fillText('they come with an answer in a terminal', 34, 190); usageTex.needsUpdate = true; return; }
    ws.forEach((w, i) => {                       // side by side: the session, the week
      const x = 34 + i * 500, y = 84, cells = 16, cw = 24, full = Math.max(0, Math.min(100, w.used || 0)) / 100 * cells;
      g.fillStyle = '#e4e6ea'; g.font = `600 38px ${mono}`; g.fillText(w.k === 'five_hour' ? 'Session' : 'Week', x, y);
      const color = w.used >= 90 ? '#f07a6e' : w.used >= 75 ? '#ff9166' : '#6cb2ff';
      g.fillStyle = color; g.font = `700 46px ${mono}`; g.textAlign = 'right'; g.fillText(w.used == null ? '—' : `${Math.round(w.used)}%`, x + cells * cw - 3, y - 6); g.textAlign = 'left';
      for (let c = 0; c < cells; c++) {         // a bar of blocks, the last one part-filled, as the terminal draws it
        const part = Math.max(0, Math.min(1, full - c));
        g.fillStyle = '#262a31'; g.fillRect(x + c * cw, y + 62, cw - 4, 54);
        if (part > 0) { g.fillStyle = color; g.fillRect(x + c * cw, y + 62, (cw - 4) * part, 54); }
      }
      g.fillStyle = '#9da3ad'; g.font = `30px ${mono}`; g.fillText(w.over ? `started again ${at(w.resets)}` : `resets ${at(w.resets)}`, x, y + 140);
    });
    usageTex.needsUpdate = true;
  }
  drawUsageScreen(null);
  // the cooler, against the front of the room between the lounge and the mixing desk, its tap to the room; three places to stand with a cup, reached from the front aisle
  const COOL = { x: -2.6, z: 3.95 };
  box(room, 0.42, 0.74, 0.42, 0xdfe2e8, COOL.x, 0.37, COOL.z); box(room, 0.1, 0.06, 0.08, 0x62a7ea, COOL.x, 0.5, COOL.z - 0.23, false);
  cyl(room, 0.17, 0.19, 0.46, 8, new THREE.MeshStandardMaterial({ color: 0x7fc4f2, transparent: true, opacity: 0.72, flatShading: true, roughness: 0.3 }), COOL.x, 0.98, COOL.z, false);
  const bubble = ball(room, 0.035, 0, 0xe8f6ff, COOL.x, 0.85, COOL.z, false);
  const cooler = [[COOL.x - 0.75, COOL.z - 0.4], [COOL.x + 0.75, COOL.z - 0.4], [COOL.x - 0.1, COOL.z - 1.05]].map(([x, z]) => place(x, z, toward(x, z, COOL.x, COOL.z - 0.2), A2, null, { pose: 'stand' }));

  // Jules's desk, between you and the floor: every result comes here, and goes on from here
  const JD = { x: -2.6, z: -2.5 };
  box(room, 1.5, 0.07, 0.72, 0x9a6b45, JD.x, 0.74, JD.z); for (const sx of [-1, 1]) box(room, 0.08, 0.7, 0.66, 0x6b4a34, JD.x + sx * 0.7, 0.35, JD.z);
  box(room, 1.34, 0.46, 0.04, 0x6b4a34, JD.x, 0.45, JD.z + 0.3, false);
  put(room, new THREE.PlaneGeometry(0.9, 0.17), sign('ORCHESTRATOR', 0.9, 0.17, '#cfd5e2', '#2b3142'), JD.x, 0.5, JD.z + 0.325, false);
  box(room, 0.42, 0.28, 0.035, 0x20232a, JD.x + 0.42, 0.98, JD.z - 0.02, false).rotation.y = -0.35; cyl(room, 0.02, 0.05, 0.1, 5, 0x30343c, JD.x + 0.42, 0.8, JD.z - 0.02, false);
  box(room, 0.4, 0.05, 0.3, 0x30343c, JD.x - 0.45, 0.8, JD.z + 0.05, false);         // the in-tray
  const julesMark = ball(room, 0.045, 0, lit(WARM, 0), JD.x + 0.42, 1.16, JD.z - 0.02, false);
  stool(room, JD.x, JD.z - 0.6, 0x8a3a4a);
  const jules = deskAt(place(JD.x, JD.z - 0.6, 0, A1, [P(JD.x + 1.0, JD.z - 0.6), P(JD.x + 1.0, A1)], { sit: true, mark: julesMark, pool: glow(room, 1.05, WARM, JD.x, JD.z - 0.3), tray: (i) => tmp.set(JD.x - 0.45, 0.84 + i * 0.045, JD.z + 0.05) }));
  // whoever brings Jules a folder while others are bringing theirs waits in line beside the desk
  const julesLine = [jules.hand, ...[0.75, 1.5].map((dx) => place(JD.x + 1.0 + dx, JD.z - 0.6, -Math.PI / 2, A1, [P(JD.x + 1.0 + dx, A1)]))];

  // a road-case desk with a laptop, a mug the cat has its eye on, and a stool behind it
  const caseDesk = (x, z, w, color, mugColor, more = {}) => {
    const g = roadCase(room, w, 0.62, 0.6, x, z, color);
    box(g, 0.42, 0.03, 0.28, 0x8b93a1, 0.12, 0.775, -0.04, false);
    const lid = group(g, 0.12, 0.79, 0.1); lid.rotation.x = 0.28;
    box(lid, 0.42, 0.27, 0.025, 0x8b93a1, 0, 0.135, 0, false);
    const mark = box(lid, 0.12, 0.08, 0.01, lit(WARM, 0), 0, 0.15, 0.018, false);
    const mug = cyl(g, 0.045, 0.04, 0.09, 6, mugColor, w / 2 - 0.16, 0.8, 0.06, false);
    stool(g, 0, -0.62, BRIGHT[hash(x) % BRIGHT.length]);
    const u = { g, mug, x, z, w };
    return Object.assign(deskAt(place(x, z - 0.62, 0, A1, [P(x + (more.side || 1) * (w / 2 + 0.38), z - 0.62), P(x + (more.side || 1) * (w / 2 + 0.38), A1)], { sit: true, mark, unit: u, pool: glow(g, 1.15, WARM, 0, -0.3), tray: (i) => tmp.set(x - w / 2 + 0.3, 0.8 + i * 0.045, z + 0.04) })), more);
  };
  const specDesk = caseDesk(-5.2, -0.15, 1.3, CASE, BRIGHT[1], { side: -1 });
  const buildDesk = caseDesk(-1.6, -0.15, 1.8, 0x5a3a30, BRIGHT[0], { side: 1 });
  box(buildDesk.unit.g, 0.34, 0.06, 0.06, 0x8a3a25, -0.15, 0.79, -0.1, false); box(buildDesk.unit.g, 0.06, 0.22, 0.06, 0x30343c, -0.32, 0.86, -0.1, false);      // a hammer by the laptop

  // the rack that runs the checks: two meters for eyes, a row of lamps for a mouth, rollers in front of it
  const rack = group(room, RACK.x, 0, RACK.z);
  box(rack, 1.5, 2.0, 0.8, 0x343a46, 0, 1.1, 0); box(rack, 1.56, 0.05, 0.86, TRIM, 0, 2.12, 0, false);
  for (const sx of [-1, 1]) box(rack, 0.05, 2.02, 0.84, 0x7fd6ff, sx * 0.76, 1.1, 0, false);
  const needles = [-1, 1].map((sx) => {
    const m = cyl(rack, 0.24, 0.24, 0.04, 10, 0xe6e8ec, sx * 0.36, 1.62, 0.41, false); m.rotation.x = Math.PI / 2;
    const n = group(rack, sx * 0.36, 1.52, 0.44); box(n, 0.03, 0.26, 0.01, 0x20232a, 0, 0.11, 0, false); return n;
  });
  const leds = [-2, -1, 0, 1, 2].map((i) => box(rack, 0.14, 0.09, 0.03, lit(PASS, 0), i * 0.2, 1.1, 0.41, false));
  for (let i = 0; i < 4; i++) box(rack, 1.2, 0.02, 0.02, 0x20232a, 0, 0.35 + i * 0.14, 0.41, false);
  box(room, 3.2, 0.06, 0.62, 0x4c535f, RACK.x - 0.2, 0.4, BELT_Z); for (const x of [-1.5, -0.2, 1.1]) for (const sz of [-1, 1]) box(room, 0.06, 0.38, 0.06, 0x30343c, RACK.x + x, 0.19, BELT_Z + sz * 0.26, false);
  const rollers = []; for (let i = 0; i < 12; i++) { const r = cyl(room, 0.04, 0.04, 0.56, 6, 0x9aa3b2, RACK.x - 1.65 + i * 0.26, 0.45, BELT_Z, false); r.rotation.x = Math.PI / 2; rollers.push(r); }
  const belt = group(room);
  const RACKED = place(RACK.x - 2.15, -1.95, toward(RACK.x - 2.15, -1.95, RACK.x - 1.4, BELT_Z), A1);

  // the stage manager's desk, with the stamp: the approver's
  const SM = { x: 7.4, z: -0.15 }, stampDesk = roadCase(room, 1.2, 0.62, 0.6, SM.x, SM.z, 0x4a3f6b);
  const stamp = group(stampDesk, 0.3, 0.76, 0); cyl(stamp, 0.07, 0.09, 0.07, 6, 0x8a3a25, 0, 0.035, 0, false); cyl(stamp, 0.03, 0.03, 0.14, 5, 0x30343c, 0, 0.13, 0, false);
  stool(room, SM.x, SM.z - 0.62, 0xff8fc7);
  const approveDesk = deskAt(place(SM.x, SM.z - 0.62, 0, A1, [P(SM.x + 0.98, SM.z - 0.62), P(SM.x + 0.98, A1)], { sit: true, pool: glow(room, 1.1, WARM, SM.x, SM.z - 0.3), tray: (i) => tmp.set(SM.x - 0.25, 0.8 + i * 0.045, SM.z) }));

  // the mixing desk, where a job is listened to: the four reviewers side by side behind it, facing you
  const MIX = { x: 2.4, z: 2.3 }, mixer = group(room, MIX.x, 0, MIX.z);
  box(mixer, 4.5, 0.62, 0.62, CASE, 0, 0.36, 0); box(mixer, 4.56, 0.06, 0.74, 0x20232a, 0, 0.72, 0, false);
  for (const sx of [-1, 1]) box(mixer, 0.06, 0.74, 0.74, 0xb49bff, sx * 2.26, 0.4, 0, false);
  const faders = []; for (let i = 0; i < 24; i++) { box(mixer, 0.05, 0.04, 0.12, 0xd9dde4, -2.02 + i * 0.176, 0.77, ((hash(`f${i}`) % 9) - 4) * 0.03, false); faders.push(box(mixer, 0.05, 0.03, 0.05, lit(BRIGHT[i % 4], 0), -2.02 + i * 0.176, 0.765, 0.26, false)); }
  const consoles = {};
  for (const [i, n] of REVIEWERS.entries()) {
    const x = MIX.x - 1.65 + i * 1.1;
    stool(room, x, MIX.z - 0.62, BRIGHT[i]);
    consoles[n] = deskAt(place(x, MIX.z - 0.62, 0, A2, null, { sit: true, tray: (k) => tmp.set(x + 0.28, 0.79 + k * 0.045, MIX.z - 0.1) }));
  }
  const mixPool = glow(room, 2.6, 0xb49bff, MIX.x, MIX.z - 0.4);

  // the lounge: where whoever has nothing on the desk hangs out, and where a job on hold waits on the table
  const LC = -7.2;                                                                      // the lounge's way in and out, past the sofa's end
  cyl(room, 2.25, 2.25, 0.02, 16, 0x4a3f7a, LOUNGE.x, 0.012, LOUNGE.z, false); cyl(room, 1.7, 1.7, 0.022, 16, 0x2f7f86, LOUNGE.x, 0.016, LOUNGE.z, false); cyl(room, 1.05, 1.05, 0.024, 16, 0x6b4fa8, LOUNGE.x, 0.02, LOUNGE.z, false);
  cyl(room, 0.46, 0.46, 0.06, 10, 0x9a6b45, LOUNGE.x, 0.3, LOUNGE.z); cyl(room, 0.07, 0.1, 0.28, 6, 0x6b4a34, LOUNGE.x, 0.14, LOUNGE.z, false);
  for (const [i, a] of [0.4, 2.3, 4.4].entries()) cyl(room, 0.045, 0.04, 0.09, 6, BRIGHT[i * 2], LOUNGE.x + Math.cos(a) * 0.3, 0.375, LOUNGE.z + Math.sin(a) * 0.3, false);
  const SOFA = { x: -9.2, z: 1.35 };
  box(room, 2.9, 0.3, 0.82, 0x2f8f8a, SOFA.x, 0.19, SOFA.z + 0.1); box(room, 2.9, 0.74, 0.22, 0x27787a, SOFA.x, 0.45, SOFA.z - 0.3);
  for (const sx of [-1, 1]) box(room, 0.2, 0.5, 0.82, 0x27787a, SOFA.x + sx * 1.52, 0.3, SOFA.z + 0.1);
  const lounge = [];
  for (const [i, x] of [-0.9, 0, 0.9].entries()) {
    const c = box(room, 0.3, 0.3, 0.3, [0xff8fc7, 0xb49bff, 0xff9a76][i], SOFA.x + x - 0.32, 0.52, SOFA.z - 0.12, false); c.rotation.set(0.3, 0.5, 0.2);
    lounge.push(place(SOFA.x + x, SOFA.z + 0.22, 0, A2, [P(LC, SOFA.z + 0.22), P(LC, A2)], { sit: true, pose: 'sofa' }));
  }
  for (const [i, [x, z, out]] of [[-10.5, 3.0, [P(-10.5, 4.05), P(LC, 4.05)]], [-7.9, 3.0, []], [-9.2, 3.7, [P(-9.2, 4.05), P(LC, 4.05)]]].entries()) {
    const p = ball(room, 0.3, 1, [0xff8fc7, 0x5aa9ff, 0xff9a76][i], x, 0.19, z); p.scale.set(1, 0.62, 1);
    lounge.push(place(x, z, toward(x, z, LOUNGE.x, LOUNGE.z), A2, [...out, P(LC, z === 3.7 ? 4.05 : z), P(LC, A2)], { sit: true, pose: 'pouf' }));
  }
  const ARC = { x: -6.2, z: 2.05 }, arcade = group(room, ARC.x, 0, ARC.z);
  box(arcade, 0.62, 1.5, 0.62, 0x6b4fc4, 0, 0.75, 0); box(arcade, 0.66, 0.2, 0.66, 0x4a3691, 0, 1.6, 0); box(arcade, 0.3, 0.06, 0.5, 0x4a3691, 0.4, 0.86, 0);
  const screen = box(arcade, 0.03, 0.42, 0.46, lit(0x7fd6ff, 0.5), 0.325, 1.2, 0, false), marquee = box(arcade, 0.03, 0.15, 0.56, lit(0xff5fb7, 0.9), 0.345, 1.6, 0, false);
  ball(arcade, 0.04, 0, 0xff5fb7, 0.42, 0.95, -0.12, false); cyl(arcade, 0.03, 0.03, 0.03, 6, 0x7ff0c8, 0.44, 0.9, 0.1, false);
  lounge.push(place(ARC.x + 0.68, ARC.z, -Math.PI / 2, A2, null, { pose: 'arcade' }));
  lounge.push(place(-4.75, 2.9, toward(-4.75, 2.9, ARC.x, ARC.z), A2, null, { pose: 'stand' }));
  lounge.push(place(-5.9, 3.65, toward(-5.9, 3.65, LOUNGE.x, LOUNGE.z), A2, [P(-4.75, 3.65), P(-4.75, A2)], { pose: 'stand' }));
  const HOLD = place(-8.35, 2.05, toward(-8.35, 2.05, LOUNGE.x, LOUNGE.z), A2, [P(LC, 2.05), P(LC, A2)]);     // where Jules stands to put a folder on the lounge's table
  plant('tree', -11.25, 4.0, 0xc7623f, 1.05); plant('fern', -11.3, -0.55, 0xb49bff, 0.9); plant('snake', -7.35, -3.75, 0xff8fc7); plant('fern', -11.3, 0.45, 0x5aa9ff, 0.8);
  plant('tree', 10.85, 3.75, 0x5aa9ff); plant('snake', 0.55, -3.7, 0xc7623f, 1.0); plant('flower', YOU.x + 0.82, YOU.z - 0.26, 0xe9e6dc, 0.38).position.y = 0.78; plant('cactus', SM.x + 0.42, SM.z - 0.1, 0xff9a76, 0.5).position.y = 0.76;
  plant('fern', 10.9, -0.6, 0xff9a76, 1.1); plant('flower', 7.6, -3.75, 0x7fd6ff, 0.9); plant('tree', -0.45, 3.85, 0xe9e6dc, 0.8); plant('fern', 5.6, 3.9, 0xb49bff, 0.85);
  // a backline for the front right: an amp and a guitar on its stand
  roadCase(room, 1.1, 0.75, 0.6, 8.1, 3.3, 0x2a2d33); box(room, 0.9, 0.5, 0.03, 0x4a4f58, 8.1, 0.55, 3.62, false); for (const x of [7.85, 8.35]) cyl(room, 0.04, 0.04, 0.02, 8, 0xd9dde4, x, 0.95, 3.6, false).rotation.x = Math.PI / 2;
  const axe = group(room, 9.3, 0, 3.4); axe.rotation.z = 0.12;
  box(axe, 0.38, 0.5, 0.08, 0xd8603f, 0, 0.55, 0); box(axe, 0.07, 0.62, 0.05, 0x6b4a34, 0, 1.1, 0, false); box(axe, 0.12, 0.14, 0.05, 0x30343c, 0, 1.46, 0, false); cyl(room, 0.025, 0.05, 0.5, 5, 0x30343c, 9.3, 0.25, 3.25, false);

  // Quinn's corner, at the front right: a whiteboard on wheels, turned to the room, and a pouf beside it. Nobody stands
  // behind it, so it hides nobody from the front
  const WB = { x: 10.55, z: 1.0, turn: -0.45 }, wb = group(room, WB.x, 0, WB.z); wb.rotation.y = WB.turn; wb.userData.talk = true;
  for (const sx of [-1, 1]) { box(wb, 0.05, 1.62, 0.05, 0x8b93a1, sx * 0.62, 0.81, -0.03); box(wb, 0.05, 0.04, 0.42, 0x8b93a1, sx * 0.62, 0.06, -0.03, false); for (const sz of [-1, 1]) ball(wb, 0.04, 0, 0x17181c, sx * 0.62, 0.04, -0.03 + sz * 0.19, false); }
  box(wb, 1.34, 0.9, 0.05, 0xc9ced6, 0, 1.25, -0.03);
  const boardCanvas = document.createElement('canvas'); boardCanvas.width = 512; boardCanvas.height = 330;
  const boardTex = new THREE.CanvasTexture(boardCanvas); boardTex.colorSpace = THREE.SRGBColorSpace; boardTex.anisotropy = 4;
  put(wb, new THREE.PlaneGeometry(1.26, 0.82), new THREE.MeshBasicMaterial({ map: boardTex }), 0, 1.25, 0.0, false).name = 'whiteboard';
  box(wb, 1.2, 0.03, 0.08, 0x8b93a1, 0, 0.79, 0.03, false); for (const [i, c] of [0x5aa9ff, 0x5fd38d, 0xf07a6e].entries()) box(wb, 0.12, 0.025, 0.025, c, -0.4 + i * 0.16, 0.81, 0.05, false);
  const pouf = ball(room, 0.3, 1, 0x2f8f8a, 9.95, 0.19, 2.45); pouf.scale.set(1, 0.62, 1);
  let boardKey = null;
  function drawWhiteboard(t) {                               // the talks, as Quinn jots them: the latest few, and a sketch
    const recent = (t && t.recent) || [], key = JSON.stringify([recent, (t && t.busy || []).length]);
    if (key === boardKey) return;
    boardKey = key;
    const g = boardCanvas.getContext('2d'), W = boardCanvas.width, H = boardCanvas.height, hand = '"Marker Felt", "Chalkboard SE", "Comic Sans MS", system-ui, sans-serif';
    g.fillStyle = '#eef0ec'; g.fillRect(0, 0, W, H);
    g.fillStyle = 'rgba(90,169,255,.08)'; g.fillRect(12, 12, W - 24, H - 24);
    g.textBaseline = 'middle'; g.fillStyle = '#2f5f97'; g.font = `700 44px ${hand}`; g.fillText('TALK IT THROUGH', 26, 44);
    g.strokeStyle = '#2f5f97'; g.lineWidth = 3; g.beginPath(); g.moveTo(26, 74); g.lineTo(W - 40, 76); g.stroke();
    g.font = `30px ${hand}`;
    if (!recent.length) { g.fillStyle = '#5e6670'; g.fillText('ideas go here', 30, 120); }
    recent.slice(0, 3).forEach((r, i) => {
      g.fillStyle = r.busy ? '#c0392b' : '#30343c';
      let name = String(r.title || '');
      while (name.length > 4 && g.measureText(`${num(r.id)} ${name}`).width > W - 80) name = name.slice(0, -2);
      g.fillText(`${num(r.id)} ${name}${name === String(r.title || '') ? '' : '…'}`, 30, 118 + i * 46);
    });
    g.strokeStyle = '#3a8a4f'; g.lineWidth = 3;                // a little diagram: three boxes and the arrows between them
    for (const [x, y] of [[60, 268], [210, 268], [360, 268]]) g.strokeRect(x, y - 22, 90, 44);
    for (const x of [150, 300]) { g.beginPath(); g.moveTo(x + 4, 268); g.lineTo(x + 56, 268); g.lineTo(x + 46, 260); g.moveTo(x + 56, 268); g.lineTo(x + 46, 276); g.stroke(); }
    boardTex.needsUpdate = true;
  }
  drawWhiteboard(null);

  // ── the cat ─────────────────────────────────────────────────────────────────
  const NAP = P(-5.35, 3.95);
  const cat = group(scene, NAP.x, 0, NAP.z); cat.userData.cat = true;
  const CAT = 0xe7e2d6;
  const catBody = box(cat, 0.2, 0.2, 0.46, CAT, 0, 0.22, 0), catHead = group(cat, 0, 0.3, 0.3);
  box(catHead, 0.2, 0.18, 0.18, CAT, 0, 0, 0);
  for (const sx of [-1, 1]) { put(catHead, new THREE.ConeGeometry(0.045, 0.1, 4), 0x8d8778, sx * 0.065, 0.13, 0, false); box(catHead, 0.03, 0.03, 0.02, 0x20232a, sx * 0.05, 0.02, 0.095, false); }
  const catTail = group(cat, 0, 0.3, -0.22); box(catTail, 0.05, 0.05, 0.3, 0x8d8778, 0, 0.04, -0.13, false);
  const catLegs = [[-1, 1], [1, 1], [-1, -1], [1, -1]].map(([sx, sz]) => box(cat, 0.06, 0.13, 0.06, CAT, sx * 0.07, 0.065, sz * 0.16, false));
  const kitty = { mode: 'sleep', to: null, wait: 2, hop: 0, vy: 0, prank: null, until: 0, about: null };

  // ── the crew: one of each, always in the room ──────────────────────────────
  function person(role, seed) {
    const r = ROLES[role] || YOU_LOOK, g = new THREE.Group(), skin = SKIN[seed % SKIN.length], rig = group(g);
    const legs = [-1, 1].map((sx) => { const l = group(rig, sx * 0.12, 0.36, 0); box(l, 0.16, 0.36, 0.18, r.dark, 0, -0.18, 0); return l; });
    const body = cyl(rig, 0.2, 0.27, 0.5, 6, r.color, 0, 0.6, 0);
    cyl(rig, 0.225, 0.245, 0.09, 6, r.collar || r.dark, 0, 0.83, 0, false);
    const arms = [-1, 1].map((sx) => { const a = group(rig, sx * 0.31, 0.8, 0); box(a, 0.11, 0.34, 0.11, r.color, 0, -0.15, 0); ball(a, 0.065, 0, skin, 0, -0.34, 0, false); return a; });
    const head = group(rig, 0, 1.06, 0);
    ball(head, 0.24, 1, skin, 0, 0, 0);
    for (const sx of [-1, 1]) box(head, 0.045, 0.06, 0.03, 0x17181c, sx * 0.09, 0.02, 0.215, false);
    if (r.shades) box(head, 0.4, 0.09, 0.05, 0x17181c, 0, 0.03, 0.21, false);
    if (r.hat === 'cap') { cyl(head, 0.245, 0.25, 0.13, 8, r.dark, 0, 0.17, 0, false); box(head, 0.3, 0.03, 0.18, r.dark, 0, 0.12, 0.26, false); }
    if (r.hat === 'beret') { const b = ball(head, 0.27, 1, 0x2f4f7a, 0.04, 0.2, -0.02, false); b.scale.set(1.08, 0.32, 1.08); b.rotation.z = -0.18; cyl(head, 0.02, 0.02, 0.07, 4, 0x2f4f7a, 0.04, 0.3, -0.02, false); }
    if (r.hat === 'hard') { const b = ball(head, 0.26, 1, 0xf2f2ee, 0, 0.1, 0, false); b.scale.set(1, 0.72, 1); cyl(head, 0.31, 0.31, 0.03, 9, 0xf2f2ee, 0, 0.1, 0.03, false); }
    if (r.hat === 'top') { cyl(head, 0.3, 0.3, 0.03, 9, 0x17181c, 0, 0.2, 0, false); cyl(head, 0.18, 0.17, 0.3, 8, 0x17181c, 0, 0.36, 0, false); cyl(head, 0.185, 0.175, 0.06, 8, 0x8a3a25, 0, 0.25, 0, false); }
    if (r.hat === 'headset') { put(head, new THREE.TorusGeometry(0.255, 0.025, 4, 8, Math.PI), 0xf2f2ee, 0, 0.02, 0, false); box(head, 0.07, 0.16, 0.14, 0xf2f2ee, 0.255, -0.02, 0, false); const boom = box(head, 0.022, 0.022, 0.22, 0xf2f2ee, 0.25, -0.1, 0.1, false); boom.rotation.x = 0.4; ball(head, 0.032, 0, 0x17181c, 0.21, -0.14, 0.21, false); }
    if (r.hat === 'hood') { const b = ball(head, 0.27, 1, r.color, 0, -0.02, -0.09, false); b.scale.set(1.02, 1, 0.9); }
    if (r.hat === 'beanie') { const b = ball(head, 0.265, 1, 0x2f8f8a, 0, 0.09, -0.01, false); b.scale.set(1.02, 0.78, 1.02); cyl(head, 0.262, 0.265, 0.07, 9, 0x27787a, 0, 0.03, 0, false); ball(head, 0.06, 0, 0xe9e6dc, 0, 0.3, -0.02, false); }
    if (r.hat === 'phones') { put(head, new THREE.TorusGeometry(0.255, 0.03, 4, 8, Math.PI), 0x30343c, 0, 0.02, 0, false); for (const sx of [-1, 1]) box(head, 0.07, 0.17, 0.15, r.dark, sx * 0.255, -0.02, 0, false); }
    const cup = cyl(arms[1], 0.05, 0.04, 0.1, 6, 0xf2f2ee, 0, -0.4, 0.06, false); cup.visible = false;
    return { g, rig, legs, body, arms, head, cup };
  }

  const tray = document.createElement('button'); tray.type = 'button'; tray.tabIndex = -1; tray.className = 'tag'; tray.hidden = true;
  tray.addEventListener('click', () => opts.todo && opts.todo()); tags.append(tray);
  const meow = document.createElement('button'); meow.type = 'button'; meow.tabIndex = -1; meow.className = 'tag changes'; meow.hidden = true;
  meow.addEventListener('click', () => kitty.about && opts.open && opts.open(kitty.about)); tags.append(meow);
  // a tag lists job numbers, each of which opens its job; anywhere else on it, its first job
  const tagFor = (first) => {
    const el = document.createElement('button'); el.type = 'button'; el.tabIndex = -1; el.className = 'tag'; el.hidden = true;
    el.addEventListener('click', (e) => { const n = e.target instanceof Element ? e.target.closest('[data-job]') : null, id = n ? n.dataset.job : first(); if (id && opts.open) opts.open(id); });
    tags.append(el); return el;
  };
  const listed = (ids) => ids.slice(0, PILE).map((id) => `<span data-job="${esc(id)}" style="color:${css(flowOf(id))}">${esc(num(id))}</span>`).join('') + (ids.length > PILE ? `<em>+${ids.length - PILE}</em>` : '');
  const youTag = tagFor(() => youJobs[0]), holdTag = tagFor(() => holdJobs[0]);
  let youJobs = [], holdJobs = [];

  const crew = [], who = {};
  const homes = { orchestrator: jules, intake: podium, 'spec-writer': specDesk, builder: buildDesk, approver: approveDesk, ...consoles };
  for (const role of ['orchestrator', 'intake', 'spec-writer', 'builder', ...REVIEWERS, 'approver']) {
    const c = { role, name: ROLES[role].who, ...person(role, hash(role) + 1), desk: homes[role], spot: null, at: null, dest: null, sat: null, path: [], phase: (hash(role) % 100) / 16,
      mood: 'break', jobs: [], top: null, said: [], limit: null, title: '', queue: [], errand: null, carry: false, five: null, cheer: 0, startle: 0, lastWork: -Infinity, html: null, sized: null, wide: 0 };
    c.tag = tagFor(() => c.top);
    scene.add(c.g); crew.push(c); who[role] = c;
  }
  const J = who.orchestrator, R = who.intake;
  // Quinn, the producer: not one of the line's crew (no job reaches Quinn), so places and walks of Quinn's own
  const Q = { role: 'producer', name: 'Quinn', ...person('producer', 5), path: [], at: null, dest: null, mode: 'seat', talks: [], put: null, wait: 0, html: null, sized: null, wide: 0 };
  Q.g.userData.talk = true; scene.add(Q.g);
  const AT_BOARD = place(9.72, 1.5, toward(9.72, 1.5, 10.15, 0.85), A2, [P(9.3, 1.5), P(9.3, A2)]);      // at its left end, so the board stays in view
  const ON_POUF = place(9.95, 2.45, -0.9, A2, [P(9.3, 2.45), P(9.3, A2)], { sit: true });
  const AT_TRAY = place(TRAY.x + 0.55, TRAY.z + 0.55, toward(TRAY.x + 0.55, TRAY.z + 0.55, TRAY.x, TRAY.z), A1);
  const sheet = box(Q.arms[1], 0.24, 0.012, 0.3, 0xf2f2ee, 0.05, -0.36, 0.14, false); sheet.visible = false;
  const notebook = box(Q.arms[0], 0.16, 0.025, 0.22, 0x2f5f97, 0.02, -0.36, 0.1, false); notebook.visible = false;
  Q.tag = document.createElement('button'); Q.tag.type = 'button'; Q.tag.tabIndex = -1; Q.tag.className = 'tag idle';
  Q.tag.addEventListener('click', () => opts.talk && opts.talk(Q.talks[0] ? Q.talks[0].id : undefined)); tags.append(Q.tag);
  Q.g.position.set(ON_POUF.x, 0, ON_POUF.z); Q.g.rotation.y = ON_POUF.face; Q.at = ON_POUF; Q.dest = ON_POUF;
  function goQ(to) {
    if (Q.dest === to && (Q.path.length || Q.at === to)) return;
    if (calm) { Q.path = []; Q.g.position.set(to.x, 0, to.z); Q.g.rotation.y = to.face; Q.at = to; Q.dest = to; return; }
    Q.path = route(Q.g.position, Q.path.length ? null : Q.at, to); Q.at = null; Q.dest = to;
  }
  function quinn(t, dt, w, h) {                            // where Quinn goes, how Quinn stands, and the tag over Quinn
    if (Q.mode === 'tray' && !Q.path.length && Q.at === AT_TRAY) { if ((Q.wait += dt) > 1.2) { Q.mode = 'back'; sheet.visible = false; } }
    else if (Q.mode === 'tray') goQ(AT_TRAY);
    if (Q.mode !== 'tray') Q.mode = Q.talks.length ? 'board' : 'seat';
    if (Q.mode === 'board') goQ(AT_BOARD); else if (Q.mode === 'seat') goQ(ON_POUF);
    if (Q.path.length) {
      const to = Q.path[0], dx = to.x - Q.g.position.x, dz = to.z - Q.g.position.z, d = Math.hypot(dx, dz), stride = 2.4 * dt;
      if (d <= stride) { Q.g.position.x = to.x; Q.g.position.z = to.z; Q.path.shift(); if (!Q.path.length) { Q.at = Q.dest; if (to.face !== undefined) Q.g.rotation.y = to.face; } }
      else { Q.g.position.x += dx / d * stride; Q.g.position.z += dz / d * stride; let a = Math.atan2(dx, dz) - Q.g.rotation.y; a = Math.atan2(Math.sin(a), Math.cos(a)); Q.g.rotation.y += a * Math.min(1, dt * 14); }
    }
    const walking = Q.path.length > 0, ph = 1.7, still = !walking && Q.at;
    let la = 0, ra = 0, hx = 0, hy = 0, by = 0, bz = 0, leg = 0, swing = 0;
    notebook.visible = !!(still && Q.at === ON_POUF);
    if (walking) { swing = Math.sin(t * 10 + ph) * 0.7; by = Math.abs(Math.sin(t * 10 + ph)) * 0.04; if (sheet.visible) { ra = -1.2; la = -swing * 0.8; } else { la = -swing * 0.8; ra = swing * 0.8; } }
    else if (Q.at === AT_BOARD) {                              // writing on the board, a look round at the room, a word with a gesture
      const u = (t * 0.22) % 1;
      if (u < 0.55) { ra = -2.25 + Math.sin(t * 9) * 0.12; la = -0.25; hy = 0; hx = -0.12; bz = Math.sin(t * 9) * 0.02; }
      else if (u < 0.8) { ra = -1.0; la = -1.35 + Math.sin(t * 3.2) * 0.35; hy = 0.75; hx = 0; }
      else { ra = -1.8 + Math.sin(t * 2.4) * 0.2; la = -0.3; hy = 0.35 + Math.sin(t * 1.3) * 0.2; }
    }
    else if (Q.at === ON_POUF) { leg = -Math.PI / 2; la = -0.9; ra = -0.6 + (Math.sin(t * 0.8) > 0.6 ? -0.4 : 0); hx = 0.35; hy = Math.sin(t * 0.3) * 0.15; by = -0.3; }
    else if (Q.at === AT_TRAY) { ra = -1.3; la = -0.2; hx = 0.25; }
    const k = Math.min(1, dt * 12);
    Q.legs[0].rotation.x = ease(Q.legs[0].rotation.x, leg + swing, k); Q.legs[1].rotation.x = ease(Q.legs[1].rotation.x, leg - swing, k);
    Q.arms[0].rotation.x = ease(Q.arms[0].rotation.x, la, k); Q.arms[1].rotation.x = ease(Q.arms[1].rotation.x, ra, k);
    Q.head.rotation.x = ease(Q.head.rotation.x, hx, k); Q.head.rotation.y = ease(Q.head.rotation.y, hy, k);
    Q.rig.position.y = ease(Q.rig.position.y, by, k * 1.5); Q.rig.rotation.z = ease(Q.rig.rotation.z, bz, k);
    const html = `<b>Quinn</b>producer${Q.talks.length ? '<i>talking</i>' : Q.mode === 'tray' && sheet.visible ? '<i>→ to do</i>' : ''}`;
    if (html !== Q.html) { Q.tag.innerHTML = html; Q.html = html; Q.tag.title = Q.talks.length ? 'Quinn is thinking an answer through: open the talk' : 'Quinn, the producer: talk an idea through'; }
    Q.tag.className = Q.talks.length || Q.mode === 'tray' ? 'tag' : 'tag idle';
    label(Q, Q.tag, html, Q.g.position.x, 1.72, Q.g.position.z, w, h);
  }
  const quinnBusy = () => Q.path.length > 0 || Q.talks.length > 0 || Q.mode === 'tray';
  const me = person('you', 2); me.g.position.set(YOU.x, 0, YOU.z - 0.68); scene.add(me.g);       // you, always at your desk
  me.legs.forEach((l) => { l.rotation.x = -Math.PI / 2; });
  let reaching = 0, outJobs = [];
  const REACH = 1.1;
  // where whoever has nothing to do hangs out: some go to the cooler first, the rest to the lounge, so they spread out
  const hangs = [...cooler, ...lounge], COOLER_FIRST = new Set(['orchestrator', 'intake', 'code', 'approver']);
  const hangFor = (c) => {
    let s = hangs.find((s) => s.by === c.role);
    if (!s) { const [a, b] = COOLER_FIRST.has(c.role) ? [cooler, lounge] : [lounge, cooler]; s = a.find((s) => !s.by) || b.find((s) => !s.by); }
    if (s) s.by = c.role; return s || null;
  };
  const unhang = (c) => { for (const s of hangs) if (s.by === c.role) s.by = null; };
  // where each of the crew belongs now: at the desk with paperwork on it; Jules at the desk while errands come and
  // for IDLE after the last one or the last change on the board, Riley by the door for IDLE after the last request;
  // otherwise hanging out, so nobody stands at a post for nothing
  function postOf(c) {
    if (c.jobs.length) return c.desk;
    const fresh = sec() - c.lastWork < IDLE;
    if (c === J) return c.queue.length || c.errand || awaited.has(c.role) || fresh ? c.desk : null;
    if (c === R) return fresh ? LEAN : null;
    return null;
  }
  function assign(c, snap) {                               // and, free of errands, goes there: every frame, so nobody is left behind
    const post = postOf(c);
    if (post) unhang(c);
    const to = post || hangFor(c) || c.desk;
    c.spot = to;
    c.mood = c.jobs.length ? (c.dozing ? 'sleep' : 'work') : c === J && to === c.desk && onLine ? 'work' : to === LEAN ? 'hang' : 'break';
    if (c.errand || c.queue.length) return;
    if (snap) { if (c.at !== to || c.path.length) placeAt(c, to); }
    else if (c.dest !== to) go(c, to);
  }
  const placeAt = (c, s) => { c.path = []; c.g.position.set(s.x, 0, s.z); c.g.rotation.y = s.face; c.at = s; c.dest = s; c.sat = s === c.spot ? s : null; };
  function link(a, b) { let best = LINKS[0], d = Infinity; for (const k of LINKS) { const e = Math.abs(a - k) + Math.abs(k - b) + Math.abs(k - a) * 0.01; if (e < d) { d = e; best = k; } } return best; }
  function route(p, at, to) {                              // out of where it is to its aisle, across where it must, along, and in
    const out = [];
    let x, aisle;
    if (at) { for (const q of at.out) out.push(P(q.x, q.z)); aisle = at.aisle; x = at.out.length ? at.out[at.out.length - 1].x : at.x; }
    else { aisle = Math.abs(p.z - A1) < Math.abs(p.z - A2) ? A1 : A2; x = p.x; out.push(P(x, aisle)); }
    const end = to.out.length ? to.out[to.out.length - 1] : to;
    if (aisle !== to.aisle) { const k = link(x, end.x); out.push(P(k, aisle), P(k, to.aisle)); }
    for (let i = to.out.length - 1; i >= 0; i--) out.push(P(to.out[i].x, to.out[i].z));
    out.push(P(to.x, to.z, to.face));
    return out;
  }
  function go(c, to) {
    if (!to) return;
    if (!c.path.length && c.at === to) { c.g.rotation.y = to.face; c.sat = to === c.spot ? to : null; return; }
    c.path = route(c.g.position, c.path.length ? null : c.at, to); c.at = null; c.sat = null; c.dest = to;
  }
  const arrived = (c) => !!c.sat && !c.path.length && !c.five;

  // ── the paperwork: a folder for every job on the line, and how it gets from one desk to the next ─────────────
  const flows = new Map(), copies = new Map(), FIVE = 1.0;
  function folderFor(id) {
    const g = new THREE.Group(), c = flowOf(id);
    box(g, 0.32, 0.04, 0.24, c, 0, 0.02, 0); box(g, 0.11, 0.04, 0.035, c, -0.08, 0.02, -0.135, false); box(g, 0.27, 0.012, 0.19, 0xf2f2ee, 0.01, 0.045, 0.005, false);
    g.userData.job = id; g.rotation.y = ((hash(id) % 7) - 3) * 0.06; scene.add(g); return g;
  }
  const same = (a, b) => (!a && !b) || (!!a && !!b && a.t === b.t && a.key === b.key);
  const char = (role) => ({ t: 'char', key: role });
  const isReviewer = (p) => !!p && p.t === 'char' && REVIEWERS.includes(p.key);
  // where to stand to pick a folder up from a place, or to leave one there
  const spotOf = (p, c) => !p ? null : p.t === 'rack' ? RACKED : p.t === 'you' || p.t === 'out' ? YOUR : p.t === 'hold' ? HOLD : p.t === 'door' ? DOORIN : p.t === 'char' ? (p.key === c.role ? c.desk : p.key === 'orchestrator' ? julesLine.find((s) => !crew.some((x) => x !== c && x.dest === s)) || jules.hand : who[p.key].desk.hand) : null;
  function clap(c, b) {                                    // the hands that meet are the ones on the side we see
    const p = c.g.position, q = b.g.position, a = Math.atan2(q.x - p.x, q.z - p.z), hand = Math.sin(a) < 0 ? 1 : 0;
    c.g.rotation.y = a; b.g.rotation.y = a + Math.PI;
    c.five = { t: FIVE, lead: true, arm: hand, at: new THREE.Vector3((p.x + q.x) / 2, 1.42, (p.z + q.z) / 2 + 0.3) }; b.five = { t: FIVE, arm: 1 - hand };
  }
  const slide = (f, to) => { f.place = to; restack(); };
  // an errand: someone walks a folder from where it is to where it goes (`then`: Jules takes it on from there)
  function errand(c, f, to, then = null) {
    if (c.queue.length > 3) return slide(f, then || to);                 // more than three waiting: it just goes, so the floor keeps up with the board
    const e = { c, f, to, then, phase: 'fetch', t: 0, wait: 0, going: false };
    c.queue.push(e); f.errand = e;
  }
  function begin(f, to) {                                  // the board has moved a job: its folder goes after it
    const e = f.errand;
    if (e) {
      if (e.then) e.then = to;
      else if (e.phase === 'fetch' && !e.going && same(f.place, to)) drop(e);
      else { e.to = to; if (e.phase === 'walk' || e.phase === 'give') e.phase = 'carry'; }
      return;
    }
    const from = f.place, holder = from && from.t === 'char' ? who[from.key] : null;
    if (isReviewer(from) && isReviewer(to)) return slide(f, to);           // passed along the mixing desk
    if (from && from.t === 'you') { f.place = { t: 'out' }; f.reach = reaching = REACH; restack(); return errand(J, f, to); }      // answered: you put it in the outbox, and Jules takes it on from there
    if (holder && holder !== J) return errand(holder, f, char('orchestrator'), to);
    errand(from && from.t === 'door' ? R : J, f, to);
  }
  function drop(e) {                                       // an errand nobody needs any more
    const c = e.c, i = c.queue.indexOf(e);
    if (i >= 0) c.queue.splice(i, 1);
    if (e.f.errand === e) e.f.errand = null;
    if (e.f.held === c) e.f.held = null;
    if (c.errand === e) { c.errand = null; c.carry = false; }
    if (!c.errand && !c.queue.length) go(c, c.spot);       // queued or under way, it's gone: back where it belongs
    restack();
  }
  function settle(e) {                                     // the folder is where it was going, and whoever carried it is free
    const c = e.c, f = e.f;
    f.place = e.to; f.errand = null; f.held = null;
    const i = c.queue.indexOf(e); if (i >= 0) c.queue.splice(i, 1);
    c.errand = null; c.carry = false; c.lastWork = sec();
    if (e.then && flows.get(f.id) === f) errand(J, f, e.then);             // Jules has it: on to where it was going
    restack();
    if (!c.queue.length) go(c, c.spot);
  }
  function step(e, dt) {
    const c = e.c, f = e.f;
    if ((e.t += dt) > 40) return settle(e);                // never stuck
    if (e.phase === 'fetch') {
      const src = spotOf(f.place, c);
      if (src && !(c.at === src && !c.path.length)) { if (!e.going) { go(c, src); e.going = true; } if (c.path.length) return; }
      e.phase = 'carry'; f.held = c; c.carry = true; restack();
    }
    if (e.phase === 'carry') { const to = spotOf(e.to, c); if (!to) return settle(e); go(c, to); e.phase = 'walk'; return; }
    if (e.phase === 'walk') {
      if (c.path.length) return;
      if (e.to.t !== 'char' || e.to.key === c.role) return settle(e);
      e.phase = 'give';
    }
    if (e.phase === 'give') {
      const b = who[e.to.key];
      if (!arrived(b) || b.errand || b.sat !== b.desk) { if ((e.wait += dt) > 6) settle(e); return; }      // not at the desk: left on it
      clap(c, b); e.phase = 'clap'; return;
    }
    if (e.phase === 'clap' && !c.five) settle(e);
  }
  // the piles: each desk's folders in the order they were touched, the last on top
  function restack() {
    const piles = new Map(), pile = (k) => piles.get(k) || piles.set(k, []).get(k);
    for (const f of flows.values()) {
      f.slot = null;
      if (f.held || !f.place || f.place.t === 'rack' || f.place.t === 'door') continue;
      pile(f.place.t === 'char' ? f.place.key : f.place.t).push(f);
    }
    for (const k of copies.values()) { k.slot = null; const f = flows.get(k.id); if (f && !f.errand && f.place && f.place.t === 'char') pile(k.role).push(k); }
    outJobs = (piles.get('out') || []).map((f) => f.id).reverse(); drawYou();
    for (const [k, list] of piles) { list.sort((a, b) => a.order - b.order || String(a.id).localeCompare(String(b.id))); const skip = Math.max(0, list.length - PILE); list.forEach((f, i) => { f.slot = i < skip ? null : { k, i: i - skip }; }); }
  }

  function drawYou() {                                     // the tag over you: your inbox, and what's answered in your outbox
    const n = youJobs.length, html = `<b>you</b>${n ? `<i>${n === 1 ? 'a request' : `${n} requests`} in your inbox</i>${listed(youJobs)}` : ''}${outJobs.length ? `<i>· outbox</i>${listed(outJobs)}` : ''}`;
    if (html !== youTag.innerHTML) { youTag.innerHTML = html; youTag.sized = null; }
    youTag.className = n ? 'tag wait' : 'tag idle';
  }

  // ── cases: a job in the checks, and every job that's merged ────────────────────
  const cases = new Map();
  function caseFor(id) {
    if (cases.has(id)) return cases.get(id);
    const g = new THREE.Group(), face = sign(num(id), 0.6, 0.44, '#e4e6ea', '#39445a');
    put(g, new THREE.BoxGeometry(0.62, 0.46, 0.46), [mat(CASE), mat(CASE), mat(CASE), mat(CASE), face, mat(CASE)], 0, 0.23, 0);
    for (const sx of [-1, 1]) box(g, 0.035, 0.48, 0.48, TRIM, sx * 0.31, 0.23, 0, false);
    box(g, 0.64, 0.035, 0.48, flowOf(id), 0, 0.46, 0, false); for (const sx of [-1, 1]) box(g, 0.07, 0.05, 0.03, 0x17181c, sx * 0.17, 0.42, 0.24, false);
    g.userData.job = id;
    const c = { id, g, at: null, fly: 0, from: null, to: null, tag: null };
    cases.set(id, c); return c;
  }
  const slot = (i) => new THREE.Vector3(MAINX - 1.02 + (i % 4) * 0.68, Math.floor(i / 4) * 0.5, -3.55);
  const confetti = [];
  function burst(at) {
    if (calm) return;
    for (let i = 0; i < 46; i++) {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(0.09, 0.06), new THREE.MeshBasicMaterial({ color: BRIGHT[i % BRIGHT.length], side: THREE.DoubleSide }));
      m.position.copy(at).add(new THREE.Vector3(0, 0.6, 0)); scene.add(m);
      confetti.push({ m, v: new THREE.Vector3((Math.random() - 0.5) * 3.4, 3 + Math.random() * 2.6, 0.4 + Math.random() * 2.4), spin: Math.random() * 9, life: 2.6 });
    }
  }
  function spark(at) {
    for (let i = 0; i < 16; i++) {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(0.1, 0.1), new THREE.MeshBasicMaterial({ color: i % 2 ? 0xfff0b8 : 0xffffff, side: THREE.DoubleSide }));
      m.position.copy(at); scene.add(m);
      const a = i / 16 * Math.PI * 2, far = 1.4 + (i % 2) * 0.9;
      confetti.push({ m, v: new THREE.Vector3(Math.cos(a) * far, 1.5 + Math.sin(a) * far, 0.4 + (Math.random() - 0.5) * 1.2), spin: 9, life: 0.6 });
    }
  }

  // ── the cat makes trouble: a job sent back is a mug knocked off Sam's desk ────────────
  const pranks = [], spills = [], COFFEE = 0x6b4226, MUG = buildDesk.unit;
  const why = (rounds) => {
    for (let i = rounds.length - 1; i >= 0; i--) {
      const r = rounds[i] || {}, asked = Object.entries(r.reviews || {}).filter(([, v]) => v === 'CHANGES').map(([n]) => (ROLES[n] || {}).short || n);
      if (asked.length) return `${asked.join(', ')} want${asked.length > 1 ? '' : 's'} changes`;
      if (r.gate === 'FAIL') return 'the checks failed';
    }
    return 'sent back';
  };
  const mugAt = () => MUG.g.localToWorld(tmp.copy(MUG.mug.position));
  function knock(p) {
    const at = mugAt(); MUG.mug.visible = false;
    const m = cyl(scene, 0.045, 0.04, 0.09, 6, MUG.mug.material, at.x, at.y + 0.02, at.z, false);
    spills.push({ m, v: new THREE.Vector3(1.7, 1.3, 0.55), t: 0, mess: null });
    meow.innerHTML = `<b>${esc(num(p.job))}</b>${esc(p.why)}`; kitty.about = p.job; kitty.until = clockNow + 9;
  }
  function smash(s) {
    const at = s.m.position.clone(); at.y = 0;
    scene.remove(s.m); s.m.geometry.dispose(); s.m = null; s.t = 0;
    s.mess = group(scene, at.x, 0, at.z);
    s.pool = put(s.mess, new THREE.CylinderGeometry(0.34, 0.34, 0.012, 9), new THREE.MeshStandardMaterial({ color: COFFEE, transparent: true, opacity: 0.92, flatShading: true, roughness: 0.25 }), 0, 0.01, 0, false);
    s.pool.scale.set(0.2, 1, 0.2);
    for (let i = 0; i < 6; i++) { const b = box(s.mess, 0.05, 0.035, 0.035, MUG.mug.material, Math.cos(i * 1.1) * (0.12 + (i % 3) * 0.1), 0.03, Math.sin(i * 1.1) * (0.12 + (i % 3) * 0.1), false); b.rotation.set(i, i * 2, i * 3); }
    for (let i = 0; i < 12; i++) {
      const d = new THREE.Mesh(new THREE.PlaneGeometry(0.07, 0.07), new THREE.MeshBasicMaterial({ color: i % 3 ? COFFEE : 0x9a6b45, side: THREE.DoubleSide }));
      d.position.copy(at).setY(0.08); scene.add(d);
      confetti.push({ m: d, v: new THREE.Vector3(Math.cos(i * 0.52) * 1.3, 1.6 + (i % 3) * 0.5, Math.sin(i * 0.52) * 1.3), spin: 7, life: 0.7 });
    }
    who.builder.startle = 1.6;
  }
  function mischief(dt) {                                  // '' while the cat is its own, 'go' on its way, 'up' on the desk
    let p = kitty.prank;
    if (!p) { if (!pranks.length) return ''; p = kitty.prank = { ...pranks.shift(), phase: 'wait', t: 0, age: 0 }; }
    const c = who.builder, mx = MUG.x + MUG.mug.position.x - 0.32, z0 = MUG.z;          // it comes up in front of the desk, beside the mug
    if (p.phase === 'wait') {                              // until Sam is back at the desk
      if ((p.age += dt) > 30) { kitty.prank = null; return ''; }
      if (!(arrived(c) && c.sat === c.desk && !c.errand && MUG.mug.visible)) return '';
      p.path = [P(cat.position.x, A2), P(mx, A2), P(mx, z0 + 0.7)]; p.phase = 'go';
      cat.position.y = 0; kitty.hop = 0; kitty.to = null;
    }
    if (p.phase === 'go') {
      if (c.sat !== c.desk) { kitty.prank = null; kitty.mode = 'roam'; return ''; }           // Sam has gone: never mind
      const to = p.path[0], dx = to.x - cat.position.x, dz = to.z - cat.position.z, d = Math.hypot(dx, dz), pad = 2.7 * dt;
      if (d <= pad) { cat.position.x = to.x; cat.position.z = to.z; p.path.shift(); if (!p.path.length) { p.phase = 'jump'; p.t = 0; cat.rotation.y = Math.PI; } }
      else { cat.position.x += dx / d * pad; cat.position.z += dz / d * pad; cat.rotation.y = Math.atan2(dx, dz); }
      return 'go';
    }
    p.t += dt;
    if (p.phase === 'jump') { const k = Math.min(1, p.t / 0.45); cat.position.set(mx, 0.76 * k + Math.sin(k * Math.PI) * 0.35, z0 + 0.7 - 0.58 * k); if (k >= 1) { p.phase = 'paw'; p.t = 0; cat.rotation.y = Math.PI / 2; } }
    else if (p.phase === 'paw') {                          // a long look at Sam, then the paw
      cat.rotation.y = p.t < 0.6 ? Math.PI : Math.PI / 2;
      cat.position.x = mx + (p.t > 0.9 ? Math.sin(Math.min(1, (p.t - 0.9) / 0.3) * Math.PI) * 0.14 : 0);
      if (p.t > 1.02 && !p.done) { p.done = true; knock(p); }
      if (p.t > 3.6) { p.phase = 'down'; p.t = 0; cat.rotation.y = 0; }
    }
    else if (p.phase === 'down') {
      const k = Math.min(1, p.t / 0.4); cat.position.set(mx, 0.76 * (1 - k) + Math.sin(k * Math.PI) * 0.2, z0 + 0.12 + 0.58 * k);
      if (k >= 1) { cat.position.y = 0; kitty.prank = null; kitty.mode = 'roam'; kitty.to = P(mx, A2); return ''; }
    }
    return 'up';
  }

  // ── the reviewers' seats ──────────────────────────────────────────────────────
  // a project names its own reviewers. One of the four names has its own seat; any other takes one that no reviewer on
  // the board uses, and keeps it while the page is open; with none left it is read at the code reviewer's desk
  const seats = new Map(), SPARE = ['code', 'ux', 'ui', 'security'];
  function seatReviewers(jobs) {
    const named = new Set();
    for (const j of jobs) {
      for (const n of Array.isArray(j.reviewers) ? j.reviewers : []) named.add(String(n));
      for (const r of Array.isArray(j.rounds) ? j.rounds : []) for (const n of Object.keys((r && r.reviews) || {})) named.add(n);
    }
    for (const n of named) if (REVIEWERS.includes(n)) seats.set(n, n);
    for (const n of named) if (!seats.has(n)) { const taken = new Set(seats.values()); seats.set(n, SPARE.find((s) => !taken.has(s)) || 'code'); }
  }
  // what a seat's tag says: its own reviewer's name, or whoever took it
  const seatWord = (role, long) => {
    if (!REVIEWERS.includes(role) || seats.get(role) === role) return long ? ROLES[role].name : ROLES[role].short;
    const taken = [...seats].filter(([, s]) => s === role).map(([n]) => n);
    if (!taken.length) return long ? ROLES[role].name : ROLES[role].short;
    return long ? `${taken.join(' and ')} reviewer` : taken[0].length > 14 ? `${taken[0].slice(0, 13)}…` : taken[0];
  };

  // ── what the board says, as who should be where ───────────────────────────────
  let lastSig = null, begun = false, first = true, instantly = true, clockNow = 0, stages = {}, checks = [], merged = [], hover = null, onLine = 0;
  const state = { waiting: 0, working: 0, resting: 0, dozing: 0, held: 0, limited: 0, rebuild: false, rebuilding: false, gateSaid: null };
  function update(board, api) {
    const jobs = (Array.isArray(board && board.jobs) ? board.jobs : []).filter((j) => j && j.id), now = Date.now(), held = new Map(), info = new Map(), turn = ((board || {}).turn || {}).job;
    drawSigns(api); seatReviewers(jobs);
    instantly = first || calm; checks = [];
    const mine = {}, said = {}, want = new Set(), word = new Map();
    for (const c of crew) { mine[c.role] = []; said[c.role] = []; }
    for (const j of jobs) {
      // nobody on it: the server knows (its agents' last steps, and whether its session is alive); stopped at the usage limit (serve.py `stopped`, `capped`)
      const limited = api && api.stopped && j.id in api.stopped ? api.stopped[j.id] || '' : null;
      const quiet = api && Array.isArray(api.asleep) ? api.asleep.includes(j.id) || limited !== null : now - Date.parse(j.updated || 0) > QUIET, rounds = Array.isArray(j.rounds) ? j.rounds : [], reviews = (rounds[j.round - 1] || {}).reviews || {};
      const done = (v) => v === 'PASS' || v === 'CHANGES';
      if (!first && !calm && j.stage === 'build' && ['gate', 'review', 'approve', 'merge'].includes(stages[j.id])) pranks.push({ job: j.id, why: why(rounds) });
      let has = null, also = [];                             // where the job's folder is, and who else has a copy
      if (j.paused) has = { t: 'hold' };                     // put on hold by the person: on the lounge's table, like a job on hold
      else if (j.stage === 'intake') has = char('intake');
      else if (j.stage === 'needs-info' || j.stage === 'needs-human') has = { t: 'you' };
      else if (j.stage === 'on-hold') has = { t: 'hold' };
      else if (j.stage === 'spec') has = char('spec-writer');
      else if (j.stage === 'build') has = char('builder');
      else if (j.stage === 'gate') { checks.push({ id: j.id, running: true, word: 'checks' }); has = { t: 'rack' }; }
      else if (j.stage === 'review') {
        const at = Object.keys(reviews), owed = [...new Set(at.filter((n) => !done(reviews[n])).map((n) => seats.get(n)))];      // two at one seat: one copy of the paperwork
        for (const n of at) if (done(reviews[n])) said[seats.get(n)].push({ id: j.id, v: reviews[n] });
        has = owed.length ? char(owed[0]) : { t: 'rack' }; also = owed.slice(1);
      }
      else if (j.stage === 'approve') has = char('approver');
      else if (j.stage === 'merge') {                        // the Approve lane's: Taylor has it until it is merged
        has = char('approver');
        if (turn === j.id && j.reviewed) { also = ['builder']; word.set(`${j.id}:builder`, `catching up with ${base}`); word.set(`${j.id}:approver`, 'merging'); }
        else { const ours = turn === j.id; checks.push({ id: j.id, running: ours, word: ours ? 'last checks' : 'next to merge' }); word.set(`${j.id}:approver`, ours ? 'merging' : 'next to merge'); }
      }
      if (!has) continue;
      held.set(j.id, has);
      const models = j.agents || {};
      info.set(j.id, { quiet, limited, order: Date.parse(j.updated || j.started || 0) || 0, title: j.title || j.id, model: (r) => models[REVIEWERS.includes(r) ? `review-${Object.keys(reviews).find((n) => seats.get(n) === r) || r}` : r] || '' });
      if (has.t === 'char') mine[has.key].push(j.id);
      for (const n of also) { mine[n].push(j.id); want.add(`${j.id}:${n}`); }
    }
    onLine = held.size;
    checks.sort((a, b) => b.running - a.running);
    // the crew: whoever has paperwork is at the desk; whoever has none hangs out
    for (const c of crew) {
      const ids = mine[c.role].sort((a, b) => info.get(b).order - info.get(a).order), at = ids.map((id) => info.get(id));
      c.jobs = ids; c.top = ids[0] || null; c.g.userData.job = c.top; c.word = (c.top && word.get(`${c.top}:${c.role}`)) || '';
      c.said = ids.length ? [] : said[c.role];
      const lims = at.map((x) => x.limited);
      c.limit = ids.length && lims.every((l) => l !== null) ? lims.reduce((a, b) => (Date.parse(b) > Date.parse(a) || !a ? b : a), '') : null;
      c.dozing = ids.length > 0 && at.every((x) => x.quiet);
      c.title = c.top ? `${num(c.top)} ${info.get(c.top).title}${info.get(c.top).model(c.role) ? ` (${info.get(c.top).model(c.role)})` : ''}` : '';
      if (ids.length) c.lastWork = sec();
    }
    const sig = jobs.map((j) => `${j.id}:${j.stage}:${j.paused ? 1 : 0}`).join();
    if (sig !== lastSig) { if (lastSig !== null || onLine) J.lastWork = sec(); lastSig = sig; }       // something happened: Jules is at the desk for it
    for (const c of crew) assign(c, instantly);
    // the paperwork: where each job's folder is now, and who walks it there
    for (const [id, has] of held) {
      let f = flows.get(id);
      const order = info.get(id).order;
      if (!f) {
        f = { id, place: has, mesh: folderFor(id), errand: null, held: null, slot: null, order };
        flows.set(id, f);
        if (!instantly && !(id in stages) && has.t === 'char' && has.key === 'intake') { f.place = { t: 'door' }; begin(f, has); }      // a new request: Riley fetches it from the door
        continue;
      }
      f.order = order;
      const dest = f.errand ? f.errand.then || f.errand.to : f.place;
      if (same(dest, has)) continue;
      if (instantly) { if (f.errand) drop(f.errand); f.place = has; } else begin(f, has);
    }
    for (const f of [...flows.values()]) if (!held.has(f.id)) { if (f.errand) drop(f.errand); scene.remove(f.mesh); flows.delete(f.id); }
    for (const k of want) if (!copies.has(k)) { const [id, role] = [k.slice(0, k.lastIndexOf(':')), k.slice(k.lastIndexOf(':') + 1)]; copies.set(k, { id, role, mesh: folderFor(id), order: 0, slot: null }); }
    for (const [k, c] of [...copies]) { if (!want.has(k)) { scene.remove(c.mesh); copies.delete(k); } else c.order = info.get(c.id).order; }
    restack();
    // the stack by the branch's door: the last twelve merged, the newest flown in
    const done = jobs.filter((j) => j.stage === 'merged').sort((a, b) => String(a.ended || a.updated).localeCompare(String(b.ended || b.updated))).slice(-12);
    merged = done.map((j) => j.id);
    for (const [i, j] of done.entries()) {
      const c = caseFor(j.id), to = slot(i);
      if (c.at !== 'stack') {
        const fresh = !first && !calm && stages[j.id] && stages[j.id] !== 'merged';
        if (c.g.parent !== stack) stack.add(c.g);
        if (fresh) { c.from = c.at === 'belt' ? c.g.position.clone() : new THREE.Vector3(RACK.x, 0.48, BELT_Z); c.fly = 1.3; } else c.g.position.copy(to);
        c.at = 'stack'; c.g.rotation.y = 0;
      } else if (!c.fly && c.g.position.distanceTo(to) > 0.01) c.g.position.copy(to);
      c.to = to;
    }
    for (const [i, k] of checks.entries()) { const c = caseFor(k.id); if (c.at !== 'belt') { belt.add(c.g); c.g.position.set(RACK.x - 1.6, 0.48, BELT_Z); c.at = 'belt'; c.fly = 0; } c.to = new THREE.Vector3(RACK.x + 0.55 - i * 0.74, 0.48, BELT_Z); }
    for (const c of [...cases.values()]) if (!merged.includes(c.id) && !checks.some((k) => k.id === c.id)) { c.g.parent && c.g.parent.remove(c.g); if (c.tag) c.tag.remove(); cases.delete(c.id); }
    for (const k of checks) { const c = caseFor(k.id); if (!c.tag) { c.tag = document.createElement('button'); c.tag.type = 'button'; c.tag.tabIndex = -1; c.tag.addEventListener('click', () => opts.open && opts.open(c.id)); tags.append(c.tag); } c.tag.className = 'tag'; c.tag.innerHTML = `<b style="color:${css(flowOf(k.id))}">${esc(num(k.id))}</b>${k.word}`; }
    for (const c of cases.values()) if (c.at === 'stack' && c.tag) { c.tag.remove(); c.tag = null; }
    const last = jobs.filter((j) => Array.isArray(j.rounds) && j.rounds.length).sort((a, b) => String(b.updated).localeCompare(String(a.updated)))[0];
    const gate = last ? (last.rounds[last.round - 1] || {}).gate : null;
    state.gateSaid = gate === 'PASS' || gate === 'FAIL' ? gate : null;
    // what waits on your desk, and on the lounge's table
    const there = (t) => [...held].filter(([, h]) => h.t === t).map(([id]) => id).sort((a, b) => info.get(b).order - info.get(a).order);
    youJobs = there('you'); holdJobs = there('hold');
    drawYou();
    holdTag.className = 'tag held'; holdTag.innerHTML = `<b>on hold</b>${listed(holdJobs)}`;
    holdTag.sized = null;

    drawUsageScreen(api && api.usage);
    drawRunningOrder(board, api);
    const talk = (api && api.talk) || null;                 // Quinn: talking while a talk's answer is being thought out
    Q.talks = (talk && talk.busy) || [];
    drawWhiteboard(talk);
    if (talk && talk.put && Q.put !== null && talk.put > Q.put && !calm) { Q.mode = 'tray'; Q.wait = 0; sheet.visible = true; goQ(AT_TRAY); }     // lines went on the list: the sheet to the tray
    if (talk) Q.put = talk.put || '';
    const todo = ((api && api.todo) || []).filter((x) => x.state !== 'done').length;
    papers.forEach((p, i) => { p.visible = i < todo; });
    tray.hidden = !todo; tray.innerHTML = `<b>${todo}</b>to do`;
    state.rebuild = !!(board && board.rebuild) && (!api || (api.can_rebuild ?? api.rebuild) !== false); state.rebuilding = !!(api && (api.runs || []).some((r) => r.working && r.job === 'app'));
    const staff = crew.filter((c) => c !== J);
    state.working = staff.filter((c) => c.mood === 'work').length; state.resting = staff.filter((c) => !c.jobs.length).length;
    state.waiting = youJobs.length; state.held = holdJobs.length;
    state.dozing = [...info.values()].filter((x) => x.quiet && x.limited === null).length; state.limited = [...info.values()].filter((x) => x.limited !== null).length;
    state.running = checks.filter((k) => k.running).length;
    if (cap) cap.innerHTML = `<b>The floor</b>${onLine ? ` · ${onLine} on the line` : ''}${state.working ? ` · ${state.working} at work` : ''}${state.running ? ` · ${state.running} in the checks` : ''}${state.held ? ` · ${state.held} on hold` : ''}${state.waiting ? ` · <i>${state.waiting === 1 ? 'a request' : `${state.waiting} requests`} in your inbox</i>` : ''}${state.dozing ? ` · ${state.dozing} with nobody on ${state.dozing === 1 ? 'it' : 'them'}` : ''}${state.limited ? ` · ${state.limited} paused by the usage limit` : ''}${!onLine ? ' · quiet: everyone is hanging out' : ''}`;
    for (const j of jobs) stages[j.id] = j.stage;
    first = first && !jobs.length; begun = true; dirty = true;           // an empty board may only be the page not having read it yet: the first jobs are placed, not walked in
  }

  // ── every frame ─────────────────────────────────────────────────────────────
  const awaited = new Set();
  function pose(c, t, dt) {
    const { rig, legs, arms, head } = c, ph = c.phase, there = arrived(c) && !c.errand, seated = there && c.sat.sit && !(c.cheer > 0);
    let reach = 1, la = 0, ra = 0, hx = 0, hy = 0, by = 0, bz = 0, lean = 0, leg = seated ? -Math.PI / 2 : 0, swing = 0;
    c.cup.visible = false;
    const walking = (c.path.length > 0) && !(c.cheer > 0);
    if (c.five) {                                          // back, up, clap, and a little hop
      const u = 1 - c.five.t / FIVE, arm = u < 0.3 ? 0.8 * (u / 0.3) : u < 0.48 ? 0.8 - 3.5 * ((u - 0.3) / 0.18) : u < 0.8 ? -2.7 : -2.7 * (1 - (u - 0.8) / 0.2);
      if (c.five.arm) ra = arm; else la = arm;
      reach = u > 0.3 && u < 0.85 ? 1.45 : 1; lean = u > 0.3 && u < 0.8 ? 0.14 : 0;
      by = u > 0.45 && u < 0.8 ? Math.sin((u - 0.45) / 0.35 * Math.PI) * 0.2 : 0; hx = -0.3;
    }
    else if (c.cheer > 0) { by = Math.abs(Math.sin(t * 9)) * 0.38; la = ra = -2.9; hx = -0.25; }
    else if (c.startle > 0) { la = ra = -2.7 + Math.sin(t * 22) * 0.15; hx = -0.3; lean = -0.22; by = c.startle > 1.2 ? 0.14 : 0; hy = c.startle < 0.9 ? 0.7 : 0; }      // the mug! then a look at the cat
    else if (walking) { swing = Math.sin(t * 10 + ph) * 0.7; by = Math.abs(Math.sin(t * 10 + ph)) * 0.04; if (c.carry) la = ra = -1.2; else { la = -swing * 0.8; ra = swing * 0.8; } }
    else if (c.carry) { la = ra = -1.2; hy = Math.sin(t * 1.4 + ph) * 0.2; }
    else if (!there) { hy = Math.sin(t * 1.2 + ph) * 0.25; }
    else if (awaited.has(c.role) && c.mood !== 'sleep') { la = ra = -0.35; hy = Math.sin(t * 1.6 + ph) * 0.45; hx = -0.05; }       // at the desk, looking out for the paperwork
    else if (c.mood === 'work') {
      const k = Math.sin(t * 15 + ph);
      la = -1.15 + k * 0.13; ra = -1.15 - k * 0.13; hx = 0.2; by = Math.abs(Math.sin(t * 3 + ph)) * 0.012;
      if (c.role === 'approver') { const u = (t * 0.45 + ph) % 1; ra = u < 0.25 ? -1.15 - Math.sin(u * 4 * Math.PI) * 1.5 : -1.05; }
      if (c.role === 'builder') { const u = (t * 0.3 + ph) % 1; if (u < 0.18) ra = -1.3 - Math.abs(Math.sin(u / 0.18 * Math.PI * 3)) * 0.9; }
      if (c.role === 'orchestrator') { const types = Math.sin(t * 0.6 + ph) > 0.2; la = -1.05 + (types ? k * 0.1 : 0); ra = -1.05 - (types ? k * 0.1 : 0); hx = types ? 0.18 : 0; hy = types ? 0 : Math.sin(t * 0.5 + ph) * 0.75; }      // a few keys, then a look over the floor
      if (c.role === 'intake') { la = -0.95 + Math.sin(t * 2.2 + ph) * 0.3; ra = -0.95 - Math.sin(t * 2.2 + ph) * 0.3; hy = Math.sin(t * 0.9 + ph) * 0.3; }
      if (ROLES[c.role].hat === 'phones') { hx = 0.08 + Math.max(0, Math.sin(t * 6.2 + ph)) * 0.16; hy = Math.sin(t * 0.8 + ph) * 0.22; la = -1.0; ra = -1.0 + Math.sin(t * 1.7 + ph) * 0.2; bz = Math.sin(t * 3.1 + ph) * 0.03; }
    }
    else if (c.mood === 'sleep') { lean = 0.3; hx = 0.7; la = ra = -0.5; by = Math.sin(t * 1.4 + ph) * 0.012; }
    else if (c.sat && c.sat.pose === 'arcade') { la = -1.25 + Math.sin(t * 13 + ph) * 0.2; ra = -1.25 - Math.sin(t * 17 + ph) * 0.2; bz = Math.sin(t * 2.3 + ph) * 0.06; hx = 0.05; by = Math.max(0, Math.sin(t * 0.9 + ph) - 0.93) * 2; }
    else {                                                 // a cup, a look round, a word with whoever is next to it
      const u = (t * 0.17 + ph) % 1, sip = u < 0.1 ? Math.sin(u / 0.1 * Math.PI) : 0;
      c.cup.visible = true; ra = -0.95 - sip * 1.2; hx = -sip * 0.3; hy = Math.sin(t * 0.5 + ph * 3) * 0.55; la = Math.sin(t * 0.7 + ph) * 0.1;
      if (seated) { lean = -0.16; la = -0.5; }
      else if (c.sat && c.sat.pose === 'lean') { bz = 0.12; la = 0.15; hy = 0.35 + Math.sin(t * 0.4 + ph) * 0.35; }      // by the door, an eye on it
      else bz = Math.sin(t * 1.1 + ph) * 0.05;
    }
    const k = Math.min(1, dt * (c.five ? 32 : 12));
    legs[0].rotation.x = ease(legs[0].rotation.x, leg + swing, k); legs[1].rotation.x = ease(legs[1].rotation.x, leg - swing, k);
    arms[0].rotation.x = ease(arms[0].rotation.x, la, k); arms[1].rotation.x = ease(arms[1].rotation.x, ra, k);
    head.rotation.x = ease(head.rotation.x, hx, k); head.rotation.y = ease(head.rotation.y, hy, k);
    rig.position.y = ease(rig.position.y, by, k * 1.5); rig.rotation.x = ease(rig.rotation.x, lean, k); rig.rotation.z = ease(rig.rotation.z, bz, k);
    for (const [i, a] of arms.entries()) a.scale.y = ease(a.scale.y, c.five && c.five.arm === i ? reach : 1, k);
  }
  const v = new THREE.Vector3(), labels = [];
  function label(o, el, said, x, y, z, w, h) {              // where a tag would like to be; frame() settles them
    if (said !== o.sized) { o.wide = el.offsetWidth; o.sized = said; }
    v.set(x, y, z).project(camera);
    labels.push({ el, wide: o.wide, sx: Math.max(o.wide / 2 + 4, Math.min(w - o.wide / 2 - 4, (v.x + 1) / 2 * w)), sy: Math.max(20, (1 - v.y) / 2 * h) });
  }
  function pin(el, x, y, z, w, h) { v.set(x, y, z).project(camera); el.style.left = `${((v.x + 1) / 2 * w).toFixed(1)}px`; el.style.top = `${((1 - v.y) / 2 * h).toFixed(1)}px`; }
  const when = (iso) => { const d = new Date(iso); return `${d.toDateString() === new Date().toDateString() ? '' : d.toLocaleDateString([], { weekday: 'short' }) + ' '}${d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`; };
  function tagOf(c) {                                       // name, role, and the jobs on its desk (or what it's carrying)
    const e = c.errand, lim = c.limit !== null && !c.carry;
    let what = '', cls = 'tag';
    if (c.carry && e) what = `<span data-job="${esc(e.f.id)}" style="color:${css(flowOf(e.f.id))}">${esc(num(e.f.id))}</span><i>→ ${e.to.t === 'char' ? esc(seatWord(e.to.key)) : e.to.t === 'you' ? 'your inbox' : e.to.t === 'hold' ? 'on hold' : e.to.t === 'rack' ? 'checks' : 'desk'}</i>`;
    else if (c.jobs.length) what = `${listed(c.jobs)}${c.word && !lim && c.mood !== 'sleep' ? `<i>${esc(c.word)}</i>` : ''}${lim ? `<i>usage limit${c.limit && Date.parse(c.limit) > Date.now() ? ` till ${when(c.limit)}` : ''}</i>` : c.mood === 'sleep' ? '<i>zz</i>' : ''}`;
    else if (c.said.length) { const s = c.said[c.said.length - 1]; what = `<span data-job="${esc(s.id)}" style="color:${css(flowOf(s.id))}">${esc(num(s.id))}</span><i>${s.v === 'PASS' ? '✓' : '✕'}</i>`; cls += s.v === 'PASS' ? ' pass' : ' changes'; }
    if (lim && c.jobs.length) cls += ' limit';
    if (!c.jobs.length && !c.carry && (c !== J || c.spot !== c.desk)) cls += ' idle';
    return [cls, `<b>${esc(c.name)}</b>${esc(seatWord(c.role))}${what}`];
  }
  let doorOpen = 0, lights = 0.4, amber = 0, mix = 0, play = 0;
  function frame(t, dt) {
    const w = host.clientWidth, h = host.clientHeight;
    let atMix = 0, playing = false;
    clockNow = t;
    // errands: each of the crew does the first of its own, one at a time
    awaited.clear();
    for (const c of crew) {
      if (!c.errand && c.queue.length && !c.five && !(c.cheer > 0)) c.errand = c.queue[0];
      if (c.errand) step(c.errand, dt);
      if (c.errand && c.errand.phase !== 'fetch' && c.errand.to.t === 'char' && c.errand.to.key !== c.role) awaited.add(c.errand.to.key);
    }
    if (begun) for (const c of crew) assign(c, calm);
    for (const s of desks) s.live = false;
    for (const c of crew) {
      if (c.startle > 0) c.startle -= dt;
      if (c.five) {
        const was = c.five.t; c.five.t -= dt;
        if (c.five.lead && was > FIVE * 0.5 && c.five.t <= FIVE * 0.5) spark(c.five.at);
        if (c.five.t <= 0) { c.five = null; if (c.at && !c.path.length) c.g.rotation.y = c.at.face; }
      }
      else if (c.cheer > 0) c.cheer -= dt;
      else if (c.path.length) {
        const to = c.path[0], dx = to.x - c.g.position.x, dz = to.z - c.g.position.z, d = Math.hypot(dx, dz), stride = 2.4 * dt;
        if (calm || d <= stride) {
          c.g.position.x = to.x; c.g.position.z = to.z; c.path.shift();
          if (!c.path.length) { c.at = c.dest; c.sat = c.dest === c.spot ? c.spot : null; c.g.rotation.y = to.face !== undefined ? to.face : c.g.rotation.y; }
        }
        else { c.g.position.x += dx / d * stride; c.g.position.z += dz / d * stride; let a = Math.atan2(dx, dz) - c.g.rotation.y; a = Math.atan2(Math.sin(a), Math.cos(a)); c.g.rotation.y += a * Math.min(1, dt * 14); }
      } else if (arrived(c) && !c.errand) {
        if (c.sat === c.desk) c.sat.live = (c.mood === 'work' && !awaited.has(c.role)) || c.mood === 'sleep';
        if (c.sat.pose === 'arcade') playing = true;
        if (REVIEWERS.includes(c.role) && c.sat === c.desk && c.mood === 'work') atMix++;
      }
      pose(c, t, dt);
      const [cls, html] = tagOf(c);
      if (c.tag.className !== cls) c.tag.className = cls;
      if (c.html !== html) { c.tag.innerHTML = html; c.html = html; c.tag.title = `${c.name}, ${seatWord(c.role, true)}${c.title ? ` — ${c.title}` : ''}`; }
      c.tag.hidden = false;
      label(c, c.tag, html, c.g.position.x, 1.72 + (ROLES[c.role].hat === 'top' ? 0.12 : 0), c.g.position.z, w, h);
    }
    // each folder: in someone's hands, or on a pile
    for (const f of flows.values()) {
      const g = f.mesh, hands = f.held;
      if (hands) { const a = hands.g.rotation.y; g.position.set(hands.g.position.x + Math.sin(a) * 0.34, 0.74 + hands.rig.position.y, hands.g.position.z + Math.cos(a) * 0.34); g.visible = true; continue; }
      g.visible = pile(f);
    }
    for (const k of copies.values()) k.mesh.visible = pile(k);
    youTag.hidden = false; label(youTag, youTag, youTag.innerHTML, YOU.x, 1.78, YOU.z - 0.68, w, h);
    quinn(t, dt, w, h);
    // you: at the laptop, reading, now and then a look at the inbox; reaching across when you've answered one
    if (reaching > 0) reaching -= dt;
    for (const f of flows.values()) if (f.reach > 0) f.reach -= dt;
    {
      const u = reaching > 0 ? 1 - reaching / REACH : 0, look = youJobs.length ? Math.sin(t * 0.7) * 0.35 - 0.2 : Math.sin(t * 0.4) * 0.15, k2 = Math.min(1, dt * 10);
      const turn = reaching > 0 ? -0.55 + u * 1.1 : 0, arm = reaching > 0 ? -1.45 : -1.05 + Math.sin(t * 14) * 0.08;
      me.rig.rotation.y = ease(me.rig.rotation.y, turn, k2); me.head.rotation.y = ease(me.head.rotation.y, reaching > 0 ? 0 : look, k2); me.head.rotation.x = ease(me.head.rotation.x, reaching > 0 ? 0.1 : 0.25, k2);
      me.arms[0].rotation.x = ease(me.arms[0].rotation.x, reaching > 0 ? -1.1 : -1.05 - Math.sin(t * 14) * 0.08, k2); me.arms[1].rotation.x = ease(me.arms[1].rotation.x, arm, k2);
    }
    holdTag.hidden = !holdJobs.length; if (holdJobs.length) label(holdTag, holdTag, holdTag.innerHTML, LOUNGE.x, 0.9, LOUNGE.z, w, h);
    for (const c of cases.values()) if (c.tag && c.at === 'belt') label(c, c.tag, c.tag.innerHTML, c.g.position.x, 0.98, c.g.position.z, w, h);
    const telling = !calm && kitty.until > t; meow.hidden = !telling;
    if (telling) label(kitty, meow, meow.innerHTML, cat.position.x, cat.position.y + 0.85, cat.position.z, w, h);
    labels.sort((a, b) => b.sy - a.sy || a.sx - b.sx);
    for (let i = 0; i < labels.length; i++) {               // nudged up until no tag below it is in the way
      const c = labels[i];
      for (let n = 0; n < 6; n++) {
        let hit = false;
        for (let j = 0; j < i && !hit; j++) { const o = labels[j]; hit = Math.abs(o.sx - c.sx) < (o.wide + c.wide) / 2 + 3 && Math.abs(o.sy - c.sy) < 17; }
        if (!hit) break;
        c.sy -= 17;
      }
      c.el.style.left = `${c.sx.toFixed(1)}px`; c.el.style.top = `${c.sy.toFixed(1)}px`;
    }
    labels.length = 0;
    if (!tray.hidden) pin(tray, TRAY.x, 1.25, TRAY.z, w, h);
    const k = Math.min(1, dt * 4), busy = onLine > 0 || checks.some((c) => c.running);
    const near = !!R.errand && Math.hypot(R.g.position.x - DOORIN.x, R.g.position.z - DOORIN.z) < 1.3;
    doorOpen = ease(doorOpen, near ? 1 : 0, k * 1.6); door.rotation.y = -doorOpen * 1.4;
    lights = ease(lights, busy ? 1 : 0.45, k * 0.6); sky.intensity = 0.6 + lights * 1.3; key.intensity = 0.9 + lights * 2.0;
    for (const [i, b] of bulbs.entries()) b.material.emissiveIntensity = (0.4 + lights * 1.4) * (0.88 + Math.sin(t * 1.3 + i) * 0.12);
    neon.material.opacity = (0.5 + lights * 0.5) * (Math.sin(t * 23) > 0.985 ? 0.55 : 1);
    for (const s of desks) { if (s.pool) s.pool.material.opacity = ease(s.pool.material.opacity, s.live ? 0.11 : 0, k); if (s.mark) s.mark.material.emissiveIntensity = ease(s.mark.material.emissiveIntensity, s.live ? 1.6 : 0, k); }
    mix = ease(mix, atMix ? 1 : 0, k); mixPool.material.opacity = mix * 0.07;
    for (const [i, f] of faders.entries()) f.material.emissiveIntensity = mix * (Math.sin(t * (3 + (i % 5)) + i * 1.7) > 0.1 ? 1.5 : 0.15);
    play = ease(play, playing ? 1 : 0, k); screen.material.emissiveIntensity = 0.35 + play * (1 + Math.sin(t * 9) * 0.5); screen.material.emissive.setHex(playing && Math.sin(t * 2.2) > 0 ? 0xff8fc7 : 0x7fd6ff); marquee.material.emissiveIntensity = 0.6 + lights * 0.6;
    amber = ease(amber, state.waiting ? 1 : 0, k); shade.material.emissiveIntensity = amber * 1.4; amberPool.material.opacity = amber * (0.17 + Math.sin(t * 1.6) * 0.03);
    beacon.material.emissiveIntensity = state.rebuilding ? 1.2 + Math.sin(t * 14) * 0.9 : state.rebuild ? 0.9 + Math.sin(t * 2.4) * 0.7 : 0;
    // the rack: needles sweep and lamps chase while the checks run; at rest they show what it last said
    const running = checks.some((c) => c.running);
    for (const [i, n] of needles.entries()) n.rotation.z = ease(n.rotation.z, running ? Math.sin(t * (3.1 + i * 0.7) + i) * 0.9 : state.gateSaid === 'FAIL' ? 0.8 : state.gateSaid === 'PASS' ? -0.5 : 0, k * 3);
    for (const [i, l] of leds.entries()) { l.material.emissive.setHex(!running && state.gateSaid === 'FAIL' ? FAIL : PASS); l.material.emissiveIntensity = running ? (Math.floor(t * 7) % 5 === i ? 1.8 : 0.2) : state.gateSaid ? 0.55 : 0.08; }
    rack.position.y = running ? Math.abs(Math.sin(t * 22)) * 0.012 : 0;
    for (const r of rollers) r.rotation.y += running ? dt * 5 : 0;
    for (const c of cases.values()) {
      if (c.fly > 0 && c.at === 'stack') {                     // from the rack to the stack, in an arc; then it's on the branch
        c.fly -= dt; const u = 1 - Math.max(0, c.fly) / 1.3, e = u * u * (3 - 2 * u);
        c.g.position.lerpVectors(c.from, c.to, e); c.g.position.y += Math.sin(u * Math.PI) * 1.9; c.g.rotation.y = (1 - e) * 5;
        if (c.fly <= 0) { c.fly = 0; c.g.position.copy(c.to); c.g.rotation.y = 0; burst(c.to); for (const x of crew) if (!x.path.length && x.mood !== 'sleep' && !x.five) x.cheer = 1.3; }
      } else if (c.at === 'belt' && c.to) {
        c.g.position.x = ease(c.g.position.x, c.to.x, k * 1.5);
        const mine2 = checks.find((q) => q.id === c.id);
        c.g.position.y = 0.48 + (mine2 && mine2.running ? Math.abs(Math.sin(t * 16)) * 0.02 : 0);
      }
    }
    for (let i = confetti.length - 1; i >= 0; i--) {
      const p = confetti[i]; p.life -= dt; p.v.y -= 6.5 * dt; p.m.position.addScaledVector(p.v, dt); p.m.rotation.x += p.spin * dt; p.m.rotation.z += p.spin * 0.7 * dt;
      if (p.m.position.y < 0.03) { p.m.position.y = 0.03; p.v.set(0, 0, 0); p.spin = 0; }
      if (p.life <= 0) { scene.remove(p.m); p.m.geometry.dispose(); p.m.material.dispose(); confetti.splice(i, 1); }
    }
    for (let i = spills.length - 1; i >= 0; i--) {              // a mug on its way down, then what's left of it, for a while
      const s = spills[i]; s.t += dt;
      if (s.m) { s.v.y -= 9 * dt; s.m.position.addScaledVector(s.v, dt); s.m.rotation.z -= dt * 11; if (s.m.position.y <= 0.05) smash(s); }
      else { const g = Math.min(1, 0.2 + s.t * 1.6); s.pool.scale.set(g, 1, g); s.pool.material.opacity = 0.92 * Math.min(1, (45 - s.t) / 4);
        if (s.t > 45) { scene.remove(s.mess); s.pool.geometry.dispose(); s.pool.material.dispose(); MUG.mug.visible = true; spills.splice(i, 1); } }
    }
    // the cooler bubbles; the clock tells the time
    bubble.position.y = 0.8 + ((t * 0.35) % 1) * 0.36; bubble.visible = ((t * 0.35) % 3) < 1;
    const d = new Date(); hands[0].rotation.z = -((d.getHours() % 12) + d.getMinutes() / 60) / 12 * Math.PI * 2; hands[1].rotation.z = -(d.getMinutes() + d.getSeconds() / 60) / 60 * Math.PI * 2;
    exitLamp.material.emissiveIntensity = 0.5 + doorOpen * 1.2;
    // the cat naps when the line is empty, and wanders the aisle when it isn't
    if (!calm) {
      const up = mischief(dt);
      if (!up && (kitty.hop > 0 || cat.position.y > 0)) { kitty.vy -= 9 * dt; cat.position.y = Math.max(0, cat.position.y + kitty.vy * dt); if (cat.position.y === 0) kitty.hop = 0; }
      const asleep = !up && !busy && !kitty.to;
      if (!up && !busy && kitty.mode !== 'sleep') { kitty.mode = 'sleep'; kitty.to = P(NAP.x, NAP.z); }
      if (!up && busy && kitty.mode === 'sleep') { kitty.mode = 'roam'; kitty.wait = 1.5; }
      if (up) ;
      else if (kitty.to) {
        const dx = kitty.to.x - cat.position.x, dz = kitty.to.z - cat.position.z, dd = Math.hypot(dx, dz), pad = 0.8 * dt;
        if (dd <= pad) kitty.to = null, kitty.wait = 3 + (hash(`c${Math.floor(t)}`) % 60) / 10;
        else { cat.position.x += dx / dd * pad; cat.position.z += dz / dd * pad; cat.rotation.y = Math.atan2(dx, dz); }
      } else if (kitty.mode === 'roam' && (kitty.wait -= dt) <= 0) kitty.to = P(-6.5 + (hash(`x${Math.floor(t * 7)}`) % 160) / 10, A2 - 0.25 + (hash(`z${Math.floor(t * 5)}`) % 6) / 10);
      const walking = up === 'go' || (!up && !!kitty.to);
      catLegs.forEach((l, i) => { l.visible = !asleep; l.position.y = 0.065 + (walking ? Math.max(0, Math.sin(t * 12 + i * 1.6)) * 0.03 : 0); });
      catBody.position.y = ease(catBody.position.y, asleep ? 0.1 : 0.22, k * 2); catBody.scale.y = asleep ? 1 + Math.sin(t * 1.5) * 0.06 : 1;
      catHead.position.y = ease(catHead.position.y, asleep ? 0.1 : 0.3, k * 2); catHead.position.x = ease(catHead.position.x, asleep ? 0.12 : 0, k * 2);
      catTail.position.y = ease(catTail.position.y, asleep ? 0.08 : 0.3, k * 2); catTail.rotation.y = Math.sin(t * (walking ? 5 : 1.3)) * 0.5; catTail.rotation.x = asleep ? 0 : 0.6;
    }
    renderer.render(scene, camera);
  }
  function pile(f) {                                         // a folder on its pile: a desk, your desk, the lounge's table
    const s = f.slot;
    if (!s) return false;
    let p;
    if (s.k === 'you') p = tmp.set(INBOX.x, 0.81 + s.i * 0.045, INBOX.z);
    else if (s.k === 'out' && f.reach > 0) { const u = 1 - f.reach / REACH, e = u * u * (3 - 2 * u); p = tmp.set(INBOX.x + (OUTBOX.x - INBOX.x) * e, 0.81 + s.i * 0.045 + Math.sin(u * Math.PI) * 0.3, INBOX.z - Math.sin(u * Math.PI) * 0.25); }
    else if (s.k === 'out') p = tmp.set(OUTBOX.x, 0.81 + s.i * 0.045, OUTBOX.z);
    else if (s.k === 'hold') p = tmp.set(LOUNGE.x, 0.34 + s.i * 0.045, LOUNGE.z);
    else p = who[s.k].desk.tray(s.i);
    f.mesh.position.copy(p); f.mesh.position.x += ((s.i * 3) % 5 - 2) * 0.014;      // a pile a little out of true, so each folder's colour shows
    return true;
  }

  // ── the view: the whole room from the front, whatever the shape of the space it has ──────────
  // about 42° down on the strip under the lanes, high enough that nobody stands behind anybody; steeper (up to about
  // 55°) where the space is taller than the room is deep, as full screen on a 16:9 window, so the room fills more of it
  const pitchFor = (w, h) => 0.74 + Math.max(0, Math.min(1, (3 - w / h) / 1.3)) * 0.22;
  function fit() {
    const w = host.clientWidth, h = host.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    const at = new THREE.Vector3(MID, 0.8, 0), pitch = pitchFor(w, h);
    camera.position.set(at.x, at.y + Math.sin(pitch) * 60, at.z + Math.cos(pitch) * 60);
    camera.lookAt(at); camera.updateMatrixWorld();
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    for (const x of [W0 - 0.1, W1 + 0.1]) for (const y of [-0.4, 2.95]) for (const z of [-4.3, 4.3]) { v.set(x, y, z).applyMatrix4(camera.matrixWorldInverse); x0 = Math.min(x0, v.x); x1 = Math.max(x1, v.x); y0 = Math.min(y0, v.y); y1 = Math.max(y1, v.y); }
    const s = Math.max((x1 - x0) / w, (y1 - y0) / h) * 1.03, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    Object.assign(camera, { left: cx - w * s / 2, right: cx + w * s / 2, top: cy + h * s / 2, bottom: cy - h * s / 2 }); camera.updateProjectionMatrix();
    host.classList.toggle('small', 1 / s < 30);
    dirty = true;
  }
  new ResizeObserver(fit).observe(host);

  // ── pointing at things ──────────────────────────────────────────────────────
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
  function under(e) {
    const r = canvas.getBoundingClientRect(); ndc.set((e.clientX - r.left) / r.width * 2 - 1, -((e.clientY - r.top) / r.height * 2 - 1));
    ray.setFromCamera(ndc, camera);
    const targets = [...crew.map((c) => c.g), ...[...cases.values()].map((c) => c.g), ...[...flows.values()].map((f) => f.mesh), ...[...copies.values()].map((k) => k.mesh), cat];
    for (const hit of ray.intersectObjects([...targets, Q.g, wb], true)) { let o = hit.object; while (o && !o.userData.job && !o.userData.cat && !o.userData.talk) o = o.parent; if (o && o.visible) return o; }
    return null;
  }
  canvas.addEventListener('pointermove', (e) => { const o = under(e); canvas.style.cursor = o ? 'pointer' : ''; const k = (o && (o.userData.job || (o.userData.talk && 'talk'))) || null; if (k !== hover) { hover = k; dirty = true; } });
  canvas.addEventListener('pointerleave', () => { hover = null; });
  canvas.addEventListener('click', (e) => {
    const o = under(e); if (!o) return;
    if (o.userData.cat) { if (!kitty.hop && !calm && !kitty.prank) { kitty.hop = 1; kitty.vy = 3.1; } return; }
    if (o.userData.talk) return opts.talk && opts.talk(Q.talks[0] ? Q.talks[0].id : undefined);
    if (opts.open) opts.open(o.userData.job);
  });

  let dirty = true, last = performance.now(), shown = 0, lost = false;
  canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); lost = true; });
  canvas.addEventListener('webglcontextrestored', () => { lost = false; dirty = true; });
  function loop(now) {
    requestAnimationFrame(loop);
    if (lost || document.hidden || !host.clientWidth) { last = now; return; }      // hidden: nothing to draw (not offsetParent: full screen is position: fixed)
    let lively = onLine > 0 || confetti.length > 0 || spills.some((s) => s.m) || checks.length > 0 || !!kitty.to || kitty.hop > 0 || [...cases.values()].some((c) => c.fly);
    for (const c of crew) if (c.path.length || c.queue.length || c.five || c.cheer > 0) lively = true;
    if (quinnBusy()) lively = true;
    if (!dirty && now - shown < (calm ? 1000 : lively ? 30 : 66)) return;          // 30 pictures a second while there's work on the line, 15 without
    const dt = Math.min(0.1, (now - last) / 1000); last = now; shown = now; dirty = false;
    frame(calm ? 0 : now / 1000, calm ? 1 : dt);
  }
  fit(); requestAnimationFrame(loop);
  return { update, fit };
}
