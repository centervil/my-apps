import { fireEvent, render, screen } from "@testing-library/react";
import { ThemeProvider } from "@mui/material/styles";
import ChatPanel from "./ChatPanel";
import { theme } from "../theme";

function renderPanel() {
  return render(
    <ThemeProvider theme={theme}>
      <ChatPanel data={null} tab="morning" chatOpen />
    </ThemeProvider>,
  );
}

describe("ChatPanel progress", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses a different ring per work kind and no progress bar", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => ({
        ok: true,
        status: 200,
        json: async () =>
          url.startsWith("/api/chat/history")
            ? {
                messages: [{ role: "user", text: "直して" }],
                muse_pending: { count: 1, oldest_created_at: new Date().toISOString() },
                edit_pending: { count: 1, oldest_created_at: new Date().toISOString() },
              }
            : {},
      })),
    );
    const { container } = renderPanel();
    expect(await screen.findByText(/直しています/)).toBeTruthy();
    expect(await screen.findByText(/Museに確認中/)).toBeTruthy();
    const kinds = [...container.querySelectorAll("[data-work-kind]")].map((el) =>
      el.getAttribute("data-work-kind"),
    );
    expect(kinds).toContain("editing");
    expect(kinds).toContain("muse");
    expect(container.querySelector(".MuiLinearProgress-root")).toBeNull();
  });

  it("shows the thinking ring while the agent is answering", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/api/chat") {
          return new Promise(() => {}); // answer never arrives in this test
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ messages: [] }),
        };
      }),
    );
    const { container } = renderPanel();
    fireEvent.change(screen.getByLabelText("メッセージ"), {
      target: { value: "こんにちは" },
    });
    fireEvent.click(screen.getByRole("button", { name: "送信" }));
    expect(await screen.findByText(/考え中/)).toBeTruthy();
    expect(container.querySelector('[data-work-kind="thinking"]')).toBeTruthy();
    expect(container.querySelector(".MuiLinearProgress-root")).toBeNull();
  });
});
