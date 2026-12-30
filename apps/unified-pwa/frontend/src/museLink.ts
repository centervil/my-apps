// "Continue in Muse" link.
// Measured on the user's Android phone (installed PWA), 2026-12-30/31:
// - Plain https link with target=_blank opens muse.ai in the in-app
//   browser (Chrome Custom Tab). This is the known-good behaviour.
// - intent:// with the hatch:// scheme pinned to the Muse app package
//   failed silently (copy happened, no transition).
// - intent:// with an https://muse.ai data URI pinned to the package
//   also did not open the app; its browser fallback opened muse.ai in
//   the external Chrome instead of the in-app browser (regression,
//   reported 2026-12-31 02:35/02:38 JST).
// So Android goes back to the plain https link. Do not claim the Muse
// app opens from here; it does not, with the methods tried so far.
// The copied context remains the handover to the owning thread.
// - iOS: hatch:// scheme (unverified on a real device), with the caller
//   navigating to webUrl if the page is still visible shortly after tap.
// - Elsewhere (desktop, ChromeOS): plain https link to muse.ai.

const MUSE_WEB_ORIGIN = "https://muse.ai";
const THREAD_PATH = /^\/thread\/([0-9a-fA-F-]{36})\/?$/;

export interface MuseContinueLink {
  /** href for the button. */
  href: string;
  /** Web URL: fallback when the app is not installed. */
  webUrl: string;
  /** True when href tries to open the Muse app (no target=_blank). */
  opensApp: boolean;
  /** True where the caller must implement the timed web fallback. */
  needsTimedFallback: boolean;
}

export function buildMuseContinueLink(
  continueUrl: string | undefined,
  userAgent: string,
): MuseContinueLink {
  const webUrl = validMuseWebUrl(continueUrl);
  const threadId = threadIdOf(webUrl);
  const appPath = threadId ? `thread/${threadId}` : "chat";

  if (/Android/i.test(userAgent)) {
    // Plain https + target=_blank (caller): opens in the in-app browser.
    return { href: webUrl, webUrl, opensApp: false, needsTimedFallback: false };
  }
  if (/iPhone|iPad|iPod/i.test(userAgent)) {
    return {
      href: `hatch://${appPath}`,
      webUrl,
      opensApp: true,
      needsTimedFallback: true,
    };
  }
  return { href: webUrl, webUrl, opensApp: false, needsTimedFallback: false };
}

function validMuseWebUrl(continueUrl: string | undefined): string {
  if (continueUrl) {
    try {
      const url = new URL(continueUrl);
      if (url.origin === MUSE_WEB_ORIGIN) return url.toString();
    } catch {
      // fall through to the default
    }
  }
  return MUSE_WEB_ORIGIN;
}

function threadIdOf(webUrl: string): string | null {
  try {
    const match = THREAD_PATH.exec(new URL(webUrl).pathname);
    return match ? match[1] : null;
  } catch {
    return null;
  }
}
