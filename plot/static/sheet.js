// Limn plot - the Sheet tab: stickers laid out on an A4 page (plot/sheet.py), printed, then cut half by half.
// The page is mm, y down, as printed. Each sticker's cut is coloured by the pass that reaches it
// (A: the half as it goes on the frame, B: turned 180 degrees), red where none does.
'use strict';

let SH = null;                  // the sheet, as the server says
let shSel = store.get('sheetSel', null);
let shVb = null;                // the view's viewBox: x, y, w, h (page mm)
let shDrag = null;
const shSvg = $('#sheet-svg');

const shItem = (id) => SH && SH.items.find((i) => i.id === id);
const passOf = (it) => (it.problems.length ? 'bad' : it.fits.length === 2 ? 'AB' : it.pass || 'bad');
const passLabel = (it) => (it.fits.length ? it.fits.join(' / ') : '✕');

async function onSheetPage() {
  if (!SH) sheetSet(await api('GET', '/api/sheet'));
  else sheetRender();
}
function sheetSet(s) {
  SH = s;
  if (shSel && !shItem(shSel)) shSel = null;
  sheetRender();
}
function sheetPick(id) {
  shSel = id;
  store.set('sheetSel', id);
  sheetRender();
}

// The view: fit the page, wheel zooms at the pointer, a drag on the paper pans
function sheetFit() {
  const r = shSvg.getBoundingClientRect();
  const [pw, ph] = SH ? SH.page : [210, 297];
  const pad = 8, k = Math.max((pw + 2 * pad) / Math.max(r.width, 1), (ph + 2 * pad) / Math.max(r.height, 1));
  const w = r.width * k, h = r.height * k;
  shVb = { x: pw / 2 - w / 2, y: ph / 2 - h / 2, w, h };
  shSvg.setAttribute('viewBox', `${shVb.x} ${shVb.y} ${shVb.w} ${shVb.h}`);
}
function shPt(e) {
  const p = shSvg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
  return p.matrixTransform(shSvg.getScreenCTM().inverse());
}
shSvg.addEventListener('wheel', (e) => {
  e.preventDefault();
  const p = shPt(e), k = Math.exp(e.deltaY * 0.0015);
  shVb = { x: p.x - (p.x - shVb.x) * k, y: p.y - (p.y - shVb.y) * k, w: shVb.w * k, h: shVb.h * k };
  shSvg.setAttribute('viewBox', `${shVb.x} ${shVb.y} ${shVb.w} ${shVb.h}`);
}, { passive: false });
new ResizeObserver(() => { if (curPage === 'sheet') sheetFit(); }).observe(shSvg);

function itemTransform(it, x = it.x, y = it.y) {
  const [x0, y0, x1, y1] = it.ink;
  return `translate(${x} ${y}) rotate(${it.rotate}) scale(${it.scale}) translate(${-(x0 + x1) / 2} ${-(y0 + y1) / 2})`;
}
const ringsD = (rings) => rings.map((r) => 'M' + r.map((p) => `${p[0]} ${p[1]}`).join('L') + 'Z').join('');

function sheetRender() {
  if (!SH || curPage !== 'sheet') return;
  if (!shVb) sheetFit();
  const [pw, ph] = SH.page;
  const out = [`<rect class="sh-paper" x="0" y="0" width="${pw}" height="${ph}"/>`];
  for (const r of SH.regions) out.push(`<path class="sh-reg sh-reg-${r.pass}" d="${r.d}"/>`);
  out.push(`<line class="sh-half" x1="0" y1="${SH.half}" x2="${pw}" y2="${SH.half}"/>`);
  for (const h of [0, 1]) {
    out.push(`<text class="sh-hl" x="3" y="${h * SH.half + 4}">half ${h + 1}</text>`);
  }
  for (const m of SH.marks) out.push(`<path class="sh-mark" d="${m.d}"><title>mark ${m.id}</title></path>`);
  for (const it of SH.items) {
    const href = `/api/sheet/files/${encodeURIComponent(it.id)}.svg?v=${encodeURIComponent(it.svg)}`;
    out.push(`<g class="sh-item${it.id === shSel ? ' sel' : ''}" data-id="${esc(it.id)}">
      <g class="sh-art" transform="${itemTransform(it)}"><image href="${href}" width="${it.size[0]}" height="${it.size[1]}"
        preserveAspectRatio="none"/></g>
      <path class="sh-cut sh-${passOf(it)}" d="${ringsD(it.cuts)}"/>
      <title>${esc(it.name)}: ${it.problems.length ? esc(it.problems.join(', ')) : `pass ${passLabel(it)}`}</title></g>`);
  }
  shSvg.innerHTML = out.join('');
  renderSheetSide();
}

// Side: the list, the selected sticker, the sheet
function renderSheetSide() {
  const list = $('#sheet-items');
  list.innerHTML = SH.items.length ? SH.items.map((it) => `<li class="${it.id === shSel ? 'on' : ''}" data-id="${esc(it.id)}">
      <span class="sh-badge sh-${passOf(it)}">${passLabel(it)}</span><span class="grow">${esc(it.name)}</span>
      <small class="mono">${num(it.w, 1)}×${num(it.h, 1)}</small>
      ${it.problems.length ? `<small class="sh-prob">${esc(it.problems.join(', '))}</small>` : ''}</li>`).join('')
    : '<li class="note">No stickers yet: Add stickers, or drop SVGs here.</li>';
  const it = shItem(shSel);
  $('#sheet-item').innerHTML = it ? `<div class="sheet-form">
      <label>Name<input data-k="name" value="${esc(it.name)}"></label>
      <label>Width mm<input type="number" data-k="width" step="0.5" min="1" value="${num(it.w, 2)}"></label>
      <label>Scale %<input type="number" data-k="scale" step="1" min="1" value="${num(it.scale * 100, 2)}"></label>
      <label>Cut<select data-k="cut">${['contour', 'outline', 'none'].map((c) => `<option${c === it.cut ? ' selected' : ''}>${c}</option>`).join('')}</select></label>
      ${it.cut === 'contour' ? `<label>Border mm<input type="number" data-k="margin" step="0.5" min="0" max="10" value="${num(it.margin, 2)}"></label>` : ''}
      <div class="row"><button data-act="rot-">⟲</button><button data-act="rot+">⟳</button>
        <button data-act="free" title="The first spot where it fits a pass and clears the others (F)">Find a spot</button></div>
      <div class="row"><button data-act="dup" title="Ctrl+D">Duplicate</button><button data-act="del" class="danger" title="Del">Remove</button></div>
      <p class="note">${it.problems.length ? esc(it.problems.join('; ')) : `Cut in pass ${passLabel(it)}`} · ${num(it.w, 1)} × ${num(it.h, 1)} mm</p>
    </div>` : '<p class="note">Click a sticker to change it.</p>';
  const per = (h, p) => SH.items.filter((i) => !i.problems.length && SH.items && i.half === h && i.pass === p).length;
  const bad = SH.items.filter((i) => i.problems.length).length;
  $('#sheet-info').innerHTML = `<div class="sheet-form">
      <label class="check"><input type="checkbox" data-s="marks"${SH.marks_on ? ' checked' : ''}> camera marks</label>
      <label>Gap mm<input type="number" data-s="gap" step="0.5" min="0" value="${num(SH.gap, 2)}"></label></div>
    <p class="note">Half 1: A ${per(0, 'A')}, B ${per(0, 'B')} · half 2: A ${per(1, 'A')}, B ${per(1, 'B')}${bad ? ` · <b class="sh-prob">${bad} not cut</b>` : ''}</p>
    <p class="note"><span class="sh-badge sh-A">A</span> the half's top edge on the frame's low X side, its left edge on low Y.
      <span class="sh-badge sh-B">B</span> the same half turned 180°. Both: either.</p>`;
}

async function shPatch(id, body) { sheetSet(await api('PATCH', `/api/sheet/items/${encodeURIComponent(id)}`, body)); }
async function shAct(act, it) {
  const url = `/api/sheet/items/${encodeURIComponent(it.id)}`;
  if (act === 'rot+' || act === 'rot-') return shPatch(it.id, { rotate: it.rotate + (act === 'rot+' ? 90 : -90) });
  if (act === 'free') return sheetSet(await api('POST', `${url}/free`));
  if (act === 'dup') { const r = await api('POST', `${url}/duplicate`); shSel = r.id; return sheetSet(r.state); }
  if (act === 'del') { shSel = null; return sheetSet(await api('DELETE', url)); }
}
$('#sheet-items').addEventListener('click', (e) => { const li = e.target.closest('li[data-id]'); if (li) sheetPick(li.dataset.id); });
$('#sheet-item').addEventListener('click', (e) => {
  const b = e.target.closest('[data-act]'), it = shItem(shSel);
  if (b && it) shAct(b.dataset.act, it);
});
$('#sheet-item').addEventListener('change', (e) => {
  const k = e.target.dataset.k, it = shItem(shSel);
  if (!k || !it) return;
  const v = e.target.value;
  if (k === 'width') return v > 0 && shPatch(it.id, { scale: +(it.scale * v / it.w).toFixed(5) });
  if (k === 'scale') return v > 0 && shPatch(it.id, { scale: v / 100 });
  shPatch(it.id, { [k]: k === 'name' || k === 'cut' ? v : +v });
});
$('#sheet-info').addEventListener('change', async (e) => {
  const k = e.target.dataset.s;
  if (k) sheetSet(await api('PATCH', '/api/sheet', { [k]: e.target.type === 'checkbox' ? e.target.checked : +e.target.value }));
});

// Drag a sticker to move it; drag the paper to pan
shSvg.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || !SH) return;
  const g = e.target.closest('.sh-item');
  const p = shPt(e);
  shSvg.setPointerCapture(e.pointerId);
  if (!g) { shDrag = { pan: true, x: e.clientX, y: e.clientY, vb: { ...shVb } }; return; }
  const it = shItem(g.dataset.id);
  if (shSel !== it.id) sheetPick(it.id);
  shDrag = { id: it.id, p0: p, x0: it.x, y0: it.y, moved: false };
});
shSvg.addEventListener('pointermove', (e) => {
  if (!shDrag) return;
  if (shDrag.pan) {
    const k = shDrag.vb.w / shSvg.getBoundingClientRect().width;
    shVb = { ...shDrag.vb, x: shDrag.vb.x - (e.clientX - shDrag.x) * k, y: shDrag.vb.y - (e.clientY - shDrag.y) * k };
    shSvg.setAttribute('viewBox', `${shVb.x} ${shVb.y} ${shVb.w} ${shVb.h}`);
    return;
  }
  const p = shPt(e), it = shItem(shDrag.id);
  const dx = p.x - shDrag.p0.x, dy = p.y - shDrag.p0.y;
  if (!shDrag.moved && Math.hypot(dx, dy) < 0.4) return;
  shDrag.moved = true;
  const g = shSvg.querySelector(`.sh-item[data-id="${CSS.escape(it.id)}"]`);
  $('.sh-art', g).setAttribute('transform', itemTransform(it, shDrag.x0 + dx, shDrag.y0 + dy));
  $('.sh-cut', g).setAttribute('transform', `translate(${dx} ${dy})`);
  shDrag.to = [shDrag.x0 + dx, shDrag.y0 + dy];
});
shSvg.addEventListener('pointerup', async () => {
  const d = shDrag;
  shDrag = null;
  if (d && d.moved && d.to) await shPatch(d.id, { x: +d.to[0].toFixed(2), y: +d.to[1].toFixed(2) });
});

// Keys, from the shell (it stops them reaching the bed's canvas): true when used
function sheetKey(e) {
  const mod = e.ctrlKey || e.metaKey, key = e.key.toLowerCase(), it = shItem(shSel);
  if (mod && (key === 'z' || key === 'y')) {
    api('POST', `/api/sheet/undo?redo=${key === 'y' || e.shiftKey}`).then(sheetSet, () => {});
    return true;
  }
  if (mod && key === 'd' && it) { shAct('dup', it); return true; }
  if (mod) return false;
  if (e.key === 'Escape') { sheetPick(null); return true; }
  if (e.code === 'Digit0') { sheetFit(); return true; }
  if (!it) return false;
  const step = e.shiftKey ? 5 : 0.5;
  const nudge = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
  if (nudge) { shPatch(it.id, { x: +(it.x + nudge[0]).toFixed(2), y: +(it.y + nudge[1]).toFixed(2) }); return true; }
  if (e.key === 'Delete' || e.key === 'Backspace') { shAct('del', it); return true; }
  if (key === 'r') { shAct(e.shiftKey ? 'rot-' : 'rot+', it); return true; }
  if (key === 'f') { shAct('free', it); return true; }
  return false;
}

// Add: the ribbon's button, or SVGs dropped on the page (app.js sends them here on this tab)
async function sheetAdd(files) {
  const svgs = [...files].filter((f) => /\.svg$/i.test(f.name) || f.type === 'image/svg+xml');
  if (!svgs.length) return toast('Only SVG files go on the sheet', true);
  const fd = new FormData();
  svgs.forEach((f) => fd.append('files', f));
  const r = await api('POST', '/api/sheet/items', fd);
  shSel = r.added[r.added.length - 1] || shSel;
  sheetSet(r.state);
  const lost = r.state.items.filter((i) => r.added.includes(i.id) && i.problems.length);
  if (lost.length) toast(`${lost.map((i) => i.name).join(', ')}: no free spot, drag or scale ${lost.length > 1 ? 'them' : 'it'}`, true);
}
$('#sheet-input').addEventListener('change', (e) => { sheetAdd(e.target.files); e.target.value = ''; });
$('#sheet-print').addEventListener('click', () => {
  const bad = SH && SH.items.filter((i) => i.problems.length).length;
  if (bad) toast(`${bad} sticker${bad > 1 ? 's' : ''} can't be cut as placed (red): printed anyway`, true);
  window.open('/sheet/print', '_blank');
});
$('#sheet-fit').addEventListener('click', sheetFit);

// Bed: a printed half on the frame (plot/sheet_bed.py). Find its marks (the empty head, the tool camera), then
// cut its stickers by force: a live run, followed in the Plot tab's run card.
let SHBED = null, SHPRINTED = [], shBedPoll = null;
const shBedForm = store.get('sheetBed', { printed: '', half: 1, pass: 'A' });

async function sheetBedLoad() {
  [SHPRINTED, SHBED] = await Promise.all([api('GET', '/api/sheet/printed'), api('GET', '/api/sheet/bed')]);
  if (!SHPRINTED.some((p) => p.stamp === shBedForm.printed)) shBedForm.printed = SHPRINTED.length ? SHPRINTED[0].stamp : '';
  renderSheetBed();
  const f = SHBED.finder;
  clearTimeout(shBedPoll);
  if (f && !f.done) shBedPoll = setTimeout(() => { if (curPage === 'sheet') sheetBedLoad(); }, 1000);
}
function renderSheetBed() {
  const el = $('#sheet-bed');
  if (!el) return;
  if (!SHPRINTED.length) { el.innerHTML = '<p class="note">Print the sheet first: each print is kept as printed.</p>'; return; }
  const f = SHBED && SHBED.finder, fit = f && f.done && !f.error && f.fit, plan = SHBED && SHBED.plan;
  const sel = (k, opts) => `<select data-b="${k}">${opts.map(([v, l]) => `<option value="${v}"${String(shBedForm[k]) === String(v) ? ' selected' : ''}>${l}</option>`).join('')}</select>`;
  const marks = f ? f.marks.map((m) => `<li class="mono">#${m.id} ${m.found ? `off ${num(m.off[0], 2)}, ${num(m.off[1], 2)} mm` : f.done ? '<b class="sh-prob">not found</b>' : '…'}</li>`).join('') : '';
  const cut = SHBED ? SHBED.cut : {};
  el.innerHTML = `<div class="sheet-form">
      <label>Printed${sel('printed', SHPRINTED.map((p) => [p.stamp, `${p.stamp} · ${p.items}`]))}</label>
      <label>Half${sel('half', [[1, 'half 1 (top)'], [2, 'half 2 (bottom)']])}</label>
      <label>Pass${sel('pass', [['A', 'A: top edge to low X'], ['B', 'B: turned 180°']])}</label>
      <div class="row"><button data-bact="find" title="The empty head goes over the half's 4 marks (the tool camera): moves the printer">Find marks</button></div>
      ${f ? `<p class="note">${f.done ? (f.error ? `<b class="sh-prob">${esc(f.error)}</b>` : `Fit on ${fit.n} marks: ${num(fit.rms, 3)} mm rms, print ×${num(fit.scale[0], 4)} / ×${num(fit.scale[1], 4)}`) : `Finding marks ${f.i}/${f.n}…`}
        (${esc(SHBED.printed)}, half ${SHBED.half}, pass ${esc(SHBED.pass)})</p><ul class="list">${marks}</ul>` : ''}
      ${plan ? `<p class="note">${plan.items.length} to cut: ${esc(plan.items.map((i) => i.name).join(', '))}</p>
        ${Object.keys(plan.left).length ? `<p class="note">Left: ${esc(Object.entries(plan.left).map(([k, v]) => `${k} (${v})`).join(', '))}</p>` : ''}
        <label>Force g<input type="number" data-c="g" step="5" min="5" max="95" value="${num(cut.g, 1)}"></label>
        <label>Passes<input type="number" data-c="passes" step="1" min="1" max="4" value="${cut.passes}"></label>
        <label>Depth max<input type="number" data-c="dig_max" step="0.1" min="0.2" max="2.5" value="${num(cut.dig_max, 2)}"></label>
        <label class="check"><input type="checkbox" data-c="alternate"${cut.alternate ? ' checked' : ''}> passes alternate direction</label>
        <div class="row"><button data-bact="cut" class="primary" ${plan.items.length ? '' : 'disabled'}>Cut ${plan.items.length}</button></div>` : ''}
    </div>`;
}
$('#sheet-bed').addEventListener('change', (e) => {
  const k = e.target.dataset.b;
  if (k) { shBedForm[k] = k === 'half' ? +e.target.value : e.target.value; store.set('sheetBed', shBedForm); }
});
$('#sheet-bed').addEventListener('click', async (e) => {
  const b = e.target.closest('[data-bact]');
  if (!b) return;
  if (b.dataset.bact === 'find') {
    if (!twice('sheet-find', b, 'Find marks: the empty head goes over the half\'s marks')) return;
    SHBED = await api('POST', '/api/sheet/bed/find', shBedForm);
    return sheetBedLoad();
  }
  const val = (k) => $(`#sheet-bed [data-c="${k}"]`);
  const body = { g: +val('g').value, passes: +val('passes').value, dig_max: +val('dig_max').value, alternate: val('alternate').checked };
  if (!twice('sheet-cut', b, `Cut ${SHBED.plan.items.length} stickers at ${body.g} g × ${body.passes}: the knife comes from its holder`)) return;
  await api('POST', '/api/sheet/bed/cut', body);
  toast('Cutting: the run is on the Plot page');
});
const sheetPageWas = onSheetPage;
onSheetPage = async () => { await sheetPageWas(); sheetBedLoad(); };
