'use strict';
const $ = (id) => document.getElementById(id);
const canvas = $('screen'), ctx = canvas.getContext('2d'), stage = $('stage'), ime = $('ime');

// ------------------------------------------------------------------ state
const store = {
  get: (k, d) => localStorage.getItem('rs_' + k) ?? d,
  set: (k, v) => localStorage.setItem('rs_' + k, v),
  del: (k) => localStorage.removeItem('rs_' + k),
};
const params = new URLSearchParams(location.search);
if (params.get('k')) { store.set('token', params.get('k')); history.replaceState(null, '', location.pathname); }
let token = store.get('token', null);
let ws = null, paused = false, reconnectTimer = null;
let imgW = 0, imgH = 0;
const view = { zoom: 1, px: 0, py: 0 };
let mode = store.get('mode', 'direct');           // 'direct' | 'trackpad'
let speed = parseFloat(store.get('speed', '1.5'));
let zoomMode = false;
let frames = 0, bytes = 0;

function send(o) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); }

// ------------------------------------------------------------------ connection
function showStatus(t) { $('status-text').textContent = t; $('status').classList.remove('hidden'); }
function setControl(on) { canControl = on; $('stats').dataset.ro = on ? '' : '  view only'; }
function hideStatus() { $('status').classList.add('hidden'); }
function showLogin(err) {
  hideStatus();
  $('login').classList.remove('hidden');
  $('login-err').textContent = err || '';
  $('token').focus();
}

function connect() {
  clearTimeout(reconnectTimer);
  if (!token) return showLogin();
  if (ws && ws.readyState <= 1) return;
  showStatus('Connecting');
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const sock = new WebSocket(`${proto}//${location.host}/ws?k=${encodeURIComponent(token)}`);
  ws = sock;
  sock.binaryType = 'arraybuffer';
  let received = 0, drawn = 0;
  sock.onmessage = async (ev) => {
    if (typeof ev.data === 'string') {
      const m = JSON.parse(ev.data);
      if (m.t === 'hello') {
        hideStatus();
        document.title = `${m.host} · Remote Screen`;
        applyCfg(m.cfg);
        setControl(m.control);
        hasTouchpad = !!m.touchpad;
      } else if (m.t === 'cfg') applyCfg(m.cfg);
      else if (m.t === 'control') setControl(m.on);
      return;
    }
    frames++; bytes += ev.data.byteLength;
    const n = ++received;
    try {
      const bmp = await createImageBitmap(new Blob([ev.data], { type: 'image/jpeg' }));
      if (n > drawn) {  // frames decode in parallel: never paint an older one over a newer one
        drawn = n;
        if (bmp.width !== imgW || bmp.height !== imgH) {
          imgW = canvas.width = bmp.width; imgH = canvas.height = bmp.height; layout();
        }
        ctx.drawImage(bmp, 0, 0);
      }
      bmp.close();
    } catch (e) { /* corrupt frame: skip */ }
    if (sock === ws) send({ t: 'ack' });
  };
  sock.onclose = (ev) => {
    if (sock !== ws) return;
    ws = null;
    if (ev.code === 4001) {
      store.del('token'); token = null;
      return showLogin(ev.reason === 'key changed' ? 'The access key was changed on the computer.' : 'Wrong access key.');
    }
    if (paused) return;
    if (ev.code === 4002) {  // kicked from the computer's control panel: don't fight it
      showStatus('Disconnected by the computer · tap to reconnect');
      $('status').classList.add('tap');
      $('status').onclick = () => { $('status').classList.remove('tap'); $('status').onclick = null; connect(); };
      return;
    }
    showStatus('Reconnecting');
    reconnectTimer = setTimeout(connect, 1500);
  };
}

$('login-form').addEventListener('submit', (e) => {
  e.preventDefault();
  token = $('token').value.trim();
  if (!token) return;
  store.set('token', token);
  $('login').classList.add('hidden');
  connect();
});

// stop streaming while the tab/app is in the background (saves battery & data)
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { paused = true; if (ws) { send({ t: 'release' }); ws.close(1000); } }
  else { paused = false; connect(); }
});

setInterval(() => {
  $('stats').textContent = ws ? `${String(frames).padStart(2, '\u2007')} fps  ${(bytes / 1048576).toFixed(1)} MB/s${$('stats').dataset.ro || ''}` : '';
  frames = 0; bytes = 0;
}, 1000);

// ------------------------------------------------------------------ layout / view
function layout() {
  if (!imgW) return;
  const r = stage.getBoundingClientRect();
  const s = Math.min(r.width / imgW, r.height / imgH) * view.zoom;
  const w = imgW * s, h = imgH * s;
  const clampAxis = (size, box, pan) => {
    const centered = (box - size) / 2;
    if (size <= box) return [centered, 0];
    const pos = Math.min(0, Math.max(box - size, centered + pan));
    return [pos, pos - centered];
  };
  let x, y;
  [x, view.px] = clampAxis(w, r.width, view.px);
  [y, view.py] = clampAxis(h, r.height, view.py);
  Object.assign(canvas.style, { left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px' });
}
new ResizeObserver(layout).observe(stage);

function zoomAt(z, cx, cy) {
  const r = canvas.getBoundingClientRect();
  const fx = (cx - r.left) / r.width, fy = (cy - r.top) / r.height;
  view.zoom = Math.min(6, Math.max(1, z));
  layout();
  const r2 = canvas.getBoundingClientRect();
  view.px += cx - (r2.left + fx * r2.width);
  view.py += cy - (r2.top + fy * r2.height);
  layout();
}

function norm(x, y) {
  const r = canvas.getBoundingClientRect();
  return { x: (x - r.left) / r.width, y: (y - r.top) / r.height };
}

// ------------------------------------------------------------------ batched pointer output
let pendMove = null, pendRel = null, pendWheel = null, rafOn = false;
function flush() {
  if (pendMove) { send({ t: 'move', ...pendMove }); pendMove = null; }
  if (pendRel) { send({ t: 'rel', dx: pendRel.dx, dy: pendRel.dy }); pendRel = null; }
  if (pendWheel) { send({ t: 'wheel', dx: pendWheel.dx, dy: pendWheel.dy }); pendWheel = null; }
}
function schedule() { if (!rafOn) { rafOn = true; requestAnimationFrame(() => { rafOn = false; flush(); }); } }
function moveTo(x, y) { pendMove = norm(x, y); schedule(); }
function moveRel(dx, dy) {
  pendRel = pendRel || { dx: 0, dy: 0 };
  pendRel.dx += dx; pendRel.dy += dy;
  schedule();
}
function wheel(dx, dy) {
  pendWheel = pendWheel || { dx: 0, dy: 0 };
  pendWheel.dx += dx; pendWheel.dy += dy;
  schedule();
}
function button(b, down) { flush(); send({ t: 'btn', b, down }); if (!down) consumeMods(); }
function click(b) { button(b, true); button(b, false); }

// ------------------------------------------------------------------ one-shot modifiers (Ctrl/Alt/Shift/Super)
const latched = new Set();
document.querySelectorAll('#bar .mod').forEach((btn) => {
  btn.addEventListener('click', () => {
    const code = btn.dataset.code;
    if (latched.has(code)) { latched.delete(code); send({ t: 'key', code, down: false }); }
    else { latched.add(code); send({ t: 'key', code, down: true }); }
    btn.classList.toggle('on', latched.has(code));
  });
});
function consumeMods() {
  if (!latched.size) return;
  for (const code of latched) send({ t: 'key', code, down: false });
  latched.clear();
  document.querySelectorAll('#bar .mod').forEach((b) => b.classList.remove('on'));
}
const tapKey = (code) => { send({ t: 'combo', codes: [code] }); consumeMods(); };

// ------------------------------------------------------------------ mouse (desktop browsers)
let mousePan = null;
stage.addEventListener('mousedown', (e) => e.preventDefault()); // keep phone keyboard / focus where it is
stage.addEventListener('touchstart', (e) => e.preventDefault(), { passive: false });
stage.addEventListener('contextmenu', (e) => e.preventDefault());

stage.addEventListener('pointerdown', (e) => {
  closePanels();
  stage.setPointerCapture(e.pointerId);
  if (e.pointerType !== 'mouse') return touchDown(e);
  if (document.activeElement && document.activeElement !== ime) document.activeElement.blur();
  if (zoomMode) { mousePan = { x: e.clientX, y: e.clientY }; return; }
  moveTo(e.clientX, e.clientY);
  button(e.button, true);
});
stage.addEventListener('pointermove', (e) => {
  if (e.pointerType !== 'mouse') return touchMove(e);
  if (zoomMode) {
    if (mousePan) { view.px += e.clientX - mousePan.x; view.py += e.clientY - mousePan.y; mousePan = { x: e.clientX, y: e.clientY }; layout(); }
    return;
  }
  moveTo(e.clientX, e.clientY);
});
const pointerEnd = (e) => {
  if (e.pointerType !== 'mouse') return touchUp(e);
  if (zoomMode) { mousePan = null; return; }
  button(e.button, false);
};
stage.addEventListener('pointerup', pointerEnd);
stage.addEventListener('pointercancel', pointerEnd);
stage.addEventListener('wheel', (e) => {
  e.preventDefault();
  if (zoomMode) return zoomAt(view.zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15), e.clientX, e.clientY);
  const f = e.deltaMode === 1 ? 1 / 3 : e.deltaMode === 2 ? 3 : 1 / 100;
  wheel(e.deltaX * f, e.deltaY * f);
}, { passive: false });

// ------------------------------------------------------------------ touch gestures
// When the computer offers a virtual touchpad (Linux), touches are replayed on it, so the computer's
// own touchpad settings apply: tap-to-click, scrolling, and 3/4-finger gestures (workspaces, overview...).
//   Trackpad mode: every touch goes to the virtual touchpad.
//   Direct mode:   1-2 fingers act on the point you touch; 3+ fingers go to the virtual touchpad.
// Without one (Windows): 3/4-finger swipes are sent as gestures and become Windows shortcuts.
// Direct (emulated): tap = click there, long-press = right click, drag = mouse drag,
//   2-finger drag = scroll, 2-finger tap = right click, 3-finger tap = middle click
// Trackpad (emulated): slide = move, tap = click, double-tap + slide = drag, 2-finger = scroll / right click
const touches = new Map();
let g = null, longPress = null, lastTap = { t: 0, x: 0, y: 0 };
let hasTouchpad = false, canControl = true;
const TAP_SLOP = 10, SWIPE_MIN = 60;
const centroid = () => {
  let x = 0, y = 0; for (const t of touches.values()) { x += t.x; y += t.y; }
  return { x: x / touches.size, y: y / touches.size };
};
const spread = () => { const [a, b] = [...touches.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };

// ---- virtual touchpad passthrough
const tp = { on: false, queued: false, moved: false };
function tpSend() {
  tp.queued = false;
  const r = stage.getBoundingClientRect();
  const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  send({ t: 'tp', p: [...touches].map(([id, t]) => [id, Math.round((t.x - cx) * speed), Math.round((t.y - cy) * speed)]) });
}
function tpQueue() {
  if (tp.queued) return;
  tp.queued = true;
  requestAnimationFrame(() => { if (tp.queued) tpSend(); });
}
function tpStart() {
  clearTimeout(longPress);
  if (g && g.type === 'one' && g.dragging) button(0, false);
  flush();
  g = { type: 'tp' };
  tp.on = true; tp.moved = false;
}

function touchDown(e) {
  touches.set(e.pointerId, { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY });
  clearTimeout(longPress);
  const now = performance.now();
  if (!zoomMode && hasTouchpad && canControl && (tp.on || mode === 'trackpad' || touches.size >= 3)) {
    if (!tp.on) tpStart();
    return tpSend();  // finger changes go out immediately, so quick taps are never lost
  }
  if (touches.size === 1) {
    g = { type: 'one', t0: now, moved: false, dragging: false, consumed: false,
          dragArm: mode === 'trackpad' && now - lastTap.t < 300 && Math.hypot(e.clientX - lastTap.x, e.clientY - lastTap.y) < 40 };
    if (mode === 'direct' && !zoomMode) {
      longPress = setTimeout(() => {
        if (!g || g.type !== 'one' || g.moved) return;
        g.consumed = true;
        moveTo(e.clientX, e.clientY); click(2);
        navigator.vibrate?.(25);
      }, 550);
    }
  } else {
    if (g && g.type === 'one' && g.dragging) button(0, false);
    const c = centroid();
    g = { type: touches.size === 2 ? 'two' : 'multi', n: Math.max(touches.size, g && g.n || 0), t0: now,
          moved: false, cx: c.x, cy: c.y, sx: c.x, sy: c.y, dist: touches.size === 2 ? spread() : 0,
          zoom0: view.zoom, ended: false };
  }
}

function touchMove(e) {
  const t = touches.get(e.pointerId);
  if (!t || !g) return;
  const dx = e.clientX - t.x, dy = e.clientY - t.y;
  t.x = e.clientX; t.y = e.clientY;
  if (g.type === 'tp') {
    if (Math.hypot(t.x - t.sx, t.y - t.sy) > TAP_SLOP) tp.moved = true;
    return tpQueue();
  }
  if (g.type === 'one') {
    if (!g.moved && Math.hypot(t.x - t.sx, t.y - t.sy) > TAP_SLOP) { g.moved = true; clearTimeout(longPress); }
    if (zoomMode) { view.px += dx; view.py += dy; layout(); return; }
    if (g.consumed) return;
    if (mode === 'direct') {
      if (g.moved && !g.dragging) { moveTo(t.sx, t.sy); button(0, true); g.dragging = true; }
      if (g.dragging) moveTo(t.x, t.y);
    } else {
      moveRel(dx * speed, dy * speed);
      if (g.dragArm && g.moved && !g.dragging) { button(0, true); g.dragging = true; }
    }
  } else if (g.type === 'two' && touches.size === 2 && !g.ended) {
    const c = centroid();
    const cdx = c.x - g.cx, cdy = c.y - g.cy;
    if (!g.moved && (Math.hypot(cdx, cdy) > TAP_SLOP || Math.abs(spread() - g.dist) > TAP_SLOP)) g.moved = true;
    if (zoomMode) {
      zoomAt(g.zoom0 * spread() / g.dist, c.x, c.y);
      view.px += cdx; view.py += cdy; layout();
    } else if (g.moved) {
      wheel(-cdx / 40, -cdy / 40);
    }
    g.cx = c.x; g.cy = c.y;
  } else if (g.type === 'multi' && !g.ended) {
    const c = centroid();
    g.cx = c.x; g.cy = c.y;
    if (Math.hypot(t.x - t.sx, t.y - t.sy) > TAP_SLOP) g.moved = true;
  }
}

function touchUp(e) {
  const t = touches.get(e.pointerId);
  touches.delete(e.pointerId);
  if (!g || !t) return;
  if (g.type === 'tp') {
    tpSend();
    if (touches.size === 0) {
      tp.on = false; g = null;
      if (!tp.moved && latched.size) setTimeout(consumeMods, 400);  // after the computer's tap-click
    }
    return;
  }
  const dur = performance.now() - g.t0;
  if (g.type === 'one') {
    clearTimeout(longPress);
    if (g.dragging) button(0, false);
    else if (!g.moved && !g.consumed && !zoomMode && dur < 450) {
      if (mode === 'direct') moveTo(t.sx, t.sy);
      click(0);
      lastTap = { t: performance.now(), x: t.x, y: t.y };
    }
    g = null;
    return;
  }
  // multi-finger: decide once the first finger lifts, then ignore the rest
  if (!g.ended) {
    g.ended = true;
    const mx = g.cx - g.sx, my = g.cy - g.sy;
    if (g.type === 'multi' && !zoomMode && Math.max(Math.abs(mx), Math.abs(my)) > SWIPE_MIN) {
      const dir = Math.abs(mx) > Math.abs(my) ? (mx < 0 ? 'left' : 'right') : (my < 0 ? 'up' : 'down');
      send({ t: 'gesture', n: g.n, dir });
    } else if (!g.moved && !zoomMode && dur < 400) {
      if (mode === 'direct') moveTo(g.cx, g.cy);
      click(g.type === 'two' ? 2 : 1);
    }
  }
  if (touches.size === 0) g = null;
}

// ------------------------------------------------------------------ keyboard
const KEY_TO_CODE = { Enter: 'Enter', Backspace: 'Backspace', Tab: 'Tab', Escape: 'Escape', Delete: 'Delete',
  ArrowUp: 'ArrowUp', ArrowDown: 'ArrowDown', ArrowLeft: 'ArrowLeft', ArrowRight: 'ArrowRight',
  Home: 'Home', End: 'End', PageUp: 'PageUp', PageDown: 'PageDown' };
const codeOf = (e) => e.code || KEY_TO_CODE[e.key] || '';
const MODS = new Set(['ControlLeft', 'ControlRight', 'AltLeft', 'AltRight', 'ShiftLeft', 'ShiftRight', 'MetaLeft', 'MetaRight']);
const isField = (el) => el && (el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.tagName === 'TEXTAREA');

// physical keyboard (desktop browser, or BT keyboard on the phone)
window.addEventListener('keydown', (e) => {
  if (isField(e.target) || !$('login').classList.contains('hidden')) return;
  const code = codeOf(e);
  if (!code) return;
  e.preventDefault();
  if (!e.repeat) send({ t: 'key', code, down: true });
});
window.addEventListener('keyup', (e) => {
  if (isField(e.target) || !$('login').classList.contains('hidden')) return;
  const code = codeOf(e);
  if (!code) return;
  e.preventDefault();
  send({ t: 'key', code, down: false });
  if (!MODS.has(code)) consumeMods();
});
window.addEventListener('blur', () => send({ t: 'release' }));

// phone on-screen keyboard: diff a hidden textarea (soft keyboards rarely send real key events)
const SENTINEL = '\n'.repeat(8);
let imeVal = SENTINEL, composing = false;
function resetIme() { ime.value = imeVal = SENTINEL; ime.setSelectionRange(SENTINEL.length, SENTINEL.length); }
ime.addEventListener('compositionstart', () => { composing = true; });
ime.addEventListener('compositionend', () => { composing = false; });
ime.addEventListener('input', () => {
  const nv = ime.value;
  let i = 0;
  while (i < nv.length && i < imeVal.length && nv[i] === imeVal[i]) i++;
  const del = imeVal.length - i, ins = nv.slice(i);
  for (let k = 0; k < del; k++) send({ t: 'combo', codes: ['Backspace'] });
  if (ins) send({ t: 'text', s: ins });
  if (del || ins) consumeMods();
  imeVal = nv;
  if (!composing && (nv.length < 4 || nv.length > 200)) resetIme();
});
ime.addEventListener('keydown', (e) => {
  if (e.isComposing || e.keyCode === 229 || e.key === 'Unidentified') return;
  const code = codeOf(e);
  if (!code || !(e.key.length > 1 || e.ctrlKey || e.metaKey || e.altKey)) return; // printable → input event
  e.preventDefault();
  e.stopPropagation();
  if (!e.repeat) send({ t: 'key', code, down: true });
  ime.dataset.held = (ime.dataset.held || '') + ' ' + code;
});
ime.addEventListener('keyup', (e) => {
  const code = codeOf(e);
  if (!code || !(ime.dataset.held || '').includes(' ' + code)) return;
  e.preventDefault();
  e.stopPropagation();
  ime.dataset.held = ime.dataset.held.replace(' ' + code, '');
  send({ t: 'key', code, down: false });
  if (!MODS.has(code)) consumeMods();
});
ime.addEventListener('blur', () => $('b-kbd').classList.remove('on'));
ime.addEventListener('focus', () => $('b-kbd').classList.add('on'));

// ------------------------------------------------------------------ toolbar
function setMode(m) {
  mode = m; store.set('mode', m);
  document.querySelectorAll('#b-mode button').forEach((b) => b.classList.toggle('on', b.dataset.mode === m));
}
setMode(mode);
document.querySelectorAll('#b-mode button').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));

$('b-kbd').addEventListener('click', () => {
  if (document.activeElement === ime) ime.blur();
  else { resetIme(); ime.focus(); }
});
// keep the phone keyboard open while pressing toolbar buttons
document.querySelectorAll('#bar button, .panel button').forEach((b) => b.addEventListener('mousedown', (e) => e.preventDefault()));

function closePanels() { $('keys').classList.add('hidden'); $('settings').classList.add('hidden'); }
function togglePanel(id) {
  const el = $(id), open = el.classList.contains('hidden');
  closePanels();
  el.classList.toggle('hidden', !open);
}
$('b-keys').addEventListener('click', () => togglePanel('keys'));
$('b-settings').addEventListener('click', () => togglePanel('settings'));
document.querySelectorAll('#keys [data-key]').forEach((b) => b.addEventListener('click', () => tapKey(b.dataset.key)));
document.querySelectorAll('#keys [data-combo]').forEach((b) => b.addEventListener('click', () => {
  send({ t: 'combo', codes: b.dataset.combo.split(' ') }); consumeMods();
}));

$('b-zoom').addEventListener('click', () => {
  zoomMode = !zoomMode;
  $('b-zoom').classList.toggle('on', zoomMode);
  document.body.classList.toggle('zoom', zoomMode);
  if (!zoomMode && view.zoom < 1.05) { view.zoom = 1; layout(); }
});
$('b-zoom').addEventListener('dblclick', () => { view.zoom = 1; view.px = view.py = 0; layout(); });

$('b-full').addEventListener('click', async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else { await document.documentElement.requestFullscreen(); await screen.orientation?.lock?.('landscape').catch(() => {}); }
  } catch (e) { /* not supported */ }
});

function setBar(show) {
  document.body.classList.toggle('nobar', !show);
  stage.classList.toggle('withbar', show);
  store.set('bar', show ? '1' : '0');
  if (!show) closePanels();
  layout();
}
setBar(store.get('bar', '1') === '1');
$('b-hide').addEventListener('click', () => setBar(false));
$('b-show').addEventListener('click', () => setBar(true));

// ------------------------------------------------------------------ settings
function applyCfg(c) {
  $('s-quality').value = c.quality; $('v-quality').textContent = c.quality;
  const sc = $('s-scale');
  sc.innerHTML = '';
  for (const v of c.scales || [c.scale]) sc.add(new Option(Math.round(v * 100) + '%', v));
  sc.value = String(c.scale);
  const fp = $('s-fps');
  if (![...fp.options].some((o) => +o.value === c.fps)) fp.add(new Option(c.fps, c.fps));
  fp.value = String(c.fps);
}
$('s-quality').addEventListener('input', (e) => { $('v-quality').textContent = e.target.value; });
$('s-quality').addEventListener('change', (e) => send({ t: 'cfg', quality: +e.target.value }));
$('s-scale').addEventListener('change', (e) => send({ t: 'cfg', scale: +e.target.value }));
$('s-fps').addEventListener('change', (e) => send({ t: 'cfg', fps: +e.target.value }));
$('s-speed').value = speed; $('v-speed').textContent = speed + '×';
$('s-speed').addEventListener('input', (e) => { speed = +e.target.value; store.set('speed', speed); $('v-speed').textContent = speed + '×'; });
$('b-logout').addEventListener('click', () => { store.del('token'); location.reload(); });

connect();

// inside the Android app the viewer is already full screen: the button rotates instead
if (window.RemoteScreenApp) {
  const b = $('b-full');
  const nb = b.cloneNode(false);  // drop the fullscreen listener
  nb.innerHTML = '<svg><use href="#i-rotate"/></svg>'; nb.title = 'Rotate';
  nb.addEventListener('mousedown', (e) => e.preventDefault());
  nb.addEventListener('click', () => window.RemoteScreenApp.rotate());
  b.replaceWith(nb);
}
