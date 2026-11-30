(() => {
  const $ = (sel) => document.querySelector(sel);
  const TARGETS = [
    { key: 'fan', label: 'Quạt' },
    { key: 'pump', label: 'Bơm' },
    { key: 'lamp', label: 'Đèn' },
  ];
  const busy = new Set();
  let status = null;
  let telemetry = [];

  async function api(path, options) {
    const res = await fetch(path, options);
    let body = null;
    try { body = await res.json(); } catch (e) { /* empty body */ }
    return { ok: res.ok, status: res.status, body };
  }

  function badge(el, on, text) {
    el.className = 'badge ' + (on ? 'on' : 'off');
    el.textContent = text;
  }

  // ------------------------------------------------------------------ switches
  const list = $('#switches');
  const switches = {};
  for (const t of TARGETS) {
    const li = document.createElement('li');
    const info = document.createElement('div');
    const name = document.createElement('div');
    name.className = 'name';
    name.textContent = t.label;
    const state = document.createElement('div');
    state.className = 'state';
    info.append(name, state);
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'switch';
    btn.setAttribute('role', 'switch');
    btn.setAttribute('aria-label', t.label);
    btn.addEventListener('click', () => toggle(t.key));
    li.append(info, btn);
    list.append(li);
    switches[t.key] = { btn, state };
  }

  function renderSwitches() {
    for (const t of TARGETS) {
      const value = status ? status.actuators[t.key] : null;
      const { btn, state } = switches[t.key];
      const isBusy = busy.has(t.key);
      btn.setAttribute('aria-checked', String(value === true));
      btn.classList.toggle('busy', isBusy);
      btn.disabled = isBusy || !status || !status.bridge_connected;
      state.textContent = isBusy ? 'Đang chờ ESP biên xác nhận…'
        : value === null || value === undefined ? 'Chưa rõ' : value ? 'Đang bật' : 'Đang tắt';
    }
  }

  function message(text, isError) {
    const el = $('#ctl-msg');
    el.textContent = text;
    el.classList.toggle('err', !!isError);
  }

  async function toggle(target) {
    const next = !(status && status.actuators[target] === true);
    const label = TARGETS.find((t) => t.key === target).label;
    busy.add(target);
    message('');
    renderSwitches();
    try {
      const r = await api('/api/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target, value: next }),
      });
      if (r.status === 200) message(label + ' đã ' + (next ? 'bật' : 'tắt') + '.');
      else if (r.status === 202) message('Lệnh đang chờ xử lý, trạng thái sẽ cập nhật sau.');
      else if (r.status === 504) message('ESP biên không phản hồi. Kiểm tra nguồn rồi thử lại.', true);
      else if (r.status === 503) message('Bridge chưa kết nối. Cắm lại USB và kiểm tra cổng COM.', true);
      else message('Lệnh bị từ chối: ' + ((r.body && r.body.error) || r.status), true);
    } catch (e) {
      message('Không gọi được gateway.', true);
    } finally {
      busy.delete(target);
      await refreshStatus();
      refreshEvents();
    }
  }

  // -------------------------------------------------------------------- status
  const fmt = (v, d) => (v === null || v === undefined ? '--' : Number(v).toFixed(d));

  async function refreshStatus() {
    try {
      const r = await api('/api/status');
      if (!r.ok) throw new Error('status');
      status = r.body;
    } catch (e) {
      status = null;
      badge($('#b-node'), false, 'Gateway mất kết nối');
      renderSwitches();
      return;
    }
    $('#device-line').textContent = status.device_id + (status.bridge_mac ? ' · bridge ' + status.bridge_mac : '');
    badge($('#b-node'), status.online, status.online ? 'ESP biên online' : 'ESP biên offline');
    badge($('#b-bridge'), status.bridge_connected, status.bridge_connected ? 'Bridge UART nối' : 'Bridge UART mất');
    const mqtt = $('#b-mqtt');
    if (!status.mqtt_enabled) { mqtt.className = 'badge'; mqtt.textContent = 'CoreIoT tắt'; }
    else badge(mqtt, status.mqtt_connected, status.mqtt_connected ? 'CoreIoT nối' : 'CoreIoT mất');
    $('#temp').textContent = fmt(status.temperature, 1);
    $('#hum').textContent = fmt(status.humidity, 1);
    $('#seen').textContent = status.sensor_error ? 'Lỗi cảm biến: ' + status.sensor_error
      : status.last_seen_age_sec === null ? 'Chưa nhận dữ liệu'
      : 'Cập nhật ' + Math.round(status.last_seen_age_sec) + ' giây trước';
    renderSwitches();
  }

  // --------------------------------------------------------------------- chart
  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

  function drawSeries(ctx, rows, key, color, box, min, max) {
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    let pen = false;
    rows.forEach((row, i) => {
      const v = row[key];
      if (v === null || v === undefined) { pen = false; return; }
      const x = box.l + (rows.length < 2 ? 0 : (i / (rows.length - 1)) * (box.r - box.l));
      const y = box.b - ((v - min) / (max - min)) * (box.b - box.t);
      if (pen) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      pen = true;
    });
    ctx.stroke();
  }

  function range(rows, key, pad) {
    const vals = rows.map((r) => r[key]).filter((v) => v !== null && v !== undefined);
    if (!vals.length) return [0, 1];
    let lo = Math.min(...vals) - pad, hi = Math.max(...vals) + pad;
    if (hi - lo < 2) { lo -= 1; hi += 1; }
    return [lo, hi];
  }

  function drawChart() {
    const canvas = $('#chart');
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    const ctx = canvas.getContext('2d');
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, w, h);
    const box = { l: 36, r: w - 36, t: 10, b: h - 22 };
    ctx.strokeStyle = css('--line');
    ctx.fillStyle = css('--muted');
    ctx.font = '12px system-ui, sans-serif';
    ctx.lineWidth = 1;
    for (let i = 0; i <= 3; i++) {
      const y = box.t + (i / 3) * (box.b - box.t);
      ctx.beginPath(); ctx.moveTo(box.l, y); ctx.lineTo(box.r, y); ctx.stroke();
    }
    if (telemetry.length < 2) {
      ctx.textAlign = 'center';
      ctx.fillText('Chưa đủ dữ liệu để vẽ biểu đồ', w / 2, h / 2);
      return;
    }
    const [tMin, tMax] = range(telemetry, 'temperature', 0.5);
    const [hMin, hMax] = range(telemetry, 'humidity', 2);
    drawSeries(ctx, telemetry, 'temperature', css('--temp'), box, tMin, tMax);
    drawSeries(ctx, telemetry, 'humidity', css('--hum'), box, hMin, hMax);
    ctx.textAlign = 'right';
    ctx.fillText(tMax.toFixed(1), box.l - 6, box.t + 4);
    ctx.fillText(tMin.toFixed(1), box.l - 6, box.b + 4);
    ctx.textAlign = 'left';
    ctx.fillText(hMax.toFixed(0), box.r + 6, box.t + 4);
    ctx.fillText(hMin.toFixed(0), box.r + 6, box.b + 4);
    const time = (row) => new Date(row.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    ctx.textAlign = 'left';
    ctx.fillText(time(telemetry[0]), box.l, h - 4);
    ctx.textAlign = 'right';
    ctx.fillText(time(telemetry[telemetry.length - 1]), box.r, h - 4);
  }

  async function refreshTelemetry() {
    try {
      const r = await api('/api/telemetry?limit=60');
      if (r.ok) { telemetry = r.body; drawChart(); }
    } catch (e) { /* keep previous chart */ }
  }

  // -------------------------------------------------------------------- events
  async function refreshEvents() {
    const cat = $('#cat').value;
    try {
      const r = await api('/api/events?limit=50' + (cat ? '&category=' + encodeURIComponent(cat) : ''));
      if (!r.ok) return;
      const body = $('#events');
      body.replaceChildren();
      if (!r.body.length) {
        const tr = document.createElement('tr');
        const td = document.createElement('td');
        td.colSpan = 4; td.className = 'empty'; td.textContent = 'Chưa có sự kiện.';
        tr.append(td); body.append(tr);
        return;
      }
      for (const ev of r.body) {
        const tr = document.createElement('tr');
        const cells = [
          [new Date(ev.timestamp).toLocaleTimeString(), 'time'],
          [ev.level, 'lvl-' + ev.level],
          [ev.category, ''],
          [ev.message, ''],
        ];
        for (const [text, cls] of cells) {
          const td = document.createElement('td');
          td.textContent = text;
          if (cls) td.className = cls;
          tr.append(td);
        }
        body.append(tr);
      }
    } catch (e) { /* keep previous rows */ }
  }

  // --------------------------------------------------------------------- theme
  $('#theme').addEventListener('click', () => {
    const root = document.documentElement;
    const dark = css('color-scheme') === 'dark' || root.dataset.theme === 'dark';
    root.dataset.theme = dark ? 'light' : 'dark';
    drawChart();
  });
  $('#cat').addEventListener('change', refreshEvents);
  window.addEventListener('resize', drawChart);

  refreshStatus(); refreshTelemetry(); refreshEvents();
  setInterval(refreshStatus, 2000);
  setInterval(refreshTelemetry, 5000);
  setInterval(refreshEvents, 5000);
})();
