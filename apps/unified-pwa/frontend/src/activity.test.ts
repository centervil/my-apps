import { buildScreenState, flushActivity, logEvent } from "./activity";
import type { ApiState } from "./types";

const data: ApiState = {
  app_version: "test",
  generated_at: "2026-12-30T00:00:00+09:00",
  waiting: [
    { number: 1, title: "要対応A", checked: false },
    { number: 2, title: "要対応B", checked: true },
  ],
  overnight: { done: [], failed: [], approval: [{ id: "a", title: "承諾", status: "decision_needed" }] },
  ops: [{ id: "o", title: "運用", status: "in_progress" }],
  manga: [{ id: "m", title: "マンガ", checked: false }],
  counts: { waiting: 1, approval: 1 },
  live_edit: { dirty: false, files: [] },
  warnings: [],
};

describe("buildScreenState", () => {
  it("uses the provisional screen names and counts", () => {
    document.body.innerHTML =
      '<div id="panel-waiting"><div data-screen-title="要対応A"></div></div>';
    const state = buildScreenState("waiting", data, false);
    expect(state.tab_label).toBe("要対応");
    expect(state.counts).toEqual({
      "要対応未対応": 1,
      "承諾待ち": 1,
      "本棚": 1,
      "状態": 1,
    });
    expect(state.visible_items.map((i) => i.title)).toContain("要対応A");
  });
});

describe("activity log", () => {
  it("buffers events and flushes them as one batch", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", fetchMock);
    logEvent("tab_switch", { from: "morning", to: "waiting" });
    flushActivity();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/activity",
      expect.objectContaining({ method: "POST" }),
    );
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(body.events[0].type).toBe("tab_switch");
    expect(body.events[0].device.id).toBeTruthy();
    vi.unstubAllGlobals();
  });
});
