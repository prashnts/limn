// Limn plot - Klipper's cameras, live, in an overlay; and the links to Fluidd.
// /api/webcams has Moonraker's list and where Fluidd is ('' : this page's host).
// Their URLs are mostly relative to Fluidd: taken from there, not from this page.
// When Moonraker is on the plot server's own host, where Fluidd is for the browser
// can only be guessed (this page's host): the Printer panel sets it (settings.json).
// A stream is only open while it is shown: the Pi serves every viewer.
'use strict';

let W = null;                   // /api/webcams
const camStore = { get: (d) => store.get('webcam', d), set: (v) => store.set('webcam', v) };

function fluiddBase() {
  return (W && W.fluidd) || `${location.protocol}//${location.hostname}`;
}
function camUrl(u) {
  if (!u) return '';
  return /^https?:\/\//.test(u) ? u : fluiddBase().replace(/\/$/, '') + (u.startsWith('/') ? u : '/' + u);
}
async function loadWebcams() {
  try { W = await api('GET', '/api/webcams'); } catch { W = { fluidd: '', webcams: [], error: 'no answer' }; }
  try { W.settings = await api('GET', '/api/settings'); } catch { W.settings = {}; }
  $('#fluidd-link').href = fluiddBase();
  renderPrinterUrl();
  return W;
}
function renderPrinterUrl() {
  const el = $('#printer-url');
  if (!el || !W) return;
  fill(el, `<label for="printer-url-in">Fluidd at</label>
    <div class="row nowrap"><input id="printer-url-in" type="url" inputmode="url" placeholder="${esc(fluiddBase())}" value="${esc(W.set ? W.fluidd : '')}"
      title="Where Fluidd is, as this browser gets to it: the cameras' addresses are taken from it. Empty: ${esc(W.guessed ? 'this page\'s host' : 'the profile, or Moonraker\'s host')}">
      <button data-act="save-url">Set</button></div>
    <p class="note">${W.set ? 'Set here; empty it to go back to the default.' : W.guessed
      ? 'Guessed from this page’s address: if the cameras don’t show, give Fluidd’s (eg. https://limn.local).' : 'From the profile, or Moonraker’s host.'}</p>
    <label for="endoscope-url-in">Endoscope at</label>
    <div class="row nowrap"><input id="endoscope-url-in" type="url" inputmode="url" placeholder="http://laptop:4240/snapshot.jpg?flip=1" value="${esc((W.settings || {}).endoscope_url || '')}"
      title="The endoscope's snapshot URL (limn_endoscope's web server, as the plot server reaches it): it becomes a camera on the Scan tab, fixed on the carriage (no holder, Z never moved). Empty: none">
      <button data-act="save-endoscope">Set</button></div>
    <label for="label-url-in">Label printer</label>
    <div class="row nowrap"><input id="label-url-in" type="url" inputmode="url" placeholder="http://localhost:8631" value="${esc((W.settings || {}).label_printer || '')}"
      title="Printher's printd (pi-thermal), as the plot server reaches it: calibration labels print there (Machine, Calibrate). Empty: none, the label as an SVG only">
      <button data-act="save-label">Set</button></div>`);
}
async function saveLabelUrl() {
  const v = $('#label-url-in').value.trim();
  try { await api('PUT', '/api/settings', { label_printer: v }); } catch (e) { return toast(String(e.message || e), true); }
  await loadWebcams();
  if (typeof loadCalib === 'function') loadCalib();
  toast(v ? `Labels print at ${v}` : 'No label printer');
}
async function savePrinterUrl() {
  const v = $('#printer-url-in').value.trim();
  await api('PUT', '/api/settings', { printer_url: v });
  await loadWebcams();
  toast(v ? `Fluidd and its cameras at ${v}` : 'Fluidd: back to the default');
  if (!$('#cams').hidden) showCams();
}
async function saveEndoscopeUrl() {
  const v = $('#endoscope-url-in').value.trim();
  try { await api('PUT', '/api/settings', { endoscope_url: v }); } catch (e) { return toast(String(e.message || e), true); }
  await loadWebcams();
  if (typeof loadCamera === 'function') loadCamera();
  toast(v ? `Endoscope: ${v}` : 'No endoscope');
}
$('#printer-url').addEventListener('click', (e) => {
  if (e.target.dataset.act === 'save-url') savePrinterUrl();
  if (e.target.dataset.act === 'save-endoscope') saveEndoscopeUrl();
  if (e.target.dataset.act === 'save-label') saveLabelUrl();
});
$('#printer-url').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target.id === 'printer-url-in') savePrinterUrl();
  if (e.key === 'Enter' && e.target.id === 'endoscope-url-in') saveEndoscopeUrl();
  if (e.key === 'Enter' && e.target.id === 'label-url-in') saveLabelUrl();
});

async function showCams(name) {
  const P = $('#cams');
  if (!W) await loadWebcams();
  const cams = W.webcams;
  if (!cams.length) {
    P.hidden = false;
    fill(P, `<div class="vbar"><b>Cameras</b><span class="grow"></span><button data-act="cams-close" title="Close">✕</button></div>
      <p class="note">${esc(W.error || 'Klipper has no cameras.')}</p>`);
    return;
  }
  const scanCam = document.body.classList.contains('tab-scan') && typeof cam === 'function' && cam() && cam().webcam;
  const cur = cams.find((c) => c.name === (name || camStore.get(scanCam || ''))) || cams.find((c) => c.name === scanCam) || cams[0];
  camStore.set(cur.name);
  const t = [`rotate(${cur.rotation || 0}deg)`, cur.flip_horizontal ? 'scaleX(-1)' : '', cur.flip_vertical ? 'scaleY(-1)' : ''].join(' ');
  const live = cur.service !== 'iframe' && cur.stream_url;
  const own = cur.service === 'toolcam';      // the plot server's own camera: its URLs are this page's
  const view = own ? `?view=${encodeURIComponent(tcStore.get('color'))}` : '';
  const url = (u) => (own ? u + view : camUrl(u));
  P.hidden = false;
  fill(P, `<div class="vbar">
      <div class="seg small">${cams.map((c) => `<button data-cam="${esc(c.name)}" class="${c === cur ? 'on' : ''}" title="${esc(c.service || '')}">${esc(c.name)}</button>`).join('')}</div>
      <span class="grow"></span>
      <a class="button" href="${esc(url(cur.snapshot_url))}" target="_blank" title="One still picture, in a new tab">snapshot ↗</a>
      <a class="button" href="${esc(url(cur.stream_url))}" target="_blank" title="The stream on its own, in a new tab">open ↗</a>
      <button data-act="cams-close" title="Close (the stream stops)">✕</button>
    </div>
    ${own ? toolcamBar() : ''}
    <div class="vbody">${live ? `<img class="live" src="${esc(url(cur.stream_url))}" alt="${esc(cur.name)}" style="transform:${t}"
      onerror="this.replaceWith(Object.assign(document.createElement('p'), {className: 'note', textContent: 'The stream doesn\\'t answer at ' + this.src + '. Where Fluidd is: the Printer panel.'}))">`
      : `<iframe src="${esc(url(cur.stream_url))}" title="${esc(cur.name)}"></iframe>`}</div>
    ${own ? '<p class="note" id="tc-state">…</p>' : ''}`);
  stopToolcam();
  if (own) {
    pollToolcam();
    tcPoll = setInterval(pollToolcam, 2000);
  }
}
function hideCams() {
  const P = $('#cams');
  stopToolcam();
  P.hidden = true;
  P.innerHTML = '';                 // drops the stream's connection
}
$('#cams').addEventListener('click', (e) => {
  const t = e.target.closest('button');
  if (!t) return;
  if (t.dataset.cam) showCams(t.dataset.cam);
  if (t.dataset.act === 'cams-close') hideCams();
  if (t.dataset.tcview || t.dataset.tcled || t.dataset.tcact) toolcamAct(t);
});
$('#cams').addEventListener('change', (e) => {
  if (e.target.id === 'tc-bright') toolcamBright(e.target);
  if (e.target.id === 'tc-level' && e.target.value) {
    const v = +e.target.value;
    e.target.blur();
    api('POST', '/api/toolcam/leds', { level: v }).catch(() => { /* api() told */ });
    setTimeout(pollToolcam, 400);
  }
});
document.addEventListener('visibilitychange', () => {  // a hidden tab lets go of the stream: the tool camera idles
  if ($('#cams').hidden) return;
  if (!document.hidden) return showCams();
  $('#cams').querySelector('img.live')?.remove();
  stopToolcam();
});

// The tool camera (the plot server's own, LIMN_TOOLCAM: limn_cam/toolcam_web.py): its picture processed
// or raw, the LEDs round its lens, its registers. Polled while it is shown.
const TC_VIEWS = [['marks', 'Full-res brightness from the mosaic: lines, marks'], ['color', 'Colour, white balanced'], ['grey', 'Grey'],
  ['mosaic', 'Raw: the sensor\'s colour mosaic, linear, no white balance'],
  ['frame', 'Raw: the whole frame as sampled: markers, blanking, the register read-back']];
const tcStore = { get: (d) => store.get('toolcam-view', d), set: (v) => store.set('toolcam-view', v) };
let tcPoll = null;
let tcLadder = [];                      // the brightness steps shown (limn_cam/toolcam.py ladder)
const TC_LEVELS = [1000, 700, 500, 350, 250, 180, 120, 80, 50, 30, 20, 10, 5];  // the LEDs' levels, ‰

function toolcamBar() {
  const v = tcStore.get('color');
  return `<div class="vbar tc">
    <div class="seg small">${TC_VIEWS.map(([k, tip]) => `<button data-tcview="${k}" class="${k === v ? 'on' : ''}" title="${esc(tip)}">${k}</button>`).join('')}</div>
    <div class="seg small" title="The LEDs round the lens">${[...'WNES'].map((c) => `<button data-tcled="${c}">${c}</button>`).join('')}</div>
    <select id="tc-level" title="The lit LEDs' brightness (PWM a sensor line long: no bands; instant)"></select>
    <select id="tc-bright" title="How bright the picture comes out, a step (x2 the light) apart: the brightest part as a share of what the sensor takes (past 100 %: white clips), forecast from the picture now. Written over VOUT (~5 s)"><option>exposure</option></select>
    <button data-tcact="undistort" title="Undistorted through the lens' fit (TOOLCAM_CALIBRATE): straight lines straight, true mm, the same way up">flat</button>
    <button data-tcact="auto" title="Auto exposure: a few steps until the brightest part is ~60 %">Auto</button>
    <button data-tcact="sleep" title="Sleep: the sensor powered down, it forgets its registers. Wake: back, yours written again">Sleep</button>
    <button data-tcact="reset" title="Power the sensor off and on: registers to power-up, then yours written again">Reset</button>
    <button data-tcact="save" title="The averaged frame, its pictures and the raw samples, saved on the server">Save</button>
    <a class="button" href="/api/toolcam/raw.npz" title="The newest capture's raw samples (numpy)">raw ↓</a>
    <a class="button" href="/toolcam" target="_blank" title="The tool camera on its own page: every control">page ↗</a>
  </div>`;
}
function toolcamState(s) {
  const el = $('#tc-state');
  if (!el) return;
  for (const b of $('#cams').querySelectorAll('[data-tcled]')) b.classList.toggle('on', !!((s.leds >> 'WNES'.indexOf(b.dataset.tcled)) & 1));
  const ud = $('#cams').querySelector('[data-tcact="undistort"]');
  if (ud) {
    ud.classList.toggle('on', !!(s.settings && s.settings.undistort));
    ud.disabled = !(s.lens && s.lens.picture_ok);
  }
  const sl = $('#cams').querySelector('[data-tcact="sleep"]');
  if (sl) sl.textContent = s.asleep ? 'Wake' : 'Sleep';
  const lsel = $('#tc-level');
  if (lsel && document.activeElement !== lsel) {
    const lit = [0, 1, 2, 3].filter((k) => (s.leds >> k) & 1);
    const vals = (lit.length ? lit : [0, 1, 2, 3]).map((k) => (s.levels || [])[k]);
    const one = vals.every((v) => v === vals[0]) ? vals[0] : null;
    const opts = TC_LEVELS.map((v) => [String(v), `${v / 10} %`]);
    if (!TC_LEVELS.includes(one)) opts.unshift(['', one == null ? (s.levels ? 'mixed' : 'level') : `${one / 10} %`]);
    const key = JSON.stringify(opts);
    if (lsel.dataset.key !== key) {
      lsel.dataset.key = key;
      lsel.innerHTML = opts.map(([v, t]) => `<option value="${v}">${esc(t)}</option>`).join('');
    }
    lsel.value = TC_LEVELS.includes(one) ? String(one) : '';
    lsel.disabled = !s.dim;
  }
  const sel = $('#tc-bright');
  const key = JSON.stringify((s.ladder || []).map((o) => [o.label, o.exposure, o.gain]));
  if (sel && document.activeElement !== sel && sel.dataset.key !== key) {  // not while it is open
    tcLadder = s.ladder || [];
    sel.dataset.key = key;
    sel.innerHTML = tcLadder.length
      ? tcLadder.map((o, i) => `<option value="${i}" title="${esc(o.title)}"${o.stops === 0 ? ' selected' : ''}>${esc(o.label)}</option>`).join('')
      : '<option>exposure</option>';
    sel.disabled = !tcLadder.length;
  }
  el.textContent = [s.connected ? '' : 'not connected', s.asleep ? 'asleep' : '',
    s.exposure != null ? `exposure 0x${s.exposure.toString(16)}, gain ${s.gain.toFixed(2)}×` : 'registers unknown',
    s.top != null ? `top ${Math.round(s.top * 1000)} mV over black` : '',
    s.capture_s ? `${s.capture_s.toFixed(2)} s a capture` : '', s.busy ? `busy: ${s.busy}` : '', s.note,
    s.error ? `⚠ ${s.error}` : ''].filter(Boolean).join(' · ');
}
async function pollToolcam() {
  try { toolcamState(await (await fetch('/api/toolcam')).json()); } catch { /* the next poll */ }
}
function stopToolcam() {
  clearInterval(tcPoll);
  tcPoll = null;
}
async function toolcamAct(t) {
  const post = (path, body) => api('POST', '/api/toolcam' + path, body || {});
  const d = t.dataset;
  try {
    if (d.tcview) {
      tcStore.set(d.tcview);
      return showCams('toolcam');
    }
    if (d.tcled) await post('/leds', { led: d.tcled, on: !t.classList.contains('on') });
    else if (d.tcact === 'auto') await post('/auto_exposure');
    else if (d.tcact === 'sleep') await post('/sleep', { on: t.textContent === 'Sleep' });
    else if (d.tcact === 'reset') await post('/reset');
    else if (d.tcact === 'undistort') await post('/settings', { undistort: !t.classList.contains('on') });
    else if (d.tcact === 'save') toast(`Saved: ${(await post('/save')).saved}-*`);
  } catch { /* api() told */ }
  setTimeout(pollToolcam, 400);
}
async function toolcamBright(sel) {
  const o = tcLadder[+sel.value];
  sel.blur();                           // the list redrawn with the new forecast
  if (!o || o.stops === 0) return;
  try {
    await api('POST', '/api/toolcam/regs', { exposure: o.exposure, gain: o.gain });
    toast(`Writing ${o.title} (~5 s): the stream shows it after`);
  } catch { /* api() told */ }
  setTimeout(pollToolcam, 400);
}
$('#cams-button').addEventListener('click', () => ($('#cams').hidden ? showCams() : hideCams()));
loadWebcams();
