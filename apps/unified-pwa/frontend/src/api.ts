import type { ApiState, ChatMessage, ScreenState } from "./types";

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
  };
}

export async function fetchChatHistory(): Promise<ChatMessage[] | null> {
  try {
    const response = await fetch("/api/chat/history?source=unified-pwa", {
      cache: "no-store",
    });
    if (!response.ok) return null;
    const data = (await response.json()) as { messages?: ChatMessage[] };
    return data.messages || [];
  } catch {
    return null; // history is best-effort
  }
}
