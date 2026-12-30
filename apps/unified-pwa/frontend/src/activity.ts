// Operation log + screen state (2026-12-30, user request).
// Stream operation events to the backend and keep a structured snapshot of
// what is on screen, so agents can always reference what the user is
// looking at. Best-effort: logging never blocks the UI.
import type { ApiState, DeviceInfo, ScreenState, TabKey } from "./types";
import { TAB_LABELS } from "./types";

const deviceId = (() => {
  try {
    let id = window.localStorage.getItem("unified-pwa-device-id");
    if (!id) {
      id = "dev-" + Math.random().toString(36).slice(2, 10);
      window.localStorage.setItem("unified-pwa-device-id", id);
    }
    return id;
  } catch {
    return "dev-unknown";
  }
})();

export function deviceInfo(): DeviceInfo {
  const ua = navigator.userAgent || "";
  const kind = /Android/i.test(ua)
    ? Math.min(window.innerWidth, window.innerHeight) >= 600
      ? "Androidタブレット"
      : "Androidスマホ"
    : /iPhone|iPad/i.test(ua)
      ? "iOS"
      : "PC/ChromeOS";
  return {
    id: deviceId,
    label: kind,
    viewport: { w: window.innerWidth, h: window.innerHeight },
  };
}

interface ActivityEvent {
  type: string;
  at: string;
  tab: TabKey;
  device: DeviceInfo;
  detail: Record<string, unknown>;
}

let currentTab: TabKey = "morning";
const buffer: ActivityEvent[] = [];
let timer: number | null = null;

export function setActivityTab(tab: TabKey): void {
  currentTab = tab;
}

export function logEvent(type: string, detail: Record<string, unknown> = {}): void {
  buffer.push({
    type,
    at: new Date().toISOString(),
    tab: currentTab,
    device: deviceInfo(),
    detail,
  });
  if (buffer.length >= 20) flushActivity();
  else if (timer === null) {
    timer = window.setTimeout(() => flushActivity(), 5000);
  }
}

export function flushActivity(useBeacon = false): void {
  if (timer !== null) {
    window.clearTimeout(timer);
    timer = null;
  }
  if (!buffer.length) return;
  const events = buffer.splice(0, buffer.length);
  const body = JSON.stringify({ events });
  if (useBeacon && navigator.sendBeacon) {
    navigator.sendBeacon("/api/activity", new Blob([body], { type: "application/json" }));
    return;
  }
  fetch("/api/activity", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    keepalive: true,
  }).catch(() => {});
}

// Items rendered with data-screen-title are candidates for "what the user
// is looking at"; expanded accordions carry data-open-detail="true".
export function buildScreenState(
  tab: TabKey,
  data: ApiState | null,
  chatOpen: boolean,
): ScreenState {
  const panel = document.getElementById("panel-" + tab);
  const visibleItems: { title: string; status: string }[] = [];
  if (panel) {
    panel.querySelectorAll("[data-screen-title]").forEach((node) => {
      if (visibleItems.length >= 30) return;
      const rect = node.getBoundingClientRect();
      if (rect.bottom < 0 || rect.top > window.innerHeight) return;
      const title = (node.getAttribute("data-screen-title") || "").trim();
      if (title) {
        visibleItems.push({
          title: title.slice(0, 200),
          status: node.getAttribute("data-screen-status") || "",
        });
      }
    });
  }
  const openDetails: string[] = [];
  if (panel) {
    panel.querySelectorAll('[data-open-detail="true"]').forEach((node) => {
      const title = (node.getAttribute("data-screen-title") || "").trim();
      if (title && openDetails.length < 10) openDetails.push(title.slice(0, 200));
    });
  }
  const counts: Record<string, number> = {};
  if (data) {
    counts["要対応未対応"] = data.waiting.filter((i) => !i.checked).length;
    counts["承諾待ち"] = data.overnight.approval.length;
    counts["本棚"] = data.manga.filter((i) => !i.checked).length;
    counts["状態"] = data.ops.length;
  }
  return {
    at: new Date().toISOString(),
    tab,
    tab_label: TAB_LABELS[tab],
    device: deviceInfo(),
    visible_items: visibleItems,
    open_details: openDetails,
    counts,
    chat_open: chatOpen,
    scroll_y: Math.round(window.scrollY),
  };
}

export function pushScreenState(state: ScreenState): void {
  fetch("/api/screen-state", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ screen_state: state }),
    keepalive: true,
  }).catch(() => {});
}
