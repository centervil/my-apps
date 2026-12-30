import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActions from "@mui/material/CardActions";
import CardContent from "@mui/material/CardContent";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemText from "@mui/material/ListItemText";
import Typography from "@mui/material/Typography";
import { logEvent } from "../activity";
import type { ApiState } from "../types";

// 本棚: ライブラリ型（Kindle / Apple Books）。カードの棚＋読んだもの。
export default function BookshelfScreen({
  data,
  onCheck,
}: {
  data: ApiState;
  onCheck: (kind: "waiting" | "manga", id: string | number, checked: boolean) => void;
}) {
  const active = data.manga.filter((item) => !item.checked);
  const read = data.manga.filter((item) => item.checked);
  return (
    <Box>
      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        本棚（{active.length}）
      </Typography>
      {!active.length ? (
        <Typography color="text.secondary" sx={{ mb: 3 }}>
          本棚はありません。
        </Typography>
      ) : (
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))",
            gap: 2,
            mb: 3,
          }}
        >
          {active.map((item) => (
            <Card
              key={item.id}
              variant="outlined"
              data-screen-title={item.title || item.id}
              sx={{ display: "flex", flexDirection: "column" }}
            >
              <CardContent sx={{ flex: 1 }}>
                <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                  {item.title || item.id}
                </Typography>
                {item.note && (
                  <Typography color="text.secondary" variant="body2">
                    {item.note}
                  </Typography>
                )}
              </CardContent>
              <CardActions sx={{ justifyContent: "space-between", px: 2, pb: 2 }}>
                {item.url ? (
                  <Button
                    variant="contained"
                    href={item.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={() => logEvent("link_open", { href: item.url!.slice(0, 300) })}
                  >
                    開く
                  </Button>
                ) : (
                  <Typography color="text.secondary">URL未設定</Typography>
                )}
                <FormControlLabel
                  control={
                    <Checkbox
                      slotProps={{ input: { "aria-label": `${item.title} を読んだ` } }}
                      onChange={(e) => onCheck("manga", item.id, e.target.checked)}
                    />
                  }
                  label="読んだ"
                />
              </CardActions>
            </Card>
          ))}
        </Box>
      )}

      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        読んだもの（{read.length}）
      </Typography>
      {!read.length ? (
        <Typography color="text.secondary">読んだものはまだありません。</Typography>
      ) : (
        <List disablePadding>
          {read.map((item) => (
            <ListItem key={item.id} disableGutters data-screen-title={item.title || item.id}>
              <Checkbox
                checked
                slotProps={{ input: { "aria-label": `${item.title} を読んだ` } }}
                onChange={(e) => onCheck("manga", item.id, e.target.checked)}
              />
              <ListItemText
                primary={item.title || item.id}
                secondary="チェックを外すと本棚へ戻ります"
              />
            </ListItem>
          ))}
        </List>
      )}
    </Box>
  );
}
