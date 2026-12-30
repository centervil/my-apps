import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import CssBaseline from "@mui/material/CssBaseline";
import { ThemeProvider } from "@mui/material/styles";
import App from "./App";
import { theme } from "./theme";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider theme={theme} defaultMode="system">
      <CssBaseline enableColorScheme />
      <App />
    </ThemeProvider>
  </StrictMode>,
);

// Service worker: network-first navigation, /api/* never cached.
// Check for updates on resume/focus/hourly; reload once on takeover so a
// resumed installed PWA does not keep running old code.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker
      .register("/sw.js")
      .then((registration) => {
        const checkUpdate = () => registration.update().catch(() => {});
        document.addEventListener("visibilitychange", () => {
          if (!document.hidden) checkUpdate();
        });
        window.addEventListener("focus", checkUpdate);
        window.setInterval(checkUpdate, 3600000);
      })
      .catch(() => {});
    let reloading = false;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (reloading) return;
      reloading = true;
      window.location.reload();
    });
  });
}
