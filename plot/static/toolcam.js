// Limn plot - the tool camera on its own page (/toolcam): its picture live, every control its API has
// (limn_cam/toolcam_web.py). The stream is open only while the page is shown: each frame renews the camera's lease.
'use strict';

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem('limn-plot:' + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('limn-plot:' + k, JSON.stringify(v)); } catch { /* private mode */ } },
};
const VIEWS = [['color', 'Colour, white balanced'], ['grey', 'Grey'],
  ['mosaic', 'Raw: the sensor\'s colour mosaic, linear, no white balance'],
  ['frame', 'Raw: the whole frame as sampled: markers, blanking, the register read-back']];
const WHITES = [['grey-world', 'grey world'], ['reference', 'reference']];
let S = null;                   // /api/toolcam
let view = store.get('toolcam-view', 'color');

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

// The stream, dropped while the page is hidden (a background tab would keep the camera capturing)
function showPicture() {
  const P = $('#pic');
  const q = `?view=${encodeURIComponent(view)}`;
  $('#still').href = '/api/toolcam/picture.jpg' + q;
  if (document.hidden) { P.innerHTML = ''; return; }
  P.innerHTML = `<img alt="The tool camera" src="/api/toolcam/stream.mjpg${q}">`;
  P.firstChild.onerror = () => {
    P.innerHTML = '<p class="note">No stream: is the camera on this server (LIMN_TOOLCAM)? The state below says why.</p>';
  };
}
document.addEventListener('visibilitychange', showPicture);

function buttons() {
  $('#views').innerHTML = VIEWS.map(([k, tip]) => `<button data-view="${k}" title="${esc(tip)}">${k}</button>`).join('');
  $('#leds').innerHTML = [...'WNES'].map((c) => `<button data-led="${c}">${c}</button>`).join('');
  $('#white').innerHTML = WHITES.map(([k, l]) => `<button data-white="${k}">${l}</button>`).join('');
}

// Inputs are set from the state only when not being edited
function setInput(id, v) {
  const el = $('#' + id);
  if (el && document.activeElement !== el && v !== undefined && v !== null) {
    if (el.type === 'checkbox') el.checked = !!v;
    else el.value = v;
  }
}
const hex = (v) => (v == null ? '?' : '0x' + v.toString(16));
const fixed = (v, d) => (v == null ? '–' : (+v).toFixed(d));

function render(s) {
  S = s;
  const pill = $('#pill');
  const [txt, cls] = !s.connected ? ['not connected', 'bad'] : s.error ? ['error', 'bad'] : s.busy ? [s.busy, 'busy']
    : s.asleep ? ['asleep', ''] : s.paused ? ['paused', ''] : s.live ? ['live', 'ok'] : ['idle', ''];
  pill.textContent = txt;
  pill.className = 'pill ' + cls;
  for (const b of document.querySelectorAll('[data-view]')) b.classList.toggle('on', b.dataset.view === view);
  for (const b of document.querySelectorAll('[data-led]')) b.classList.toggle('on', !!((s.leds >> 'WNES'.indexOf(b.dataset.led)) & 1));
  for (const b of document.querySelectorAll('[data-white]')) b.classList.toggle('on', b.dataset.white === s.settings.white);
  $('#sleep').textContent = s.asleep ? 'Wake' : 'Sleep';
  $('#pause').textContent = s.paused ? 'Resume' : 'Pause';
  for (const k of ['average', 'saturation', 'gamma', 'calibrated']) setInput(k, s.settings[k]);
  $('#calibrated').disabled = !s.cal;
  $('#cal').textContent = s.cal ? `dark/flat at regs ${s.cal.regs}${s.cal.same ? '' : ' (not these)'}` : 'no dark/flat yet';
  const rows = [
    ['exposure', `${hex(s.exposure)} · gain ${fixed(s.gain, 2)}×`], ['regs', s.regs || '?'],
    ['black', s.black == null ? '–' : `${fixed(s.black, 3)} V`],
    ['top', s.top == null ? '–' : `${Math.round(s.top * 1000)} mV over black`],
    ['capture', s.capture_s ? `${fixed(s.capture_s, 2)} s` : '–'], ['frames', `${s.frames} averaged · #${s.seq}`],
    ['LEDs', s.lit ? 'lit' : 'off'], ['port', s.port],
  ];
  $('#state').innerHTML = rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
  $('#msg').innerHTML = [s.note ? esc(s.note) : '', s.error ? `<span class="err">⚠ ${esc(s.error)}</span>` : ''].filter(Boolean).join('<br>');
  $('#log').textContent = (s.board_log || []).join('\n');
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

async function act(t) {
  const d = t.dataset;
  const post = (path, body) => api('POST', path, body || {});
  if (d.view) {
    view = d.view;
    store.set('toolcam-view', view);
    showPicture();
    return S && render(S);
  }
  if (d.led) return render(await post('/leds', { led: d.led, on: !t.classList.contains('on') }));
  if (d.white) return render(await post('/settings', { white: d.white }));
  switch (d.act) {
    case 'leds-all': return render(await post('/leds', { mask: 15 }));
    case 'leds-none': return render(await post('/leds', { mask: 0 }));
    case 'regs': {
      const e = $('#exp').value.trim(), g = $('#gain').value.trim();
      if (!e && !g) return toast('An exposure or a gain first');
      render(await post('/regs', { ...(e && { exposure: e }), ...(g && { gain: g }) }));
      return toast('Written over VOUT, checked by its read-back (~9 s)');
    }
    case 'auto': return render(await post('/auto_exposure'));
    case 'white': return render(await post('/white'));
    case 'calib-dark': return render(await post('/calib/dark'));
    case 'calib-flat': return render(await post('/calib/flat'));
    case 'sleep': return render(await post('/sleep', { on: !S || !S.asleep }));
    case 'reset': return render(await post('/reset'));
    case 'pause': return render(await post('/pause', { paused: !(S && S.paused) }));
    case 'save': return toast(`Saved: ${(await post('/save', { name: $('#name').value.trim() || undefined })).saved}-*`);
    case 'snap': {
      toast('Snap: fresh frames…');
      return toast(`Saved: ${(await post('/snap', { name: $('#name').value.trim() || undefined })).saved}-*`);
    }
  }
}

document.body.addEventListener('click', async (e) => {
  const t = e.target.closest('button');
  if (!t) return;
  try { await act(t); } catch (err) { toast(err.message, true); }
  setTimeout(poll, 400);
});
document.body.addEventListener('change', async (e) => {
  const k = e.target.dataset.set;
  if (!k) return;
  const v = e.target.type === 'checkbox' ? e.target.checked : +e.target.value;
  try { render(await api('POST', '/settings', { [k]: v })); } catch (err) { toast(err.message, true); }
});
document.body.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && (e.target.id === 'exp' || e.target.id === 'gain')) $('[data-act="regs"]').click();
});

buttons();
showPicture();
poll();
setInterval(() => { if (!document.hidden) poll(); }, 1500);
