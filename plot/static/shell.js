// Limn plot - the shell: pages, ribbon, popovers, dialogs, windows, keys, find.
// Layout follows the width (a phone zoomed out gets the full page); html[data-device] and
// html[data-touch] say what it really is, for what only a phone or a finger needs.
'use strict';

let curPage = store.get('page', 'draw');
let viewBefore = null;
let fitPending = false;         // asked to fit with no canvas on the page: done when it is back
const pageIs = (p) => curPage === p;
const PAGE_KEYS = { d: 'draw', c: 'cut', p: 'pens', l: 'plot', m: 'machine', s: 'scan', h: 'sheet', ',': 'settings' };
const noCanvas = () => curPage === 'machine' || curPage === 'settings' || curPage === 'sheet';

function showPage(p) {
  if (p === 'plot' && curPage !== 'plot') { viewBefore = view; setView('paths'); }
  else if (curPage === 'plot' && p !== 'plot' && viewBefore) { setView(viewBefore); viewBefore = null; }
  curPage = p;
  store.set('page', p);
  document.body.dataset.page = p;
  setTab(p === 'scan' ? 'scan' : 'plot');
  $$('#ribbon [data-page]').forEach((b) => {
    const on = b.dataset.page === p;
    b.classList.toggle('on', on);
    b.setAttribute('aria-selected', on);
  });
  $$('[data-pages]').forEach((el) => { el.hidden = !el.dataset.pages.split(' ').includes(p); });
  placeConsole();
  insets();
  if (fitPending && !noCanvas()) { fitPending = false; fit(); }
  renderShell();
  if (p === 'machine') onMachinePage();
  if (p === 'settings') renderSettings();
  if (p === 'sheet') onSheetPage();
}
$('#ribbon').addEventListener('click', (e) => {
  const b = e.target.closest('[data-page]');
  if (b) showPage(b.dataset.page);
});
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-goto]');
  if (b && !b.closest('#run-card')) showPage(b.dataset.goto);
});

// What the fixed bars take: the canvas's tools and its fit keep clear of them
let insetsWere = '';
function fitNow() {
  if (noCanvas()) fitPending = true; else fit();
}
function insets() {
  const narrow = matchMedia('(max-width: 760px)').matches;
  const bars = ['#penstrip', '#rb'].map((s) => $(s)).find((el) => el.getClientRects().length);
  const side = $('#side');
  const sideOn = !narrow && (!noCanvas() || curPage === 'sheet');
  const top = narrow ? 0 : Math.round(bars.getBoundingClientRect().bottom);
  const r = sideOn ? Math.round(side.getBoundingClientRect().width) : 0;
  const st = narrow ? 0 : Math.round($('#statusbar').getBoundingClientRect().height);
  const now = `${top}/${r}/${st}`;
  if (now === insetsWere) return;
  insetsWere = now;
  const css = document.documentElement.style;
  css.setProperty('--strip-top', `${Math.round($('#rb').getBoundingClientRect().bottom)}px`);
  css.setProperty('--dock-l', '0px');
  css.setProperty('--dock-r', `${r}px`);
  css.setProperty('--top', `${top}px`);
  css.setProperty('--status', `${st}px`);
  requestAnimationFrame(() => { if (typeof drawRulers === 'function') drawRulers(); });
}
new ResizeObserver(insets).observe($('#rb'));
new ResizeObserver(insets).observe($('#penstrip'));
addEventListener('resize', insets);

// Popovers under what opened them, kept on the screen
function placePop(pop, at) {
  const r = at.getBoundingClientRect();
  pop.style.margin = '0';
  pop.style.left = `${Math.max(8, Math.min(r.left, innerWidth - pop.offsetWidth - 8))}px`;
  const below = r.bottom + 4, fits = below + pop.offsetHeight < innerHeight - 8;
  pop.style.top = `${fits ? below : Math.max(8, r.top - pop.offsetHeight - 4)}px`;
}
function openPop(pop, at) {
  if (!pop.matches(':popover-open')) pop.showPopover();
  placePop(pop, at);
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-pop], [data-dialog], [data-close]');
  if (!b) return;
  if (b.dataset.pop) {
    const pop = $(`#${b.dataset.pop}`);
    if (pop.matches(':popover-open')) pop.hidePopover(); else openPop(pop, b);
  } else if (b.dataset.dialog) $(`#${b.dataset.dialog}`).showModal();
  else b.closest('dialog').close();
});
$$('dialog.sheet').forEach((d) => d.addEventListener('click', (e) => { if (e.target === d) d.close(); }));

// Long lists: type to find. The select stays, it holds the value; phones keep theirs
let comboFor = null;
function comboOpen(sel) {
  comboFor = sel;
  const pop = $('#combo-pop');
  pop.innerHTML = '<input aria-label="Find"><ul></ul>';
  openPop(pop, sel);
  pop.style.minWidth = `${sel.offsetWidth}px`;
  comboList('');
  $('input', pop).focus();
}
function comboList(q) {
  q = q.toLowerCase();
  const opts = [...comboFor.options].filter((o) => !o.disabled && o.text.toLowerCase().includes(q));
  $('#combo-pop ul').innerHTML = opts.map((o, i) =>
    `<li role="option" data-v="${esc(o.value)}" class="${i === 0 ? 'hot' : ''}${o.selected ? ' cur' : ''}">${esc(o.text)}</li>`).join('');
}
function comboPick(v) {
  comboFor.value = v;
  comboFor.dispatchEvent(new Event('change', { bubbles: true }));
  $('#combo-pop').hidePopover();
}
const comboable = (s) => s.matches && s.matches('select') && !s.multiple && s.options.length > 8
  && document.documentElement.dataset.device === 'desktop';
// Opened on the click, not the press: a popover opened on the press closes when the button comes up
document.addEventListener('mousedown', (e) => {
  if (comboable(e.target)) { e.preventDefault(); e.target.focus(); }
}, true);
document.addEventListener('click', (e) => { if (comboable(e.target)) comboOpen(e.target); }, true);
document.addEventListener('keydown', (e) => {
  if (comboable(e.target) && (e.key === 'Enter' || e.key === ' ' || e.key.length === 1) && !e.ctrlKey && !e.metaKey) {
    e.preventDefault(); comboOpen(e.target);
  }
}, true);
$('#combo-pop').addEventListener('input', (e) => comboList(e.target.value));
$('#combo-pop').addEventListener('click', (e) => { const li = e.target.closest('li'); if (li) comboPick(li.dataset.v); });
$('#combo-pop').addEventListener('keydown', (e) => listKeys(e, $('#combo-pop ul'), (li) => comboPick(li.dataset.v)));
function listKeys(e, ul, pick) {
  const items = $$('li', ul), at = items.findIndex((x) => x.classList.contains('hot'));
  const go = (i) => {
    items.forEach((x, k) => x.classList.toggle('hot', k === i));
    if (items[i]) items[i].scrollIntoView({ block: 'nearest' });
  };
  if (e.key === 'ArrowDown') { e.preventDefault(); go(Math.min(items.length - 1, at + 1)); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); go(Math.max(0, at - 1)); }
  else if (e.key === 'Enter') { e.preventDefault(); if (items[at]) pick(items[at]); }
}

// Numbers: no spinners, no slider under the pointer. Arrows step (Shift x10, Alt /10)
document.addEventListener('focusin', (e) => {
  if (e.target.matches && e.target.matches('input[type=number]')) e.target.inputMode = 'decimal';
});
document.addEventListener('keydown', (e) => {
  const el = e.target;
  if (!el.matches || !el.matches('input[type=number]') || (e.key !== 'ArrowUp' && e.key !== 'ArrowDown')) return;
  e.preventDefault();
  const v = parseFloat(el.value) || parseFloat(el.placeholder) || 0;
  const base = v ? Math.max(0.01, 10 ** Math.floor(Math.log10(Math.abs(v))) / 10) : 0.1;
  const step = base * (e.shiftKey ? 10 : e.altKey ? 0.1 : 1) * (e.key === 'ArrowUp' ? 1 : -1);
  let n = +(v + step).toFixed(4);
  if (el.min !== '') n = Math.max(+el.min, n);
  if (el.max !== '') n = Math.min(+el.max, n);
  el.value = n;
  el.dispatchEvent(new Event('change', { bubbles: true }));
}, true);

// Windows that move: the cameras, the scan viewer, the console away from its page
const winStore = store.get('windows', {});
function makeWindow(content, key) {
  const win = document.createElement('div');
  win.className = 'win';
  win.dataset.win = key;
  $('#floats').append(win);          // not in the stage: they stay on the pages without a canvas
  win.append(content);
  win.insertAdjacentHTML('beforeend', '<span class="wresize" aria-hidden="true"></span>');
  const place = () => {
    const g = winStore[key];
    win.classList.toggle('placed', !!g);
    if (!g) { win.style.left = win.style.top = win.style.width = win.style.height = ''; return; }
    Object.assign(win.style, { left: `${Math.min(Math.max(0, g.x), innerWidth - 120)}px`,
                               top: `${Math.min(Math.max(0, g.y), innerHeight - 60)}px`, width: `${g.w}px`, height: `${g.h}px` });
  };
  place();
  let d = null;
  win.addEventListener('pointerdown', (e) => {
    const resize = e.target.closest('.wresize'), bar = e.target.closest('.vbar');
    if (e.button !== 0 || matchMedia('(max-width: 760px)').matches) return;
    if (!resize && (!bar || e.target.closest('button, input, select, a, label'))) return;
    d = { resize: !!resize, x: e.clientX, y: e.clientY, r: win.getBoundingClientRect(), id: e.pointerId };
    win.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  win.addEventListener('pointermove', (e) => {
    if (!d || e.pointerId !== d.id) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y, r = d.r;
    winStore[key] = d.resize ? { x: r.left, y: r.top, w: Math.max(280, r.width + dx), h: Math.max(160, r.height + dy) }
      : { x: r.left + dx, y: r.top + dy, w: r.width, h: r.height };
    place();
  });
  win.addEventListener('pointerup', () => { if (d) { d = null; store.set('windows', winStore); } });
  return win;
}
makeWindow($('#viewer'), 'viewer');
makeWindow($('#cams'), 'cams');
$('#scan-cams').addEventListener('click', () => $('#cams-button').click());

// Find (Ctrl+K, /): every ribbon button, page and macro
function palItems() {
  const out = Object.entries(PAGE_KEYS).map(([k, p]) => ({ label: `Go to ${p}`, sub: `g ${k}`, run: () => showPage(p) }));
  for (const tab of $$('#rb .rtab')) {
    const pg = tab.dataset.pages;
    for (const b of $$('button, a.button, label.button', tab)) {
      const label = (b.textContent || b.title).trim().replace(/\s*[▾…]$/, '') || (b.title || '').split(/[(:]/)[0].trim();
      if (label) out.push({ label, sub: pg, run: () => { showPage(pg); b.click(); } });
    }
  }
  for (const [id, label] of [['dlg-tools', 'Tool setup'], ['dlg-pens', 'Pen library']]) {
    out.push({ label, sub: 'settings', run: () => $(`#${id}`).showModal() });
  }
  for (const m of (macros && macros.macros) || []) {
    out.push({ label: m.label, sub: m.gcode, run: () => { showPage('machine'); conPrefill(m.gcode); } });
  }
  for (const c of conCommands) out.push({ label: c, sub: 'console', run: () => { openConsole(); conPrefill(c + ' '); } });
  return out;
}
let palAll = [], palNow = [];
function palRender(q) {
  q = q.toLowerCase();
  palNow = palAll.filter((x) => `${x.label} ${x.sub}`.toLowerCase().includes(q)).slice(0, 40);
  $('#pal-list').innerHTML = palNow.map((x, i) =>
    `<li data-i="${i}" class="${i ? '' : 'hot'}">${esc(x.label)}<span class="note mono">${esc(x.sub)}</span></li>`).join('');
}
function openPalette() {
  palAll = palItems();
  $('#pal-input').value = '';
  palRender('');
  $('#palette-dlg').showModal();
}
const palGo = (li) => { $('#palette-dlg').close(); palNow[+li.dataset.i].run(); };
$('#pal-input').addEventListener('input', (e) => palRender(e.target.value));
$('#pal-input').addEventListener('keydown', (e) => listKeys(e, $('#pal-list'), palGo));
$('#pal-list').addEventListener('click', (e) => { const li = e.target.closest('li'); if (li) palGo(li); });
$('#palette-dlg').addEventListener('click', (e) => { if (e.target === $('#palette-dlg')) $('#palette-dlg').close(); });

// Keys before the page's: chords, find, the console; the canvas's keys only with the canvas in view
let chordAt = 0;
addEventListener('keydown', (e) => {
  const typing = e.target.closest && e.target.closest('input, select, textarea, [contenteditable]');
  const stop = () => { e.preventDefault(); e.stopImmediatePropagation(); };
  const mod = e.ctrlKey || e.metaKey;
  if (mod && e.key.toLowerCase() === 'k') { stop(); return openPalette(); }
  if (e.key === '`' && !mod && (!typing || e.target.id === 'con-input')) { stop(); return toggleConsole(); }
  if (typing || $('dialog[open]')) return;
  if (e.key === '/' && !mod) { stop(); return openPalette(); }
  if (Date.now() - chordAt < 1000 && PAGE_KEYS[e.key]) { chordAt = 0; stop(); return showPage(PAGE_KEYS[e.key]); }
  if (e.key === 'g' && !mod && !e.altKey) { chordAt = Date.now(); return stop(); }
  if (noCanvas()) {
    if (curPage === 'sheet' && sheetKey(e)) return stop();
    if (mod && curPage === 'sheet') return stop();
    if (e.key === '?') return;
    if (curPage === 'machine' && machineKey(e)) return stop();
    if (!mod) e.stopImmediatePropagation();
  }
}, true);

function renderShell() {
  if (!S) return;
  renderPenStrip();
  renderRack();
  renderColours();
  renderProgram();
  renderHint();
  renderRun();
}
function onPrinter() {
  if (printer && printer.ok && !conCommands.length) conLoad();
  quietly(() => {             // what didn't change stays: a click on it isn't lost
    renderRack();
    renderPenStrip();
    renderRun();
    renderMachineLive();
    renderHint();
  });
}

// --- the Settings page: this browser's (UI), and the server's for live plots ---------
function setUi(k, v) {
  UI[k] = v;
  store.set('ui', UI);
  applyUi();
}
function applyUi(first) {
  const was = world.getAttribute('transform');
  document.documentElement.dataset.font = UI.font;
  world.setAttribute('transform', WORLD());
  $('#show-art').checked = UI.bedArt;
  if (S && !first) {
    bedSig = null;
    renderBed();
    if (was !== WORLD()) { render(); fitNow(); renderJog(); if (typeof drawHead === 'function') drawHead(); }
    drawRulers();
    renderSettings();
  }
}
const LIVE_SET = [['spacing', 'Touch every', 'mm'], ['press', 'Press past the touch', 'mm'], ['hop', 'Pen-up hop', 'mm'],
                  ['approach', 'Approach', 'mm'], ['clamp', 'Never deeper than touches by', 'mm'], ['reject', 'Touch again when off by', 'mm'],
                  ['safe_z', 'Safe Z', 'mm'], ['xy_max', 'Largest XY offset', 'mm'], ['feed', 'Draw speed', 'mm/min'],
                  ['feed_travel', 'Travel speed', 'mm/min'], ['feed_z', 'Z speed', 'mm/min']];
let liveSet = null, livePresets = null;
async function renderSettings() {
  $$('#set-font button').forEach((b) => b.classList.toggle('on', b.dataset.v === UI.font));
  $('#set-two').checked = twoPresses();
  $('#set-two-note').textContent = UI.twoPress === null ? `Automatic: ${touchScreen() ? 'on, this is a touch screen' : 'off, this is not a touch screen'}` : 'Set by you';
  $('#set-rotate').checked = rotated();
  $('#paper-hex').textContent = $('#paper-color').value;
  if (!liveSet) { try { liveSet = await api('GET', '/api/settings'); } catch { return; } }
  if (!livePresets) { try { livePresets = await api('GET', '/api/settings/live-presets'); } catch { livePresets = {}; } }
  // which mode the next live run goes in: the preset the settings are (lit), or 'set by hand' and what differs
  const mode = liveSet.live_mode, changed = Object.entries(liveSet.live_changed || {});
  fill($('#live-presets'), `<span class="note">Preset:</span> ${Object.keys(livePresets).map((n) => `<button class="small${n === mode ? ' on' : ''}" data-preset="${esc(n)}">${esc(n)}</button>`).join(' ')}
    <span class="note">${mode ? `now: ${esc(mode)}` : 'now: set by hand'}${changed.length ? ` · ${changed.map(([k, v]) => `${esc(k)} ${esc(String(v))}`).join(', ')}` : ' · the defaults'}</span>`);
  fill($('#live-set'), LIVE_SET.map(([k, label, unit]) => `<label for="ls-${k}">${label}</label>
    <div class="row nowrap"><input id="ls-${k}" data-ls="${k}" type="number" min="0" step="any" value="${liveSet.live[k] ?? ''}" placeholder="${liveSet.live_defaults[k]}">
    <span class="note">${unit}</span></div>`).join(''));
}
$('#set-font').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setUi('font', b.dataset.v); });
$('#set-two').addEventListener('change', (e) => setUi('twoPress', e.target.checked));
$('#set-rotate').addEventListener('change', (e) => setUi('rotate', e.target.checked));
$('#show-art').addEventListener('change', (e) => setUi('bedArt', e.target.checked));
$('#paper-color').addEventListener('input', (e) => { $('#paper-hex').textContent = e.target.value; });
$('#live-set').addEventListener('change', async (e) => {
  const k = e.target.dataset.ls;
  if (!k) return;
  const r = await api('PUT', '/api/settings', { live: { [k]: e.target.value === '' ? null : +e.target.value } });
  liveSet = { ...liveSet, live: r.live, live_mode: r.live_mode, live_changed: r.live_changed };
  touchesFor = null;
  renderSettings();
  toast('Saved: the next run uses it');
});
$('#live-presets').addEventListener('click', async (e) => {
  const b = e.target.closest('button[data-preset]');
  if (!b) return;
  const r = await api('POST', '/api/settings/live-preset', { name: b.dataset.preset });
  liveSet = { ...liveSet, live: r.live, live_mode: r.live_mode, live_changed: r.live_changed };
  touchesFor = null;
  renderSettings();
  toast(`Live settings: ${r.preset}`);
});
applyUi(true);
// What to do next, in a line
function renderHint() {
  if (!S) return;
  const plan = Object.keys(S.job.pens || {}).length;
  const stats = preview && preview.stats;
  let h = '';
  if (curPage === 'sheet') h = 'Drag stickers · R turns · F finds a spot · Del removes · Ctrl+D copies · blue A, orange B, red: not cut';
  else if (curPage === 'settings') h = 'This screen\'s settings stay in this browser; live plot settings are the plotter\'s.';
  else if (curPage === 'machine') h = `Arrows jog · PgUp/PgDn Z · [ ] step · \` console${twoPresses() ? ' · two presses for anything that moves a lot' : ''}`;
  else if (!S.job.objects.length) h = 'Start: Add drawing, or drop an SVG anywhere.';
  else if (!plan) h = 'Next: Pens page: Use loaded, or Plan from drawing.';
  else if (curPage === 'draw') h = '1-9 paint with a pen · V select · A shapes · ? all keys';
  else if (curPage === 'cut') h = 'Click a line to cut it, again to uncut · O outermost · U contour · the knife and how in the ribbon';
  else if (curPage === 'pens') h = 'Click a holder or a pen to change it. Nothing moves, no tag is written.';
  else if (stats && stats.draw_mm) h = 'Add pauses and repeat passes in the program, then Live plot.';
  $('#st-hint').textContent = h;
}

// Before the state is here: the right bars, so nothing jumps
document.body.dataset.page = curPage;
$$('[data-pages]').forEach((el) => { el.hidden = !el.dataset.pages.split(' ').includes(curPage); });
function shellReady() {
  if (!$(`#ribbon [data-page="${curPage}"]`)) curPage = 'draw';
  showPage(curPage);
  insets();
  fitNow();
}
