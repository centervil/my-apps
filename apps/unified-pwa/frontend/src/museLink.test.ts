import { buildMuseContinueLink } from "./museLink";

const ANDROID_UA =
  "Mozilla/5.0 (Linux; Android 14; SM-S711B) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36";
const IOS_UA =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1";
const DESKTOP_UA =
  "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36";
const THREAD_ID = "123e4567-e89b-12d3-a456-426614174000";

describe("buildMuseContinueLink", () => {
  it("opens the Muse Android app via intent URL with web fallback", () => {
    const link = buildMuseContinueLink(undefined, ANDROID_UA);
    expect(link.href).toBe(
      "intent://chat#Intent;action=android.intent.action.VIEW;" +
        "category=android.intent.category.BROWSABLE;scheme=hatch;" +
        "package=com.facebook.aura;" +
        "S.browser_fallback_url=https%3A%2F%2Fmuse.ai;end",
    );
    expect(link.webUrl).toBe("https://muse.ai");
    expect(link.opensApp).toBe(true);
    // Installed-PWA intent taps can fail silently (2026-12-30 measured),
    // so Android also needs the caller's timed web fallback.
    expect(link.needsTimedFallback).toBe(true);
  });

  it("targets the owning thread on Android when continue_url has one", () => {
    const link = buildMuseContinueLink(
      `https://muse.ai/thread/${THREAD_ID}`,
      ANDROID_UA,
    );
    expect(link.href).toContain(`intent://thread/${THREAD_ID}#Intent;`);
    expect(link.href).toContain(
      "S.browser_fallback_url=" +
        encodeURIComponent(`https://muse.ai/thread/${THREAD_ID}`),
    );
  });

  it("uses the hatch scheme on iOS and keeps the web URL for fallback", () => {
    const link = buildMuseContinueLink(
      `https://muse.ai/thread/${THREAD_ID}`,
      IOS_UA,
    );
    expect(link.href).toBe(`hatch://thread/${THREAD_ID}`);
    expect(link.webUrl).toBe(`https://muse.ai/thread/${THREAD_ID}`);
    expect(link.opensApp).toBe(true);
  });

  it("keeps the plain web link on desktop", () => {
    const link = buildMuseContinueLink(
      `https://muse.ai/thread/${THREAD_ID}`,
      DESKTOP_UA,
    );
    expect(link.href).toBe(`https://muse.ai/thread/${THREAD_ID}`);
    expect(link.opensApp).toBe(false);
  });

  it("ignores continue_url values outside muse.ai", () => {
    const link = buildMuseContinueLink("https://example.com/thread/x", ANDROID_UA);
    expect(link.webUrl).toBe("https://muse.ai");
    expect(link.href).toContain("intent://chat#Intent;");
  });
});
