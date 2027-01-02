import { useCallback, useEffect, useRef, useState } from "react";
import Alert from "@mui/material/Alert";
import Badge from "@mui/material/Badge";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Snackbar from "@mui/material/Snackbar";
import Stack from "@mui/material/Stack";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Typography from "@mui/material/Typography";
import useMediaQuery from "@mui/material/useMediaQuery";
import { useTheme } from "@mui/material/styles";
import ChatPanel from "./components/ChatPanel";
import BookshelfScreen from "./screens/BookshelfScreen";
import StatusScreen, { type OpsFilter } from "./screens/StatusScreen";
import TodayScreen from "./screens/TodayScreen";
import WaitingScreen from "./screens/WaitingScreen";
import { fetchState } from "./api";
import { applyOutbox, enqueueOutbox, flushOutbox } from "./outbox";
import {
  buildScreenState,
  flushActivity,
  logEvent,
  pushScreenState,
  setActivityTab,
} from "./activity";
import type { ApiState, TabKey } from "./types";
import { TAB_LABELS } from "./types";

const TAB_KEYS: TabKey[] = ["morning", "manga", "waiting", "ops"];

function rowKey(kind: "waiting" | "manga", row: { number?: number; id?: string }): string | number {
  return kind === "waiting" ? (row.number as number) : (row.id as string);
}

export default function App() {
  const theme = useTheme();
  const narrow = useMediaQuery(theme.breakpoints.down("md"));
  const [tab, setTab] = useState<TabKey>("morning");
  const [data, setData] = useState<ApiState | null>(null);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  // Default to what needs attention, not the full registry: "all" led with
  // weeks-old items and read as current state (2026-12-31 feedback).
  const [opsFilter, setOpsFilter] = useState<OpsFilter>("attention");
  const [sheetOpen, setSheetOpen] = useState(false);
  const dataRef = useRef<ApiState | null>(null);
  dataRef.current = data;
  const tabRef = useRef(tab);
  tabRef.current = tab;
  const sheetOpenRef = useRef(sheetOpen);
  sheetOpenRef.current = sheetOpen;

  const pushState = useCallback(() => {
    pushScreenState(buildScreenState(tabRef.current, dataRef.current, sheetOpenRef.current));
  }, []);

  const refreshRef = useRef<() => Promise<void>>(async () => {});
  const refresh = useCallback(async () => {
    try {
      const next = await fetchState();
      // Installed PWAs can resume an old page without navigation, so old
      // code kept running and never sent activity/screen state. If the
      // server has a newer client, reload once to pick it up.
      if (next.app_version && next.app_version !== __APP_VERSION__) {
        const key = "upwa-reloaded-for-" + next.app_version;
        if (!sessionStorage.getItem(key)) {
          sessionStorage.setItem(key, "1");
          window.location.reload();
          return;
        }
      }
      // 未送信の記録を重ねる。押したものが再取得で復活しない。
      setData(applyOutbox(next));
      setLoadError("");
      // 未送信が送れたら、サーバー側の派生表示を取り直す。
      void flushOutbox().then((sent) => {
        if (sent > 0) void refreshRef.current();
      });
    } catch {
      setLoadError("状態を取得できませんでした。次の更新で再試行します。");
    }
  }, []);
  refreshRef.current = refresh;

  useEffect(() => {
    refresh().then(() => {
      logEvent("app_open", {});
      pushState();
    });
    const stateTimer = window.setInterval(refresh, 60000);
    // 未送信の記録は短い間隔と通信復帰で再送する。
    const outboxTimer = window.setInterval(() => {
      void flushOutbox().then((sent) => {
        if (sent > 0) void refresh();
      });
    }, 15000);
    const onOnline = () => {
      void flushOutbox().then((sent) => {
        if (sent > 0) void refresh();
      });
    };
    window.addEventListener("online", onOnline);
    const screenTimer = window.setInterval(pushState, 60000);
    const onVisibility = () => {
      logEvent("visibility", { hidden: document.hidden });
      if (document.hidden) {
        flushActivity(true);
        pushState();
      } else {
        refresh();
      }
    };
    const onPageHide = () => flushActivity(true);
    const onFocus = () => refresh();
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", onPageHide);
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(stateTimer);
      window.clearInterval(outboxTimer);
      window.removeEventListener("online", onOnline);
      window.clearInterval(screenTimer);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pagehide", onPageHide);
      window.removeEventListener("focus", onFocus);
    };
  }, [refresh, pushState]);

  const changeTab = (next: TabKey) => {
    if (next === tab) return;
    logEvent("tab_switch", { from: tab, to: next });
    setActivityTab(next);
    setTab(next);
    requestAnimationFrame(pushState);
  };

  const handleCheck = async (
    kind: "waiting" | "manga",
    id: string | number,
    checked: boolean,
  ) => {
    if (!data) return;
    const source = kind === "waiting" ? data.waiting : data.manga;
    const item = source.find(
      (row) => String(rowKey(kind, row)) === String(id),
    );
    if (!item) return;
    const apply = (value: boolean) =>
      setData((prev) => {
        if (!prev) return prev;
        const rows = kind === "waiting" ? prev.waiting : prev.manga;
        const updated = rows.map((row) =>
          String(rowKey(kind, row)) === String(id)
            ? { ...row, checked: value }
            : row,
        );
        return kind === "waiting"
          ? { ...prev, waiting: updated as ApiState["waiting"] }
          : { ...prev, manga: updated as ApiState["manga"] };
      });
    apply(checked);
    logEvent("check_toggle", {
      kind,
      id: String(id),
      checked,
      title: (item.title || "").slice(0, 200),
    });
    // 送信に失敗しても表示は戻さない。未送信として端末に残し自動再送する。
    enqueueOutbox({ type: "check", kind, id, checked });
    void flushOutbox();
  };

  const approval = data?.overnight.approval.length ?? 0;
  const waitingPending = data?.waiting.filter((item) => !item.checked).length ?? 0;
  const mangaPending = data?.manga.filter((item) => !item.checked).length ?? 0;
  const badges: Partial<Record<TabKey, number>> = {
    manga: mangaPending,
    waiting: waitingPending,
  };
  const updatedLabel = (() => {
    if (!data) return loadError ? "読み込みに失敗しました" : "読み込み中…";
    const parsed = new Date(data.generated_at);
    if (Number.isNaN(parsed.getTime())) return "";
    return parsed.toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" }) + " 更新";
  })();

  // Data age per screen: generated_at is only when the server assembled the
  // response; the underlying sources can be hours older. Show each source's
  // own timestamp so stale data never reads as current (2026-12-30).
  const SOURCE_BY_TAB: Record<TabKey, { key: string; label: string; staleAfter: number }> = {
    morning: { key: "status", label: "運用データ", staleAfter: 120 },
    // Manga cards carry their own added date; an old source timestamp just
    // means no new episode, not stale data.
    manga: { key: "manga", label: "本棚", staleAfter: 60 * 72 },
    // The waiting ledger syncs every 6 hours by design.
    waiting: { key: "waiting", label: "要対応", staleAfter: 60 * 7 },
    ops: { key: "status", label: "運用データ", staleAfter: 120 },
  };
  const freshness = (() => {
    if (!data?.sources) return null;
    const { key, label, staleAfter } = SOURCE_BY_TAB[tab];
    const source = data.sources[key];
    if (!source || source.age_minutes == null) return null;
    const age = source.age_minutes;
    const ageLabel =
      age < 60
        ? `${age}分前`
        : age < 60 * 24
          ? `${Math.floor(age / 60)}時間${age % 60}分前`
          : `${Math.floor(age / (60 * 24))}日前`;
    const stamp = source.updated_at
      ? new Date(source.updated_at).toLocaleString("ja-JP", {
          month: "numeric",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        })
      : "";
    return { label, ageLabel, stamp, stale: age >= staleAfter };
  })();

  const statusStrip = (
    <Stack
      direction="row"
      spacing={1}
      useFlexGap
      sx={{
        flexWrap: "wrap",
        alignItems: "center",
        px: 2,
        py: 1.5,
        bgcolor: "primary.main",
        color: "primary.contrastText",
        borderBottom: 1,
        borderColor: "divider",
      }}
      role="status"
      aria-label="状態ストリップ"
    >
      {data && (
        <>
          <Chip label={`承諾待ち ${approval} 件`} size="small" sx={pillSx} />
          <Chip label={`要対応 ${waitingPending} 件`} size="small" sx={pillSx} />
        </>
      )}
      {data && data.overnight.failed.length > 0 && (
        <Chip
          label={`止まっているもの ${data.overnight.failed.length} 件`}
          size="small"
          color="warning"
          sx={{ fontWeight: 700 }}
        />
      )}
    </Stack>
  );

  const chat = (
    <>
      {statusStrip}
      {narrow && (
        <Button
          variant="outlined"
          aria-expanded={sheetOpen}
          aria-controls="chat-body"
          onClick={() => {
            setSheetOpen(!sheetOpen);
            logEvent("sheet_toggle", { open: !sheetOpen });
          }}
          sx={{ m: 1.5, mb: 0 }}
        >
          {sheetOpen ? "チャットを閉じる" : "チャットを開く"}
        </Button>
      )}
      {(!narrow || sheetOpen) && (
        <Box id="chat-body" sx={{ flex: 1, minHeight: 0, display: "flex" }}>
          <ChatPanel data={data} tab={tab} chatOpen={sheetOpen} />
        </Box>
      )}
    </>
  );

  return (
    <Box
      sx={{
        display: { xs: "block", md: "grid" },
        gridTemplateColumns: { md: "minmax(0, 1fr) clamp(360px, 33vw, 640px)" },
        minHeight: "100vh",
        alignItems: "start",
      }}
    >
      <Box
        component="main"
        id="main-content"
        sx={{
          minWidth: 0,
          width: "100%",
          maxWidth: 1400,
          mx: "auto",
          px: { xs: 2, md: 5 },
          pt: 2.5,
          pb: { xs: "180px", md: 5 },
        }}
      >
        <Stack
          direction="row"
          spacing={2}
          useFlexGap
          sx={{ alignItems: "baseline", flexWrap: "wrap", mb: 1.5 }}
        >
          <Typography variant="h4" component="h1" sx={{ fontWeight: 700 }}>
            Museホーム
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {updatedLabel}
          </Typography>
        </Stack>

        {loadError && (
          <Alert
            severity="error"
            sx={{ mb: 1.5 }}
            action={
              <Button color="inherit" size="small" onClick={() => void refresh()}>
                再試行
              </Button>
            }
          >
            {loadError}
          </Alert>
        )}
        {data && data.warnings.length > 0 && (
          <Alert severity="warning" sx={{ mb: 1.5 }}>
            <strong>データが取れていないところがあります</strong>
            <ul style={{ margin: "4px 0 0", paddingLeft: 20 }}>
              {data.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          </Alert>
        )}

        <Tabs
          value={tab}
          onChange={(_, value: TabKey) => changeTab(value)}
          aria-label="メイン画面"
          variant="scrollable"
          scrollButtons="auto"
          sx={{
            position: { md: "sticky" },
            top: 0,
            zIndex: 5,
            bgcolor: "background.default",
            borderBottom: 1,
            borderColor: "divider",
            mb: 2.5,
          }}
        >
          {TAB_KEYS.map((key) => (
            <Tab
              key={key}
              value={key}
              id={`tab-${key}`}
              aria-controls={`panel-${key}`}
              label={
                badges[key] ? (
                  <Badge badgeContent={badges[key]} color="primary" sx={{ pr: 1.5 }}>
                    {TAB_LABELS[key]}
                  </Badge>
                ) : (
                  TAB_LABELS[key]
                )
              }
            />
          ))}
        </Tabs>

        {freshness && freshness.stale && (
          <Alert severity="warning" sx={{ mb: 2 }} role="status">
            {freshness.label}は {freshness.stamp} 時点（{freshness.ageLabel}）です。古い可能性があります。
          </Alert>
        )}
        {freshness && !freshness.stale && (
          <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1.5 }}>
            {freshness.label}：{freshness.stamp} 時点（{freshness.ageLabel}）
          </Typography>
        )}

        {data ? (
          <>
            <Box role="tabpanel" id="panel-morning" aria-labelledby="tab-morning" hidden={tab !== "morning"}>
              <TodayScreen data={data} onOpenWaiting={() => changeTab("waiting")} />
            </Box>
            <Box role="tabpanel" id="panel-manga" aria-labelledby="tab-manga" hidden={tab !== "manga"}>
              <BookshelfScreen data={data} onCheck={handleCheck} onRefresh={refresh} />
            </Box>
            <Box role="tabpanel" id="panel-waiting" aria-labelledby="tab-waiting" hidden={tab !== "waiting"}>
              <WaitingScreen data={data} onCheck={handleCheck} />
            </Box>
            <Box role="tabpanel" id="panel-ops" aria-labelledby="tab-ops" hidden={tab !== "ops"}>
              <StatusScreen
                data={data}
                filter={opsFilter}
                onFilterChange={(filter) => {
                  setOpsFilter(filter);
                  requestAnimationFrame(pushState);
                }}
              />
            </Box>
          </>
        ) : (
          !loadError && <Typography color="text.secondary">読み込み中…</Typography>
        )}
      </Box>

      <Box
        component="aside"
        aria-label="エージェント会話"
        sx={
          narrow
            ? {
                position: "fixed",
                left: 0,
                right: 0,
                bottom: 0,
                maxHeight: "86vh",
                display: "flex",
                flexDirection: "column",
                bgcolor: "background.paper",
                borderTop: 1,
                borderColor: "divider",
                borderRadius: "20px 20px 0 0",
                boxShadow: "0 -4px 20px rgba(0,0,0,0.16)",
                zIndex: 24,
                overflow: "hidden",
              }
            : {
                position: "sticky",
                top: 0,
                height: "100vh",
                display: "flex",
                flexDirection: "column",
                bgcolor: "background.paper",
                borderLeft: 1,
                borderColor: "divider",
                minWidth: 0,
              }
        }
      >
        {chat}
      </Box>

      <Snackbar
        open={!!actionError}
        autoHideDuration={6000}
        onClose={() => setActionError("")}
        message={actionError}
      />
    </Box>
  );
}

const pillSx = {
  bgcolor: "rgba(255,255,255,0.85)",
  color: "#001a41",
  fontWeight: 700,
};
