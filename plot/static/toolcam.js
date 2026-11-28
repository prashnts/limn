// Limn plot - the tool camera on its own page (/toolcam). Stills first: a mode (what the picture is for),
// Snap (fresh captures, then the picture, lossless), zoom to its pixels; Live is an extra.
// The API: limn_cam/toolcam_web.py. A re-drawn picture (a setting changed) asks no captures (lease=0).
'use strict';

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const MODE_NOTES = {
  marks: 'Marks: lines and registration marks. Each pixel its own sample (no demosaic blur), white-referenced, 1 capture (it fills every pixel). Take white on paper first.',
  colour: 'Colour: inks and pens. Demosaiced, colour noise smoothed, 3 captures.',
  raw: 'Raw: the Bayer mosaic as sampled, no white balance or tone, 1 capture.',
  preview: 'Preview: framing. Half resolution, 1 capture: the fastest.',
};
const VIEWS = [['marks', 'Full-res brightness from the mosaic'], ['color', 'Colour, white balanced'], ['grey', 'Grey from the colour'],
  ['mosaic', 'Raw: the colour mosaic, linear'], ['frame', 'Raw: the whole frame as sampled: markers, blanking, the read-back']];
const GAINS = [['1×', 0x00], ['1.5×', 0x08], ['2×', 0x10], ['3×', 0x18], ['3.9×', 0x1f]];
const ZOOMS = [['fit', 0], ['1×', 1], ['2×', 2], ['4×', 4]];
const BUSY = {                  // jobs that hold the pictures (measured on the Pi)
  wake: 'Waking the sensor, its registers written again (~5 s): no new pictures till then.',
  reset: 'Resetting the sensor, its registers written again (~5 s): no new pictures till then.',
  regs: 'Writing the registers, checked by their read-back (~5 s): no new pictures till then.',
  'auto exposure': 'Auto exposure: up to 4 steps of ~6 s (2 captures, then a register write).',
};
let S = null;                   // /api/toolcam
let shown = -1;                 // the seq of the picture shown
let live = false, repeat = false, zoom = 0, snapping = false;

let toastTimer = null;
function toast(msg, bad = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast' + (bad ? ' bad' : '');
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, bad ? 6000 : 3000);
}
async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  const r = await fetch('/api/toolcam' + path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* not json */ }
    throw new Error(`${r.status} ${msg}`);
  }
  return r.json();
}
const seg = (id, items, attr, tip) => {
  $(id).innerHTML = items.map(([label, v, t]) => `<button data-${attr}="${esc(v)}"${t || tip ? ` title="${esc(t || tip)}"` : ''}>${esc(label)}</button>`).join('');
};
const mark = (attr, v) => {
  for (const b of document.querySelectorAll(`[data-${attr}]`)) b.classList.toggle('on', b.dataset[attr] === String(v));
};

// The picture: the still drawn from the camera's frame, or the stream
function view() { return (S && S.settings.view) || 'marks'; }
function showStill(seq) {
  const P = $('#pic');
  const img = new Image();
  const t0 = performance.now();
  img.alt = 'The tool camera';
  img.onload = () => {
    P.replaceChildren(img);
    applyZoom();
    shown = seq;
    $('#info').dataset.size = `${img.naturalWidth}×${img.naturalHeight}`;
    info(`drawn in ${Math.round(performance.now() - t0)} ms`);
  };
  img.onerror = () => { P.innerHTML = '<p class="note">No picture: the state says why.</p>'; };
  img.src = `/api/toolcam/picture.png?view=${encodeURIComponent(view())}&lease=0&seq=${seq}`;
}
function showLive() {
  const P = $('#pic');
  if (document.hidden) { P.innerHTML = ''; return; }
  P.innerHTML = `<img alt="The tool camera, live" src="/api/toolcam/stream.mjpg?view=${encodeURIComponent(view())}">`;
  applyZoom();
}
function redraw() {
  if (live) showLive();
  else showStill(S ? S.seq : 0);
}
function applyZoom() {
  const P = $('#pic'), img = P.querySelector('img');
  P.classList.toggle('zoomed', zoom > 0);
  mark('zoom', zoom);
  if (!img) return;
  const set = () => {
    img.style.width = zoom ? `${img.naturalWidth * zoom}px` : '';
    P.scrollLeft = (P.scrollWidth - P.clientWidth) / 2;
    P.scrollTop = (P.scrollHeight - P.clientHeight) / 2;
  };
  if (img.naturalWidth) set(); else img.addEventListener('load', set, { once: true });
}
function info(extra) {
  const el = $('#info');
  const age = S && S.frame_at ? Math.round(Date.now() / 1000 - S.frame_at) : null;
  el.textContent = [el.dataset.size, age === null ? '' : age < 5 ? 'just taken' : `taken ${age < 120 ? age + ' s' : Math.round(age / 60) + ' min'} ago`,
    extra || el.dataset.extra].filter(Boolean).join(' · ');
  if (extra) el.dataset.extra = extra;
}

async function snap() {
  if (snapping) return;
  snapping = true;
  $('[data-act="snap"]').disabled = true;
  const t0 = performance.now();
  try {
    const out = await api('POST', '/snap', { save: false, moved: false });
    if (!live) showStill(out.seq);
    await poll();
    info(`snap ${((performance.now() - t0) / 1000).toFixed(1)} s`);
  } catch (e) {
    toast(e.message, true);
    repeat = false;
  } finally {
    snapping = false;
    $('[data-act="snap"]').disabled = false;
    renderButtons();
  }
  if (repeat && !document.hidden) setTimeout(snap, 50);
}

function renderButtons() {
  $('#repeat').classList.toggle('on', repeat);
  $('#live').classList.toggle('on', live);
}

function setInput(id, v) {
  const el = $('#' + id);
  if (el && document.activeElement !== el && v !== undefined && v !== null) {
    if (el.type === 'checkbox') el.checked = !!v;
    else el.value = v;
  }
}
const hex = (v) => (v == null ? '?' : '0x' + v.toString(16));
const fixed = (v, d) => (v == null ? '–' : (+v).toFixed(d));
const pct = (v) => (v == null ? '–' : `${(v * 100).toFixed(v < 0.01 && v > 0 ? 2 : 0)} %`);

function render(s) {
  S = s;
  const st = s.settings;
  const pill = $('#pill');
  const [txt, cls] = !s.connected ? ['not connected', 'bad'] : s.error ? ['error', 'bad'] : s.busy ? [s.busy, 'busy']
    : s.asleep ? ['asleep', ''] : s.paused ? ['paused', ''] : s.live ? ['capturing', 'ok'] : ['idle', ''];
  pill.textContent = txt;
  pill.className = 'pill ' + cls;
  const preset = s.modes[st.mode] || {};
  const changed = Object.keys(preset).some((k) => st[k] !== preset[k]);
  for (const b of document.querySelectorAll('[data-mode]')) {
    b.classList.toggle('on', b.dataset.mode === st.mode);
    b.textContent = b.dataset.mode + (b.dataset.mode === st.mode && changed ? '*' : '');
  }
  $('#mode-note').textContent = (MODE_NOTES[st.mode] || '') + (changed ? ' (*: settings changed from the mode\'s)' : '');
  mark('view', st.view);
  mark('res', st.resolution);
  mark('white', st.white);
  mark('rotate', st.rotate);
  for (const b of document.querySelectorAll('[data-led]')) b.classList.toggle('on', !!((s.leds >> 'WNES'.indexOf(b.dataset.led)) & 1));
  mark('gain', gainOf(s));
  renderLadder(s);
  renderLevel($('#level'), s);
  $('#sleep').textContent = s.asleep ? 'Wake' : 'Sleep';
  $('#pause').textContent = s.paused ? 'Resume' : 'Pause';
  for (const k of ['average', 'sharpen', 'saturation', 'gamma', 'calibrated', 'flip', 'undistort']) setInput(k, st[k]);
  $('#undistort').disabled = !(s.lens && s.lens.picture_ok);
  setInput('regs', s.regs);
  $('#calibrated').disabled = !s.cal;
  $('#cal').textContent = s.cal ? `dark/flat at ${s.cal.regs}${s.cal.same ? '' : ' (not these registers)'}` : 'no dark/flat yet';
  const clip = s.clipped > 0.001 ? `<span class="warn">${pct(s.clipped)} clipped</span>` : pct(s.clipped);
  const rows = [
    ['exposure', esc(`${hex(s.exposure)} · gain ${fixed(s.gain, 2)}×`)], ['regs', esc(s.regs || '?')],
    ['top', s.top == null ? '–' : `${Math.round(s.top * 1000)} mV over black (${fixed(s.black, 3)} V)`],
    ['clipped', clip], ['filled', pct(s.filled)],
    ['capture', s.capture_s ? `${fixed(s.capture_s, 2)} s each, ${s.frames} kept` : '–'],
    ['white', esc(s.white ? s.white.map((v) => v.toFixed(2)).join(' ') : 'no reference')],
    ['port', esc(s.port)],
  ];
  $('#state').innerHTML = rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join('');
  const wait = BUSY[s.busy] || (s.asleep ? 'Asleep: Snap or Live wakes it (~5 s).' : '');
  $('#msg').innerHTML = [esc(wait), s.note ? esc(s.note) : '', s.error ? `<span class="err">⚠ ${esc(s.error)}</span>` : '']
    .filter(Boolean).join('<br>');
  $('#log').textContent = (s.board_log || []).join('\n');
  info();
}

// Exposure as brightness steps (the server's ladder, limn_cam/toolcam.py): each with what the picture's
// brightest part should come to, forecast from the picture there now
let ladder = [];
const gainOf = (s) => (s.regs ? parseInt(s.regs.split(' ')[2], 16) : null);
function renderLadder(s) {
  const sel = $('#bright');
  const key = JSON.stringify((s.ladder || []).map((o) => [o.label, o.exposure, o.gain]));
  if (document.activeElement !== sel && sel.dataset.key !== key) {   // not while it is open
    ladder = s.ladder || [];
    sel.dataset.key = key;
    sel.innerHTML = ladder.length
      ? ladder.map((o, i) => `<option value="${i}" title="${esc(o.title)}"${o.stops === 0 ? ' selected' : ''}>${esc(o.label)}</option>`).join('')
      : '<option>registers not read yet</option>';
    sel.disabled = !ladder.length;
  }
  const now = (s.ladder || []).find((o) => o.stops === 0);
  const most = (s.ladder || []).at(-1);
  $('#exp-note').textContent = [now ? `Now: ${now.title}.` : '',
    most && most.share != null && most.share < 0.3 ? 'Too dark even at the most: more light (the LEDs, closer).' : '',
    'Brightest = the picture\'s top 1 % as a share of what the sensor takes (past 100 %: white clips), forecast from the last picture.',
  ].filter(Boolean).join(' ');
}
// The LEDs' level (‰, the same for the lit ones; per LED: TOOLCAM_LED LEVELS= or the API)
const LEVELS = [1000, 700, 500, 350, 250, 180, 120, 80, 50, 30, 20, 10, 5];
function renderLevel(sel, s) {
  if (!sel || document.activeElement === sel) return;
  const lv = s.levels || [];
  const lit = [0, 1, 2, 3].filter((k) => (s.leds >> k) & 1);
  const vals = (lit.length ? lit : [0, 1, 2, 3]).map((k) => lv[k]);
  const one = vals.every((v) => v === vals[0]) ? vals[0] : null;
  const opts = LEVELS.map((v) => [String(v), `${v / 10} %`]);
  if (!LEVELS.includes(one)) opts.unshift(['', one == null ? (lv.length ? 'mixed' : '–') : `${one / 10} %`]);
  const key = JSON.stringify(opts);
  if (sel.dataset.key !== key) {
    sel.dataset.key = key;
    sel.innerHTML = opts.map(([v, t]) => `<option value="${v}">${esc(t)}</option>`).join('');
  }
  sel.value = LEVELS.includes(one) ? String(one) : '';
  sel.disabled = !s.dim;
}
async function setLevel(v) {
  render(await api('POST', '/leds', { level: v }));
  if (await settled((s) => (s.levels || []).every((x, k) => !((s.leds >> k) & 1) || x === v)) && !live) snap();
}
async function settled(done, ms = 60000) {
  // until the job is over and done(state) holds; then a snap shows what it gives
  const end = Date.now() + ms;
  while (Date.now() < end) {
    await new Promise((r) => setTimeout(r, 500));
    const s = await api('GET', '');
    render(s);
    if (s.error) return false;
    if (!s.busy && done(s)) return true;
  }
  return false;
}
async function brightness(o) {
  render(await api('POST', '/regs', { exposure: o.exposure, gain: o.gain }));
  toast(`Writing ${o.title} (~5 s), then a snap`);
  if (await settled((s) => s.exposure === o.exposure && gainOf(s) === o.gain) && !live) snap();
}

async function poll() {
  try {
    render(await api('GET', ''));
  } catch (e) {
    $('#pill').textContent = 'no camera';
    $('#pill').className = 'pill bad';
    $('#msg').innerHTML = `<span class="err">${esc(e.message)}</span>`;
  }
}

async function settings(changes) {
  render(await api('POST', '/settings', changes));
  redraw();
}

async function act(t) {
  const d = t.dataset;
  const post = (path, body) => api('POST', path, body || {});
  if (d.mode) return settings({ mode: d.mode });
  if (d.view) return settings({ view: d.view });
  if (d.res) return settings({ resolution: d.res });
  if (d.white) return settings({ white: d.white });
  if (d.rotate !== undefined) return settings({ rotate: +d.rotate });
  if (d.zoom !== undefined) { zoom = +d.zoom; return applyZoom(); }
  if (d.led) return render(await post('/leds', { led: d.led, on: !t.classList.contains('on') }));
  if (d.gain !== undefined) {
    render(await post('/regs', { gain: +d.gain }));
    return toast('Gain: written, checked by its read-back (~5 s)');
  }
  switch (d.act) {
    case 'snap': return snap();
    case 'repeat':
      repeat = !repeat;
      renderButtons();
      if (repeat) { live = false; renderButtons(); snap(); }
      return;
    case 'live':
      live = !live;
      if (live) repeat = false;
      renderButtons();
      return redraw();
    case 'leds-all': return render(await post('/leds', { mask: 15 }));
    case 'leds-none': return render(await post('/leds', { mask: 0 }));
    case 'exp': {
      const e = $('#exp').value.trim();
      if (!e) return toast('An exposure first, eg. 0x100');
      render(await post('/regs', { exposure: e }));
      return toast('Exposure: written, checked by its read-back (~5 s)');
    }
    case 'regs': {
      render(await post('/regs', { regs: $('#regs').value.trim() }));
      return toast('Registers: written, checked by the read-back (~5 s)');
    }
    case 'auto': {
      render(await post('/auto_exposure'));
      toast('Auto exposure: a few steps of ~6 s, then a snap');
      if (await settled(() => true) && !live) snap();
      return;
    }
    case 'white': return render(await post('/white'));
    case 'calib-dark': return render(await post('/calib/dark'));
    case 'calib-flat': return render(await post('/calib/flat'));
    case 'sleep': return render(await post('/sleep', { on: !S || !S.asleep }));
    case 'reset': return render(await post('/reset'));
    case 'pause': return render(await post('/pause', { paused: !(S && S.paused) }));
    case 'save': return toast(`Saved: ${(await post('/save', { name: $('#name').value.trim() || undefined })).saved}-*`);
  }
}

document.body.addEventListener('click', async (e) => {
  const t = e.target.closest('button');
  if (!t) return;
  try { await act(t); } catch (err) { toast(err.message, true); }
  setTimeout(poll, 400);
});
document.body.addEventListener('change', async (e) => {
  if (e.target.id === 'level') {
    const v = +e.target.value;
    e.target.blur();
    if (v) try { await setLevel(v); } catch (err) { toast(err.message, true); }
    return;
  }
  if (e.target.id === 'bright') {
    const o = ladder[+e.target.value];
    e.target.blur();                    // the list redrawn with the new forecast
    if (o && o.stops !== 0) try { await brightness(o); } catch (err) { toast(err.message, true); }
    return;
  }
  const k = e.target.dataset.set;
  if (!k) return;
  const v = e.target.type === 'checkbox' ? e.target.checked : +e.target.value;
  try { await settings({ [k]: v }); } catch (err) { toast(err.message, true); }
});
document.body.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target.id === 'exp') $('[data-act="exp"]').click();
  if (e.key === 'Enter' && e.target.id === 'regs') $('[data-act="regs"]').click();
  if ((e.key === 's' || e.key === 'S') && !/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) snap();
});
document.addEventListener('visibilitychange', () => {
  if (live) showLive();
  else if (!document.hidden && repeat) snap();
});

seg('#modes', Object.keys(MODE_NOTES).map((m) => [m, m, MODE_NOTES[m]]), 'mode');
seg('#views', VIEWS.map(([k, tip]) => [k, k, tip]), 'view');
seg('#leds', [...'WNES'].map((c) => [c, c]), 'led');
seg('#gains', GAINS.map(([l, v]) => [l, v]), 'gain', 'Gain (REG2): written, checked by the read-back');
seg('#resolution', [['full', 'full'], ['half', 'half']], 'res');
seg('#white', [['grey world', 'grey-world'], ['reference', 'reference']], 'white');
seg('#rotate', [0, 90, 180, 270].map((r) => [`${r}°`, r]), 'rotate');
seg('#zoom', ZOOMS.map(([l, z]) => [l, z]), 'zoom');
poll().then(() => showStill(S ? S.seq : 0));
setInterval(() => { if (!document.hidden) poll(); }, 2000);
