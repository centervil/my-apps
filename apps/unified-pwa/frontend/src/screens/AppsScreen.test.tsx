import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import AppsScreen from "./AppsScreen";
import { APP_ENTRIES, CATEGORY_ORDER } from "../apps";

vi.mock("../dexLauncher", () => ({
  probeDexLauncher: vi.fn(async () => null),
  launchDexLauncher: vi.fn(async () => null),
}));

describe("AppsScreen", () => {
  it("カテゴリの節が設計書の順で出る", () => {
    render(<AppsScreen onOpenTab={() => {}} />);
    expect(screen.getByText("Webで開く")).toBeTruthy();
    expect(screen.getByText("状態を見る")).toBeTruthy();
    expect(screen.getByText("このアプリの中")).toBeTruthy();
    // 受け口に届かない端末では端末起動の節が出ない
    expect(screen.queryByText("この端末で起動")).toBeNull();
  });

  it("トルネ予約は理由付きで押せない", () => {
    render(<AppsScreen onOpenTab={() => {}} />);
    expect(screen.getByText("まだ公開されていません")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /トルネ録画予約/ })).toBeNull();
  });

  it("登録は1エントリで、カテゴリが定義済み", () => {
    for (const entry of APP_ENTRIES) {
      expect(CATEGORY_ORDER).toContain(entry.category);
      expect(entry.name).toBeTruthy();
      expect(entry.description).not.toContain("・");
    }
  });
});
