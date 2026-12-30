import Chip from "@mui/material/Chip";
import type { StatusItem } from "../types";
import { statusLabel } from "../types";

const COLORS: Record<string, "success" | "error" | "warning" | "primary" | "default"> = {
  done: "success",
  stuck: "error",
  decision_needed: "warning",
  in_progress: "primary",
  waiting: "default",
};

export default function StatusChip({ item }: { item: StatusItem }) {
  return (
    <Chip
      label={statusLabel(item)}
      color={COLORS[item.status] || "default"}
      size="small"
      variant="outlined"
      sx={{ fontWeight: 700, flexShrink: 0 }}
    />
  );
}
