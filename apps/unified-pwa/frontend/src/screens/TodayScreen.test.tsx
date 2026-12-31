import { render, screen } from "@testing-library/react";
import { ThemeProvider } from "@mui/material/styles";
import TodayScreen from "./TodayScreen";
import { itemHeaderSx } from "../components/StatusChip";
import { theme } from "../theme";
import type { ApiState } from "../types";

const data: ApiState = {
  app_version: "dev",
  generated_at: "2026-12-31T00:00:00+09:00",
  waiting: [],
  overnight: {
    done: [],
    failed: [],
    approval: [
      {
        id: "a1",
        title: "とても長いタイトルの項目でスマホでは全幅を使いたい件",
        status: "decision_needed",
        age_days: 2,
      },
    ],
  },
  ops: [],
  manga: [],
  counts: { waiting: 0, approval: 1 },
  live_edit: { dirty: false, files: [] },
  warnings: [],
};

describe("TodayScreen item header", () => {
  it("stacks the status chip under the title on phone widths", () => {
    // Phone: title first line full width, chip/age below it.
    expect(itemHeaderSx.flexDirection).toBe("column");
    expect(itemHeaderSx.alignItems).toBe("flex-start");
    // Wider screens keep the single row.
    expect(itemHeaderSx["@media (min-width: 769px)"].flexDirection).toBe("row");
  });

  it("still shows the title and its status label", () => {
    render(
      <ThemeProvider theme={theme}>
        <TodayScreen data={data} onOpenWaiting={() => {}} />
      </ThemeProvider>,
    );
    expect(screen.getByText(/とても長いタイトル/)).toBeTruthy();
    expect(screen.getByText("承諾待ち")).toBeTruthy();
  });
});
