// Shapes returned by the existing backend API (server.py). The API is
// unchanged by the frontend migration (Issue #289).

export type TabKey = "morning" | "manga" | "waiting" | "ops" | "apps";

export const TAB_LABELS: Record<TabKey, string> = {
  morning: "今日",
  manga: "本棚",
  waiting: "要対応",
  ops: "状態",
  apps: "アプリ",
};

export interface StatusItem {
  id: string;
  title: string;
  kind?: string;
  status: string;
  status_label?: string;
  next_action?: string;
  due?: string;
  completed_at?: string;
  updated_at?: string | null;
  age_days?: number | null;
  stale?: boolean;
}

export interface WaitingItem {
  number: number;
  title: string;
  thread?: string;
  due?: string | null;
  checked: boolean;
}

export interface MangaItem {
  id: string;
  title: string;
  series?: string;
  episode?: string;
  subtitle?: string;
  app?: string;
  url?: string;
  thumb?: string;
  note?: string;
  status_label?: string;
  added_at?: string;
  checked: boolean;
  read_at?: string | null;
  read_source?: string | null;
  // 新しい未読チェックで初めて見つかった話（48時間以内）。
  is_new?: boolean;
  new_since?: string | null;
}

export interface MangaReadFavorite {
  series: string;
  site?: string;
  url?: string;
  thumb?: string;
  position_episode: string | null;
  position_url?: string | null;
  position_source: "home" | "declared" | "scan" | null;
  position_updated_at: string | null;
  identified: boolean;
  read_count: number;
  // 次の話の状態（サーバーが話ページで判定）。free は「いま読める」に出る。
  next_episode?: string | null;
  next_kind?: "free" | "ticket" | "point" | "unknown" | null;
  next_point?: number | null;
  free_update_text?: string;
}

export interface MangaReadSummary {
  updated_at: string | null;
  favorites: MangaReadFavorite[];
  unknown: string[];
}

export interface SourceFreshness {
  updated_at: string | null;
  age_minutes: number | null;
}

export interface ApiState {
  app_version: string;
  generated_at: string;
  waiting: WaitingItem[];
  overnight: {
    done: StatusItem[];
    failed: StatusItem[];
    approval: StatusItem[];
  };
  ops: StatusItem[];
  manga: MangaItem[];
  manga_read?: MangaReadSummary;
  counts: { waiting: number; approval: number };
  sources?: Record<string, SourceFreshness>;
  live_edit: { dirty: boolean; files: string[] };
  health?: {
    checked_at: string | null;
    ok: boolean;
    anomalies: Record<string, string>;
  };
  warnings: string[];
}

export type ChatRole = "user" | "assistant" | "muse" | "system" | "error";

export interface ChatMessage {
  role: ChatRole;
  text: string;
  at?: string;
  // Deep link to the owning Muse thread when the reply carries one.
  continue_url?: string;
}

export interface MusePending {
  count: number;
  oldest_created_at: string | null;
}

export interface ScreenState {
  at: string;
  tab: TabKey;
  tab_label: string;
  device: DeviceInfo;
  visible_items: { title: string; status: string }[];
  open_details: string[];
  counts: Record<string, number>;
  chat_open: boolean;
  scroll_y: number;
}

export interface DeviceInfo {
  id: string;
  label: string;
  viewport: { w: number; h: number };
}

export const STATUS_LABELS: Record<string, string> = {
  done: "完了",
  stuck: "失敗・停滞",
  decision_needed: "承諾待ち",
  in_progress: "進行中",
  waiting: "待ち",
};

// Ledger/status titles are often a whole paragraph (headline + detail
// glued with ： or 。). Show the headline first and the rest as smaller
// detail text; nobody reads a wall of text in a list (2026-12-31).
export function splitTitle(title: string): { head: string; detail: string } {
  const text = (title || "").trim();
  const match = text.match(/^(.{4,60}?)[：。](.+)$/s);
  if (!match) return { head: text, detail: "" };
  return { head: match[1].trim(), detail: match[2].trim() };
}

export function statusLabel(item: StatusItem): string {
  return item.status_label || STATUS_LABELS[item.status] || item.status || "不明";
}

// Per-item freshness: generation time being fresh does not make an item
// fresh. Every status item shows its own date and age so weeks-old items
// never read as current state (2026-12-31 feedback).
export function itemAgeLabel(item: StatusItem): string | null {
  if (!item.updated_at) return null;
  const d = new Date(item.updated_at);
  if (Number.isNaN(d.getTime())) return null;
  const date = `${d.getMonth() + 1}/${d.getDate()}`;
  const age = item.age_days;
  if (age == null) return `${date}更新`;
  if (age === 0) return `${date}更新（今日）`;
  if (age === 1) return `${date}更新（昨日）`;
  return `${date}更新（${age}日前）`;
}
