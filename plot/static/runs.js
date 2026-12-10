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
$('#live').addEventListener('click', () => openLiveDialog());

// The Live dialog (2026-12-10, user: the plan and the settings before anything moves): the run step by step as it
// will go (holders, swaps, pauses, touches, primes), the sheet, XY, the mode and what is set apart, a few switches
// for this run only (not saved: the Settings page keeps the rest), then Start.
const RUN_SWITCHES = [['vacuum', 'Vacuum bed fans on for the run, off after'], ['prime', 'Prime each pen after its pick'],
  ['boop', 'Two taps on the head pause it'], ['demo', 'Demo: tunes, a reveal park']];
let liveDlg = null;             // {same, xy, own: {key: value} for this run, data: /api/live/preview}
async function openLiveDialog() {
  const strip = printer && printer.strip;
  liveDlg = { same: $('#live-same').checked, xy: !!strip && xyWanted(), own: {}, data: null, loading: true };
  renderLiveDialog();
  $('#dlg-live').showModal();
  try { liveSet = await api('GET', '/api/settings'); } catch { /* said */ }
  if (!livePresets) { try { livePresets = await api('GET', '/api/settings/live-presets'); } catch { livePresets = {}; } }
  await liveDialogData();
}
async function liveDialogData() {
  const skip = [...hiddenLayers].filter((t) => /^T\d+$/.test(t)).join(',');
  liveDlg.loading = true;
  renderLiveDialog();
  try { liveDlg.data = await api('GET', `/api/live/preview?same=${liveDlg.same}&skip=${encodeURIComponent(skip)}`); }
  catch { liveDlg.data = null; }
  liveDlg.loading = false;
  renderLiveDialog();
}
function liveDialogHtml() {
  const L = liveDlg, d = L.data, st = preview && preview.stats, strip = printer && printer.strip;
  const val = (k) => (k in L.own ? L.own[k] : liveSet ? liveVal(k) : null);
  const mode = liveSet && liveSet.live_mode, changed = Object.entries((liveSet && liveSet.live_changed) || {});
  const plan = (d && d.plan) || [];
  const steps = plan.map((x, i) => {
    if (x.pause !== undefined) return `<tr class="pause"><td class="mono">${i + 1}</td><td colspan="5">⏸ pause${x.pause ? `: ${esc(x.pause)}` : ''} <span class="note">the pen home, Continue goes on</span></td></tr>`;
    const empty = x.holder && !x.swap && isIn(x.holder) === false && !(printer && printer.carried === x.holder);
    const alone = x.holder && ((S.holders.find((h) => h.holder === x.holder) || {}).tag || {}).ignore;
    const from = x.swap ? `<b class="warn" title="Put in by hand when asked">swap into ${esc(holderT(x.swap))} (${x.swap})</b>`
      : x.holder ? `${esc(holderT(x.holder))} <span class="note">(${x.holder})</span>${empty ? ' <b class="bad" title="Its switch says nothing is in it: the run stops at its pick. Load it, or give its colours another pen">empty!</b>' : ''}${alone ? ' <b class="warn" title="You said to leave this holder alone (Pens page)">left alone</b>' : ''}`
      : '<span class="note">carried</span>';
    const primed = !x.prime ? '<span class="note">no prime</span>' : x.purge ? `purge box${x.paper_purge ? ' + paper' : ''}` : 'PRIME_PEN';
    return `<tr><td class="mono">${i + 1}</td><td><i class="swatch dot" style="background:${esc(x.color || '#888')}"></i> ${esc(x.name || x.tool)} <span class="note">${esc(x.tool || '')}</span></td>
      <td>${from}</td><td class="mono">${x.strokes} · ${num(x.mm / 1000, 2)} m</td><td class="mono">${x.touches}</td><td>${primed}</td></tr>`;
  }).join('');
  const swaps = plan.filter((x) => x.swap).length, pauses = plan.filter((x) => x.pause !== undefined).length;
  const [, hard] = splitProblems(preview ? preview.problems : []);
  const vac = printer && printer.vacuum, noPin = vac && vac.on == null;
  return `<div class="ld-top">
      <div class="seg" role="group" aria-label="Sheet"><button data-ld-same="0" class="${L.same ? '' : 'on'}" title="Touch the sheet from scratch">New sheet</button>
        <button data-ld-same="1" class="${L.same ? 'on' : ''}" title="Keep the touches of the last run: the sheet has not moved">Same sheet</button></div>
      <label class="check" title="${strip ? 'Measure each pen on the touch strip after it is picked up' : 'No surveyed touch strip'}"><input type="checkbox" data-ld-xy${L.xy ? ' checked' : ''}${strip ? '' : ' disabled'}> XY on the strip</label>
    </div>
    <h3>Steps <span class="note">${L.loading ? 'reading…' : d ? `${plan.filter((x) => x.pause === undefined).length} pen step${plan.length === 1 ? '' : 's'}${swaps ? ` · ${swaps} swap${swaps > 1 ? 's' : ''} by hand` : ''}${pauses ? ` · ${pauses} pause${pauses > 1 ? 's' : ''}` : ''} · ~${d.touches} touches${st ? ` · ~${Math.round(st.time_s / 60)} min of drawing` : ''}` : 'nothing to plot'}</span></h3>
    <div class="ld-steps"><table><thead><tr><th>#</th><th>Pen</th><th>From</th><th>Strokes</th><th>Touches</th><th>Prime</th></tr></thead><tbody>${steps || '<tr><td colspan="6" class="note">—</td></tr>'}</tbody></table></div>
    <h3>Settings <span class="note">${liveSet ? (mode ? `preset ${esc(mode)}` : changed.length ? 'set by hand' : '') : ''}</span></h3>
    <div class="row wrap">${Object.keys(livePresets || {}).map((n) => `<button class="small${n === mode ? ' on' : ''}" data-ld-preset="${esc(n)}" title="Set every live setting to ${esc(n)} (saved)">${esc(n)}</button>`).join('')}
      <span class="note">${changed.length ? `apart from the defaults: ${changed.map(([k, v]) => `${esc(k)} ${esc(JSON.stringify(v))}`).join(', ')}` : 'the defaults'}</span></div>
    <div class="ld-switches"><span class="note">This run only:</span>${RUN_SWITCHES.map(([k, l]) => `<label class="check${k in L.own ? ' own' : ''}" title="${esc(k)}${k in L.own ? ': this run only, saved: ' + (liveVal(k) ? 'on' : 'off') : ''}"><input type="checkbox" data-ld-own="${k}"${val(k) ? ' checked' : ''}> ${esc(l)}${k === 'vacuum' && noPin ? ' <span class="note">(no fans on this printer)</span>' : ''}</label>`).join('')}</div>
    ${liveFitHtml()}
    ${S.job.purge ? '' : '<p class="note">No purge box: pens prime by PRIME_PEN beside the strip (Plot page, Run settings: draw one on the bed).</p>'}
    ${d && d.error ? `<p class="ld-problems">Can't run live: ${esc(d.error)}</p>` : ''}
    ${hard.length ? `<ul class="problems ld-problems">${hard.map((x) => `<li>${penWords(x)}</li>`).join('')}</ul>` : ''}
    <div class="ld-foot"><button data-ld="settings" title="Every live setting, on the Settings page">All settings…</button><span class="grow"></span>
      <button data-close>Cancel</button>
      <button class="primary" data-ld="start"${!st || !st.draw_mm || !d || !plan.length ? ' disabled' : ''} title="The machine moves">Start: the machine moves</button></div>`;
}
// The camera fit as the run will take it: on, how old (another sheet since?), or marks never found
function liveFitHtml() {
  const fit = S.job.fit, n = S.job.marks.length;
  if (!fit) return n ? `<p class="ld-problems">${n} camera marks, not found: plotted as designed (Plot page, Camera marks: Find marks)</p>` : '';
  const age = Date.now() / 1000 - fit.at, old = age > FIT_OLD_S && S.job.fit_on;
  return `<p class="${old ? 'ld-problems' : 'note'}">Camera fit ${S.job.fit_on ? 'on' : '<b>off</b> (as designed)'}: ${fitWords(fit)}, found ${ago(age)}${old ? ': the same sheet still? Find the marks again' : ''}</p>`;
}
function renderLiveDialog() {
  if (!liveDlg) return;
  fill($('#live-dlg-body'), liveDialogHtml());
}
$('#dlg-live').addEventListener('change', (e) => {
  const t = e.target;
  if (t.dataset.ldXy !== undefined) { liveDlg.xy = t.checked; store.set('liveXy', t.checked); renderLive(); }
  else if (t.dataset.ldOwn) {
    const k = t.dataset.ldOwn;
    if (liveSet && t.checked === !!liveVal(k)) delete liveDlg.own[k]; else liveDlg.own[k] = t.checked;
  }
  renderLiveDialog();
});
$('#dlg-live').addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.ldSame !== undefined) {
    liveDlg.same = b.dataset.ldSame === '1';
    $('#live-same').checked = liveDlg.same;
    return liveDialogData();
  }
  if (b.dataset.ldPreset) {
    const r = await api('POST', '/api/settings/live-preset', { name: b.dataset.ldPreset });
    liveSet = { ...liveSet, live: r.live, live_mode: r.live_mode, live_changed: r.live_changed };
    touchesFor = null;
    toast(`Live settings: ${r.preset}`);
    return liveDialogData();
  }
  if (b.dataset.ld === 'settings') { $('#dlg-live').close(); showPage('settings'); return $('#live-section').scrollIntoView(); }
  if (b.dataset.ld === 'start') {
    b.disabled = true;
    const skip = [...hiddenLayers].filter((t) => /^T\d+$/.test(t));
    try {
      await api('POST', '/api/printer/live', { same_sheet: liveDlg.same, xy: liveDlg.xy, skip_tools: skip, settings: liveDlg.own });
    } catch { b.disabled = false; return; }
    $('#dlg-live').close();
    toast(Object.keys(liveDlg.own).length ? `Live plot started (this run: ${Object.entries(liveDlg.own).map(([k, v]) => `${k} ${v ? 'on' : 'off'}`).join(', ')})` : 'Live plot started');
    showPage('plot');
    pollPrinter();
  }
});
$('#dlg-live').addEventListener('close', () => { liveDlg = null; });

// The run's settings where the plot is planned (2026-12-10, user: every setting and mode of a plot in view): the
// mode, the switches, priming and its boxes (drawn on the bed, dragged there); the rest on the Settings page
const RUNSET_KEYS = [['vacuum', 'Vacuum bed fans for the run'], ['prime', 'Prime each pen after its pick'],
  ['xy_side', 'Strip XY by side touches'], ['boop', 'Two taps on the head pause'], ['demo', 'Demo: tunes, a reveal park']];
let boxDraw = null, boxDrag = null;     // 'purge' | 'paper_purge': the next drag on the bed sets that box
async function renderRunSet() {
  if (!S || curPage !== 'plot') return;
  if (!liveSet) { try { liveSet = await api('GET', '/api/settings'); } catch { return; } }
  if (!livePresets) { try { livePresets = await api('GET', '/api/settings/live-presets'); } catch { livePresets = {}; } }
  const mode = liveSet.live_mode, changed = Object.keys(liveSet.live_changed || {}), v = liveVal;
  const boxRow = (key, label, tip) => {
    const b = S.job[key];
    return `<label title="${esc(tip)}">${label}</label><div class="row wrap">
      ${b ? `<span class="mono">${b.map((x) => num(x, 1)).join(', ')}</span>` : '<span class="note">none</span>'}
      <button class="small${boxDraw === key ? ' on' : ''}" data-box="${key}" title="${esc(tip)}. Drag it on the bed (Esc: no)">${boxDraw === key ? 'Drag on the bed…' : b ? 'Redraw' : 'Draw'}</button>
      ${b ? `<button class="small" data-box-clear="${key}" title="No ${esc(label.toLowerCase())}">Clear</button>` : ''}</div>`;
  };
  fill($('#runset'), `<div class="row wrap"><span class="note">Preset</span>${Object.keys(livePresets).map((n) => `<button class="small${n === mode ? ' on' : ''}" data-rs-preset="${esc(n)}" title="Every live setting to ${esc(n)} (profiles/live.toml)">${esc(n)}</button>`).join('')}
      <span class="note">${mode ? '' : 'set by hand'}${changed.length ? `${mode ? '' : ' · '}${changed.length} apart from the defaults` : ''}</span></div>
    <div class="form">
    ${RUNSET_KEYS.map(([k, l]) => `<label></label><label class="check" title="${esc(k)} (saved: every run)"><input type="checkbox" data-rs="${k}"${v(k) ? ' checked' : ''}> ${esc(l)}</label>`).join('')}
    ${boxRow('purge', 'Purge box', 'A scrap board each pen primes on after its pick: straight lines, or circles with purge loops. None: PRIME_PEN by the strip')}
    ${boxRow('paper_purge', 'Paper purge', 'Paper a dry nib is woken on by long figure eights before each full purge (with a purge box only)')}
    <label>Purge</label><div class="note mono">${v('purge_loops') ? `${v('purge_loops')} loops r ${num(v('purge_r'), 1)} + ${v('purge_eights')} ∞` : `${v('purge_lines')} lines ${num(v('purge_gap'), 2)} apart, ≤ ${num(v('purge_len'), 0)} mm`}${S.job.paper_purge && S.job.purge ? ` · paper ∞ ×${v('paper_loops')} ${num(v('paper_w'), 0)} mm` : ''}${v('dry_dab') ? ` · dabs every ${num(v('dry_dab'), 0)} s drying` : ''}</div>
    <label>Z</label><div class="note mono">${v('mesh_pitch') ? `mesh first every ${num(v('mesh_pitch'), 0)} mm${v('mesh_force_g') ? ` by force ${num(v('mesh_force_g'), 0)} g` : ''}` : `touch every ${num(v('spacing'), 1)} mm`}${v('pen_ride_g') ? ` · pens ride ${num(v('pen_ride_g'), 0)} g` : ` · press ${num(v('press'), 2)}`}${v('squish') ? ` · squish ${num(v('squish'), 2)}` : ''}</div>
    </div>
    <div class="row"><button class="small" data-act="all-settings" title="Every live setting, grouped, with what each does">All live settings…</button></div>`);
  $('#runset-sum').textContent = `· ${mode || 'by hand'}${v('vacuum') ? ' · fans' : ''}${v('prime') ? ' · prime' : ''}${S.job.purge ? ' · purge box' : ''}`;
  drawPurges();
}
function drawPurges() {
  const g = $('#purge-layer');
  let out = '';
  if (S && curPage === 'plot') {
    for (const [key, cls, label] of [['purge', 'purge-box', 'Purge box'], ['paper_purge', 'paper-box', 'Paper purge']]) {
      const b = boxDrag && boxDrag.key === key ? boxDrag.box : S.job[key];
      if (!b) continue;
      const [x0, x1] = [Math.min(b[0], b[2]), Math.max(b[0], b[2])], [y0, y1] = [Math.min(b[1], b[3]), Math.max(b[1], b[3])];
      out += `<rect class="${cls}" x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}"><title>${label}: ${[x0, y0, x1, y1].map((x) => num(x, 1)).join(', ')}</title></rect>`;
    }
  }
  g.innerHTML = out;
}
$('#runset').addEventListener('change', (e) => {
  const k = e.target.dataset.rs;
  if (k) saveLive({ [k]: e.target.checked }).then(renderRunSet);
});
$('#runset').addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.rsPreset) {
    const r = await api('POST', '/api/settings/live-preset', { name: b.dataset.rsPreset });
    liveSet = { ...liveSet, live: r.live, live_mode: r.live_mode, live_changed: r.live_changed };
    touchesFor = null;
    toast(`Live settings: ${r.preset}`);
    renderLive();
    return renderRunSet();
  }
  if (b.dataset.box) {
    boxDraw = boxDraw === b.dataset.box ? null : b.dataset.box;
    if (boxDraw) flash(`Drag the ${boxDraw === 'purge' ? 'purge box' : 'paper purge'} on the bed`);
    return renderRunSet();
  }
  if (b.dataset.boxClear) {
    setState(await api('PATCH', '/api/job', { [b.dataset.boxClear]: null }));
    return renderRunSet();
  }
  if (b.dataset.act === 'all-settings') { showPage('settings'); $('#live-section').scrollIntoView(); }
});
// A box dragged on the bed: before the canvas's own tools see the pointer
svg.addEventListener('pointerdown', (e) => {
  if (!boxDraw || curPage !== 'plot' || e.button !== 0) return;
  e.stopImmediatePropagation();
  e.preventDefault();
  const p = worldPt(e);
  boxDrag = { key: boxDraw, a: [p.x, p.y], box: [p.x, p.y, p.x, p.y] };
  try { svg.setPointerCapture(e.pointerId); } catch { /* not a real pointer */ }
  drawPurges();
}, true);
svg.addEventListener('pointermove', (e) => {
  if (!boxDrag) return;
  e.stopImmediatePropagation();
  const p = worldPt(e);
  boxDrag.box = [boxDrag.a[0], boxDrag.a[1], p.x, p.y];
  drawPurges();
}, true);
svg.addEventListener('pointerup', async (e) => {
  if (!boxDrag) return;
  e.stopImmediatePropagation();
  const { key, box } = boxDrag;
  boxDrag = null;
  boxDraw = null;
  const b = [Math.min(box[0], box[2]), Math.min(box[1], box[3]), Math.max(box[0], box[2]), Math.max(box[1], box[3])].map((x) => +x.toFixed(1));
  if (b[2] - b[0] < 2 || b[3] - b[1] < 2) { toast('A box 2 mm a side at least: drag it again', true); drawPurges(); return renderRunSet(); }
  try {
    setState(await api('PATCH', '/api/job', { [key]: b }));
    toast(`${key === 'purge' ? 'Purge box' : 'Paper purge'}: ${b.join(', ')}`);
  } catch { /* said */ }
  renderRunSet();
}, true);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && boxDraw) { boxDraw = null; boxDrag = null; drawPurges(); renderRunSet(); }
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
  if (typeof drawMarks === 'function') drawMarks();
  if (!S || curPage !== 'plot') return drawPurges();
  renderRunSet();
  if (typeof renderMarks === 'function') (MK ? renderMarks() : loadMarks());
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
