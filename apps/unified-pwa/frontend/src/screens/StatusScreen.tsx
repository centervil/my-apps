import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import FormControl from "@mui/material/FormControl";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import StatusChip from "../components/StatusChip";
import { logEvent } from "../activity";
import type { ApiState } from "../types";
import { statusLabel } from "../types";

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
  const summary = Object.keys(counts)
    .map((key) => `${key} ${counts[key]}`)
    .join(" / ");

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
            <MenuItem value="attention">要対応（承諾待ち・停滞・待ち）</MenuItem>
            <MenuItem value="active">進行中</MenuItem>
            <MenuItem value="done">完了</MenuItem>
          </Select>
        </FormControl>
      </Stack>

      <Typography color="text.secondary" variant="body2" sx={{ mb: 2 }}>
        全 {data.ops.length} 件: {summary || "なし"}
        {data.ops.some((item) => item.stale)
          ? `（うち長期未更新 ${data.ops.filter((item) => item.stale).length} 件）`
          : ""}
        。新しい順に表示しています。
      </Typography>

      {!items.length ? (
        <Typography color="text.secondary">該当する項目はありません。</Typography>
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
                    {item.title || item.id}
                  </Typography>
                  <StatusChip item={item} />
                </Stack>
                {item.next_action && <Typography>次の一手: {item.next_action}</Typography>}
                {item.due && (
                  <Typography color="error" sx={{ fontWeight: 600 }}>
                    期限: {item.due}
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
