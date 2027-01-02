import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Divider from "@mui/material/Divider";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Typography from "@mui/material/Typography";
import type { ApiState, WaitingItem } from "../types";
import { splitTitle } from "../types";

// 要対応: インボックス型（Linear / Gmail）。チェックで拾い待ちへ。
function WaitingRow({
  item,
  checked,
  onCheck,
}: {
  item: WaitingItem;
  checked: boolean;
  onCheck: (kind: "waiting" | "manga", id: string | number, checked: boolean) => void;
}) {
  return (
    <ListItem disablePadding data-screen-title={item.title}>
      <ListItemButton
        onClick={() => onCheck("waiting", item.number, !checked)}
        sx={{ minHeight: 56, borderRadius: 2 }}
      >
        <ListItemIcon sx={{ minWidth: 48 }}>
          <Checkbox
            edge="start"
            checked={checked}
            tabIndex={-1}
            disableRipple
            slotProps={{ input: { "aria-label": `要対応 ${item.title}` } }}
          />
        </ListItemIcon>
        <ListItemText
          primary={splitTitle(item.title).head}
          secondary={
            splitTitle(item.title).detail || item.due ? (
              <>
                {splitTitle(item.title).detail && (
                  <Box component="span" sx={{ display: "block" }}>
                    {splitTitle(item.title).detail}
                  </Box>
                )}
                {item.due && (
                  <Box component="span" sx={{ display: "block" }}>
                    期限：{item.due}
                  </Box>
                )}
              </>
            ) : undefined
          }
          slotProps={{ primary: { sx: { fontWeight: 600, overflowWrap: "anywhere" } } }}
        />
      </ListItemButton>
    </ListItem>
  );
}

export default function WaitingScreen({
  data,
  onCheck,
}: {
  data: ApiState;
  onCheck: (kind: "waiting" | "manga", id: string | number, checked: boolean) => void;
}) {
  const active = data.waiting.filter((item) => !item.checked);
  const picked = data.waiting.filter((item) => item.checked);
  return (
    <Box>
      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        残っているもの（{active.length}）
      </Typography>
      {!active.length ? (
        <Typography color="text.secondary">残っているものはありません。</Typography>
      ) : (
        <List disablePadding>
          {active.map((item) => (
            <WaitingRow key={item.number} item={item} checked={false} onCheck={onCheck} />
          ))}
        </List>
      )}

      <Divider sx={{ my: 3 }} />
      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        チェック済み（{picked.length}）
      </Typography>
      {!picked.length ? (
        <Typography color="text.secondary">まだありません。</Typography>
      ) : (
        <List disablePadding>
          {picked.map((item) => (
            <WaitingRow key={item.number} item={item} checked onCheck={onCheck} />
          ))}
        </List>
      )}
    </Box>
  );
}
