import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ThemeProvider } from "@mui/material/styles";
import DexButton from "./DexButton";
import { theme } from "../theme";

function renderButton() {
  return render(
    <ThemeProvider theme={theme}>
      <DexButton />
    </ThemeProvider>,
  );
}

describe("DexButton", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("受け口に届かない端末では何も出さない", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new Error("unreachable");
    }));
    const { container } = renderButton();
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("届けばボタンを出し、押すと起動を呼ぶ", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ok: true, running: false, label: "停止中", configured: true,
        }),
      };
    }));
    renderButton();
    const button = await screen.findByRole("button", { name: "DeX接続" });
    fireEvent.click(button);
    await waitFor(() =>
      expect(calls).toContain("POST http://127.0.0.1:8318/launch"),
    );
  });

  it("起動失敗時はエラー理由が残る", async () => {
    let first = true;
    vi.stubGlobal("fetch", vi.fn(async () => {
      if (first) {
        first = false;
        return {
          ok: true, status: 200,
          json: async () => ({
            ok: true, running: false, label: "停止中", configured: true,
          }),
        };
      }
      throw new Error("unreachable");
    }));
    renderButton();
    const button = await screen.findByRole("button", { name: "DeX接続" });
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toContain(
      "受け口に届きませんでした",
    );
    expect(screen.getByRole("button", { name: "DeX接続" })).toBeTruthy();
  });

  it("起動中は状態を表示する", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        running: true,
        label: "スマホを探しています…（もう一度押すと終了）",
        configured: true,
      }),
    })));
    renderButton();
    expect(await screen.findByText(/スマホを探しています/)).toBeTruthy();
  });
});
