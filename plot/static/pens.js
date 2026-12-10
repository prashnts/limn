// Limn plot - pens: the job's plan (the strip), the rack (what the holders have), colours to pens.
// A plan pen is what the drawing needs; the rack is what is there; the plot matches them.
'use strict';

const holderT = (h) => { const x = S.holders.find((y) => y.holder === h); return x ? x.t : `#${h}`; };
const occupied = () => (printer && printer.ok && printer.occupied) || null;
const isIn = (h) => { const o = occupied(); return o ? o.includes(h) : null; };
// A holder in a list: its tool, what it has, and whether that pen is really there
function holderLabel(h) {
  const t = S.tools[h.t] || {}, there = isIn(h.holder), head = printer && printer.carried === h.holder;
  if (h.tag && h.tag.ignore) return `${h.t} · left alone`;
  if (there === false && !head) return `${h.t} · empty`;      // the tag is the last pen's
  const state = head ? ' · on the head' : h.tag && h.tag.stale ? ' · old tag' : '';
  return `${h.t} · ${h.tag ? t.name || h.t : 'no tag'}${state}`;
}
const holderOpts = (cur) => S.holders.map((h) => opt(String(h.holder), cur == null ? '' : String(cur), holderLabel(h))).join('');
const planIds = () => Object.keys(S.job.pens || {});
const nextPlanId = () => {
  let n = S.holders.length;
  while (S.tools[`T${n}`] || (S.job.pens || {})[`T${n}`]) n++;
  return `T${n}`;
};
function inkCounts() {
  const count = {};
  for (const o of S.job.objects) {
    for (const [to, ids] of Object.entries(layerShapes(o))) count[to] = (count[to] || 0) + ids.length;
  }
  return count;
}
// The strip: the plan's pens, and holder tools that still have paint
function stripPens() {
  const count = inkCounts(), plan = planIds();
  const extra = plotOrder().filter((id) => !plan.includes(id) && S.tools[id] && S.tools[id].draws !== false && count[id]);
  const order = plotOrder();
  return [...plan.slice().sort((a, b) => order.indexOf(a) - order.indexOf(b)), ...extra]
    .map((id) => ({ id, t: S.tools[id], n: count[id] || 0, planned: plan.includes(id) })).filter((x) => x.t);
}
// The holder the job's program sends a pen to, null: none does
function programHolder(id) {
  const t = S.tools[id] || {};
  const p = (S.job.program || []).find((x) => x.kind === 'pen' && x.holder != null
    && (x.tool === id || x.tool === t.alias || (S.tools[x.tool] || {}).alias === id));
  return p ? p.holder : null;
}
function routeOf(t) {
  const sent = programHolder(t.id);
  if (sent != null) {
    const empty = isIn(sent) === false && !(printer && printer.carried === sent);
    return { text: `from ${holderT(sent)}`, cls: empty ? 'warn' : 'ok', tip: `The program takes it from holder ${sent}${empty ? ', empty now' : ''}` };
  }
  if (t.source !== 'plan') return { text: t.id, cls: '', tip: 'A holder\'s tool' };
  if (t.alias) {
    const h = S.tools[t.alias].holder, there = h == null ? null : isIn(h);
    const carried = printer && printer.carried === h;
    return there === false && !carried ? { text: `load ${t.alias}`, cls: 'warn', tip: `Holder ${h} is empty: the run asks for it` }
      : { text: `in ${t.alias}`, cls: 'ok', tip: `Holder ${h} has it` };
  }
  const sw = preview && preview.plan && preview.plan.find((x) => x.kind === 'swap' && x.tool === t.id);
  return { text: sw ? `swap into ${holderT(sw.holder)}` : 'swap in', cls: 'warn', tip: 'Put in by hand; while another pen draws if it can' };
}
function renderPenStrip() {
  const pens = stripPens();
  const chips = pens.map(({ id, t }, i) => {
    const r = routeOf(t);
    return `<span class="pen ${paintTo === id ? 'on' : ''} ${hiddenLayers.has(id) ? 'off' : ''}" data-id="${esc(id)}" draggable="true">
      <button class="pick" data-act="paint" title="Paint with it (${i < 9 ? i + 1 : ''})"><kbd>${i < 9 ? i + 1 : '·'}</kbd>
        <i class="swatch dot" style="background:${esc(t.color)}"></i><b>${esc(t.name || id)}</b></button>
      <button class="route ${r.cls}" data-act="edit" title="${esc(r.tip)}. Choose where it comes from">${esc(r.text)}</button>
      <button class="more" data-act="edit" title="Change this pen" aria-label="Change ${esc(t.name || id)}">▾</button></span>`;
  }).join('');
  const tail = ['mask', 'skip', 'reset'].map((v) =>
    `<button class="chip ${paintTo === v ? 'on' : ''}" data-to="${v}" title="Paint: ${v}">${v}</button>`).join('');
  fill($('#penstrip'), `<span class="lbl">Pens</span>${chips || '<span class="note">None yet.</span>'}
    <button class="chip add" data-act="add" title="Add a pen">+ Pen</button>
    ${pens.length ? '' : `<button class="chip" data-act="rack">Use loaded</button>
      <button class="chip" data-act="drawing">Plan from drawing</button>`}
    <span class="grow"></span>${tail}`);
}
function pickStripPen(i) {
  const p = stripPens()[i];
  if (!p) return flash(`No pen ${i + 1}`);
  paintTo = p.id;
  setMode('paint');
  renderPenStrip();
}
$('#penstrip').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const id = (b.closest('.pen') || {}).dataset?.id;
  if (b.dataset.to) { paintTo = paintTo === b.dataset.to ? null : b.dataset.to; setMode(paintTo ? 'paint' : 'select'); return renderPenStrip(); }
  if (b.dataset.act === 'paint') {
    if (curPage === 'pens') return editPen2(id, b);
    paintTo = paintTo === id ? null : id;
    setMode(paintTo ? 'paint' : 'select');
    return renderPenStrip();
  }
  if (b.dataset.act === 'edit') return editPen2(id, b);
  if (b.dataset.act === 'add') return addPen(b);
  if (b.dataset.act === 'rack') return planFromRack();
  if (b.dataset.act === 'drawing') return planFromDrawing();
});
// Drag a pen: the order they plot in
let dragPen = null;
$('#penstrip').addEventListener('dragstart', (e) => {
  const p = e.target.closest('.pen');
  if (p) { dragPen = p.dataset.id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', dragPen); }
});
$('#penstrip').addEventListener('dragover', (e) => { if (dragPen && e.target.closest('.pen')) e.preventDefault(); });
$('#penstrip').addEventListener('drop', async (e) => {
  const p = e.target.closest('.pen'), from = dragPen;
  dragPen = null;
  if (!p || !from || p.dataset.id === from) return;
  e.preventDefault();
  const order = stripPens().map((x) => x.id).filter((x) => x !== from);
  const r = p.getBoundingClientRect();
  order.splice(order.indexOf(p.dataset.id) + (e.clientX > r.left + r.width / 2 ? 1 : 0), 0, from);
  setState(await api('PATCH', '/api/job', { tool_order: [...order, ...plotOrder().filter((x) => !order.includes(x))] }));
});

// The picker: loaded pens first, then the library, by typing. tools: every kind of the library (the rack: a
// holder may hold a knife, a camera), else pens only
let picker = null;
const KIND_WORD = { pen: 'pen', knife: 'knife', camera: 'camera', pencil: 'pencil', brush: 'brush', laser: 'laser' };
function libraryRows(q, tools = false) {
  q = q.toLowerCase();
  const kindOf = (p) => p.kind || 'pen';
  return Object.entries(S.pens).filter(([, p]) => tools || kindOf(p) === 'pen')
    .sort(([, a], [, b]) => (kindOf(a) !== 'pen') - (kindOf(b) !== 'pen')).flatMap(([k, p]) => {
    const cols = Object.entries(p.colors || {});
    const hit = (c) => `${p.name} ${p.short || ''} ${k} ${kindOf(p)} ${c}`.toLowerCase().includes(q);
    if (kindOf(p) !== 'pen' && !cols.length) {         // a knife, a camera: the tool itself, no colour
      if (!hit('')) return [];
      return [`<li><button class="row-b" data-pen="${esc(k)}" data-color="" data-kind="${esc(kindOf(p))}">
        <span class="kind-ic" aria-hidden="true">${kindOf(p) === 'knife' ? '✂' : kindOf(p) === 'camera' ? '◉' : '•'}</span>
        <span class="pname">${esc(p.name)}</span><span class="note">${esc(KIND_WORD[kindOf(p)] || kindOf(p))}</span></button></li>`];
    }
    const shown = cols.filter(([c]) => hit(c));
    if (!shown.length && !(cols.length === 0 && hit(''))) return [];
    return [`<li class="lib"><span class="pname">${esc(p.name)}</span><span class="sws">${
      (shown.length ? shown : [['black', '#000000']]).map(([c, hex]) =>
        `<button class="sw" data-pen="${esc(k)}" data-color="${esc(hex)}" title="${esc(c)}" aria-label="${esc(p.name)} ${esc(c)}" style="background:${esc(hex)}"></button>`).join('')
    }</span></li>`];
  }).join('');
}
function loadedRows(q) {
  q = q.toLowerCase();
  return S.holders.map((h) => ({ h, t: S.tools[h.t] })).filter(({ t, h }) => t && t.draws !== false && h.tag
    && `${t.name} ${h.t}`.toLowerCase().includes(q))
    .sort((a, b) => (isIn(a.h.holder) === false) - (isIn(b.h.holder) === false)).map(({ h, t }) => {
    const there = isIn(h.holder);
    return `<li><button class="row-b" data-pen="${esc(t.pen || '')}" data-color="${esc(t.color)}" data-name="${esc(t.name)}" data-tool="${esc(t.id)}">
      <i class="swatch dot" style="background:${esc(t.color)}"></i>${esc(t.name)}
      <span class="note">${esc(h.t)}${there === false ? ' · empty' : ''}</span></button></li>`;
  }).join('');
}
function pickerBody() {
  const q = $('#pp-q') ? $('#pp-q').value : '';
  const loaded = picker.rack ? '' : loadedRows(q);
  $('#pp-list').innerHTML = (loaded ? `<li class="lh">In the holders</li>${loaded}` : '')
    + `<li class="lh">Library${picker.rack ? ': pens, knives, cameras' : ''}</li>${libraryRows(q, !!picker.rack)}`;
}
function openPicker(at, opts) {
  picker = opts;
  const pop = $('#pen-pop');
  pop.innerHTML = `<h3>${esc(opts.title)}</h3><input id="pp-q" placeholder="Type a pen or a colour" aria-label="Find a pen">
    <ul id="pp-list"></ul>
    <label class="setrow">Any colour <span class="colorchip"><input type="color" id="pp-color" value="${esc(opts.color || '#000000')}"></span></label>
    ${opts.extra || ''}`;
  pickerBody();
  openPop(pop, at);
  if (document.documentElement.dataset.device === 'desktop') $('#pp-q').focus();
}
$('#pen-pop').addEventListener('input', (e) => { if (e.target.id === 'pp-q') pickerBody(); });
$('#pen-pop').addEventListener('change', (e) => {
  if (e.target.id === 'pp-color') picked({ pen: picker.pen || null, color: e.target.value });
  if (e.target.dataset.route !== undefined && picker.route) picker.route(e.target.value);
});
$('#pen-pop').addEventListener('keydown', (e) => {
  if (e.target.id === 'pp-q' && e.key === 'Enter') { const b = $('#pp-list button'); if (b) b.click(); }
});
$('#pen-pop').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.act === 'remove') { $('#pen-pop').hidePopover(); return picker.remove(); }
  if (b.dataset.act === 'clear') { $('#pen-pop').hidePopover(); return picker.clear(); }
  if (b.dataset.act === 'ignore') { $('#pen-pop').hidePopover(); return picker.ignore(); }
  if (b.dataset.act === 'tag') return picker.tag(b);
  if (b.dataset.color !== undefined) picked({ pen: b.dataset.pen || null, color: b.dataset.color, name: b.dataset.name, tool: b.dataset.tool });
});
async function picked(v) {
  $('#pen-pop').hidePopover();
  await picker.pick(v);
}
function planSpec(v) {
  return { pen: v.pen, color: v.color, name: v.pen ? '' : v.name || '', use: v.tool || null, holder: null };
}
async function addPen(at) {
  openPicker(at, { title: 'Add a pen to the plan', pick: async (v) =>
    setState(await api('PATCH', '/api/job', { pens: { [nextPlanId()]: planSpec(v) } })) });
}
function editPen2(id, at) {
  const t = S.tools[id], spec = (S.job.pens || {})[id];
  if (!spec) {                      // a holder's tool with paint: the paint goes to a plan pen
    return openPicker(at, { title: `${t.name}: draw this with`, color: t.color,
      pick: async (v) => setState(await api('POST', '/api/plan', { from: 'pen', tool: id, ...planSpec(v) })) });
  }
  const route = spec.use ? `use:${spec.use}` : spec.holder ? `holder:${spec.holder}` : '';
  const routes = [['', 'Automatic']].concat(S.holders.filter((h) => realTools().some((r) => r.id === h.t)).map((h) => [`use:${h.t}`, `Draw with ${holderLabel(h)}`]),
    S.holders.map((h) => [`holder:${h.holder}`, `Swap into ${h.t}`]));
  openPicker(at, { title: t.name || id, color: spec.color, pen: spec.pen,
    extra: `<label class="stack">Comes from <select data-route>${routes.map(([v, l]) => opt(v, route, l)).join('')}</select></label>
      <div class="row"><button class="danger" data-act="remove">Remove from plan</button></div>`,
    route: (v) => { const [k, x] = v.split(':'); return patchPlan(id, { use: k === 'use' ? x : null, holder: k === 'holder' ? +x : null }); },
    pick: (v) => patchPlan(id, { ...planSpec(v), holder: v.tool ? null : spec.holder }),
    remove: async () => setState(await api('PATCH', '/api/job', { pens: { [id]: null } })) });
}
async function planFromRack() {
  const occ = occupied() || [];
  const holders = S.holders.map((h) => h.holder).filter((h) => occ.includes(h) || (printer && printer.carried === h));
  if (!holders.length) return toast('No pens in the holders. Add pens to plan ahead.', true);
  setState(await api('POST', '/api/plan', { from: 'rack', holders }));
  toast(`${holders.length} loaded pen${holders.length > 1 ? 's' : ''} in the plan`);
}
async function planFromDrawing() {
  if (!S.job.objects.length) return toast('No drawing yet', true);
  setState(await api('POST', '/api/plan', { from: 'drawing' }));
}
$('#plan-rack').addEventListener('click', planFromRack);
$('#plan-drawing').addEventListener('click', planFromDrawing);
$('#plan-add').addEventListener('click', (e) => addPen(e.currentTarget));

// The rack. Each holder: what is in it as said, its tag, or left alone (ignore: whatever it holds or its tag
// says, the plot leaves it be: a single pen plotted with old pens or the knife still in the other holders)
const tagsOn = () => !printer || printer.tags_on !== false;
function renderRack() {
  if (!S || curPage !== 'pens') return;
  fill($('#rack'), S.holders.map(({ t: tid, holder, tag }) => {
    const t = S.tools[tid] || {}, there = isIn(holder), head = printer && printer.carried === holder;
    const state = head ? ['head', 'on the head'] : there === null ? ['', '?'] : there ? ['in', 'in'] : ['empty', 'empty'];
    const gone = there === false && !head;      // the switch says empty: the tag is the last pen's
    const alone = !!(tag && tag.ignore);
    const known = alone ? 'the plot leaves it be' : gone ? (tag ? `last tag: ${t.name}` : '') : tag ? (tag.declared ? 'you said' : tag.stale ? 'last tag' : 'tag') : 'unknown';
    const kind = t.kind && t.kind !== 'pen' && tag && !gone && !alone ? `${t.kind} · ` : '';
    const quick = alone ? `<span class="hq" role="button" tabindex="0" data-q="clear" title="Use ${esc(tid)} again">↺</span>`
      : `<span class="hq" role="button" tabindex="0" data-q="ignore" title="Not what is there, or not for this plot: leave ${esc(tid)} alone, no colour goes to it (nothing moves; ↺ undoes)">✕</span>`;
    return `<div class="holder-row"><button class="holder ${state[0]}${alone ? ' alone' : ''}" data-h="${holder}" title="Say what is in ${esc(tid)}">
      <b>${esc(tid)}</b><span class="sw-state">${state[1]}</span>
      <i class="swatch dot" style="background:${esc(tag && !gone && !alone ? t.color : 'transparent')}"></i>
      <span class="hname">${alone ? '<span class="note">left alone</span>' : gone ? '<span class="note">empty</span>' : tag ? esc(t.name) : '<span class="note">choose what is in it</span>'}</span>
      <span class="note">${esc(kind + known)}</span></button>${quick}</div>`;
  }).join(''));
}
async function rackQuick(h, what) {
  setState(what === 'ignore' ? await api('PUT', `/api/rack/${h}`, { ignore: true }) : await api('DELETE', `/api/rack/${h}`));
  toast(what === 'ignore' ? `${holderT(h)} left alone: no colour goes to it, Use loaded skips it` : `${holderT(h)} back`);
}
$('#rack').addEventListener('keydown', (e) => {
  const q = e.target.closest('[data-q]');
  if (q && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); q.click(); }
});
$('#rack').addEventListener('click', (e) => {
  const q = e.target.closest('[data-q]');
  if (q) return rackQuick(+q.closest('.holder-row').querySelector('[data-h]').dataset.h, q.dataset.q);
  const b = e.target.closest('[data-h]');
  if (!b) return;
  const h = +b.dataset.h, x = S.holders.find((y) => y.holder === h), t = S.tools[x.t] || {};
  const raw = x.tag && x.tag.declared ? x.tag.tag : x.tag;
  const said = x.tag && x.tag.declared;
  const back = !said ? '' : tagsOn() ? `<button data-act="clear" title="Back to what its tag says${raw ? ': ' + esc(raw.name || '') : ''}">Use the tag</button>`
    : '<button data-act="clear" title="Forget what was said: nothing known in it until you choose (tags are off)">Forget</button>';
  openPicker(b, { rack: true, title: `In ${x.t} (holder ${h})`, color: t.color, pen: t.pen,
    extra: `<div class="row wrap">${back}
      ${x.tag && x.tag.ignore ? '' : `<button data-act="ignore" title="Whatever is in it or its tag says: the plot leaves this holder alone (no colour goes to it, Use loaded skips it). Nothing moves">Leave it alone</button>`}
      ${t.pen && x.tag && !x.tag.ignore && tagsOn() ? '<button data-act="tag" title="Write this pen on the tag (the head goes to the holder). Press twice">Write tag</button>' : ''}</div>`,
    pick: async (v) => setState(await api('PUT', `/api/rack/${h}`, { pen: v.pen, color: v.color, name: v.pen ? '' : v.name || '' })),
    clear: async () => setState(await api('DELETE', `/api/rack/${h}`)),
    ignore: () => rackQuick(h, 'ignore'),
    tag: async (btn) => {
      if (!twice(`tag-${h}`, btn, `Write ${t.name} on the tag of ${x.t}: the machine moves`)) return;
      await api('POST', `/api/holders/${h}/tag`, { pen: t.pen, color: t.color, name: t.name.slice(0, 20) });
      $('#pen-pop').hidePopover();
      toast('Writing the tag');
    } });
});

// Which pen draws which colour: what automatic matching did, in the open
function renderColours() {
  if (!S || curPage !== 'pens') return;
  const rows = new Map();
  for (const o of S.job.objects) {
    for (const g of (S.objects[o.id] || {}).groups || []) {
      const now = o.groups[g.key] || g.default;
      const r = rows.get(g.key) || { key: g.key, n: 0, tools: new Set(), auto: true, objs: [] };
      r.n += g.shapes;
      r.tools.add(now.mask ? 'mask' : now.tool || 'skip');
      r.auto = r.auto && !o.groups[g.key];
      r.objs.push(o);
      rows.set(g.key, r);
    }
  }
  const pens = stripPens();
  fill($('#colours'), [...rows.values()].map((r) => {
    const [part, hex] = r.key.split(' '), cur = r.tools.size === 1 ? [...r.tools][0] : '';
    const opts = (r.tools.size > 1 ? opt('', '', 'several') : '') + pens.map((p) => opt(p.id, cur, p.t.name || p.id)).join('')
      + opt('mask', cur, 'mask') + opt('skip', cur, 'not drawn');
    return `<div class="colour-row" data-key="${esc(r.key)}"><i class="swatch" style="background:${esc(hex)}"></i>
      <span class="note">${esc(part)} · ${r.n}</span><select aria-label="Pen for ${esc(hex)}">${opts}</select>
      ${r.auto ? '<span class="badge" title="Matched by colour. Choose to fix it">auto</span>'
        : '<button class="small" data-act="auto" title="Back to matching by colour">auto</button>'}</div>`;
  }).join('') || '<p class="note">Colours of the drawings show here.</p>');
}
async function setColour(key, patch) {
  const body = {};
  for (const o of S.job.objects) {
    if (!((S.objects[o.id] || {}).groups || []).some((g) => g.key === key)) continue;
    const groups = { ...o.groups };
    if (patch === null) delete groups[key];
    else groups[key] = { ...(groups[key] || {}), ...patch };
    body[o.id] = { groups };
  }
  setState(await api('PATCH', '/api/objects', body));
}
$('#colours').addEventListener('change', (e) => {
  const key = e.target.closest('[data-key]').dataset.key, v = e.target.value;
  if (v) setColour(key, v === 'mask' ? { mask: true, tool: null } : v === 'skip' ? { mask: false, tool: null } : { mask: false, tool: v });
});
$('#colours').addEventListener('click', (e) => {
  if (e.target.dataset.act === 'auto') setColour(e.target.closest('[data-key]').dataset.key, null);
});
