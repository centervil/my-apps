import { useCallback, useEffect, useRef, useState } from "react";
import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Card from "@mui/material/Card";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { APP_ENTRIES, CATEGORY_LABELS, CATEGORY_ORDER, type AppEntry } from "../apps";
import { launchDexLauncher, probeDexLauncher, type DexStatus } from "../dexLauncher";
import { logEvent } from "../activity";
import type { TabKey } from "../types";

// ランチャー（アプリタブ）。設計書: docs/launcher-design.md
// カード1枚＝アプリ1つ。名前・説明・状態は別の行。別カテゴリを1行に混ぜない。
export default function AppsScreen({ onOpenTab }: { onOpenTab: (tab: TabKey) => void }) {
  const [dex, setDex] = useState<DexStatus | null>(null);
  const [dexError, setDexError] = useState("");
  const dexRef = useRef<DexStatus | null>(null);
  dexRef.current = dex;

  const probe = useCallback(async () => {
    const next = await probeDexLauncher();
    setDex(next);
    return next;
  }, []);

  useEffect(() => {
    void probe();
    const timer = window.setInterval(() => {
      if (!dexRef.current) void probe();
    }, 60000);
    return () => window.clearInterval(timer);
  }, [probe]);

  useEffect(() => {
    if (!dex?.running) return;
    const timer = window.setInterval(() => void probe(), 3000);
    return () => window.clearInterval(timer);
  }, [dex?.running, probe]);

  const launchDex = async () => {
    setDexError("");
    logEvent("dex_launch", { running: dex?.running ?? false, from: "apps" });
    const next = await launchDexLauncher();
    if (!next) {
      setDexError("受け口に届きませんでした");
      return;
    }
    setDex(next);
    window.setTimeout(() => void probe(), 1500);
  };

  const open = (entry: AppEntry) => {
    if (entry.stoppedReason) return;
    logEvent("app_launch", { id: entry.id, launch: entry.launch });
    if (entry.launch === "tab" && entry.tab) onOpenTab(entry.tab);
    else if (entry.launch === "web" && entry.url) window.location.href = entry.url;
    else if (entry.launch === "device") void launchDex();
  };

  const stateChip = (entry: AppEntry): string | null => {
    if (entry.stoppedReason) return entry.stoppedReason;
    if (entry.launch === "device") {
      if (dexError) return dexError;
      if (dex?.running) return dex.label;
      if (dex && !dex.configured) return "未設定です";
      return null;
    }
    return null;
  };

  return (
    <Stack spacing={2}>
      {CATEGORY_ORDER.map((category) => {
        const entries = APP_ENTRIES.filter((e) => e.category === category);
        // 端末受け口は届く端末でだけ節ごと出す。
        if (category === "device" && !dex) return null;
        if (entries.length === 0) return null;
        return (
          <Box key={category} component="section" aria-label={CATEGORY_LABELS[category]}>
            <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
              {CATEGORY_LABELS[category]}
            </Typography>
            <Box sx={{ display: "grid", gridTemplateColumns: category === "internal" ? "1fr 1fr" : "1fr", gap: 1 }}>
              {entries.map((entry) => {
                const chip = stateChip(entry);
                const pressable = entry.launch !== "status" && !entry.stoppedReason;
                const body = (
                  <Box sx={{ textAlign: "left", width: "100%", px: 1.5, py: 1 }}>
                    <Typography variant="body1" sx={{ fontWeight: 600 }}>
                      {entry.name}
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      {entry.description}
                    </Typography>
                    {chip && (
                      <Box sx={{ mt: 0.75 }}>
                        <Chip size="small" label={chip} color={entry.stoppedReason || dexError ? "warning" : "default"} />
                      </Box>
                    )}
                  </Box>
                );
                return (
                  <Card key={entry.id} variant="outlined" data-screen-title={entry.name}>
                    {pressable ? (
                      <ButtonBase onClick={() => open(entry)} sx={{ width: "100%", display: "block" }} aria-label={`${entry.name}を開く`}>
                        {body}
                      </ButtonBase>
                    ) : (
                      body
                    )}
                  </Card>
                );
              })}
            </Box>
          </Box>
        );
      })}
    </Stack>
  );
}
