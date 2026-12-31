import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import FormControl from "@mui/material/FormControl";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import StatusChip from "../components/StatusChip";
import { logEvent } from "../activity";
import type { ApiState } from "../types";
import { splitTitle, statusLabel } from "../types";

export type OpsFilter = "all" | "attention" | "active" | "done";

// 状態: ステータスページ型。全体の要約＋絞り込み一覧。
export default function StatusScreen({
  data,
  filter,
  onFilterChange,
}: {
  data: ApiState;
  filter: OpsFilter;
  onFilterChange: (filter: OpsFilter) => void;
}) {
  const groups: Record<Exclude<OpsFilter, "all">, string[]> = {
    attention: ["decision_needed", "stuck", "waiting"],
    active: ["in_progress"],
    done: ["done"],
  };
  const items = data.ops.filter((item) => {
    if (filter === "all") return true;
    return groups[filter].includes(item.status);
  });
  const counts: Record<string, number> = {};
  data.ops.forEach((item) => {
    const key = statusLabel(item);
    counts[key] = (counts[key] || 0) + 1;
  });

  return (
    <Box>
      <Stack
        direction="row"
        sx={{ alignItems: "center", justifyContent: "space-between", mb: 2, flexWrap: "wrap", gap: 2 }}
      >
        <Typography variant="h6" component="h2">
          状態
        </Typography>
        <FormControl size="small" sx={{ minWidth: 220 }}>
          <InputLabel id="ops-filter-label">表示</InputLabel>
          <Select
            labelId="ops-filter-label"
            label="表示"
            value={filter}
            inputProps={{ "aria-label": "状態の絞り込み" }}
            onChange={(e) => {
              const value = e.target.value as OpsFilter;
              logEvent("ops_filter_change", { filter: value });
              onFilterChange(value);
            }}
          >
            <MenuItem value="all">すべて</MenuItem>
            <MenuItem value="attention">確認待ち・止まっているもの</MenuItem>
            <MenuItem value="active">進行中</MenuItem>
            <MenuItem value="done">完了</MenuItem>
          </Select>
        </FormControl>
      </Stack>

      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: "wrap", mb: 2 }}>
        {Object.keys(counts).map((key) => (
          <Chip key={key} label={`${key} ${counts[key]}`} size="small" variant="outlined" />
        ))}
        {data.ops.some((item) => item.stale) && (
          <Chip
            label={`しばらく動きなし ${data.ops.filter((item) => item.stale).length}`}
            size="small"
            color="warning"
            variant="outlined"
          />
        )}
      </Stack>

      {!items.length ? (
        <Typography color="text.secondary">ありません。</Typography>
      ) : (
        <Stack spacing={1.5}>
          {items.map((item) => (
            <Card
              key={item.id}
              variant="outlined"
              data-screen-title={item.title || item.id}
              data-screen-status={statusLabel(item)}
            >
              <CardContent sx={{ "&:last-child": { pb: 2 } }}>
                <Stack
                  direction="row"
                  spacing={1}
                  sx={{ alignItems: "center", justifyContent: "space-between" }}
                >
                  <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                    {splitTitle(item.title || item.id).head}
                  </Typography>
                  <StatusChip item={item} />
                </Stack>
                {splitTitle(item.title || "").detail && (
                  <Typography variant="body2" color="text.secondary">
                    {splitTitle(item.title || "").detail}
                  </Typography>
                )}
                {item.next_action && (
                  <Typography variant="body2">次：{item.next_action}</Typography>
                )}
                {item.due && (
                  <Typography variant="body2" color="error" sx={{ fontWeight: 600 }}>
                    期限：{item.due}
                  </Typography>
                )}
              </CardContent>
            </Card>
          ))}
        </Stack>
      )}
    </Box>
  );
}
