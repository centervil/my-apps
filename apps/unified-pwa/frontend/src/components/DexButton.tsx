import { useCallback, useEffect, useRef, useState } from "react";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import {
  launchDexLauncher,
  probeDexLauncher,
  type DexStatus,
} from "../dexLauncher";
import { logEvent } from "../activity";

// DeX接続ボタン。Duet 3 の受け口に届くときだけ表示する。
// 押すと dex-launcher を起動する。待機中にもう一度押すと終了、
// 表示中にもう一度押すと開き直し（dex-launcher 側の従来の意味）。
export default function DexButton() {
  const [status, setStatus] = useState<DexStatus | null>(null);
  const [error, setError] = useState("");
  const statusRef = useRef<DexStatus | null>(null);
  statusRef.current = status;

  const probe = useCallback(async () => {
    const next = await probeDexLauncher();
    setStatus(next);
    return next;
  }, []);

  useEffect(() => {
    void probe();
    // 受け口が後から起きる場合に備え、届いていない間は時々探す。
    const timer = window.setInterval(() => {
      if (!statusRef.current) void probe();
    }, 60000);
    return () => window.clearInterval(timer);
  }, [probe]);

  // 起動・待機中は状態を追う。
  useEffect(() => {
    if (!status?.running) return;
    const timer = window.setInterval(() => void probe(), 3000);
    return () => window.clearInterval(timer);
  }, [status?.running, probe]);

  if (!status) return null;

  const onClick = async () => {
    setError("");
    logEvent("dex_launch", { running: status.running });
    const next = await launchDexLauncher();
    if (!next) {
      // 状態は残す。消すとエラー理由ごと画面から消えてしまう。
      setError("受け口に届きませんでした");
      return;
    }
    setStatus(next);
    // 起動直後はまだ lock が無いことがある。少し待って状態を取り直す。
    window.setTimeout(() => void probe(), 1500);
  };

  return (
    <Stack direction="row" spacing={1.5} useFlexGap sx={{ alignItems: "center" }}>
      <Button variant="outlined" size="small" onClick={() => void onClick()}>
        {status.running ? "DeX接続中" : "DeX接続"}
      </Button>
      {status.running && (
        <Typography variant="body2" color="text.secondary" role="status">
          {status.label}（もう一度押すと終了／開き直し）
        </Typography>
      )}
      {!status.configured && !status.running && (
        <Typography variant="body2" color="text.secondary">
          未設定です（dex-launcher setup が必要）
        </Typography>
      )}
      {error && (
        <Typography variant="body2" color="error" role="alert">
          {error}
        </Typography>
      )}
    </Stack>
  );
}
