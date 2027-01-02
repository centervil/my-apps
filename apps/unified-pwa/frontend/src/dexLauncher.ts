// Duet 3 上の dex-launcher 受け口（Crostini、localhost:8318）への呼び出し。
// 受け口に届く端末（＝Duet 3）でだけボタンが出る。スマホ等では
// プローブが失敗して何も表示されない。
export interface DexStatus {
  ok: boolean;
  running: boolean;
  label: string;
  configured: boolean;
  version?: string;
}

const AGENT_BASE = "http://127.0.0.1:8318";

async function request(path: string, init?: RequestInit): Promise<DexStatus | null> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 2000);
  try {
    const res = await fetch(AGENT_BASE + path, {
      ...init,
      signal: controller.signal,
      headers: { "X-Dex-Launcher": "1" },
    });
    if (!res.ok) return null;
    const data = (await res.json()) as DexStatus;
    return data && data.ok === true ? data : null;
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
  }
}

export function probeDexLauncher(): Promise<DexStatus | null> {
  return request("/status");
}

export function launchDexLauncher(): Promise<DexStatus | null> {
  return request("/launch", { method: "POST" });
}
