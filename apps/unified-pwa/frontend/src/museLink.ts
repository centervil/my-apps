// "Continue in Muse" link: prefer the Muse app, fall back to the web app
// (2026-12-30 user request: the button used to land in the browser even on
// a phone with the Muse app installed).
//
// - Android: Chrome intent URL targeting the Muse app package with the
//   hatch:// scheme; S.browser_fallback_url sends devices without the app
//   to muse.ai instead. Measured 2026-12-30 on the installed PWA: the
//   intent can fail silently (copy happened, no transition), so the caller
//   also applies the timed web fallback when the page stays visible. Note: third-party reports say the Android app
//   discards the deep-link destination from non-Meta-signed senders and
//   opens its home screen, so a thread target is best-effort there; the
//   copied context remains the reliable handover.
// - iOS: hatch:// scheme (hatch://thread/<id> opens that chat). There is
//   no declarative fallback, so the caller navigates to webUrl itself if
//   the page is still visible shortly after the tap.
// - Elsewhere (desktop, ChromeOS): plain https link to muse.ai.

const MUSE_WEB_ORIGIN = "https://muse.ai";
const MUSE_ANDROID_PACKAGE = "com.facebook.aura";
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
    return {
      href:
        `intent://${appPath}#Intent;action=android.intent.action.VIEW;` +
        `category=android.intent.category.BROWSABLE;scheme=hatch;` +
        `package=${MUSE_ANDROID_PACKAGE};` +
        `S.browser_fallback_url=${encodeURIComponent(webUrl)};end`,
      webUrl,
      opensApp: true,
      needsTimedFallback: true,
    };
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
