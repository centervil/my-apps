"use strict";
// All dynamic text is inserted with textContent (EPG is external input).
let currentState = null;
let selectedProgram = null;
let selectedMode = "3倍";
let viewDay = null;      // Date at local midnight of the day being shown
let viewStartHour = null; // window start hour (may exceed 23 for late night)
const WINDOW_HOURS = 6;
const PX_PER_MIN = 1.7;

function csrfToken() {
  const match = document.cookie.match(/(?:^|;\s*)csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}
function firetvToken() {
  try {
    if (window.TorneBridge && window.TorneBridge.token) {
      return window.TorneBridge.token();
    }
  } catch (e) { /* fall through */ }
  return "";
}
function authHeaders(extra) {
  const headers = Object.assign({}, extra || {});
  const token = firetvToken();
  if (token) headers["X-FireTV-Token"] = token;
  const csrf = csrfToken();
  if (csrf) headers["X-CSRF-Token"] = csrf;
  return headers;
}
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}
const pad = (n) => String(n).padStart(2, "0");
function fmtTime(d) { return pad(d.getHours()) + ":" + pad(d.getMinutes()); }
function fmtDayTime(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return "";
  return (d.getMonth() + 1) + "/" + d.getDate() + " " + fmtTime(d);
}
let toastTimer = null;
function showToast(message) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 5000);
}
function showBanner(message) {
  const banner = document.getElementById("banner");
  if (message) { banner.textContent = message; banner.hidden = false; }
  else banner.hidden = true;
}

async function refreshState() {
  let res;
  try {
    res = await fetch("/api/state", { headers: authHeaders() });
  } catch (e) {
    showBanner("サーバーに接続できません。表示は前回の内容です。");
    return false;
  }
  if (res.status === 401) { showLogin(); return false; }
  if (!res.ok) {
    showBanner("状態を取得できませんでした（" + res.status + "）。");
    return false;
  }
  document.getElementById("login").hidden = true;
  document.getElementById("app-main").hidden = false;
  document.body.classList.add("logged-in");
  const nextState = await res.json();
  const unchanged = currentState &&
    JSON.stringify(currentState) === JSON.stringify(nextState);
  currentState = nextState;
  if (!unchanged) renderPreservingFocus();
  return true;
}

// Re-rendering rebuilds the DOM; keep Fire TV / keyboard focus and scroll
// position so automatic refresh never steals the user's place.
function renderPreservingFocus() {
  const active = document.activeElement;
  const label = active && active.getAttribute
    ? active.getAttribute("aria-label") : null;
  const id = active && active.id ? active.id : null;
  const scrollX = window.scrollX, scrollY = window.scrollY;
  render();
  window.scrollTo(scrollX, scrollY);
  if (active && active !== document.body &&
      !document.contains(active)) {
    const target = (id && document.getElementById(id)) ||
      (label && document.querySelector(
        '[aria-label="' + label.replace(/"/g, "") + '"]'));
    if (target) target.focus({ preventScroll: true });
  }
}

let loginShown = false;
async function showLogin() {
  document.getElementById("app-main").hidden = true;
  document.body.classList.remove("logged-in");
  document.getElementById("login").hidden = false;
  showBanner("");
  if (loginShown) return;
  loginShown = true;
  let clientId = "";
  try {
    const res = await fetch("/auth/config");
    if (res.ok) clientId = (await res.json()).google_client_id || "";
  } catch (e) { /* handled below */ }
  if (!clientId) {
    document.getElementById("login-message").textContent =
      "Googleログインは未設定です。";
    return;
  }
  const init = () => {
    google.accounts.id.initialize({
      client_id: clientId,
      callback: async (response) => {
        const res = await fetch("/auth/google", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ credential: response.credential }),
        });
        if (res.ok) { loginShown = false; refreshState(); }
        else {
          document.getElementById("login-message").textContent =
            "このアカウントでは利用できません。登録済みの家族のアカウントでお試しください。";
        }
      },
    });
    google.accounts.id.renderButton(
      document.getElementById("google-signin"),
      { theme: "filled_blue", size: "large", text: "signin_with",
        shape: "pill", width: 300 });
  };
  if (window.google && google.accounts) init();
  else window.addEventListener("load", init);
}

/* ---------- genre colour (title based; EPG payload has no genre) ---------- */
function genreClass(title) {
  const t = title || "";
  if (/ニュース|報道|天気|気象/.test(t)) return "g-news";
  if (/野球|サッカー|相撲|スポーツ|オリンピック|ゴルフ|テニス|バスケ/.test(t)) return "g-sports";
  if (/映画|劇場版/.test(t)) return "g-movie";
  if (/アニメ/.test(t)) return "g-anime";
  if (/ドラマ|連続テレビ小説|時代劇/.test(t)) return "g-drama";
  if (/料理|きょうの健康|趣味|園芸|生活/.test(t)) return "g-life";
  if (/バラエティ|クイズ|お笑い|トーク/.test(t)) return "g-variety";
  return "";
}

/* ---------- EPG grid ---------- */
function epgDays(epg) {
  const days = new Map();
  epg.forEach((p) => {
    const d = new Date(p.start_at);
    if (isNaN(d)) return;
    const key = d.getFullYear() + "-" + d.getMonth() + "-" + d.getDate();
    if (!days.has(key)) {
      days.set(key, new Date(d.getFullYear(), d.getMonth(), d.getDate()));
    }
  });
  return Array.from(days.values()).sort((a, b) => a - b);
}
function ensureView(epg) {
  const now = new Date();
  if (!viewDay) {
    viewDay = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    viewStartHour = Math.max(0, now.getHours() - 1);
  }
  const days = epgDays(epg);
  if (days.length && !days.some((d) => d.getTime() === viewDay.getTime())) {
    // Keep today selectable even if EPG starts later.
    if (viewDay < days[0]) viewDay = days[0];
  }
}
function renderDayChips(epg) {
  const wrap = document.getElementById("day-chips");
  wrap.replaceChildren();
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const days = epgDays(epg);
  if (!days.some((d) => d.getTime() === today.getTime())) days.unshift(today);
  const dow = ["日", "月", "火", "水", "木", "金", "土"];
  days.slice(0, 8).forEach((d) => {
    const label = (d.getTime() === today.getTime() ? "今日 " : "") +
      (d.getMonth() + 1) + "/" + d.getDate() + "（" + dow[d.getDay()] + "）";
    const chip = el("button", label, "day-chip");
    chip.setAttribute("aria-pressed",
      String(viewDay && d.getTime() === viewDay.getTime()));
    chip.addEventListener("click", () => {
      viewDay = d;
      viewStartHour = d.getTime() === today.getTime()
        ? Math.max(0, new Date().getHours() - 1) : 6;
      render();
    });
    wrap.appendChild(chip);
  });
}
function renderEpg(s) {
  const epg = s.epg || [];
  ensureView(epg);
  renderDayChips(epg);
  const grid = document.getElementById("epg-grid");
  grid.replaceChildren();
  document.getElementById("epg-empty").hidden = epg.length > 0;
  if (!epg.length) return;

  const winStart = new Date(viewDay.getTime() + viewStartHour * 3600e3);
  const winEnd = new Date(winStart.getTime() + WINDOW_HOURS * 3600e3);
  const reservedTitles = new Set((s.reservations || [])
    .filter((r) => r.status !== "failed")
    .map((r) => r.channel + "|" + r.title + "|" + r.start_at));

  const channels = [];
  const byChannel = new Map();
  epg.forEach((p) => {
    if (!byChannel.has(p.channel)) {
      byChannel.set(p.channel, []);
      channels.push(p.channel);
    }
    byChannel.get(p.channel).push(p);
  });

  const headRow = el("div", null, "chan-head-row");
  headRow.appendChild(el("div", null, "gutter-head"));
  channels.forEach((ch) => headRow.appendChild(el("div", ch, "chan-head")));
  grid.appendChild(headRow);

  const body = el("div", null, "epg-body");
  const heightPx = WINDOW_HOURS * 60 * PX_PER_MIN;
  body.style.height = heightPx + "px";

  const gutter = el("div", null, "time-gutter");
  for (let h = 0; h <= WINDOW_HOURS; h++) {
    const t = new Date(winStart.getTime() + h * 3600e3);
    const label = el("div", fmtTime(t), "time-label");
    label.style.top = (h * 60 * PX_PER_MIN) + "px";
    gutter.appendChild(label);
  }
  body.appendChild(gutter);

  const now = new Date();
  channels.forEach((ch) => {
    const col = el("div", null, "chan-col");
    for (let h = 1; h < WINDOW_HOURS; h++) {
      const line = el("div", null, "hour-line");
      line.style.top = (h * 60 * PX_PER_MIN) + "px";
      col.appendChild(line);
    }
    byChannel.get(ch).forEach((p) => {
      const start = new Date(p.start_at), end = new Date(p.end_at);
      if (isNaN(start) || isNaN(end) || end <= winStart || start >= winEnd) return;
      const top = Math.max(0, (start - winStart) / 60000) * PX_PER_MIN;
      const bottom = Math.min(WINDOW_HOURS * 60, (end - winStart) / 60000) * PX_PER_MIN;
      const cell = el("button", null,
        "program " + genreClass(p.title) + (p.ended ? " ended" : ""));
      const isReserved = reservedTitles.has(
        p.channel + "|" + p.title + "|" + p.start_at);
      if (isReserved) cell.classList.add("reserved");
      cell.style.top = top + "px";
      cell.style.height = Math.max(26, bottom - top - 2) + "px";
      cell.appendChild(el("span", fmtTime(start), "p-time"));
      cell.appendChild(el("span", p.title, "p-title"));
      if (isReserved) cell.appendChild(el("span", "予約済み", "p-badge"));
      cell.disabled = !!p.ended;
      cell.setAttribute("aria-label",
        ch + " " + fmtTime(start) + " " + p.title);
      if (!p.ended) cell.addEventListener("click", () => openModal(p));
      col.appendChild(cell);
    });
    body.appendChild(col);
  });

  if (now >= winStart && now < winEnd) {
    const line = el("div", null, "now-line");
    line.style.top = ((now - winStart) / 60000) * PX_PER_MIN + "px";
    body.appendChild(line);
  }
  grid.appendChild(body);
}

/* ---------- lists ---------- */
function renderCards(listId, emptyId, items, build) {
  const list = document.getElementById(listId);
  list.replaceChildren();
  items.forEach((item) => list.appendChild(build(item)));
  document.getElementById(emptyId).hidden = items.length > 0;
}
function render() {
  const s = currentState;
  const relayEl = document.getElementById("relay-status");
  if (s.relay_connected) {
    relayEl.textContent = "自宅と接続中" +
      (s.ps3_power === "on" ? "（PS3起動中）" : "");
    relayEl.className = "chip chip-on";
    showBanner("");
  } else {
    relayEl.textContent = "自宅に接続できません";
    relayEl.className = "chip chip-off";
    showBanner("自宅の中継に届いていません。予約は受付のみで、" +
      "タイマーはまだセットされていません。");
  }
  const freshEl = document.getElementById("epg-freshness");
  freshEl.textContent = "番組表の更新: " +
    (s.epg_updated_at ? fmtDayTime(s.epg_updated_at) : "不明") +
    (s.epg_stale ? "（古い可能性）" : "");
  freshEl.className = "chip" + (s.epg_stale ? " chip-warn" : " chip-muted");

  const nextEl = document.getElementById("next-recording");
  const upcoming = (s.reservations || [])
    .filter((r) => r.status !== "failed" && new Date(r.start_at) > new Date())
    .sort((a, b) => new Date(a.start_at) - new Date(b.start_at))[0];
  if (upcoming) {
    nextEl.textContent = "次回録画: " + fmtDayTime(upcoming.start_at) +
      " " + upcoming.title;
    nextEl.hidden = false;
  } else nextEl.hidden = true;
  renderEpg(s);
  renderCards("reservations-list", "reservations-empty",
    s.reservations || [], (r) => {
      const card = el("div", null, "card");
      card.appendChild(el("span", r.title, "c-title"));
      card.appendChild(el("span",
        r.channel + "　" + fmtDayTime(r.start_at) + "〜" +
        fmtTime(new Date(r.end_at)) + "　" + r.mode, "c-meta"));
      card.appendChild(el("span",
        r.status_text + (r.error ? "：" + r.error : ""),
        "status status-" + r.status));
      return card;
    });
  renderCards("recordings-list", "recordings-empty",
    s.recordings || [], (rec) => {
      const card = el("div", null, "card");
      card.appendChild(el("span", rec.title, "c-title"));
      card.appendChild(el("span",
        rec.channel + "　" + fmtDayTime(rec.recorded_at) + "　" + rec.mode,
        "c-meta"));
      return card;
    });
}

function switchTab(name) {
  document.querySelectorAll(".tab-content").forEach((node) => {
    node.hidden = node.id !== "tab-" + name;
  });
  document.querySelectorAll(".tab-btn[data-tab]").forEach((btn) => {
    if (btn.dataset.tab === name) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
  });
}

/* ---------- reservation modal ---------- */
function setMode(mode) {
  selectedMode = mode;
  document.getElementById("mode-3x").setAttribute(
    "aria-pressed", String(mode === "3倍"));
  document.getElementById("mode-dr").setAttribute(
    "aria-pressed", String(mode === "DR"));
}
function openModal(program) {
  selectedProgram = program;
  setMode("3倍");
  const start = new Date(program.start_at), end = new Date(program.end_at);
  document.getElementById("modal-channel").textContent = program.channel;
  document.getElementById("modal-title").textContent = program.title;
  document.getElementById("modal-time").textContent =
    (start.getMonth() + 1) + "月" + start.getDate() + "日 " +
    fmtTime(start) + "〜" + fmtTime(end) +
    "（" + Math.round((end - start) / 60000) + "分）";
  document.getElementById("modal-error").hidden = true;
  document.getElementById("reserve-modal").hidden = false;
  document.getElementById("modal-confirm").disabled = false;
  document.getElementById("modal-confirm").focus();
}
function closeModal() {
  document.getElementById("reserve-modal").hidden = true;
  selectedProgram = null;
}
async function submitReservation() {
  if (!selectedProgram) return;
  const program = selectedProgram;
  const errorEl = document.getElementById("modal-error");
  const confirmEl = document.getElementById("modal-confirm");
  confirmEl.disabled = true;
  let res;
  try {
    res = await fetch("/api/reservations", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(
        { program_id: program.program_id, mode: selectedMode }),
    });
  } catch (e) {
    confirmEl.disabled = false;
    errorEl.textContent = "送信できませんでした。接続を確認してください。";
    errorEl.hidden = false;
    return;
  }
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    confirmEl.disabled = false;
    errorEl.textContent = payload.error || "予約できませんでした。";
    errorEl.hidden = false;
    return;
  }
  confirmEl.disabled = false;
  const reservation = Object.assign({
    id: "",
    title: program.title,
    channel: program.channel,
    start_at: program.start_at,
    end_at: program.end_at,
    mode: selectedMode,
    status: "accepted",
    status_text: "受付済み",
    error: null,
  }, payload.reservation || {});
  closeModal();
  if (currentState) {
    const others = (currentState.reservations || [])
      .filter((r) => !reservation.id || r.id !== reservation.id);
    currentState.reservations = [reservation].concat(others);
    render();
  }
  switchTab("reservations");
  showToast("「" + reservation.title + "」の予約を受け付けました（" +
    reservation.status_text + "）");
  await refreshState();
  refreshNow();
}

async function openSession() {
  try {
    await fetch("/api/session/open", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: "{}",
    });
  } catch (e) { /* state banner covers failures */ }
}

/* Fire TV remote: arrow-key focus movement (spatial, nearest in direction). */
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" || event.key === "Backspace") {
    if (!document.getElementById("reserve-modal").hidden) closeModal();
    return;
  }
  const dirs = { ArrowDown: [0, 1], ArrowUp: [0, -1],
                 ArrowRight: [1, 0], ArrowLeft: [-1, 0] };
  const dir = dirs[event.key];
  if (!dir) return;
  const focusables = Array.from(document.querySelectorAll(
    "button:not([disabled])"))
    .filter((n) => n.offsetParent !== null);
  if (!focusables.length) return;
  const cur = document.activeElement;
  if (!focusables.includes(cur)) { focusables[0].focus(); return; }
  const r = cur.getBoundingClientRect();
  const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  let best = null, bestScore = Infinity;
  focusables.forEach((n) => {
    if (n === cur) return;
    const b = n.getBoundingClientRect();
    const dx = (b.left + b.width / 2) - cx;
    const dy = (b.top + b.height / 2) - cy;
    const along = dx * dir[0] + dy * dir[1];
    if (along <= 4) return;
    const across = Math.abs(dx * dir[1] - dy * dir[0]);
    const score = along + across * 2.5;
    if (score < bestScore) { bestScore = score; best = n; }
  });
  if (best) {
    best.focus();
    best.scrollIntoView({ block: "nearest", inline: "nearest" });
    event.preventDefault();
  }
});

document.querySelectorAll(".tab-btn[data-tab]").forEach((button) => {
  button.addEventListener("click", () => switchTab(button.dataset.tab));
});
document.getElementById("modal-cancel").addEventListener("click", closeModal);
document.getElementById("modal-confirm").addEventListener(
  "click", submitReservation);
document.getElementById("mode-3x").addEventListener(
  "click", () => setMode("3倍"));
document.getElementById("mode-dr").addEventListener(
  "click", () => setMode("DR"));
document.getElementById("epg-prev").addEventListener("click", () => {
  viewStartHour = Math.max(0, viewStartHour - WINDOW_HOURS); render();
});
document.getElementById("epg-next").addEventListener("click", () => {
  viewStartHour = Math.min(24 - 1, viewStartHour + WINDOW_HOURS); render();
});
document.getElementById("epg-now").addEventListener("click", () => {
  const now = new Date();
  viewDay = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  viewStartHour = Math.max(0, now.getHours() - 1);
  render();
});

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
refreshState();
openSession();

// Automatic refresh: no manual button. While a reservation is moving
// (accepted / arming) poll fast so the transition to "タイマーを
// セット完了" is visible; otherwise poll slowly. The server throttles
// relay sync (15s idle / 1s pending) and serves cache, so polling never
// wakes the PS3 or torne by itself. Pause while hidden; refresh at
// once when the tab becomes visible, gains focus, or reconnects.
const POLL_PENDING_MS = 3000;
const POLL_IDLE_MS = 20000;
let pollTimer = null;
let pollBackoff = POLL_IDLE_MS;
function hasPendingReservation() {
  return !!(currentState && (currentState.reservations || []).some(
    (r) => r.status === "accepted" || r.status === "arming"));
}
function schedulePoll(delay) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(pollLoop, delay);
}
async function pollLoop() {
  if (document.hidden) { schedulePoll(POLL_IDLE_MS); return; }
  const ok = await refreshState();
  if (ok) {
    pollBackoff = POLL_IDLE_MS;
    schedulePoll(hasPendingReservation() ? POLL_PENDING_MS : POLL_IDLE_MS);
  } else {
    pollBackoff = Math.min(60000, pollBackoff * 2);
    schedulePoll(pollBackoff);
  }
}
function refreshNow() {
  if (!document.hidden) schedulePoll(0);
}
document.addEventListener("visibilitychange", refreshNow);
window.addEventListener("focus", refreshNow);
window.addEventListener("online", refreshNow);
schedulePoll(POLL_PENDING_MS);
