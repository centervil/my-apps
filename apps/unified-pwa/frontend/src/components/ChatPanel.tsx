import { useEffect, useRef, useState } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import { keyframes } from "@emotion/react";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { fetchChatHistory, postChat } from "../api";
import { buildScreenState, flushActivity, logEvent } from "../activity";
import { buildMuseContinueLink } from "../museLink";
import type { ApiState, ChatMessage, MusePending, TabKey } from "../types";

// Sidebar conversation. The resident agent answers app-closed matters
// itself (displayed data, app usage, small UI edits applied in-app);
// only matters needing the user's context, approval, or outside data are
// dispatched to Muse and the reply is appended here (2026-12-31 design).
//
// Waiting must never look like silence (2026-12-30 user request): while the
// fast agent is thinking, and while a dispatched Muse item is pending, a
// progress bubble with elapsed time stays in the log. Muse replies carry a
// "continue in Muse" button so the conversation can move to the owning
// Muse thread; the button copies the exchange for pasting and opens the
// Muse app when installed (deep link, thread target best-effort), else
// the muse.ai web app (see museLink.ts).
export default function ChatPanel({
  data,
  tab,
  chatOpen,
}: {
  data: ApiState | null;
  tab: TabKey;
  chatOpen: boolean;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busySince, setBusySince] = useState<number | null>(null);
  const [musePending, setMusePending] = useState<MusePending>({
    count: 0,
    oldest_created_at: null,
  });
  const [editPending, setEditPending] = useState<MusePending>({
    count: 0,
    oldest_created_at: null,
  });
  const [now, setNow] = useState(() => Date.now());
  const busy = busySince !== null;
  const historyJson = useRef("");
  const boxRef = useRef<HTMLDivElement | null>(null);
  const dataRef = useRef(data);
  dataRef.current = data;
  const tabRef = useRef(tab);
  tabRef.current = tab;
  const chatOpenRef = useRef(chatOpen);
  chatOpenRef.current = chatOpen;
  const pendingRef = useRef(0);
  pendingRef.current = musePending.count + editPending.count;

  const scrollToBottom = () => {
    const box = boxRef.current;
    if (box) box.scrollTop = box.scrollHeight;
  };

  useEffect(() => {
    let cancelled = false;
    let lastLoad = 0;
    const load = async () => {
      // Poll faster while a Muse reply is outstanding so the progress
      // bubble clears promptly when the reply lands.
      const interval = pendingRef.current > 0 ? 3000 : 10000;
      if (Date.now() - lastLoad < interval - 500) return;
      lastLoad = Date.now();
      const history = await fetchChatHistory();
      if (cancelled || history === null) return;
      const json = JSON.stringify(history);
      if (json === historyJson.current) return;
      historyJson.current = json;
      setMusePending(history.musePending);
      setEditPending(history.editPending);
      if (!history.messages.length) return;
      const box = boxRef.current;
      const nearBottom = box
        ? box.scrollHeight - box.scrollTop - box.clientHeight < 80
        : true;
      setMessages(history.messages);
      if (nearBottom) requestAnimationFrame(scrollToBottom);
    };
    load();
    const timer = window.setInterval(load, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  // Tick once a second only while something is in flight, for elapsed time.
  useEffect(() => {
    if (!busy && musePending.count === 0 && editPending.count === 0) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [busy, musePending.count, editPending.count]);

  const send = async () => {
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    setMessages((prev) => [...prev, { role: "user", text }]);
    requestAnimationFrame(scrollToBottom);
    logEvent("chat_send", { length: text.length });
    flushActivity();
    setBusySince(Date.now());
    try {
      const screenState = buildScreenState(tabRef.current, dataRef.current, chatOpenRef.current);
      const result = await postChat(text, screenState);
      setMessages((prev) => [
        ...prev,
        {
          role: result.dispatched || result.editing ? "system" : "assistant",
          text: result.reply || "返答がありませんでした。",
        },
      ]);
      if (result.editing) {
        setEditPending((prev) => ({
          count: prev.count + 1,
          oldest_created_at: prev.oldest_created_at || new Date().toISOString(),
        }));
      }
      if (result.dispatched) {
        // Show the Muse progress bubble immediately; the next history poll
        // replaces this optimistic value with the server's pending state.
        setMusePending((prev) => ({
          count: prev.count + 1,
          oldest_created_at: prev.oldest_created_at || new Date().toISOString(),
        }));
      }
      historyJson.current = "";
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "error", text: "送信できませんでした: " + (err as Error).message },
      ]);
    } finally {
      setBusySince(null);
      requestAnimationFrame(scrollToBottom);
    }
  };

  const pendingSince = musePending.oldest_created_at
    ? Date.parse(musePending.oldest_created_at)
    : NaN;
  const editSince = editPending.oldest_created_at
    ? Date.parse(editPending.oldest_created_at)
    : NaN;

  return (
    <Stack spacing={1.5} sx={{ flex: 1, minHeight: 0, p: 2 }}>
      <Typography variant="body2" color="text.secondary">
        アプリのことはここで答えます。判断が要るものはMuseへ回します。
      </Typography>
      <Box
        ref={boxRef}
        role="log"
        aria-live="polite"
        aria-label="会話履歴"
        sx={{
          flex: 1,
          minHeight: 160,
          overflowY: "auto",
          display: "flex",
          flexDirection: "column",
          gap: 1,
          p: 1.5,
          border: 1,
          borderColor: "divider",
          borderRadius: 2,
          bgcolor: "background.default",
        }}
      >
        {!messages.length && !busy && musePending.count === 0 && editPending.count === 0 && (
          <Typography variant="body2" color="text.secondary" sx={{ alignSelf: "center" }}>
            話しかけてください。
          </Typography>
        )}
        {messages.map((message, index) => (
          <Bubble
            key={index}
            message={message}
            question={precedingQuestion(messages, index)}
          />
        ))}
        {busy && (
          <ProgressBubble
            kind="thinking"
            label="考え中"
            since={busySince}
            now={now}
          />
        )}
        {!busy && editPending.count > 0 && (
          <ProgressBubble
            kind="editing"
            label="直しています"
            note="終わったらここに出ます"
            since={Number.isNaN(editSince) ? null : editSince}
            now={now}
          />
        )}
        {!busy && musePending.count > 0 && (
          <ProgressBubble
            kind="muse"
            label={
              musePending.count > 1
                ? `Museに確認中（${musePending.count}件）`
                : "Museに確認中"
            }
            note="返答はここに出ます"
            since={Number.isNaN(pendingSince) ? null : pendingSince}
            now={now}
          />
        )}
      </Box>
      <Stack direction="row" spacing={1} sx={{ alignItems: "flex-end" }}>
        <TextField
          label="メッセージ"
          placeholder="話しかける"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void send();
            }
          }}
          multiline
          minRows={2}
          maxRows={6}
          fullWidth
          autoComplete="off"
        />
        <Button
          variant="contained"
          onClick={() => void send()}
          disabled={busy}
          startIcon={busy ? <CircularProgress size={16} color="inherit" /> : undefined}
        >
          {busy ? "送信中" : "送信"}
        </Button>
      </Stack>
    </Stack>
  );
}

function precedingQuestion(messages: ChatMessage[], index: number): string {
  for (let i = index - 1; i >= 0; i -= 1) {
    if (messages[i].role === "user") return messages[i].text;
  }
  return "";
}

function elapsedLabel(since: number | null, now: number): string {
  if (since === null) return "";
  const seconds = Math.max(0, Math.floor((now - since) / 1000));
  if (seconds < 60) return `${seconds}秒`;
  return `${Math.floor(seconds / 60)}分${seconds % 60}秒`;
}

// One ring per kind of work, no second bar underneath: the ring alone
// says what is happening, and a bar would only repeat it (2026-12-31
// user feedback). The kinds differ in motion and shape, not color alone:
//   thinking - thin ring spinning fast (a few seconds of agent thought)
//   editing  - thick ring turning slowly in reverse (hands-on app edit)
//   muse     - still three-quarter ring breathing (waiting on a reply
//              from outside this app, nothing spinning here)
type WorkKind = "thinking" | "editing" | "muse";

const breathe = keyframes`
  0%, 100% { opacity: 0.35; transform: scale(0.88); }
  50% { opacity: 1; transform: scale(1); }
`;

function WorkRing({ kind }: { kind: WorkKind }) {
  if (kind === "muse") {
    return (
      <Box
        data-work-kind={kind}
        aria-hidden
        sx={{
          display: "inline-flex",
          animation: `${breathe} 1.8s ease-in-out infinite`,
          "@media (prefers-reduced-motion: reduce)": { animation: "none" },
        }}
      >
        <CircularProgress variant="determinate" value={75} size={16} thickness={4} />
      </Box>
    );
  }
  const editing = kind === "editing";
  return (
    <CircularProgress
      data-work-kind={kind}
      aria-hidden
      size={editing ? 18 : 16}
      thickness={editing ? 6 : 3.6}
      color={editing ? "secondary" : "primary"}
      sx={{
        animationDuration: editing ? "2.6s" : "0.9s",
        animationDirection: editing ? "reverse" : "normal",
        "@media (prefers-reduced-motion: reduce)": { animationDuration: "3s" },
      }}
    />
  );
}

function ProgressBubble({
  kind,
  label,
  note,
  since,
  now,
}: {
  kind: WorkKind;
  label: string;
  note?: string;
  since: number | null;
  now: number;
}) {
  const elapsed = elapsedLabel(since, now);
  const muse = kind === "muse";
  return (
    <Box
      role="status"
      aria-label={`${label}${elapsed ? `、経過${elapsed}` : ""}`}
      sx={{
        alignSelf: "flex-start",
        maxWidth: "92%",
        px: 1.5,
        py: 1.25,
        borderRadius: "14px",
        borderBottomLeftRadius: 4,
        bgcolor: muse ? "background.paper" : "action.selected",
        border: muse ? 1 : 0,
        borderColor: "primary.main",
      }}
    >
      <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
        <WorkRing kind={kind} />
        <Typography variant="body2">
          {label}…{elapsed && ` 経過${elapsed}`}
        </Typography>
      </Stack>
      {note && (
        <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.5 }}>
          {note}
        </Typography>
      )}
    </Box>
  );
}

function Bubble({ message, question }: { message: ChatMessage; question: string }) {
  const label =
    message.role === "user"
      ? "あなた"
      : message.role === "assistant"
        ? "エージェント"
        : message.role === "muse"
          ? "Muse"
          : message.role === "error"
            ? "エラー"
            : "案内";
  const styles: Record<ChatMessage["role"], object> = {
    user: {
      alignSelf: "flex-end",
      bgcolor: "primary.main",
      color: "primary.contrastText",
      borderBottomRightRadius: 4,
    },
    assistant: {
      alignSelf: "flex-start",
      bgcolor: "action.selected",
      borderBottomLeftRadius: 4,
    },
    muse: {
      alignSelf: "flex-start",
      bgcolor: "background.paper",
      border: 1,
      borderColor: "primary.main",
      borderBottomLeftRadius: 4,
    },
    error: {
      alignSelf: "flex-start",
      bgcolor: "error.main",
      color: "error.contrastText",
      borderBottomLeftRadius: 4,
    },
    system: {
      alignSelf: "center",
      color: "text.secondary",
      fontSize: "0.85rem",
      py: 0.5,
    },
  };
  const continueLink = buildMuseContinueLink(
    message.continue_url,
    typeof navigator === "undefined" ? "" : navigator.userAgent,
  );
  const continueInMuse = () => {
    // Copy the exchange so it can be pasted into the owning Muse thread.
    // Best effort: opening Muse must not depend on clipboard permission.
    const text =
      "【Museホームの続き】\n" +
      (question ? `質問: ${question}\n` : "") +
      `Museの返答: ${message.text}\n` +
      "この続きを話したい。";
    try {
      void navigator.clipboard?.writeText(text);
    } catch {
      // clipboard unavailable; the link still opens
    }
    logEvent("link_open", { href: "muse-continue" });
    if (continueLink.needsTimedFallback) {
      // App links (Android intent://, iOS hatch://) can fail silently:
      // if the app did not take over (page never hid), open the web app.
      let leftPage = false;
      const markLeft = () => {
        if (document.hidden) leftPage = true;
      };
      document.addEventListener("visibilitychange", markLeft);
      window.addEventListener("pagehide", markLeft);
      window.setTimeout(() => {
        document.removeEventListener("visibilitychange", markLeft);
        window.removeEventListener("pagehide", markLeft);
        if (!leftPage && document.visibilityState === "visible") {
          window.location.href = continueLink.webUrl;
        }
      }, 1600);
    }
  };
  return (
    <Box
      sx={{
        maxWidth: "92%",
        px: 1.5,
        py: 1.25,
        borderRadius: "14px",
        whiteSpace: "pre-wrap",
        overflowWrap: "anywhere",
        fontSize: "0.94rem",
        ...styles[message.role],
      }}
    >
      <Box
        component="span"
        sx={{
          position: "absolute",
          width: 1,
          height: 1,
          overflow: "hidden",
          clip: "rect(0 0 0 0)",
          whiteSpace: "nowrap",
        }}
      >
        {label}:{" "}
      </Box>
      {message.role === "muse" && <strong>Muse: </strong>}
      {message.text}
      {message.role === "muse" && (
        <Box sx={{ mt: 1, whiteSpace: "normal" }}>
          <Button
            size="small"
            variant="outlined"
            href={continueLink.href}
            target={continueLink.opensApp ? undefined : "_blank"}
            rel="noreferrer"
            onClick={continueInMuse}
            sx={{ minHeight: 44 }}
          >
            Museで続きを話す
          </Button>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ display: "block", mt: 0.5 }}
          >
            文脈をコピーして開きます。貼り付けて続けてください。
          </Typography>
        </Box>
      )}
    </Box>
  );
}
