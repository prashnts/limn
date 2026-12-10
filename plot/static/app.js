// Limn plot - the web UI. The server (plot/server.py) does the slicing; this
// draws the bed, lets you place and paint drawings, and shows the G-code back.
// World coordinates are bed mm, y up: #world flips them.
'use strict';

const NS = 'http://www.w3.org/2000/svg';
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, d = 2) => (v === null || v === undefined || Number.isNaN(+v)) ? '' : String(+(+v).toFixed(d));
const store = {
  get(k, d) { try { const v = localStorage.getItem('limn-plot:' + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('limn-plot:' + k, JSON.stringify(v)); } catch { /* private mode */ } },
};

// This browser's settings (the Settings page). twoPress null: on touch screens
const UI = { font: '3270', rotate: true, bedArt: false, twoPress: null, touches: true, ...store.get('ui', {}) };
const touchScreen = () => document.documentElement.dataset.touch === '1';
const twoPresses = () => (UI.twoPress === null ? touchScreen() : UI.twoPress);
const rotated = () => !!UI.rotate;
// The view turned 90 degrees clockwise: +X goes down the screen, +Y to the right
const WORLD = () => (rotated() ? 'matrix(0 1 1 0 0 0)' : 'scale(1,-1)');
// Text at a world point, upright on the screen whichever way the view is
const uprightAt = (x, y) => `translate(${x} ${y}) ${WORLD()}`;
// A direction on the screen (right, up) -> in the world
const screenDir = (dx, dy) => (rotated() ? [-dy, dx] : [dx, dy]);

let S = null;                   // the server's state
let sel = store.get('sel', null);
let view = store.get('view', 'tools');
let paintTo = null;             // tool id | 'mask' | 'skip' | 'reset'
let paintTarget = 'both';
let paintScope = 'shape';
const geo = {};                 // object id -> {sig, data}
let preview = null;
let gcodeLines = null;
let vb = null;                  // viewBox, svg user units (x, -y)
let shapeSel = { id: null, idx: new Set() };   // shapes picked with the shapes tool (A), of one drawing
const multi = new Set();        // drawings picked together (Shift-click), to group them
let openChip = null;            // 'drawing|colour key': the layer chip whose settings are open
const openLayers = new Set();   // 'drawing|layer': showing all its chips
const hiddenObjs = new Set(store.get('hiddenObjs', []));   // drawings not shown (they still plot)
function setHidden(id, hide) {
  hide ? hiddenObjs.add(id) : hiddenObjs.delete(id);
  store.set('hiddenObjs', [...hiddenObjs]);
  renderObjectList(); renderObjects();
}
// Pens' layers not shown (T0.., mask, skip): on the canvas and in the Paths view. They still plot
const hiddenLayers = new Set(store.get('hiddenLayers', []));
function setLayerHidden(to, hide) {
  hide ? hiddenLayers.add(to) : hiddenLayers.delete(to);
  store.set('hiddenLayers', [...hiddenLayers]);
  renderObjects(); renderLayers(); renderObjectPanel();
  if (preview) scrubTo(+$('#scrubber').value);
  loadTouches();          // the Live button leaves hidden pens out
}

// --- server ---------------------------------------------------------------
async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  let r;
  try { r = await fetch(url, opts); } catch (e) { toast(`${method} ${url}: the server can't be reached (${e.message})`, true); throw e; }
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* not json */ }
    toast(msg, true);
    throw new Error(msg);
  }
  const type = r.headers.get('content-type') || '';
  return type.includes('json') ? r.json() : r.text();
}

// Instead of confirm(): a button acts only when pressed twice within ARM_MS. The first press turns it
// yellow (.armed) and its label to "Press again"; nothing happens on one stray click, and no dialog is
// in the way. One armed at a time; it disarms by itself, its label back. Remembered by `key`, not by the
// element: a panel redrawn meanwhile (the printer poll) shows it armed again (fill) and the second
// press still works.
const ARM_MS = 4000;
const armed = new Map();        // key -> {at, btn, path, html, timer}
function pathOf(el) {
  const parts = [];
  while (el && !el.id && el.parentElement) {
    parts.unshift(`:nth-child(${[...el.parentElement.children].indexOf(el) + 1})`);
    el = el.parentElement;
  }
  return el && el.id ? [`#${CSS.escape(el.id)}`, ...parts].join(' > ') : null;
}
function armedButtons(a) {
  // its button, and the one drawn in its place since (the same place, the same label)
  const now = a.path && document.querySelector(a.path);
  return [a.btn, now].filter((b, i, all) => b && all.indexOf(b) === i && (b.classList.contains('armed') || b.innerHTML === a.html));
}
function showArmed(b, a, on) {
  if (on && !b.classList.contains('armed')) {
    b.style.minWidth = `${b.offsetWidth}px`;
    b.classList.add('armed');
    b.textContent = 'Press again';
  } else if (!on && b.classList.contains('armed')) {
    b.classList.remove('armed');
    b.innerHTML = a.html;
    b.style.minWidth = '';
  }
}
function disarm(key) {
  const a = armed.get(key);
  if (!a) return;
  clearTimeout(a.timer);
  armed.delete(key);
  for (const b of armedButtons(a)) showArmed(b, a, false);
}
function reArm() {              // after a redraw: the armed ones look armed again
  for (const a of armed.values()) for (const b of armedButtons(a)) showArmed(b, a, true);
}
const ALWAYS_TWICE = /^(clear-captures|del-capture|run-forget|pen-|font-)/;     // what nothing brings back
function twice(key, btn, what) {
  if (!twoPresses() && !ALWAYS_TWICE.test(key)) return true;
  btn = btn && btn.closest ? btn.closest('button, a, label.button') || btn : btn;      // not an icon in it
  const a = armed.get(key);
  if (a && Date.now() - a.at < ARM_MS) {
    disarm(key);
    return true;
  }
  for (const k of [...armed.keys()]) disarm(k);
  const rec = { at: Date.now(), btn, path: btn ? pathOf(btn) : null, html: btn ? btn.innerHTML : '' };
  rec.timer = setTimeout(() => disarm(key), ARM_MS);
  armed.set(key, rec);
  if (btn) showArmed(btn, rec, true);
  toast(`${what}: press again to do it`);
  return false;
}

let toastTimer = null;
function toast(msg, bad = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast' + (bad ? ' bad' : '');
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, bad ? 6000 : 3000);
}

// Something under way (an upload, reading a big drawing): a toast that stays until done(),
// with a spinner; called again, it changes the text
let workingN = 0;
function working(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast busy';
  t.hidden = false;
  clearTimeout(toastTimer);
  const me = ++workingN;
  return () => { if (me === workingN && t.classList.contains('busy')) t.hidden = true; };
}
// A drawing off the bed at once, the server told after (it brings it back if that fails)
async function removeObject(id) {
  const g = $(`#design-layer g.obj[data-id="${CSS.escape(id)}"]`);
  if (g) g.style.display = 'none';
  $('#paths-layer').classList.add('stale');
  try { setState(await api('DELETE', `/api/objects/${id}`)); } catch (e) { if (g) g.style.display = ''; throw e; }
}

// Panels are redrawn whole. A redraw the printer poll brings (not something done
// here) waits while you are in that panel: it would close an open select, drop a
// half-typed value or end a drag. It comes once you leave the panel.
let background = false;
const later = new Map();        // panel -> the html it waits to show
// Busy = typing in it, a select open, a drag, or a pointer held down on it (the click lands first).
// Not a focused button: a click leaves focus on it (Chrome, Firefox), and the panel then froze until a
// click elsewhere (2026-12-10: the Machine page's cards stopped after On/Status/Tare).
const TYPED = /^(text|number|search|email|url|tel|password|date|time|datetime-local|month|week|color)$/;
const typing = (a) => !!a && (a.isContentEditable || a.tagName === 'TEXTAREA' || a.tagName === 'SELECT'
  || (a.tagName === 'INPUT' && TYPED.test(a.type)));
let pressed = null;             // what a pointer is held down on
document.addEventListener('pointerdown', (e) => { pressed = e.target; }, true);
const release = () => { pressed = null; setTimeout(flushLater, 0); };
document.addEventListener('pointerup', release, true);
document.addEventListener('pointercancel', release, true);
window.addEventListener('blur', release);
const busyIn = (el) => (typing(document.activeElement) && el.contains(document.activeElement))
  || !!(pressed && el.contains(pressed)) || !!(numDrag && el.contains(numDrag.input));
function fill(el, html) {
  if (background) {
    if (el._html === html) return;
    if (busyIn(el)) { later.set(el, html); return; }
  }
  later.delete(el);
  el.innerHTML = html;
  el._html = html;
  helpify(el);
  if (armed.size) reArm();
}

// Tooltips for the fields the panels draw: by data-k / data-f / data-pf / data-p / id
const HELP = {
  z_touch: 'G-code z where a pen whose tag is right first touches the paper; pen-down is this less the pen\'s press',
  z_min: 'The lowest z anything goes to (Klipper\'s limit less a tag\'s dz)',
  z_max: 'The highest z anything goes to',
  z_travel: 'Height of long travels over the paper',
  hop_distance: 'Travels shorter than this (mm) only hop the pen\'s lift; longer ones go up to z travel',
  clearance: 'mm over a zone or an object that a travel crosses',
  feed_travel: 'Speed of travels, mm/min',
  order_time: 's spent improving the order of the strokes (shorter travels)',
  width: 'The line it leaves, mm: fills are spaced by it',
  press: 'mm past first touch while drawing (z touch less this is pen-down); fineliners 0.15, felt tips 0.3',
  press_max: 'Never pressed more than this, whatever a job asks: fineliners are delicate',
  overlap: 'How much of its width neighbouring fill lines share',
  feed: 'Drawing speed, mm/min',
  z_down: 'Pen-down over the surface, for a tool without a press',
  hop: 'Lift over pen-down between strokes, for a tool without a press',
  link: 'Stays down across gaps up to this (mm); empty: half its width',
  plunge_feed: 'Speed coming down onto the paper, mm/min',
  wear: 'A pencil goes this much lower per metre drawn',
  focus: 'A laser\'s height over the surface',
  power: 'Laser power, 0-255',
  reload_every: 'A brush goes back to its well every this many mm',
  well_z: 'Brush height in the well',
  bleed: 'mm kept clear around what another tool (or a mask) draws on top: inks that run don\'t meet',
  layers: 'Light under dark: a lighter ink isn\'t cut out where a darker one draws over it, it is drawn whole and the light pens plot first, so the dark outlines over them stay crisp. Cut out: each ink only where it shows',
  small: 'Shapes too small or dense for the tool\'s line (it would fill them in: tiny handwriting, text): leave them out, draw them with a warning, or just draw them',
  tone: 'Fills: solid in the pen, or screened: lines with paper between, as many as make the colour as light as it is in the pen\'s ink (a grey in the black pen)',
  dense: 'Exact: every shape followed as it is. Merge: small shapes of one pen whose inks touch (a scatter plot\'s dots, short dashes close together) are one area, filled once',
  overdraw: 'Lines that would go over ink drawn on top of them, which soaks and tears the paper: cut there (another pen\'s ink kept its bleed clear, its own where they run along it; ends give way first), only warned about, or drawn anyway',
  dry: 'Minutes it may stay out of its cap in the machine before the dock goes red and beeps (the clock stops while the pens are in use)',
  webcam: 'The camera\'s name in Moonraker\'s webcams',
  focus_z: 'Camera: the G-code z where what lies on the bed is sharpest',
  fov: 'Camera: mm across and down one shot, at its focus height',
  'f-x': 'Where the drawing\'s corner goes, mm along X (drag sideways to change)',
  'f-y': 'Where the drawing\'s corner goes, mm along Y (drag sideways to change)',
  'f-r': 'Turn, degrees about its corner',
  'f-s': 'Size, % of the SVG\'s own',
  'f-occ': 'Shapes on top hide what is under them, as the SVG shows it',
  to: 'The tool this colour is drawn with; mask: it hides what is under it; skip: not drawn',
  fill: 'How insides are filled: lines one way, both ways, rings following the outline, or not at all',
  angle: 'Fill lines\' angle, degrees',
  border: 'Draw the outline around a fill too',
  spacing: 'mm between fill lines; empty: from the tool\'s width and overlap',
  stroke: 'Outlines: a line down the middle, or as wide as the SVG has them',
  mode: 'This text in its own font (uploaded), a single-line font, or not at all',
  line_font: 'The single-line font it is drawn in',
  font: 'The uploaded font it is drawn in; by family: the one matching the SVG',
  'm-bed': 'The bed on the plotter: its paper is the draw area',
  'm-follow': 'Take the bed from Klipper as it changes',
  key: 'The pen type\'s key, on the tags: up to 8 of a-z 0-9 - _ . , never renamed',
  name: 'Its name', short: 'How tags name it, with the colour: up to 20 characters',
  kind: 'What sort of tool: pen, pencil, brush, laser, camera',
};
function helpify(root) {
  for (const el of root.querySelectorAll('input, select, button, label')) {
    if (el.title) continue;
    const k = el.dataset.k || el.dataset.dk || el.dataset.f || el.dataset.pf || el.dataset.p || el.id;
    if (k && HELP[k]) el.title = HELP[k];
  }
}
function flushLater() {
  for (const [el, html] of later) if (!busyIn(el)) { later.delete(el); el.innerHTML = html; el._html = html; }
}
document.addEventListener('focusout', () => setTimeout(flushLater, 0));
function quietly(fn) { background = true; try { fn(); } finally { background = false; } }

function setState(s, { slice = true, quiet = false } = {}) {
  S = s;
  if (sel && !S.job.objects.some((o) => o.id === sel)) sel = null;
  if (!sel && S.job.objects.length) sel = S.job.objects[0].id;
  store.set('sel', sel);
  quiet ? quietly(render) : render();
  if (slice) scheduleSlice();
}

const obj = (id) => S.job.objects.find((o) => o.id === id);
const info = (id) => S.objects[id];

// --- slicing ----------------------------------------------------------------
let sliceTimer = null, slicing = false, again = false;
function scheduleSlice(delay = 200) {
  clearTimeout(sliceTimer);
  $('#paths-layer').classList.add('stale');
  sliceTimer = setTimeout(runSlice, delay);
}
async function runSlice() {
  if (slicing) { again = true; return; }
  if (!S.job.objects.length) { preview = null; renderPreview(); renderOutput(); status('empty bed'); return; }
  slicing = true;
  status('slicing…', true);
  try {
    preview = await api('POST', '/api/slice');
    gcodeLines = null;
    markSmall();
    renderPreview();
    renderOutput();
    status(`${preview.lines} lines · ${preview.ms} ms`);
  } catch (e) {
    status('slice failed');
  } finally {
    slicing = false;
    if (again) { again = false; runSlice(); }
  }
}
function status(text, busy = false) {
  const s = $('#slice-status');
  s.textContent = text;
  s.classList.toggle('busy', busy);
}

// --- canvas: view box, pan, zoom -------------------------------------------
const svg = $('#canvas');
const world = $('#world');

// A poster (job.poster, plot/poster.py): on the Plot tab the drawings are on a grid of sheets of the
// bed's paper (S.poster: the server's layout), not on the bed; the Scan tab is the bed as ever
const posterOn = () => !!(S && S.poster && !document.body.classList.contains('tab-scan'));
// Locked: the drawing's own lock, or the poster's (every drawing on it). The server refuses moves too
const isLocked = (o) => !!(o && (o.locked || (S.job.poster && S.job.poster.locked)));
function lockedSay(o) {
  flash(o.locked ? `${o.id} is locked: unlock it (🔒) to move or scale it` : 'The poster is locked: unlock it (Paper) to move its drawings');
}
function posterRect() {
  const P = S.poster, [gx, gy] = P.origin;
  return [gx, gy, gx + P.cols * (P.sheet[0] - P.overlap) + P.overlap, gy + P.rows * (P.sheet[1] - P.overlap) + P.overlap];
}
const paperRect = () => (posterOn() ? posterRect() : S.machine.draw_area);
function extent() {
  if (posterOn()) {
    const [x0, y0, x1, y1] = posterRect(), c = S.poster.content || [x0, y0, x1, y1];
    return [Math.min(x0, c[0]) - 10, Math.min(y0, c[1]) - 10, Math.max(x1, c[2]) + 10, Math.max(y1, c[3]) + 10];
  }
  const m = S.machine;
  const [tx0, ty0, tx1, ty1] = m.travel_area;
  return [Math.min(0, tx0), Math.min(0, ty0), Math.max(m.bed[0], tx1), Math.max(m.bed[1], ty1)];
}
// The canvas fills the page; panels float over it. Fitting puts what is fitted in the
// space between them: --dock-l, --dock-r, --top (panels.js), the rulers, the scrubber.
function freeArea() {
  const r = svg.getBoundingClientRect(), cs = getComputedStyle(document.documentElement);
  const v = (k, d) => parseFloat(cs.getPropertyValue(k)) || d;
  const ruler = parseFloat(getComputedStyle($('#stage')).getPropertyValue('--ruler')) || 20;
  return { r, l: v('--dock-l', 0) + ruler + 14, rt: v('--dock-r', 0) + 14, t: v('--top', 0) + ruler + 14, b: v('--status', 0) + 64 };
}
function fitTo(x0, y0, x1, y1) {
  const { r, l, rt, t, b } = freeArea();
  const fw = Math.max(r.width - l - rt, 80), fh = Math.max(r.height - t - b, 80);
  const [u0, v0, u1, v1] = rotated() ? [y0, x0, y1, x1] : [x0, -y1, x1, -y0];      // as the view has them
  const k = Math.max((u1 - u0) / fw, (v1 - v0) / fh);              // mm a pixel
  vb = { x: u0 - (l + (fw - (u1 - u0) / k) / 2) * k, y: v0 - (t + (fh - (v1 - v0) / k) / 2) * k, w: r.width * k, h: r.height * k };
  applyVb();
}
function fit() {
  const [x0, y0, x1, y1] = extent();
  fitTo(x0 - 4, y0 - 4, x1 + 4, y1 + 4);
}
function applyVb() {
  svg.setAttribute('viewBox', `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
  requestAnimationFrame(() => { drawRulers(); drawHandles(); if (typeof drawHead === 'function') drawHead(); });
}
function userPt(e) {
  const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
  return p.matrixTransform(svg.getScreenCTM().inverse());
}
function worldPt(e) {
  const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
  return p.matrixTransform(world.getScreenCTM().inverse());
}
function zoom(k, at) {
  const c = at || { x: vb.x + vb.w / 2, y: vb.y + vb.h / 2 };
  vb = { x: c.x - (c.x - vb.x) * k, y: c.y - (c.y - vb.y) * k, w: vb.w * k, h: vb.h * k };
  applyVb();
}
// A mouse wheel zooms. A trackpad: two fingers pan, a pinch zooms (the browser sends
// it as a wheel with ctrlKey; Safari as gesture events). They differ in their deltas:
// a wheel steps in lines, or in whole notches of 50 px or more, and never sideways.
let trackpadUntil = 0;              // a swipe's momentum goes on in big steps: still the trackpad
function isWheel(e) {
  if (Date.now() < trackpadUntil) return false;
  const notch = e.deltaMode !== 0 || (e.deltaX === 0 && Math.abs(e.deltaY) >= 50 && Number.isInteger(e.deltaY));
  if (!notch) trackpadUntil = Date.now() + 400;
  return notch;
}
function panBy(dx, dy) {
  const r = svg.getBoundingClientRect(), k = Math.max(vb.w / r.width, vb.h / r.height);
  vb = { ...vb, x: vb.x + dx * k, y: vb.y + dy * k };
  applyVb();
}
svg.addEventListener('wheel', (e) => {
  e.preventDefault();
  if (e.ctrlKey) return zoom(Math.exp(e.deltaY * 0.01), userPt(e));                 // a pinch (or Ctrl+wheel)
  if (isWheel(e)) return zoom(Math.exp(e.deltaY * 0.0015), userPt(e));
  const px = e.deltaMode === 1 ? 16 : 1;
  panBy(e.deltaX * px, e.deltaY * px);
}, { passive: false });
let gestureScale = 1;               // Safari: a pinch comes as gesture events
svg.addEventListener('gesturestart', (e) => { e.preventDefault(); gestureScale = 1; });
svg.addEventListener('gesturechange', (e) => {
  e.preventDefault();
  zoom(gestureScale / e.scale, userPt(e));
  gestureScale = e.scale;
});
svg.addEventListener('contextmenu', (e) => e.preventDefault());       // the right button pans

// Two fingers on a touch screen: pinch to zoom, move to pan (before anything else
// takes the pointer: a second finger ends what the first one started)
const touches = new Map();
let pinch = null;
const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
svg.addEventListener('pointerdown', (e) => {
  if (e.pointerType !== 'touch') return;
  touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (touches.size !== 2) return;
  const [a, b] = [...touches.values()];
  pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, m: mid(a, b), vb: { ...vb } };
  drag = null;
  if (typeof sdrag !== 'undefined') sdrag = null;
  svg.classList.remove('panning');
  e.stopImmediatePropagation();
}, true);
svg.addEventListener('pointermove', (e) => {
  if (!touches.has(e.pointerId)) return;
  touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (!pinch || touches.size !== 2) return;
  e.stopImmediatePropagation();
  const [a, b] = [...touches.values()], m = mid(a, b), r = svg.getBoundingClientRect();
  const s0 = pinch.vb.w / r.width, s1 = s0 * pinch.d / (Math.hypot(a.x - b.x, a.y - b.y) || 1);
  const ux = pinch.vb.x + (pinch.m.x - r.left) * s0, uy = pinch.vb.y + (pinch.m.y - r.top) * s0;    // under the fingers at the start
  vb = { x: ux - (m.x - r.left) * s1, y: uy - (m.y - r.top) * s1, w: r.width * s1, h: r.height * s1 };
  applyVb();
}, true);
for (const type of ['pointerup', 'pointercancel']) {
  svg.addEventListener(type, (e) => {
    touches.delete(e.pointerId);
    if (touches.size < 2 && pinch) { pinch = null; e.stopImmediatePropagation(); }
  }, true);
}

let spaceDown = false;
let mode = 'select';    // select | pan | paint | mask | shapes
let maskSel = null;     // {id, i}: a masked region picked with the mask tool
let drag = null;        // {kind: 'pan'|'move'|'scale'|'rotate', ...}

const rad = (d) => d * Math.PI / 180;
function rot(p, deg) {
  const c = Math.cos(rad(deg)), s = Math.sin(rad(deg));
  return { x: c * p.x - s * p.y, y: s * p.x + c * p.y };
}
function toWorld(pl, p) { const r = rot(p, pl.rotate); return { x: pl.x + r.x, y: pl.y + r.y }; }
function toLocal(pl, w) { return rot({ x: w.x - pl.x, y: w.y - pl.y }, -pl.rotate); }
const mmPerPx = () => { const m = world.getScreenCTM(); return 1 / Math.hypot(m.a, m.b); };

function setMode(m) {
  mode = m;
  if (m !== 'paint') paintTo = null;
  else if (!paintTo) paintTo = (Object.values(S.tools).find((t) => t.draws !== false) || {}).id;
  if (m !== 'mask') maskSel = null;
  $$('#rail [data-mode]').forEach((b) => b.classList.toggle('on', b.dataset.mode === m));
  svg.classList.toggle('pan-mode', m === 'pan');
  svg.classList.toggle('mask-mode', m === 'mask');
  svg.classList.toggle('shapes-mode', m === 'shapes');
  renderObjects();
  renderPalette();
  drawHandles();
}

// The shape under the pointer, or the nearest within PICK px: a stroke is drawn as
// wide as its SVG has it, often under a pixel, and only what is painted takes a click.
// So when nothing is right under it, every shape is asked again with an invisible
// stroke 2 PICK px wide (.picking, never painted: it is gone before the next frame).
// Never through a panel lying over the canvas.
const PICK = 6;
function pickShape(e) {
  const layer = $('#design-layer');
  const at = () => {
    const stack = document.elementsFromPoint(e.clientX, e.clientY);
    if (!stack.length || !svg.contains(stack[0])) return null;
    return stack.find((el) => el.matches('#design-layer path.shape, #design-layer path.cutline')) || null;
  };
  let el = at();
  if (!el) {
    layer.style.setProperty('--pickw', `${2 * PICK}px`);
    layer.classList.add('picking');
    el = at();
    layer.classList.remove('picking');
  }
  return el;
}
let hot = null, hoverAt = null;
function setHot(el) {
  if (hot === el) return;
  if (hot) hot.classList.remove('hot');
  hot = el;
  if (hot) hot.classList.add('hot');
}

svg.addEventListener('pointerdown', (e) => {
  if (mode === 'mask' && e.button === 0 && !spaceDown) {
    const m = e.target.closest('.objmask');
    if (m) {
      maskSel = { id: m.closest('g.obj').dataset.id, i: +m.dataset.m };
      sel = maskSel.id; store.set('sel', sel); render();
      return;
    }
    const g = e.target.closest('g.obj');
    const id = sel || (g && g.dataset.id);
    if (!id) return flash('Select a drawing first, then drag over the part of it not to draw');
    maskSel = null;
    drag = { kind: 'mask', id, start: worldPt(e), at: worldPt(e) };
    try { svg.setPointerCapture(e.pointerId); } catch { /* not a real pointer */ }
    return;
  }
  if (pageIs('cut') && mode === 'select' && e.button === 0 && !spaceDown) {       // a line cut, or uncut
    const shape = pickShape(e);
    if (shape) return cutToggle(shape.closest('g.obj').dataset.id, +shape.dataset.i);
  }
  if (mode === 'shapes' && e.button === 0 && !spaceDown) {
    const shape = pickShape(e);
    if (shape) return pickShapes(shape.closest('g.obj').dataset.id, +shape.dataset.i, e);
    drag = { kind: 'box', start: worldPt(e), at: worldPt(e), add: e.shiftKey };     // a box over the drawing's shapes
    try { svg.setPointerCapture(e.pointerId); } catch { /* not a real pointer */ }
    return;
  }
  const handle = e.target.closest('[data-handle]');
  const picking = mode === 'paint' && paintTo && e.button === 0 && !spaceDown;
  const shape = picking ? pickShape(e) : e.target.closest('path.shape');
  const g = shape ? shape.closest('g.obj') : e.target.closest('g.obj');
  if (picking) {
    if (shape) paintShape(g.dataset.id, +shape.dataset.i, e.shiftKey ? 'colour' : paintScope);
    else flash('No shape here: click on a line or inside a filled shape');
    if (shape || g) return;
  }
  const capture = () => { try { svg.setPointerCapture(e.pointerId); } catch { /* not a real pointer */ } };
  if (e.button === 1 || e.button === 2 || spaceDown || mode === 'pan' || (e.button === 0 && !g && !handle)) {
    // Empty canvas: pan; a click without moving deselects
    drag = { kind: 'pan', cx: e.clientX, cy: e.clientY, vb: { ...vb }, click: e.button === 0 && !g && !handle && mode === 'select' };
    svg.classList.add('panning');
    capture();
    return;
  }
  if (e.button !== 0) return;
  if (handle && sel && isLocked(obj(sel))) { lockedSay(obj(sel)); return; }
  if (handle && sel) {
    const o = obj(sel), [w, h] = info(sel).size;
    const kind = handle.dataset.handle;
    if (kind === 'rotate') {
      const c = { x: w / 2, y: h / 2 };
      const wc = toWorld(o.placement, c);
      const p = worldPt(e);
      drag = { kind: 'rotate', id: sel, p: { ...o.placement }, c, wc, a0: Math.atan2(p.y - wc.y, p.x - wc.x) };
    } else {
      const k = +kind;      // corner 0..3: (0,0) (w,0) (w,h) (0,h)
      const corners = [{ x: 0, y: 0 }, { x: w, y: 0 }, { x: w, y: h }, { x: 0, y: h }];
      drag = { kind: 'scale', id: sel, p: { ...o.placement }, corner: corners[k], anchor: corners[(k + 2) % 4],
               centre: { x: w / 2, y: h / 2 }, size: [w, h], scale: o.scale, k: 1 };
    }
    capture();
    return;
  }
  if (!g) return;
  const id = g.dataset.id;
  if (e.shiftKey && mode === 'select') {        // picked with the others: to move or group them together
    if (!multi.size && sel && sel !== id) multi.add(sel);
    multi.has(id) ? multi.delete(id) : multi.add(id);
    sel = id; store.set('sel', sel); render();
    return;
  }
  if (!multi.has(id)) multi.clear();
  if (sel !== id) { sel = id; store.set('sel', sel); render(); }
  drag = { kind: 'move', id, start: worldPt(e), ps: Object.fromEntries(movers(id).map((m) => [m.id, { ...m.placement }])), moved: false,
           locked: movers(id).find(isLocked) || null };
  capture();
});

// The drawings that move with this one: its group's, or those picked with it (Shift-click)
function movers(id) {
  const o = obj(id);
  if (!o) return [];
  if (o.group) return S.job.objects.filter((x) => x.group === o.group);
  return multi.has(id) ? S.job.objects.filter((x) => multi.has(x.id)) : [o];
}

// The shapes tool: a click picks a shape (its whole group, Alt: the shape alone), Shift adds
// or takes away; a box picks what it touches
function pickShapes(id, i, e) {
  const o = obj(id);
  if (shapeSel.id !== id) shapeSel = { id, idx: new Set() };
  const st = !e.altKey && setOf(o, i);
  const these = st ? st.shapes : [i];
  if (e.shiftKey) {
    const all = these.every((k) => shapeSel.idx.has(k));
    these.forEach((k) => (all ? shapeSel.idx.delete(k) : shapeSel.idx.add(k)));
  } else shapeSel.idx = new Set(these);
  if (sel !== id) { sel = id; store.set('sel', sel); }
  render();
  if (shapeSel.idx.has(i)) revealPicked(id, i);
}
// A shape picked: its settings in view. A picture's (an <image>, a gradient fill) are in
// Images, a text's in Texts (Each text), the rest under Picked shapes
function revealPicked(id, i) {
  const I = info(id);
  let el = null, open = [];
  if ((I.images || []).some((im) => im.index === i)) {
    imageSel[id] = String(i);
    open = ['images'];
  } else if ((I.texts || []).some((t) => t.index === i)) open = ['texts', 'texts-each'];
  if (open.length) store.set('otab', open[0]);
  for (const k of open.slice(1)) store.set('sect:' + k, true);
  if (open.length) renderObjectPanel();
  if (typeof unfoldPanel === 'function') unfoldPanel('drawing');
  const P = $('#object-panel');
  if (open[0] === 'images') el = $('[data-opane="images"]', P);
  else if (open[0] === 'texts') el = $(`.text-run[data-i="${i}"]`, P);
  else el = $('.picked-head', P);
  if (!el) return;
  el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  el.classList.remove('flash-in');
  void el.offsetWidth;          // again from the start
  el.classList.add('flash-in');
}
function boxShapes(a, b, add) {
  const o = sel && obj(sel), g = o && $(`#design-layer g.obj[data-id="${CSS.escape(o.id)}"]`);
  if (!g || hiddenObjs.has(o.id)) return flash('Select a drawing first, then drag over its shapes');
  const c = [[a.x, a.y], [b.x, a.y], [b.x, b.y], [a.x, b.y]].map(([x, y]) => toLocal(o.placement, { x, y }));
  const x0 = Math.min(...c.map((p) => p.x)), x1 = Math.max(...c.map((p) => p.x));
  const y0 = Math.min(...c.map((p) => p.y)), y1 = Math.max(...c.map((p) => p.y));
  if (shapeSel.id !== o.id || !add) shapeSel = { id: o.id, idx: new Set() };
  for (const p of $$('path.shape', g)) {
    const bb = p.getBBox();
    if (bb.x <= x1 && bb.x + bb.width >= x0 && bb.y <= y1 && bb.y + bb.height >= y0) shapeSel.idx.add(+p.dataset.i);
  }
  render();
}

svg.addEventListener('pointermove', (e) => {
  const w = worldPt(e);
  cursor = w;
  drawRulers();
  if (!drag && ((mode === 'paint' && paintTo) || (pageIs('cut') && mode === 'select'))) {
    if (!hoverAt) requestAnimationFrame(() => { setHot(pickShape(hoverAt)); hoverAt = null; });
    hoverAt = { clientX: e.clientX, clientY: e.clientY };
  } else setHot(null);
  if (!drag) return;
  if (drag.kind === 'pan') {
    const r = svg.getBoundingClientRect();
    const s = Math.max(drag.vb.w / r.width, drag.vb.h / r.height);
    if (Math.abs(e.clientX - drag.cx) + Math.abs(e.clientY - drag.cy) > 3) drag.click = false;
    vb = { ...drag.vb, x: drag.vb.x - (e.clientX - drag.cx) * s, y: drag.vb.y - (e.clientY - drag.cy) * s };
    applyVb();
    return;
  }
  if (drag.kind === 'box') {
    drag.at = w;
    const L = $('#overlay-layer'), [a, b] = [drag.start, w];
    L.innerHTML = '';
    svgEl('rect', { class: 'box-draft', x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y) }, L);
    return;
  }
  if (drag.kind === 'mask') {
    drag.at = w;
    const L = $('#overlay-layer');
    L.innerHTML = '';
    const [a, b] = [drag.start, w];
    svgEl('rect', { class: 'mask-draft', x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y) }, L);
    hint(`${num(Math.abs(a.x - b.x), 1)} × ${num(Math.abs(a.y - b.y), 1)} mm not drawn`);
    return;
  }
  const o = obj(drag.id);
  drag.moved = true;
  $('#paths-layer').classList.add('stale');
  if (drag.kind === 'move' && drag.locked) {      // picked, not moved: it is locked
    if (!drag.said && Math.hypot(w.x - drag.start.x, w.y - drag.start.y) > 4 * mmPerPx()) { drag.said = true; lockedSay(drag.locked); }
    return;
  }
  if (drag.kind === 'move') {
    for (const [mid, p] of Object.entries(drag.ps)) {
      const m = obj(mid);
      m.placement = { ...p, x: +(p.x + w.x - drag.start.x).toFixed(2), y: +(p.y + w.y - drag.start.y).toFixed(2) };
      placeObject(m);
    }
    const n = Object.keys(drag.ps).length;
    hint(`x ${num(o.placement.x, 1)}  y ${num(o.placement.y, 1)}${n > 1 ? ` · ${n} drawings` : ''}`);
  } else if (drag.kind === 'rotate') {
    let a = drag.p.rotate + (Math.atan2(w.y - drag.wc.y, w.x - drag.wc.x) - drag.a0) * 180 / Math.PI;
    a = ((e.shiftKey ? Math.round(a / 15) * 15 : Math.round(a * 10) / 10) % 360 + 360) % 360;
    const r = rot(drag.c, a);
    o.placement = { x: +(drag.wc.x - r.x).toFixed(3), y: +(drag.wc.y - r.y).toFixed(3), rotate: a };
    placeObject(o);
    hint(`${num(a, 1)}°`);
  } else if (drag.kind === 'scale') {
    const anchor = e.altKey ? drag.centre : drag.anchor;
    const L = toLocal(drag.p, w);
    const dx = drag.corner.x - anchor.x, dy = drag.corner.y - anchor.y;
    const k = Math.max(0.02, ((L.x - anchor.x) * dx + (L.y - anchor.y) * dy) / (dx * dx + dy * dy));
    const wa = toWorld(drag.p, anchor);
    const r = rot({ x: anchor.x * k, y: anchor.y * k }, drag.p.rotate);
    o.placement = { ...drag.p, x: +(wa.x - r.x).toFixed(3), y: +(wa.y - r.y).toFixed(3) };
    drag.k = k;
    placeObject(o, k);
    hint(`${num(drag.size[0] * k, 1)} × ${num(drag.size[1] * k, 1)} mm · ${num(drag.scale * k * 100, 1)} %`);
  }
  drawHandles();
  const fx = $('#f-x'), fy = $('#f-y'), fr = $('#f-r');
  if (fx) { fx.value = num(o.placement.x); fy.value = num(o.placement.y); fr.value = num(o.placement.rotate); }
});

svg.addEventListener('pointerup', async () => {
  const d = drag; drag = null;
  svg.classList.remove('panning');
  hint('');
  if (!d) return;
  if (d.kind === 'pan') {
    if (d.click && sel) { sel = null; store.set('sel', sel); render(); }
    return;
  }
  if (d.kind === 'box') {
    $('#overlay-layer').innerHTML = '';
    const [a, b] = [d.start, d.at];
    if (Math.abs(a.x - b.x) + Math.abs(a.y - b.y) < 3 * mmPerPx()) {      // a click on nothing: none picked
      if (!d.add && shapeSel.idx.size) { shapeSel = { id: null, idx: new Set() }; render(); }
      return;
    }
    return boxShapes(a, b, d.add);
  }
  if (d.kind === 'mask') {
    $('#overlay-layer').innerHTML = '';
    const o = obj(d.id), [a, b] = [d.start, d.at];
    if (!o || Math.abs(a.x - b.x) < 0.3 || Math.abs(a.y - b.y) < 0.3) return;
    // the rectangle's corners, in the drawing's own mm (scale 1), as the slicer has its shapes
    const poly = [[a.x, a.y], [b.x, a.y], [b.x, b.y], [a.x, b.y]].map(([x, y]) => {
      const l = toLocal(o.placement, { x, y });
      return [+(l.x / o.scale).toFixed(3), +(l.y / o.scale).toFixed(3)];
    });
    maskSel = { id: o.id, i: (o.masks || []).length };
    return patchObj(o.id, { masks: [...(o.masks || []), poly] });
  }
  if (!d.moved) return;
  if (d.kind === 'move' && Object.keys(d.ps).length > 1) {
    return setState(await api('PATCH', '/api/objects', Object.fromEntries(Object.keys(d.ps).map((k) => [k, { placement: obj(k).placement }]))));
  }
  const o = obj(d.id);
  const body = { placement: o.placement };
  if (d.kind === 'scale') body.scale = +(d.scale * d.k).toFixed(5);
  setState(await api('PATCH', `/api/objects/${d.id}`, body));
});

let flashUntil = 0;
function flash(text, ms = 2500) {
  flashUntil = Date.now() + ms;
  $('#hint').textContent = text;
  setTimeout(() => { if (Date.now() >= flashUntil) hint(''); }, ms);
}
function hint(text) {
  if (!text && Date.now() < flashUntil) return;     // a flash() stays its while
  $('#hint').textContent = text || (mode === 'paint' && paintTo
    ? `Painting ${paintTo} · ${paintTarget} · ${paintScope} (shift: whole colour) · Esc to stop`
    : mode === 'mask' ? 'Mask: drag where the drawing isn\'t drawn · Del removes a picked one'
    : mode === 'shapes' ? 'Shapes: click one (its whole group; Alt: the shape alone), Shift adds, drag a box · Ctrl+G groups them · Esc' : '');
}

// The selected object's frame: corners scale (alt: about the middle), the knob turns (shift: 15°)
function drawHandles() {
  const L = $('#overlay-layer');
  L.innerHTML = '';
  const o = sel && obj(sel);
  if (!o || !info(o.id) || mode === 'paint' || mode === 'mask' || hiddenObjs.has(o.id)) return;
  if (isLocked(o)) {                            // its frame only, and a padlock: nothing to drag
    const [w, h] = info(o.id).size, pl = o.placement;
    const pts = [{ x: 0, y: 0 }, { x: w, y: 0 }, { x: w, y: h }, { x: 0, y: h }].map((p) => toWorld(pl, p));
    svgEl('polygon', { class: 'frame locked', points: pts.map((p) => `${p.x},${p.y}`).join(' ') }, L);
    const px = mmPerPx(), c = pts[3];
    const t = svgEl('text', { class: 'lock-badge', x: 0, y: -4 * px, transform: uprightAt(c.x, c.y), 'font-size': 14 * px }, L);
    t.textContent = '🔒';
    return;
  }
  const [w0, h0] = info(o.id).size;
  const k = drag && drag.kind === 'scale' && drag.id === o.id ? drag.k : 1;
  const w = w0 * k, h = h0 * k, pl = o.placement;
  const px = mmPerPx();
  const pts = [{ x: 0, y: 0 }, { x: w, y: 0 }, { x: w, y: h }, { x: 0, y: h }].map((p) => toWorld(pl, p));
  svgEl('polygon', { class: 'frame', points: pts.map((p) => `${p.x},${p.y}`).join(' ') }, L);
  const top = toWorld(pl, { x: w / 2, y: h }), knob = toWorld(pl, { x: w / 2, y: h + 18 * px });
  svgEl('line', { class: 'frame', x1: top.x, y1: top.y, x2: knob.x, y2: knob.y }, L);
  svgEl('circle', { class: 'handle rotate', 'data-handle': 'rotate', cx: knob.x, cy: knob.y, r: 5 * px }, L);
  const hs = 8 * px;
  pts.forEach((p, i) => {
    svgEl('rect', { class: 'handle', 'data-handle': i, x: p.x - hs / 2, y: p.y - hs / 2, width: hs, height: hs,
                    transform: `rotate(${pl.rotate} ${p.x} ${p.y})` }, L);
  });
}

// --- rulers --------------------------------------------------------------------
let cursor = null;
function drawRulers() {
  const ctm = world.getScreenCTM();
  if (!ctm || !S) return;
  const dpr = window.devicePixelRatio || 1;
  const style = getComputedStyle(document.documentElement);
  const ink = style.getPropertyValue('--muted').trim(), accent = style.getPropertyValue('--accent').trim();
  const pxmm = Math.hypot(ctm.a, ctm.b);
  // a label's room: wider for longer numbers (a poster runs to thousands of mm)
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find((s) => s * pxmm >= Math.max(45, 7 * String(Math.round(s * 20)).length + 14)) || 1000;
  const minor = step / (step % 5 === 0 && step >= 5 ? 5 : 2);
  let ext = null;
  const o = sel && obj(sel);
  if (o && info(o.id)) {
    const [w, h] = info(o.id).size;
    const k = drag && drag.kind === 'scale' ? drag.k : 1;
    const c = [{ x: 0, y: 0 }, { x: w * k, y: 0 }, { x: w * k, y: h * k }, { x: 0, y: h * k }].map((p) => toWorld(o.placement, p));
    ext = [Math.min(...c.map((p) => p.x)), Math.min(...c.map((p) => p.y)), Math.max(...c.map((p) => p.x)), Math.max(...c.map((p) => p.y))];
  }
  for (const axis of ['x', 'y']) {
    const cv = $(axis === 'x' ? '#ruler-x' : '#ruler-y');
    const box = cv.getBoundingClientRect();          // the rulers sit between the panels
    const W = cv.clientWidth, H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext('2d');
    g.scale(dpr, dpr);
    g.clearRect(0, 0, W, H);
    g.font = '10px ui-monospace, monospace';
    g.fillStyle = ink; g.strokeStyle = ink; g.lineWidth = 1;
    // screen px of a world coordinate, relative to the ruler
    // (turned: the top ruler is the machine's Y, the left one its X)
    const wi = (axis === 'x') !== rotated() ? 0 : 1;        // which machine axis this ruler shows
    const kk = axis === 'x' ? ctm.a || ctm.c : ctm.d || ctm.b, off = axis === 'x' ? ctm.e - box.left : ctm.f - box.top;
    const at = (v) => kk * v + off;
    const len = axis === 'x' ? W : H;
    const lo = -off / kk, hi = (len - off) / kk;
    if (ext) {
      g.fillStyle = accent; g.globalAlpha = 0.18;
      const a = Math.min(at(ext[wi]), at(ext[wi + 2])), b = Math.max(at(ext[wi]), at(ext[wi + 2]));
      axis === 'x' ? g.fillRect(a, 0, b - a, H) : g.fillRect(0, a, W, b - a);
      g.globalAlpha = 1; g.fillStyle = ink;
    }
    if (posterOn()) {                         // the sheets along it: every other one tinted, where they are cut
      const P = S.poster, i0 = wi, size = P.sheet[i0], pitch = size - P.overlap, n = wi === 0 ? P.cols : P.rows;
      g.save(); g.fillStyle = accent; g.strokeStyle = accent;
      for (let i = 0; i < n; i++) {
        const a0 = P.origin[i0] + i * pitch, [a, b] = [at(a0), at(a0 + size)];
        g.globalAlpha = i % 2 ? 0.05 : 0.11;
        axis === 'x' ? g.fillRect(a, 0, b - a, H) : g.fillRect(0, Math.min(a, b), W, Math.abs(b - a));
        if (i) {
          const c = Math.round(at(P.origin[i0] + i * pitch + P.overlap / 2)) + 0.5;
          g.globalAlpha = 0.8; g.beginPath();
          axis === 'x' ? (g.moveTo(c, 0), g.lineTo(c, H)) : (g.moveTo(0, c), g.lineTo(W, c));
          g.stroke();
        }
      }
      g.restore();
    }
    for (let v = Math.floor(Math.min(lo, hi) / minor) * minor; v <= Math.max(lo, hi); v += minor) {
      const p = Math.round(at(v)) + 0.5;
      const major = Math.abs(v / step - Math.round(v / step)) < 1e-6;
      const t = major ? 9 : 4;
      g.beginPath();
      if (axis === 'x') { g.moveTo(p, H); g.lineTo(p, H - t); } else { g.moveTo(W, p); g.lineTo(W - t, p); }
      g.stroke();
      if (major) {
        if (axis === 'x') g.fillText(String(Math.round(v)), p + 2, 10);
        else { g.save(); g.translate(10, p - 2); g.rotate(-Math.PI / 2); g.fillText(String(Math.round(v)), 0, 0); g.restore(); }
      }
    }
    if (cursor) {
      const p = at(wi === 0 ? cursor.x : cursor.y);
      g.strokeStyle = accent; g.beginPath();
      if (axis === 'x') { g.moveTo(p, 0); g.lineTo(p, H); } else { g.moveTo(0, p); g.lineTo(W, p); }
      g.stroke();
    }
  }
  $('#cursor').textContent = cursor ? `X ${num(cursor.x, 1)}  Y ${num(cursor.y, 1)}` : '';
}
svg.addEventListener('pointerleave', () => { cursor = null; drawRulers(); });
window.addEventListener('resize', () => { drawRulers(); drawHandles(); });

async function undo(redo = false) {
  const r = await api('POST', redo ? '/api/redo' : '/api/undo');
  if (!r.changed) toast(redo ? 'Nothing to redo' : 'Nothing to undo');
  setState(r.state);
}

// --- canvas: bed, objects, paths -------------------------------------------
function svgEl(tag, attrs = {}, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}
const rect = (r, cls, parent) => svgEl('rect', { x: r[0], y: r[1], width: r[2] - r[0], height: r[3] - r[1], class: cls }, parent);

let bedSig = null;
// The wipe area's slots used so far (Klipper's, for this bed), -1: not known
function wipeUsed() {
  const w = printer && printer.wipe;
  return w && w.bed === S.machine.bed_id ? w.next : -1;
}
function renderBed() {
  const m = S.machine;
  const sig = JSON.stringify([m.bed, m.bed_art, m.draw_area, m.zones, $('#show-art').checked, S.wipe, wipeUsed(),
    posterOn() && S.poster]);
  if (sig === bedSig) return;
  bedSig = sig;
  const L = $('#bed-layer');
  L.innerHTML = '';
  L.classList.remove('poster');
  if (posterOn()) return renderPosterBed(L);
  rect([0, 0, m.bed[0], m.bed[1]], 'bed-rect', L);
  if (m.bed_art && $('#show-art').checked) {
    svgEl('image', { href: '/api/bed-art', x: 0, y: -m.bed[1], width: m.bed[0], height: m.bed[1],
      transform: 'scale(1,-1)', preserveAspectRatio: 'none', opacity: 0.45 }, L);
  }
  for (const z of m.zones) {
    const r = rect(z.rect, 'zone ' + (z.z === null ? 'keep' : 'top'), L);
    svgEl('title', {}, r).textContent = z.name + (z.z === null ? ' (keep out)' : ` (top z ${z.z})`);
  }
  rect(m.draw_area, 'draw-area', L);
  const w = S.wipe;
  if (w) {                                  // where pens are primed (and the test marks of pens probed mid-plot)
    const [x0, y0, x1, y1] = w.rect, used = wipeUsed(), g = svgEl('g', { class: 'wipe' + (w.enabled ? '' : ' off') }, L);
    const sw = (x1 - x0) / w.nx, sh = (y1 - y0) / w.ny;
    for (let j = 0; j < w.ny; j++) for (let i = 0; i < w.nx; i++) {
      const k = j * w.nx + i;
      svgEl('rect', { x: x0 + i * sw, y: y0 + j * sh, width: sw, height: sh, class: k < used ? 'used' : 'free' }, g);
    }
    svgEl('title', {}, g).textContent = `Wipe area: pens are primed here${w.enabled ? '' : ' (switched off in beds.py: not measured yet)'}`
      + (used >= 0 ? `, ${used} of ${w.nx * w.ny} slots used` : '');
  }
}

// The poster's sheets instead of the bed: each its paper, numbered in the order they plot; the strips
// two sheets share (overlap) shaded, the lines they are cut along to be joined dashed
function renderPosterBed(L) {
  const P = S.poster, ov = P.overlap;
  L.classList.add('poster');
  for (const sh of P.sheets) {
    const [x0, y0, x1, y1] = sh.rect, g = svgEl('g', { class: 'sheet', 'data-sheet': sh.n }, L);
    rect(sh.rect, 'sheet-paper', g);
    if (sh.col > 0) rect([x0, y0, x0 + ov, y1], 'sheet-overlap', g);
    if (sh.row > 0) rect([x0, y0, x1, y0 + ov], 'sheet-overlap', g);
    const k = Math.min(x1 - x0, y1 - y0) / 6;
    const t = svgEl('text', { class: 'sheet-n', x: 0, y: 0, transform: uprightAt(x0 + k * 0.35, y1 - k * 1.1), 'font-size': k }, g);
    t.textContent = sh.n;
    svgEl('title', {}, g).textContent = `Sheet ${sh.n} of ${P.sheets.length}: ${num(x1 - x0, 0)} × ${num(y1 - y0, 0)} mm`;
  }
  for (const sh of P.sheets) {
    const [x0, y0, x1, y1] = sh.rect;
    for (const [a, v] of sh.cuts) {
      svgEl('line', a === 'x' ? { class: 'sheet-cut', x1: v, y1: y0, x2: v, y2: y1 } : { class: 'sheet-cut', x1: x0, y1: v, x2: x1, y2: v }, L);
    }
  }
}

// The set (shapes grouped by hand) a shape is in: the later one, when in two
function setOf(o, i) {
  let st = null;
  for (const x of o.sets || []) if (x.shapes.includes(i)) st = x;
  return st;
}
function layerGroup(o, key) {
  if (o.groups[key]) return o.groups[key];
  const g = info(o.id).groups.find((x) => x.key === key);
  return g ? g.default : { tool: null, mask: false };
}
// As slicer.part_group: the shape's own paint, else its set's, else its colour's layer; a
// fill's margin and border as the set or the shape tweak them. A line draws with its fill's.
function effGroup(o, sh, part) {
  const colour = part === 'stroke' ? sh.stroke : sh.fill;
  if (part === 'stroke' && !colour) return null;
  if (part === 'fill' && !sh.line && !sh.fillable) return null;
  const own = o.shapes[String(sh.i)], st = setOf(o, sh.i);
  let g = [own, st].map((p) => p && p[part]).find(Boolean) || (colour && !sh.bg ? layerGroup(o, `${part} ${colour}`) : null);
  if (g && part === 'fill' && !sh.line) {
    for (const p of [st, own]) for (const k of ['inset', 'border']) if (p && p[k] != null) g = { ...g, [k]: p[k] };
  }
  return g;
}
const target = (g) => (g && g.tool) || (g && g.mix ? 'mix' : g && g.mask ? 'mask' : 'skip');

function paintOf(g) {
  // [colour, opacity] of a group in the Tools view
  if (!g) return ['none', 1];
  if (g.tool && S.tools[g.tool]) return [S.tools[g.tool].color, 1];
  if (g.mask) return ['var(--paper)', 1];
  if (g.mix) return ['#777', 0.55];          // mixed from the pens: its own colour is what they aim at
  return ['#999', 0.18];
}

function geoSig(o) {
  return JSON.stringify([o.svg, o.scale, o.tolerance, o.text, o.texts, S.fonts.map((f) => f.file)]);
}
// The drawing's shapes as the server makes them (cached by what changes them). A fetch under way
// is shared; one that failed is asked again the next time
function ensureGeo(o) {
  const sig = geoSig(o), have = geo[o.id];
  if (have && have.sig === sig) return have.pending;
  const pending = api('GET', `/api/objects/${o.id}/shapes`).then((data) => {
    if (geo[o.id] && geo[o.id].pending === pending) geo[o.id].data = data;
    return data;
  }, (e) => {
    if (geo[o.id] && geo[o.id].pending === pending) delete geo[o.id];
    throw e;
  });
  geo[o.id] = { sig, pending, data: null };
  return pending;
}

function placeObject(o, k = 1) {
  const g = $(`#design-layer g.obj[data-id="${CSS.escape(o.id)}"]`);
  if (g) g.setAttribute('transform', `translate(${o.placement.x} ${o.placement.y}) rotate(${o.placement.rotate})${k !== 1 ? ` scale(${k})` : ''}`);
}

let objRender = Promise.resolve();
function renderObjects() {
  objRender = objRender.then(drawObjects).then(drawSpot).catch((e) => console.error(e));
  return objRender;
}
async function drawObjects() {
  const L = $('#design-layer');
  const objs = S.job.objects;
  const ids = new Set(objs.map((o) => o.id));
  for (const g of $$('g.obj', L)) if (!ids.has(g.dataset.id)) g.remove();
  const had = sel && geo[sel] && geo[sel].data;
  // Until its new shapes come, a drawing shows its old ones at its new scale (a resize shows at once)
  for (const o of objs) {
    const g = $(`g.obj[data-id="${CSS.escape(o.id)}"]`, L);
    if (g && g.dataset.sig !== geoSig(o) && +g.dataset.scale) placeObject(o, o.scale / +g.dataset.scale);
  }
  const got = await Promise.allSettled(objs.map(ensureGeo));      // all at once, not one after the other
  objs.forEach((o, n) => {
    if (got[n].status === 'rejected') return;           // (toasted) the others still drawn
    const data = got[n].value;
    let g = $(`g.obj[data-id="${CSS.escape(o.id)}"]`, L);
    if (!g || g.dataset.sig !== geoSig(o)) {
      if (g) g.remove();
      g = svgEl('g', { class: 'obj', 'data-id': o.id }, L);
      g.dataset.sig = geoSig(o);
      g.dataset.scale = o.scale;
      svgEl('rect', { class: 'hit', x: 0, y: 0, width: data.size[0], height: data.size[1] }, g);
      // The clip-paths and masks its shapes show through; its pictures (an <image>, a gradient
      // fill) under the outline they are picked by
      const cid = (k) => `clip-${o.id}-${k}`;
      const defs = svgEl('defs', {}, g);
      (data.clips || []).forEach((d, k) => svgEl('path', { d }, svgEl('clipPath', { id: cid(k) }, defs)));
      const pics = new Map((data.pictures || []).map((pc) => [pc.i, pc]));
      for (const sh of data.shapes) {
        const pc = sh.pic && pics.get(sh.i);
        if (pc) {       // (clipped by a <g>: on the <image> the clip would be in its own, transformed, space)
          const wrap = svgEl('g', pc.c != null ? { 'clip-path': `url(#${cid(pc.c)})` } : {}, g);
          svgEl('image', { class: 'pic', href: pc.href, width: pc.wh[0], height: pc.wh[1], preserveAspectRatio: 'none',
            transform: `matrix(${pc.m.join(' ')})`, 'data-i': pc.i }, wrap);
        }
        svgEl('path', { class: 'shape' + (sh.pic ? ' pic' : ''), d: sh.d, 'data-i': sh.i, 'fill-rule': sh.rule === 'evenodd' ? 'evenodd' : 'nonzero',
          ...(sh.c != null ? { 'clip-path': `url(#${cid(sh.c)})` } : {}) }, g);
      }
    }
    placeObject(o);
    styleObject(o, g, data);
    drawMasks(o, g);
    g.style.display = hiddenObjs.has(o.id) ? 'none' : '';
    L.appendChild(g);             // the job's order: later on top, as it plots (emit.hidden)
  });
  markSmall();
  drawHandles();
  drawRulers();
  if (sel && geo[sel] && geo[sel].data !== had) renderObjectPanel();      // its layers count shapes
  renderLayers();
  renderCuts();                 // counts shapes too
}

// Shapes too small or dense for their tool's line (the slice says which): outlined in
// the Tools view, so it shows what 'too small' leaves out; merged or cut ones (ink.py) in amber
function markSmall() {
  const small = (preview && preview.small) || {}, dense = (preview && preview.dense) || {};
  for (const g of $$('#design-layer g.obj')) {
    const set = new Set(small[g.dataset.id] || []), merged = new Set(dense[g.dataset.id] || []);
    for (const p of $$('path.shape', g)) {
      p.classList.toggle('small', set.has(+p.dataset.i));
      p.classList.toggle('dense', merged.has(+p.dataset.i));
    }
  }
}

// Its masked regions: nothing of the drawing is drawn in them (object mm, like its shapes)
function drawMasks(o, g) {
  for (const m of $$('.objmask', g)) m.remove();
  (o.masks || []).forEach((m, i) => {
    const d = 'M' + m.map(([x, y]) => `${x * o.scale},${y * o.scale}`).join(' L') + 'Z';
    const p = svgEl('path', { class: 'objmask' + (maskSel && maskSel.id === o.id && maskSel.i === i ? ' on' : ''), d, 'data-m': i }, g);
    svgEl('title', {}, p).textContent = 'Masked: not drawn here (the mask tool, M: click it, then Del)';
  });
}
async function removeMask(id, i) {
  const o = obj(id);
  if (!o) return;
  maskSel = null;
  await patchObj(id, { masks: o.masks.filter((_, k) => k !== i) });
}

function styleObject(o, g, data) {
  const paths = $$('path.shape', g);
  g.classList.toggle('selected', o.id === sel);
  g.classList.toggle('with', o.id !== sel && !!sel && movers(sel).some((m) => m.id === o.id));
  g.classList.toggle('dim', view === 'paths');
  const picked = shapeSel.id === o.id ? shapeSel.idx : null;
  // A picture shows as it is (original), faint where it isn't drawn (tools: its lines show when it is)
  const drawnPic = new Map((data.pictures || []).map((pc) => [pc.i, pc.drawn]));
  for (const im of $$('image.pic', g)) {
    const on = view === 'original' || (view === 'tools' && !drawnPic.get(+im.dataset.i));
    im.style.display = on ? '' : 'none';
    im.setAttribute('opacity', view === 'original' ? 1 : 0.35);
  }
  data.shapes.forEach((sh, n) => {
    const p = paths[n];
    if (sh.pic) {         // only there to be picked: an outline when it is
      const on = !!picked && picked.has(sh.i);
      p.setAttribute('fill', 'transparent');
      p.setAttribute('stroke', on ? 'var(--accent)' : 'none');
      p.setAttribute('stroke-width', 0.3);
      p.setAttribute('stroke-dasharray', on ? '1 .6' : '');
      p.style.display = view === 'paths' ? 'none' : '';
      p.classList.toggle('picked', on);
      return;
    }
    let stroke = 'none', fill = 'none', sw = Math.max(sh.w, 0.1), op = 1, sop = 1, fop = 1;
    if (view === 'paths') {
      // Only a faint outline, if at all (the drawing toggle): the paths are what to look at
      stroke = 'var(--muted)'; sw = 0.12;
    } else if (view === 'original') {
      if (sh.line) { stroke = sh.fill; sw = 0.3; }
      else { stroke = sh.stroke || 'none'; fill = sh.fill || 'none'; }
      if (!sh.so) sop = 0.5;
      if (!sh.fo) fop = 0.5;
    } else {
      if (sh.line) {
        [stroke, op] = paintOf(effGroup(o, sh, 'fill'));
        sw = 0.3;
      } else {
        const fg = effGroup(o, sh, 'fill');
        if (sh.stroke) [stroke, sop] = paintOf(effGroup(o, sh, 'stroke'));
        if (fg) [fill, fop] = paintOf(fg);
        if (fill === 'var(--paper)') { stroke = stroke === 'none' ? 'var(--muted)' : stroke; }
      }
    }
    if (view !== 'paths' && hiddenLayers.size) {           // its parts on a hidden pen's layer: not shown
      const fg = effGroup(o, sh, 'fill'), sg = sh.line ? fg : effGroup(o, sh, 'stroke');
      const off = (g) => !!g && hiddenLayers.has(target(g));
      if (off(sg) || (sh.line && off(fg))) stroke = 'none';
      if (!sh.line && off(fg)) fill = 'none';
    }
    p.style.display = stroke === 'none' && fill === 'none' && view !== 'paths' ? 'none' : '';
    p.setAttribute('stroke', stroke);
    p.setAttribute('stroke-width', sw);
    p.setAttribute('fill', fill);
    p.setAttribute('opacity', op);
    p.setAttribute('stroke-opacity', sop);
    p.setAttribute('fill-opacity', fop);
    p.setAttribute('stroke-linejoin', 'round');
    p.setAttribute('stroke-linecap', 'round');
    p.classList.toggle('picked', !!picked && picked.has(sh.i));
  });
  // Its cuts: the knife's line dashed over whatever inks the shape (the Cut page, a contour)
  for (const c of $$('path.cutline', g)) c.remove();
  if (view !== 'paths') {
    for (const sh of data.shapes) {
      const k = cutOf(o, sh);
      if (!k) continue;
      const t = S.tools[k] || S.tools[k.split('@')[0]];
      svgEl('path', { class: 'cutline', d: sh.d, 'data-i': sh.i, stroke: (t && t.color) || '#ff0000' }, g);
    }
  }
}

let runEls = [];
// --- the paper: one sheet on the bed, or a poster of sheets ----------------------
function renderPaper() {
  const P = S.job.poster, L = S.poster, [x0, y0, x1, y1] = S.machine.draw_area, lock = !!(P && P.locked);
  const seg = (attr, cur, opts) => `<div class="seg" role="group">${opts.map(([v, l, t]) =>
    `<button data-${attr}="${v}" class="${v === cur ? 'on' : ''}" title="${esc(t)}"${lock ? ' disabled' : ''}>${l}</button>`).join('')}</div>`;
  const one = seg('paper', P ? 'poster' : 'one', [['one', 'One sheet', 'The drawings on the bed\'s paper'],
    ['poster', 'Poster', 'Bigger than the paper: cut into sheets of it, plotted one after another (a new sheet on between them)']]);
  if (!P) {
    fill($('#paper'), `${one}<p class="note">The bed's paper: <span class="mono">${num(x1 - x0, 0)} × ${num(y1 - y0, 0)} mm</span>. A poster is bigger: its sheets plot one after another, a new sheet on between them.</p>`);
  } else {
    const n = L ? L.sheets.length : 0, plotted = preview && preview.sheets ? preview.sheets.length : null;
    const small = S.job.objects.filter((o) => o.scale < 1 && !isLocked(o));
    fill($('#paper'), `${one}
      <div class="form">
        <label>Sheets</label>${seg('psheet', P.sheet, [['portrait', 'portrait', 'As the paper sits on the bed'], ['landscape', 'landscape', 'Turned a quarter: the long side across']])}
        <label for="p-ov">Overlap</label><div class="row"><input id="p-ov" type="number" step="1" min="0" value="${num(P.overlap)}"${lock ? ' disabled' : ''}
          title="mm each sheet shares with the next: drawn on both, one is cut along the middle of it to join them"> <span class="note">mm</span></div>
        <label></label><label class="check" title="Short ticks at the paper's edge where neighbouring sheets are cut to be joined"><input type="checkbox" id="p-marks"${P.marks ? ' checked' : ''}${lock ? ' disabled' : ''}> crop marks</label>
        <label>Grid</label><div class="mono">${L ? `${L.cols} × ${L.rows}: ${n} sheet${n > 1 ? 's' : ''}` : '—'}</div>
        <label title="A sheet is the bed's paper (its paper mesh, as far as the plotter reaches): the Machine panel's Paper">Sheet</label>
        <div class="mono">${L ? `${num(L.sheet[0], 0)} × ${num(L.sheet[1], 0)} mm` : '—'} <span class="note">the bed's paper${S.machine.bed_id ? ` (${esc(S.machine.bed_id)})` : ''}</span></div>
        ${plotted !== null && plotted < n ? `<label></label><div class="note">${n - plotted} with nothing on ${n - plotted > 1 ? 'them' : 'it'}: left out</div>` : ''}
      </div>
      ${small.length ? `<p class="note">${small.length > 1 ? `${small.length} drawings are` : `${esc(small[0].id)} is`} scaled to fit one sheet
        <button data-act="full-size" title="Back to 100%: as big as the SVG says, over as many sheets as that takes"${lock ? ' disabled' : ''}>Full size</button></p>` : ''}
      <button id="p-lock" class="lock big${lock ? ' on' : ''}" title="${lock ? 'Unlock: the drawings can move again, the sheets follow them' : 'Lock the sheets and every drawing where they are: nothing moves or scales by accident'}">${lock ? '🔒 Locked: sheets and drawings stay' : '🔓 Lock the layout'}</button>`);
  }
  document.body.classList.toggle('poster', !!S.poster);
  const art = $('#show-art');
  art.disabled = posterOn();
  art.closest('label').title = posterOn() ? 'A poster: its sheets, not the bed' : 'Show the bed\'s artwork under the drawing, as a guide';
}
async function patchPoster(body) { setState(await api('PATCH', '/api/job', { poster: body })); fit(); }
$('#paper').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b || b.disabled) return;
  if (b.dataset.paper === 'poster' && !S.job.poster) return patchPoster({ sheet: 'portrait' });
  if (b.dataset.paper === 'one' && S.job.poster) return patchPoster(null);
  if (b.dataset.act === 'full-size') {
    const ms = S.job.objects.filter((o) => o.scale < 1 && !isLocked(o));
    return api('PATCH', '/api/objects', Object.fromEntries(ms.map((o) => [o.id, { scale: 1 }]))).then((st) => { setState(st); fit(); });
  }
  if (b.dataset.psheet && b.dataset.psheet !== S.job.poster.sheet) return patchPoster({ sheet: b.dataset.psheet });
  if (b.id === 'p-lock') {
    const on = !S.job.poster.locked;
    if (!on && !twice('poster-unlock', b, 'Unlock: the drawings can move again, and the sheets follow them')) return;
    return patchPoster({ locked: on }).then(() => toast(on ? 'Locked: the sheets and drawings stay where they are' : 'Unlocked'));
  }
});
$('#paper').addEventListener('change', (e) => {
  if (e.target.id === 'p-ov') return patchPoster({ overlap: Math.max(0, +e.target.value || 0) });
  if (e.target.id === 'p-marks') return patchPoster({ marks: e.target.checked });
});

function renderPreview() {
  const L = $('#paths-layer');
  L.classList.remove('stale');
  L.innerHTML = '';
  runEls = [];
  const sc = $('#scrubber');
  if (!preview) { sc.max = 0; return; }
  const travel = $('#show-travel').checked;
  const show = view === 'paths';
  L.style.display = show ? '' : 'none';
  const parts = [];
  preview.runs.forEach(([k, t, line, flat], i) => {
    let pts = '';
    for (let j = 0; j < flat.length; j += 2) pts += flat[j] + ',' + flat[j + 1] + ' ';
    if (k === 0) {
      parts.push(`<polyline class="travel" data-r="${i}" points="${pts}"${travel ? '' : ' style="display:none"'}/>`);
    } else {
      const tool = S.tools[preview.tools[t]] || { color: '#222', width: 0.4 };
      parts.push(`<polyline data-r="${i}" points="${pts}" fill="none" stroke="${tool.color}" stroke-width="${tool.width}" stroke-linecap="round" stroke-linejoin="round"/>`);
    }
  });
  L.innerHTML = parts.join('') + '<circle class="head" r="0.9" cx="-100" cy="-100"/>';
  runEls = $$('polyline', L);
  sc.max = preview.lines;
  sc.value = preview.lines;
  scrubTo(preview.lines);
}

function scrubTo(line) {
  if (!preview) return;
  const travel = $('#show-travel').checked;
  let last = -1;
  preview.runs.forEach(([k, t, l], i) => {
    const on = l <= line && (k !== 0 || travel) && !(k !== 0 && hiddenLayers.has(preview.tools[t]));
    runEls[i].style.display = on ? '' : 'none';
    if (l <= line) last = i;
  });
  const head = $('#paths-layer .head');
  if (last >= 0 && line < preview.lines) {
    const f = preview.runs[last][3];
    head.setAttribute('cx', f[f.length - 2]); head.setAttribute('cy', f[f.length - 1]);
  } else if (head) { head.setAttribute('cx', -100); }
  $('#scrub-line').textContent = gcodeLines ? `${line}: ${gcodeLines[line - 1] || ''}` : `line ${line} / ${preview.lines}`;
  if (!$('#gcode-view').hidden) showGcode(line);
}

async function loadGcode() {
  if (!gcodeLines) gcodeLines = (await api('GET', '/api/gcode?inline=1')).split('\n');
}
function showGcode(line) {
  if (!gcodeLines) return;
  const v = $('#gcode-view');
  const a = Math.max(1, line - 12), b = Math.min(gcodeLines.length, line + 12);
  let h = '';
  for (let n = a; n <= b; n++) h += `<div class="${n === line ? 'cur' : ''}"><span class="n">${n}</span>${esc(gcodeLines[n - 1])}</div>`;
  v.innerHTML = h;
  const cur = $('.cur', v);
  if (cur) v.scrollTop = cur.offsetTop - v.clientHeight / 2;
}
$('#scrubber').addEventListener('input', async (e) => {
  stopPlay();
  await loadGcode();
  scrubTo(+e.target.value);
});
$('#gcode-toggle').addEventListener('click', async () => {
  const v = $('#gcode-view');
  v.hidden = !v.hidden;
  if (!v.hidden) { await loadGcode(); showGcode(+$('#scrubber').value); }
});
let playing = null;
function stopPlay() { if (playing) cancelAnimationFrame(playing); playing = null; $('#play').textContent = '▶'; }
$('#play').addEventListener('click', async () => {
  if (playing) return stopPlay();
  if (!preview) return;
  await loadGcode();
  if (view !== 'paths') setView('paths');
  const sc = $('#scrubber');
  let line = +sc.value >= preview.lines ? 0 : +sc.value;
  const step = Math.max(1, preview.lines / 600);
  $('#play').textContent = '❚❚';
  const tick = () => {
    line = Math.min(preview.lines, line + step);
    sc.value = line; scrubTo(Math.round(line));
    playing = line < preview.lines ? requestAnimationFrame(tick) : (stopPlay(), null);
  };
  playing = requestAnimationFrame(tick);
});

// --- panels -------------------------------------------------------------------
function toolOptions(g) {
  const cur = target(g);
  const opts = Object.values(S.tools).filter((t) => t.draws !== false).map((t) => `<option value="${esc(t.id)}"${cur === t.id ? ' selected' : ''}>${esc(t.id)} ${esc(toolName(t))}</option>`);
  // a knife cuts by force as a material wants (materials.toml): T3@copper-tape
  for (const t of Object.values(S.tools).filter((t) => t.kind === 'knife' && !t.id.includes('@')))
    for (const [k, m] of Object.entries(S.materials || {}))
      if (!S.tools[`${t.id}@${k}`]) opts.push(`<option value="${esc(t.id)}@${esc(k)}"${cur === `${t.id}@${k}` ? ' selected' : ''} title="${esc(m.note)}">${esc(t.id)} ✂ ${esc(m.name)}${m.status === 'draft' ? ' (draft)' : ''}</option>`);
  opts.push(`<option value="mix"${cur === 'mix' ? ' selected' : ''}>mix of pens</option>`);
  opts.push(`<option value="mask"${cur === 'mask' ? ' selected' : ''}>mask</option>`);
  opts.push(`<option value="skip"${cur === 'skip' ? ' selected' : ''}>skip</option>`);
  return opts.join('');
}
const STROKES = { auto: 'auto width', centerline: 'centre line', width: 'full width' };
// How a tool draws (its fill, stroke, ..): the job's settings for all, its own tuning; no tool: the job's
const drawOf = (tid) => (tid && S.tools[tid]) || { ...S.draw, ...S.job.draw };
const opt = (v, cur, label) => `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(label ?? v)}</option>`;

// The list has the top drawing first: one over another hides what is under it (where
// it paints opaque, its 'what is on top hides' on), on the canvas and on the paper
const ORDER = [['front', '⤒', 'Bring to front (Shift+])'], ['forward', '↑', 'Bring forward (])'],
  ['backward', '↓', 'Send backward ([)'], ['back', '⤓', 'Send to back (Shift+[)']];
function renderObjectList() {
  const ids = new Set(S.job.objects.map((o) => o.id));
  for (const id of hiddenObjs) if (!ids.has(id)) hiddenObjs.delete(id);
  const hidden = S.job.objects.filter((o) => hiddenObjs.has(o.id)).length;
  const n = S.job.objects.length;
  for (const id of multi) if (!ids.has(id)) multi.delete(id);
  const top = [...S.job.objects].reverse();
  const row = (o) => {
    const k = top.indexOf(o);
    return `<li data-id="${esc(o.id)}" class="${o.id === sel ? 'on' : ''}${multi.has(o.id) ? ' multi' : ''}${o.group ? ' grouped' : ''}${hiddenObjs.has(o.id) ? ' hidden' : ''}">
      <button class="icon eye" data-act="eye" title="${hiddenObjs.has(o.id) ? 'Hidden: show it' : 'Hide it (only from view: it still plots)'}">${hiddenObjs.has(o.id) ? '◌' : '◉'}</button>
      <span class="name">${esc(o.id)}</span>
      <button class="icon lock${o.locked ? ' on' : ''}" data-act="lock" title="${o.locked ? 'Locked where it is: unlock it' : 'Lock it where it is'}">${o.locked ? '🔒' : '🔓'}</button>
      <button class="icon" data-act="dup" title="Duplicate (Ctrl+D)">⧉</button>
      <button class="icon" data-act="del" title="Remove (Del)">✕</button>
      ${o.id === sel && n > 1 ? `<div class="order" role="group" aria-label="Order">${ORDER.map(([to, icon, title]) =>
        `<button class="icon" data-order="${to}" title="${title}"${(to === 'front' || to === 'forward' ? k === 0 : k === n - 1) ? ' disabled' : ''}>${icon}</button>`).join('')}
        <span class="note">${k === 0 ? 'on top' : k === n - 1 ? 'at the bottom' : `${k + 1} of ${n}`}</span></div>` : ''}
    </li>`;
  };
  // A group of drawings: a row of its own, its drawings under it, at its top one's place
  const head = (g, ms) => {
    const off = ms.every((o) => hiddenObjs.has(o.id));
    return `<li class="ghead${off ? ' hidden' : ''}" data-group="${esc(g)}" title="Drawings grouped (Ctrl+G): they move, hide and pick together">
      <button class="icon eye" data-act="geye" title="${off ? 'Show them all' : 'Hide them all (only from view)'}">${off ? '◌' : '◉'}</button>
      <span class="name">${esc(g)} <span class="note">${ms.length} drawings</span></span>
      <button class="icon" data-act="grename" title="Rename">✎</button>
      <button class="icon" data-act="gungroup" title="Ungroup (Ctrl+Shift+G): the drawings stay">✕</button></li>`;
  };
  const seen = new Set(), html = [];
  for (const o of top) {
    if (seen.has(o.id)) continue;
    const ms = o.group ? top.filter((x) => x.group === o.group) : [o];
    ms.forEach((x) => seen.add(x.id));
    if (o.group) html.push(head(o.group, ms));
    html.push(...ms.map(row));
  }
  fill($('#objects'), html.join('') + (hidden ? `<li class="note">${hidden} hidden from view: ${hidden > 1 ? 'they still plot' : 'it still plots'} (Skip its colours not to)</li>` : ''));
  const o = sel && obj(sel);
  $('#group-objects').hidden = multi.size < 2;
  $('#group-objects').textContent = `Group ${multi.size}`;
  $('#ungroup-objects').hidden = !(o && o.group);
}
// Every pen's layer over all the drawings, in the order they plot, with an eye: hidden ones aren't
// shown on the canvas nor in the paths (they still plot). Drag a pen to plot it earlier or later
// (job.tool_order; Auto: light first, the dark over it). The scans pinned under the plot are listed
// under them (scan.js).
const lum = (c) => { const n = parseInt((c || '#000000').slice(1), 16); return (0.2126 * (n >> 16) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255)) / 255; };
function plotOrder() {
  const done = preview && preview.plan ? preview.plan.filter((x) => x.kind === 'tool').flatMap((x) => [x.tool, ...(x.aliases || [])]) : [];
  const asked = S.job.tool_order || Object.keys(S.tools).sort((a, b) => lum(S.tools[b].color) - lum(S.tools[a].color));
  return [...new Set([...done, ...asked, ...Object.keys(S.tools)])];
}
// A tool's name, or 'empty' when its holder's switch says nothing is there (a tag stays with the holder: the
// last pen's name, 2026-11-25 the knife's on three empty holders)
const toolName = (t) => (t.here === false ? 'empty' : t.name || t.id || '');
// What the slicer says, in the pens' names; where inks meet is a note, the rest needs looking at
const penWords = (s) => esc(s).replace(/\bT\d+\b/g, (id) => (S && S.tools[id] && esc(S.tools[id].name)) || id);
function splitProblems(list) {
  const ink = (p) => /^ink:|drawn anyway/.test(p);
  return [list.filter(ink), list.filter((p) => !ink(p))];
}
function renderLayers() {
  const count = {};
  for (const o of S.job.objects) for (const [to, ids] of Object.entries(layerShapes(o))) count[to] = (count[to] || 0) + ids.length;
  const pens = plotOrder().filter((to) => S.tools[to] && S.tools[to].draws !== false && (count[to] || hiddenLayers.has(to)));
  const tos = [...pens, ...['mix', 'mask', 'skip'].filter((to) => count[to] || hiddenLayers.has(to))];
  const row = (to) => {
    const t = S.tools[to], off = hiddenLayers.has(to);
    const sw = t ? `<span class="swatch dot" style="background:${esc(t.color)}"></span>` : `<span class="swatch ${to}"></span>`;
    const via = t && t.source === 'plan' ? ` · ${t.alias ? `drawn by ${esc(t.alias)}` : 'swapped in'}` : '';
    return `<li data-layer="${esc(to)}" class="${off ? 'hidden' : ''}"${t ? ' draggable="true"' : ''}>
      ${t ? `<span class="grip" title="Drag: plot it earlier or later">⋮⋮</span>` : '<span class="grip"></span>'}
      <button class="icon eye" data-act="eye" title="${off ? 'Hidden: show it' : 'Hide it from the canvas and the paths (it still plots)'}">${off ? '◌' : '◉'}</button>${sw}
      <span class="name">${t ? `${esc(t.id)} <span class="note">${esc(toolName(t))}${via}</span>` : esc(LAYER_NAMES[to])}</span>
      <span class="note">${count[to] || 0}</span></li>`;
  };
  fill($('#layers-all'), tos.map(row).join('') || '<li class="note">Nothing on the bed yet.</li>');
  $('#layers-show').hidden = !hiddenLayers.size;
  $('#layers-auto').hidden = !S.job.tool_order;
}
$('#layers-all').addEventListener('click', (e) => {
  const li = e.target.closest('li[data-layer]');
  if (li && e.target.dataset.act === 'eye') setLayerHidden(li.dataset.layer, !hiddenLayers.has(li.dataset.layer));
});
let dragLayer = null;
$('#layers-all').addEventListener('dragstart', (e) => {
  const li = e.target.closest('li[draggable]');
  if (!li) return;
  e.stopPropagation();
  dragLayer = li.dataset.layer;
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('text/plain', dragLayer);
  li.classList.add('dragging');
});
$('#layers-all').addEventListener('dragover', (e) => {
  const li = e.target.closest('li[draggable]');
  if (!dragLayer || !li) return;
  e.preventDefault();
  const r = li.getBoundingClientRect(), after = e.clientY > r.top + r.height / 2;
  for (const x of $('#layers-all').querySelectorAll('.drop-before, .drop-after')) x.classList.remove('drop-before', 'drop-after');
  li.classList.add(after ? 'drop-after' : 'drop-before');
});
$('#layers-all').addEventListener('dragend', () => {
  dragLayer = null;
  for (const x of $('#layers-all').querySelectorAll('.dragging, .drop-before, .drop-after')) x.classList.remove('dragging', 'drop-before', 'drop-after');
});
$('#layers-all').addEventListener('drop', async (e) => {
  const li = e.target.closest('li[draggable]'), from = dragLayer;
  if (!from || !li) return;
  e.preventDefault();
  const after = li.classList.contains('drop-after');
  const order = plotOrder().filter((t) => t !== from);
  if (li.dataset.layer !== from) order.splice(order.indexOf(li.dataset.layer) + (after ? 1 : 0), 0, from);
  else return;
  setState(await api('PATCH', '/api/job', { tool_order: order }));
});
$('#layers-auto').addEventListener('click', async () => setState(await api('PATCH', '/api/job', { tool_order: null })));
$('#layers-show').addEventListener('click', () => {
  hiddenLayers.clear(); store.set('hiddenLayers', []);
  renderObjects(); renderLayers(); renderObjectPanel();
  if (preview) scrubTo(+$('#scrubber').value);
});

// Drawings grouped: the same `group` on each (Shift-click picks them, Ctrl+G)
async function groupDrawings(ids, name) {
  setState(await api('PATCH', '/api/objects', Object.fromEntries(ids.map((id) => [id, { group: name }]))));
}
async function groupPickedDrawings() {
  if (multi.size < 2) return flash('Shift-click drawings to pick them, then group them');
  const names = new Set(S.job.objects.map((o) => o.group).filter(Boolean));
  let n = names.size + 1;
  while (names.has(`group ${n}`)) n++;
  const ids = [...multi];
  multi.clear();
  await groupDrawings(ids, `group ${n}`);
}
async function ungroupDrawings(g) {
  await groupDrawings(S.job.objects.filter((o) => o.group === g).map((o) => o.id), null);
}
$('#group-objects').addEventListener('click', groupPickedDrawings);
$('#ungroup-objects').addEventListener('click', () => { const o = sel && obj(sel); if (o && o.group) ungroupDrawings(o.group); });
$('#clear-objects').addEventListener('click', async (e) => {
  const n = S.job.objects.length;
  if (!n) return toast('Nothing on the bed');
  if (twice('clear-objects', e.currentTarget, `Remove all ${n} drawing${n > 1 ? 's' : ''} from the bed`)) {
    setState(await api('DELETE', '/api/objects'));
    sel = null;
    toast('Bed cleared (Undo brings it back)');
  }
});
async function reorder(id, to) {
  setState(await api('POST', `/api/objects/${id}/order`, { to }));
}
$('#objects').addEventListener('click', async (e) => {
  const li = e.target.closest('li'); if (!li) return;
  const id = li.dataset.id, act = e.target.dataset.act, g = li.dataset.group;
  if (g) {
    const ms = S.job.objects.filter((o) => o.group === g);
    if (act === 'geye') {
      const off = ms.every((o) => hiddenObjs.has(o.id));
      ms.forEach((o) => (off ? hiddenObjs.delete(o.id) : hiddenObjs.add(o.id)));
      store.set('hiddenObjs', [...hiddenObjs]);
      renderObjectList(); renderObjects();
    } else if (act === 'gungroup') ungroupDrawings(g);
    else if (act === 'grename') {
      const name = (prompt('The group\'s name', g) || '').trim();
      if (name && name !== g) groupDrawings(ms.map((o) => o.id), name);
    } else if (ms.length) { sel = ms[ms.length - 1].id; store.set('sel', sel); render(); }
    return;
  }
  if (!id) return;
  if (e.target.dataset.order) return reorder(id, e.target.dataset.order);
  if (act === 'eye') return setHidden(id, !hiddenObjs.has(id));
  if (act === 'lock') return patchObj(id, { locked: !obj(id).locked });
  if (e.shiftKey && !act && !e.target.dataset.order) {        // picked with the others: to group them
    if (!multi.size && sel && sel !== id) multi.add(sel);
    multi.has(id) ? multi.delete(id) : multi.add(id);
    sel = id; store.set('sel', sel);
    return render();
  }
  if (act === 'del') {
    if (twice(`del-${id}`, e.target, `Remove ${id} from the bed`)) await removeObject(id);
  } else if (act === 'dup') {
    const r = await api('POST', `/api/objects/${id}/duplicate`); sel = r.id; setState(r.state);
  } else { sel = id; store.set('sel', sel); render(); }
});

// --- layers: a drawing's colours by the pen that draws them ---------------------------
// Colours alike that go to one pen share a chip, so an SVG of a thousand shades isn't a
// thousand rows; drag a chip onto another pen, or click it for its settings. A shape's
// own paint and its group's win over its colour's layer (effGroup).
const NEAR = 60;        // redmean distance (0..765) under which two colours share a chip
const CHIPS = 12;       // chips a layer shows before '+n'
const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
function colourDist(a, b) {
  const p = rgb(a), q = rgb(b), r = (p[0] + q[0]) / 2, d = p.map((v, i) => v - q[i]);
  return Math.sqrt((2 + r / 256) * d[0] ** 2 + 4 * d[1] ** 2 + (2 + (255 - r) / 256) * d[2] ** 2);
}
function chipsOf(o) {
  const chips = [];
  for (const g of info(o.id).groups) {          // the longest first: it names the chip
    const [part, colour] = g.key.split(' ');
    const to = target(layerGroup(o, g.key));
    const c = chips.find((x) => x.part === part && x.to === to && colourDist(x.colour, colour) < NEAR);
    if (c) { c.keys.push(g.key); c.colours.push(colour); c.shapes += g.shapes; }
    else chips.push({ part, colour, to, keys: [g.key], colours: [colour], shapes: g.shapes });
  }
  return chips;
}
// The shapes each pen draws of a drawing, as painted (their own, their group's, their colour's)
function layerShapes(o) {
  const data = geo[o.id] && geo[o.id].data, out = {};
  if (!data) return out;
  for (const sh of data.shapes) {
    for (const t of new Set(['stroke', 'fill'].map((p) => effGroup(o, sh, p)).filter(Boolean).map(target))) {
      (out[t] = out[t] || []).push(sh.i);
    }
  }
  return out;
}
const pens = (cur) => Object.values(S.tools).filter((t) => t.draws !== false).map((t) => opt(t.id, cur, `${t.id} ${toolName(t)}`)).join('')
  + opt('mix', cur, 'mix of pens') + opt('mask', cur, 'mask') + opt('skip', cur, 'skip');
const LAYER_NAMES = { mix: 'Mixed: the pens side by side', mask: 'Mask: hides what is under', skip: 'Not drawn' };
const swatchOf = (part, colour) => `<span class="swatch ${part}" style="${part === 'stroke' ? 'border-color' : 'background'}:${esc(colour)}"></span>`;
function layersHtml(o) {
  const chips = chipsOf(o), shapes = layerShapes(o);
  const tos = [...Object.values(S.tools).filter((t) => t.draws !== false).map((t) => t.id), 'mix', 'mask', 'skip'];
  for (const c of chips) if (!tos.includes(c.to)) tos.splice(-3, 0, c.to);      // a tool not in a holder any more
  pickedChips(o);
  const chip = (c) => `<button class="chip${openChip === `${o.id}|${c.keys[0]}` ? ' on' : ''}${chipPick.has(c.keys[0]) ? ' picked' : ''}" draggable="true" data-chip="${esc(c.keys[0])}"
      title="${esc(`${c.part === 'stroke' ? 'Outlines' : 'Fills'} ${c.colours.slice(0, 6).join(', ')}${c.colours.length > 6 ? ` and ${c.colours.length - 6} more` : ''}: ${c.shapes} shape${c.shapes > 1 ? 's' : ''}. Drag onto another pen, click for its settings, Shift-click to pick it with others`)}">${swatchOf(c.part, c.colour)}${c.colours.length > 1 ? `<span class="n">${c.colours.length}</span>` : ''}</button>`;
  return tos.map((to) => {
    const cs = chips.filter((c) => c.to === to), t = S.tools[to], key = `${o.id}|${to}`;
    const all = openLayers.has(key), n = (shapes[to] || []).length;
    const sw = t ? `<span class="swatch" style="background:${esc(t.color)}"></span>` : `<span class="swatch ${to}"></span>`;
    const off = hiddenLayers.has(to);
    return `<div class="layer${cs.length || n ? '' : ' empty'}${off ? ' off' : ''}" data-layer="${esc(to)}">
      <div class="lhead"><button class="icon eye" data-act="layer-eye" title="${off ? 'Hidden: show it' : 'Hide it, from the canvas and the paths (it still plots)'}">${off ? '◌' : '◉'}</button>${sw}<span class="lname">${t ? `${esc(t.id)} <span class="note">${esc(toolName(t))}</span>` : esc(LAYER_NAMES[to] || to)}</span>
        ${cs.length > 1 ? `<button class="icon" data-act="pick-chips" title="Pick all its chips, to give them another pen at once">all</button>` : ''}
        ${n ? `<button class="icon" data-act="pick-layer" title="Pick its ${n} shape${n > 1 ? 's' : ''} (the shapes tool, A)">${n} ⬚</button>` : '<span class="note">drop here</span>'}</div>
      ${cs.length ? `<div class="chips">${(all ? cs : cs.slice(0, CHIPS)).map(chip).join('')}${cs.length > CHIPS
        ? `<button class="icon" data-act="all-chips" title="${all ? 'Fewer' : 'Every colour of it'}">${all ? '−' : `+${cs.length - CHIPS}`}</button>` : ''}</div>` : ''}
      ${layerTexts(o, shapes[to])}
    </div>`;
  }).join('') + chipEditor(o, chips);
}
// The texts a layer draws, by what they say: a click goes to the text
const LAYER_TEXTS = 4;
const textLabel = (t) => t.text.trim() || 'empty text';
const textGo = (t, max) => `<button class="text-go" data-go-text="${t.index}" title="Show “${esc(textLabel(t))}” on the drawing">${esc(textLabel(t).slice(0, max))}</button>`;
function layerTexts(o, ids) {
  const on = new Set(ids || []), texts = (info(o.id).texts || []).filter((t) => on.has(t.index));
  if (!texts.length) return '';
  return `<div class="ltexts"><span class="note">Aa</span>${texts.slice(0, LAYER_TEXTS).map((t) => textGo(t, 18)).join('')}${texts.length > LAYER_TEXTS
    ? `<button class="icon" data-act="all-texts" title="All the texts">+${texts.length - LAYER_TEXTS}</button>` : ''}</div>`;
}
// A chip's settings: for each of its colours. Left empty: as its pen draws
function chipEditor(o, chips) {
  const c = openChip && chips.find((x) => `${o.id}|${x.keys[0]}` === openChip);
  if (!c) return '';
  const cur = layerGroup(o, c.keys[0]), t = drawOf(cur.tool), b = asChoice(cur.border);
  const opts = c.part === 'fill'
    ? `<select data-cf="fill" title="How the insides are filled">${opt('', cur.fill ?? '', `${t.fill} (pen)`)}${['hatch', 'crosshatch', 'concentric', 'none'].map((v) => opt(v, cur.fill ?? '')).join('')}</select>
       <label>∠<input type="number" data-cf="angle" value="${num(cur.angle)}" step="15" placeholder="${num(t.angle)}" title="Fill lines' angle"></label>
       <label>gap<input type="number" data-cf="spacing" value="${num(cur.spacing)}" step="0.05" min="0.05" placeholder="pen" title="mm between fill lines"></label>
       <select data-cf="tone" title="Solid, or lines with paper between: as many as make the colour as light as it is in the pen's ink">${opt('', cur.tone ?? '', `${t.tone || 'solid'} (pen)`)}${opt('solid', cur.tone ?? '')}${opt('screen', cur.tone ?? '')}</select>
       <select data-cf="border" title="Outline the fill">${opt('', b, `${t.border ? 'border' : 'no border'} (pen)`)}${opt('1', b, 'border')}${opt('0', b, 'no border')}</select>
       <label class="check" title="Keep the fill its pen's bleed (${num(t.bleed)} mm, Tools tuning) inside its own edge, the corners round; a border runs along that inner edge"><input type="checkbox" data-cf="inset"${cur.inset ? ' checked' : ''}> bleed margin</label>`
    : `<select data-cf="stroke" title="Outlines: a line down the middle, or as wide as the SVG has them">${opt('', cur.stroke ?? '', `${STROKES[t.stroke]} (pen)`)}${Object.entries(STROKES).map(([v, l]) => opt(v, cur.stroke ?? '', l)).join('')}</select>`;
  const each = c.keys.length > 1 ? more('chip-each', `Each of its ${c.keys.length} colours`, c.keys.map((k) =>
    `<label data-key="${esc(k)}">${swatchOf(c.part, k.split(' ')[1])} ${esc(k.split(' ')[1])}</label><select data-ck="${esc(k)}">${pens(target(layerGroup(o, k)))}</select>`).join('')) : '';
  return `<div class="chip-edit">
    <div class="row">${swatchOf(c.part, c.colour)} <b>${c.part === 'stroke' ? 'Outlines' : 'Fills'}</b>
      <span class="note grow">${c.colours.length > 1 ? `${c.colours.length} colours alike · ` : `${esc(c.colour)} · `}${c.shapes} shape${c.shapes > 1 ? 's' : ''}</span>
      <button class="icon" data-act="chip-close" title="Close">✕</button></div>
    <div class="opts"><select data-cf="to" title="The pen these colours are drawn with; mix of pens: all the pens side by side, in the shares that make the colour (outlines: the nearest pen); mask: they hide what is under; skip: not drawn">${pens(target(cur))}</select>${opts}</div>
    ${each}</div>`;
}
async function setChip(o, keys, fn) {
  const groups = { ...o.groups };
  for (const k of keys) groups[k] = fn({ ...layerGroup(o, k) });
  return patchObj(o.id, { groups });
}
const toPen = (g, v) => ({ ...g, tool: ['mix', 'mask', 'skip'].includes(v) ? null : v, mask: v === 'mask', mix: v === 'mix' });

// The shapes picked with the shapes tool: their pen, their fill (only shapes that can take
// one: not lines), its margin and border. Exactly a group's shapes: the group's settings.
// Filled as it is drawn now: by its SVG, its own paint or its group's (not a line)
const filled = (o, sh) => sh.fillable && !sh.line && !!(sh.fill || (o.shapes[String(sh.i)] || {}).fill || (setOf(o, sh.i) || {}).fill);
// The picked shapes, whole, to one pen (or back to their layers): outline, and fill where filled.
// Always on the shapes themselves; a group they are exactly loses its own pens too
async function penPicked(o, v) {
  const data = geo[o.id].data, st = exactSet(o), shapes = { ...o.shapes };
  for (const sh of data.shapes.filter((x) => shapeSel.idx.has(x.i))) {
    const p = { ...(shapes[sh.i] || {}) }, line = sh.line ? 'fill' : 'stroke';
    for (const part of [line, ...(filled(o, sh) ? ['fill'] : [])]) {
      if (part === 'stroke' && !sh.stroke) continue;
      const colour = part === 'stroke' ? sh.stroke : sh.fill;
      p[part] = v === '' ? null : toPen(colour ? layerGroup(o, `${part} ${colour}`) : {}, v);
    }
    const kept = Object.fromEntries(Object.entries(p).filter(([, x]) => x != null));
    if (Object.keys(kept).length) shapes[sh.i] = kept; else delete shapes[sh.i];
  }
  const body = { shapes };
  if (st) body.sets = o.sets.map((x) => (x === st ? { ...x, stroke: null, fill: null } : x));
  return patchObj(o.id, body);
}
function exactSet(o) {
  if (shapeSel.id !== o.id || !shapeSel.idx.size) return null;
  const idx = shapeSel.idx;
  return (o.sets || []).find((st) => st.shapes.length === idx.size && st.shapes.every((i) => idx.has(i))) || null;
}
function pickedHtml(o) {
  const data = geo[o.id] && geo[o.id].data;
  if (shapeSel.id !== o.id || !shapeSel.idx.size || !data) return '';
  const shs = data.shapes.filter((sh) => shapeSel.idx.has(sh.i)), st = exactSet(o);
  const own = (sh) => st || o.shapes[String(sh.i)] || {};
  const lines = shs.filter((sh) => sh.stroke || sh.line), fills = shs.filter((sh) => sh.fillable);
  const same = (vs) => (vs.every((v) => v === vs[0]) ? vs[0] : undefined);
  const lineV = same(lines.map((sh) => { const p = own(sh)[sh.line ? 'fill' : 'stroke']; return p ? target(p) : ''; }));
  const fillV = same(fills.map((sh) => (own(sh).fill ? target(own(sh).fill) : '')));
  const fgs = fills.map((sh) => effGroup(o, sh, 'fill')).filter(Boolean);
  // The whole shape's pen: its outline's (a line's), and its fill's when it is filled; mixed when they differ
  const penV = same(shs.flatMap((sh) => [effGroup(o, sh, sh.line ? 'fill' : 'stroke'), filled(o, sh) && effGroup(o, sh, 'fill')]).filter(Boolean).map(target));
  const flag = (k) => same(fgs.map((g) => !!(g[k] ?? (k === 'border' ? drawOf(g.tool).border : false))));
  const bleeds = [...new Set(fgs.filter((g) => g.tool).map((g) => drawOf(g.tool).bleed))];
  const pick = (f, v, title) => `<select data-pf="${f}" title="${title}">${v === undefined ? '<option value="~" selected>mixed</option>' : ''}${opt('', v ?? '', st ? 'by their colours' : 'as its layer')}${pens(v)}</select>`;
  const check = (k, label, title) => { const v = flag(k); return `<label class="check${v === undefined ? ' mixed' : ''}" title="${title}${v === undefined ? ' (mixed)' : ''}"><input type="checkbox" data-pf="${k}"${v ? ' checked' : ''}> ${label}</label>`; };
  const painted = shs.filter((sh) => o.shapes[String(sh.i)]).length;
  const inSets = new Set(shs.map((sh) => setOf(o, sh.i)).filter(Boolean));
  const pics = shs.filter((sh) => sh.pic).length;
  if (pics && pics === shs.length) {
    return `<h3 class="picked-head">Picked ${pics > 1 ? `pictures (${pics})` : 'picture'}</h3>
      <p class="note">An image or a gradient fill: how ${pics > 1 ? 'they are' : 'it is'} drawn is in the <i>Images</i> tab (its pen: the layer of its ink)</p>
      <div class="buttons"><button data-act="unpick" title="Pick none (Esc)">Done</button></div>`;
  }
  return `<h3 class="picked-head">${st ? `Group “${esc(st.name)}”` : 'Picked shapes'} (${shs.length})</h3>
    ${pics ? `<p class="note">${pics === shs.length ? (pics > 1 ? 'Pictures' : 'A picture') : `${pics} of them pictures`} (an image, a gradient fill): how ${pics > 1 ? 'they are' : 'it is'} drawn is in <i>Images</i></p>` : ''}
    <div class="form picked">
      <label>Pen</label>${pick('pen', penV, 'The whole shape with this pen: its outline and, if it is filled, its fill (a line: only its line). Too thin for the pen: left out all the same (outlined in red)')}
      ${lines.length ? `<label>Outline</label>${pick('line', lineV, 'Only the outlines, apart from their colour')}` : ''}
      ${fills.length ? `<label>Fill</label>${pick('fill', fillV, 'The pen their insides are filled with, apart from their colour: a shape closed but not filled in the SVG can take one too')}
        <label></label><div class="row wrap">${check('inset', `bleed margin${bleeds.length === 1 ? ` ${num(bleeds[0])} mm` : ''}`, 'Keep the fill its pen\'s bleed (Tools tuning) inside its own edge, the corners round (sharp where the shape is too thin for round ones)')}
          ${check('border', 'border', 'Outline the fill (with the margin: along its inner edge)')}</div>
        ${bleeds.length === 1 && !bleeds[0] && flag('inset') !== false ? '<label></label><p class="note">Its pen\'s bleed is 0: set one in its tuning (Tools)</p>' : ''}`
      : '<label></label><p class="note">Lines only: nothing to fill</p>'}
      <label></label><div class="buttons">
        ${st ? '<button data-act="ungroup-shapes" title="The shapes stay, the group goes (Ctrl+Shift+G)">Ungroup</button>'
          : `<button data-act="group-shapes" title="Group them: paint them together; a click on one picks them all (Ctrl+G)${inSets.size ? '. They leave the groups they are in' : ''}">Group</button>`}
        ${!st && painted ? `<button data-act="unpaint-picked" title="Back to their layer (or group)">Clear own (${painted})</button>` : ''}
        <button data-act="unpick" title="Pick none (Esc)">Done</button></div>
    </div>`;
}
function setsHtml(o) {
  if (!(o.sets || []).length) return '';
  const st = exactSet(o);
  return `<h3 title="Shapes grouped by hand (the shapes tool, Ctrl+G): painted together, over their colours. Click one to pick its shapes">Groups (${o.sets.length})</h3>
    <ul class="list sets">${o.sets.map((x, k) => {
      const how = [x.stroke && `outline ${target(x.stroke)}`, x.fill && `fill ${target(x.fill)}`, x.inset && 'margin',
        x.border != null && (x.border ? 'border' : 'no border')].filter(Boolean).join(' · ');
      return `<li data-set="${k}" class="${x === st ? 'on' : ''}"><span class="name">${esc(x.name)} <span class="note">${x.shapes.length} · ${esc(how || 'as their colours')}</span></span>
        <button class="icon" data-act="rename-set" title="Rename">✎</button><button class="icon" data-act="ungroup-set" title="Ungroup: the shapes stay">✕</button></li>`;
    }).join('')}</ul>`;
}
// Change the picked shapes' own paint (fn: (paint, shape) -> paint), or their group's when they are one
async function editPicked(o, fn) {
  const st = exactSet(o), clean = (p) => Object.fromEntries(Object.entries(p).filter(([, v]) => v != null));
  if (st) return patchObj(o.id, { sets: o.sets.map((x) => (x === st ? clean(fn({ ...x }, null)) : x)) });
  const shapes = { ...o.shapes }, data = geo[o.id].data;
  for (const sh of data.shapes.filter((x) => shapeSel.idx.has(x.i))) {
    const p = clean(fn({ ...(shapes[sh.i] || {}) }, sh));
    if (Object.keys(p).length) shapes[sh.i] = p; else delete shapes[sh.i];
  }
  return patchObj(o.id, { shapes });
}
async function groupPicked(o) {
  const idx = [...shapeSel.idx].sort((a, b) => a - b);
  if (!idx.length) return flash('Pick shapes first (the shapes tool, A)');
  if (exactSet(o)) return flash('They are a group already');
  const sets = (o.sets || []).map((x) => ({ ...x, shapes: x.shapes.filter((i) => !shapeSel.idx.has(i)) })).filter((x) => x.shapes.length);
  let n = sets.length + 1;
  while (sets.some((x) => x.name === `Group ${n}`)) n++;
  await patchObj(o.id, { sets: [...sets, { name: `Group ${n}`, shapes: idx }] });
  toast(`Group ${n}: ${idx.length} shape${idx.length > 1 ? 's' : ''}`);
}
async function ungroupPicked(o) {
  const st = exactSet(o);
  if (st) await patchObj(o.id, { sets: o.sets.filter((x) => x !== st) });
}

// A section of the selected drawing's panel that folds, and stays as it was left (per kind, not per drawing)
function sect(key, title, inner, { n, open = false, help = '' } = {}) {
  const on = store.get('sect:' + key, open);
  return `<details class="sect" data-sect="${key}"${on ? ' open' : ''}><summary title="${esc(help)}">${esc(title)}${n != null ? ` <span class="note">${n}</span>` : ''}</summary>${inner}</details>`;
}
document.addEventListener('toggle', (e) => {
  const d = e.target;
  if (d.matches && d.matches('details[data-sect]')) store.set('sect:' + d.dataset.sect, d.open);
}, true);
// The selected drawing's settings in tabs, as in a slicer: one in view at a time, the one
// left on staying on (for every drawing that has it). A tab: {key, title, n, html, help}
function otabs(list) {
  list = list.filter(Boolean);
  if (!list.length) return '';
  const want = store.get('otab', 'layers'), on = list.some((t) => t.key === want) ? want : list[0].key;
  return `<div class="otabs" role="tablist" aria-label="The drawing's settings">${list.map((t) => `<button role="tab" data-otab="${t.key}"
      class="${t.key === on ? 'on' : ''}" aria-selected="${t.key === on}" title="${esc(t.help || '')}">${esc(t.title)}${t.n ? ` <span class="n">${t.n}</span>` : ''}</button>`).join('')}</div>
    ${list.map((t) => `<div class="opane" data-opane="${t.key}"${t.key === on ? '' : ' hidden'}>${t.html}</div>`).join('')}`;
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('button[data-otab]');
  if (!b) return;
  store.set('otab', b.dataset.otab);
  const bar = b.parentElement;
  $$('button[data-otab]', bar).forEach((x) => { x.classList.toggle('on', x === b); x.setAttribute('aria-selected', x === b); });
  $$(':scope > [data-opane]', bar.parentElement).forEach((x) => { x.hidden = x.dataset.opane !== b.dataset.otab; });
  drawSpot();                     // a picked item's box shows with its tab
});

// Texts by their style (font, weight, size, colour): one row of settings for each, not one per text.
// Each text apart only under 'Each text'.
const TEXT_MODES = [['auto', 'auto'], ['source', 'source font'], ['line', 'line font'], ['skip', 'skip']];
function textStyles(I) {
  const out = new Map();
  for (const t of I.texts) {
    const k = [t.family || '', t.weight || '', t.style || '', num(t.size, 1), t.colour || ''].join('|');
    if (!out.has(k)) out.set(k, { key: k, family: t.family, weight: t.weight, style: t.style, size: t.size, colour: t.colour, runs: [] });
    out.get(k).runs.push(t);
  }
  return [...out.values()];
}
function textOpts(spec, attr) {
  const lineFonts = S.line_fonts, srcFonts = S.fonts.filter((f) => f.kind === 'outline');
  const v = (k) => (spec[k] === undefined ? '~' : spec[k] ?? '');
  const mixed = (k) => (spec[k] === undefined ? '<option value="~" selected>mixed</option>' : '');
  return `<select ${attr} data-f="mode">${mixed('mode')}${TEXT_MODES.map(([x, l]) => opt(x, v('mode'), l)).join('')}</select>
    <select ${attr} data-f="line_font" title="Line font">${mixed('line_font')}${lineFonts.map((f) => opt(f, v('line_font'))).join('')}</select>
    <select ${attr} data-f="fit" title="Line font size">${mixed('fit')}${[['cap', 'cap height'], ['width', 'cap + width']].map(([x, l]) => opt(x, v('fit'), l)).join('')}</select>
    <select ${attr} data-f="font" title="Source font">${mixed('font')}${opt('', v('font'), 'by family')}${srcFonts.map((f) => opt(f.file, v('font'), `${f.family} ${f.style}`)).join('')}</select>`;
}
function textsTab(o, I) {
  if (!I.texts.length) return null;
  const styles = textStyles(I);
  const specOf = (t) => t.spec;
  const common = (runs) => Object.fromEntries(['mode', 'line_font', 'fit', 'font'].map((k) => {
    const vs = runs.map((t) => specOf(t)[k] ?? '');
    return [k, vs.every((x) => x === vs[0]) ? vs[0] : undefined];
  }));
  const rows = styles.map((st, i) => `<div class="text-style" data-style="${i}">
      <div class="row"><span class="swatch" style="background:${esc(st.colour || '#000')}"></span>
        <b class="grow">${esc((st.family || 'no font-family').split(',')[0])}</b><span class="note">${num(st.size, 1)} mm · ${st.runs.length}</span></div>
      <div class="ltexts">${st.runs.slice(0, 6).map((t) => textGo(t, 18)).join('')}${st.runs.length > 6 ? `<span class="note">+${st.runs.length - 6}</span>` : ''}</div>
      <div class="opts">${textOpts(common(st.runs), 'data-ts="1"')}</div></div>`).join('');
  const each = I.texts.map((t) => `<div class="text-run" data-i="${t.index}">
      <div class="row"><span class="swatch" style="background:${esc(t.colour || '#000')}"></span><b>“${esc(t.text.trim().slice(0, 28))}”</b>
        <span class="note">${num(t.size, 1)} mm${t.found ? '' : ' · no source font'}</span></div>
      <div class="opts">${textOpts(t.spec, '')}</div></div>`).join('');
  const found = I.texts.filter((t) => t.found).length;
  return { key: 'texts', title: 'Text', n: I.texts.length, help: 'How its texts are drawn: by style, or each apart',
    html: `${I.texts.length > 6 ? '<input data-text-find placeholder="Find a text" aria-label="Find a text">' : ''}
    <div class="text-list">${I.texts.map((t) => `<button class="text-go" data-go-text="${t.index}" data-q="${esc(textLabel(t).toLowerCase())}" title="Show it on the drawing">
      <span class="swatch" style="background:${esc(t.colour || '#000')}"></span><span class="tx">${esc(textLabel(t))}</span>
      <span class="note">${num(t.size, 1)} mm</span></button>`).join('')}</div>
    <p class="note">${styles.length} style${styles.length > 1 ? 's' : ''}; ${found ? `${found} in an uploaded font` : 'no source font uploaded: line fonts (Fonts panel)'}</p>${rows}
    ${sect('texts-each', 'Each text', each, { n: I.texts.length })}` };
}

function renderObjectPanel() {
  const P = $('#object-panel');
  const o = sel && obj(sel);
  if (!o) { P.hidden = true; drawSpot(); return; }
  P.hidden = false;
  const I = info(o.id);
  const painted = Object.keys(o.shapes).length;
  const masks = o.masks.length ? `<ul class="list masks">${o.masks.map((m, i) => `<li data-m="${i}" class="${maskSel && maskSel.id === o.id && maskSel.i === i ? 'on' : ''}">
        <span class="name">${num(Math.max(...m.map((p) => p[0])) * o.scale - Math.min(...m.map((p) => p[0])) * o.scale, 1)} × ${num(Math.max(...m.map((p) => p[1])) * o.scale - Math.min(...m.map((p) => p[1])) * o.scale, 1)} mm</span>
        <button class="icon" data-unmask="${i}" title="Draw there again">✕</button></li>`).join('')}</ul>
        <div class="row"><button data-act="unmask-all">Clear all</button></div>`
    : `<p class="note">Nothing of it is drawn in a masked region, eg. over what is on the paper already. <button data-act="mask-tool" title="M">Mask tool</button></p>`;
  fill(P, `
    <div class="row objhead"><h3 class="objname grow">${esc(o.id)}</h3>
      <button class="lock${o.locked ? ' on' : ''}" data-act="lock" title="${o.locked ? 'Locked: it stays where it is and its size. Unlock it to move it' : 'Lock it where it is: nothing moves or scales it by accident'}">${o.locked ? '🔒 Locked' : '🔓 Lock'}</button></div>
    ${S.job.poster && S.job.poster.locked ? '<p class="note">The poster is locked: its drawings stay where they are (Paper).</p>' : ''}
    <fieldset class="form plain"${isLocked(o) ? ' disabled' : ''}>
      <label for="f-x">X</label><div class="row"><input id="f-x" type="number" step="0.5" value="${num(o.placement.x)}"> <label for="f-y">Y</label><input id="f-y" type="number" step="0.5" value="${num(o.placement.y)}"></div>
      <label for="f-r">Rotate</label><div class="row"><input id="f-r" type="number" step="15" value="${num(o.placement.rotate)}"> <button data-act="rot90" title="R">⟲ 90°</button></div>
      <label for="f-s">Scale %</label><div class="row"><input id="f-s" type="number" step="1" min="1" value="${num(o.scale * 100, 1)}"> <button data-act="fit" title="Fit to the draw area">Fit</button> <button data-act="center" title="C">Centre</button></div>
      <label>Size</label><div class="mono">${num(I.size[0], 1)} × ${num(I.size[1], 1)} mm</div>
    </fieldset>
    <div class="form">
      <label></label><label class="check"><input type="checkbox" id="f-occ"${o.occlude ? ' checked' : ''}> what is on top hides what is under</label>
    </div>
    ${pcbHtml(o)}
    ${pickedHtml(o)}
    ${otabs([{ key: 'layers', title: 'Layers', html: `${bulkHtml(o)}<div class="layers">${layersHtml(o)}</div>`,
      help: 'Each pen and what it draws of this drawing: its colours, alike ones as one chip (outlines a ring, fills a dot). Drag a chip onto another pen, or click it for its settings; the eye hides a pen from view' },
      (o.sets || []).length && { key: 'groups', title: 'Groups', n: o.sets.length, html: setsHtml(o), help: 'Shapes grouped by hand (the shapes tool, Ctrl+G)' },
      imagesTab(o, I), textsTab(o, I),
      { key: 'masks', title: 'Masks', n: o.masks.length || null, html: masks, help: 'Regions of it that are not drawn' }])}
    ${painted ? `<div class="row note">${painted} shape${painted > 1 ? 's' : ''} painted apart from their colour <button data-act="unpaint">Clear</button></div>` : ''}
    ${Object.keys(I.skipped || {}).length ? `<p class="note">Not drawn: ${esc(Object.entries(I.skipped).map(([k, v]) => `${v} ${k}`).join(', '))}</p>` : ''}`);
  drawSpot();
}

// PCB (Obj.pcb, slicer.slice_pcb): the drawing as copper, each pen's paint one area filled to its
// edge, nothing too small; the clad it goes on (POST /api/objects/{id}/clad) an outline in its group
const PCB_FILLS = [['scan', 'Lines', 'Straight lines, each its own stroke (the pen lifts at both ends, never turns on the copper), then the edges, cut at corners (run 3)'],
  ['concentric', 'Rings', 'Rings from the edge in'], ['hatch', 'Hatch', 'A ring, then lines inside'],
  ['crosshatch', 'Cross', 'A ring, then lines both ways']];
const PCB_NUMS = [['press', 'Press', 'The fill, mm past the touch (empty: the pen\'s)', 0.01], ['edge_press', 'Edge press', 'The edges (empty: the fill\'s + 0.02)', 0.01],
  ['feed', 'Feed', 'The fill, mm/min (on copper: 800 or less)', 50], ['edge_feed', 'Edge feed', 'The edges, mm/min', 50],
  ['pitch', 'Pitch', 'Lines apart, mm (empty: 0.6 x the pen\'s width)', 0.01],
  ['interlace', 'Interlace', 'Every nth line over the whole board, then the next set: neighbours overlap, one dries first (1: off)', 1],
  ['dwell', 'Rest s', 'Seconds the pen rests at each pen-down: ink into the nib', 0.05],
  ['redab', 'Re-prime mm', 'mm drawn between primes on the purge box (empty: at each pass only)', 10],
  ['slow_after', 'Slow after', 'mm into a stroke, then slower (the nib empties on long ones; empty: never)', 5],
  ['slow', 'Slow x', 'Its feed times this past Slow after', 0.05],
  ['dry', 'Dry s', 'Seconds from a pass\'s end to the next\'s start (coats, edges): the ink dries', 10]];
const PCB_DEFAULTS = { interlace: 2, dwell: 0.15, slow: 0.75, dry: 90 };    // empty: back to these (not nullable)
function pcbHtml(o) {
  if (o.id.endsWith('-clad')) return `<p class="note">The clad's outline: place it where the clad goes (the board moves with it), plot it alone, stick the clad on it, then plot the board.</p>`;
  const P = o.pcb, clad = obj(`${o.id}-clad`), I = info(o.id) || {}, sz = I.size || [0, 0];
  const cw = clad ? (info(clad.id) || {}).size : null;
  const seg = (k, cur, opts) => `<div class="seg" role="group">${opts.map(([v, l, tt]) =>
    `<button data-pcb="${k}" data-v="${v}" class="${v === cur ? 'on' : ''}"${tt ? ` title="${esc(tt)}"` : ''}>${l}</button>`).join('')}</div>`;
  return `<details class="pcb"${P ? ' open' : ''}><summary>PCB</summary><div class="form">
    <label></label><label class="check" title="Each pen's paint one area, filled to its edge, nothing too small left out; the holes bare (Shift+B)"><input type="checkbox" id="f-pcb"${P ? ' checked' : ''}> as copper</label>
    ${P ? `<label>Coats</label>${seg('coats', P.coats, [[1, '1'], [2, '2'], [3, '3']])}
    <label>Fill</label>${seg('fill', P.fill, PCB_FILLS)}
    ${P.fill === 'scan' ? `${PCB_NUMS.map(([k, l, tt, st]) => `<label for="f-pcb-${k}" title="${esc(tt)}">${l}</label><input id="f-pcb-${k}" data-pcbnum="${k}" type="number" min="0" step="${st}" value="${P[k] ?? ''}" placeholder="auto">`).join('')}
    <label></label><label class="check" title="The outlines last, a pass of their own"><input type="checkbox" id="f-pcb-edges"${P.edges ? ' checked' : ''}> edges last</label>
    <label></label><label class="check" title="Each coat after the first turned 90 degrees: it fills the first's gaps"><input type="checkbox" id="f-pcb-cross"${P.cross ? ' checked' : ''}> coats cross</label>` : ''}
    <label for="f-spread" title="How far the ink runs past the line on copper: the line kept that far in">Spread mm</label><input id="f-spread" type="number" min="0" max="0.5" step="0.05" value="${num(P.spread, 2)}">
    <label>Clad</label><div class="row"><input id="f-cw" type="number" min="1" step="1" value="${num(cw ? cw[0] - 2 : Math.ceil(sz[0] + 4), 1)}" title="Width, mm"> × <input id="f-ch" type="number" min="1" step="1" value="${num(cw ? cw[1] - 2 : Math.ceil(sz[1] + 4), 1)}" title="Height, mm">
      <button data-act="clad" title="An outline of the clad round the board: plot it alone, stick the clad on it, then plot the board">${clad ? 'Resize' : 'Outline'}</button></div>
    <label title="The clad is on the bed already: its low corner, bed mm (the overhead camera or a ruler)">On the bed at</label><div class="row"><input id="f-cx" type="number" step="0.1" placeholder="X" title="X of its low corner"> , <input id="f-cy" type="number" step="0.1" placeholder="Y" title="Y of its low corner">
      <button data-act="clad-at" title="The outline there, not drawn; the board centred in it less the tape">Place</button></div>
    <label title="mm of tape over the clad from each side: low X, high X, low Y, high Y (bed axes)">Tape</label><div class="row">${[0, 1, 2, 3].map((i) => `<input data-tape="${i}" type="number" min="0" step="0.5" value="${num((P.tape || [0, 0, 0, 0])[i], 1)}" title="${['low X', 'high X', 'low Y', 'high Y'][i]}" style="width:3.5em">`).join('')}
      ${clad ? `<input id="f-copies" type="number" min="1" max="8" step="1" value="${1 + S.job.objects.filter((x) => x.svg === o.svg && /^-[2-8]$/.test(x.id.slice(o.id.length)) && x.id.startsWith(o.id)).length}" title="Copies in a row in the clad (${esc(o.id)}-2 ..)" style="width:3em">
      <button data-act="pcb-fit" title="The board (and its copies) in the clad less the tape, the gaps all the same, turned when that leaves more room">Fit</button>` : ''}</div>
    ${clad ? `<label></label><p class="note">Move <b>${esc(clad.id)}</b> to where the clad goes: the board moves with it. Plot its pen alone, stick the clad on the outline, lock both, then plot the board (again for more coats).</p>` : ''}
    <label title="A scrap board to prime each pen on (straight lines after its pick), bed mm x0 y0 x1 y1; empty: PRIME_PEN">Purge</label><div class="row">${[0, 1, 2, 3].map((i) => `<input data-purge="${i}" type="number" step="0.5" value="${S.job.purge ? num(S.job.purge[i], 1) : ''}" title="${['x0', 'y0', 'x1', 'y1'][i]}" style="width:3.5em">`).join('')}
      <button data-act="purge" title="Prime on this box">Set</button>${S.job.purge ? '<button data-act="purge-off" title="Back to PRIME_PEN">Clear</button>' : ''}</div>` : ''}
  </div></details>`;
}
async function setPcb(o, patch) { return patchObj(o.id, { pcb: patch === null ? null : { ...(o.pcb || {}), ...patch } }); }

async function patchObj(id, body) { setState(await api('PATCH', `/api/objects/${id}`, body)); }

// Its pictures (<image>s): left out, or made into lines. Each ink is a colour layer: its pen is picked here
// (or by dragging its chip in Layers). Palette: the picture's own main colours, a pen for each
const SEPARATIONS = [['one', 'One colour', 'Its darkness, in one colour'],
  ['palette', 'Its colours', 'The picture\'s own main colours, each drawn by the pen you give it'],
  ['pens', 'Onto the pens', 'Each pixel unmixed into the colours of the pens ticked, each on its own screen angle'],
  ['cmyk', 'CMYK', 'Cyan, magenta, yellow and black: give each a pen']];
// Which of its images the settings below are for: 'all' (the drawing's raster) or an image's index,
// whose own settings (o.images) win over the drawing's
const imageSel = {};
const imageKey = (o) => (imageSel[o.id] && (imageSel[o.id] === 'all' || o.images[imageSel[o.id]] !== undefined
  || (info(o.id).images || []).some((im) => String(im.index) === imageSel[o.id])) ? imageSel[o.id] : 'all');
const imageSpec = (o) => (imageKey(o) === 'all' ? o.raster : o.images[imageKey(o)] || o.raster);
function rasterPatch(o, update) {
  const k = imageKey(o);
  if (k === 'all') return { raster: { ...o.raster, ...update } };
  return { images: { ...o.images, [k]: { ...(o.images[k] || o.raster), ...update } } };
}
function imagesTab(o, I) {
  const ims = I.images || [];
  if (!ims.length) return null;
  const k = imageKey(o), own = k !== 'all' && o.images[k] !== undefined;
  const r = imageSpec(o), on = r.mode !== 'skip';
  const picker = ims.length > 1 || Object.keys(o.images).length ? `<div class="row wrap image-pick">
      <button class="small${k === 'all' ? ' on' : ''}" data-img="all" title="The drawing's settings: every image without its own">All images</button>
      ${ims.map((im) => `<button class="small${k === String(im.index) ? ' on' : ''}" data-img="${im.index}" title="${esc(im.id || 'image')}${im.gradient ? ' (a gradient fill)' : ''}: ${num(im.size[0], 0)} × ${num(im.size[1], 0)} mm${o.images[im.index] ? ', its own settings' : ', as all'}">${im.gradient ? '◐ ' : ''}${esc((im.id || (im.gradient ? 'gradient ' : 'image ') + im.index).slice(0, 14))}${o.images[im.index] ? ' •' : ''}</button>`).join('')}</div>
      ${k === 'all' ? '' : own ? `<p class="note">Its own settings <button class="small" data-act="img-same" title="Draw it as all the others again">Same as all</button></p>`
        : '<p class="note">As all images: change anything below to give it its own</p>'}` : '';
  const inks = I.groups.filter((x) => x.images != null);       // a layer for each ink (raster.inks)
  const pensUsed = inks.map((x) => S.tools[target(layerGroup(o, x.key))]).filter(Boolean);
  const auto = (f) => [...new Set(pensUsed.map(f))].map((v) => num(v)).join(' / ') || '—';     // as raster.auto
  const pitch = auto((t) => t.spacing), cell = auto((t) => Math.min(2, Math.max(0.5, 4 * t.width)));
  const draws = Object.values(S.tools).filter((t) => t.draws !== false);
  const inkRows = inks.map((x) => `<div class="row ink" data-ink="${esc(x.key)}">${swatchOf('stroke', x.key.split(' ')[1])}
      <span class="mono">${esc(x.key.split(' ')[1])}</span><select data-ink="${esc(x.key)}" title="The pen that draws this ink">${pens(target(layerGroup(o, x.key)))}</select>
      <span class="note">${x.length ? `${num(x.length / 1000, 1)} m` : 'nothing'}</span></div>`).join('');
  const grads = ims.filter((im) => im.gradient).length;
  const title = !grads ? 'Images' : grads === ims.length ? 'Gradients' : 'Images & gradients';
  return { key: 'images', title, n: ims.length, help: 'The SVG\'s pictures and gradient fills: a pen can\'t draw them as they are. A gradient is drawn inside its shape',
    html: `${picker}<div class="form raster">
      <label for="r-mode">Draw as</label><select id="r-mode" data-r="mode">${RASTER_MODES.map(([m, l, t]) => `<option value="${m}" title="${esc(t)}"${m === r.mode ? ' selected' : ''}>${l}</option>`).join('')}</select>
      ${on ? `<label for="r-sep">Inks</label><select id="r-sep" data-r="separate">
          ${SEPARATIONS.map(([v, l, t]) => `<option value="${v}" title="${esc(t)}"${v === r.separate ? ' selected' : ''}>${l}</option>`).join('')}</select>
        ${r.separate === 'palette' ? `<label for="r-colours">Colours</label><div class="row"><input id="r-colours" data-r="colours" type="number" step="1" min="1" max="12" value="${r.colours}"
          title="How many of the picture's main colours (the paper-light ones left out): each a layer, a pen each"></div>` : ''}
        ${r.separate === 'pens' ? `<label>Pens</label><div class="row wrap pens-pick">${draws.map((t) => `<label class="check" title="${esc(t.name)}"><input type="checkbox" data-rpen="${esc(t.id)}"${!r.pens.length || r.pens.includes(t.id) ? ' checked' : ''}>
          <span class="swatch" style="background:${esc(t.color)}"></span>${esc(t.id)}</label>`).join('')}</div>` : ''}
        ${r.separate === 'one' ? `<label for="r-colour">Colour</label><div class="row"><input id="r-colour" data-r="colour" type="color" value="${esc(r.colour)}" title="Its lines are this colour: the pen below draws them"></div>` : ''}
        <label>Pens</label><div class="inks">${inkRows}</div>
        <label for="r-pitch">${r.mode === 'halftone' ? 'Line gap' : 'Pitch'}</label><div class="row"><input id="r-pitch" data-r="pitch" type="number" step="0.05" min="0.1" value="${num(r.pitch)}"
          placeholder="${pitch}" title="mm as plotted: between rows and dither cells${r.mode === 'halftone' ? ', between a dot\'s turns' : ''}. Empty: each ink's pen's own line spacing (${pitch}), so black is solid"> <span class="note">mm${r.pitch == null ? ', the pen\'s' : ''}</span></div>
        ${r.mode === 'halftone' ? `<label for="r-cell">Dot grid</label><div class="row"><input id="r-cell" data-r="cell" type="number" step="0.25" min="0.2" value="${num(r.cell)}" placeholder="${cell}" title="mm between dots, as plotted. Empty: from each ink's pen, 4 of its lines (0.5 to 2 mm): ${cell}"> <span class="note">mm${r.cell == null ? ', the pen\'s' : ''}</span></div>` : ''}
        <label for="r-gamma">Gamma</label><div class="row"><input id="r-gamma" data-r="gamma" type="number" step="0.1" min="0.2" max="4" value="${num(r.gamma)}" title="Over 1: lighter, more paper; under 1: darker"></div>
        <label for="r-paper">Paper up to</label><div class="row"><input id="r-paper" data-r="paper" type="number" step="5" min="0" max="95" value="${num(r.paper * 100, 0)}"
          title="Anything this light (% grey) or lighter is the paper: no ink, so a light background isn't speckled"> <span class="note">% grey</span>
          <label class="check"><input type="checkbox" data-r="invert"${r.invert ? ' checked' : ''}> invert</label></div>
        <label></label><div class="note">${ims.map((im) => `${num(im.size[0], 0)} × ${num(im.size[1], 0)} mm`).join(', ')}</div>` : ''}
    </div>` };
}

$('#object-panel').addEventListener('change', async (e) => {
  const o = obj(sel); if (!o) return;
  const t = e.target;
  if (t.id === 'f-x' || t.id === 'f-y' || t.id === 'f-r') {
    return patchObj(o.id, { placement: { x: +$('#f-x').value, y: +$('#f-y').value, rotate: +$('#f-r').value } });
  }
  if (t.id === 'f-s') return scaleTo(o, +t.value / 100);
  if (t.id === 'f-occ') return patchObj(o.id, { occlude: t.checked });
  if (t.id === 'f-pcb') return setPcb(o, t.checked ? {} : null);
  if (t.id === 'f-spread') return setPcb(o, { spread: Math.max(0, Math.min(0.5, +t.value || 0)) });
  if (t.dataset.pcbnum) { const k = t.dataset.pcbnum; return setPcb(o, { [k]: t.value === '' ? PCB_DEFAULTS[k] ?? null : +t.value }); }
  if (t.id === 'f-pcb-edges') return setPcb(o, { edges: t.checked });
  if (t.id === 'f-pcb-cross') return setPcb(o, { cross: t.checked });
  if (t.dataset.tape) return setPcb(o, { tape: [...document.querySelectorAll('[data-tape]')].map((x) => +x.value || 0) });
  if (t.dataset.purge || t.id === 'f-cx' || t.id === 'f-cy') return;
  if (t.id === 'f-cw' || t.id === 'f-ch') return;
  const rk = t.dataset.r;
  if (rk) {
    const v = rk === 'invert' ? t.checked : ['mode', 'colour', 'separate'].includes(rk) ? t.value : rk === 'paper' ? +t.value / 100
      : rk === 'colours' ? Math.max(1, Math.min(12, Math.round(+t.value || 4))) : t.value === '' ? null : +t.value;
    return patchObj(o.id, rasterPatch(o, { [rk]: v }));
  }
  if (t.dataset.ink) return setChip(o, [t.dataset.ink], (g) => toPen(g, t.value));      // an image's ink to a pen
  if (t.dataset.rpen) {
    const all = Object.values(S.tools).filter((x) => x.draws !== false).map((x) => x.id);
    const r = imageSpec(o), cur = r.pens.length ? r.pens : all;
    const pens = t.checked ? [...cur, t.dataset.rpen] : cur.filter((x) => x !== t.dataset.rpen);
    if (!pens.length) { t.checked = true; return flash('At least one pen'); }
    return patchObj(o.id, rasterPatch(o, { pens: pens.length === all.length ? [] : all.filter((x) => pens.includes(x)) }));
  }
  if (t.dataset.bulk === 'to' && t.value) {
    const keys = pickedChips(o).flatMap((c) => c.keys);
    chipPick.clear();
    return setChip(o, keys, (g) => toPen(g, t.value));
  }
  const cf = t.dataset.cf;
  if (cf) {
    const c = chipsOf(o).find((x) => `${o.id}|${x.keys[0]}` === openChip);
    if (!c) return;
    return setChip(o, c.keys, (g) => {
      if (cf === 'to') return toPen(g, t.value);
      if (cf === 'inset') return { ...g, inset: t.checked || null };
      if (cf === 'border') return { ...g, border: t.value === '' ? null : t.value === '1' };
      if (cf === 'angle' || cf === 'spacing') return { ...g, [cf]: t.value === '' ? null : +t.value };
      return { ...g, [cf]: t.value === '' ? null : t.value };
    });
  }
  if (t.dataset.ck) return setChip(o, [t.dataset.ck], (g) => toPen(g, t.value));
  const pf = t.dataset.pf;
  if (pf === 'pen' && t.value !== '~') return penPicked(o, t.value);
  if (pf && t.value !== '~') {
    return editPicked(o, (p, sh) => {
      if (pf === 'inset' || pf === 'border') return { ...p, [pf]: t.checked };
      const part = pf === 'fill' ? 'fill' : sh && sh.line ? 'fill' : 'stroke';
      if (sh && (pf === 'fill' ? !sh.fillable : !(sh.stroke || sh.line))) return p;
      const colour = sh && (part === 'stroke' ? sh.stroke : sh.fill);
      return { ...p, [part]: t.value === '' ? null : toPen(colour ? layerGroup(o, `${part} ${colour}`) : {}, t.value) };
    });
  }
  const style = t.closest('.text-style');
  if (style && t.value !== '~') {
    // every text of the style; when they are all the drawing's texts: its default, nothing apart
    const I = info(o.id), runs = textStyles(I)[+style.dataset.style].runs, v = t.value === '' ? null : t.value;
    if (runs.length === I.texts.length) return patchObj(o.id, { text: { ...o.text, [t.dataset.f]: v }, texts: {} });
    const texts = { ...o.texts };
    for (const r of runs) texts[r.index] = { ...(o.texts[r.index] || o.text), [t.dataset.f]: v };
    return patchObj(o.id, { texts });
  }
  const run = t.closest('.text-run');
  if (run && t.value !== '~') {
    const i = run.dataset.i;
    const spec = { ...(o.texts[i] || o.text), [t.dataset.f]: t.value === '' ? null : t.value };
    return patchObj(o.id, { texts: { ...o.texts, [i]: spec } });
  }
});
// Dragging X, Y, rotate or scale moves the drawing along; the server hears of it at the end
$('#object-panel').addEventListener('input', (e) => {
  const o = obj(sel);
  if (!o || !numDrag || !info(o.id)) return;
  const id = e.target.id;
  if (id === 'f-x' || id === 'f-y' || id === 'f-r') {
    o.placement = { x: +$('#f-x').value, y: +$('#f-y').value, rotate: +$('#f-r').value };
    placeObject(o);
  } else if (id === 'f-s') {
    const [w, h] = info(o.id).size, k = Math.max(0.01, +e.target.value / 100 / o.scale);
    placeObject({ ...o, placement: { ...o.placement, x: o.placement.x - (w * k - w) / 2, y: o.placement.y - (h * k - h) / 2 } }, k);
  } else return;
  $('#paths-layer').classList.add('stale');
  drawHandles();
  drawRulers();
});
// A text picked from its label: the shapes tool on it, in view, its settings open
function focusShapes(o, ids) {
  const g = $(`#design-layer g.obj[data-id="${CSS.escape(o.id)}"]`), world_ = [], screen = [];
  for (const i of ids) {
    const p = g && $(`path.shape[data-i="${i}"]`, g);
    if (!p) continue;
    const b = p.getBBox(), m = p.getScreenCTM();
    for (const [x, y] of [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]]) {
      const q = new DOMPoint(x, y).matrixTransform(m);
      screen.push(q);
      world_.push(worldPt({ clientX: q.x, clientY: q.y }));
    }
  }
  if (!world_.length) return zoomToSel();
  const { r, l, rt, t, b } = freeArea(), sx = screen.map((q) => q.x - r.left), sy = screen.map((q) => q.y - r.top);
  const seen = Math.min(...sx) > l && Math.max(...sx) < r.width - rt && Math.min(...sy) > t && Math.max(...sy) < r.height - b;
  if (seen && Math.max(Math.max(...sx) - Math.min(...sx), Math.max(...sy) - Math.min(...sy)) >= 40) return;
  const xs = world_.map((q) => q.x), ys = world_.map((q) => q.y);
  const m = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) * 0.6 + 3;
  fitTo(Math.min(...xs) - m, Math.min(...ys) - m, Math.max(...xs) + m, Math.max(...ys) + m);
}
function goToText(o, i, e) {
  shapeSel = { id: o.id, idx: new Set([i]) };
  spotHover = null;
  spotPin = { id: o.id, kind: 'text', key: String(i) };           // it stays lit, the others dim
  spotStill = { x: e.clientX, y: e.clientY };                     // the list scrolls under a pointer that stays
  setMode('shapes');
  render();
  requestAnimationFrame(() => { focusShapes(o, [i]); revealPicked(o.id, i); drawSpot(); });
}
$('#object-panel').addEventListener('input', (e) => {
  if (!e.target.matches('[data-text-find]')) return;
  const q = e.target.value.trim().toLowerCase();
  $$('.text-list .text-go', $('#object-panel')).forEach((b) => { b.hidden = !b.dataset.q.includes(q); });
});
$('#object-panel').addEventListener('click', async (e) => {
  const o = obj(sel); if (!o) return;
  const go = e.target.closest('[data-go-text]');
  if (go) return goToText(o, +go.dataset.goText, e);
  if (e.target.dataset.act === 'all-texts') { store.set('otab', 'texts'); return renderObjectPanel(); }
  const act = e.target.dataset.act, chip = e.target.closest('[data-chip]'), layer = e.target.closest('[data-layer]');
  if (e.target.dataset.img) {                   // the settings below for all its images, or one
    imageSel[o.id] = e.target.dataset.img;
    renderObjectPanel();
  } else if (act === 'img-same') {
    const images = { ...o.images };
    delete images[imageKey(o)];
    patchObj(o.id, { images });
  } else if (chip && chip.classList.contains('chip') && (e.shiftKey || e.ctrlKey || e.metaKey)) {
    pickedChips(o);                               // picked with the others: one pen for all of them
    chipPick.has(chip.dataset.chip) ? chipPick.delete(chip.dataset.chip) : chipPick.add(chip.dataset.chip);
    renderObjectPanel();
  } else if (chip && chip.classList.contains('chip')) {
    const k = `${o.id}|${chip.dataset.chip}`;
    openChip = openChip === k ? null : k;
    renderObjectPanel();
  } else if (act === 'pick-chips') {              // a layer's chips, all picked (or none again)
    pickedChips(o);
    const keys = chipsOf(o).filter((c) => c.to === layer.dataset.layer).map((c) => c.keys[0]);
    const all = keys.every((k) => chipPick.has(k));
    keys.forEach((k) => (all ? chipPick.delete(k) : chipPick.add(k)));
    renderObjectPanel();
  } else if (act === 'bulk-clear') {
    chipPick.clear();
    renderObjectPanel();
  } else if (!act && e.target.closest('.layer > .lhead, .text-style, .text-run') && !e.target.closest('button, select, input, label')) {
    const it = spotOf(e.target.closest('.layer > .lhead, .text-style, .text-run'));       // picked: its box stays
    spotPin = spotPin && spotPin.id === o.id && spotPin.kind === it.kind && spotPin.key === it.key ? null : { id: o.id, ...it };
    drawSpot();
  } else if (act === 'chip-close') {
    openChip = null;
    renderObjectPanel();
  } else if (act === 'layer-eye') {
    setLayerHidden(layer.dataset.layer, !hiddenLayers.has(layer.dataset.layer));
  } else if (act === 'all-chips') {
    const k = `${o.id}|${layer.dataset.layer}`;
    openLayers.has(k) ? openLayers.delete(k) : openLayers.add(k);
    renderObjectPanel();
  } else if (act === 'pick-layer') {
    shapeSel = { id: o.id, idx: new Set(layerShapes(o)[layer.dataset.layer] || []) };
    setMode('shapes');
    render();
  } else if (act === 'group-shapes') {
    groupPicked(o);
  } else if (act === 'ungroup-shapes') {
    ungroupPicked(o);
  } else if (act === 'unpaint-picked') {
    const shapes = { ...o.shapes };
    shapeSel.idx.forEach((i) => delete shapes[i]);
    patchObj(o.id, { shapes });
  } else if (act === 'unpick') {
    shapeSel = { id: null, idx: new Set() };
    render();
  } else if (act === 'rename-set' || act === 'ungroup-set') {
    const k = +e.target.closest('li').dataset.set, st = o.sets[k];
    if (act === 'ungroup-set') return patchObj(o.id, { sets: o.sets.filter((_, j) => j !== k) });
    const name = (prompt('The group\'s name', st.name) || '').trim();
    if (name) patchObj(o.id, { sets: o.sets.map((x, j) => (j === k ? { ...x, name } : x)) });
  } else if (e.target.closest('.sets li[data-set]')) {
    shapeSel = { id: o.id, idx: new Set(o.sets[+e.target.closest('li').dataset.set].shapes) };
    setMode('shapes');
    render();
  } else if (e.target.dataset.pcb) {
    const k = e.target.dataset.pcb, v = e.target.dataset.v;
    setPcb(o, { [k]: k === 'coats' ? +v : v });
  } else if (act === 'clad') {
    try {
      const r = await api('POST', `/api/objects/${o.id}/clad`, { w: +$('#f-cw').value, h: +$('#f-ch').value });
      setState(r.state);
      toast(`${r.id}: move it where the clad goes, the board follows. Plot its pen alone first`);
    } catch (err) { /* api() says what went wrong */ }
  } else if (act === 'clad-at') {
    try {
      const r = await api('POST', `/api/objects/${o.id}/clad`, { w: +$('#f-cw').value, h: +$('#f-ch').value, x: +$('#f-cx').value, y: +$('#f-cy').value });
      setState(r.state);
      toast(r.room < 0 ? `${o.id} doesn't fit the clad less the tape: ${(-r.room).toFixed(1)} mm short` : `${o.id} in the clad, ${r.room.toFixed(1)} mm to spare`);
    } catch (err) { /* api() says what went wrong */ }
  } else if (act === 'pcb-fit') {
    try {
      const r = await api('POST', `/api/objects/${o.id}/fit`, { copies: Math.max(1, +($('#f-copies') || {}).value || 1) });
      setState(r.state);
      toast(`${r.copies > 1 ? `${r.copies} of ${o.id}` : o.id} in the clad, ${r.room.toFixed(1)} mm to spare`);
    } catch (err) { /* api() says what went wrong */ }
  } else if (act === 'purge' || act === 'purge-off') {
    const v = [...document.querySelectorAll('[data-purge]')].map((x) => x.value);
    if (act === 'purge' && v.some((x) => x === '')) return toast('the purge box: x0 y0 x1 y1, bed mm');
    try { setState(await api('PATCH', '/api/job', { purge: act === 'purge' ? v.map(Number) : null })); } catch (err) { /* said */ }
  } else if (act === 'rot90') {
    const [w, h] = info(o.id).size, c = { x: w / 2, y: h / 2 };
    const wc = toWorld(o.placement, c), a = (o.placement.rotate + 90) % 360, r = rot(c, a);
    patchObj(o.id, { placement: { x: +(wc.x - r.x).toFixed(3), y: +(wc.y - r.y).toFixed(3), rotate: a } });
  } else if (isLocked(o) && ['fit', 'center', 'rot90'].includes(act)) {
    lockedSay(o);
  } else if (act === 'lock') {
    patchObj(o.id, { locked: !o.locked });
  } else if (act === 'fit') {
    const [x0, y0, x1, y1] = paperRect();
    const [w, h] = info(o.id).size.map((v) => v / o.scale);
    const s = 0.95 * Math.min((x1 - x0) / w, (y1 - y0) / h);
    await scaleTo(o, s, true);
  } else if (act === 'center') {
    centre(o);
  } else if (act === 'unpaint') {
    patchObj(o.id, { shapes: {} });
  } else if (act === 'unmask-all') {
    maskSel = null;
    patchObj(o.id, { masks: [] });
  } else if (act === 'mask-tool') {
    setMode('mask');
  } else if (e.target.dataset.unmask) {
    removeMask(o.id, +e.target.dataset.unmask);
  } else if (e.target.closest('.masks li')) {
    maskSel = { id: o.id, i: +e.target.closest('li').dataset.m };
    render();
  }
});

// A chip dragged onto another pen's layer: its colours go to that pen
let dragChip = null;
$('#object-panel').addEventListener('dragstart', (e) => {
  const c = e.target.closest && e.target.closest('.chip[data-chip]');
  if (!c) return;
  dragChip = c.dataset.chip;
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('text/plain', dragChip);
  setTimeout(() => $('.layers') && $('.layers').classList.add('dragging'), 0);
});
$('#object-panel').addEventListener('dragend', () => {
  dragChip = null;
  $$('.layers.dragging, .layer.over').forEach((el) => el.classList.remove('dragging', 'over'));
});
$('#object-panel').addEventListener('dragover', (e) => {
  const L = dragChip && e.target.closest('.layer');
  if (!L) return;
  e.preventDefault();
  $$('.layer.over').forEach((el) => el !== L && el.classList.remove('over'));
  L.classList.add('over');
});
$('#object-panel').addEventListener('drop', (e) => {
  const L = dragChip && e.target.closest('.layer'), o = obj(sel);
  if (!L || !o) return;
  e.preventDefault();
  const c = chipsOf(o).find((x) => x.keys[0] === dragChip);
  dragChip = null;
  const picked = chipPick.has(c && c.keys[0]) ? pickedChips(o) : c ? [c] : [];      // a picked one brings the others along
  const keys = picked.filter((x) => x.to !== L.dataset.layer).flatMap((x) => x.keys);
  if (picked.length > 1) chipPick.clear();
  if (keys.length) setChip(o, keys, (g) => toPen(g, L.dataset.layer));
});

// Chips picked together (Shift- or Ctrl-click, or a layer's *all*): one pen for all of them at once
const chipPick = new Set();     // chips' first keys, of the selected drawing
let chipPickOf = null;
function pickedChips(o) {
  if (chipPickOf !== o.id) { chipPick.clear(); chipPickOf = o.id; }
  return chipsOf(o).filter((c) => chipPick.has(c.keys[0]));
}
function bulkHtml(o) {
  const cs = pickedChips(o);
  if (!cs.length) return '';
  const n = cs.reduce((a, c) => a + c.shapes, 0), cols = cs.reduce((a, c) => a + c.colours.length, 0);
  return `<div class="bulk"><span class="grow"><b>${cs.length}</b> chip${cs.length > 1 ? 's' : ''} <span class="note">${cols} colour${cols > 1 ? 's' : ''} · ${n} shape${n > 1 ? 's' : ''}</span></span>
    <select data-bulk="to" title="Every colour picked to this pen (or drag one of them onto a layer)">${opt('', '', 'to pen…')}${pens('')}</select>
    <button class="icon" data-act="bulk-clear" title="Pick none (Esc)">✕</button></div>`;
}

// What an item of the drawing's panel stands for, on the canvas: a box round each of its shapes and
// one round them all, the rest faded. The one under the pointer; else the one picked (a chip open, an
// image of the Images tab, a text, a layer or a group clicked), while its tab is on
let spotHover = null, spotPin = null;           // {id, kind, key}
let spotStill = null;                           // {x, y}: hovering shows nothing until the pointer leaves there
const SPOT_ITEMS = '[data-go-text], .chip[data-chip], .layer[data-layer] > .lhead, button[data-img], .text-style, .text-run, li[data-set], [data-opane="images"]';
const SPOT_TAB = { chip: 'layers', layer: 'layers', image: 'images', tstyle: 'texts', text: 'texts', set: 'groups' };
function spotOf(el) {
  if (el.matches('[data-go-text]')) return { kind: 'text', key: el.dataset.goText };
  if (el.matches('.chip')) return { kind: 'chip', key: el.dataset.chip };
  if (el.matches('.lhead')) return { kind: 'layer', key: el.parentElement.dataset.layer };
  if (el.matches('[data-img]')) return { kind: 'image', key: el.dataset.img };
  if (el.matches('[data-opane]')) return { kind: 'image', key: 'all' };           // the Images tab: its pictures
  if (el.matches('.text-style')) return { kind: 'tstyle', key: el.dataset.style };
  if (el.matches('.text-run')) return { kind: 'text', key: el.dataset.i };
  return { kind: 'set', key: el.dataset.set };
}
function spotShapes(o, { kind, key }) {
  const data = geo[o.id] && geo[o.id].data;
  if (!data) return [];
  if (kind === 'chip') {
    const c = chipsOf(o).find((x) => x.keys[0] === key), keys = c ? c.keys : [key];
    return data.shapes.filter((sh) => keys.some((k) => {
      const [part, col] = k.split(' ');
      return part === 'stroke' ? sh.stroke === col : sh.fill === col && (sh.fillable || sh.line);
    })).map((sh) => sh.i);
  }
  if (kind === 'layer') return layerShapes(o)[key] || [];
  if (kind === 'image') return key === 'all' ? data.shapes.filter((sh) => sh.pic).map((sh) => sh.i) : [+key];
  if (kind === 'text') return [+key];
  if (kind === 'tstyle') return ((textStyles(info(o.id))[+key] || {}).runs || []).map((t) => t.index);
  if (kind === 'set') return ((o.sets || [])[+key] || {}).shapes || [];
  return [];
}
function pinnedSpot(o) {
  if (spotPin && spotPin.id === o.id) return spotPin;
  if (openChip && openChip.startsWith(o.id + '|')) return { kind: 'chip', key: openChip.slice(o.id.length + 1) };
  if (imageKey(o) !== 'all') return { kind: 'image', key: imageKey(o) };
  return null;
}
const SPOT_BOXES = 300;         // more shapes than this: only the box round them all
function drawSpot() {
  $$('#design-layer .spot-boxes').forEach((x) => x.remove());
  $$('#design-layer g.obj.spotting').forEach((g) => g.classList.remove('spotting'));
  $$('#design-layer path.shape.spot-on').forEach((p) => p.classList.remove('spot-on'));
  const o = sel && obj(sel);
  if (!o) return;
  const tab = store.get('otab', 'layers');
  const pin = pinnedSpot(o), sp = (spotHover && spotHover.id === o.id && spotHover) || (pin && SPOT_TAB[pin.kind] === tab ? pin : null);
  const g = sp && $(`#design-layer g.obj[data-id="${CSS.escape(o.id)}"]`);
  if (!g) return;
  const boxes = [];
  for (const i of spotShapes(o, sp)) {
    const p = $(`path.shape[data-i="${i}"]`, g);
    if (!p) continue;
    p.classList.add('spot-on');
    const b = p.getBBox();
    if (b.width || b.height) boxes.push(b);
  }
  if (!boxes.length) return;
  g.classList.add('spotting');
  const NS = 'http://www.w3.org/2000/svg', box = document.createElementNS(NS, 'g');
  box.setAttribute('class', 'spot-boxes');
  const rect = (b, cls) => {
    const r = document.createElementNS(NS, 'rect'), pad = cls === 'all' ? 0.8 : 0.3;
    r.setAttribute('x', b.x - pad); r.setAttribute('y', b.y - pad);
    r.setAttribute('width', b.width + 2 * pad); r.setAttribute('height', b.height + 2 * pad);
    r.setAttribute('class', cls);
    box.append(r);
  };
  if (boxes.length > 1 && boxes.length <= SPOT_BOXES) boxes.forEach((b) => rect(b, 'one'));
  {                               // round them all (one alone: round it)
    const x0 = Math.min(...boxes.map((b) => b.x)), y0 = Math.min(...boxes.map((b) => b.y));
    rect({ x: x0, y: y0, width: Math.max(...boxes.map((b) => b.x + b.width)) - x0, height: Math.max(...boxes.map((b) => b.y + b.height)) - y0 }, 'all');
  }
  g.append(box);
}
$('#object-panel').addEventListener('pointerover', (e) => {
  if (spotStill && Math.hypot(e.clientX - spotStill.x, e.clientY - spotStill.y) < 4) return;
  spotStill = null;
  const it = e.target.closest(SPOT_ITEMS), o = sel && obj(sel);
  const now = it && o ? { id: o.id, ...spotOf(it) } : null;
  if (JSON.stringify(now) === JSON.stringify(spotHover)) return;
  spotHover = now;
  drawSpot();
});
$('#object-panel').addEventListener('pointerleave', () => { spotHover = null; drawSpot(); });

async function scaleTo(o, s, recentre = false) {
  // Keep the middle where it is (or centre it)
  const [w, h] = info(o.id).size;
  const k = s / o.scale;
  const p = { ...o.placement };
  if (!recentre) { p.x -= (w * k - w) / 2; p.y -= (h * k - h) / 2; }
  setState(await api('PATCH', `/api/objects/${o.id}`, { scale: +s.toFixed(4), placement: p }), { slice: !recentre });
  if (recentre) centre(obj(o.id));
}
function centre(o) {
  const [x0, y0, x1, y1] = paperRect();
  const [w, h] = info(o.id).size;
  const r = o.placement.rotate * Math.PI / 180, c = Math.cos(r), s = Math.sin(r);
  // the middle of the object, placed
  const mx = c * w / 2 - s * h / 2, my = s * w / 2 + c * h / 2;
  patchObj(o.id, { placement: { ...o.placement, x: +((x0 + x1) / 2 - mx).toFixed(2), y: +((y0 + y1) / 2 - my).toFixed(2) } });
}

function renderPalette() {
  const items = Object.values(S.tools).filter((t) => t.draws !== false).map((t) => `
    <button data-to="${esc(t.id)}" class="${paintTo === t.id ? 'on' : ''}">
      <span class="swatch" style="background:${esc(t.color)}"></span>${esc(t.id)} <span class="sub">${esc(toolName(t))} ${num(t.width)}</span>
    </button>`);
  for (const [v, label] of [['mask', 'Mask (hides)'], ['skip', 'Skip'], ['reset', 'Reset']]) {
    items.push(`<button data-to="${v}" class="${paintTo === v ? 'on' : ''}">${label}</button>`);
  }
  fill($('#palette'), items.join(''));
  svg.classList.toggle('painting', mode === 'paint' && !!paintTo);
  if (!drag) hint('');
}
$('#palette').addEventListener('click', (e) => {
  const b = e.target.closest('button'); if (!b) return;
  paintTo = paintTo === b.dataset.to ? null : b.dataset.to;
  setMode(paintTo ? 'paint' : 'select');
});
for (const [id, set] of [['#paint-target', (v) => { paintTarget = v; }], ['#paint-scope', (v) => { paintScope = v; }]]) {
  $(id).addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    set(b.dataset.v);
    $$('button', $(id)).forEach((x) => x.classList.toggle('on', x === b));
    renderPalette();
  });
}
async function paintShape(id, index, scope) {
  setState(await api('POST', `/api/objects/${id}/paint`, { index, to: paintTo, target: paintTarget, scope }));
}

// --- the Cut page: which lines the knife follows -----------------------------------
// A shape's cut (its ShapePaint.cut) runs as well as whatever inks it; a contour is a drawing
// of its own (<id>-cut) whose outline a knife paints. Either shows dashed (styleObject).
const knifeOf = (to) => { const t = to && (S.tools[to] || S.tools[to.split('@')[0]]); return t && t.kind === 'knife' ? t : null; };
function cutOf(o, sh) {
  const own = (o.shapes[String(sh.i)] || {}).cut;
  if (own) return own;
  for (const part of ['stroke', 'fill']) {
    const to = target(effGroup(o, sh, part));
    if (knifeOf(to)) return to;
  }
  return null;
}
const knives = () => Object.values(S.tools).filter((t) => t.kind === 'knife' && !t.id.includes('@'));
// The knife and how it cuts, as the ribbon has them: T3@copper-tape, T3@25g, T3 (its press)
function cutTool() {
  const k = $('#cut-knife').value, how = $('#cut-how').value;
  if (!k) return null;
  if (how === 'g') return `${k}@${Math.max(1, Math.round(+$('#cut-g').value || 25))}g`;
  return how ? `${k}@${how}` : k;
}
function renderCutBar() {
  const ks = knives(), k = store.get('cutKnife', ''), how = store.get('cutHow', 'g');
  fill($('#cut-knife'), ks.length ? ks.map((t) => opt(t.id, ks.some((x) => x.id === k) ? k : ks[0].id, `${t.id} ${t.name}`)).join('')
    : '<option value="">no knife in a holder</option>');
  const mats = Object.entries(S.materials || {}).map(([key, m]) => opt(key, how, `✂ ${m.name}${m.status === 'draft' ? ' (draft)' : ''}`));
  fill($('#cut-how'), mats.join('') + opt('g', how, 'by grams') + opt('', how, 'at its press (G-code)'));
  $('#cut-g').value = store.get('cutG', 25);
  $('#cut-g').hidden = $('#cut-g-unit').hidden = $('#cut-how').value !== 'g';
  for (const b of ['#cut-outer', '#cut-clear', '#cut-contour']) $(b).disabled = !ks.length || !sel;
}
for (const [id, key] of [['#cut-knife', 'cutKnife'], ['#cut-how', 'cutHow'], ['#cut-g', 'cutG']]) {
  $(id).addEventListener('change', () => { store.set(key, $(id).value); renderCutBar(); });
}
function cutReady() {
  const to = cutTool();
  if (!to) flash('No knife in a holder: dock one with a knife tag (Tool setup), then cut');
  return to;
}
async function cutToggle(id, i) {
  const to = cutReady(); if (!to) return;
  if (sel !== id) { sel = id; store.set('sel', sel); }
  const o = obj(id), sh = geo[id] && geo[id].data && geo[id].data.shapes.find((x) => x.i === i);
  const via = o && sh && !(o.shapes[String(i)] || {}).cut && cutOf(o, sh);
  if (via) return flash(`This line is painted with ${via}: it cuts already (its colour, on the Draw page)`);
  setState((await api('POST', `/api/objects/${id}/cut`, { index: i, to })).state);
}
async function cutOuter() {
  const to = cutReady(); if (!to || !sel) return;
  const r = await api('POST', `/api/objects/${sel}/cut`, { which: 'outermost', to });
  setState(r.state);
  flash(`${r.cut.length} outline${r.cut.length === 1 ? '' : 's'} cut by ${to}: click one to uncut it`);
}
async function cutContour() {
  const to = cutReady(); if (!to || !sel) return;
  const id = sel.endsWith('-cut') && obj(sel.slice(0, -4)) ? sel.slice(0, -4) : sel;
  const r = await api('POST', `/api/objects/${id}/contour`, { to, margin: +$('#cut-margin').value || 0, holes: $('#cut-holes').checked });
  setState(r.state);
  flash(`Contour ${r.id}: ${$('#cut-margin').value} mm round ${id}, by ${to}`);
}
$('#cut-outer').addEventListener('click', cutOuter);
$('#cut-contour').addEventListener('click', cutContour);
$('#cut-clear').addEventListener('click', async () => {
  if (!sel) return;
  setState((await api('POST', `/api/objects/${sel}/cut`, { which: 'all', to: null })).state);
});
// Every cut of the job: by drawing and knife, how many lines; a click selects the drawing
function renderCuts() {
  renderCutBar();
  const rows = [];
  for (const o of [...S.job.objects].reverse()) {
    const data = geo[o.id] && geo[o.id].data, by = {};
    if (!data) continue;
    for (const sh of data.shapes) {
      const k = cutOf(o, sh);
      if (k) (by[k] = by[k] || []).push(sh.i);
    }
    for (const [k, idx] of Object.entries(by)) {
      const t = knifeOf(k), own = idx.filter((i) => (o.shapes[String(i)] || {}).cut === k).length;
      rows.push(`<li data-id="${esc(o.id)}" class="${o.id === sel ? 'on' : ''}"><span class="swatch dot" style="background:${esc((t && t.color) || '#f00')}"></span>
        <span class="name">${esc(o.id)} <span class="note">${idx.length} line${idx.length === 1 ? '' : 's'} · ${esc(k)}${own < idx.length ? ' · by colour' : ''}</span></span>
        ${own ? `<button class="small" data-act="uncut" data-to="${esc(k)}" title="Uncut these lines">uncut</button>` : ''}</li>`);
    }
  }
  fill($('#cuts'), rows.join('') || '<li class="note">No cuts yet: pick a drawing, then click its lines, Outermost (O) or Contour (U).</li>');
}
$('#cuts').addEventListener('click', async (e) => {
  const li = e.target.closest('li[data-id]'); if (!li) return;
  const b = e.target.closest('button[data-act="uncut"]');
  if (b) {
    const o = obj(li.dataset.id);
    const idx = Object.entries(o.shapes).filter(([, p]) => p.cut === b.dataset.to).map(([i]) => +i);
    return setState((await api('POST', `/api/objects/${o.id}/cut`, { indexes: idx, to: null })).state);
  }
  sel = li.dataset.id; store.set('sel', sel); render();
});

function renderOutput() {
  const st = preview && preview.stats;
  const mins = (s) => `${Math.floor(s / 60)} min ${String(Math.round(s % 60)).padStart(2, '0')} s`;
  if (!st || !st.draw_mm) {
    $('#stats').innerHTML = '<span class="note">Nothing to plot yet.</span>';
  } else {
    const tools = Object.entries(st.tools).map(([id, t]) => {
      const tool = S.tools[id] || {};
      return `<div class="tool-line"><span class="swatch" style="background:${esc(tool.color || '#222')}"></span>${esc(id)}${programHolder(id) != null ? ` → ${esc(holderT(programHolder(id)))}` : ''} ${num(t.draw_mm / 1000, 2)} m · ${t.strokes} strokes</div>`;
    }).join('');
    $('#stats').innerHTML = `<div><b>~${mins(st.time_s)}</b>${st.sheets ? ` · ${st.sheets} sheets` : ''} · ${st.tool_changes} tool change${st.tool_changes === 1 ? '' : 's'}</div>
      <div>draw ${num(st.draw_mm / 1000, 2)} m · travel ${num(st.travel_mm / 1000, 2)} m</div>${tools}`;
  }
  $('#plan').innerHTML = planHtml();
  // folded to a button over the canvas (panels.js #outbar): what it would say, in short
  const [inkNotes, hardProblems] = splitProblems(preview ? preview.problems : []), nprob = hardProblems.length;
  $('#out-sum').textContent = !st || !st.draw_mm ? '· nothing yet'
    : `· ~${mins(st.time_s)} · ${Object.keys(st.tools).length} pen${Object.keys(st.tools).length === 1 ? '' : 's'}${nprob ? ` · ⚠ ${nprob}` : ''}`;
  $('#out-sum').classList.toggle('warn', !!nprob);
  if (S) renderLayers();                  // in the order the plan has them
  const notesOpen = !!$('#problems details[open]');
  $('#problems').innerHTML = hardProblems.map((p) => `<li>${penWords(p)}</li>`).join('') + (inkNotes.length
    ? `<li class="ink-notes"><details${notesOpen ? ' open' : ''}><summary>${inkNotes.length} ink note${inkNotes.length > 1 ? 's' : ''}</summary>
      <ul>${inkNotes.map((p) => `<li>${penWords(p)}</li>`).join('')}</ul></details></li>` : '');
  for (const b of ['#upload', '#print']) {
    $(b).disabled = !st || !st.draw_mm || preview.unsafe;
    $(b).title = preview && preview.unsafe ? 'The pen would go under safe_z off the paper: see the problems' : '';
  }
  renderLive();
}

// The plot's steps before it is sent: each pen picked up (primed, probed when new), the pens swapped
// in by hand (the plot waits), with the clock. A click goes to that step in the Paths view.
const clock = (s) => `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}`;
function planHtml() {
  const plan = preview && preview.plan;
  if (!plan || !plan.length || !preview.stats || !preview.stats.draw_mm) return '';
  const m = S.machine;
  let t = 0;
  const rows = plan.map((st) => {
    const at = clock(t);
    if (st.kind === 'sheet') {
      if (st.line > 1) t += m.sheet_time || 60;
      return `<li class="sheet" data-line="${st.line}" title="${st.line > 1 ? 'The plot pauses (SHEET_NEXT): take the sheet off, put a new one on the bed, then RESUME' : 'The first sheet on the bed'}">
        <span class="when mono">${clock(t)}</span><span class="what">📄 <b>Sheet ${st.sheet}</b> of ${S.poster ? S.poster.sheets.length : '?'}${st.line > 1 ? ': a new sheet on, RESUME' : ''}</span></li>`;
    }
    if (st.kind === 'start') return `<li data-line="${st.line}"><span class="when mono">${at}</span><span class="what">Home, start</span></li>`;
    if (st.kind === 'end') return `<li data-line="${st.line}"><span class="when mono">${clock(t)}</span><span class="what">Pen away, done</span></li>`;
    const tool = S.tools[st.tool] || {};
    const sw = `<span class="swatch dot" style="background:${esc(tool.color || '#222')}"></span>`;
    if (st.kind === 'swap') {
      t += m.swap_time || 60;
      return `<li class="swap" data-line="${st.line}" title="The plot puts the pen away, moves clear and pauses. Take ${esc(st.out_name || 'the pen')} out of holder ${st.holder}, hold ${esc(tool.name)} to the reader until it beeps, put it into holder ${st.holder}: it goes on by itself">
        <span class="when mono">${at}</span><span class="what">✋ Holder ${st.holder}: ${st.out_name ? `${esc(st.out_name)} out, ` : ''}${sw}<b>${esc(tool.name)}</b> in <span class="note">(${esc(st.tool)}, scan it first)</span></span></li>`;
    }
    t += (m.toolchange_time || 0) + (st.time_s || 0);
    const extra = [st.prime && 'primed', ...(st.aliases || []).map((a) => `also ${a}`)].filter(Boolean).join(' · ');
    return `<li data-line="${st.line}" title="Picked up from holder ${st.holder}; a pen whose tag has no offsets is measured on the bed's sensor first">
      <span class="when mono">${at}</span><span class="what">${sw}<b>${esc(st.tool)}</b> ${esc(tool.name || '')} <span class="note">${num((st.draw_mm || 0) / 1000, 2)} m · ${st.strokes} strokes · ~${(st.time_s || 0) < 60 ? `${Math.round(st.time_s || 0)} s` : `${Math.round(st.time_s / 60)} min`}${extra ? ' · ' + esc(extra) : ''}</span></span></li>`;
  });
  const swaps = plan.filter((x) => x.kind === 'swap').length;
  return `<h3>Plan <span class="note">${plan.filter((x) => x.kind === 'tool').length} pens${swaps ? ` · ${swaps} swap${swaps > 1 ? 's' : ''} by hand` : ''} · ~${clock(t)}</span></h3><ol class="plan">${rows.join('')}</ol>`;
}
$('#plan').addEventListener('click', (e) => {
  const li = e.target.closest('li[data-line]');
  if (li) scrubBy(0, +li.dataset.line);
});

const MACHINE_FIELDS = [['z_touch', 'z touch'], ['z_min', 'z min'], ['z_max', 'z max'], ['z_travel', 'z travel'], ['hop_distance', 'hop under'],
  ['clearance', 'clearance'], ['feed_travel', 'travel F'], ['order_time', 'order s']];
// Rarely needed fields fold away: <details> that remember whether they were open
function more(key, label, inner, n) {
  const open = store.get('more:' + key, false);
  return `<details class="more full" data-more="${key}"${open ? ' open' : ''}><summary>${esc(label)}${n ? ` <span class="note">${n}</span>` : ''}</summary>
    <div class="form">${inner}</div></details>`;
}
document.addEventListener('toggle', (e) => {
  const d = e.target;
  if (d.matches && d.matches('details[data-more]')) store.set('more:' + d.dataset.more, d.open);
}, true);

function renderMachine() {
  const m = S.machine, over = S.job.machine_overrides;
  const beds = Object.keys(S.beds);
  const follow = store.get('followBed', true);
  fill($('#machine'), `
    <label for="m-bed">Bed</label>
    <select id="m-bed">${opt('', m.bed_id || '', 'default')}${beds.map((b) => opt(b, m.bed_id)).join('')}</select>
    <label></label><label class="check"><input type="checkbox" id="m-follow"${follow ? ' checked' : ''}> follow Klipper</label>
    <label>Paper</label><div class="mono">${m.draw_area.map((v) => num(v, 1)).join(', ')}</div>
    <label>Mesh</label><div class="mono">${esc(m.mesh || '(last loaded)')}</div>
    <label>Wipe</label><div>${wipeHtml()}</div>
    <label title="The sheet each pen purges on (lines, a circle) and draws its test mark on, after it is calibrated">Sheet</label><div>${sheetHtml()}</div>
    ${MACHINE_FIELDS.filter(([k]) => k === 'z_touch' || k in over).map(field).join('')}
    ${more('machine', 'More settings', MACHINE_FIELDS.filter(([k]) => !(k === 'z_touch' || k in over)).map(field).join(''),
      MACHINE_FIELDS.filter(([k]) => !(k === 'z_touch' || k in over)).length)}`);
  function field([k, l]) {
    return `<label for="m-${k}">${l}</label><div class="row"><input id="m-${k}" data-k="${k}" type="number" step="0.1" value="${num(m[k])}"${k in over ? ' class="changed"' : ''}>${k in over ? ` <button class="icon" data-reset="${k}" title="Back to the profile">↺</button>` : ''}</div>`;
  }
}
function wipeHtml() {
  const w = S.wipe, used = wipeUsed(), n = w ? w.nx * w.ny : 0;
  const prime = `<label class="check" title="Each pen draws a short zigzag in the bed's wipe area before it plots: the ink flows from the first line"><input type="checkbox" id="m-prime"${S.machine.prime ? ' checked' : ''}${w && w.enabled ? '' : ' disabled'}> prime each pen</label>`;
  if (!w) return `<span class="note">this bed has no wipe area</span>`;
  if (!w.enabled) return `${prime}<div class="note">switched off in beds.py until it is measured</div>`;
  return `${prime}<div class="row"><span class="note">${used < 0 ? 'Klipper doesn\'t say how full' : used >= n ? '<b>full</b>: a fresh pad' : `${used} of ${n} slots used`}</span>
    ${used > 0 ? '<button class="small" data-act="wipe-reset" title="A fresh pad is on the wipe area: the next prime goes in its first slot (LRT_WIPE RESET=1)">New pad</button>' : ''}</div>`;
}
// Said once as it fills up (the Machine panel keeps saying it), not on every poll
let sheetFullWas = null;
function noteSheetFull() {
  const sh = printer && printer.ok && printer.sheet, now = sh ? sh.full.join(' and ') : null;
  if (now && sheetFullWas !== null && now !== sheetFullWas) toast(`The sheet is full (${now}): pens go on over its first slots. Put a new sheet on, then New sheet.`, true);
  if (sh) sheetFullWas = now;
}
// The purge and test-mark sheet (Klipper's lrt_marks): full doesn't stop a pen, it goes over the first slots
function sheetHtml() {
  const sh = printer && printer.ok && printer.sheet;
  if (!sh || sh.bed !== S.machine.bed_id) return '<span class="note">Klipper doesn\'t say</span>';
  const part = ([used, n], what) => `${Math.min(used, n)} of ${n} ${what}`;
  const used = part(sh.marks, 'marks') + (sh.purge ? `, ${part(sh.purge, 'purges')}` : '');
  const reset = sh.marks[0] > 0 || (sh.purge && sh.purge[0] > 0)
    ? '<button class="small" data-act="sheet-reset" title="A new sheet is on the bed: the next pen purges and marks in its first slots (LRT_MARKS RESET=1)">New sheet</button>' : '';
  const full = sh.full.length
    ? `<div class="note warn">⚠ <b>Full</b> (${esc(sh.full.join(' and '))}): pens draw over the first slots. Put a new sheet on.</div>` : '';
  return `${full}<div class="row"><span class="note">${used}</span> ${reset}</div>`;
}
$('#machine').addEventListener('click', async (e) => {
  if (e.target.dataset.act === 'sheet-reset') {
    if (!twice('sheet-reset', e.target, 'A new sheet on the bed: start from its first slots')) return;
    await api('POST', '/api/printer/macro', { gcode: 'LRT_MARKS RESET=1' });
    setTimeout(pollPrinter, 1500);
    return;
  }
  if (e.target.dataset.act !== 'wipe-reset') return;
  if (!twice('wipe-reset', e.target, 'A fresh pad on the wipe area: start from its first slot')) return;
  await api('POST', '/api/printer/macro', { gcode: 'LRT_WIPE RESET=1' });
  setTimeout(pollPrinter, 1500);
});
$('#machine').addEventListener('change', async (e) => {
  const t = e.target;
  if (t.id === 'm-prime') return setState(await api('PATCH', '/api/job', { machine_overrides: { prime: t.checked || null } }));
  if (t.id === 'm-follow') { store.set('followBed', t.checked); return; }
  if (t.id === 'm-bed') return setState(await api('PATCH', '/api/job', { machine_overrides: { bed_id: t.value || null } }));
  if (t.dataset.k) setState(await api('PATCH', '/api/job', { machine_overrides: { [t.dataset.k]: +t.value } }));
});
$('#machine').addEventListener('click', async (e) => {
  const k = e.target.dataset.reset;
  if (k) setState(await api('PATCH', '/api/job', { machine_overrides: { [k]: null } }));
});

const TOOL_FIELDS = ['width', 'press', 'overlap', 'feed', 'z_down', 'hop', 'link', 'plunge_feed', 'wear', 'focus', 'power', 'reload_every', 'well_z', 'z_min', 'z_max', 'angle', 'bleed',
  'd', 'depth', 'passes', 'score', 'score_feed', 'avoid_cone', 'lead', 'ramp', 'overcut', 'swivel', 'dx', 'dy'];   // the last: a knife's
const KNIFE_FIELDS = ['depth', 'passes', 'score', 'feed', 'score_feed', 'd', 'swivel', 'avoid_cone', 'lead', 'ramp', 'overcut',
  'weed', 'weed_grid', 'weed_margin', 'dx', 'dy', 'width', 'z_min', 'z_max'];
// cutting by force (a material, T3@25g): grams, not a press; the band and the rest in materials.toml
const FORCE_FIELDS = ['dig_g', 'ride_g', 'dig_max', 'rides', 'ride_feed', 'dig_feed', 'seg', 'nudge', 'd', 'swivel', 'avoid_cone',
  'lead', 'ramp', 'overcut', 'weed', 'weed_grid', 'weed_margin', 'dx', 'dy'];
// A drag knife's tip from the side, cutting to the right: the shank (2 mm) on the axis, the tip d behind it,
// the edge rising at the blade's angle to the paper, the cut `depth` into it
function bladeSvg(angle, d, depth) {
  const s = 16, w = 3.6, h = 4.2, x0 = w / 2, y0 = 0.9;           // mm; the paper's top at y0 + depth over the tip
  const X = (x) => ((x + x0) * s).toFixed(1), Y = (y) => ((h - y) * s).toFixed(1);
  const tan = Math.tan(angle * Math.PI / 180), front = Math.min(h - y0 - 0.2, (1 + d) * tan);
  const tip = [-d, y0], edge = [Math.min(1, -d + front / tan), y0 + front], back = [-1, y0 + 0.35];
  const paper = y0 + Math.max(depth || 0, 0.05);
  return `<svg viewBox="0 0 ${w * s} ${h * s}" width="${w * s}" height="${h * s}" aria-hidden="true">
    <rect x="0" y="${Y(paper)}" width="${w * s}" height="${(paper) * s}" class="paper"/>
    <path d="M${X(-1)} ${Y(h)} L${X(-1)} ${Y(back[1])} L${X(tip[0])} ${Y(tip[1])} L${X(edge[0])} ${Y(edge[1])} L${X(1)} ${Y(edge[1])} L${X(1)} ${Y(h)} Z" class="steel"/>
    <path d="M${X(tip[0])} ${Y(tip[1])} L${X(edge[0])} ${Y(edge[1])}" class="edge"/>
    <path d="M${X(0)} ${Y(h)} L${X(0)} ${Y(0.1)}" class="axis"/>
    <path d="M${X(-d)} ${Y(0.35)} L${X(0)} ${Y(0.35)}" class="dim"/>
    <text x="${X(0.08)}" y="${Y(0.12)}">→</text></svg>`;
}
function bladesHtml(t, tool, d) {
  const knives = Object.entries(S.pens).filter(([, p]) => p.kind === 'knife');
  if (tool.kind !== 'knife' && (S.pens[d.pen] || {}).kind !== 'knife') return '';
  return `<h4>Blade <span class="note">by the cap's colour; the tag says which</span></h4><div class="blades">${knives.map(([k, p]) => {
    const on = k === d.pen, a = p.blade || 45, dd = p.d || 0.25;
    return `<button class="blade${on ? ' on' : ''}" data-blade="${esc(k)}" title="${esc(p.name)}: edge at ${a}° to the paper, the tip ${num(dd, 2)} mm behind the axis${on ? ' (chosen: write it to the tag)' : ''}">
      ${bladeSvg(a, dd, on ? tool.depth : p.depth)}<span>${a}° · d ${num(dd, 2)}</span></button>`;
  }).join('')}</div>`;
}
// How it draws, whatever the pen (tools.DRAW): for every tool in the Drawing panel, one
// tool's own in its tuning. Number fields, then choices.
const PEN_OWN = new Set(['feed', 'plunge_feed', 'overlap', 'link']);     // empty: each pen's own
const DRAW_NUMS = [['feed', 'speed'], ['plunge_feed', 'plunge'], ['overlap', 'overlap'], ['link', 'link'], ['angle', 'fill ∠'], ['bleed', 'bleed']];
const DRAW_CHOICES = {
  fill: [['hatch', 'hatch'], ['crosshatch', 'crosshatch'], ['concentric', 'rings'], ['none', 'no fill']],
  border: [['1', 'border'], ['0', 'no border']],
  stroke: Object.entries(STROKES),
  small: [['skip', 'leave out'], ['warn', 'warn, draw'], ['draw', 'draw']],
  dense: [['exact', 'exact'], ['merge', 'merge small']],
  overdraw: [['cut', 'cut'], ['warn', 'warn, draw'], ['draw', 'draw']],
  tone: [['solid', 'solid'], ['screen', 'screen']],
  layers: [['1', 'light under dark'], ['0', 'cut out']],
};
const BOOL_CHOICES = new Set(['border', 'layers']);
const CHOICE_LABELS = { small: 'too small', overdraw: 'over ink' };
const asChoice = (v) => (v === true ? '1' : v === false ? '0' : v ?? '');
const fromChoice = (k, v) => (v === '' ? null : BOOL_CHOICES.has(k) ? v === '1' : v);
const choiceLabel = (k, v) => (DRAW_CHOICES[k].find(([c]) => c === asChoice(v)) || [, String(v)])[1];
function choices(k, cur, dflt, attr) {
  return `<select ${attr}>${opt('', asChoice(cur), `${choiceLabel(k, dflt)} (default)`)}${DRAW_CHOICES[k].map(([v, l]) => opt(v, asChoice(cur), l)).join('')}</select>`;
}

function renderDraw() {
  const d = S.job.draw, base = S.draw;
  const nums = DRAW_NUMS.map(([k, l]) => `<label>${l}<input type="number" step="any" data-dk="${k}" value="${d[k] == null ? '' : num(d[k], 3)}"
      placeholder="${PEN_OWN.has(k) ? 'pen’s' : num(base[k], 3)}"${k in d ? ' class="changed"' : ''}></label>`).join('');
  const sels = Object.keys(DRAW_CHOICES).map((k) => `<label>${CHOICE_LABELS[k] || k}${choices(k, d[k], base[k], `data-dk="${k}"${k in d ? ' class="changed"' : ''}`)}</label>`).join('');
  const n = Object.keys(d).length;
  fill($('#drawset'), `<div class="grid">${nums}</div><div class="grid choices">${sels}</div>
    <p class="note">For every tool, whatever its pen; a tool’s tuning wins (Tools), a colour’s own fill and stroke over both.</p>
    ${n ? `<button class="icon" data-act="reset-draw" title="Back to each pen's and the defaults">↺ ${n} changed</button>` : ''}`);
}
$('#drawset').addEventListener('change', async (e) => {
  const k = e.target.dataset.dk;
  if (!k) return;
  const v = e.target.tagName === 'SELECT' ? fromChoice(k, e.target.value) : e.target.value === '' ? null : +e.target.value;
  setState(await api('PATCH', '/api/job', { draw: { [k]: v } }));
});
$('#drawset').addEventListener('click', async (e) => {
  if (e.target.dataset.act !== 'reset-draw') return;
  setState(await api('PATCH', '/api/job', { draw: Object.fromEntries(Object.keys(S.job.draw).map((k) => [k, null])) }));
});
// Each holder: what its tag says, and what the card would write to it (draft)
const drafts = {};
const penName = (key) => (S.pens[key] || {}).name || key || '';
function colourName(pen, hex) {
  const c = (S.pens[pen] || {}).colors || {};
  return Object.keys(c).find((k) => c[k].toLowerCase() === (hex || '').toLowerCase());
}
function suggestName(pen, hex) {
  const n = colourName(pen, hex);
  const short = (S.pens[pen] || {}).short || penName(pen);
  const colour = n ? ' ' + n.replace(/\b\w/g, (c) => c.toUpperCase()) : '';
  return (short + colour).length <= 20 ? (short + colour).trim() : (short.slice(0, 20 - colour.length) + colour).trim();
}
function draftOf(t, tag, tool) {
  const base = JSON.stringify(tag || null);
  if (!drafts[t] || drafts[t].base !== base) {
    // a name of its own (not what suggestName makes of its pen and colour) stays when the pen changes
    const own = !!(tag && tag.name && tag.name !== suggestName(tag.pen || '', tag.color || ''));
    drafts[t] = { base, pen: (tag && tag.pen) || '', color: (tag && tag.color) || tool.color || '#000000',
                  name: (tag && tag.name) || '', named: own };
  }
  return drafts[t];
}
// Tools as tiles: pills say how each is (its tag, uncapped, tuned); a tap on one opens its whole setup:
// the tag's pen, colour and name, and its tuning. A pen of the plan (T5 on) tunes the same way, unless a
// holder's tool draws it (then it draws as that one)
const openTiles = new Set(store.get('openTiles', []));
function tile(t, { swatch, pills, name, setup, attrs = '', cls = '' }) {
  const open = openTiles.has(t);
  return `<div class="tool tile ${cls}${open ? ' open' : ''}" data-t="${esc(t)}" ${attrs}>
    <div class="head" data-act="tile" role="button" tabindex="0" aria-expanded="${open}" title="${open ? 'Close' : 'Open'} its setup">
      ${swatch}<b>${esc(t)}</b><span class="tname" title="${esc(name)}">${esc(name)}</span><span class="chev" aria-hidden="true">▸</span>
      <div class="pills">${pills}</div></div>
    ${open ? `<div class="setup">${setup}</div>` : ''}</div>`;
}
// Its tuning (tool_overrides): the numbers of its kind, then the choices
function tuneHtml(t, tool) {
  const o = S.job.tool_overrides[t] || {};
  // with a press, z_down and hop don't count: pen-down is z_touch less it, the lift comes from it and the play
  const knife = tool.kind === 'knife';         // its own numbers only: a pen's press, fills and hops mean nothing to it
  const fields = (knife ? (tool.cut === 'force' ? FORCE_FIELDS : KNIFE_FIELDS) : TOOL_FIELDS).filter((k) => k in tool && !(tool.press != null && (k === 'z_down' || k === 'hop'))).map((k) =>
    `<label>${k.replace('_', ' ')}<input type="number" step="any" data-k="${k}" value="${tool[k] === null ? '' : num(tool[k], 3)}"${k === 'link' && tool[k] === null ? ` placeholder="${num(tool.width / 2, 3)}"` : ''}${k in o ? ' class="changed"' : ''}></label>`).join('');
  const sels = knife ? '' : Object.keys(DRAW_CHOICES).map((k) => `<label>${CHOICE_LABELS[k] || k}${choices(k, k in o ? tool[k] : null,
    k in S.job.draw ? S.job.draw[k] : S.draw[k], `data-k="${k}" data-sel="1"${k in o ? ' class="changed"' : ''}`)}</label>`).join('');
  const tuned = Object.keys(o).length;
  const how = knife && tool.cut === 'force' ? `by force${tool.material ? `: ${esc(tool.material)}` : ''}, band ${tool.band.map((g) => num(g)).join('-')} g` : `${num(tool.width)} mm`;
  return `<h4>Tuning <span class="note">${esc(tool.kind || 'pen')} ${how}${tuned ? ` · ${tuned} changed here` : ''}</span></h4>
    <div class="grid">${fields}</div><div class="grid choices">${sels}</div>${tuned ? '<button class="icon" data-act="reset" title="Back to the pen library / tools.toml">↺ undo tuning</button>' : ''}`;
}
const tunedPill = (t) => { const n = Object.keys(S.job.tool_overrides[t] || {}).length; return n ? `<span class="badge" title="Tuned for this job: ${n} setting${n > 1 ? 's' : ''}">tuned ${n}</span>` : ''; };
function renderTools() {
  const job = printer && printer.job;
  const busy = !!(job && !job.done);
  const tagsOff = !!(printer && printer.ok && printer.tags_on === false);       // TOOL_TAG_USE ON=0: no RFID
  const status = busy ? `${esc(job.what)}…` : job ? (job.error ? `⚠ ${esc(job.error)}` : `${esc(job.what)}: done`)
    : tagsOff ? 'tags off: each holder’s pen as set here' : 'reads every tool’s tag';
  const scan = !tagsOff && printer && printer.scan;
  const tagsBtn = printer && printer.ok ? `<button data-act="tags" data-on="${tagsOff ? 1 : 0}"${busy ? ' disabled' : ''} title="${tagsOff
    ? 'TOOL_TAG_USE ON=1: tags read after each pick, hand scans heard, the tags name the pens'
    : 'TOOL_TAG_USE ON=0: no RFID (no reads, no hand scans): set each holder’s pen here'}">${tagsOff ? 'Tags on' : 'Tags off'}</button>` : '';
  const dryOff = !!(printer && printer.dry_off);
  const dryBtn = printer && printer.ok ? `<button data-act="dry" data-on="${dryOff ? 1 : 0}"${busy ? ' disabled' : ''} title="${dryOff
    ? 'The dry watch is off (the pens are capped): TOOL_DRY ON=1 turns it on, every pen’s clock afresh'
    : 'The pens are capped: TOOL_DRY ON=0 turns the dry watch off (no blinking, no beeps) until they’re uncapped'}">${dryOff ? 'Pens uncapped' : 'Pens capped'}</button>` : '';
  const head = `<div class="row tools-head">${tagsOff ? '' : `<button data-act="scan"${busy ? ' disabled' : ''} title="TOOL_SCAN: each tool in turn to the tag reader">Scan holders</button>`}
    ${tagsBtn}${tagsOff ? '<span class="badge" title="TOOL_TAG_USE ON=0: no reads, no hand scans">tags off</span>' : ''}
    ${dryBtn}${dryOff ? '<span class="badge" title="TOOL_DRY ON=0: no pen is overdue, nothing blinks or beeps">dry watch off</span>' : ''}
    <span class="note">${status}</span></div>
    ${tagsOff ? '<p class="note">Put a pen in a holder, choose its pen and colour below, Set. Nothing is read or written on the tool.</p>'
    : scan ? `<div class="scan-now"><span class="swatch" style="background:${esc(scan.color || '#888')}"></span>
      <b>${esc(scan.name)}</b> scanned: into its holder, ${Math.max(0, Math.round(scan.left))} s</div>`
    : '<p class="note">Or by hand: hold a pen to the reader until it beeps, then put it into a holder within 8 s.</p>'}`;
  const cards = S.holders.map(({ t, holder, tag }) => {
    const tool = S.tools[t] || {};
    const holderPill = `<span class="badge" title="Its holder">${holder}</span>`;
    if (tool.kind === 'camera') {
      // A camera: nothing to paint or press with; it is used from the Scan tab
      return tile(t, { swatch: '<span class="swatch cam">◉</span>', name: (tag && tag.name) || tool.name || '', attrs: `data-holder="${holder}"`,
        pills: holderPill + (tag ? '<span class="badge ok" title="Its tag names a camera type">camera</span>' : '<span class="badge">not scanned</span>'),
        setup: `<p class="note mono" title="One shot, its focus height and the height it moves at (machine Z); in pens.toml">${esc(tool.pen || '')} · ${num(tool.fov[0], 1)} × ${num(tool.fov[1], 1)} mm · focus Z${num(tool.focus_z, 2)} · clear Z${num(tool.clear_z, 2)}</p>
          <p class="note">A camera tool: it takes photos from the Scan tab.</p>` });
    }
    const d = draftOf(t, tag, tool);
    const badge = tagsOff ? (tag && tag.declared ? '<span class="badge ok" title="Set here by hand">set</span>' : '<span class="badge">not set</span>')
      : !tag ? '<span class="badge">not scanned</span>'
      : tag.stale ? '<span class="badge warn" title="A hand was on this holder since: scan it again, at the reader by hand or with Scan holders">stale</span>'
      : !tag.pen ? '<span class="badge warn" title="The tag has only a name: give it a pen">name only</span>'
      : tag.by === 'hand' ? '<span class="badge ok" title="Scanned by hand at the reader, then put into this holder">scanned</span>'
      : '<span class="badge ok">tag</span>';
    const pens = '<option value="">pen…</option>' + Object.entries(S.pens).map(([k, p]) =>
      `<option value="${esc(k)}"${k === d.pen ? ' selected' : ''}>${esc(p.name)} · ${num(p.width)} mm</option>`).join('')
      + '<option value="__new">new pen type…</option>';
    const sws = Object.entries((S.pens[d.pen] || {}).colors || {}).map(([n, hex]) =>
      `<button class="sw${hex.toLowerCase() === d.color.toLowerCase() ? ' on' : ''}" data-color="${esc(hex)}" title="${esc(n)}" style="background:${esc(hex)}"></button>`).join('');
    const changed = tag ? (d.pen !== (tag.pen || '') || d.color.toLowerCase() !== (tag.color || '').toLowerCase() || d.name !== (tag.name || ''))
      : !!d.pen;
    const dry = ((printer && printer.drying) || {})[String(holder)];
    const dryBadge = dry ? `<span class="badge ${dry.stage ? 'bad' : 'warn'}" title="Out of its cap in the machine, left alone${dry.paused ? ' (in use now: the clock stands still)' : ''}; ${Math.round(dry.limit / 60)} min allowed (TOOL_DRY RESET=1 T=${holder} after priming it)">uncapped ${Math.floor(dry.uncapped / 60)} min</span>` : '';
    return tile(t, { swatch: `<span class="swatch" style="background:${esc(tool.color || '#000')}"></span>`, name: (tag && tag.name) || tool.name || '',
      attrs: `data-holder="${holder}"`, pills: holderPill + badge + dryBadge + tunedPill(t),
      setup: `${tag && !tagsOff ? `<p class="note mono">${tag.pen ? esc(penName(tag.pen)) + ' · ' : ''}${num(tool.width)} mm · dx ${num(tag.dx)} dy ${num(tag.dy)} dz ${num(tag.dz)}</p>` : ''}
      <h4>${tagsOff ? 'Pen' : 'Tag'}</h4><div class="assign">
        <select data-d="pen" title="The kind of pen (pens.toml)">${pens}</select>
        <div class="sws">${sws}<input type="color" data-d="color" value="${esc(d.color)}" title="Any colour"></div>
        <input data-d="name" maxlength="20" value="${esc(d.name)}" placeholder="${esc(suggestName(d.pen, d.color) || 'name')}" title="The tag's name, up to 20">
        <button data-act="write" class="${changed ? 'primary' : ''}"${busy || !changed ? ' disabled' : ''} title="${tagsOff
          ? `Holder ${esc(String(holder))} has this pen (nothing written on the tool)` : `Dock ${esc(t)}, write this onto its tag, put it back`}">${tagsOff ? 'Set' : 'Write to tag'}</button>
      </div>${bladesHtml(t, tool, d)}${tuneHtml(t, tool)}` });
  }).join('');
  fill($('#tools'), `${head}<div class="tiles">${cards}</div>${planPensHtml()}`);
}

// Pens of the plan (job.pens): T5 on, pens not in the dock, scanned or not. They are painted like any
// tool. When the plot is made, one a holder has (same pen, same colour) is drawn by it; the rest are
// swapped into a holder by hand mid-plot, once its own pen is done (the plot pauses for it).
const realTools = () => S.holders.map((h) => S.tools[h.t]).filter((t) => t && t.draws !== false);
function planRoute(spec) {
  return spec.use ? `use:${spec.use}` : spec.holder ? `holder:${spec.holder}` : '';
}
function planPensHtml() {
  const plan = S.job.pens || {};
  const libPens = Object.entries(S.pens).filter(([, p]) => (p.kind || 'pen') !== 'camera');
  const rows = Object.entries(plan).map(([pid, spec]) => {
    const t = S.tools[pid] || {}, lib = S.pens[spec.pen] || {};
    const autoSays = t.alias ? `auto: ${t.alias} has it` : 'auto: swapped in (see the plan)';
    const routes = opt('', planRoute(spec), autoSays)
      + realTools().map((r) => opt(`use:${r.id}`, planRoute(spec), `drawn by ${r.id} ${r.name}, as it is`)).join('')
      + S.holders.map((h) => opt(`holder:${h.holder}`, planRoute(spec), `swapped into holder ${h.holder} (${h.t}'s)`)).join('');
    const sws = Object.entries(lib.colors || {}).map(([n, hex]) =>
      `<button class="sw${hex.toLowerCase() === spec.color.toLowerCase() ? ' on' : ''}" data-pcolor="${esc(hex)}" title="${esc(n)}" style="background:${esc(hex)}"></button>`).join('');
    const state = t.alias ? `<span class="badge ok" title="A holder has this pen in this colour: it draws it, no swap">in ${esc(t.alias)}</span>`
      : `<span class="badge warn" title="Not in the dock: the plot pauses for it to be swapped into a holder">swap</span>`;
    const tune = t.alias ? `<p class="note">${esc(t.alias)} draws it, as it is: its tuning is ${esc(t.alias)}'s.</p>` : t.id ? tuneHtml(pid, t) : '';
    return tile(pid, { swatch: `<span class="swatch" style="background:${esc(spec.color)}"></span>`, name: t.name || '', cls: 'plan-pen',
      attrs: `data-pid="${esc(pid)}"`, pills: `<span class="badge" title="A pen of the plan: not a holder's">plan</span>${state}${t.alias ? '' : tunedPill(pid)}`,
      setup: `<h4>Pen</h4><div class="assign">
        <select data-pp="pen" title="The kind of pen (pens.toml)">${opt('', spec.pen || '', 'pen…')}${libPens.map(([k, p]) => opt(k, spec.pen || '', `${p.name} · ${num(p.width)} mm`)).join('')}</select>
        <div class="sws">${sws}<input type="color" data-pp="color" value="${esc(spec.color)}" title="Any colour"></div>
        <select data-pp="route" title="Where it comes from when the plot is made">${routes}</select>
        <label class="check" title="Measure it on the bed's sensor once it is in, whatever its tag says (a pen whose tag has no offsets always is)"><input type="checkbox" data-pp="calibrate"${spec.calibrate ? ' checked' : ''}> probe it</label>
        <button data-act="unplan" class="danger" title="Remove this pen from the plan (its colours go back to the holders' pens)">Remove from the plan</button>
      </div>${tune}` });
  }).join('');
  return `<h3 class="plan-head" title="Pens the plot is planned with that are not in the dock (T5 on): paint with them like any tool. A pen a holder has is drawn by it; the others are swapped in by hand mid-plot, the plot waits">Pens for the plan</h3>
    ${rows ? `<div class="tiles">${rows}</div>` : '<p class="note">More pens than holders, or pens not scanned yet: add them here and paint with them.</p>'}
    <button data-act="plan-add" title="A pen for the plan: T${S.holders.length + Object.keys(S.job.pens || {}).length} on">+ Pen</button>`;
}
async function patchPlan(pid, spec) {
  setState(await api('PATCH', '/api/job', { pens: { [pid]: spec } }));
}
function redraft(t, update) {
  const d = drafts[t];
  Object.assign(d, update);
  if (!d.named) d.name = suggestName(d.pen, d.color);
  renderTools();
}
$('#tools').addEventListener('change', async (e) => {
  const pp = e.target.dataset.pp, pcard = e.target.closest('.plan-pen');
  if (pp && pcard) {
    const pid = pcard.dataset.pid, v = e.target.value, spec = S.job.pens[pid];
    if (pp === 'pen') {
      const cols = Object.values((S.pens[v] || {}).colors || {});
      return patchPlan(pid, { pen: v || null, color: cols.map((c) => c.toLowerCase()).includes(spec.color.toLowerCase()) ? spec.color : (cols[0] || spec.color) });
    }
    if (pp === 'color') return patchPlan(pid, { color: v });
    if (pp === 'calibrate') return patchPlan(pid, { calibrate: e.target.checked });
    if (pp === 'route') {
      const [k, x] = v.split(':');
      return patchPlan(pid, { use: k === 'use' ? x : null, holder: k === 'holder' ? +x : null });
    }
    return;
  }
  const el = e.target, card = el.closest('.tool'); if (!card) return;
  const t = card.dataset.t;
  if (el.dataset.d === 'pen' && el.value === '__new') {
    el.value = drafts[t].pen;
    return editPen(null);
  }
  if (el.dataset.d === 'pen') {
    const colors = Object.values((S.pens[el.value] || {}).colors || {});
    const d = drafts[t];
    return redraft(t, { pen: el.value, color: colors.map((c) => c.toLowerCase()).includes(d.color.toLowerCase()) ? d.color : (colors[0] || d.color) });
  }
  if (el.dataset.d === 'color') return redraft(t, { color: el.value });
  if (el.dataset.d === 'name') { Object.assign(drafts[t], { name: el.value.trim(), named: !!el.value.trim() }); return renderTools(); }
  if (!el.dataset.k) return;
  const v = el.dataset.sel ? fromChoice(el.dataset.k, el.value) : el.value === '' ? null : +el.value;
  setState(await api('PATCH', '/api/job', { tool_overrides: { [t]: { [el.dataset.k]: v } } }));
});
function toggleTile(t) {
  openTiles.has(t) ? openTiles.delete(t) : openTiles.add(t);
  store.set('openTiles', [...openTiles]);
  renderTools();
}
$('#tools').addEventListener('keydown', (e) => {
  const h = e.target.closest('.tile > .head');
  if (h && e.target === h && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); toggleTile(h.parentElement.dataset.t); }
});
$('#tools').addEventListener('click', async (e) => {
  const el = e.target;
  const th = el.closest('.tile > .head');
  if (th && !el.closest('button, input, select, a, label')) return toggleTile(th.parentElement.dataset.t);
  const pcard = el.closest('.plan-pen');
  if (el.dataset.act === 'plan-add') {
    const used = new Set([...Object.keys(S.tools), ...Object.keys(S.job.pens || {})]);
    let n = S.holders.length;
    while (used.has(`T${n}`)) n++;
    const [key, pen] = Object.entries(S.pens).find(([, p]) => (p.kind || 'pen') !== 'camera') || [null, {}];
    const taken = new Set(Object.values(S.tools).map((t) => (t.color || '').toLowerCase()));
    const color = Object.values(pen.colors || {}).find((c) => !taken.has(c.toLowerCase())) || '#000000';
    await patchPlan(`T${n}`, { pen: key, color });
    return toast(`T${n}: paint with it like any tool (Shift+${n < 10 ? n : '…'})`);
  }
  if (pcard) {
    const pid = pcard.dataset.pid;
    if (el.dataset.pcolor) return patchPlan(pid, { color: el.dataset.pcolor });
    if (el.dataset.act === 'unplan' && twice(`unplan-${pid}`, el, `Remove ${pid} from the plan`)) return patchPlan(pid, null);
    if (el.dataset.act !== 'reset') return;
  }
  if (el.dataset.act === 'tags' || el.dataset.act === 'dry') {
    const gcode = el.dataset.act === 'tags' ? `TOOL_TAG_USE ON=${el.dataset.on}` : `TOOL_DRY ON=${el.dataset.on}`;
    printer = { ...(printer || {}), job: (await api('POST', '/api/printer/macro', { gcode })).job };
    toast(`${gcode} sent`);
    renderTools(); watchJob();
    return;
  }
  if (el.dataset.act === 'scan') {
    if (!twice('scan-tags', el, 'Take each tool to the tag reader in turn and read its tag')) return;
    printer = { ...(printer || {}), job: (await api('POST', '/api/scan', {})).job };
    renderTools(); watchJob();
    return;
  }
  const card = el.closest('.tool'); if (!card) return;
  const t = card.dataset.t;
  if (el.dataset.color) return redraft(t, { color: el.dataset.color });
  const bl = el.closest('[data-blade]');
  if (bl) return redraft(t, { pen: bl.dataset.blade });
  if (el.dataset.act === 'write' && printer && printer.tags_on === false) {      // tags off: the rack, no tag
    const d = drafts[t], holder = card.dataset.holder;
    setState(await api('PUT', `/api/rack/${holder}`, { pen: d.pen, color: d.color, name: d.name || suggestName(d.pen, d.color) }));
    toast(`Holder ${holder}: ${penName(d.pen) || d.pen} set`);
    renderTools();
  } else if (el.dataset.act === 'write') {
    const d = drafts[t], holder = card.dataset.holder;
    const what = [d.pen && penName(d.pen), colourName(d.pen, d.color) || d.color, d.name && `"${d.name}"`].filter(Boolean).join(', ');
    if (!twice(`write-${holder}`, el, `Dock ${t} (holder ${holder}), write ${what} onto its tag, and put it back`)) return;
    const r = await api('POST', `/api/holders/${holder}/tag`, { pen: d.pen, color: d.color, name: d.name || suggestName(d.pen, d.color) });
    printer = { ...(printer || {}), job: r.job };
    renderTools(); watchJob();
  } else if (el.dataset.act === 'reset') {
    const keys = Object.fromEntries(Object.keys(S.job.tool_overrides[t] || {}).map((k) => [k, null]));
    setState(await api('PATCH', '/api/job', { tool_overrides: { [t]: keys } }));
  }
});
let jobTimer = null;
function watchJob() {
  clearTimeout(jobTimer);
  jobTimer = setTimeout(async () => {
    await pollPrinter();
    const job = printer && printer.job;
    if (job && !job.done) watchJob();
  }, 2000);
}

function renderFonts() {
  fill($('#fonts'), S.fonts.map((f) => `
    <li><span class="name" title="${esc(f.file)}">${esc(f.family)} <span class="note">${esc(f.style)} · ${f.kind === 'line' ? 'line' : 'source'}</span></span>
    <button class="icon" data-del="${esc(f.file)}" title="Remove">✕</button></li>`).join('') || '<li class="note">No fonts uploaded: texts use line fonts.</li>');
}
$('#fonts').addEventListener('click', async (e) => {
  const f = e.target.dataset.del;
  if (f && twice(`font-${f}`, e.target, `Remove the font ${f}`)) setState(await api('DELETE', `/api/fonts/${encodeURIComponent(f)}`));
});
// Many at once, in batches of up to FONT_BATCH files or bytes: the drawings update once, at the end
const FONT_BATCH = [60, 24e6];
async function uploadFonts(files) {
  const batches = [[]];
  let bytes = 0;
  for (const f of files) {
    const b = batches[batches.length - 1];
    if (b.length && (b.length >= FONT_BATCH[0] || bytes + f.size > FONT_BATCH[1])) { batches.push([]); bytes = 0; }
    batches[batches.length - 1].push(f);
    bytes += f.size;
  }
  const added = [], bad = [];
  let state = null;
  const done = working(`Uploading ${files.length} font${files.length > 1 ? 's' : ''}…`);
  try {
    for (const b of batches) {
      if (files.length > b.length) working(`Uploading fonts… ${added.length + bad.length} of ${files.length}`);
      const fd = new FormData();
      for (const f of b) fd.append('files', f);
      const r = await api('POST', '/api/fonts', fd).catch(() => null);
      if (!r) { bad.push(...b.map((f) => f.name)); continue; }
      added.push(...r.fonts);
      bad.push(...r.bad);
      state = r.state;
    }
  } finally { done(); }
  if (state) setState(state);
  const one = added.length === 1 ? `${added[0].family} ${added[0].style}: ${added[0].kind === 'line' ? 'line font' : 'source font'}` : `${added.length} fonts added`;
  if (added.length || !bad.length) toast(one + (bad.length ? ` · ${bad.length} not added: ${bad.slice(0, 3).join('; ')}${bad.length > 3 ? '…' : ''}` : ''), !!bad.length);
}
$('#font-input').addEventListener('change', (e) => { uploadFonts([...e.target.files]); e.target.value = ''; });

// --- pen library (pens.toml) ---------------------------------------------------
// The kinds of pen a tag can name. The key goes on the tags: set once, never renamed.
let penEdit = null;             // {key, isNew, spec} being edited
const PEN_FIRST = ['width', 'press', 'press_max', 'feed', 'overlap'];
function editPen(key) {
  const spec = key ? JSON.parse(JSON.stringify(S.pens[key])) : { name: '', short: '', width: 0.3, colors: { black: '#1b1b1b' } };
  penEdit = { key: key || '', isNew: !key, spec, colors: Object.entries(spec.colors || {}) };
  renderPens();
  $('#pens').scrollIntoView({ block: 'nearest' });
  const first = $(key ? '#pens [data-p=name]' : '#pens [data-p=key]');
  if (first) first.focus();
}
function penFields(kind) {
  const fields = Object.keys((S.kinds || {})[kind] || (S.kinds || {}).pen || {});
  return [...PEN_FIRST.filter((f) => fields.includes(f)), ...fields.filter((f) => !PEN_FIRST.includes(f))];
}
function renderPens() {
  const users = (key) => S.holders.filter((h) => h.tag && h.tag.pen === key).map((h) => h.holder);
  const list = Object.entries(S.pens).map(([k, p]) => {
    const sws = Object.values(p.colors || {}).slice(0, 8).map((c) => `<span class="dot" style="background:${esc(c)}"></span>`).join('');
    const on = users(k);
    return `<li data-pen="${esc(k)}" class="${penEdit && penEdit.key === k ? 'on' : ''}">
      <span class="name">${esc(p.name)} <span class="note">${num(p.width)} mm${p.kind && p.kind !== 'pen' ? ' · ' + esc(p.kind) : ''}${on.length ? ' · in ' + on.join(', ') : ''}</span></span>
      <span class="dots">${sws}</span><span class="note mono">${esc(k)}</span></li>`;
  }).join('');
  let editor = '';
  if (penEdit) {
    const sp = penEdit.spec, kind = sp.kind || 'pen', defaults = (S.kinds || {})[kind] || {};
    const fields = penFields(kind).map((f) => {
      const d = defaults[f];
      return `<label>${f.replace('_', ' ')}<input type="number" step="any" data-pf="${f}" value="${sp[f] ?? ''}" placeholder="${d === null || d === undefined ? 'machine' : num(d, 3)}"></label>`;
    }).join('');
    const colors = penEdit.colors.map(([n, c], i) => `<div class="row pen-colour" data-i="${i}">
        <input type="color" data-c="hex" value="${esc(c)}"><input data-c="name" value="${esc(n)}" placeholder="colour name">
        <button class="icon" data-act="uncolour" title="Remove">✕</button></div>`).join('');
    editor = `<div class="pen-edit">
      <div class="form">
        <label>Key</label><input data-p="key" maxlength="8" value="${esc(penEdit.key)}"${penEdit.isNew ? '' : ' disabled'} placeholder="eg. uni-01" title="Goes on the tags: up to 8 of a-z 0-9 - _ . , never renamed">
        <label>Name</label><input data-p="name" value="${esc(sp.name || '')}" placeholder="Uni Pin 0.1">
        <label>Short</label><input data-p="short" maxlength="20" value="${esc(sp.short || '')}" placeholder="for tag names, ≤ 20" title="How tags name it, with the colour: up to 20 characters">
        <label>Uncapped</label><input data-p="dry" type="number" min="1" value="${esc(sp.dry ?? '')}" placeholder="10 min (the dock's default)" title="Minutes it may stay out of its cap in the machine before the dock goes red and beeps; the clock stops while the pens are in use">
        <label>Kind</label><select data-p="kind">${Object.keys(S.kinds || { pen: 1 }).map((k) => opt(k, kind)).join('')}</select>
      </div>
      <div class="grid">${fields}</div>
      <h3>Colours</h3>${colors}
      <button class="icon" data-act="colour">+ colour</button>
      <div class="buttons"><button class="primary" data-act="save-pen">${penEdit.isNew ? 'Add pen' : 'Save'}</button>
        <button data-act="cancel-pen">Cancel</button>
        ${penEdit.isNew ? '' : '<button data-act="delete-pen" class="danger">Delete</button>'}</div>
    </div>`;
  }
  fill($('#pens'), `<ul class="list">${list}</ul>${editor}${penEdit && penEdit.isNew ? '' : '<button data-act="new-pen">+ New pen type</button>'}`);
}
// The draft follows what is typed, without a redraw: the caret stays
$('#pens').addEventListener('input', (e) => {
  if (!penEdit) return;
  const t = e.target;
  if (t.dataset.p === 'key') penEdit.key = t.value.trim().toLowerCase();
  else if (t.dataset.p === 'dry') penEdit.spec.dry = t.value === '' ? undefined : +t.value;
  else if (t.dataset.p && t.dataset.p !== 'kind') penEdit.spec[t.dataset.p] = t.value;
  else if (t.dataset.pf) penEdit.spec[t.dataset.pf] = t.value === '' ? undefined : +t.value;
  else if (t.dataset.c) {
    const i = +t.closest('.pen-colour').dataset.i;
    penEdit.colors[i][t.dataset.c === 'hex' ? 1 : 0] = t.value;
  }
});
$('#pens').addEventListener('change', (e) => {
  if (penEdit && e.target.dataset.p === 'kind') {
    penEdit.spec.kind = e.target.value;
    const keep = new Set(penFields(e.target.value));
    for (const f of Object.keys(penEdit.spec)) if (!['name', 'short', 'kind', 'colors'].includes(f) && !keep.has(f)) delete penEdit.spec[f];
    renderPens();
  }
});
$('#pens').addEventListener('click', async (e) => {
  const t = e.target;
  const li = t.closest('li[data-pen]');
  if (li) return editPen(li.dataset.pen);
  const act = t.dataset.act;
  if (act === 'new-pen') return editPen(null);
  if (!penEdit) return;
  if (act === 'colour') { penEdit.colors.push(['', '#000000']); renderPens(); }
  else if (act === 'uncolour') { penEdit.colors.splice(+t.closest('.pen-colour').dataset.i, 1); renderPens(); }
  else if (act === 'cancel-pen') { penEdit = null; renderPens(); }
  else if (act === 'save-pen') {
    const spec = {};
    for (const [k, v] of Object.entries(penEdit.spec)) {
      if (k === 'colors' || v === undefined || v === '' || (typeof v === 'number' && Number.isNaN(v))) continue;
      spec[k] = typeof v === 'string' ? v.trim() : v;
    }
    spec.colors = Object.fromEntries(penEdit.colors.filter(([n]) => n.trim()).map(([n, c]) => [n.trim(), c]));
    const key = penEdit.key;
    const st = await api('PUT', `/api/pens/${encodeURIComponent(key)}`, spec);
    penEdit = null;
    setState(st);
    toast(`Pen ${key} saved`);
  } else if (act === 'delete-pen') {
    const key = penEdit.key;
    const on = S.holders.filter((h) => h.tag && h.tag.pen === key).map((h) => h.holder);
    if (!twice(`pen-${key}`, e.target, `Delete the pen ${key} from the library${on.length ? ` (holders ${on.join(', ')} have it on their tags: they fall back to tools.toml)` : ''}`)) return;
    const st = await api('DELETE', `/api/pens/${encodeURIComponent(key)}`);
    penEdit = null;
    setState(st);
    toast(`Pen ${key} deleted`);
  }
});

// --- number fields: drag sideways ------------------------------------------------
// Press and drag a number field left or right to change it, Shift finer, Ctrl coarser;
// a click without moving types into it. `input` events while dragging, one `change` at the end.
const DRAG_STEP = {
  'f-x': 0.5, 'f-y': 0.5, 'f-r': 1, 'f-s': 1, angle: 5, spacing: 0.01,
  z_min: 0.05, z_max: 0.1, z_travel: 0.1, hop_distance: 1, clearance: 0.1, feed_travel: 100, order_time: 0.05,
  dry: 5, width: 0.01, press: 0.02, press_max: 0.02, z_touch: 0.05, overlap: 0.05, feed: 100, z_down: 0.05, hop: 0.05, link: 0.01, plunge_feed: 50, wear: 0.005,
  focus: 0.1, power: 5, reload_every: 10, well_z: 0.05, dips: 1, bleed: 0.05,
};
const NON_NEGATIVE = new Set(['press', 'press_max', 'f-s', 'spacing', 'hop_distance', 'clearance', 'feed_travel', 'order_time', 'width', 'overlap',
  'feed', 'link', 'plunge_feed', 'wear', 'power', 'reload_every', 'dips', 'bleed']);
const PX_PER_STEP = 6;
let numDrag = null;
const fieldOf = (input) => input.dataset.k || input.dataset.dk || input.dataset.f || input.dataset.pf || input.id;
function dragStep(input) {
  const s = DRAG_STEP[fieldOf(input)];
  if (s) return s;
  if (input.step && input.step !== 'any' && +input.step > 0) return +input.step;
  const v = Math.abs(parseFloat(input.value) || parseFloat(input.placeholder) || 0);
  return v ? Math.max(0.01, 10 ** Math.floor(Math.log10(v)) / 10) : 0.01;
}
const decimals = (step) => Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
document.addEventListener('pointerdown', (e) => {
  const label = e.pointerType === 'mouse' && e.target.closest && e.target.closest('label');
  const next = label && label.nextElementSibling;
  const input = label && (label.querySelector('input[type=number]') || (next && next.matches('input[type=number]') ? next : null));
  if (!input || e.target === input || e.button !== 0 || input.disabled || document.activeElement === input) return;
  e.preventDefault();         // no focus, no text selection: it may be a drag
  const v0 = parseFloat(input.value);
  numDrag = { input, lastX: e.clientX, x0: e.clientX, start: input.value, value: Number.isNaN(v0) ? (parseFloat(input.placeholder) || 0) : v0, moved: false };
  try { input.setPointerCapture(e.pointerId); } catch { /* not a real pointer */ }
});
document.addEventListener('pointermove', (e) => {
  const d = numDrag;
  if (!d) return;
  if (!d.moved && Math.abs(e.clientX - d.x0) < 3) return;
  d.moved = true;
  document.body.classList.add('num-dragging');
  const step = dragStep(d.input) * (e.shiftKey ? 0.1 : (e.ctrlKey || e.metaKey) ? 10 : 1);
  d.value += (e.clientX - d.lastX) / PX_PER_STEP * step;
  d.lastX = e.clientX;
  let v = Math.round(d.value / step) * step;
  const min = d.input.min !== '' ? +d.input.min : NON_NEGATIVE.has(fieldOf(d.input)) ? 0 : -Infinity;
  const max = d.input.max !== '' ? +d.input.max : Infinity;
  v = Math.min(max, Math.max(min, v));
  const text = String(+v.toFixed(decimals(step)));
  if (d.input.value !== text) {
    d.input.value = text;
    d.input.dispatchEvent(new Event('input', { bubbles: true }));
  }
});
function endNumDrag() {
  const d = numDrag;
  if (!d) return;
  numDrag = null;
  document.body.classList.remove('num-dragging');
  if (d.moved) {
    if (d.input.value !== d.start) d.input.dispatchEvent(new Event('change', { bubbles: true }));
  } else {
    d.input.focus();
    d.input.select();
  }
  setTimeout(flushLater, 0);
}
document.addEventListener('pointerup', endNumDrag);
document.addEventListener('pointercancel', endNumDrag);

// --- printer ----------------------------------------------------------------
let printer = null;
let lastJob = null;
async function pollPrinter() {
  const before = printer && printer.job;
  try { printer = await api('GET', '/api/printer'); } catch { printer = { ok: false, error: 'server', job: before }; }
  const job = printer.job;
  if (job && job.done && lastJob && !lastJob.done && job.started === lastJob.started) {
    toast(job.error ? `${job.what}: ${job.error}` : `${job.what}: done`, !!job.error);
  }
  lastJob = job;
  if (job && job.live && job.paused && !(before && before.paused)) toast(`Live plot waits: ${job.paused}`);
  renderLive();
  if (printer.tools_changed) { setState(await api('GET', '/api/state'), { quiet: true }); loadMacros(); }
  else if (S) quietly(renderTools);
  const pill = $('#printer-pill');
  if (!printer.ok) {
    pill.textContent = 'printer offline'; pill.className = 'pill bad'; pill.title = printer.error || '';
  } else {
    const st = printer.state || '?';
    const pct = printer.progress && st === 'printing' ? ` ${Math.round(printer.progress * 100)}%` : '';
    pill.textContent = st + pct;
    pill.className = 'pill ' + (st === 'printing' ? 'busy' : st === 'error' ? 'bad' : 'ok');
    pill.title = printer.url;
    const bed = printer.bed && printer.bed !== 'NONE' ? printer.bed : '';
    if (store.get('followBed', true) && S && printer.bed != null && bed !== (S.machine.bed_id || '')
        && (bed === '' || bed in S.beds)) {
      setState(await api('PATCH', '/api/job', { machine_overrides: { bed_id: bed || null } }), { quiet: true });
      toast(`Bed from Klipper: ${bed || 'none'}`);
    }
  }
  quietly(renderPrinter);
  quietly(renderMacros);
  quietly(renderLive);
  renderSwap();
  noteSheetFull();
  if (S) { renderBed(); quietly(renderMachine); }
  if (printer.ok && macros && !macros.checked) loadMacros();      // Klipper is back: which it has
  onPrinter();
}
// A pen swapped in by hand mid-plot: what the paused plot waits for
let swapWas = null;
function renderSwap() {
  const sw = printer && printer.ok && printer.swap, el = $('#swap-now');
  el.hidden = !sw;
  if (!sw) { swapWas = null; return; }
  el.innerHTML = `✋ <b>Holder ${sw.holder}</b>: hold <b>${esc(sw.name)}</b> to the reader until it beeps, then put it into holder ${sw.holder}. The plot goes on by itself${sw.calibrate ? ' (and measures it first)' : ''}.`;
  if (swapWas !== sw.since) { swapWas = sw.since; toast(`Swap: ${sw.name} into holder ${sw.holder}`); }
}
function renderPrinter() {
  const p = printer;
  if (!p) return;
  fill($('#printer'), p.ok ? `
    <label>State</label><div>${esc(p.state)}${p.file ? ' · ' + esc(p.file) : ''}</div>
    <label>Bed</label><div>${esc(p.bed ?? '?')}</div>
    <label>Tools home</label><div>${p.occupied ? esc(p.occupied.join(', ')) || 'none' : '?'}</div>
    <label>Homed</label><div>${esc(p.homed || 'no')}</div>
    <label>At</label><div class="mono note">${esc(p.url)}</div>`
    : `<div class="full note" title="${esc(p.error || '')}">Can't reach Moonraker at <span class="mono">${esc(p.url || '?')}</span>${
      /refused/i.test(p.error || '') ? ': nothing answers there' : /timed? ?out/i.test(p.error || '') ? ': it doesn\'t answer in time' : ''}.</div>`);
}
// Klipper's useful macros as buttons (the machine profile's, those Klipper has, one per holder)
let macros = null;
async function loadMacros() {
  try { macros = await api('GET', '/api/printer/macros'); } catch { macros = null; }
  renderMacros();
}
function renderMacros() {
  const el = $('#macros');
  if (!macros || !macros.macros.length) { fill(el, ''); return; }
  const job = printer && printer.job;
  const busy = !!(job && !job.done) || !!(printer && ['printing', 'paused'].includes(printer.state));
  const groups = {};
  for (const m of macros.macros) (groups[m.group] = groups[m.group] || []).push(m);
  fill(el, Object.entries(groups).map(([g, ms]) => `<div class="mgroup"><span class="mlabel">${esc(g)}</span>
      <div class="mbuttons">${ms.map((m) => `<button data-gcode="${esc(m.gcode)}" title="${esc((m.title ? m.title + ' · ' : '') + m.gcode)}"${busy ? ' disabled' : ''}>${m.color
        ? `<span class="swatch dot" style="background:${esc(m.color)}"></span>` : ''}${esc(m.label)}</button>`).join('')}</div></div>`).join('')
    + (busy && job && !job.done ? `<p class="note">${esc(job.what)}…</p>` : '')
    + (macros.checked ? '' : '<p class="note">Klipper didn’t answer: not every one of these may be there.</p>'));
}
$('#macros').addEventListener('click', async (e) => {
  const b = e.target.closest('button[data-gcode]');
  if (!b) return;
  const m = macros.macros.find((x) => x.gcode === b.dataset.gcode);
  if (m.confirm && !twice(`macro-${m.gcode}`, b, `${m.label}: send ${m.gcode} to Klipper (the machine moves)`)) return;
  const r = await api('POST', '/api/printer/macro', { gcode: m.gcode });
  printer = { ...(printer || {}), job: r.job };
  toast(`${m.gcode} sent`);
  renderMacros(); renderTools(); watchJob();
});

async function send(start) {
  if (start && !twice('print', $('#print'), 'Send this plot to Klipper and start it')) return;
  const r = await api('POST', '/api/printer/upload', { start });
  toast(`${r.file} ${start ? 'sent, plotting' : 'uploaded'}`);
  pollPrinter();
}
$('#upload').addEventListener('click', () => send(false));
$('#print').addEventListener('click', () => send(true));

// --- files: drop on the bed -----------------------------------------------------
// While a drawing goes up and is read: says so (the bigger ones take seconds), with how much is sent
function postFile(url, fd, progress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open('POST', url);
    x.upload.onprogress = (e) => { if (e.lengthComputable) progress(e.loaded / e.total); };
    x.upload.onload = () => progress(1);
    x.onload = () => {
      let j = null;
      try { j = JSON.parse(x.responseText); } catch { /* not json */ }
      if (x.status >= 200 && x.status < 300 && j) return resolve(j);
      const msg = (j && typeof j.detail === 'string' && j.detail) || `${x.status} ${x.statusText}` + (x.status === 413 ? ': too big for the server (or the proxy before it)' : '');
      toast(msg, true);
      reject(new Error(msg));
    };
    x.onerror = () => { toast(`${url}: the server can't be reached`, true); reject(new Error('network')); };
    x.send(fd);
  });
}
const mb = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);
// KiCad (plot/kicad.py, kicad-cli on the server): a schematic, a board, or a project as a .zip (a
// schematic's sub-sheets). Asked first: a board's layers and whether it is seen from below, a
// schematic's drawing sheet
const isKicad = (f) => /\.(kicad_sch|kicad_pcb|zip)$/i.test(f.name);
const KICAD_LAYERS = ['F.Cu', 'B.Cu', 'F.Silkscreen', 'B.Silkscreen', 'F.Mask', 'B.Mask', 'F.Fab', 'B.Fab',
  'F.Courtyard', 'B.Courtyard', 'Edge.Cuts', 'User.Drawings', 'User.Comments'];
function askKicad(f) {
  return new Promise((done) => {
    const el = $('#image-ask'), board = /\.kicad_pcb$/i.test(f.name), sch = /\.kicad_sch$/i.test(f.name), zip = /\.zip$/i.test(f.name);
    const was = store.get('kicadLayers', ['F.Cu', 'Edge.Cuts']);
    el.innerHTML = `<div class="card kicad-ask"><h2>${esc(f.name)}</h2>
      <p>${zip ? 'A KiCad project: its root schematic (the one its .kicad_pro names), or its one board.' : board ? 'A KiCad board: the layers asked for, as one drawing, each layer a colour of its own (a pen each).'
        : 'A KiCad schematic: a drawing for each of its sheets, wires, symbols and text each a colour of their own (a pen each).'}</p>
      ${board || zip ? `<h3>Board layers</h3><div class="row wrap">${KICAD_LAYERS.map((l) => `<label class="check"><input type="checkbox" data-layer="${l}"${was.includes(l) ? ' checked' : ''}> ${l}</label>`).join('')}</div>
        <label class="check" title="The board seen from below: for its B. layers, the way they sit on the copper"><input type="checkbox" id="k-mirror"> mirrored (seen from below)</label>
        <label class="check" title="PCB mode: at its real size, each pen's copper filled to its edge, nothing too small left out (marker resist)"><input type="checkbox" id="k-pcb"${store.get('kicadPcb', true) ? ' checked' : ''}> as copper (PCB mode, real size)</label>` : ''}
      ${sch || zip ? `<label class="check" title="The page's frame and title block too"><input type="checkbox" id="k-frame"> with its frame and title block</label>` : ''}
      <div class="buttons"><button data-k="cancel">Cancel</button><button data-k="ok" class="primary">Add</button></div></div>`;
    el.hidden = false;
    el.onclick = (e) => {
      const k = e.target === el ? 'cancel' : e.target.dataset.k;
      if (!k) return;
      const layers = $$('[data-layer]', el).filter((x) => x.checked).map((x) => x.dataset.layer);
      const pcbBox = $('#k-pcb', el);
      const opts = { layers, mirror: !!($('#k-mirror', el) || {}).checked, frame: !!($('#k-frame', el) || {}).checked, pcb: !!(pcbBox || {}).checked };
      if (k === 'ok' && pcbBox) store.set('kicadPcb', pcbBox.checked);
      el.hidden = true;
      el.onclick = null;
      if (k === 'ok' && layers.length) store.set('kicadLayers', layers);
      done(k === 'ok' ? opts : null);
    };
  });
}
async function addSvgs(files, at) {
  for (const [n, f] of files.entries()) {
    const fd = new FormData(); fd.append('file', f);
    const kc = isKicad(f) ? await askKicad(f) : null;
    if (isKicad(f) && !kc) continue;
    if (kc) { fd.append('layers', kc.layers.join(',')); fd.append('mirror', kc.mirror ? 1 : 0); fd.append('frame', kc.frame ? 1 : 0); fd.append('pcb', kc.pcb ? 1 : 0); }
    const of = files.length > 1 ? ` (${n + 1} of ${files.length})` : '';
    const done = working(`Uploading ${f.name}${of}, ${mb(f.size)}…`);
    let r;
    try {
      r = await postFile('/api/objects', fd, (k) => working(k < 1 ? `Uploading ${f.name}${of}: ${Math.round(k * 100)}% of ${mb(f.size)}`
        : `Reading ${f.name}${of}…`));
    } catch { done(); continue; }
    done();
    sel = r.id;
    if (r.kicad) {
      setState(r.state);
      fit();
      toast(r.ids.length > 1 ? `${f.name}: ${r.ids.length} sheets, a drawing each (${r.ids.join(', ')})` : `${r.id} added, from KiCad`);
      continue;
    }
    if (at) {
      const s = r.state.objects[r.id].size;
      const o = r.state.job.objects.find((x) => x.id === r.id);
      setState(await api('PATCH', `/api/objects/${r.id}`, { placement: { ...o.placement, x: +(at.x - s[0] / 2).toFixed(2), y: +(at.y - s[1] / 2).toFixed(2) } }));
    } else setState(r.state);
    toast(`${r.id} added` + (r.unreadable ? ` · ${r.unreadable} image${r.unreadable > 1 ? 's' : ''} linked, not embedded: left out` : ''));
    if (r.images) await askImages(r.id, r.images, r.gradients || 0);
  }
}
// An SVG with pictures in it: a pen can't draw them as they are. Leave them out, or make
// them into lines (dither, lines, halftone: Obj.raster, raster.py); the drawing's Images
// tab tunes them after.
const RASTER_MODES = [['skip', 'Leave out', 'Not drawn: only the rest of the SVG'],
  ['dither', 'Dither', 'Dots of ink on a fine grid, joined along each row: the most detail, the longest plot'],
  ['lines', 'Lines', 'Rows of lines, more of them where it is darker: quick to plot, a drawn look'],
  ['halftone', 'Halftone', 'Dots on a grid, bigger where it is darker, each a small spiral: a printed look']];
function askImages(id, n, grads = 0) {
  return new Promise((done) => {
    const el = $('#image-ask');
    const pics = n - grads, what = [pics && `${pics} picture${pics > 1 ? 's' : ''}`, grads && `${grads} gradient fill${grads > 1 ? 's' : ''}`].filter(Boolean).join(' and ');
    el.innerHTML = `<div class="card"><h2>${what} in ${esc(id)}</h2>
      <p>A pen can't draw ${n > 1 ? 'them' : 'it'} as ${n > 1 ? 'they are' : 'it is'}: leave ${n > 1 ? 'them' : 'it'} out, or make ${n > 1 ? 'them' : 'it'} into lines.
        You can change this later (the drawing's <i>Images</i> tab).</p>
      <div class="buttons">${RASTER_MODES.map(([m, label, title]) => `<button data-raster="${m}" class="${m === 'skip' ? '' : 'primary'}" title="${esc(title)}">${label}</button>`).join('')}</div></div>`;
    el.hidden = false;
    const pick = async (m) => {
      el.hidden = true;
      el.onclick = null;
      if (m && m !== 'skip') {
        store.set('otab', 'images');           // its settings in view
        await patchObj(id, { raster: { ...obj(id).raster, mode: m } });
        toast(`${id}: ${m}: its lines are in the ${obj(id).raster.colour} layer`);
      }
      done();
    };
    el.onclick = (e) => { if (e.target === el) pick('skip'); else if (e.target.dataset.raster) pick(e.target.dataset.raster); };
  });
}
$('#svg-input').addEventListener('change', (e) => { addSvgs([...e.target.files]); e.target.value = ''; });
// A saved job (Save job, .limnplot.json): it replaces this one, one step for undo
async function openJob(file) {
  const fd = new FormData();
  fd.append('file', file);
  const r = await fetch('/api/job/file', { method: 'POST', body: fd });
  const got = await r.json().catch(() => ({}));
  if (!r.ok) return toast(`${file.name}: ${got.detail || r.statusText}`);
  sel = null;
  setState(got.state);
  toast(`Opened ${file.name} (Ctrl+Z: back to the one before)` + (got.notes.length ? `. ${got.notes.join('; ')}` : ''));
}
$('#job-input').addEventListener('change', (e) => { if (e.target.files[0]) openJob(e.target.files[0]); e.target.value = ''; });
// A drag that starts in the page (a layer, a chip) is not a file drop: these leave it alone
let innerDrag = false;
window.addEventListener('dragstart', () => { innerDrag = true; }, true);
window.addEventListener('dragend', () => { innerDrag = false; }, true);
window.addEventListener('dragover', (e) => { if (innerDrag) return; e.preventDefault(); $('#drop').classList.add('over'); });
window.addEventListener('dragleave', () => $('#drop').classList.remove('over'));
// A drop: SVG files (an SVG font, its name with "font" in it, goes to the fonts), fonts, a saved job;
// or SVG markup dropped as text (from an app, not a file). Anything else: says so, not silently nothing
function svgOf(name, type, text) {
  if (!/<svg[\s>]/i.test(text || '')) return null;
  return new File([text.slice(text.search(/<\?xml|<svg/i))], name, { type });
}
window.addEventListener('drop', (e) => {
  e.preventDefault();
  $('#drop').classList.remove('over');
  if (innerDrag) return;
  if (curPage === 'sheet') return sheetAdd(e.dataTransfer.files);
  const dt = e.dataTransfer, files = [...dt.files];
  const isSvg = (f) => /\.svg$/i.test(f.name) || f.type === 'image/svg+xml';
  const svgs = files.filter((f) => (isSvg(f) && !/font/i.test(f.name)) || isKicad(f));
  const fonts = files.filter((f) => /\.(ttf|otf)$/i.test(f.name) || (isSvg(f) && /font/i.test(f.name)));
  const saved = files.find((f) => /\.json$/i.test(f.name));
  const at = e.target.closest && e.target.closest('#canvas') ? worldPt(e) : null;
  if (saved) return openJob(saved);
  if (!files.length) {
    const text = svgOf('dropped.svg', 'image/svg+xml', dt.getData('image/svg+xml') || dt.getData('text/plain') || dt.getData('text/html'));
    if (text) return addSvgs([text], at);
    const what = dt.getData('text/uri-list') || [...dt.types].join(', ');
    return toast(`Nothing to add from this drop (${what || 'empty'}): drop .svg files, or save it as an SVG first`, true);
  }
  const left = files.filter((f) => !svgs.includes(f) && !fonts.includes(f));
  if (left.length) toast(`Not added: ${left.map((f) => f.name).join(', ')} (SVGs, KiCad files, fonts or a saved job only)`, true);
  if (fonts.length) uploadFonts(fonts);
  if (svgs.length) addSvgs(svgs, at);
});

// --- keys, view --------------------------------------------------------------------
function setView(v) {
  view = v; store.set('view', v);
  $$('#views button').forEach((b) => b.classList.toggle('on', b.dataset.view === v));
  $('#paths-layer').style.display = v === 'paths' ? '' : 'none';
  showDrawing();
  renderObjects();
}
function showDrawing() {
  $('#design-layer').style.display = view === 'paths' && !$('#show-drawing').checked ? 'none' : '';
  store.set('showDrawing', $('#show-drawing').checked);
}
$('#show-drawing').checked = store.get('showDrawing', false);
$('#show-drawing').addEventListener('change', showDrawing);
$('#views').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setView(b.dataset.view); });
$('#show-travel').addEventListener('change', () => { if (preview) scrubTo(+$('#scrubber').value); });
$('#show-art').addEventListener('change', () => { bedSig = null; renderBed(); });
function setPaper(colour) {
  svg.style.setProperty('--paper', colour);
  $('#paper-color').value = colour;
  store.set('paper', colour);
}
$('#paper-color').addEventListener('input', (e) => setPaper(e.target.value));
setPaper(store.get('paper', '#ffffff'));
$('#zoom-fit').addEventListener('click', fit);
$('#zoom-in').addEventListener('click', () => zoom(0.8));
$('#zoom-out').addEventListener('click', () => zoom(1.25));

// Keyboard shortcuts: the table is the help (?) too. The same key does the same on both tabs: 0 fits
// the bed, Z zooms to what is selected, V is the tab's own tool, H pans, Esc steps back.
const KEYS = [
  ['Both tabs', [['0', 'fit the bed'], ['Z', 'zoom to the selection (Plot: the drawing; Scan: the region)'], ['+  −', 'zoom in, out'],
    ['H', 'pan (or hold Space, or the right button)'], ['V', 'the tab\'s own tool: select (Plot), region (Scan)'],
    ['Esc', 'stop: back to that tool, then deselect'], ['← → ↑ ↓', 'nudge the selection 1 mm (Shift 10, Alt 0.1)'],
    ['g d/c/p/l/m/s', 'go to Draw, Cut, Pens, Plot, Machine, Scan'], ['Ctrl+K  /', 'find any action, setting or macro'],
    ['`', 'the console, anywhere'], ['?', 'these shortcuts']]],
  ['Machine', [['← → ↑ ↓', 'jog X Y by the step'], ['PgUp  PgDn', 'jog Z'], ['[  ]', 'a smaller, a bigger step']]],
  ['Console', [['↑ ↓', 'history'], ['Tab', 'complete a command or parameter'], ['Ctrl+L', 'clear the view'], ['Esc', 'back to the page']]],
  ['Plot: tools', [['A', 'shapes: pick shapes (Shift adds, a box; Alt: one of a group)'], ['P', 'paint with a pen'],
    ['Shift+0 … 9', 'paint with T0 … T9'], ['M', 'mask: drag over a drawing where it isn’t drawn']]],
  ['Plot: the selected drawing', [['R  Shift+R', 'turn a quarter, either way'], ['C', 'centre it on the paper'],
    ['Tab  Shift+Tab', 'select the next, the previous drawing'], [']  [', 'bring forward, send backward'], ['Shift+]  Shift+[', 'to the front, to the back'],
    ['Ctrl+D', 'duplicate'], ['Del', 'remove it (a masked region, with the mask tool)'], ['Shift+B', 'as copper (PCB mode), or a drawing again'],
    ['Shift+click', 'pick drawings together: they move together'], ['Ctrl+G  Ctrl+Shift+G', 'group, ungroup the picked drawings (shapes, with A)']]],
  ['Plot: view and plot', [['1 … 9', 'the job\'s pens: paint with that one'], ['Q  W  E', 'Original · Tools · Paths'], ['T', 'travels in the Paths view'], ['Shift+G', 'the G-code beside the canvas'],
    ['K', 'play the plot, pause'], [',  .', 'one G-code line back, on'], ['Shift+,  Shift+.', '100 lines back, on'], ['Home  End', 'the first line, the last'],
    ['Ctrl+S', 'download the G-code'], ['Ctrl+Shift+S', 'save the job as a file (Open job, or drop it on the page, to open it)'], ['Ctrl+Z  Ctrl+Shift+Z', 'undo, redo']]],
  ['Cut', [['click', 'cut a line, again to uncut'], ['O', 'the selected drawing\'s outermost shapes'], ['U', 'a contour round its ink']]],
  ['Scan', [['L', 'look: one shot where you click'], ['F', 'focus: sweep the height where you click'],
    ['← →', 'in the viewer: the tile before, after'], ['Esc', 'close the viewer']]],
  ['Canvas', [['wheel, pinch', 'zoom'], ['two fingers', 'pan (a trackpad, a touch screen)'], ['drag a corner', 'scale (Alt: about the middle)'],
    ['drag the knob', 'turn (Shift: 15° steps)'], ['drag a number\'s label', 'change it (Shift finer, Ctrl coarser)']]],
];
function toggleKeys(show) {
  const el = $('#keys-help');
  show = show ?? el.hidden;
  if (show) {
    el.innerHTML = `<div class="card"><h2>Keyboard shortcuts <button class="icon" data-act="keys-close" title="Close (Esc)">✕</button></h2>
      <div class="cols">${KEYS.map(([h, ks]) => `<section><h3>${h}</h3><dl>${ks.map(([k, d]) =>
        `<dt>${k.split('  ').map((x) => `<kbd>${esc(x)}</kbd>`).join(' ')}</dt><dd>${esc(d)}</dd>`).join('')}</dl></section>`).join('')}</div></div>`;
  }
  el.hidden = !show;
}
$('#keys-help').addEventListener('click', (e) => { if (e.target === e.currentTarget || e.target.dataset.act === 'keys-close') toggleKeys(false); });
document.addEventListener('click', (e) => {
  const k = e.target.closest && e.target.closest('[data-act="keys"]');
  if (k) { e.preventDefault(); toggleKeys(); }
});
function zoomToSel() {
  const o = sel && obj(sel);
  if (!o || !info(o.id)) return fit();
  const [w, h] = info(o.id).size;
  const c = [[0, 0], [w, 0], [w, h], [0, h]].map(([x, y]) => toWorld(o.placement, { x, y }));
  const xs = c.map((p) => p.x), ys = c.map((p) => p.y), m = Math.max(w, h) * 0.08 + 2;
  fitTo(Math.min(...xs) - m, Math.min(...ys) - m, Math.max(...xs) + m, Math.max(...ys) + m);
}
async function scrubBy(d, to) {
  if (!preview) return;
  stopPlay();
  await loadGcode();
  const sc = $('#scrubber');
  const line = Math.max(0, Math.min(preview.lines, to ?? +sc.value + d));
  if (view !== 'paths') setView('paths');
  sc.value = line;
  scrubTo(line);
}

let nudgeTimer = null;
window.addEventListener('keydown', async (e) => {
  if (e.target.closest && e.target.closest('input, select, textarea')) return;
  if (!$('#keys-help').hidden && (e.key === 'Escape' || e.key === '?')) { e.preventDefault(); return toggleKeys(false); }
  if (document.body.classList.contains('tab-scan') && window.scanKey && window.scanKey(e)) return;
  const mod = e.ctrlKey || e.metaKey;
  const key = e.key.toLowerCase();
  if (mod && key === 'z') { e.preventDefault(); return undo(e.shiftKey); }
  if (mod && key === 'y') { e.preventDefault(); return undo(true); }
  if (mod && key === 's') { e.preventDefault(); return (e.shiftKey ? $('#job-save') : $('#download')).click(); }
  if (e.key === ' ') { spaceDown = true; svg.classList.add('pan-mode'); e.preventDefault(); return; }
  if (e.key === '?') return toggleKeys(true);
  if (e.key === 'Escape') {
    if (chipPick.size) { chipPick.clear(); renderObjectPanel(); }
    else if (spotPin) { spotPin = null; drawSpot(); }
    else if (shapeSel.idx.size) { shapeSel = { id: null, idx: new Set() }; render(); }
    else if (multi.size) { multi.clear(); render(); }
    else if (mode !== 'select') setMode('select');
    else if (sel) { sel = null; store.set('sel', sel); render(); }
    return;
  }
  if (mod) {
    const o = sel && obj(sel);
    if (key === 'g') {
      e.preventDefault();
      if (mode === 'shapes' && o) return e.shiftKey ? ungroupPicked(o) : groupPicked(o);
      if (e.shiftKey) return o && o.group ? ungroupDrawings(o.group) : null;
      return groupPickedDrawings();
    }
    if (key === 'd' && o) {
      e.preventDefault();
      const r = await api('POST', `/api/objects/${o.id}/duplicate`); sel = r.id; setState(r.state);
    }
    return;
  }
  if (document.body.classList.contains('tab-scan')) {          // the rest is the Plot tab's
    if (key === '+' || key === '=') zoom(0.8);
    else if (key === '-') zoom(1.25);
    else if (e.code === 'Digit0' && !e.shiftKey) fit();
    return;
  }
  const digit = /^Digit(\d)$/.exec(e.code);
  if (digit && e.shiftKey) {
    const t = S.tools[`T${digit[1]}`];
    if (!t || t.draws === false) return flash(`No T${digit[1]} to paint with`);
    paintTo = t.id;
    return setMode('paint');
  }
  if (digit && !e.altKey && digit[1] !== '0') return pickStripPen(+digit[1] - 1);
  if (key === 'q') return setView('original');
  if (key === 'w') return setView('tools');
  if (key === 'e') return setView('paths');
  if (digit && digit[1] === '0') return fit();
  if (pageIs('cut') && key === 'o') return cutOuter();
  if (pageIs('cut') && key === 'u') return cutContour();
  if (key === 'v') return setMode('select');
  if (key === 'a') return setMode('shapes');
  if (key === 'h') return setMode('pan');
  if (key === 'p') return setMode('paint');
  if (key === 'm') return setMode('mask');
  if (key === 'z') return zoomToSel();
  if (key === '+' || key === '=') return zoom(0.8);
  if (key === '-') return zoom(1.25);
  if (key === 't') { $('#show-travel').click(); return; }
  if (key === 'g' && e.shiftKey) { $('#gcode-toggle').click(); return; }
  if (key === 'k') { $('#play').click(); return; }
  if (e.code === 'Comma') return scrubBy(e.shiftKey ? -100 : -1);
  if (e.code === 'Period') return scrubBy(e.shiftKey ? 100 : 1);
  if (e.key === 'Home') return scrubBy(0, 0);
  if (e.key === 'End') return scrubBy(0, preview ? preview.lines : 0);
  if (e.key === 'Tab' && S.job.objects.length) {
    e.preventDefault();
    const ids = [...S.job.objects].reverse().map((o) => o.id);        // as the list has them: top first
    const i = ids.indexOf(sel);
    sel = ids[((i < 0 ? (e.shiftKey ? 0 : -1) : i) + (e.shiftKey ? -1 : 1) + ids.length) % ids.length];
    store.set('sel', sel);
    return render();
  }
  const o = sel && obj(sel);
  if (!o) return;
  if (mode === 'mask' && maskSel && maskSel.id === o.id && (e.key === 'Delete' || e.key === 'Backspace')) {
    e.preventDefault();
    return removeMask(o.id, maskSel.i);
  }
  if (e.shiftKey && e.code === 'KeyB' && !o.id.endsWith('-clad')) {     // as copper (PCB), or not
    e.preventDefault();
    return setPcb(o, o.pcb ? null : {}).then(() => toast(o.pcb ? `${o.id}: a drawing again` : `${o.id}: copper (PCB)`));
  }
  if (e.code === 'BracketRight') return reorder(o.id, e.shiftKey ? 'front' : 'forward');
  if (e.code === 'BracketLeft') return reorder(o.id, e.shiftKey ? 'back' : 'backward');
  const d = e.shiftKey ? 10 : e.altKey ? 0.1 : 1;
  const moves = { ArrowLeft: screenDir(-d, 0), ArrowRight: screenDir(d, 0), ArrowUp: screenDir(0, d), ArrowDown: screenDir(0, -d) };
  if ((key === 'c' || key === 'r' || moves[e.key]) && movers(o.id).some(isLocked)) { e.preventDefault(); return lockedSay(movers(o.id).find(isLocked)); }
  if (key === 'c') return centre(o);
  if (moves[e.key]) {
    e.preventDefault();
    const [dx, dy] = moves[e.key], ms = movers(o.id);
    for (const m of ms) {
      m.placement = { ...m.placement, x: +(m.placement.x + dx).toFixed(2), y: +(m.placement.y + dy).toFixed(2) };
      placeObject(m);
    }
    drawHandles();
    clearTimeout(nudgeTimer);
    nudgeTimer = setTimeout(async () => setState(await api('PATCH', '/api/objects',
      Object.fromEntries(ms.map((m) => [m.id, { placement: m.placement }])))), 300);
  } else if (key === 'r') {
    // a quarter turn about the middle
    const [w, h] = info(o.id).size, c = { x: w / 2, y: h / 2 };
    const wc = toWorld(o.placement, c), a = (o.placement.rotate + (e.shiftKey ? 270 : 90)) % 360, r = rot(c, a);
    patchObj(o.id, { placement: { x: +(wc.x - r.x).toFixed(3), y: +(wc.y - r.y).toFixed(3), rotate: a } });
  } else if (e.key === 'Delete' || e.key === 'Backspace') {
    await removeObject(o.id);
    toast(`${o.id} removed · Ctrl+Z brings it back`);
  }
});
window.addEventListener('keyup', (e) => { if (e.key === ' ') { spaceDown = false; svg.classList.toggle('pan-mode', mode === 'pan'); } });
$('#rail').addEventListener('click', (e) => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.mode) setMode(b.dataset.mode);
  else if (b.dataset.act === 'undo') undo();
  else if (b.dataset.act === 'redo') undo(true);
  else if (b.dataset.act === 'fit') fit();
});

function render() {
  renderBed();
  renderObjects();
  renderObjectList();
  renderPaper();
  renderLayers();
  renderObjectPanel();
  renderPalette();
  renderCuts();
  renderMachine();
  renderDraw();
  renderTools();
  renderPens();
  renderFonts();
  renderOutput();
  renderShell();
}

(async function start() {
  S = await api('GET', '/api/state');
  fit();
  setView(view);
  setState(S);
  shellReady();
  pollPrinter();
  loadMacros();
  // Quicker while a tool scanned by hand waits for its holder
  (function poll() {
    setTimeout(async () => {
      if (!document.hidden) { try { await pollPrinter(); } catch { /* offline: shown */ } }
      poll();
    }, printer && (printer.scan || (printer.run && printer.run.status === 'running') || pageIs('machine')) ? 1000 : 3000);
  })();
})();
