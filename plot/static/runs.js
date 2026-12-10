// Limn plot - the run: its program, the Live button, and what to do when it needs you.
// The server keeps the run (plot/run.py); this page can be closed or reloaded at any time.
'use strict';

const theRun = () => (printer && printer.run) || null;
const runGoing = () => { const r = theRun(); return !!r && r.status === 'running'; };
const runAct = (action, extra = {}) => api('POST', '/api/run/action', { action, ...extra }).then(pollPrinter);
const liveRunning = runGoing;

function renderLive() {
  const b = $('#live'), st = preview && preview.stats;
  if (!b) return;
  const r = theRun(), going = runGoing();
  b.hidden = going;
  b.disabled = !st || !st.draw_mm;
  $('#run-pause').disabled = !going || !!(r && r.waiting);
  $('#run-stop').disabled = !going;
  const pill = $('#run-pill');
  pill.hidden = !r || r.status === 'done';
  if (r && !pill.hidden) {
    const pct = r.total ? Math.floor(100 * r.done / r.total) : 0;
    const drying = going && r.phase === 'dry' ? `ink drying${r.dry_left ? ` ${Math.round(r.dry_left)} s` : ''}` : '';
    const word = r.error ? r.error.title : r.waiting ? 'waiting' : drying || (going ? r.tool || 'running' : r.status);
    pill.textContent = `${word} ${pct}%`;
    pill.className = `pill ${r.error || ['failed', 'interrupted'].includes(r.status) ? 'bad' : r.waiting ? 'wait' : going ? 'busy' : ''}`;
  }
  const swaps = preview && preview.plan ? preview.plan.filter((x) => x.kind === 'swap').length : 0;
  const pauses = (S.job.program || []).filter((p) => p.kind === 'pause').length;
  const strip = printer && printer.strip;
  $('#preflight').textContent = st && st.draw_mm ? [`~${Math.round(st.time_s / 60)} min`, swaps && `${swaps} swap${swaps > 1 ? 's' : ''}`,
    pauses && `${pauses} pause${pauses > 1 ? 's' : ''}`, touchData && `~${touchData.touches} touches`, strip ? 'strip ok' : 'no strip',
    printer && `live: ${printer.live_mode || 'set by hand'}`].filter(Boolean).join(' · ') : '';
  loadTouches();
  // On unless you turned it off (kept in this browser); off only while there is no strip. Not unticked for good
  // before the printer's state is in (it was: unchecked at every load, the choice never came back)
  const xy = $('#live-xy');
  xy.disabled = !strip;
  xy.checked = !!strip && xyWanted();
}
function xyWanted() { return store.get('liveXy', true); }
$('#live-xy').checked = xyWanted();
$('#live-xy').addEventListener('change', (e) => store.set('liveXy', e.target.checked));
$('#live').addEventListener('click', async () => {
  const same = $('#live-same').checked, xy = $('#live-xy').checked;
  const skip = [...hiddenLayers].filter((t) => /^T\d+$/.test(t));
  const mode = printer && printer.live_mode;     // 12-08: a card went on clad's settings, unseen
  if (!twice('live', $('#live'), `Plot live${same ? ' on the same sheet' : ' on a new sheet'}${xy ? ', XY on the strip' : ''}, `
    + `${mode ? `${mode} settings` : 'settings set by hand'}: the machine moves`)) return;
  await api('POST', '/api/printer/live', { same_sheet: same, xy, skip_tools: skip });
  toast('Live plot started');
  showPage('plot');
  pollPrinter();
});
$('#run-pill').addEventListener('click', () => showPage('plot'));
$('#run-pause').addEventListener('click', () => runAct('pause').then(() => toast('Pausing before the next stroke')));
$('#run-stop').addEventListener('click', (e) => {
  if (twice('run-stop', e.currentTarget, 'Stop after this stroke')) runAct('stop');
});

// Before it goes: where the pens will touch, and the way to the strip
let touchData = null, touchesFor = null, touchesQ = null;
$('#show-touches').checked = UI.touches;
$('#show-touches').addEventListener('change', (e) => { setUi('touches', e.target.checked); drawTouches(); });
$('#live-xy').addEventListener('change', () => drawTouches());
$('#live-same').addEventListener('change', () => loadTouches());
// As the Live button would go: on the same sheet or not, the hidden pens left out
async function loadTouches() {
  const skip = [...hiddenLayers].filter((t) => /^T\d+$/.test(t)).join(',');
  const q = `same=${$('#live-same').checked}&skip=${encodeURIComponent(skip)}`;
  if (curPage !== 'plot' || !preview || !preview.stats || (touchesFor === preview && touchesQ === q)) return;
  touchesFor = preview;
  touchesQ = q;
  try { touchData = await (await fetch(`/api/live/preview?${q}`)).json(); } catch { touchData = null; }
  drawTouches();
  renderLive();
}
function drawTouches() {
  const g = $('#touch-layer');
  g.textContent = '';
  if (!touchData || !UI.touches) return;
  const xy = $('#live-xy').checked && touchData.strip;
  let out = '';
  for (const st of touchData.steps) {
    out += `<path class="touch-dot" style="stroke:${esc(st.color || '#888')}" d="${st.pts.map((p) => `M${p[0]} ${p[1]}h.001`).join('')}"/>`;
    if (st.length) out += `<circle class="touch-len" style="stroke:${esc(st.color || '#888')}" cx="${st.length[0]}" cy="${st.length[1]}" r="1.2"><title>${esc(st.name || st.tool)}: its length, two touches</title></circle>`;
    if (xy) {
      const a = touchData.strip.squares[0];
      out += `<line class="touch-way" style="stroke:${esc(st.color || '#888')}" x1="${a[0]}" y1="${a[1]}" x2="${st.start[0]}" y2="${st.start[1]}"/>`;
    }
  }
  if (xy) for (const [x, y, side] of touchData.strip.squares) out += `<rect class="touch-strip" x="${x - side / 2}" y="${y - side / 2}" width="${side}" height="${side}"/>`;
  g.innerHTML = out;
}

// The program: the pens in order, passes and pauses. Empty in the job: each pen once
function programNow() {
  if ((S.job.program || []).length) return S.job.program.map((p) => ({ ...p }));
  const tools = preview && preview.plan ? preview.plan.filter((x) => x.kind === 'tool').map((x) => (x.aliases && x.aliases[0]) || x.tool) : [];
  return (tools.length ? tools : stripPens().map((p) => p.id)).map((tool) => ({ kind: 'pen', tool, note: '' }));
}
const saveProgram = async (p) => setState(await api('PATCH', '/api/job', { program: p }));
function renderProgram() {
  if (!S || curPage !== 'plot') return;
  const seen = {};
  fill($('#program'), programNow().map((p, i) => {
    const tools = `<span class="pact"><button class="icon" data-act="up" title="Earlier" aria-label="Earlier">↑</button>
      <button class="icon" data-act="down" title="Later" aria-label="Later">↓</button>
      ${p.kind === 'pen' ? '<button class="icon" data-act="again" title="Another pass of this pen" aria-label="Another pass">⧉</button>' : ''}
      <button class="icon" data-act="pause" title="A pause after this" aria-label="Pause after">⏸</button>
      <button class="icon" data-act="del" title="Remove" aria-label="Remove">×</button></span>`;
    if (p.kind === 'pause') {
      return `<li class="pause" data-i="${i}"><span class="pn">${i + 1}</span>⏸
        <input data-act="note" value="${esc(p.note)}" placeholder="What to do: tape, overlay…" aria-label="What to do">${tools}</li>`;
    }
    const t = S.tools[p.tool], auto = t && t.alias ? `Auto (${t.alias})` : 'Auto';
    seen[p.tool] = (seen[p.tool] || 0) + 1;
    return `<li data-i="${i}"><span class="pn">${i + 1}</span><i class="swatch dot" style="background:${esc(t ? t.color : '#888')}"></i>
      <span class="pname">${esc(t ? t.name || p.tool : p.tool)}${seen[p.tool] > 1 ? ` <span class="badge">pass ${seen[p.tool]}</span>` : ''}</span>
      <select data-act="from" aria-label="Take the pen from" title="The holder this step takes its pen from, drawn as sliced. Later passes follow">
        ${opt('', p.holder == null ? '' : String(p.holder), auto)}${holderOpts(p.holder)}</select>${tools}</li>`;
  }).join('') || '<li class="note">Paint something first.</li>');
}
$('#program').addEventListener('click', (e) => {
  const act = e.target.dataset.act, li = e.target.closest('li[data-i]');
  if (!li || !act || act === 'note' || act === 'from') return;
  const p = programNow(), i = +li.dataset.i;
  if (act === 'up' && i) [p[i - 1], p[i]] = [p[i], p[i - 1]];
  else if (act === 'down' && i < p.length - 1) [p[i + 1], p[i]] = [p[i], p[i + 1]];
  else if (act === 'again') p.splice(i + 1, 0, { ...p[i] });
  else if (act === 'pause') p.splice(i + 1, 0, { kind: 'pause', tool: null, note: '' });
  else if (act === 'del') p.splice(i, 1);
  saveProgram(p);
});
$('#program').addEventListener('change', (e) => {
  const act = e.target.dataset.act, i = +(e.target.closest('li') || { dataset: {} }).dataset.i;
  if (act !== 'note' && act !== 'from') return;
  const p = programNow();
  if (act === 'note') p[i].note = e.target.value;
  else p.forEach((x, j) => { if (j >= i && x.kind === 'pen' && x.tool === p[i].tool) x.holder = e.target.value ? +e.target.value : null; });
  e.target.blur();
  saveProgram(p);
});
$('#prog-pause').addEventListener('click', () => saveProgram([...programNow(), { kind: 'pause', tool: null, note: '' }]));
$('#prog-reset').addEventListener('click', () => saveProgram([]));

// The card: whatever the run needs from you, on every page
let restart = null;         // {id, op, done, paper} being chosen
const opLabel = (o, i) => `${i + 1} · ${o.kind === 'pause' ? `Pause${o.note ? ': ' + o.note : ''}` : o.name}`;
// Which holder a step of the run takes its pen from: the paths stay as sliced
const stepLocked = (r, i) => r.status === 'running' && (i < r.op || (i === r.op && !r.waiting && !r.error));
const holderSelect = (r, i) => `<select class="op-holder" data-op="${i}" aria-label="Take the pen of step ${i + 1} from" ${stepLocked(r, i) ? 'disabled' : ''}>
  ${r.ops[i].holder == null ? opt('', '', '?') : ''}${holderOpts(r.ops[i].holder)}</select>`;
const penFrom = (r, i) => (r.ops[i] && r.ops[i].kind === 'pen' ? `<label class="stack">Pen from ${holderSelect(r, i)}</label>` : '');
function renderRunSteps(r) {
  const box = $('#run-steps-box');
  box.hidden = !r || r.status === 'done';
  if (box.hidden) return;
  fill($('#run-steps'), r.ops.map((o, i) => {
    const cls = i < r.op ? 'past' : i === r.op ? 'now' : '';
    if (o.kind === 'pause') return `<li class="pause ${cls}"><span class="pn">${i + 1}</span>⏸ <span class="pname">${esc(o.note || 'Pause')}</span></li>`;
    return `<li class="${cls}"><span class="pn">${i + 1}</span><i class="swatch dot" style="background:${esc(o.color || '#888')}"></i>
      <span class="pname" title="${o.strokes} strokes">${esc(o.name)}</span>${holderSelect(r, i)}</li>`;
  }).join(''));
}
async function pickStepHolder(e) {
  const s = e.target.closest('.op-holder');
  if (!s || !s.value) return;
  s.blur();
  await api('POST', '/api/run/pen', { op: +s.dataset.op, holder: +s.value });
  toast(`Step ${+s.dataset.op + 1}: pen from ${holderT(+s.value)}`);
  pollPrinter();
}
$('#run-steps').addEventListener('change', pickStepHolder);
$('#run-card').addEventListener('change', pickStepHolder);
function restartFields(r) {
  if (!restart || restart.id !== r.id) restart = { id: r.id, op: r.op, done: r.done, paper: 'same' };
  const o = r.ops[restart.op] || r.ops[0];
  const paper = [['same', 'No, it did not move'], ['back', 'I put it back: touch again'], ['new', 'New sheet: from the start']];
  return `<fieldset class="seg-f"><legend>Did the paper move?</legend>${paper.map(([v, l]) =>
    `<label><input type="radio" name="paper" value="${v}" ${restart.paper === v ? 'checked' : ''}> ${l}</label>`).join('')}</fieldset>
    ${restart.paper === 'new' ? '' : `<div class="restart-at">${penFrom(r, restart.op)}<label class="stack">From step
      <select id="rs-op">${r.ops.map((x, i) => `<option value="${i}" ${i === restart.op ? 'selected' : ''}>${esc(opLabel(x, i))}</option>`).join('')}</select></label>
      ${o.kind === 'pen' ? `<label class="stack">Stroke, of ${o.strokes}
        <input id="rs-stroke" type="number" min="1" max="${Math.max(1, o.strokes)}" value="${Math.min(o.strokes, restart.done - o.start + 1)}"></label>
        <div class="rs-b"><button data-rs="-10">−10</button><button data-rs="-1">−1</button><button data-rs="1">+1</button>
        <button data-rs="start" title="This step's first stroke">Start</button></div>` : ''}</div>`}`;
}
// On the Plot page the card sits at the top of the side column: over neither the canvas nor the panels
const cardHome = $('#run-card').parentElement;
function placeRunCard(card, fresh) {
  const side = $('#side'), dock = curPage === 'plot' && getComputedStyle(side).position === 'fixed';
  card.classList.toggle('docked', dock);
  if (dock && side.firstElementChild !== card) side.prepend(card);
  else if (!dock && card.parentElement !== cardHome) cardHome.append(card);
  if (dock && fresh) side.scrollTop = 0;
}
function renderRun() {
  renderLive();
  const r = theRun(), card = $('#run-card'), ban = $('#run-banner');
  renderRunSteps(r);
  if (!r) { card.hidden = ban.hidden = true; drawRunLayer(null); return; }
  const free = (r.swaps || []).filter((s) => ['free', 'out'].includes(s.state));
  ban.hidden = !free.length || !!r.waiting;
  if (!ban.hidden) {
    fill(ban, free.map((s) => `<span>Holder <b>${esc(holderT(s.holder))}</b> is free: put in <b>${esc(s.name)}</b>${s.state === 'out' ? ' (pen out)' : ''}</span>
      <button data-swap="${s.holder}">Done</button>`).join(''));
  }
  const going = r.status === 'running', err = r.error;
  const ended = ['failed', 'interrupted', 'stopped'].includes(r.status);
  if (!(going && (r.waiting || err)) && !ended) { card.hidden = true; drawRunLayer(curPage === 'plot' && going ? r : null); return; }
  if (cardBusy()) return;
  const fresh = card.hidden;
  card.hidden = false;
  card.className = `run-card ${err || r.status === 'failed' || r.status === 'interrupted' ? 'bad' : ''}`;
  placeRunCard(card, fresh);
  const where = `Stroke ${r.done} of ${r.total}, step ${Math.min(r.op + 1, r.ops.length)} of ${r.ops.length}`;
  let body;
  if (going && err) {
    const names = { retry: 'Retry', skip: 'Skip this pen', tare: 'Tare', stop: 'Stop the run' };
    body = `<h2>${esc(err.title)}</h2><p>${esc(err.hint)}</p><pre>${esc(err.message)}</pre><p class="note">${where}. Pen up, motors on.</p>
      ${penFrom(r, r.op)}<div class="buttons">${err.actions.map((a) => `<button data-run="${a}" class="${a === 'retry' ? 'primary' : a === 'stop' ? 'danger' : ''}">${names[a]}</button>`).join('')}
      <button data-goto="machine">Machine</button></div>`;
  } else if (going) {
    const put = /^put /.test(r.waiting) ? (r.swaps || []).find((s) => s.state !== 'done') : null;
    const m = /holder (\d+)$/.exec(r.waiting || '');
    const load = m ? +m[1] : put && put.holder;
    body = `<h2>${esc(r.waiting || 'Paused')}</h2><p class="note">${where}.${load ? ' The switch closing goes on by itself.' : ''}</p>
      ${penFrom(r, r.op)}<div class="buttons"><button class="primary" data-run="continue">${load ? 'It is in' : 'Continue'}</button>
      <button class="danger" data-run="stop">Stop the run</button><button data-goto="machine">Machine</button></div>`;
  } else {
    const dead = printer && printer.klippy && printer.klippy !== 'ready';
    const title = { failed: (err && err.title) || 'The run failed', interrupted: 'The run was cut off', stopped: 'The run was stopped' }[r.status];
    body = `<h2>${esc(title)}</h2>${err ? `<p>${esc(err.hint)}</p><pre>${esc(err.message)}</pre>` : ''}
      <p class="note">It reached stroke ${r.done} of ${r.total}.</p>
      ${dead ? `<div class="buttons"><button data-m="restart" class="primary">Restart firmware</button></div>` : ''}
      ${restartFields(r)}
      <div class="buttons"><button class="primary" data-act="go" ${dead ? 'disabled' : ''}>Go on</button>
      <button data-goto="machine">Machine</button><button data-act="forget">Forget this run</button></div>`;
  }
  fill(card, body);
  drawRunLayer(r);
}
const cardBusy = () => { const a = document.activeElement; return !!a && $('#run-card').contains(a) && a.matches('input[type=number], select'); };

function setRestart(op, done) {
  const r = theRun(), o = r.ops[op];
  restart.op = op;
  restart.done = done == null ? o.start : Math.max(o.start, Math.min(o.start + o.strokes, done));
  if (document.activeElement) document.activeElement.blur();
  renderRun();
}
$('#run-card').addEventListener('change', (e) => {
  const r = theRun();
  if (e.target.name === 'paper') { restart.paper = e.target.value; return renderRun(); }
  if (e.target.id === 'rs-op') return setRestart(+e.target.value);
  if (e.target.id === 'rs-stroke') setRestart(restart.op, r.ops[restart.op].start + (+e.target.value || 1) - 1);
});
$('#run-card').addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.goto) return showPage(b.dataset.goto);
  if (b.dataset.rs) {
    const o = theRun().ops[restart.op];
    return setRestart(restart.op, b.dataset.rs === 'start' ? o.start : restart.done + +b.dataset.rs);
  }
  if (b.dataset.m === 'restart') {
    if (twice('fw', b, 'Restart the firmware')) { await api('POST', '/api/printer/restart'); toast('Restarting Klipper'); }
    return;
  }
  if (b.dataset.run) {
    if (b.dataset.run === 'stop' && !twice('run-stop2', b, 'Stop the run')) return;
    return runAct(b.dataset.run);
  }
  if (b.dataset.act === 'forget') {
    if (twice('run-forget', b, 'Forget this run: it can no longer be restarted')) { await api('DELETE', '/api/run'); restart = null; pollPrinter(); }
  } else if (b.dataset.act === 'go') {
    if (!twice('run-go', b, 'Go on: the machine homes and moves')) return;
    await api('POST', '/api/run/restart', restart.paper === 'new' ? { paper: 'new' } : { paper: restart.paper, op: restart.op, done: restart.done });
    restart = null;
    toast('Going on');
    pollPrinter();
  }
});
$('#run-banner').addEventListener('click', (e) => {
  const b = e.target.closest('[data-swap]');
  if (b) runAct('swap_done', { holder: +b.dataset.swap });
});

// On the canvas: what this step has drawn, dim; where it goes on, bright
let runDrawn = '';
const runPaths = {};
async function drawRunLayer(r) {
  const g = $('#run-layer');
  if (!r) { if (runDrawn) { g.textContent = ''; runDrawn = ''; } return; }
  const op = restart && restart.id === r.id && r.status !== 'running' ? restart.op : Math.min(r.op, r.ops.length - 1);
  const done = restart && restart.id === r.id && r.status !== 'running' ? restart.done : r.done;
  const o = r.ops[op], sig = `${r.id}/${op}/${done}`;
  if (sig === runDrawn) return;
  runDrawn = sig;
  g.textContent = '';
  if (!o || o.kind !== 'pen') return;
  const key = `${r.id}/${op}`;
  try { runPaths[key] = runPaths[key] || await api('GET', `/api/run/ops/${op}`); } catch { return; }
  if (runDrawn !== sig) return;
  const at = done - o.start;
  g.innerHTML = runPaths[key].paths.map((p, i) => (i > at + 30 ? '' :
    `<polyline class="${i < at ? 'run-done' : i === at ? 'run-next' : 'run-todo'}" points="${p.map((q) => q.join(',')).join(' ')}"/>`)).join('');
}
