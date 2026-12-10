// Limn plot - camera marks (Plot page): marks printed with the sheet, found by the tool camera, the plot fitted to
// where the print really lies (a shift, a turn, one scale), the drawings left where they were placed.
// 2026-12-10 (user): the camera's correction and turn weren't exposed (cards went through notebook scripts).
// Server: job.marks, job.fit, job.fit_on; /api/marks/presets, /api/job/marks/find. Uses app.js's globals.
'use strict';

let MK = null;                  // {presets, finder, age_s}
let markPick = false;           // the next click on the bed adds a mark there
let mkTimer = null;
const FIT_OLD_S = 20 * 60;      // a fit older than this: maybe another sheet (the cards refused theirs past it)

async function loadMarks() {
  if (!MK) MK = { presets: {} };
  try {
    if (!Object.keys(MK.presets).length) MK.presets = await api('GET', '/api/marks/presets');
    Object.assign(MK, await api('GET', '/api/job/marks/find'));
  } catch { /* the server comes back later */ }
  renderMarks();
  clearTimeout(mkTimer);
  if (MK.finder && !MK.finder.done) {
    mkTimer = setTimeout(async () => {
      await loadMarks();
      if (MK.finder && MK.finder.done) setState(await api('GET', '/api/state'));     // the fit, in the job now
    }, 1000);
  }
}
const fitAge = () => (S && S.job.fit ? Math.max(0, Date.now() / 1000 - S.job.fit.at) : null);
function fitWords(fit) {
  return `shift ${num(fit.shift[0], 2)}, ${num(fit.shift[1], 2)} mm · turn ${num(fit.rot, 2)}° · scale ${num(fit.scale, 4)} · ${num(fit.rms, 3)} mm rms, ${fit.n} marks`;
}
function ago(s) { return s < 90 ? `${Math.round(s)} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`; }
function renderMarks() {
  const el = $('#marks');
  if (!el || !S) return;
  const J = S.job, fit = J.fit, f = MK && MK.finder, busy = f && !f.done, age = fitAge();
  const rows = J.marks.map((m, i) => {
    const got = fit && fit.found[String(m.id)];
    const seen = f && f.marks && f.marks.find((x) => x.id === m.id);
    const res = got ? `<span class="mono" title="Found at ${num(got[0], 2)}, ${num(got[1], 2)}">${num(got[0] - m.x, 2)}, ${num(got[1] - m.y, 2)}</span>`
      : seen && f.done ? '<b class="bad" title="Not found in its picture">✕</b>' : '<span class="note">—</span>';
    return `<tr data-i="${i}"><td><input data-mk="id" type="number" min="0" max="49" step="1" value="${m.id}" aria-label="Its id"></td>
      <td><input data-mk="x" type="number" step="0.5" value="${num(m.x, 2)}" aria-label="X"></td><td><input data-mk="y" type="number" step="0.5" value="${num(m.y, 2)}" aria-label="Y"></td>
      <td>${res}</td><td><button class="icon" data-mk-del="${i}" title="No more this mark" aria-label="Remove">✕</button></td></tr>`;
  }).join('');
  const pct = f && f.n ? Math.round(100 * f.i / f.n) : 0;
  const finding = !f ? '' : busy ? `<b>finding…</b> ${f.i} / ${f.n}<div class="bar"><i style="width:${pct}%"></i></div>`
    : f.error ? `<span class="bad">⚠ ${esc(f.error)}</span>` : '';
  fill(el, `<p class="note">ArUco 4x4 marks printed with the sheet, where each should be. Found by the tool camera (the empty head moves), the plot goes where the print really is; the drawings stay placed.</p>
    <div class="row wrap"><span class="note">Load</span>${Object.entries((MK && MK.presets) || {}).map(([k, p]) => `<button class="small" data-mk-preset="${esc(k)}" title="${esc(p.note || '')}">${esc(k)}</button>`).join('')}
      <button class="small${markPick ? ' on' : ''}" data-mk-act="pick" title="Click on the bed where a mark is (Esc: no)">${markPick ? 'Click the bed…' : '+ Mark'}</button>
      ${J.marks.length ? '<button class="small danger" data-mk-act="clear" title="No camera marks (and no fit)">Clear</button>' : ''}</div>
    ${rows ? `<table class="mk-table"><thead><tr><th>id</th><th>X</th><th>Y</th><th title="Where it was found, less where it should be (mm)">off</th><th></th></tr></thead><tbody>${rows}</tbody></table>` : ''}
    <div class="row wrap"><button data-mk-act="find" ${J.marks.length < 2 || busy ? 'disabled' : ''} title="${J.marks.length < 2 ? 'Two marks at least' : 'The empty head goes over each mark, the tool camera finds it (press twice)'}">Find marks</button>
      ${finding ? `<span class="mk-job">${finding}</span>` : ''}</div>
    ${fit ? `<div class="mk-fit"><label class="check" title="Off: plotted where the drawings are placed, as designed"><input type="checkbox" data-mk-act="on"${J.fit_on ? ' checked' : ''}> Plot where the print is</label>
      <div class="mono note">${fitWords(fit)}</div>
      <div class="note${age > FIT_OLD_S ? ' warn' : ''}">found ${ago(age)}${age > FIT_OLD_S ? ': the same sheet still? Find again' : ''} <button class="small" data-mk-act="unfit" title="Forget the fit: plotted as designed">Clear fit</button></div></div>` : ''}`);
  $('#marks-sum').textContent = fit ? `· ${J.fit_on ? 'fitted' : 'fit off'} ${num(fit.rot, 2)}°` : J.marks.length ? `· ${J.marks.length} marks, not found` : '';
  drawMarks();
}
async function saveMarks(marks) {
  try { setState(await api('PATCH', '/api/job', { marks })); } catch { /* said */ }
  renderMarks();
}
$('#marks').addEventListener('change', (e) => {
  const t = e.target, k = t.dataset.mk;
  if (k) {
    const i = +t.closest('tr').dataset.i, marks = S.job.marks.map((m) => ({ ...m }));
    marks[i][k] = k === 'id' ? Math.round(+t.value) : +t.value;
    return saveMarks(marks);
  }
  if (t.dataset.mkAct === 'on') api('PATCH', '/api/job', { fit_on: t.checked }).then(setState).then(renderMarks);
});
$('#marks').addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.mkDel !== undefined) return saveMarks(S.job.marks.filter((_, i) => i !== +b.dataset.mkDel));
  if (b.dataset.mkPreset) {
    const p = MK.presets[b.dataset.mkPreset];
    return saveMarks(p.marks.map(([id, x, y]) => ({ id, x, y })));
  }
  const act = b.dataset.mkAct;
  if (act === 'pick') { markPick = !markPick; if (markPick) flash('Click on the bed where the mark is'); return renderMarks(); }
  if (act === 'clear') return saveMarks([]);
  if (act === 'unfit') { setState(await api('PATCH', '/api/job', { fit: null })); return renderMarks(); }
  if (act === 'find') {
    if (!twice('mk-find', b, `The empty head goes over ${S.job.marks.length} marks, the camera finds them`)) return;
    try { Object.assign(MK, await api('POST', '/api/job/marks/find')); } catch { return; }
    toast('Finding the marks');
    loadMarks();
  }
});
// A mark where the bed is clicked: the next free id, its place rounded to 0.1
svg.addEventListener('pointerdown', (e) => {
  if (!markPick || curPage !== 'plot' || e.button !== 0) return;
  e.stopImmediatePropagation();
  e.preventDefault();
  const p = worldPt(e), ids = new Set(S.job.marks.map((m) => m.id));
  let id = S.job.marks.length ? Math.max(...ids) + 1 : 40;
  while (ids.has(id) && id < 49) id++;
  markPick = false;
  saveMarks([...S.job.marks.map((m) => ({ ...m })), { id: id % 50, x: +p.x.toFixed(1), y: +p.y.toFixed(1) }]);
}, true);
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && markPick) { markPick = false; renderMarks(); } });

// On the bed: each mark where it should be (a square), where it was found (a cross), and the drawings as they will
// be plotted through the fit (dashed)
function drawMarks() {
  const g = $('#marks-layer');
  if (!g) return;
  let out = '';
  if (S && (curPage === 'plot' || curPage === 'draw')) {
    const fit = S.job.fit, m = fit && fit.matrix;
    for (const k of S.job.marks) {
      out += `<rect class="mk-want" x="${k.x - 2.5}" y="${k.y - 2.5}" width="5" height="5"><title>Mark ${k.id}: where it should be (${num(k.x, 1)}, ${num(k.y, 1)})</title></rect>`;
      const got = fit && fit.found[String(k.id)];
      if (got) {
        out += `<path class="mk-got" d="M${got[0] - 1.5} ${got[1]}h3M${got[0]} ${got[1] - 1.5}v3"><title>Mark ${k.id} found: ${num(got[0], 2)}, ${num(got[1], 2)}</title></path>`;
      }
    }
    if (m && S.job.fit_on && curPage === 'plot') {
      for (const o of S.job.objects) {
        const I = info(o.id);
        if (!I) continue;
        const [w, h] = I.size;
        const c = [[0, 0], [w, 0], [w, h], [0, h]].map(([x, y]) => toWorld(o.placement, { x, y }))
          .map((p) => [m[0][0] * p.x + m[0][1] * p.y + m[0][2], m[1][0] * p.x + m[1][1] * p.y + m[1][2]]);
        out += `<polygon class="mk-fitted" points="${c.map((p) => p.join(',')).join(' ')}"><title>${esc(o.id)} as plotted, through the fit</title></polygon>`;
      }
    }
  }
  g.innerHTML = out;
}
