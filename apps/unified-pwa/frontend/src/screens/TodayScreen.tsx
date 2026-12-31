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
import { splitTitle, statusLabel } from "../types";

// 今日: Today型（Things / Todoist）。夜中の結果を先に、今日の判断を後に。
function OvernightGroup({
  label,
  items,
  includeCompleted,
}: {
  label: string;
  items: StatusItem[];
  includeCompleted?: boolean;
}) {
  const [openId, setOpenId] = useState<string | null>(null);
  if (!items.length) return null;
  return (
    <Box component="section" sx={{ mb: 3 }}>
      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        {label}（{items.length}）
      </Typography>
      {!items.length ? null : (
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
                    <Typography sx={{ fontWeight: 600 }}>{splitTitle(item.title || item.id).head}</Typography>
                    <StatusChip item={item} />
                  </Stack>
                </AccordionSummary>
                <AccordionDetails>
                  {splitTitle(item.title || "").detail && (
                    <Typography variant="body2" sx={{ mb: 0.5 }}>
                      {splitTitle(item.title || "").detail}
                    </Typography>
                  )}
                  {item.next_action && (
                    <Typography variant="body2">次：{item.next_action}</Typography>
                  )}
                  {item.due && <Typography variant="body2">期限：{item.due}</Typography>}
                  {includeCompleted && item.completed_at && (
                    <Typography variant="body2" color="text.secondary">
                      {item.completed_at} 完了
                    </Typography>
                  )}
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
  const nothing =
    !ov.done.length && !ov.failed.length && !ov.approval.length && !pendingWaiting;
  return (
    <Box>
      {nothing && (
        <Typography color="text.secondary">いま確認が必要なものはありません。</Typography>
      )}
      <OvernightGroup label="止まっているもの" items={ov.failed} />
      <OvernightGroup label="確認待ち" items={ov.approval} />
      {pendingWaiting > 0 && (
        <Card variant="outlined" sx={{ mb: 3 }}>
          <CardContent sx={{ display: "flex", alignItems: "center", gap: 2, flexWrap: "wrap" }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
              要対応が {pendingWaiting} 件
            </Typography>
            <Button variant="outlined" onClick={onOpenWaiting}>
              開く
            </Button>
          </CardContent>
        </Card>
      )}
      <OvernightGroup
        label="最近終わったこと"
        items={ov.done}
       
        includeCompleted
      />
    </Box>
  );
}
