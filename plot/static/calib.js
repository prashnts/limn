// Limn plot - Calibrate (Machine page): the calibration chain in one place, each step's state and how to run it.
// 2026-12-10 (user): the tool camera's calibration was hidden in the Scan tab, its board only in the A5 frame (gone
// with the vacuum bed); now its lens board prints on a B1 label (Printher), stuck on the bed anywhere it reaches.
// Uses app.js's globals: api, fill, esc, num, toast, twice, printer, store, $, $$; machine.js's gc, gc2.
'use strict';

let CAL = null;                 // /api/calibration: the tool camera (lens, its job), labels, the strip
let calTimer = null;
const calForm = store.get('calLabel', { board: 'b1-label', x: '', y: '' });

async function loadCalib() {
  try { CAL = await api('GET', '/api/calibration'); } catch { CAL = null; }
  renderCalib();
  clearTimeout(calTimer);
  const job = CAL && CAL.toolcam && CAL.toolcam.calibration;
  if (curPage === 'machine' && job && !job.done) calTimer = setTimeout(loadCalib, 2000);
}
const calAge = (d) => (d ? esc(String(d).slice(0, 16)) : '?');
// Where the camera looks now: the head plus the lens's offset (the guess before one is measured)
function camLooksAt() {
  const pos = printer && printer.position, L = CAL && CAL.toolcam && CAL.toolcam.lens;
  if (!pos) return null;
  const off = L && L.offset && (L.offset[0] || L.offset[1]) ? L.offset : [-29.0, 4.5];
  return [pos[0] + off[0], pos[1] + off[1]];
}
function renderCalib() {
  const el = $('#calib');
  if (!el) return;
  if (!CAL) return fill(el, '<p class="note">Reading…</p>');
  const T = CAL.toolcam || {}, L = T.lens, job = T.calibration, busy = job && !job.done;
  const lens = !T.lens && T.error ? `<span class="bad">tool camera: ${esc(T.error)}</span>`
    : L ? `${calAge(L.date)} · <b>${num(L.rms_mm, 3)} mm</b> rms on ${esc(L.board || '?')}${L.stale ? ' · <b class="warn">stale</b>' : ''}`
      : '<b class="warn">none yet</b>';
  const off = L && L.offset && (L.offset[0] || L.offset[1]);
  const centre = !L ? '<span class="note">after the lens</span>'
    : off ? `${num(L.offset[0], 2)}, ${num(L.offset[1], 2)} mm · ${calAge(L.offset_date)}${L.offset_stale ? ' · <b class="warn">from the lens before: measure again</b>' : ''}`
      : '<b class="warn">not measured</b>';
  const pct = job && job.n ? Math.round(100 * job.i / job.n) : 0;
  const rep = job && job.report;
  const jobLine = !job ? '' : busy ? `<b>${esc(job.what)}…</b> ${job.i} / ${job.n}<div class="bar"><i style="width:${pct}%"></i></div>`
    : job.error ? `<span class="bad">⚠ ${esc(job.what)}: ${esc(job.error)}</span>`
      : rep && rep.rms_mm != null ? `last: ${esc(job.what)} ${num(rep.rms_mm, 3)} mm rms${rep.saved ? ', saved' : ''}` : '';
  const labels = Object.keys(CAL.labels || {}), lb = CAL.labels[calForm.board] ? calForm.board : labels[0];
  const spec = CAL.labels[lb] || {};
  const printerSet = !!CAL.label_printer;
  const looks = camLooksAt();
  const st = CAL.strip;
  fill(el, `<ol class="cal-steps">
    <li><b>Load cell</b> <span class="note">zero with nothing touching the head</span>
      <div class="row wrap"><span class="mono">${printer && printer.lit && printer.lit.grams != null ? `${num(printer.lit.grams, 1)} g now` : ''}</span>
        <button class="small" data-cal="tare" title="LIT_TARE: nothing touching the head">Tare</button></div></li>
    <li><b>Tool camera: its lens</b> <span class="note">${lens}</span>
      <ol class="cal-sub">
        <li>Print its board: ${labels.length > 1 ? `<select data-calf="board">${labels.map((k) => opt(k, lb)).join('')}</select>` : `<span class="mono">${esc(lb || '')}</span>`}
          <span class="note">${spec.page ? `${spec.page[0]} × ${spec.page[1]} mm label, ${spec.squares[0]} × ${spec.squares[1]} squares of ${spec.square} mm` : ''}</span>
          <div class="row wrap">${printerSet ? `<button class="small" data-cal="preview" title="What Printher would print (nothing printed)">Preview</button>
            <button class="small" data-cal="print" title="Print it on Printher, on the next whole label (press twice)">Print the label</button>`
            : '<span class="note">No label printer: Settings, Printer and cameras, Label printer</span>'}
            <a class="button small" href="/api/calibration/label.svg?board=${encodeURIComponent(lb || '')}" target="_blank" title="The label as an SVG (mm): print it at 100 %">SVG</a></div>
          <div id="cal-preview"></div></li>
        <li>Stick it flat on the bed, square to the axes, where the empty head's camera reaches (its centre about X 10 to 110, Y 20 to 150): nothing else under it.</li>
        <li>Its centre on the bed: <span class="row nowrap cal-at"><input data-calf="x" type="number" step="0.5" value="${esc(String(calForm.x))}" placeholder="X" aria-label="X">
          <input data-calf="y" type="number" step="0.5" value="${esc(String(calForm.y))}" placeholder="Y" aria-label="Y"><span class="note">mm</span>
          <button class="small" data-cal="here" ${looks ? '' : 'disabled'} title="${looks ? `Where the camera looks now: ${num(looks[0], 1)}, ${num(looks[1], 1)} (the head${L && off ? ' and the lens offset' : ' and the offset guessed'}). Jog the empty head until the label's middle is in the camera's picture (Cameras)` : 'The head\'s place isn\'t known'}">Here</button></span></li>
        <li>The empty head sweeps ±9 mm round it, 49 pictures (~2 min), the lens is fitted and kept under 0.3 mm rms.
          <div class="row wrap"><button data-cal="lens" ${busy ? 'disabled' : ''} title="The empty head only: dock the tool first (press twice)">Calibrate the lens</button>
            <button class="small" data-cal="stop" ${busy ? '' : 'disabled'} title="Stop after the picture it is taking">Stop</button></div>
          ${jobLine ? `<div class="job">${jobLine}</div>` : ''}</li>
      </ol></li>
    <li><b>Tool camera: its centre</b> <span class="note">${centre}</span>
      <div class="note">From crosses the reference pen plots: on the Scan tab, Offset crosses, plot them, then Measure offset (the paper's Z from the run's touches).</div>
      <div class="row"><button class="small" data-goto="scan" title="The Scan tab: the tool camera's calibration">Scan tab</button></div></li>
    <li><b>Touch strip</b> <span class="note">${st ? `surveyed ${calAge(st.surveyed)}, ${st.squares} squares` : '<b class="warn">not surveyed</b>'}</span>
      <div class="note mono">python -m plot.xytouch place X Y · survey (with any pen)</div></li>
    <li><b>Vacuum bed</b> <span class="note">${printer && printer.vacuum ? (printer.vacuum.on ? 'fans on' : 'fans off') : 'no sensor'}${printer && printer.vacuum && printer.vacuum.suction != null ? ` · suction ${num(printer.vacuum.suction, 0)} Pa` : ''}</span>
      <div class="row"><button class="small" data-cal="vacstatus" title="VACUUM_STATUS: the fans, the suction (the room read with the fans off 5 s)">Status</button></div></li>
  </ol>`);
}
$('#calib').addEventListener('change', (e) => {
  const k = e.target.dataset.calf;
  if (!k) return;
  calForm[k] = k === 'board' ? e.target.value : e.target.value;
  store.set('calLabel', calForm);
  if (k === 'board') renderCalib();
});
$('#calib').addEventListener('click', async (e) => {
  const b = e.target.closest('[data-cal]');
  if (!b) return;
  const act = b.dataset.cal, board = calForm.board in (CAL.labels || {}) ? calForm.board : Object.keys(CAL.labels || {})[0];
  if (act === 'tare') return gc('LIT_TARE').then(() => toast('LIT tared'));
  if (act === 'vacstatus') return gc('VACUUM_STATUS').then(() => toast('In the console'));
  if (act === 'here') {
    const at = camLooksAt();
    if (!at) return;
    calForm.x = +at[0].toFixed(1);
    calForm.y = +at[1].toFixed(1);
    store.set('calLabel', calForm);
    return renderCalib();
  }
  if (act === 'preview') {
    b.disabled = true;
    try {
      const r = await fetch('/api/calibration/label', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ board }) });
      if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
      const url = URL.createObjectURL(await r.blob());
      fill($('#cal-preview'), `<img class="cal-label" src="${url}" alt="The label as Printher would print it">`);
    } catch (err) { toast(String(err.message || err), true); }
    b.disabled = false;
    return;
  }
  if (act === 'print') {
    if (!twice('cal-print', b, 'Print the label on Printher')) return;
    const r = await api('POST', '/api/calibration/label', { board, print: true });
    return toast(r.note || (r.printed ? 'Printed: stick it on the bed' : 'Sent to Printher'));
  }
  if (act === 'lens') {
    const x = +calForm.x, y = +calForm.y;
    if (calForm.x === '' || calForm.y === '' || !Number.isFinite(x) || !Number.isFinite(y)) return toast('Where is the label? Its centre, X and Y (Here: where the camera looks)', true);
    if (!twice('cal-lens', b, `The empty head sweeps round ${num(x, 1)}, ${num(y, 1)}: about 2 minutes of moves`)) return;
    await api('POST', '/api/toolcam/calibrate', { board, at: [x, y] });
    toast('Calibrating the lens: the head sweeps the label');
  }
  if (act === 'stop') await api('POST', '/api/toolcam/calibrate/stop');
  loadCalib();
});
