import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { ThemeProvider } from "@mui/material/styles";
import BookshelfScreen from "./BookshelfScreen";
import { theme } from "../theme";
import type { ApiState } from "../types";

const data: ApiState = {
  app_version: "dev",
  generated_at: "2027-01-01T00:00:00+09:00",
  waiting: [],
  overnight: { done: [], failed: [], approval: [] },
  ops: [],
  manga: [
    {
      id: "gk-331", title: "GIANT KILLING #331", series: "GIANT KILLING",
      episode: "#331", app: "マガポケ",
      url: "https://pocket.shonenmagazine.com/title/00715/episode/1",
      thumb: "https://example.com/gk.png", checked: false,
    },
    {
      id: "gk-330", title: "GIANT KILLING #330", series: "GIANT KILLING",
      episode: "#330", app: "マガポケ",
      url: "https://pocket.shonenmagazine.com/title/00715/episode/0",
      thumb: "https://example.com/gk.png", checked: true,
    },
  ],
  manga_read: {
    updated_at: "2027-01-01T00:00:00+09:00",
    unknown: [],
    favorites: [
      {
        series: "GIANT KILLING", site: "マガポケ",
        url: "https://pocket.shonenmagazine.com/title/00715",
        thumb: "https://example.com/gk.png",
        position_episode: "#330", position_source: "scan",
        position_updated_at: null, identified: true, read_count: 1,
      },
      {
        series: "WIND BREAKER", site: "マガポケ",
        url: "https://pocket.shonenmagazine.com/title/01310",
        thumb: "https://example.com/wb.png",
        position_episode: "第二百四十話", position_source: "scan",
        position_url: "https://pocket.shonenmagazine.com/title/01310/episode/449000",
        position_updated_at: null, identified: true, read_count: 1,
      },
    ],
  },
  counts: { waiting: 0, approval: 0 },
  live_edit: { dirty: false, files: [] },
  warnings: [],
};

function renderShelf() {
  return render(
    <ThemeProvider theme={theme}>
      <BookshelfScreen data={data} onCheck={() => {}} onRefresh={() => {}} />
    </ThemeProvider>,
  );
}

describe("BookshelfScreen", () => {
  it("shows readable episodes first, without the read-episode list", () => {
    const { container } = renderShelf();
    expect(screen.getByText(/^いま読める/)).toBeTruthy();
    // 話数はカードに出さない（既読追従の確認用は詳細へ）。
    expect(screen.queryByText(/#331/)).toBeNull();
    expect(screen.getByText("未読1")).toBeTruthy();
    // サイト名もカードに出さない
    expect(screen.queryByText(/マガポケ/)).toBeNull();
    // 読んだ話の一覧は出さない
    expect(screen.queryByText(/読んだ話：/)).toBeNull();
    // サムネイルが出る
    expect(container.querySelector("img")).toBeTruthy();
    // 「読む」は重複しない
    const readButtons = screen.getAllByText(/^読む/);
    expect(readButtons.length).toBe(1);
  });

  it("condition chips use Magapoke colors and show even with unread", () => {
    // 次の話の消費条件: 無料=青 / チケット=オレンジ / ポイント=緑
    // （マガポケの話アイコンの実色）。未読がある作品でも出す。
    const colored: ApiState = {
      ...data,
      manga_read: {
        ...data.manga_read!,
        favorites: [
          { ...data.manga_read!.favorites[0],
            next_episode: "#331", next_kind: "ticket", next_point: 75 },
          { ...data.manga_read!.favorites[1],
            next_episode: "第二百四十一話", next_kind: "point", next_point: 90 },
          { series: "無料作品", site: "マガポケ", url: "https://example.com/f",
            thumb: "", position_episode: "第1話", position_source: "declared",
            position_updated_at: null, identified: true, read_count: 1,
            next_episode: "第2話", next_kind: "free", next_point: 0 },
        ],
      },
    };
    render(
      <ThemeProvider theme={theme}>
        <BookshelfScreen data={colored} onCheck={() => {}} onRefresh={() => {}} />
      </ThemeProvider>,
    );
    // いま読める（未読あり）でもチケットチップが出る
    const ticket = screen.getByText("チケット").closest(".MuiChip-root") as HTMLElement;
    expect(getComputedStyle(ticket).backgroundColor).toBe("rgb(255, 118, 0)");
    fireEvent.click(screen.getByText(/^購読中/));
    const point = screen.getByText("90pt").closest(".MuiChip-root") as HTMLElement;
    expect(getComputedStyle(point).backgroundColor).toBe("rgb(51, 197, 40)");
    const free = screen.getByText("無料").closest(".MuiChip-root") as HTMLElement;
    expect(getComputedStyle(free).backgroundColor).toBe("rgb(12, 52, 148)");
  });

  it("overview lists every favorite with a read button, even without unread", () => {
    renderShelf();
    fireEvent.click(screen.getByText(/^購読中/));
    expect(screen.getByText("WIND BREAKER")).toBeTruthy();
    expect(screen.getByText("GIANT KILLING")).toBeTruthy();
    // 未読が無い作品の「読む」は読んだ最新話へ（作品ページは第1話から
    // 始まるため）。出典ラベルは出さない（2027-01-01 本人要望）。
    const wb = screen.getByText("WIND BREAKER").closest("li");
    expect(wb?.querySelector("a")?.getAttribute("href"))
      .toBe("https://pocket.shonenmagazine.com/title/01310/episode/449000");
    // 既読位置はカードに出さず、詳細を開いたときだけ出る
    expect(screen.queryByText(/第二百四十話/)).toBeNull();
    fireEvent.click(screen.getByLabelText("WIND BREAKERの詳細"));
    expect(screen.getByText(/読んだ最新：第二百四十話まで/)).toBeTruthy();
    expect(screen.queryByText(/走査で特定|ホームで読んだ/)).toBeNull();
    // 外すはスワイプ操作と詳細内の代替ボタン。追加もこのビューにある
    expect(screen.getAllByText("外す").length).toBe(2);
    expect(screen.getByText("お気に入りから外す")).toBeTruthy();
    expect(screen.getByText("お気に入りに追加")).toBeTruthy();
    // スマホカード（2027-01-02 本人指摘）: ボタンは「読む」だけにして
    // 話数は情報側へ。長いボタンでタイトル・情報が潰れない形。
    expect(screen.queryByText(/読む（/)).toBeNull();
    expect(screen.getAllByText("読む").length).toBe(2);
    // 情報は文ではなくチップで示す。サイト名・話数の文表示は出さない。
    // カテゴリ混在の型にも戻らない（2027-01-02 本人指摘）。
    expect(screen.getAllByText("未読1").length).toBeGreaterThan(0);
    expect(screen.queryByText(/次は/)).toBeNull();
    // 詳細を開いたWIND BREAKER分だけサイト名が出る
    expect(screen.getAllByText("サイト：マガポケ").length).toBe(1);
    for (const li of document.querySelectorAll("li")) {
      expect(li.textContent).not.toContain("・");
    }
  });

  it("swipe left reveals read/remove actions", () => {
    const onCheck = vi.fn();
    render(
      <ThemeProvider theme={theme}>
        <BookshelfScreen data={data} onCheck={onCheck} onRefresh={() => {}} />
      </ThemeProvider>,
    );
    const title = screen.getByText("GIANT KILLING");
    const surface = title.parentElement!.parentElement!.parentElement!;
    fireEvent.pointerDown(surface, { clientX: 300 });
    fireEvent.pointerMove(surface, { clientX: 150 });
    fireEvent.pointerUp(surface);
    fireEvent.click(screen.getByLabelText("読んだ"));
    expect(onCheck).toHaveBeenCalledWith("manga", "gk-331", true);
  });

  describe("range mark on return", () => {
    beforeEach(() => {
      localStorage.clear();
      vi.stubGlobal("fetch", vi.fn(async () => ({
        ok: true, json: async () => ({ ok: true }),
      })));
    });
    afterEach(() => vi.unstubAllGlobals());

    it("shows the band after returning and records the chosen episode", async () => {
      localStorage.setItem("unified-pwa-pending-read", JSON.stringify({
        series: "GIANT KILLING",
        episodes: [{ episode: "#331", url: "https://example.com/331" },
                   { episode: "#332", url: "https://example.com/332" }],
        prevEpisode: "#330",
        openedAt: Date.now() - 5 * 60_000,
      }));
      renderShelf();
      expect(screen.getByText(/どこまで読みましたか/)).toBeTruthy();
      fireEvent.click(screen.getByText("#332まで読んだ"));
      await waitFor(() => expect(fetch).toHaveBeenCalledWith(
        "/api/manga/read-position",
        expect.objectContaining({
          body: JSON.stringify({ series: "GIANT KILLING", episode: "#332",
                                 url: "https://example.com/332" }),
        })));
      expect(localStorage.getItem("unified-pwa-pending-read")).toBeNull();
    });

    it("hides the band on failure and keeps the record in the outbox for retry", async () => {
      localStorage.setItem("unified-pwa-pending-read", JSON.stringify({
        series: "GIANT KILLING",
        episodes: [{ episode: "#331", url: "https://example.com/331" },
                   { episode: "#332", url: "https://example.com/332" }],
        prevEpisode: "#330",
        openedAt: Date.now() - 5 * 60_000,
      }));
      vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
      renderShelf();
      fireEvent.click(screen.getByText("#332まで読んだ"));
      // 送信に失敗しても帯は消え、記録は未送信キューに残る（復活しない）。
      await waitFor(() => expect(screen.queryByText(/どこまで読みましたか/)).toBeNull());
      expect(localStorage.getItem("unified-pwa-pending-read")).toBeNull();
      const outbox = JSON.parse(localStorage.getItem("unified-pwa-outbox") || "[]");
      expect(outbox).toHaveLength(1);
      expect(outbox[0]).toMatchObject({ type: "read-position", series: "GIANT KILLING", episode: "#332" });
    });

    it("records beyond the shown episodes (point advance reading)", async () => {
      localStorage.setItem("unified-pwa-pending-read", JSON.stringify({
        series: "川柳少女",
        episodes: [{ episode: "第151句／第152句" }],
        prevEpisode: "第150句",
        openedAt: Date.now() - 5 * 60_000,
      }));
      renderShelf();
      fireEvent.click(screen.getByText("さらに先まで読んだ"));
      // 合併話の先は単話で数える
      expect(screen.getByText("第153句まで読んだ")).toBeTruthy();
      fireEvent.click(screen.getByText("第154句まで読んだ"));
      await waitFor(() => expect(fetch).toHaveBeenCalledWith(
        "/api/manga/read-position",
        expect.objectContaining({
          body: JSON.stringify({ series: "川柳少女", episode: "第154句" }),
        })));
      expect(screen.queryByText(/どこまで読みましたか/)).toBeNull();
    });

    it("saves a pending read for a point-only next episode opened from subscribed", () => {
      // 未読カードが無く次の話がポイント消費の作品（川柳少女型）でも、
      // 購読中から開けば戻ったときの帯で記録できる（2027-01-03 本人指摘）。
      const pointOnly: ApiState = {
        ...data,
        manga: [],
        manga_read: {
          updated_at: "2027-01-03T00:00:00+09:00",
          unknown: [],
          favorites: [{
            series: "川柳少女", site: "マガポケ",
            url: "https://pocket.shonenmagazine.com/title/00198",
            thumb: "", position_episode: "第154句",
            position_url: "https://pocket.shonenmagazine.com/title/00198/episode/302753",
            position_source: "declared", position_updated_at: null,
            identified: true, read_count: 27,
            next_episode: "第155句", next_kind: "point", next_point: 30,
          }],
        },
      };
      render(
        <ThemeProvider theme={theme}>
          <BookshelfScreen data={pointOnly} onCheck={() => {}} onRefresh={() => {}} />
        </ThemeProvider>,
      );
      fireEvent.click(screen.getByText("読む"));
      const pending = JSON.parse(
        localStorage.getItem("unified-pwa-pending-read") || "null");
      expect(pending).toMatchObject({
        series: "川柳少女",
        episodes: [{ episode: "第155句" }],
        prevEpisode: "第154句",
      });
    });

    it("does not show the band when returning immediately", () => {
      localStorage.setItem("unified-pwa-pending-read", JSON.stringify({
        series: "GIANT KILLING",
        episodes: [{ episode: "#331" }],
        prevEpisode: "#330",
        openedAt: Date.now() - 5_000,
      }));
      renderShelf();
      expect(screen.queryByText(/どこまで読みましたか/)).toBeNull();
      expect(localStorage.getItem("unified-pwa-pending-read")).toBeNull();
    });
  });
});
