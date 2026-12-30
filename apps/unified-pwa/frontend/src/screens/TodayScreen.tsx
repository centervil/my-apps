import { useState } from "react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import StatusChip from "../components/StatusChip";
import { logEvent } from "../activity";
import type { ApiState, StatusItem } from "../types";
import { itemAgeLabel, statusLabel } from "../types";

// 今日: Today型（Things / Todoist）。夜中の結果を先に、今日の判断を後に。
function OvernightGroup({
  label,
  items,
  empty,
  includeCompleted,
}: {
  label: string;
  items: StatusItem[];
  empty: string;
  includeCompleted?: boolean;
}) {
  const [openId, setOpenId] = useState<string | null>(null);
  return (
    <Box component="section" sx={{ mb: 3 }}>
      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        {label}（{items.length}）
      </Typography>
      {!items.length ? (
        <Typography color="text.secondary">{empty}</Typography>
      ) : (
        <Stack spacing={1}>
          {items.map((item) => {
            const open = openId === item.id;
            return (
              <Accordion
                key={item.id}
                expanded={open}
                onChange={(_, expanded) => {
                  setOpenId(expanded ? item.id : null);
                  logEvent("details_toggle", {
                    open: expanded,
                    title: (item.title || item.id).slice(0, 200),
                  });
                }}
                data-screen-title={item.title || item.id}
                data-screen-status={statusLabel(item)}
                data-open-detail={open ? "true" : "false"}
                variant="outlined"
                disableGutters
              >
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Stack
                    direction="row"
                    spacing={1}
                    sx={{ alignItems: "center", justifyContent: "space-between", width: "100%" }}
                  >
                    <Typography sx={{ fontWeight: 600 }}>{item.title || item.id}</Typography>
                    <StatusChip item={item} />
                  </Stack>
                </AccordionSummary>
                <AccordionDetails>
                  {item.next_action && <Typography>次の一手: {item.next_action}</Typography>}
                  {item.due && <Typography>期限: {item.due}</Typography>}
                  {includeCompleted && item.completed_at && (
                    <Typography>完了日: {item.completed_at}</Typography>
                  )}
                  <Typography color="text.secondary">状態: {statusLabel(item)}</Typography>
                </AccordionDetails>
              </Accordion>
            );
          })}
        </Stack>
      )}
    </Box>
  );
}

export default function TodayScreen({
  data,
  onOpenWaiting,
}: {
  data: ApiState;
  onOpenWaiting: () => void;
}) {
  const ov = data.overnight;
  const pendingWaiting = data.waiting.filter((item) => !item.checked).length;
  return (
    <Box>
      <OvernightGroup
        label="夜中に完了したこと"
        items={ov.done}
        empty="夜中に完了した項目はありません。"
        includeCompleted
      />
      <OvernightGroup label="失敗・停滞" items={ov.failed} empty="失敗・停滞はありません。" />
      <OvernightGroup label="承諾待ち" items={ov.approval} empty="承諾待ちはありません。" />

      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        今日の判断・タスク
      </Typography>
      {!ov.approval.length && !pendingWaiting ? (
        <Typography color="text.secondary">今日の判断待ちはありません。</Typography>
      ) : (
        <Stack spacing={1.5}>
          {ov.approval.map((item) => (
            <Card
              key={item.id}
              variant="outlined"
              data-screen-title={item.title || item.id}
              data-screen-status={statusLabel(item)}
            >
              <CardContent>
                <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                  {item.title || item.id}
                </Typography>
                {item.next_action && <Typography>判断内容: {item.next_action}</Typography>}
                {item.due && <Typography>期限: {item.due}</Typography>}
                {itemAgeLabel(item) && (
                  <Typography
                    color={item.stale ? "warning.main" : "text.secondary"}
                    variant="body2"
                    sx={{ fontWeight: item.stale ? 700 : 400 }}
                  >
                    {item.stale ? "長期未更新・" : ""}
                    {itemAgeLabel(item)}
                  </Typography>
                )}
              </CardContent>
            </Card>
          ))}
          {pendingWaiting > 0 && (
            <Card variant="outlined">
              <CardContent>
                <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 1 }}>
                  要対応が {pendingWaiting} 件あります
                </Typography>
                <Button variant="outlined" onClick={onOpenWaiting}>
                  要対応を開く
                </Button>
              </CardContent>
            </Card>
          )}
        </Stack>
      )}
    </Box>
  );
}
