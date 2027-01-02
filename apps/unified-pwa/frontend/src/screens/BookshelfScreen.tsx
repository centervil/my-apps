import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, ReactNode } from "react";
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
import CheckIcon from "@mui/icons-material/Check";
import ConfirmationNumberIcon from "@mui/icons-material/ConfirmationNumber";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutlined";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import IconButton from "@mui/material/IconButton";
import MenuBookIcon from "@mui/icons-material/MenuBook";
import ScheduleIcon from "@mui/icons-material/Schedule";
import StarsIcon from "@mui/icons-material/Stars";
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

// 作品カード（2027-01-02 本人指摘で再設計）。
// 全部改行するのではなく、コンパクトな1行に詰める。
// サイト名はカードに出さない（サイトの垣根を感じさせない。
// 購読中では複数サイトあるときだけ節見出しでまとめる）。
// 情報は文ではなく枠（チップ）とアイコンで示す。
// 話数は既読追従の確認用だったので、カードには出さず
// 詳細（展開時）に寄せる。
// カテゴリ混在の型（区切り記号で別カテゴリを1文に混ぜる）にも
// 戻らない。チップ1つ＝カテゴリ1つ。
// 操作はスワイプが主（左へ滑らせると「読んだ」「外す」が出る）。
// スワイプできない環境向けに、詳細内のボタンも代替として残す。
function SeriesThumb({ group }: { group: SeriesGroup }) {
  const sx = { width: 56, height: 42, borderRadius: 1.5, flexShrink: 0 } as const;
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
  fontWeight: 600, lineHeight: 1.3, whiteSpace: "nowrap",
  overflow: "hidden", textOverflow: "ellipsis",
} as const;
const cardMetaSx = { lineHeight: 1.45, overflowWrap: "anywhere" } as const;
const chipSx = { height: 22, "& .MuiChip-label": { px: 0.75, fontSize: 12 },
                 "& .MuiChip-icon": { fontSize: 14, ml: 0.5 } } as const;

interface SwipeAction {
  label: string;
  icon: ReactNode;
  color: string;
  onAction: () => void;
}

// 左スワイプで右側の操作を出す行。縦スクロールは妨げない
// （touch-action: pan-y）。開いたまま別の場所を触ると閉じる。
export function SwipeableRow({
  actions, children,
}: {
  actions: SwipeAction[];
  children: ReactNode;
}) {
  const width = actions.length * 76;
  const [offset, setOffset] = useState(0);
  const drag = useRef<{ startX: number; startOffset: number; moved: boolean } | null>(null);
  const surfaceRef = useRef<HTMLDivElement | null>(null);

  const onPointerDown = (e: ReactPointerEvent) => {
    drag.current = { startX: e.clientX, startOffset: offset, moved: false };
  };
  const onPointerMove = (e: ReactPointerEvent) => {
    if (!drag.current) return;
    const dx = e.clientX - drag.current.startX;
    if (Math.abs(dx) > 6) drag.current.moved = true;
    if (!drag.current.moved) return;
    setOffset(Math.max(-width, Math.min(0, drag.current.startOffset + dx)));
  };
  const onPointerUp = () => {
    if (!drag.current) return;
    const wasMoved = drag.current.moved;
    drag.current = null;
    setOffset((prev) => (prev < -width / 2 ? -width : 0));
    if (wasMoved) {
      // ドラッグ直後のクリックでリンクが開かないようにする。
      // 抑止はこの行の中だけに閉じる。
      const el = surfaceRef.current;
      if (el) {
        const block = (ev: Event) => { ev.preventDefault(); ev.stopPropagation(); };
        el.addEventListener("click", block, { capture: true, once: true });
        setTimeout(() => el.removeEventListener("click", block, true), 300);
      }
    }
  };

  return (
    <Box sx={{ position: "relative", overflow: "hidden" }}>
      <Box sx={{ position: "absolute", top: 0, right: 0, bottom: 0,
                 display: "flex" }} aria-hidden={offset === 0}>
        {actions.map((action) => (
          <Box key={action.label} component="button" type="button"
               aria-label={action.label}
               onClick={() => { setOffset(0); action.onAction(); }}
               sx={{ width: 76, border: 0, cursor: "pointer",
                     bgcolor: action.color, color: "#fff",
                     display: "flex", flexDirection: "column",
                     alignItems: "center", justifyContent: "center",
                     gap: 0.25, fontSize: 12 }}>
            {action.icon}
            {action.label}
          </Box>
        ))}
      </Box>
      <Box
        ref={surfaceRef}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        sx={{ position: "relative", bgcolor: "background.paper",
              transform: `translateX(${offset}px)`,
              transition: drag.current ? "none" : "transform 160ms ease",
              touchAction: "pan-y" }}
      >
        {children}
      </Box>
    </Box>
  );
}

// 次の話の消費条件チップの色はマガポケの話アイコンに合わせる
// （2027-01-03 本人注文。実色はマガポケWebのCSSで確認:
// 無料 #0c3494 / 作品チケット #ff7600 / ポイント #33c528）。
const CONDITION_COLORS = {
  free: "#0c3494",
  ticket: "#ff7600",
  point: "#33c528",
} as const;

function conditionChipSx(color: string) {
  return {
    ...chipSx,
    bgcolor: color,
    color: "#fff",
    "& .MuiChip-icon": { fontSize: 14, ml: 0.5, color: "#fff" },
  };
}

// 消費条件・更新曜日のチップ。文ではなく枠とアイコンで示す。
// 消費条件は「次の話が何で読めるか」で、未読があるときも出す
// （いま読める側でも無料／チケットの区別が見えるように）。
function ConditionChips({ group }: { group: SeriesGroup }) {
  const fav = group.favorite;
  const chips: ReactNode[] = [];
  if (group.unread.some((item) => item.is_new)) {
    chips.push(<Chip key="new" label="新着" size="small" color="primary" sx={chipSx} />);
  }
  if (group.unread.length > 0) {
    chips.push(
      <Chip key="unread" icon={<MenuBookIcon />} size="small" variant="outlined"
            label={`未読${group.unread.length}`} sx={chipSx} />,
    );
  }
  if (fav?.next_episode && fav.next_kind === "ticket") {
    chips.push(
      <Chip key="ticket" icon={<ConfirmationNumberIcon />} size="small"
            label="チケット" sx={conditionChipSx(CONDITION_COLORS.ticket)} />,
    );
  } else if (fav?.next_episode && fav.next_kind === "point") {
    chips.push(
      <Chip key="point" icon={<StarsIcon />} size="small"
            label={`${fav.next_point ?? ""}pt`}
            sx={conditionChipSx(CONDITION_COLORS.point)} />,
    );
  } else if (fav?.next_episode && fav.next_kind === "free") {
    chips.push(
      <Chip key="free" label="無料" size="small"
            sx={conditionChipSx(CONDITION_COLORS.free)} />,
    );
  }
  if (fav?.free_update_text) {
    // 「毎週金曜」→「金曜」。曜日だけを枠で示す。
    const weekday = fav.free_update_text.replace(/^毎週/, "");
    chips.push(
      <Chip key="weekday" icon={<ScheduleIcon />} size="small" variant="outlined"
            label={weekday} sx={chipSx} />,
    );
  }
  if (fav && !fav.identified) {
    chips.push(<Chip key="unknown" label="申告待ち" size="small" color="warning" sx={chipSx} />);
  }
  if (!chips.length) return null;
  return (
    <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5, mt: 0.5 }}>
      {chips}
    </Box>
  );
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
    const episodes: PendingRead["episodes"] = group.unread
      .filter((item) => item.episode)
      .map((item) => ({ episode: item.episode as string, url: item.url, id: String(item.id) }));
    if (!episodes.length) {
      // 未読カードが無い作品（次の話がポイント消費等で「いま読める」に
      // 出ない場合。2027-01-03 本人指摘: 川柳少女）も、購読中から開いて
      // ポイントで先を読んだら同じ帯で記録できるよう、次の話を候補に
      // する。次の話が分からなければ既読位置の次を生成する。
      const next = group.favorite?.next_episode
        || (group.favorite?.position_episode
          ? nextEpisodeLabels(group.favorite.position_episode, 1)[0]
          : undefined);
      if (next) episodes.push({ episode: next });
    }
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

  // 詳細（既読追従の確認用）は展開したときだけ出す。
  const [detailOpen, setDetailOpen] = useState<Set<string>>(new Set());
  const toggleDetail = (series: string) =>
    setDetailOpen((prev) => {
      const next = new Set(prev);
      if (next.has(series)) next.delete(series);
      else next.add(series);
      return next;
    });

  const renderDetail = (group: SeriesGroup) => {
    if (!detailOpen.has(group.series)) return null;
    const fav = group.favorite;
    return (
      <Box sx={{ pl: "68px", pr: 1, pb: 1 }}>
        <Typography color="text.secondary" variant="body2" sx={cardMetaSx}>
          読んだ最新：{positionLabel(group)}
        </Typography>
        {group.unread[0]?.episode && (
          <Typography color="text.secondary" variant="body2" sx={cardMetaSx}>
            次：{group.unread[0].episode}
          </Typography>
        )}
        {group.unread.length === 0 && fav?.next_episode && (
          <Typography color="text.secondary" variant="body2" sx={cardMetaSx}>
            次：{fav.next_episode}
          </Typography>
        )}
        {group.site && (
          <Typography color="text.secondary" variant="body2" sx={cardMetaSx}>
            サイト：{group.site}
          </Typography>
        )}
        <Box sx={{ display: "flex", gap: 1, mt: 0.75, flexWrap: "wrap" }}>
          {group.unread.length > 0 && (
            <Button size="small" variant="outlined"
                    onClick={() => markRead(group.unread[0])}>
              読んだ
            </Button>
          )}
          <Button size="small" color="inherit"
                  onClick={() => removeFavorite(group.series)}>
            お気に入りから外す
          </Button>
        </Box>
      </Box>
    );
  };

  // コンパクトな1行カード。操作はスワイプ、詳細は展開ボタン。
  const renderCard = (group: SeriesGroup, readHref: string) => (
    <SwipeableRow
      actions={[
        ...(group.unread.length > 0
          ? [{ label: "読んだ", icon: <CheckIcon />, color: "success.main",
               onAction: () => markRead(group.unread[0]) }]
          : []),
        { label: "外す", icon: <DeleteOutlineIcon />, color: "error.main",
          onAction: () => removeFavorite(group.series) },
      ]}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, py: 0.75 }}>
        <SeriesThumb group={group} />
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography variant="body1" sx={cardTitleSx}>
            {group.series}
          </Typography>
          <ConditionChips group={group} />
        </Box>
        <Button size="small" variant="contained"
                disabled={!readHref}
                href={readHref || undefined}
                onClick={() => openEpisode(group, readHref)}>
          読む
        </Button>
        <IconButton size="small" aria-label={`${group.series}の詳細`}
                    aria-expanded={detailOpen.has(group.series)}
                    onClick={() => toggleDetail(group.series)}
                    sx={{ transform: detailOpen.has(group.series)
                            ? "rotate(180deg)" : "none",
                          transition: "transform 160ms ease" }}>
          <ExpandMoreIcon />
        </IconButton>
      </Box>
      {renderDetail(group)}
    </SwipeableRow>
  );

  return (
    <Box>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 1,
                 flexWrap: "wrap" }}>
        <Typography variant="h6" component="h2">
          本棚
        </Typography>
        <Chip label={`${groups.length}作品`} size="small" variant="outlined" sx={chipSx} />
        <Chip label={`未読${unreadTotal}話`} size="small" variant="outlined" sx={chipSx} />
        {unknownTotal > 0 && (
          <Chip label={`申告待ち${unknownTotal}作品`} size="small"
                color="warning" sx={chipSx} />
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
            {groups.filter((g) => g.unread.length > 0).map((group) => (
              <ListItem
                key={group.series}
                disableGutters
                data-screen-title={group.series}
                sx={{ flexDirection: "column", alignItems: "stretch",
                      py: 0, borderBottom: 1, borderColor: "divider" }}
              >
                {renderCard(group, group.unread[0]?.url ?? "")}
              </ListItem>
            ))}
          </List>
        )
      ) : (
      <>
      <TextField
        size="small"
        fullWidth
        label="作品名で絞り込む"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        sx={{ mb: 2 }}
      />
      {!groups.length ? (
        <Typography color="text.secondary" sx={{ mb: 3 }}>
          作品がありません。下から追加できます。
        </Typography>
      ) : (
        <Box sx={{ mb: 3 }}>
          {(() => {
            // サイト名はカードに出さない。複数サイトあるときだけ
            // 節見出しでまとめる（1サイトなら垣根を見せない）。
            const sites = [...new Set(groups.map((g) => g.site).filter(Boolean))];
            const sections = sites.length > 1
              ? sites.map((site) => ({
                  site,
                  items: groups.filter((g) => g.site === site),
                })).concat(
                  groups.some((g) => !g.site)
                    ? [{ site: "その他", items: groups.filter((g) => !g.site) }]
                    : [],
                )
              : [{ site: "", items: groups }];
            return sections.map((section) => (
              <Box key={section.site || "all"}>
                {section.site && (
                  <Typography variant="subtitle2" color="text.secondary"
                              sx={{ mt: 2, mb: 0.5 }}>
                    {section.site}
                  </Typography>
                )}
                <List disablePadding>
                  {section.items.map((group) => (
                    <ListItem
                      key={group.series}
                      disableGutters
                      data-screen-title={group.series}
                      sx={{ flexDirection: "column", alignItems: "stretch",
                            py: 0, borderBottom: 1, borderColor: "divider" }}
                    >
                      {renderCard(group, group.readUrl)}
                    </ListItem>
                  ))}
                </List>
              </Box>
            ));
          })()}
        </Box>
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
