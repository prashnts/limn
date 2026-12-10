// Limn plot - the machine by hand: console, jog, dock, live info. Works on a phone in a pocket.
// Anything that moves a lot or can lose a position takes two presses; a jog step takes one.
'use strict';

const gc = (script) => api('POST', '/api/printer/gcode', { script });
// Two presses, then the G-code
async function gc2(btn, key, what, script) {
  if (twice(key, btn, what)) { await gc(script); toast(`${script.split('\n').pop()} sent`); }
}

// --- console -------------------------------------------------------------------
let conCommands = [], conHelp = {}, conSeen = 0, conCleared = 0, conTimer = null;
const conHist = store.get('conHist', []);
let conAt = conHist.length, conDraft = '';
let conWin = null;
const conWanted = () => curPage === 'machine' || !!(conWin && !conWin.hidden);
const PARAMS = { DOCK: ['T='], _DOCK_TOOL: ['T=', 'ACT=dock', 'ACT=undock'], TOOL_TAG_SET: ['T=', 'PEN=', 'COLOR=', 'NAME='],
                 WRITE_TOOL_TAG: ['T=', 'NAME='], G1: ['X', 'Y', 'Z', 'F'], G0: ['X', 'Y', 'Z', 'F'], G28: ['X', 'Y', 'Z'],
                 M300: ['S', 'P'], LIT_THRESHOLD: ['G=', 'RELEASE='], LIT_LOG: ['START=', 'NAME='] };
async function conLoad() {
  try {
    const r = await fetch('/api/printer/commands');
    conHelp = r.ok ? await r.json() : {};
  } catch { conHelp = {}; }
  conCommands = Object.keys(conHelp).sort();
}
function conLine(l) {
  const m = l.message, cmd = l.type === 'command', bad = /^(!!|Error)/.test(m);
  const t = new Date(l.time * 1000).toTimeString().slice(0, 8);
  return `<span class="${cmd ? 'c-cmd' : bad ? 'c-bad' : /^\/\//.test(m) ? 'c-note' : ''}"><i>${t}</i> ${cmd ? '&gt; ' : ''}${esc(m)}\n</span>`;
}
async function conPoll() {
  clearTimeout(conTimer);
  conTimer = setTimeout(conPoll, 1000);
  if (document.hidden) return;
  let lines;
  try { lines = (await fetch('/api/printer/console?count=200').then((r) => r.json())).lines; } catch { return; }
  if (!lines || !lines.length) return;
  const last = lines[lines.length - 1];
  $('#st-con').textContent = last.message.slice(0, 120);
  $('#st-con').classList.toggle('bad', /^(!!|Error)/.test(last.message));
  if (!conWanted()) return;
  const fresh = lines.filter((l) => l.time > Math.max(conSeen, conCleared));
  if (!fresh.length) return;
  conSeen = last.time;
  const log = $('#con-log'), stuck = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  log.insertAdjacentHTML('beforeend', fresh.map(conLine).join(''));
  while (log.childElementCount > 500) log.firstElementChild.remove();
  if ($('#con-temp').checked && stuck) log.scrollTop = log.scrollHeight;
}
function conClear() { conCleared = Date.now() / 1000; $('#con-log').textContent = ''; }
function conPrefill(text) {
  const i = $('#con-input');
  i.value = text;
  i.focus();
  i.setSelectionRange(text.length, text.length);
}
function conComplete() {
  const i = $('#con-input'), upto = i.value.slice(0, i.selectionStart), parts = upto.split(/\s+/), word = parts[parts.length - 1];
  const list = parts.length === 1 ? conCommands : (PARAMS[parts[0].toUpperCase()] || []);
  const hits = list.filter((c) => c.toUpperCase().startsWith(word.toUpperCase()));
  if (!hits.length) return;
  let common = hits[0];
  for (const h of hits) while (!h.toUpperCase().startsWith(common.toUpperCase())) common = common.slice(0, -1);
  const done = hits.length === 1 && !common.endsWith('=');
  const text = upto.slice(0, upto.length - word.length) + common + (done ? ' ' : '');
  i.value = text + i.value.slice(i.selectionStart);
  i.setSelectionRange(text.length, text.length);
  if (hits.length > 1) flash(hits.slice(0, 12).join('  '));
  else if (conHelp[common]) flash(conHelp[common]);
}
function conHistory(d) {
  if (!conHist.length) return;
  if (conAt === conHist.length) conDraft = $('#con-input').value;
  conAt = Math.max(0, Math.min(conHist.length, conAt + d));
  conPrefill(conAt === conHist.length ? conDraft : conHist[conAt]);
}
$('#con-input').addEventListener('keydown', (e) => {
  if (e.key === 'Tab') { e.preventDefault(); conComplete(); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); conHistory(-1); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); conHistory(1); }
  else if (e.key === 'Escape') { e.target.blur(); if (conWin && !conWin.hidden) toggleConsole(); }
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); conClear(); }
});
$('#con-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const i = $('#con-input'), v = i.value.trim();
  if (!v) return;
  if (conHist[conHist.length - 1] !== v) conHist.push(v);
  conHist.splice(0, Math.max(0, conHist.length - 100));
  store.set('conHist', conHist);
  conAt = conHist.length;
  i.value = '';
  $('#con-log').insertAdjacentHTML('beforeend', `<span class="c-cmd c-sent">&gt; ${esc(v)}\n</span>`);
  $('#con-log').scrollTop = $('#con-log').scrollHeight;
  await gc(v);
  setTimeout(conPoll, 250);
});
$('#con-clear').addEventListener('click', conClear);
// Keys a phone keyboard hides. mousedown: the input keeps the focus, the keyboard stays up
const CON_KEYS = [['↑', () => conHistory(-1)], ['↓', () => conHistory(1)], ['Tab', conComplete], ['_', '_'], ['=', '='], ['T=', 'T='],
                  ['G28', 'G28'], ['M114', 'M114'], ['LIT_STATUS', 'LIT_STATUS'], ['_DOCK_TOOL', '_DOCK_TOOL T='], ['RFID_READ', 'RFID_READ']];
$('#con-keys').innerHTML = CON_KEYS.map(([l], i) => `<button type="button" data-k="${i}">${esc(l)}</button>`).join('');
$('#con-keys').addEventListener('pointerdown', (e) => e.preventDefault());
$('#con-keys').addEventListener('click', (e) => {
  const b = e.target.closest('[data-k]');
  if (!b) return;
  const k = CON_KEYS[+b.dataset.k][1], i = $('#con-input');
  if (typeof k === 'function') return k();
  const at = i.selectionStart ?? i.value.length;
  conPrefill(i.value.slice(0, at) + k);
});
// The console away from its page: a window
function placeConsole() {
  const c = $('#console');
  if (curPage === 'machine') {
    if (c.parentElement !== $('#console-home')) $('#console-home').append(c);
    $('#con-close').hidden = true;
    if (conWin) conWin.hidden = true;
  }
}
function openConsole() {
  if (curPage === 'machine') return $('#con-input').focus();
  if (!conWin) {
    conWin = document.createElement('div');
    $('#floats').append(conWin);
    conWin = makeWindow(conWin, 'console');
    conWin.firstElementChild.remove();
  }
  conWin.prepend($('#console'));
  conWin.hidden = false;
  $('#con-close').hidden = false;
  conSeen = 0;
  $('#con-log').textContent = '';
  conPoll();
  $('#con-input').focus();
}
function toggleConsole() {
  if (conWin && !conWin.hidden && curPage !== 'machine') { conWin.hidden = true; document.activeElement.blur(); } else openConsole();
}
$('#con-close').addEventListener('click', toggleConsole);

// --- jog -------------------------------------------------------------------------
const STEPS = [0.1, 1, 5, 10, 50];
let jogStep = store.get('jogStep', 1);
const jog = (axis, sign) => api('POST', '/api/printer/jog', { axis, d: sign * jogStep });
function setJogStep(s) { jogStep = s; store.set('jogStep', s); renderJog(); }
function renderJog() {
  const b = (ax, s, l) => `<button data-jog="${ax}" data-s="${s}" aria-label="${ax} ${s > 0 ? 'plus' : 'minus'}">${l}</button>`;
  // as the canvas is turned: what is up on the pad is up on the canvas
  const [up, down, left, right] = rotated() ? [b('X', -1, 'X−'), b('X', 1, 'X+'), b('Y', -1, 'Y−'), b('Y', 1, 'Y+')]
    : [b('Y', 1, 'Y+'), b('Y', -1, 'Y−'), b('X', -1, 'X−'), b('X', 1, 'X+')];
  fill($('#jog'), `<div class="jogpad">
      <span></span>${up}<span></span><span class="gap"></span>${b('Z', 1, 'Z+')}
      ${left}<span class="here" id="jog-here"></span>${right}<span class="gap"></span><span></span>
      <span></span>${down}<span></span><span class="gap"></span>${b('Z', -1, 'Z−')}</div>
    <div class="seg" role="group" aria-label="Step">${STEPS.map((s) => `<button data-step="${s}" class="${s === jogStep ? 'on' : ''}">${s}</button>`).join('')}</div>
    <div class="buttons"><button data-m="home" title="Home all axes. Press twice">Home</button>
      <button data-m="off" title="Motors off: the position is lost. Press twice">Motors off</button></div>`);
}
$('#jog').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.jog) return jog(b.dataset.jog, +b.dataset.s);
  if (b.dataset.step) return setJogStep(+b.dataset.step);
  if (b.dataset.m === 'home') return gc2(b, 'm-home', 'Home all axes', 'G28');
  if (b.dataset.m === 'off') return gc2(b, 'm-off', 'Motors off', 'M84');
});
function machineKey(e) {
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  const turn = rotated();
  const move = { ArrowLeft: turn ? ['Y', -1] : ['X', -1], ArrowRight: turn ? ['Y', 1] : ['X', 1], ArrowUp: turn ? ['X', -1] : ['Y', 1],
                 ArrowDown: turn ? ['X', 1] : ['Y', -1], PageUp: ['Z', 1], PageDown: ['Z', -1] }[e.key];
  if (move) { if (!e.repeat) jog(...move); return true; }
  const at = STEPS.indexOf(jogStep);
  if (e.key === '[' && at > 0) { setJogStep(STEPS[at - 1]); return true; }
  if (e.key === ']' && at < STEPS.length - 1) { setJogStep(STEPS[at + 1]); return true; }
  return false;
}

// --- head and dock ---------------------------------------------------------------
function renderDock() {
  const p = printer || {}, r = theRun(), going = r && r.status === 'running';
  fill($('#dockpad'), `<div class="headline">Head: <b>${p.carried ? esc(holderT(p.carried)) + ' · ' + esc((S.tools[holderT(p.carried)] || {}).name || p.carried) : p.manual ? 'tool by hand' : 'empty'}</b></div>
    <div class="buttons"><button data-d="lock">Lock key</button><button data-d="unlock">Unlock key</button>
      <button data-d="undock" ${p.carried ? '' : 'disabled'}>Undock</button>
      <button data-d="rfid" ${p.carried ? '' : 'disabled'} title="${p.carried ? 'Take the carried tool to the reader and read its tag' : 'Dock a tool first: this reads the tool on the head'}">Read tag</button></div>
    ${p.tag ? `<div class="note">Last tag: ${p.tag.ok === false ? `<span class="c-bad">${esc(p.tag.error || 'failed')}</span>` : esc(p.tag.name || p.tag.pen || 'read')}</div>` : ''}
    <div class="holders-d">${S.holders.map((h) => {
      const here = isIn(h.holder);
      return `<div class="hd ${here ? 'in' : here === false ? 'empty' : ''}"><b>${esc(h.t)}</b><span class="note">${h.holder}${here === false ? ' · empty' : ''}</span>
        <button data-dock="${h.holder}" ${here === false ? 'disabled' : ''}>Dock</button>
        <button data-fix="${h.holder}" title="Fix a failed change: fills in _DOCK_TOOL for this holder in the console">Fix…</button></div>`;
    }).join('')}</div>
    <div class="buttons"><button data-d="pause">${going ? (r.waiting ? 'Continue' : 'Pause run') : p.state === 'paused' ? 'Resume' : 'Pause'}</button>
      <button data-d="cancel" class="danger">${going ? 'Stop run' : 'Cancel'}</button>
      <button data-d="tag" title="Fills in WRITE_TOOL_TAG in the console">Write tag…</button>
      <button data-d="litreset" title="Restart LIT, the head's board: re-zeroes the load cell (~3 s). Press twice">Reset LIT</button>
      <button data-d="restart" title="Firmware restart (resets LIT too). Press twice">Restart firmware</button></div>`);
}
$('#dockpad').addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const r = theRun(), going = r && r.status === 'running';
  if (b.dataset.dock) return gc2(b, `dock-${b.dataset.dock}`, `Dock ${holderT(+b.dataset.dock)}`, `G90\nDOCK T=${b.dataset.dock}`);
  if (b.dataset.fix) return conPrefill(`_DOCK_TOOL T=${b.dataset.fix} ACT=`);
  switch (b.dataset.d) {
    case 'lock': return gc2(b, 'k-lock', 'Lock the key', 'K_LOCK');
    case 'unlock': return gc2(b, 'k-unlock', 'Unlock the key: a tool on the head can drop', 'K_UNLOCK');
    case 'undock': return gc2(b, 'undock', 'Put the tool away', 'G90\nUNDOCK');
    case 'rfid': await gc('G90\nRFID_READ'); return toast('Going to the tag reader');
    case 'tag': return conPrefill('WRITE_TOOL_TAG ');
    case 'litreset': if (twice('lit2', b, 'Restart LIT')) { toast('Resetting LIT'); await gc('LIT_RESET'); } return;
    case 'restart': if (twice('fw2', b, 'Restart the firmware')) { await api('POST', '/api/printer/restart'); toast('Restarting Klipper'); } return;
    case 'pause':
      if (going) return runAct(r.waiting ? 'continue' : 'pause');
      return gc(printer.state === 'paused' ? 'RESUME' : 'PAUSE');
    case 'cancel':
      if (!twice('m-cancel', b, going ? 'Stop the run' : 'Cancel the print')) return;
      return going ? runAct('stop') : gc('CANCEL_PRINT');
  }
});

// --- live info: cards, polled or asked for; more can join this list ----------------
const yes = (v, y = 'yes', n = 'no') => `<span class="${v ? 'v-ok' : 'v-off'}">${v ? y : n}</span>`;
let endstops = null;
const INFO = [
  { id: 'lit', title: 'LIT', tools: '<button data-i="tare" title="Zero the load cell. Press twice">Tare</button><button data-i="litstatus">Status</button>',
    render(p) {
      const l = p.lit;
      if (!l) return '<span class="note">No data</span>';
      const g = l.grams;
      return `<div class="big-num">${g == null ? '—' : g.toFixed(1)}<small> g</small></div>
        <meter min="-200" low="-100" high="100" max="200" optimum="0" value="${g || 0}"></meter>
        <dl><dt>link</dt><dd>${yes(l.connected, 'up', 'down')}</dd><dt>touch</dt><dd>${yes(l.touch)}</dd><dt>touches</dt><dd>${l.touches}</dd>
        <dt>armed</dt><dd>${yes(l.armed)}</dd><dt>calibrated</dt><dd>${yes(l.calibrated)}</dd><dt>ADC</dt><dd>${yes(l.adc_ok, 'ok', 'bad')}</dd>
        <dt>age</dt><dd>${l.age == null ? '—' : l.age + ' s'}</dd></dl>`;
    } },
  // The vacuum bed: suction = the room's pressure (read with the fans off 5 s) - the chamber's (ext/limn/vacuum.py)
  { id: 'vacuum', title: 'Vacuum',
    tools: (p) => `<button data-i="vac" data-on="${p.vacuum && p.vacuum.on ? 1 : 0}" title="The fans (VACUUM ON=1|0). Off while plotting: press twice, the paper lets go">${p.vacuum && p.vacuum.on ? 'Off' : 'On'}</button><button data-i="vacstatus">Status</button>`,
    render(p) {
      const v = p.vacuum;
      if (!v) return '<span class="note">No sensor: vacuum_sensor_address in [limn]</span>';
      const s = v.suction, hPa = (pa) => (pa / 100).toFixed(2), age = v.ambient_age;
      return `<div class="big-num">${s == null ? '—' : Math.round(s)}<small> Pa suction</small></div>
        <meter min="0" max="1000" value="${Math.max(0, s || 0)}"></meter>
        <dl><dt>fans</dt><dd>${v.on == null ? '<span class="v-off" title="No output_pin vacuum: vacuum.cfg not included">?</span>' : yes(v.on, 'on', 'off')}</dd>
        <dt>sensor</dt><dd>${v.ok ? esc(v.chip) : `<span class="v-off" title="${esc(v.error || '')}">down</span>`}</dd>
        <dt>chamber</dt><dd title="hPa, under the paper">${v.pa == null ? '—' : hPa(v.pa)}</dd>
        <dt>room</dt><dd title="hPa: the chamber's with the fans off 5 s, kept while they run">${v.ambient == null ? '<span class="note">fans off 5 s</span>' : hPa(v.ambient)}</dd>
        <dt>room age</dt><dd>${age == null ? '—' : age < 60 ? 'now' : Math.round(age / 60) + ' min'}</dd>
        <dt>temp</dt><dd>${v.c == null ? '—' : v.c.toFixed(1) + ' °C'}</dd></dl>`;
    } },
  { id: 'pos', title: 'Position', render(p) {
    const a = p.position || [];
    return `<dl>${['X', 'Y', 'Z'].map((n, i) => `<dt>${n}</dt><dd>${a[i] == null ? '—' : a[i].toFixed(3)}</dd>`).join('')}
      <dt>homed</dt><dd>${esc(p.homed || 'no')}</dd><dt>moves</dt><dd>${p.absolute === false ? '<button data-i="g90" class="c-bad" title="Klipper is in relative mode: macros go wrong. Back to absolute">relative: fix</button>' : 'absolute'}</dd><dt>state</dt><dd>${esc(p.state || p.klippy || '?')}</dd></dl>`;
  } },
  { id: 'holders', title: 'Holders', render() {
    return `<dl>${S.holders.map((h) => `<dt>${esc(h.t)}</dt><dd>${isIn(h.holder) === null ? '?' : yes(isIn(h.holder), 'in', 'empty')}</dd>`).join('')}</dl>`;
  } },
  { id: 'ends', title: 'Endstops', tools: '<button data-i="ends">Read</button>', render() {
    return endstops ? `<dl>${Object.entries(endstops).map(([k, v]) => `<dt>${esc(k.replace('stepper_', '').replace('manual_stepper axis_', ''))}</dt>
      <dd>${yes(v === 'TRIGGERED', 'hit', 'open')}</dd>`).join('')}</dl>` : '<span class="note">Press Read</span>';
  } },
];
$('#info').addEventListener('click', async (e) => {
  const b = e.target.closest('[data-i]');
  if (!b) return;
  if (b.dataset.i === 'tare') return gc2(b, 'tare', 'Tare the load cell', 'LIT_TARE');
  if (b.dataset.i === 'litstatus') return gc('LIT_STATUS');
  if (b.dataset.i === 'vacstatus') return gc('VACUUM_STATUS');
  if (b.dataset.i === 'vac') {
    if (b.dataset.on !== '1') return gc('VACUUM ON=1');
    const r = theRun(), busy = (r && r.status === 'running') || ['printing', 'paused'].includes((printer || {}).state);
    return busy ? gc2(b, 'vac-off', 'Vacuum off: the paper lets go', 'VACUUM ON=0') : gc('VACUUM ON=0');
  }
  if (b.dataset.i === 'g90') return gc('G90');
  if (b.dataset.i === 'ends') { endstops = await api('GET', '/api/printer/endstops'); renderMachineLive(); }
});
function renderMachineLive() {
  const p = printer || {}, a = p.position || [], l = p.lit;
  $('#st-pos').textContent = p.ok ? `X${num(a[0], 1)} Y${num(a[1], 1)} Z${num(a[2], 2)} · ${p.homed ? 'homed ' + p.homed : 'not homed'}` : (p.klippy ? `Klipper ${p.klippy}` : 'offline');
  $('#st-lit').textContent = l ? `LIT ${l.connected ? (l.grams == null ? '—' : l.grams.toFixed(1) + ' g') : 'down'}` : '';
  const v = p.vacuum;
  $('#st-vac').textContent = v && v.on ? `vac ${v.suction == null ? '?' : Math.round(v.suction) + ' Pa'}` : '';
  if (!S || curPage !== 'machine') return;
  fill($('#info'), INFO.map((c) => `<article><header><b>${c.title}</b><span class="grow"></span>${typeof c.tools === 'function' ? (p.ok ? c.tools(p) : '') : c.tools || ''}</header>${p.ok || c.id === 'ends' ? c.render(p) : '<span class="note">No printer</span>'}</article>`).join(''));
  renderDock();
  const here = $('#jog-here');
  if (here) here.textContent = p.homed ? '' : 'not homed';
}
function onMachinePage() { renderJog(); renderMachineLive(); conPoll(); if (typeof loadCalib === 'function') loadCalib(); }
$('#macro-find').addEventListener('input', (e) => {
  const q = e.target.value.toLowerCase();
  $$('#macros button').forEach((b) => { b.hidden = q && !`${b.textContent} ${b.dataset.gcode}`.toLowerCase().includes(q); });
});

// The emergency stop: two presses, on every page
$('#estop').addEventListener('click', async (e) => {
  if (!twice('estop', e.currentTarget, 'Emergency stop')) return;
  await api('POST', '/api/printer/emergency');
  toast('Emergency stop sent', true);
  pollPrinter();
});
conLoad();
conPoll();
