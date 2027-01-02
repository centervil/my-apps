import { applyOutbox, enqueueOutbox, flushOutbox, loadOutbox } from "./outbox";
import type { ApiState } from "./types";

const state: ApiState = {
  app_version: "test",
  generated_at: "2027-01-02T00:00:00+09:00",
  waiting: [{ number: 1, title: "要対応A", checked: false }],
  overnight: { done: [], failed: [], approval: [] },
  ops: [],
  manga: [
    { id: "m1", title: "作品 第1話", checked: false },
    { id: "m2", title: "作品 第2話", checked: false },
  ],
  counts: { waiting: 1, approval: 0 },
  live_edit: { dirty: false, files: [] },
  warnings: [],
};

beforeEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("outbox", () => {
  it("送信失敗でも未送信が残り、再取得状態に重ねて復活しない", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    enqueueOutbox({ type: "check", kind: "manga", id: "m1", checked: true });
    expect(await flushOutbox()).toBe(0);
    expect(loadOutbox()).toHaveLength(1);
    const merged = applyOutbox(state);
    expect(merged.manga[0].checked).toBe(true);
    expect(merged.manga[1].checked).toBe(false);
  });

  it("通信が戻れば再送されてキューが空になる", async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({}),
    }));
    vi.stubGlobal("fetch", fetchMock);
    enqueueOutbox({ type: "check", kind: "manga", id: "m1", checked: true });
    enqueueOutbox({
      type: "read-position",
      series: "作品",
      episode: "第2話",
      hideIds: ["m1", "m2"],
    });
    expect(applyOutbox(state).manga.every((m) => m.checked)).toBe(true);
    expect(await flushOutbox()).toBe(2);
    expect(loadOutbox()).toHaveLength(0);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("同じ対象の未送信は最後の操作で置き換わる", () => {
    enqueueOutbox({ type: "check", kind: "manga", id: "m1", checked: true });
    enqueueOutbox({ type: "check", kind: "manga", id: "m1", checked: false });
    expect(loadOutbox()).toEqual([
      { type: "check", kind: "manga", id: "m1", checked: false },
    ]);
  });
});
