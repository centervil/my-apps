import { useMemo, useState } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import Snackbar from "@mui/material/Snackbar";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { logEvent } from "../activity";
import { postFavorite } from "../api";
import type { ApiState, MangaItem, MangaReadFavorite } from "../types";

// 本棚: 作品でまとめる形（2026-12-31）。マガポケ以外のサイトも増え、
// 作品数が大きくなる前提。話カード中心だと数が増えたときに破綻するので、
// 作品を1行とし、未読話はその作品の下にぶら下げる。
// 既読位置の正はホーム側（ホームで読んだ最新・本人の申告）。
// 未特定の作品は「申告待ち」と出し、サイドバーで申告してもらう。
// お気に入りの追加・削除もこの画面でできる。
//
// リンクは target=_blank にしない。インストール済みPWAで同一ウィンドウ
// 遷移すると、ChromeがPWAの上にCustom Tab的なブラウザバーを出して開き、
// ✕でアプリへ戻れる（Gmailでリンクを開いたときの体験）。
interface SeriesGroup {
  series: string;
  site: string;
  favorite: MangaReadFavorite | null;
  unread: MangaItem[];
  read: MangaItem[];
}

export default function BookshelfScreen({
  data,
  onCheck,
  onRefresh,
}: {
  data: ApiState;
  onCheck: (kind: "waiting" | "manga", id: string | number, checked: boolean) => void;
  onRefresh: () => void;
}) {
  const [undoItem, setUndoItem] = useState<MangaItem | null>(null);
  const [filter, setFilter] = useState("");
  const [newSeries, setNewSeries] = useState("");
  const [newSite, setNewSite] = useState("");
  const [notice, setNotice] = useState("");

  const groups = useMemo<SeriesGroup[]>(() => {
    const bySeries = new Map<string, SeriesGroup>();
    const ensure = (series: string): SeriesGroup => {
      let group = bySeries.get(series);
      if (!group) {
        group = { series, site: "", favorite: null, unread: [], read: [] };
        bySeries.set(series, group);
      }
      return group;
    };
    for (const fav of data.manga_read?.favorites ?? []) {
      const group = ensure(fav.series);
      group.favorite = fav;
      group.site = fav.site ?? "";
    }
    for (const item of data.manga) {
      const group = ensure(item.series || item.title);
      if (!group.site && item.app) group.site = item.app;
      (item.checked ? group.read : group.unread).push(item);
    }
    const all = [...bySeries.values()];
    // 未読がある作品 → 申告待ち → その他。同順位は作品名順。
    const rank = (g: SeriesGroup) =>
      g.unread.length ? 0 : g.favorite && !g.favorite.identified ? 1 : 2;
    all.sort((a, b) => rank(a) - rank(b) || a.series.localeCompare(b.series, "ja"));
    const query = filter.trim();
    return query
      ? all.filter((g) => g.series.includes(query) || g.site.includes(query))
      : all;
  }, [data, filter]);

  const unreadTotal = data.manga.filter((item) => !item.checked).length;
  const unknownTotal = data.manga_read?.unknown.length ?? 0;

  const markRead = (item: MangaItem) => {
    onCheck("manga", item.id, true);
    setUndoItem(item);
  };

  const addFavorite = async () => {
    const series = newSeries.trim();
    if (!series) return;
    try {
      await postFavorite("add", series, newSite.trim() || undefined);
      setNewSeries("");
      setNewSite("");
      setNotice(`追加しました：${series}`);
      onRefresh();
    } catch {
      setNotice("追加できませんでした");
    }
  };

  const removeFavorite = async (series: string) => {
    try {
      await postFavorite("remove", series);
      setNotice(`お気に入りから外しました：${series}`);
      onRefresh();
    } catch {
      setNotice("外せませんでした");
    }
  };

  const positionLabel = (group: SeriesGroup): string => {
    const fav = group.favorite;
    if (!fav) return "既読位置なし";
    if (!fav.identified) return "未特定（サイドバーで何話まで読んだか教えてください）";
    const source =
      fav.position_source === "declared"
        ? "申告"
        : fav.position_source === "home"
          ? "ホームで読んだ"
          : "走査で特定";
    return `${fav.position_episode}まで（${source}）`;
  };

  return (
    <Box>
      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        本棚（{groups.length}作品・未読{unreadTotal}話
        {unknownTotal ? `・申告待ち${unknownTotal}作品` : ""}）
      </Typography>
      <TextField
        size="small"
        fullWidth
        label="作品名・サイトで絞り込む"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        sx={{ mb: 2 }}
      />
      {!groups.length ? (
        <Typography color="text.secondary" sx={{ mb: 3 }}>
          作品がありません。下から追加できます。
        </Typography>
      ) : (
        <List disablePadding sx={{ mb: 3 }}>
          {groups.map((group) => (
            <ListItem
              key={group.series}
              disableGutters
              alignItems="flex-start"
              data-screen-title={group.series}
              sx={{ flexDirection: "column", alignItems: "stretch", py: 1,
                    borderBottom: 1, borderColor: "divider" }}
            >
              <Stack direction="row" spacing={1}
                     sx={{ flexWrap: "wrap" }}>
                <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                  {group.series}
                </Typography>
                {group.site && <Chip label={group.site} size="small" />}
                {group.unread.length > 0 && (
                  <Chip label={`未読${group.unread.length}話`} size="small"
                        color="primary" />
                )}
                {group.favorite && !group.favorite.identified && (
                  <Chip label="申告待ち" size="small" color="warning" />
                )}
                <Box sx={{ flex: 1 }} />
                {group.unread[0]?.url && (
                  <Button size="small" variant="contained"
                          href={group.unread[0].url}
                          onClick={() =>
                            logEvent("link_open", {
                              href: group.unread[0].url!.slice(0, 300),
                            })}>
                    読む（{group.unread[0].episode}）
                  </Button>
                )}
                <Button size="small" color="inherit"
                        onClick={() => removeFavorite(group.series)}>
                  外す
                </Button>
              </Stack>
              <Typography color="text.secondary" variant="body2">
                読んだ最新：{positionLabel(group)}
              </Typography>
              {group.unread.map((item) => (
                <Stack key={item.id} direction="row" spacing={1}
                       sx={{ mt: 0.5, flexWrap: "wrap", alignItems: "center" }}
                       data-screen-title={item.title || item.id}>
                  <Typography variant="body2">
                    {item.episode}
                    {item.subtitle ? ` ${item.subtitle}` : ""}
                  </Typography>
                  {item.url ? (
                    <Button size="small" variant="contained" href={item.url}
                            onClick={() =>
                              logEvent("link_open", { href: item.url!.slice(0, 300) })}>
                      読む
                    </Button>
                  ) : (
                    <Typography color="text.secondary" variant="body2">
                      リンクなし
                    </Typography>
                  )}
                  <Button size="small" variant="outlined"
                          onClick={() => markRead(item)}>
                    読んだ
                  </Button>
                </Stack>
              ))}
              {group.read.length > 0 && (
                <Typography color="text.secondary" variant="body2" sx={{ mt: 0.5 }}>
                  読んだ話：
                  {group.read.map((item) => item.episode).filter(Boolean).join("、")}
                </Typography>
              )}
            </ListItem>
          ))}
        </List>
      )}

      <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
        お気に入りに追加
      </Typography>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1} sx={{ mb: 3 }}>
        <TextField size="small" label="作品名" value={newSeries}
                   onChange={(e) => setNewSeries(e.target.value)} sx={{ flex: 2 }} />
        <TextField size="small" label="サイト名（例：ジャンプ＋）" value={newSite}
                   onChange={(e) => setNewSite(e.target.value)} sx={{ flex: 1 }} />
        <Button variant="contained" onClick={addFavorite} disabled={!newSeries.trim()}>
          追加
        </Button>
      </Stack>

      <Snackbar
        open={!!undoItem}
        autoHideDuration={8000}
        onClose={() => setUndoItem(null)}
        message={undoItem ? "読んだことにしました" : ""}
        action={
          <Button color="inherit" size="small"
                  onClick={() => {
                    if (undoItem) onCheck("manga", undoItem.id, false);
                    setUndoItem(null);
                  }}>
            取り消す
          </Button>
        }
      />
      <Snackbar
        open={!!notice}
        autoHideDuration={6000}
        onClose={() => setNotice("")}
        message={notice}
      />
    </Box>
  );
}
