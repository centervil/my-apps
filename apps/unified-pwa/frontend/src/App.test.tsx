import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ThemeProvider } from "@mui/material/styles";
import App from "./App";
import { theme } from "./theme";
import type { ApiState } from "./types";

const state: ApiState = {
  app_version: "dev",
  generated_at: "2026-12-30T00:00:00+09:00",
  waiting: [{ number: 7, title: "判断してほしい件", thread: "担当スレッド", checked: false }],
  overnight: {
    done: [{ id: "d1", title: "夜中に終わった件", status: "done" }],
    failed: [],
    approval: [],
  },
  ops: [{ id: "o1", title: "運用の件", status: "in_progress" }],
  manga: [{ id: "m1", title: "マンガ作品", url: "https://example.com/", checked: false }],
  counts: { waiting: 1, approval: 0 },
  live_edit: { dirty: false, files: [] },
  warnings: [],
};

function mockFetch() {
  return vi.fn(async (url: string, _init?: RequestInit) => {
    if (url === "/api/state") {
      return { ok: true, status: 200, json: async () => state };
    }
    if (url.startsWith("/api/chat/history")) {
      return { ok: true, status: 200, json: async () => ({ messages: [] }) };
    }
    if (url === "/api/check") {
      return { ok: true, status: 200, json: async () => ({ ok: true }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  });
}

describe("App", () => {
  beforeEach(() => {
    // jsdom has no matchMedia; MUI useMediaQuery needs it.
    window.matchMedia =
      window.matchMedia ||
      ((query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: () => {},
        removeListener: () => {},
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => false,
      }) as MediaQueryList);
  });

  it("shows the four provisional screens and sidebar", async () => {
    vi.stubGlobal("fetch", mockFetch());
    render(
      <ThemeProvider theme={theme}>
        <App />
      </ThemeProvider>,
    );
    expect(await screen.findByRole("heading", { name: "Museホーム" })).toBeTruthy();
    for (const label of ["今日", "本棚", "要対応", "状態"]) {
      expect(screen.getByRole("tab", { name: new RegExp(label) })).toBeTruthy();
    }
    expect(await screen.findByText("夜中に終わった件")).toBeTruthy();
    expect(screen.getByLabelText("会話履歴")).toBeTruthy();
    vi.unstubAllGlobals();
  });

  it("checks a waiting item from the 要対応 screen", async () => {
    const fetchMock = mockFetch();
    vi.stubGlobal("fetch", fetchMock);
    render(
      <ThemeProvider theme={theme}>
        <App />
      </ThemeProvider>,
    );
    fireEvent.click(await screen.findByRole("tab", { name: /要対応/ }));
    const row = await screen.findByText("判断してほしい件");
    fireEvent.click(row);
    await waitFor(() => {
      const checkCalls = fetchMock.mock.calls.filter(([url]) => url === "/api/check");
      expect(checkCalls.length).toBe(1);
      expect(JSON.parse(checkCalls[0][1]!.body as string)).toEqual({
        kind: "waiting",
        id: 7,
        checked: true,
      });
    });
    vi.unstubAllGlobals();
  });

  it("handles fetchState failure gracefully without exposing internal error code and provides retry", async () => {
    const failFetch = vi.fn(async (url: string) => {
      if (url === "/api/state") {
        return { ok: false, status: 404, json: async () => ({ error: "Not Found" }) };
      }
      return { ok: true, status: 200, json: async () => ({ messages: [] }) };
    });
    vi.stubGlobal("fetch", failFetch);
    render(
      <ThemeProvider theme={theme}>
        <App />
      </ThemeProvider>,
    );

    expect(await screen.findByText("状態を取得できませんでした。次の更新で再試行します。")).toBeTruthy();
    expect(screen.queryByText(/HTTP 404/)).toBeNull();
    expect(screen.getByRole("button", { name: "再試行" })).toBeTruthy();
    // 状態ストリップは撤去済み（2027-01-02 本人指摘）。
    expect(screen.queryByLabelText("状態ストリップ")).toBeNull();
    expect(screen.queryByText(/承諾待ち \d+ 件/)).toBeNull();
    vi.unstubAllGlobals();
  });
});
