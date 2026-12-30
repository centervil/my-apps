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

export default function StatusChip({ item }: { item: StatusItem }) {
  const age = itemAgeLabel(item);
  return (
    <Stack direction="row" spacing={0.5} sx={{ alignItems: "center", flexShrink: 0 }}>
      {item.stale && (
        <Chip label="長期未更新" color="warning" size="small" sx={{ fontWeight: 700 }} />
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
