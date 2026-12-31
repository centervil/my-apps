import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import type { StatusItem } from "../types";
import { itemAgeLabel, statusLabel } from "../types";

const COLORS: Record<string, "success" | "error" | "warning" | "primary" | "default"> = {
  done: "success",
  stuck: "error",
  decision_needed: "warning",
  in_progress: "primary",
  waiting: "default",
};

// Title + status chip/age header shared by 今日 and 状態. On phone widths
// the chip and age go under the title so the title gets the full first
// line instead of being squeezed beside them (2026-12-31 user feedback);
// wider screens keep the single row.
export const itemHeaderSx = {
  display: "flex",
  flexDirection: "column",
  alignItems: "flex-start",
  gap: 0.5,
  width: "100%",
  minWidth: 0,
  "@media (min-width: 769px)": {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 1,
  },
} as const;

export default function StatusChip({ item }: { item: StatusItem }) {
  const age = itemAgeLabel(item);
  return (
    <Stack direction="row" spacing={0.5} sx={{ alignItems: "center", flexShrink: 0 }}>
      {item.stale && (
        <Chip label="動きなし" color="warning" size="small" sx={{ fontWeight: 700 }} />
      )}
      <Chip
        label={statusLabel(item)}
        color={COLORS[item.status] || "default"}
        size="small"
        variant="outlined"
        sx={{ fontWeight: 700 }}
      />
      {age && (
        <Typography
          variant="caption"
          color={item.stale ? "warning.main" : "text.secondary"}
          sx={{ whiteSpace: "nowrap", fontWeight: item.stale ? 700 : 400 }}
        >
          {age}
        </Typography>
      )}
    </Stack>
  );
}
