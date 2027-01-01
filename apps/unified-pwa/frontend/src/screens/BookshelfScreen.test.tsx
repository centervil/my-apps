import { fireEvent, render, screen } from "@testing-library/react";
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
    expect(screen.getByText(/#331/)).toBeTruthy();
    // 読んだ話の一覧は出さない
    expect(screen.queryByText(/読んだ話：/)).toBeNull();
    // サムネイルが出る
    expect(container.querySelector("img")).toBeTruthy();
    // 「読む」は重複しない
    const readButtons = screen.getAllByText(/^読む/);
    expect(readButtons.length).toBe(1);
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
    expect(screen.getByText(/読んだ最新：第二百四十話まで/)).toBeTruthy();
    expect(screen.queryByText(/走査で特定|ホームで読んだ/)).toBeNull();
    // 外す・追加もこのビューにある
    expect(screen.getAllByText("外す").length).toBe(2);
    expect(screen.getByText("お気に入りに追加")).toBeTruthy();
  });
});
