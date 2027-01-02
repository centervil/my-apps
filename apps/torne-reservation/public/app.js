"use strict";
// All dynamic text is inserted with textContent (EPG is external input).
let currentState = null;
let selectedProgram = null;
let selectedMode = "3倍";
const PX_PER_MIN = 1.7;
// Continuous timeline: the whole EPG range is one tall grid and the
// user scrolls through hours and days without switching windows.
// Only programs near the viewport are rendered (virtualised).
const RENDER_BUFFER_MIN = 12 * 60;
let epgRange = null;      // {start: Date, end: Date} of the timeline
let epgInitialised = false;
let renderedWindow = null; // {fromMin, toMin} currently in the DOM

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
    showBanner("いまは使えません。\n表示は前回の内容です。");
    return false;
  }
  if (res.status === 401) { showLogin(); return false; }
  if (!res.ok) {
    showBanner("最新の内容を読み込めませんでした。");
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
      "ログインの準備ができていません。";
    return;
  }
  const fail = () => {
    // Visible failure, and allow the next poll to retry from scratch.
    loginShown = false;
    document.getElementById("login-message").textContent =
      "ログインボタンを読み込めませんでした。\n通信環境を確認して、画面を再読み込みしてください。";
  };
  const init = () => {
    try {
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
              "このアカウントでは利用できません。\n登録済みの家族のアカウントでお試しください。";
          }
        },
      });
      const container = document.getElementById("google-signin");
      container.textContent = "";
      const width = Math.max(200, Math.min(300, container.clientWidth || 300));
      google.accounts.id.renderButton(container,
        { theme: "filled_blue", size: "large", text: "signin_with",
          shape: "pill", width });
    } catch (e) { fail(); return; }
    // If nothing recognisable as a button appeared, say so instead of
    // leaving a blank or broken area.
    setTimeout(() => {
      const container = document.getElementById("google-signin");
      if (!container.firstElementChild ||
          container.scrollHeight > 88) fail();
    }, 3000);
  };
  // The GIS script is async; poll briefly instead of relying on the load
  // event, which may already have fired (or never fires if it is blocked).
  let waited = 0;
  const waitForGoogle = () => {
    if (window.google && google.accounts) { init(); return; }
    waited += 100;
    if (waited >= 10000) { fail(); return; }
    setTimeout(waitForGoogle, 100);
  };
  waitForGoogle();
}

/* ---------- genre colour / label ---------- */
// ARIB genre major codes from the EPG (Content.GenreMajor0). The title
// guess remains as a fallback for entries without a genre code.
const GENRE_BY_CODE = {
  0: ["g-news", "ニュース"], 1: ["g-sports", "スポーツ"],
  2: ["g-life", "情報"], 3: ["g-drama", "ドラマ"],
  4: ["g-variety", "音楽"], 5: ["g-variety", "バラエティ"],
  6: ["g-movie", "映画"], 7: ["g-anime", "アニメ"],
  8: ["g-life", "ドキュメンタリー"], 9: ["g-drama", "舞台"],
  10: ["g-life", "趣味・教育"], 11: ["g-life", "福祉"],
};
function genreInfo(item) {
  const byCode = GENRE_BY_CODE[item && item.genre];
  if (byCode) return { className: byCode[0], label: byCode[1] };
  const className = genreClass(item && item.title);
  const label = { "g-news": "ニュース", "g-sports": "スポーツ",
    "g-movie": "映画", "g-anime": "アニメ", "g-drama": "ドラマ",
    "g-life": "暮らし", "g-variety": "バラエティ" }[className] || "番組";
  return { className, label };
}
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
function timelineRange(epg) {
  let min = Infinity, max = -Infinity;
  epg.forEach((p) => {
    const a = new Date(p.start_at).getTime();
    const b = new Date(p.end_at).getTime();
    if (!isNaN(a)) min = Math.min(min, a);
    if (!isNaN(b)) max = Math.max(max, b);
  });
  if (!isFinite(min)) return null;
  const start = new Date(min); start.setMinutes(0, 0, 0);
  const end = new Date(max); end.setMinutes(0, 0, 0);
  end.setHours(end.getHours() + 1);
  return { start, end };
}
function minutesFromStart(date) {
  return (date - epgRange.start) / 60000;
}
function scrollToTime(date, align) {
  const scroller = document.getElementById("epg-scroll");
  if (!epgRange || !scroller) return;
  const y = minutesFromStart(date) * PX_PER_MIN;
  scroller.scrollTop = align === "center"
    ? Math.max(0, y - scroller.clientHeight / 3)
    : Math.max(0, y);
  renderEpgWindow(true);
  updateDayChips();
}
function visibleDay() {
  const scroller = document.getElementById("epg-scroll");
  if (!epgRange || !scroller) return null;
  // The day at the top third of the viewport is the day being viewed.
  const mins = (scroller.scrollTop + scroller.clientHeight / 3) / PX_PER_MIN;
  const d = new Date(epgRange.start.getTime() + mins * 60000);
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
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
    chip.dataset.day = String(d.getTime());
    chip.setAttribute("aria-pressed", "false");
    chip.addEventListener("click", () => {
      const target = d.getTime() === today.getTime()
        ? new Date(Date.now() - 3600e3)
        : new Date(d.getTime() + 6 * 3600e3);
      scrollToTime(target, "top");
    });
    wrap.appendChild(chip);
  });
  updateDayChips();
}
function updateDayChips() {
  const day = visibleDay();
  const wrap = document.getElementById("day-chips");
  let active = null;
  document.querySelectorAll("#day-chips .day-chip").forEach((chip) => {
    const on = !!(day && Number(chip.dataset.day) === day.getTime());
    chip.setAttribute("aria-pressed", String(on));
    if (on) active = chip;
  });
  // The chips are one sliding row: keep the viewed day's chip in sight
  // (minimal shift only, so manual sliding is never fought).
  if (active && wrap) {
    const left = active.offsetLeft;
    const right = left + active.offsetWidth;
    if (left < wrap.scrollLeft) {
      wrap.scrollLeft = Math.max(0, left - 8);
    } else if (right > wrap.scrollLeft + wrap.clientWidth) {
      wrap.scrollLeft = right - wrap.clientWidth + 8;
    }
  }
}
let epgChannels = [];
let epgByChannel = new Map();
let epgReserved = new Set();
function renderEpg(s) {
  const epg = s.epg || [];
  const grid = document.getElementById("epg-grid");
  const scroller = document.getElementById("epg-scroll");
  document.getElementById("epg-empty").hidden = epg.length > 0;
  if (!epg.length) { grid.replaceChildren(); epgRange = null; return; }

  const keepScroll = epgInitialised ? scroller.scrollTop : null;
  const focusedId = document.activeElement &&
    document.activeElement.dataset
    ? document.activeElement.dataset.programId : null;
  epgRange = timelineRange(epg);
  renderDayChips(epg);
  epgReserved = new Set((s.reservations || [])
    .filter((r) => r.status !== "failed")
    .map((r) => r.channel + "|" + r.title + "|" + r.start_at));
  epgChannels = [];
  epgByChannel = new Map();
  const channelSort = new Map();
  epg.forEach((p) => {
    if (!epgByChannel.has(p.channel)) {
      epgByChannel.set(p.channel, []);
      epgChannels.push(p.channel);
      channelSort.set(p.channel,
        typeof p.channel_sort === "number" ? p.channel_sort : 9000);
    }
    epgByChannel.get(p.channel).push(p);
  });
  // Remote-control order: NHK総合 first, sub-channels next to main.
  epgChannels.sort((a, b) => channelSort.get(a) - channelSort.get(b));

  grid.replaceChildren();
  const headRow = el("div", null, "chan-head-row");
  headRow.appendChild(el("div", null, "gutter-head"));
  epgChannels.forEach((ch) =>
    headRow.appendChild(el("div", ch, "chan-head")));
  grid.appendChild(headRow);
  const body = el("div", null, "epg-body");
  body.id = "epg-body";
  body.style.height =
    (minutesFromStart(epgRange.end) * PX_PER_MIN) + "px";
  grid.appendChild(body);
  renderedWindow = null;

  if (!epgInitialised) {
    epgInitialised = true;
    scrollToTime(new Date(Date.now() - 3600e3), "top");
  } else {
    scroller.scrollTop = keepScroll;
    renderEpgWindow(true);
    updateDayChips();
    if (focusedId) {
      const cell = grid.querySelector(
        '[data-program-id="' + CSS.escape(focusedId) + '"]');
      if (cell && document.activeElement !== cell) cell.focus();
    }
  }
}
function renderEpgWindow(force) {
  const body = document.getElementById("epg-body");
  const scroller = document.getElementById("epg-scroll");
  if (!body || !epgRange) return;
  const totalMin = minutesFromStart(epgRange.end);
  const viewFrom = scroller.scrollTop / PX_PER_MIN;
  const viewTo = (scroller.scrollTop + scroller.clientHeight) / PX_PER_MIN;
  const fromMin = Math.max(0, viewFrom - RENDER_BUFFER_MIN);
  const toMin = Math.min(totalMin, viewTo + RENDER_BUFFER_MIN);
  if (!force && renderedWindow &&
      fromMin >= renderedWindow.fromMin &&
      toMin <= renderedWindow.toMin) return;
  renderedWindow = { fromMin, toMin };
  const winStart = new Date(epgRange.start.getTime() + fromMin * 60000);
  const winEnd = new Date(epgRange.start.getTime() + toMin * 60000);
  const focusedId = document.activeElement &&
    document.activeElement.dataset
    ? document.activeElement.dataset.programId : null;
  body.replaceChildren();

  const gutter = el("div", null, "time-gutter");
  const firstHour = Math.ceil(fromMin / 60);
  for (let h = firstHour; h * 60 <= toMin; h++) {
    const t = new Date(epgRange.start.getTime() + h * 3600e3);
    const label = el("div",
      t.getHours() === 0
        ? (t.getMonth() + 1) + "/" + t.getDate()
        : fmtTime(t),
      "time-label" + (t.getHours() === 0 ? " day-label" : ""));
    label.style.top = (h * 60 * PX_PER_MIN) + "px";
    gutter.appendChild(label);
  }
  body.appendChild(gutter);

  const now = new Date();
  epgChannels.forEach((ch) => {
    const col = el("div", null, "chan-col");
    for (let h = firstHour; h * 60 <= toMin; h++) {
      const t = new Date(epgRange.start.getTime() + h * 3600e3);
      const line = el("div", null,
        "hour-line" + (t.getHours() === 0 ? " day-line" : ""));
      line.style.top = (h * 60 * PX_PER_MIN) + "px";
      col.appendChild(line);
    }
    epgByChannel.get(ch).forEach((p) => {
      const start = new Date(p.start_at), end = new Date(p.end_at);
      if (isNaN(start) || isNaN(end) || end <= winStart || start >= winEnd) return;
      const top = minutesFromStart(start) * PX_PER_MIN;
      const bottom = minutesFromStart(end) * PX_PER_MIN;
      const cell = el("button", null,
        "program " + genreInfo(p).className + (p.ended ? " ended" : ""));
      const isReserved = epgReserved.has(
        p.channel + "|" + p.title + "|" + p.start_at);
      if (isReserved) cell.classList.add("reserved");
      cell.dataset.programId = String(p.program_id);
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
    line.style.top = (minutesFromStart(now) * PX_PER_MIN) + "px";
    body.appendChild(line);
  }
  if (focusedId) {
    const cell = body.querySelector(
      '[data-program-id="' + CSS.escape(focusedId) + '"]');
    if (cell && document.activeElement !== cell &&
        document.activeElement === document.body) cell.focus();
  }
}
let scrollRaf = null;
function onEpgScroll() {
  if (scrollRaf) return;
  scrollRaf = requestAnimationFrame(() => {
    scrollRaf = null;
    renderEpgWindow(false);
    updateDayChips();
  });
}

/* ---------- lists ---------- */
function metaLine(label, value) {
  const line = el("span", null, "c-meta");
  line.appendChild(el("span", label + ": ", "c-meta-label"));
  line.appendChild(el("span", value));
  return line;
}
function renderCards(listId, emptyId, items, build) {
  const list = document.getElementById(listId);
  list.replaceChildren();
  items.forEach((item) => list.appendChild(build(item)));
  document.getElementById(emptyId).hidden = items.length > 0;
}
function modeLabel(mode) {
  return mode === "DR" ? "高画質（DR）" : "通常（3倍）";
}
// Generated placeholder thumbnail: genre colour + channel + remote
// number. Real per-recording images do not exist as files on the unit
// (only a proprietary cache blob, unverified), and fetching official
// program images from outside was rejected for copyright / stability.
function thumbEl(item) {
  const genre = genreInfo(item);
  const thumb = el("div", null, "thumb " + genre.className);
  thumb.setAttribute("aria-hidden", "true");
  const sort = typeof item.channel_sort === "number" ? item.channel_sort : 0;
  const remote = sort >= 100 && sort < 9000 ? Math.floor(sort / 100) : null;
  if (remote) thumb.appendChild(el("span", String(remote), "thumb-remote"));
  thumb.appendChild(el("span", genre.label, "thumb-genre"));
  thumb.appendChild(el("span",
    (item.channel || "").replace(/\u3000/g, " "), "thumb-channel"));
  return thumb;
}
function cardEl(item, lines) {
  const card = el("div", null, "card");
  card.appendChild(thumbEl(item));
  const body = el("div", null, "card-body");
  body.appendChild(el("span", item.title, "c-title"));
  lines.forEach((line) => body.appendChild(line));
  card.appendChild(body);
  return card;
}
function render() {
  const s = currentState;
  const statusEl = document.getElementById("relay-status");
  // One plain status for the family: ready / preparing / unavailable.
  // Internal machinery state is not shown.
  if (!s.relay_connected) {
    statusEl.textContent = "いまは使えません";
    statusEl.className = "chip chip-off";
    showBanner("いま、自宅のトルネに届いていません。\n" +
      "予約は受け付けますが、録画の準備はまだできていません。");
  } else if (s.ps3_power === "starting" || s.ps3_power === "turning_off") {
    statusEl.textContent = "準備しています…";
    statusEl.className = "chip chip-warn";
    showBanner("");
  } else {
    statusEl.textContent = "準備できています";
    statusEl.className = "chip chip-on";
    showBanner("");
  }
  const freshEl = document.getElementById("epg-freshness");
  freshEl.textContent = "番組表: " +
    (s.epg_updated_at ? fmtDayTime(s.epg_updated_at) + " 時点" : "読み込み中") +
    (s.epg_stale ? "（少し古いかもしれません）" : "");
  freshEl.className = "chip" + (s.epg_stale ? " chip-warn" : " chip-muted");

  const nextEl = document.getElementById("next-recording");
  const upcoming = (s.reservations || [])
    .filter((r) => r.status !== "failed" && new Date(r.start_at) > new Date())
    .sort((a, b) => new Date(a.start_at) - new Date(b.start_at))[0];
  if (upcoming) {
    nextEl.replaceChildren(
      el("span", "次回の録画: " + fmtDayTime(upcoming.start_at), "chip-line"),
      el("span", upcoming.title, "chip-line"));
    nextEl.hidden = false;
  } else nextEl.hidden = true;
  renderEpg(s);
  renderCards("reservations-list", "reservations-empty",
    s.reservations || [], (r) => {
      const lines = [
        metaLine("チャンネル", r.channel),
        metaLine("日時",
          fmtDayTime(r.start_at) + "〜" + fmtTime(new Date(r.end_at))),
        metaLine("画質", modeLabel(r.mode)),
        el("span", r.status_text, "status status-" + r.status),
      ];
      if (r.error) lines.push(metaLine("理由", r.error));
      return cardEl(r, lines);
    });
  renderCards("recordings-list", "recordings-empty",
    s.recordings || [], (rec) => cardEl(rec, [
      metaLine("チャンネル", rec.channel),
      metaLine("録画した日時", fmtDayTime(rec.recorded_at)),
      metaLine("画質", modeLabel(rec.mode)),
    ]));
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
    errorEl.textContent = "予約を送れませんでした。\nもう一度お試しください。";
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
    channel_sort: program.channel_sort,
    genre: program.genre,
    status: "accepted",
    status_text: "予約を受け付けました",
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
  showToast("「" + reservation.title + "」の予約を受け付けました\n" +
    "状態: " + reservation.status_text);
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
    return;
  }
  // No rendered candidate in that direction: if focus is in the EPG,
  // scroll the timeline (crossing into the next/previous day as
  // needed), render the new window, and focus the nearest program.
  if (dir[1] !== 0 && cur.classList.contains("program")) {
    const scroller = document.getElementById("epg-scroll");
    const before = scroller.scrollTop;
    scroller.scrollTop += dir[1] * scroller.clientHeight * 0.8;
    if (scroller.scrollTop !== before) {
      renderEpgWindow(true);
      updateDayChips();
      const cells = Array.from(
        document.querySelectorAll("#epg-body .program:not([disabled])"));
      const r2 = cur.getBoundingClientRect();
      const cx2 = r2.left + r2.width / 2;
      let pick = null, pickScore = Infinity;
      cells.forEach((n) => {
        const b = n.getBoundingClientRect();
        const dy = (b.top + b.height / 2) - (r2.top + r2.height / 2);
        if (dy * dir[1] <= 4) return;
        const score = Math.abs(dy) +
          Math.abs((b.left + b.width / 2) - cx2) * 2.5;
        if (score < pickScore) { pickScore = score; pick = n; }
      });
      if (pick) { pick.focus(); event.preventDefault(); }
    }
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
document.getElementById("epg-now").addEventListener("click", () => {
  scrollToTime(new Date(Date.now() - 3600e3), "top");
});
document.getElementById("epg-scroll").addEventListener(
  "scroll", onEpgScroll, { passive: true });

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
refreshState();
openSession();

// Automatic refresh: no manual button. While a reservation is moving
// (accepted / arming) poll fast so the transition to
// "予約できました" is visible; otherwise poll slowly. The server throttles
// relay sync (15s idle / 1s pending) and serves cache, so polling never
// wakes the home unit by itself. Pause while hidden; refresh at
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
