import { useEffect, useRef, useState } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { fetchChatHistory, postChat } from "../api";
import { buildScreenState, flushActivity, logEvent } from "../activity";
import type { ApiState, ChatMessage, TabKey } from "../types";

// Sidebar conversation. The fast agent answers immediately; anything that
// needs the user's context, judgment, or an app change is dispatched to
// Muse automatically and the reply is appended here (2026-12-30 design).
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
  const [busy, setBusy] = useState(false);
  const historyJson = useRef("");
  const boxRef = useRef<HTMLDivElement | null>(null);
  const dataRef = useRef(data);
  dataRef.current = data;
  const tabRef = useRef(tab);
  tabRef.current = tab;
  const chatOpenRef = useRef(chatOpen);
  chatOpenRef.current = chatOpen;

  const scrollToBottom = () => {
    const box = boxRef.current;
    if (box) box.scrollTop = box.scrollHeight;
  };

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      const history = await fetchChatHistory();
      if (cancelled || history === null) return;
      const json = JSON.stringify(history);
      if (json === historyJson.current) return;
      historyJson.current = json;
      if (!history.length) return;
      const box = boxRef.current;
      const nearBottom = box
        ? box.scrollHeight - box.scrollTop - box.clientHeight < 80
        : true;
      setMessages(history);
      if (nearBottom) requestAnimationFrame(scrollToBottom);
    };
    load();
    const timer = window.setInterval(load, 10000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  const send = async () => {
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    setMessages((prev) => [...prev, { role: "user", text }]);
    requestAnimationFrame(scrollToBottom);
    logEvent("chat_send", { length: text.length });
    flushActivity();
    setBusy(true);
    try {
      const screenState = buildScreenState(tabRef.current, dataRef.current, chatOpenRef.current);
      const result = await postChat(text, screenState);
      setMessages((prev) => [
        ...prev,
        {
          role: result.dispatched ? "system" : "assistant",
          text: result.reply || "（返答がありませんでした）",
        },
      ]);
      historyJson.current = "";
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "error", text: "送信できませんでした: " + (err as Error).message },
      ]);
    } finally {
      setBusy(false);
      requestAnimationFrame(scrollToBottom);
    }
  };

  return (
    <Stack spacing={1.5} sx={{ flex: 1, minHeight: 0, p: 2 }}>
      <Typography variant="body2" color="text.secondary">
        即時エージェントがすぐ答えます。文脈・判断・このアプリの修正が要るものは自動でMuseへ回し、返答はここに追記されます。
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
        {!messages.length && (
          <Typography variant="body2" color="text.secondary" sx={{ alignSelf: "center" }}>
            メッセージを送ると、ここに返答が表示されます。
          </Typography>
        )}
        {messages.map((message, index) => (
          <Bubble key={index} message={message} />
        ))}
      </Box>
      <Stack direction="row" spacing={1} sx={{ alignItems: "flex-end" }}>
        <TextField
          label="メッセージ"
          placeholder="話しかける（修正指示もここから）"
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
        <Button variant="contained" onClick={() => void send()} disabled={busy}>
          送信
        </Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" role="status">
        {busy ? "考え中…" : ""}
      </Typography>
    </Stack>
  );
}

function Bubble({ message }: { message: ChatMessage }) {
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
    </Box>
  );
}
