import { postCheck, postClearReadPosition, postReadPosition } from "./api";
import type { ApiState } from "./types";

// 未送信の記録を端末に残す送信キュー（2027-01-02 本人指摘）。
// 電波が不安定な中で「読んだ」を押すと、送信失敗で表示が復活していた。
// 押したらUI上は即座に消し、記録はここに残して通信が戻ったら自動再送する。
// 再取得したサーバー状態にも未送信分を重ねるので、復活しない。
const OUTBOX_KEY = "unified-pwa-outbox";

export type OutboxEntry =
  | { type: "check"; kind: "waiting" | "manga"; id: string | number; checked: boolean }
  | {
      type: "read-position";
      series: string;
      episode?: string;
      url?: string;
      clear?: boolean;
      // サーバー反映前にUIから消す／戻すマンガカードid。
      hideIds?: string[];
      showIds?: string[];
    };

function entryKey(entry: OutboxEntry): string {
  return entry.type === "check"
    ? `check:${entry.kind}:${entry.id}`
    : `read-position:${entry.series}`;
}

export function loadOutbox(): OutboxEntry[] {
  try {
    const raw = localStorage.getItem(OUTBOX_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as OutboxEntry[];
    return Array.isArray(parsed) ? parsed.filter((e) => e && e.type) : [];
  } catch {
    return [];
  }
}

function saveOutbox(entries: OutboxEntry[]) {
  try {
    if (entries.length) localStorage.setItem(OUTBOX_KEY, JSON.stringify(entries));
    else localStorage.removeItem(OUTBOX_KEY);
  } catch {
    // 端末に残せなくても表示は消したままにする
  }
}

// 同じ対象の古い未送信は新しいもので置き換える（最後の操作が正）。
export function enqueueOutbox(entry: OutboxEntry): OutboxEntry[] {
  const entries = loadOutbox().filter((e) => entryKey(e) !== entryKey(entry));
  entries.push(entry);
  saveOutbox(entries);
  return entries;
}

async function sendEntry(entry: OutboxEntry): Promise<void> {
  if (entry.type === "check") {
    await postCheck(entry.kind, entry.id, entry.checked);
  } else if (entry.clear) {
    await postClearReadPosition(entry.series);
  } else if (entry.episode) {
    await postReadPosition(entry.series, entry.episode, entry.url);
  }
}

let flushing = false;

// 未送信を順に送る。失敗した分は残し、次回（間隔・online・復帰時）に再送。
// 送信できた件数を返す。
export async function flushOutbox(): Promise<number> {
  if (flushing) return 0;
  flushing = true;
  let sent = 0;
  try {
    for (const entry of loadOutbox()) {
      try {
        await sendEntry(entry);
      } catch {
        break; // 通信が戻っていない。残りは次回に回す
      }
      sent += 1;
      // 送信中に同じ対象へ新しい操作が入っていたら、そちらを残す。
      const rest = loadOutbox();
      const index = rest.findIndex((e) => sameEntry(e, entry));
      if (index >= 0) rest.splice(index, 1);
      saveOutbox(rest);
    }
  } finally {
    flushing = false;
  }
  return sent;
}

function sameEntry(a: OutboxEntry, b: OutboxEntry): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

// 再取得したサーバー状態に未送信分を重ねる。押したものが復活しない。
export function applyOutbox(state: ApiState, entries: OutboxEntry[] = loadOutbox()): ApiState {
  if (!entries.length) return state;
  let waiting = state.waiting;
  let manga = state.manga;
  for (const entry of entries) {
    if (entry.type === "check") {
      if (entry.kind === "waiting") {
        waiting = waiting.map((row) =>
          String(row.number) === String(entry.id) ? { ...row, checked: entry.checked } : row,
        );
      } else {
        manga = manga.map((row) =>
          String(row.id) === String(entry.id) ? { ...row, checked: entry.checked } : row,
        );
      }
    } else {
      const hide = new Set(entry.hideIds ?? []);
      const show = new Set(entry.showIds ?? []);
      if (hide.size || show.size) {
        manga = manga.map((row) =>
          hide.has(String(row.id))
            ? { ...row, checked: true }
            : show.has(String(row.id))
              ? { ...row, checked: false }
              : row,
        );
      }
    }
  }
  return { ...state, waiting, manga };
}
