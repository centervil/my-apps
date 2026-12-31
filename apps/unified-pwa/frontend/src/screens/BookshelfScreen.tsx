import { useState } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActions from "@mui/material/CardActions";
import CardContent from "@mui/material/CardContent";
import CardMedia from "@mui/material/CardMedia";
import Chip from "@mui/material/Chip";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemText from "@mui/material/ListItemText";
import Snackbar from "@mui/material/Snackbar";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { logEvent } from "../activity";
import type { ApiState, MangaItem } from "../types";

// 本棚: Duet3入口の形。読んでいる作品の未読話だけをカードで出し、
// リンクはサイトホームではなくその話のページへ直接飛ぶ。
// 「読んだ」はアプリ内の明示操作で記録され（サーバー保存・全端末同期）、
// 未読一覧から消える。開いただけでは既読にならない。
//
// リンクは target=_blank にしない。インストール済みPWAで同一ウィンドウ
// 遷移すると、ChromeがPWAの上にCustom Tab的なブラウザバーを出して開き、
// ✕でアプリへ戻れる（Gmailでリンクを開いたときの体験）。
// target=_blank は別ブラウザのタブへ切り替わってしまう。
export default function BookshelfScreen({
  data,
  onCheck,
}: {
  data: ApiState;
  onCheck: (kind: "waiting" | "manga", id: string | number, checked: boolean) => void;
}) {
  const [undoItem, setUndoItem] = useState<MangaItem | null>(null);
  const active = data.manga.filter((item) => !item.checked);
  const read = data.manga.filter((item) => item.checked);

  const markRead = (item: MangaItem) => {
    onCheck("manga", item.id, true);
    setUndoItem(item);
  };

  return (
    <Box>
      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        未読（{active.length}）
      </Typography>
      {!active.length ? (
        <Typography color="text.secondary" sx={{ mb: 3 }}>
          未読はありません。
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
              {item.thumb && (
                <CardMedia
                  component="img"
                  image={item.thumb}
                  alt={`${item.series || item.title} 代表画像`}
                  sx={{ height: 120, objectFit: "cover" }}
                />
              )}
              <CardContent sx={{ flex: 1 }}>
                <Stack direction="row" spacing={1} sx={{ mb: 1, flexWrap: "wrap" }}>
                  {item.app && <Chip label={item.app} size="small" />}
                  {item.status_label && item.status_label !== "未読" && (
                    <Chip label={item.status_label} size="small" variant="outlined" />
                  )}
                </Stack>
                <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                  {item.series || item.title}
                  {item.episode ? ` ${item.episode}` : ""}
                </Typography>
                {item.subtitle && (
                  <Typography color="text.secondary" variant="body2">
                    {item.subtitle}
                  </Typography>
                )}
                {item.note && (
                  <Typography color="text.secondary" variant="body2">
                    {item.note}
                  </Typography>
                )}
                {item.added_at && (
                  <Typography color="text.secondary" variant="body2">
                    {new Date(item.added_at).toLocaleDateString("ja-JP", {
                      month: "numeric",
                      day: "numeric",
                    })}
                    追加
                  </Typography>
                )}
              </CardContent>
              <CardActions sx={{ justifyContent: "space-between", px: 2, pb: 2 }}>
                {item.url ? (
                  <Button
                    variant="contained"
                    href={item.url}
                    onClick={() =>
                      logEvent("link_open", { href: item.url!.slice(0, 300) })
                    }
                  >
                    読む
                  </Button>
                ) : (
                  <Typography color="text.secondary">リンクなし</Typography>
                )}
                <Button variant="outlined" onClick={() => markRead(item)}>
                  読んだ
                </Button>
              </CardActions>
            </Card>
          ))}
        </Box>
      )}

      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        読んだもの（{read.length}）
      </Typography>
      {!read.length ? (
        <Typography color="text.secondary">まだありません。</Typography>
      ) : (
        <List disablePadding>
          {read.map((item) => (
            <ListItem
              key={item.id}
              disableGutters
              data-screen-title={item.title || item.id}
              secondaryAction={
                <Button size="small" onClick={() => onCheck("manga", item.id, false)}>
                  未読に戻す
                </Button>
              }
            >
              <ListItemText
                primary={item.title || item.id}
                secondary={
                  item.read_at
                    ? `${item.read_at.slice(0, 10)} ${
                        item.read_source === "app-read-mark" ? "自動で記録" : "手動で記録"
                      }`
                    : item.app || undefined
                }
              />
            </ListItem>
          ))}
        </List>
      )}

      {!!data.manga_read?.favorites.length && (
        <Box sx={{ mt: 3 }}>
          <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
            読んだ最新（お気に入り{data.manga_read.favorites.length}作品）
          </Typography>
          <Typography color="text.secondary" variant="body2" sx={{ mb: 1 }}>
            ここで読んだ最新が正です。未特定の作品は、サイドバーで
            「○○は第○話まで読んだ」と教えてください。
          </Typography>
          <List disablePadding>
            {data.manga_read.favorites.map((fav) => (
              <ListItem key={fav.series} disableGutters
                data-screen-title={fav.series}>
                <ListItemText
                  primary={fav.series}
                  secondary={
                    fav.identified
                      ? `${fav.position_episode}まで（${
                          fav.position_source === "declared"
                            ? "申告"
                            : fav.position_source === "home"
                              ? "ホームで読んだ"
                              : "走査で特定"
                        }）`
                      : "未特定（教えてください）"
                  }
                />
                {!fav.identified && (
                  <Chip label="申告待ち" size="small" color="warning" />
                )}
              </ListItem>
            ))}
          </List>
        </Box>
      )}

      <Snackbar
        open={!!undoItem}
        autoHideDuration={8000}
        onClose={() => setUndoItem(null)}
        message={undoItem ? "読んだことにしました" : ""}
        action={
          <Button
            color="inherit"
            size="small"
            onClick={() => {
              if (undoItem) onCheck("manga", undoItem.id, false);
              setUndoItem(null);
            }}
          >
            取り消す
          </Button>
        }
      />
    </Box>
  );
}
