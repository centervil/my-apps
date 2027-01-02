import { useCallback, useEffect, useMemo, useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import Snackbar from "@mui/material/Snackbar";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import { logEvent } from "../activity";
import { postFavorite } from "../api";
import { enqueueOutbox, flushOutbox } from "../outbox";
import type { ApiState, MangaItem, MangaReadFavorite } from "../types";

// 本棚タブは2つのビュー（2027-01-01 本人要望で情報設計を一体で見直し）。
// 「いま読める」: 未読の作品とその話の一覧。開いてすぐ読めるものが主役。
// 「購読中」: 購読している全作品の俯瞰。サムネイル付きの狭い行で、
// 未読が無くても「読む」（作品ページ）があり、お気に入りの追加・削除もここ。
// 読んだ話の一覧は出さない。同じ作品の複数未読はまとめて展開できる。
// 既読位置の正はホーム側（ホームで読んだ最新・本人の申告）。
// 未特定の作品は「申告待ち」と出し、サイドバーで申告してもらう。
//
// リンクは target=_blank にしない。インストール済みPWAで同一ウィンドウ
// 遷移すると、ChromeがPWAの上にCustom Tab的なブラウザバーを出して開き、
// ✕でアプリへ戻れる（Gmailでリンクを開いたときの体験）。
// 「読む」で開いて戻ったときの範囲マーク（2027-01-02 本人決定）。
// リンクはホームの既読記録から作るので、記録が進まなければリンクも
// 進まない。開いた時刻と未読話の一覧を端末に残し、戻ってきたら
// 「△話まで読んだ」を1タップで記録できる帯を出す。複数話読んでも
// 1回で済む。すぐ戻った場合（誤タップ等）は帯を出さない。
// 将来のアプリ版では、WebViewの遷移観測がこの記録を自動で進める
// （差し替え点は話ページの開き方だけ）。
const PENDING_READ_KEY = "unified-pwa-pending-read";
const PENDING_READ_MIN_MS = 60_000;

interface PendingRead {
  series: string;
  episodes: { episode: string; url?: string; id?: string }[];
  prevEpisode: string | null;
  openedAt: number;
}

function loadPendingRead(): PendingRead | null {
  try {
    const raw = localStorage.getItem(PENDING_READ_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PendingRead;
    if (!parsed.series || !Array.isArray(parsed.episodes) || !parsed.episodes.length) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

// 表示されていた未読話の先まで読んだ場合（ポイント先読み等）の
// 選択肢を、最後の話ラベルから生成する（2027-01-02 本人指摘）。
// 合併話（第151句／第152句）は大きい方を起点に単話で数える。
// それ以外は最後の数字を増やす（#332→#333、第40回(2)→第40回(3)）。
// 数字が無いラベルは生成できないので空を返し、自由入力に任せる。
export function nextEpisodeLabels(lastEpisode: string, count = 5): string[] {
  const merged = lastEpisode.match(/^(.*?)(\d+)([^\d／/]*?)[／/](?:[^\d]*?)(\d+)(.*)$/);
  if (merged) {
    const [, prefix, , , max, suffix] = merged;
    const base = Number(max);
    return Array.from({ length: count }, (_, i) =>
      `${prefix}${base + i + 1}${suffix}`);
  }
  const numbers = [...lastEpisode.matchAll(/\d+/g)];
  if (!numbers.length) return [];
  const last = numbers[numbers.length - 1];
  const start = last.index ?? 0;
  const base = Number(last[0]);
  return Array.from({ length: count }, (_, i) =>
    lastEpisode.slice(0, start) + String(base + i + 1) +
    lastEpisode.slice(start + last[0].length));
}

function savePendingRead(pending: PendingRead | null) {
  try {
    if (pending) localStorage.setItem(PENDING_READ_KEY, JSON.stringify(pending));
    else localStorage.removeItem(PENDING_READ_KEY);
  } catch {
    // 端末に残せなくても読書自体は妨げない
  }
}

interface SeriesGroup {
  series: string;
  site: string;
  favorite: MangaReadFavorite | null;
  unread: MangaItem[];
  read: MangaItem[];
  thumb: string;
  // 「読む」の遷移先。未読があればその先頭話、無ければ読んだ最新話、
  // それも分からなければ作品ページ（2027-01-01 本人要望: 作品ページは
  // 第1話から始まるので、読んだ最新話へ直接飛ぶ）。
  readUrl: string;
  seriesUrl: string;
  positionUrl: string;
}

// 作品カード（2027-01-02 本人指摘でスマホ表示を作り替え）。
// Material Design のリスト／カード型に沿い、横方向へ細かく分割しない。
// 上段はサムネイル＋作品名・情報（折り返して全部読める）、
// 下段は操作ボタンだけの行にする。「読む（第二百四十話）」のような
// 長いボタンは場所を取るので、ボタンは「読む」だけにして話数は
// 情報側に出す。
// 情報はカテゴリごとに行を分ける。「・」等の区切りで既読位置・
// サイト・次話・消費条件・更新曜日を1文に混ぜない
// （2027-01-02 本人指摘。判定基準は my-environment のQA憲章2.2）。
function SeriesThumb({ group }: { group: SeriesGroup }) {
  const sx = { width: 72, height: 54, borderRadius: 1.5, flexShrink: 0 } as const;
  return group.thumb ? (
    <Box component="img" src={group.thumb} alt=""
         sx={{ ...sx, objectFit: "cover" }} />
  ) : (
    <Box sx={{ ...sx, display: "flex", alignItems: "center",
               justifyContent: "center", bgcolor: "action.hover",
               color: "text.secondary", fontWeight: 600 }}>
      {group.series.slice(0, 1)}
    </Box>
  );
}

const cardTitleSx = {
  fontWeight: 600, lineHeight: 1.35, overflowWrap: "anywhere",
} as const;
const cardMetaSx = { lineHeight: 1.45, overflowWrap: "anywhere" } as const;
const cardActionsSx = {
  display: "flex", alignItems: "center", gap: 1, mt: 0.75,
} as const;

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
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [view, setView] = useState<"readable" | "subscribed">(
    () => (data.manga.some((item) => !item.checked) ? "readable" : "subscribed"),
  );

  // 範囲マーク直後に消すカード。送信失敗でも復活させない。
  const [localHidden, setLocalHidden] = useState<Set<string>>(new Set());
  const groups = useMemo<SeriesGroup[]>(() => {
    const bySeries = new Map<string, SeriesGroup>();
    const ensure = (series: string): SeriesGroup => {
      let group = bySeries.get(series);
      if (!group) {
        group = { series, site: "", favorite: null, unread: [], read: [],
                  thumb: "", readUrl: "",
                  seriesUrl: "", positionUrl: "" };
        bySeries.set(series, group);
      }
      return group;
    };
    for (const fav of data.manga_read?.favorites ?? []) {
      const group = ensure(fav.series);
      group.favorite = fav;
      group.site = fav.site ?? "";
      if (fav.thumb) group.thumb = fav.thumb;
      if (fav.url) group.seriesUrl = fav.url;
      if (fav.position_url) group.positionUrl = fav.position_url;
    }
    for (const item of data.manga) {
      const group = ensure(item.series || item.title);
      if (!group.site && item.app) group.site = item.app;
      if (!group.thumb && item.thumb) group.thumb = item.thumb;
      (item.checked || localHidden.has(String(item.id)) ? group.read : group.unread).push(item);
    }
    for (const group of bySeries.values()) {
      const first = group.unread[0];
      if (first?.url) {
        group.readUrl = first.url;
      } else {
        const latest = group.read[group.read.length - 1];
        group.readUrl = group.positionUrl || latest?.url || group.seriesUrl;
      }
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
  }, [data, filter, localHidden]);

  const unreadTotal = data.manga.filter((item) => !item.checked).length;
  const unknownTotal = data.manga_read?.unknown.length ?? 0;

  const markRead = (item: MangaItem) => {
    onCheck("manga", item.id, true);
    setUndoItem(item);
  };

  const [pendingRead, setPendingRead] = useState<PendingRead | null>(null);
  const [showFurther, setShowFurther] = useState(false);
  const [furtherText, setFurtherText] = useState("");
  const [rangeUndo, setRangeUndo] = useState<PendingRead | null>(null);

  // 戻ってきたら帯を出す。開いてから60秒未満で戻ったものは捨てる。
  const checkPendingRead = useCallback(() => {
    const pending = loadPendingRead();
    if (!pending) return;
    if (Date.now() - pending.openedAt < PENDING_READ_MIN_MS) {
      savePendingRead(null);
      return;
    }
    setPendingRead(pending);
  }, []);

  useEffect(() => {
    checkPendingRead();
    const onVisibility = () => {
      if (!document.hidden) checkPendingRead();
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("focus", checkPendingRead);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("focus", checkPendingRead);
    };
  }, [checkPendingRead]);

  const openEpisode = (group: SeriesGroup, href: string) => {
    logEvent("link_open", { href: href.slice(0, 300) });
    const episodes = group.unread
      .filter((item) => item.episode)
      .map((item) => ({ episode: item.episode as string, url: item.url, id: String(item.id) }));
    if (episodes.length) {
      savePendingRead({
        series: group.series,
        episodes,
        prevEpisode: group.favorite?.position_episode ?? null,
        openedAt: Date.now(),
      });
    }
  };

  const rangeSending = false;

  // 帯の記録も未送信キューへ。押したら帯とカードは即座に消え、
  // 送信に失敗しても復活しない。通信が戻れば自動再送される。
  const applyRangeMark = (episode: string, url?: string) => {
    if (!pendingRead) return;
    const pending = pendingRead;
    const upto = pending.episodes.findIndex((e) => e.episode === episode);
    const hideIds = pending.episodes
      .slice(0, upto >= 0 ? upto + 1 : pending.episodes.length)
      .map((e) => e.id)
      .filter((id): id is string => !!id);
    enqueueOutbox({
      type: "read-position",
      series: pending.series,
      episode,
      url,
      hideIds,
    });
    setLocalHidden((prev) => new Set([...prev, ...hideIds]));
    setPendingRead(null);
    setShowFurther(false);
    setFurtherText("");
    savePendingRead(null);
    setRangeUndo({ ...pending, episodes: pending.episodes.slice(0, hideIds.length) });
    setNotice(`${pending.series}は${episode}まで読んだことにしました`);
    void flushOutbox().then((sent) => {
      if (sent > 0) onRefresh();
    });
  };

  const undoRangeMark = () => {
    if (!rangeUndo) return;
    const pending = rangeUndo;
    setRangeUndo(null);
    const showIds = pending.episodes
      .map((e) => e.id)
      .filter((id): id is string => !!id);
    // 初回記録（prevEpisodeなし）は未特定へ戻す。
    enqueueOutbox(
      pending.prevEpisode
        ? { type: "read-position", series: pending.series, episode: pending.prevEpisode, showIds }
        : { type: "read-position", series: pending.series, clear: true, showIds },
    );
    setLocalHidden((prev) => {
      const next = new Set(prev);
      for (const id of showIds) next.delete(id);
      return next;
    });
    setNotice("記録を戻しました");
    void flushOutbox().then((sent) => {
      if (sent > 0) onRefresh();
    });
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
    // 出典（走査/ホーム/申告）は内部の区別なので画面には出さない
    // （2027-01-01 本人要望）。
    return `${fav.position_episode}まで`;
  };

  return (
    <Box>
      <Typography variant="h6" component="h2">
        本棚
      </Typography>
      <Box sx={{ mb: 1 }}>
        <Typography color="text.secondary" variant="body2">
          {groups.length}作品
        </Typography>
        <Typography color="text.secondary" variant="body2">
          未読{unreadTotal}話
        </Typography>
        {unknownTotal > 0 && (
          <Typography color="text.secondary" variant="body2">
            申告待ち{unknownTotal}作品
          </Typography>
        )}
      </Box>
      {pendingRead && (
        <Alert severity="info" sx={{ mb: 2 }}
               onClose={() => { setPendingRead(null); savePendingRead(null); }}>
          <Typography variant="body2" sx={{ mb: 1 }}>
            {pendingRead.series}はどこまで読みましたか
          </Typography>
          {/* gap方式で折り返す。Stackのspacing（margin方式）は
              折り返し時に行が重なるため使わない。 */}
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
            {pendingRead.episodes.map(({ episode, url }) => (
              <Button key={episode} size="small" variant="contained"
                      disabled={rangeSending}
                      onClick={() => applyRangeMark(episode, url)}>
                {rangeSending ? "記録中…" : `${episode}まで読んだ`}
              </Button>
            ))}
            <Button size="small" variant="outlined" disabled={rangeSending}
                    aria-expanded={showFurther}
                    onClick={() => setShowFurther((v) => !v)}>
              さらに先まで読んだ
            </Button>
            <Button size="small" color="inherit" disabled={rangeSending}
                    onClick={() => { setPendingRead(null); savePendingRead(null); }}>
              読んでない
            </Button>
          </Box>
          {showFurther && (
            <Box sx={{ mt: 1 }}>
              <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
                {nextEpisodeLabels(
                  pendingRead.episodes[pendingRead.episodes.length - 1].episode,
                ).map((episode) => (
                  <Button key={episode} size="small" variant="contained"
                          disabled={rangeSending}
                          onClick={() => applyRangeMark(episode)}>
                    {episode}まで読んだ
                  </Button>
                ))}
              </Box>
              <Stack direction="row" spacing={1} sx={{ mt: 1, alignItems: "center" }}>
                <TextField size="small" label="話数を直接入力（例：第160句）"
                           value={furtherText}
                           onChange={(e) => setFurtherText(e.target.value)}
                           sx={{ flex: 1, maxWidth: 280 }} />
                <Button size="small" variant="contained"
                        disabled={rangeSending || !furtherText.trim()}
                        onClick={() => applyRangeMark(furtherText.trim())}>
                  記録する
                </Button>
              </Stack>
            </Box>
          )}
        </Alert>
      )}
      <ToggleButtonGroup
        size="small" exclusive value={view} sx={{ mb: 2 }}
        onChange={(_, next) => { if (next) setView(next); }}
        aria-label="本棚の表示切り替え"
      >
        <ToggleButton value="readable">
          いま読める{unreadTotal ? `（${unreadTotal}話）` : ""}
        </ToggleButton>
        <ToggleButton value="subscribed">
          購読中（{groups.length}作品）
        </ToggleButton>
      </ToggleButtonGroup>
      {view === "readable" ? (
        unreadTotal === 0 ? (
          <Typography color="text.secondary" sx={{ mb: 3 }}>
            いま読める未読話はありません。購読中の作品は「購読中」から開けます。
          </Typography>
        ) : (
          <List disablePadding sx={{ mb: 3 }}>
            {groups.filter((g) => g.unread.length > 0).map((group) => {
              const isOpen = expanded.has(group.series);
              const shown = isOpen ? group.unread : group.unread.slice(0, 1);
              return (
                <ListItem
                  key={group.series}
                  disableGutters
                  data-screen-title={group.series}
                  sx={{ flexDirection: "column", alignItems: "stretch",
                        py: 1, borderBottom: 1, borderColor: "divider" }}
                >
                  {shown.map((item) => (
                    <Box key={item.id} sx={{ py: 0.5 }}
                         data-screen-title={item.title || item.id}>
                      <Stack direction="row" spacing={1.5}
                             sx={{ alignItems: "flex-start" }}>
                        <SeriesThumb group={group} />
                        <Box sx={{ flex: 1, minWidth: 0 }}>
                          <Typography variant="body1" sx={cardTitleSx}>
                            {group.series}
                          </Typography>
                          <Typography color="text.secondary" variant="body2"
                                      sx={cardMetaSx}>
                            {item.episode}
                            {item.subtitle ? ` ${item.subtitle}` : ""}
                            {item.is_new && (
                              <Chip label="新着" size="small" color="primary"
                                    sx={{ ml: 1, verticalAlign: "middle" }} />
                            )}
                          </Typography>
                          {group.site && (
                            <Typography color="text.secondary" variant="body2"
                                        sx={cardMetaSx}>
                              {group.site}
                            </Typography>
                          )}
                        </Box>
                      </Stack>
                      <Box sx={cardActionsSx}>
                        <Button size="small" variant="outlined"
                                onClick={() => markRead(item)}>
                          読んだ
                        </Button>
                        <Box sx={{ flex: 1 }} />
                        <Button size="small" variant="contained"
                                disabled={!item.url}
                                href={item.url || undefined}
                                onClick={() => openEpisode(group, item.url ?? "")}>
                          読む
                        </Button>
                      </Box>
                    </Box>
                  ))}
                  {group.unread.length > 1 && (
                    <Box>
                      <Button size="small" color="inherit"
                              aria-expanded={isOpen}
                              onClick={() => setExpanded((prev) => {
                                const next = new Set(prev);
                                if (next.has(group.series)) next.delete(group.series);
                                else next.add(group.series);
                                return next;
                              })}>
                        {isOpen
                          ? "閉じる"
                          : `他${group.unread.length - 1}話も表示`}
                      </Button>
                    </Box>
                  )}
                </ListItem>
              );
            })}
          </List>
        )
      ) : (
      <>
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
          {groups.map((group) => {
            const isOpen = expanded.has(group.series);
            return (
            <ListItem
              key={group.series}
              disableGutters
              alignItems="flex-start"
              data-screen-title={group.series}
              sx={{ flexDirection: "column", alignItems: "stretch", py: 1,
                    borderBottom: 1, borderColor: "divider" }}
            >
              <Stack direction="row" spacing={1.5}
                     sx={{ alignItems: "flex-start" }}>
                <SeriesThumb group={group} />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography variant="body1" sx={cardTitleSx}>
                    {group.series}
                  </Typography>
                  <Typography color="text.secondary" variant="body2"
                              sx={cardMetaSx}>
                    読んだ最新：{positionLabel(group)}
                  </Typography>
                  {group.site && (
                    <Typography color="text.secondary" variant="body2"
                                sx={cardMetaSx}>
                      サイト：{group.site}
                    </Typography>
                  )}
                  {group.unread.length > 0 ? (
                    <Typography color="text.secondary" variant="body2"
                                sx={cardMetaSx}>
                      未読{group.unread.length}話
                    </Typography>
                  ) : null}
                  {group.unread.length > 0 && group.unread[0].episode && (
                    <Typography color="text.secondary" variant="body2"
                                sx={cardMetaSx}>
                      次は{group.unread[0].episode}
                    </Typography>
                  )}
                  {group.unread.length === 0 && group.favorite?.next_episode && (
                    <Typography color="text.secondary" variant="body2"
                                sx={cardMetaSx}>
                      次は{group.favorite.next_episode}
                    </Typography>
                  )}
                  {group.unread.length === 0 && group.favorite?.next_episode &&
                    group.favorite.next_kind === "ticket" && (
                    <Typography color="text.secondary" variant="body2"
                                sx={cardMetaSx}>
                      チケットで読める
                    </Typography>
                  )}
                  {group.unread.length === 0 && group.favorite?.next_episode &&
                    group.favorite.next_kind === "point" && (
                    <Typography color="text.secondary" variant="body2"
                                sx={cardMetaSx}>
                      ポイント{group.favorite.next_point ?? ""}
                    </Typography>
                  )}
                  {group.unread.length === 0 && group.favorite?.next_episode &&
                    group.favorite.free_update_text && (
                    <Typography color="text.secondary" variant="body2"
                                sx={cardMetaSx}>
                      無料話更新：{group.favorite.free_update_text}
                    </Typography>
                  )}
                  {group.favorite && !group.favorite.identified && (
                    <Chip label="申告待ち" size="small" color="warning"
                          sx={{ mt: 0.5 }} />
                  )}
                </Box>
              </Stack>
              {/* 操作は下段に分ける。「読む」は作品に1つ。
                  未読→読んだ最新話→作品ページの順。話数は情報側に出す。 */}
              <Box sx={cardActionsSx}>
                <Button size="small" color="inherit"
                        onClick={() => removeFavorite(group.series)}>
                  外す
                </Button>
                <Box sx={{ flex: 1 }} />
                <Button size="small" variant="contained"
                        disabled={!group.readUrl}
                        href={group.readUrl || undefined}
                        onClick={() => openEpisode(group, group.readUrl)}>
                  読む
                </Button>
              </Box>
              {group.unread.length > 0 && (
                <Box>
                  <Button size="small" color="inherit"
                          aria-expanded={isOpen}
                          onClick={() => setExpanded((prev) => {
                            const next = new Set(prev);
                            if (next.has(group.series)) next.delete(group.series);
                            else next.add(group.series);
                            return next;
                          })}>
                    {isOpen ? "未読話を閉じる" : `未読${group.unread.length}話を表示`}
                  </Button>
                  {isOpen && group.unread.map((item) => (
                    <Stack key={item.id} direction="row" spacing={1} useFlexGap
                           sx={{ mt: 0.25, flexWrap: "wrap", alignItems: "center" }}
                           data-screen-title={item.title || item.id}>
                      <Typography variant="body2">
                        {item.episode}
                        {item.subtitle ? ` ${item.subtitle}` : ""}
                      </Typography>
                      {!item.url && (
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
                </Box>
              )}
            </ListItem>
            );
          })}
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

      </>
      )}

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
        autoHideDuration={8000}
        onClose={() => { setNotice(""); setRangeUndo(null); }}
        message={notice}
        action={rangeUndo ? (
          <Button color="inherit" size="small" onClick={undoRangeMark}>
            取り消す
          </Button>
        ) : undefined}
      />
    </Box>
  );
}
