"use strict";
// All dynamic text is inserted with textContent (EPG is external input).
let currentState = null;
let selectedProgram = null;

function csrfToken() {
  const match = document.cookie.match(/(?:^|;\s*)csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

function firetvToken() {
  // Injected by the Fire TV wrapper via a JS interface; absent on phones.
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

function formatTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d)) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return (d.getMonth() + 1) + "/" + d.getDate() + " " +
    pad(d.getHours()) + ":" + pad(d.getMinutes());
}

function showBanner(message) {
  const banner = document.getElementById("banner");
  if (message) {
    banner.textContent = message;
    banner.hidden = false;
  } else {
    banner.hidden = true;
  }
}

async function refreshState() {
  let res;
  try {
    res = await fetch("/api/state", { headers: authHeaders() });
  } catch (e) {
    showBanner("サーバーに接続できません。表示は前回の内容です。");
    return false;
  }
  if (res.status === 401) {
    showBanner("ログインが必要です。");
    showLogin();
    return false;
  }
  if (!res.ok) {
    showBanner("状態を取得できませんでした（" + res.status + "）。");
    return false;
  }
  document.getElementById("login").hidden = true;
  currentState = await res.json();
  render();
  return true;
}

let loginShown = false;
async function showLogin() {
  const section = document.getElementById("login");
  section.hidden = false;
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
        if (res.ok) {
          loginShown = false;
          refreshState();
        } else {
          document.getElementById("login-message").textContent =
            "このアカウントでは利用できません。";
        }
      },
    });
    google.accounts.id.renderButton(
      document.getElementById("google-signin"),
      { theme: "outline", size: "large", text: "signin_with" });
  };
  if (window.google && google.accounts) {
    init();
  } else {
    window.addEventListener("load", init);
  }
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
    relayEl.textContent = "自宅に接続できません（受付のみ・タイマー未セット）";
    relayEl.className = "chip chip-off";
    showBanner("自宅の中継に届いていません。予約は受付のみで、" +
      "タイマーはまだセットされていません。");
  }
  const freshEl = document.getElementById("epg-freshness");
  freshEl.textContent = "番組表の最終更新: " +
    (s.epg_updated_at ? formatTime(s.epg_updated_at) : "不明") +
    (s.epg_stale ? "（古い可能性があります）" : "");
  freshEl.className = "chip" + (s.epg_stale ? " chip-warn" : "");

  const epgBody = document.getElementById("epg-body");
  epgBody.replaceChildren();
  (s.epg || []).forEach((program) => {
    const row = el("tr", null, "focusable");
    row.tabIndex = 0;
    row.appendChild(el("td", program.channel));
    row.appendChild(el("td", formatTime(program.start_at) + "〜" +
      formatTime(program.end_at)));
    row.appendChild(el("td", program.title));
    const action = el("td");
    const button = el("button", program.ended ? "終了済み" : "予約する", "focusable");
    button.disabled = !!program.ended;
    if (!program.ended) {
      button.addEventListener("click", () => openModal(program));
    }
    action.appendChild(button);
    row.appendChild(action);
    epgBody.appendChild(row);
  });
  document.getElementById("epg-empty").hidden = (s.epg || []).length > 0;

  const resBody = document.getElementById("reservations-body");
  resBody.replaceChildren();
  (s.reservations || []).forEach((r) => {
    const row = el("tr", null, "focusable");
    row.tabIndex = 0;
    row.appendChild(el("td", (r.channel ? r.channel + " " : "") + r.title));
    row.appendChild(el("td", formatTime(r.start_at)));
    row.appendChild(el("td", r.mode));
    const status = el("td", r.status_text +
      (r.error ? "：" + r.error : ""), "status-" + r.status);
    row.appendChild(status);
    resBody.appendChild(row);
  });
  document.getElementById("reservations-empty").hidden =
    (s.reservations || []).length > 0;

  const recBody = document.getElementById("recordings-body");
  recBody.replaceChildren();
  (s.recordings || []).forEach((rec) => {
    const row = el("tr", null, "focusable");
    row.tabIndex = 0;
    row.appendChild(el("td", rec.title));
    row.appendChild(el("td", rec.channel));
    row.appendChild(el("td", formatTime(rec.recorded_at)));
    row.appendChild(el("td", rec.mode));
    recBody.appendChild(row);
  });
  document.getElementById("recordings-empty").hidden =
    (s.recordings || []).length > 0;
}

function switchTab(name) {
  document.querySelectorAll(".tab-content").forEach((node) => {
    node.hidden = node.id !== "tab-" + name;
  });
}

function openModal(program) {
  selectedProgram = program;
  document.getElementById("modal-title").textContent =
    program.channel + " " + formatTime(program.start_at) + " " + program.title;
  document.getElementById("modal-error").hidden = true;
  document.getElementById("reserve-modal").hidden = false;
  document.getElementById("modal-confirm").focus();
}

function closeModal() {
  document.getElementById("reserve-modal").hidden = true;
  selectedProgram = null;
}

async function submitReservation() {
  if (!selectedProgram) return;
  const mode = document.getElementById("modal-mode").value;
  const errorEl = document.getElementById("modal-error");
  let res;
  try {
    res = await fetch("/api/reservations", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      // Identifier + mode only; the relay resolves everything else.
      body: JSON.stringify({ program_id: selectedProgram.program_id, mode: mode }),
    });
  } catch (e) {
    errorEl.textContent = "送信できませんでした。接続を確認してください。";
    errorEl.hidden = false;
    return;
  }
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    errorEl.textContent = payload.error || "予約できませんでした。";
    errorEl.hidden = false;
    return;
  }
  closeModal();
  switchTab("reservations");
  refreshState();
}

async function openSession() {
  // App open starts PS3 wake in the background (authenticated, no power API).
  try {
    await fetch("/api/session/open", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: "{}",
    });
  } catch (e) { /* state banner covers failures */ }
}

// Fire TV remote: arrow-key focus movement.
document.addEventListener("keydown", (event) => {
  const focusables = Array.from(
    document.querySelectorAll("button, select, [tabindex='0']"))
    .filter((node) => node.offsetParent !== null && !node.disabled);
  if (!focusables.length) return;
  const index = focusables.indexOf(document.activeElement);
  if (event.key === "ArrowDown" || event.key === "ArrowRight") {
    focusables[(index + 1) % focusables.length].focus();
    event.preventDefault();
  } else if (event.key === "ArrowUp" || event.key === "ArrowLeft") {
    focusables[(index - 1 + focusables.length) % focusables.length].focus();
    event.preventDefault();
  } else if (event.key === "Escape" || event.key === "Backspace") {
    closeModal();
  }
});

document.querySelectorAll(".tab-btn").forEach((button) => {
  button.addEventListener("click", () => switchTab(button.dataset.tab));
});
document.getElementById("refresh-btn").addEventListener("click", refreshState);
document.getElementById("modal-cancel").addEventListener("click", closeModal);
document.getElementById("modal-confirm").addEventListener("click", submitReservation);

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

// Initial load: program guide is shown immediately, wake runs in background.
refreshState();
openSession();

// Poll with backoff on failure.
let pollDelay = 5000;
async function pollLoop() {
  const ok = await refreshState();
  pollDelay = ok ? 5000 : Math.min(60000, pollDelay * 2);
  setTimeout(pollLoop, pollDelay);
}
setTimeout(pollLoop, pollDelay);
