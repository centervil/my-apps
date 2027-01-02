import type { ApiState, ChatMessage, MusePending, ScreenState } from "./types";

async function readJson(response: Response): Promise<Record<string, unknown>> {
  try {
    return (await response.json()) as Record<string, unknown>;
  } catch {
    return {};
  }
}

export async function fetchState(): Promise<ApiState> {
  const response = await fetch("/api/state", { cache: "no-store" });
  if (!response.ok) throw new Error("HTTP " + response.status);
  return (await response.json()) as ApiState;
}

export async function postCheck(
  kind: "waiting" | "manga",
  id: string | number,
  checked: boolean,
): Promise<void> {
  const response = await fetch("/api/check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, id, checked }),
  });
  const body = await readJson(response);
  if (!response.ok) throw new Error(String(body.error || "HTTP " + response.status));
}

export interface ChatReply {
  reply: string;
  dispatched: boolean;
  editing: boolean;
}

export async function postChat(text: string, screenState: ScreenState): Promise<ChatReply> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source: "unified-pwa", text, screen_state: screenState }),
  });
  const body = await readJson(response);
  if (!response.ok) throw new Error(String(body.error || "HTTP " + response.status));
  return {
    reply: typeof body.reply === "string" ? body.reply : "",
    dispatched: body.dispatched === true,
    editing: body.editing === true,
  };
}

export interface ChatHistory {
  messages: ChatMessage[];
  musePending: MusePending;
  editPending: MusePending;
}

export async function fetchChatHistory(): Promise<ChatHistory | null> {
  try {
    const response = await fetch("/api/chat/history?source=unified-pwa", {
      cache: "no-store",
    });
    if (!response.ok) return null;
    const data = (await response.json()) as {
      messages?: ChatMessage[];
      muse_pending?: MusePending;
      edit_pending?: MusePending;
    };
    return {
      messages: data.messages || [],
      musePending: data.muse_pending || { count: 0, oldest_created_at: null },
      editPending: data.edit_pending || { count: 0, oldest_created_at: null },
    };
  } catch {
    return null; // history is best-effort
  }
}

export async function postFavorite(
  action: "add" | "remove",
  series: string,
  site?: string,
): Promise<void> {
  const response = await fetch(`/api/manga/favorites/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ series, site }),
  });
  const body = await readJson(response);
  if (!response.ok) throw new Error(String(body.error || "HTTP " + response.status));
}

export async function postReadPosition(
  series: string,
  episode: string,
  url?: string,
): Promise<void> {
  const response = await fetch("/api/manga/read-position", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ series, episode, url }),
  });
  const body = await readJson(response);
  if (!response.ok) throw new Error(String(body.error || "HTTP " + response.status));
}

export async function postClearReadPosition(series: string): Promise<void> {
  const response = await fetch("/api/manga/read-position", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ series, clear: true }),
  });
  const body = await readJson(response);
  if (!response.ok) throw new Error(String(body.error || "HTTP " + response.status));
}
