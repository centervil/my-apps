import type { TabKey } from "./types";

// ランチャー（アプリタブ）の登録。アプリ追加＝1エントリ追加。
// 設計書: apps/unified-pwa/docs/launcher-design.md
export type AppCategory = "web" | "device" | "status" | "internal";

export interface AppEntry {
  id: string;
  name: string;
  description: string;
  category: AppCategory;
  // 起動経路。tab=内蔵画面切替、web=アプリ内ブラウザ、device=端末受け口、status=状態のみ
  launch: "tab" | "web" | "device" | "status";
  tab?: TabKey;
  url?: string;
  // 止まっている理由。あれば押せない表示になる。
  stoppedReason?: string;
}

export const CATEGORY_LABELS: Record<AppCategory, string> = {
  web: "Webで開く",
  device: "この端末で起動",
  status: "状態を見る",
  internal: "このアプリの中",
};

// 節の並び。探しに来る目的（Web・端末起動）を上、内蔵画面への近道を最下段。
export const CATEGORY_ORDER: AppCategory[] = ["web", "device", "status", "internal"];

export const APP_ENTRIES: AppEntry[] = [
  {
    id: "torne",
    name: "トルネ録画予約",
    description: "番組表から録画予約する",
    category: "web",
    launch: "web",
    // 公開経路（Tailscale Funnel）が有効になったらURLを入れる。
    stoppedReason: "まだ公開されていません",
  },
  {
    id: "dex-launcher",
    name: "DeX接続",
    description: "スマホの画面をこの端末に表示する",
    category: "device",
    launch: "device",
  },
  {
    id: "voice-entry",
    name: "音声の入り口",
    description: "ウォッチとイヤホンからの投げ込み",
    category: "status",
    launch: "status",
  },
  { id: "tab-morning", name: "今日", description: "夜中進捗と今日の判断", category: "internal", launch: "tab", tab: "morning" },
  { id: "tab-manga", name: "本棚", description: "マンガの既読管理", category: "internal", launch: "tab", tab: "manga" },
  { id: "tab-waiting", name: "要対応", description: "対応待ちのチェックリスト", category: "internal", launch: "tab", tab: "waiting" },
  { id: "tab-ops", name: "状態", description: "運用状況", category: "internal", launch: "tab", tab: "ops" },
];
