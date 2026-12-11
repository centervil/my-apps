import { firefox, type Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { PermanentError } from '../utils/errors';

export class SessionExpiredError extends PermanentError {
  constructor(message: string = 'NotebookLM session expired or not signed in.') {
    super(message, 'SESSION_EXPIRED');
    this.name = 'SessionExpiredError';
  }
}

export class SourceFailedError extends PermanentError {
  constructor(message: string = 'NotebookLM source addition or processing failed.') {
    super(message, 'SOURCE_FAILED');
    this.name = 'SourceFailedError';
  }
}

export class GenerationTimeoutError extends PermanentError {
  constructor(message: string = 'NotebookLM audio generation timed out.') {
    super(message, 'GENERATION_TIMEOUT');
    this.name = 'GenerationTimeoutError';
  }
}

export class DownloadFailedError extends PermanentError {
  constructor(message: string = 'NotebookLM audio download failed or file size is 0.') {
    super(message, 'DOWNLOAD_FAILED');
    this.name = 'DownloadFailedError';
  }
}

export class NotebookDeleteFailedError extends PermanentError {
  constructor(message: string = 'NotebookLM notebook deletion failed.') {
    super(message, 'NOTEBOOK_DELETE_FAILED');
    this.name = 'NotebookDeleteFailedError';
  }
}

export interface NotebookLmAudioOptions {
  sourceUrl: string;
  title: string;
  length: 'short' | 'default' | 'long';
  focusText?: string;
  outputPath: string;
  authPath?: string;
  keepNotebook?: boolean;
  timeoutMinutes?: number;
  headed?: boolean;
}

export interface NotebookLmAudioResult {
  success: boolean;
  errorCode?: string;
  notebookTitle: string;
  outputPath?: string;
  generationSeconds?: number;
  fileSizeBytes?: number;
  notebookDeleted?: boolean;
  message?: string;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function clickByText(page: Page, candidates: string[]): Promise<boolean> {
  for (const text of candidates) {
    const loc = page.getByRole('button', { name: new RegExp(text) }).first();
    if (await loc.isVisible().catch(() => false)) {
      await loc.click();
      return true;
    }
    const loc2 = page.locator(`button:has-text("${text}")`).first();
    if (await loc2.isVisible().catch(() => false)) {
      await loc2.click();
      return true;
    }
  }
  return false;
}

async function clickExactTextButton(page: Page, text: string): Promise<boolean> {
  const pt = await page.evaluate((t) => {
    const btns = Array.from(document.querySelectorAll('button'));
    const el = btns.find(
      (b) =>
        (b.textContent ?? '').trim() === t &&
        (b as HTMLElement).offsetParent !== null &&
        !(b as HTMLButtonElement).disabled,
    );
    if (!el) return null;
    const r = (el as HTMLElement).getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  }, text);
  if (!pt) return false;
  await page.mouse.click(pt.x, pt.y);
  return true;
}


async function findTextPointAny(page: Page, text: string): Promise<{ x: number; y: number } | null> {
  return page.evaluate((t) => {
    const all = Array.from(document.querySelectorAll('*'));
    const leaf = all.find(
      (e) =>
        (e.textContent ?? '').trim() === t &&
        (e as HTMLElement).offsetParent !== null &&
        e.children.length <= 1,
    );
    if (!leaf) return null;
    const r = (leaf as HTMLElement).getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  }, text);
}

async function countNotebookCardsByTitle(page: Page, title: string): Promise<number> {
  return page.evaluate((t) => {
    return Array.from(document.querySelectorAll('*')).filter(
      (el) => el.children.length === 0 && (el.textContent ?? '').trim() === t,
    ).length;
  }, title);
}

async function findNotebookCardMenuPoint(
  page: Page,
  title: string,
): Promise<{ x: number; y: number } | null> {
  return page.evaluate((t) => {
    const all = Array.from(document.querySelectorAll('*'));
    for (const el of all) {
      if (el.children.length !== 0 || (el.textContent ?? '').trim() !== t) continue;
      let card: HTMLElement | null = el as HTMLElement;
      for (let i = 0; i < 6 && card; i++) {
        const mb = Array.from(card.querySelectorAll('button')).find(
          (b) => (b.textContent ?? '').trim() === 'more_vert',
        );
        if (mb) {
          const r = (mb as HTMLElement).getBoundingClientRect();
          return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
        }
        card = card.parentElement;
      }
    }
    return null;
  }, title);
}

// Deletes the notebook with the given title from the home grid and returns
// true only when the card is verified gone after a reload. The card menu
// items are SPANs and synthetic clicks do not fire this app's handlers, so
// every step is a real mouse click at a DOM-measured point (the strategy
// proven by the 2026-11-27 spike cleanup).
async function deleteNotebookByTitle(page: Page, title: string): Promise<boolean> {
  await page.goto('https://notebook.google.com/', {
    waitUntil: 'domcontentloaded',
    timeout: 30000,
  });
  await page.waitForLoadState('networkidle').catch(() => undefined);
  await sleep(3000);
  if ((await countNotebookCardsByTitle(page, title)) === 0) return false;
  const menuPoint = await findNotebookCardMenuPoint(page, title);
  if (!menuPoint) return false;
  await page.mouse.click(menuPoint.x, menuPoint.y);
  await sleep(1200);
  const delPt = await findTextPointAny(page, '削除');
  if (!delPt) return false;
  await page.mouse.click(delPt.x, delPt.y);
  await sleep(1200);
  const confPt = await findTextPointAny(page, '削除');
  if (!confPt) return false;
  await page.mouse.click(confPt.x, confPt.y);
  await sleep(2500);
  await page.reload({ waitUntil: 'domcontentloaded' }).catch(() => undefined);
  await page.waitForLoadState('networkidle').catch(() => undefined);
  await sleep(2000);
  return (await countNotebookCardsByTitle(page, title)) === 0;
}

type Point = { x: number; y: number };

export interface DownloadAudioOptions {
  attempts?: number;
  downloadTimeoutMs?: number;
  menuOpenWaitMs?: number;
  retryWaitMs?: number;
}

// Visible "more_vert" menu buttons, rightmost first. The Studio panel sits
// on the right side of the notebook page, so its audio-player menu is
// usually the rightmost one — but other panels have identical buttons, and
// picking only the rightmost one was how the 2026-12-11 runs opened the
// wrong menu (or none) and missed the download entirely (#260). Callers
// therefore try every candidate until a menu actually shows a download item.
async function findMenuButtonPoints(page: Page): Promise<Point[]> {
  return page.evaluate(() => {
    return Array.from(document.querySelectorAll('button'))
      .filter(
        (e) =>
          (e.textContent ?? '').trim() === 'more_vert' &&
          (e as HTMLElement).offsetParent !== null,
      )
      .map((b) => {
        const r = (b as HTMLElement).getBoundingClientRect();
        return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
      })
      .sort((a, b) => b.x - a.x);
  });
}

// Point of a visible download menu item, or null. Menu items in this app are
// SPANs (not buttons), sometimes with an icon ligature glued to the label,
// so match on contained label text and prefer the smallest element.
async function findDownloadItemPoint(page: Page): Promise<Point | null> {
  return page.evaluate(() => {
    const candidates = Array.from(document.querySelectorAll('*')).filter((e) => {
      const t = (e.textContent ?? '').trim();
      if (!/(^|\s)(ダウンロード|Download)(\s|$)/.test(t)) return false;
      if ((e as HTMLElement).offsetParent === null) return false;
      const r = (e as HTMLElement).getBoundingClientRect();
      return r.width > 0 && r.width < 480 && r.height > 0 && r.height < 96;
    });
    if (candidates.length === 0) return null;
    candidates.sort((a, b) => {
      const ra = (a as HTMLElement).getBoundingClientRect();
      const rb = (b as HTMLElement).getBoundingClientRect();
      return ra.width * ra.height - rb.width * rb.height;
    });
    const r = (candidates[0] as HTMLElement).getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  });
}

/**
 * Download the generated audio, retrying the whole menu interaction.
 *
 * The download-event wait is registered BEFORE the download item is
 * clicked (registering it after the click races the browser and loses the
 * event). Each attempt walks every visible menu button until one reveals a
 * download item; between attempts the page is reloaded, which re-renders
 * the Studio panel with the finished audio. The notebook is left untouched
 * here — cleanup/retention is the caller's decision.
 */
export async function downloadGeneratedAudio(
  page: Page,
  targetPath: string,
  options: DownloadAudioOptions = {},
): Promise<number> {
  const attempts = options.attempts ?? 3;
  const downloadTimeoutMs = options.downloadTimeoutMs ?? 60000;
  const menuOpenWaitMs = options.menuOpenWaitMs ?? 1800;
  const retryWaitMs = options.retryWaitMs ?? 3000;

  for (let attempt = 1; attempt <= attempts; attempt++) {
    const menuPoints = await findMenuButtonPoints(page);
    // null candidate = a download item already visible without any menu.
    const candidates: Array<Point | null> = menuPoints.length > 0 ? menuPoints : [null];

    for (const menuPoint of candidates) {
      if (menuPoint) {
        await page.mouse.click(menuPoint.x, menuPoint.y);
        await sleep(menuOpenWaitMs);
      }
      const downloadPoint = await findDownloadItemPoint(page);
      if (!downloadPoint) {
        await page.keyboard.press('Escape').catch(() => undefined);
        continue;
      }
      const downloadPromise = page
        .waitForEvent('download', { timeout: downloadTimeoutMs })
        .catch(() => null);
      await page.mouse.click(downloadPoint.x, downloadPoint.y);
      const download = await downloadPromise;
      if (!download) {
        await page.keyboard.press('Escape').catch(() => undefined);
        continue;
      }
      await download.saveAs(targetPath);
      if (!fs.existsSync(targetPath)) {
        throw new DownloadFailedError(`Downloaded file not found at ${targetPath}.`);
      }
      const st = fs.statSync(targetPath);
      if (st.size <= 0) {
        throw new DownloadFailedError(`Downloaded file size is 0 bytes: ${targetPath}`);
      }
      return st.size;
    }

    if (attempt < attempts) {
      await page.reload({ waitUntil: 'domcontentloaded' }).catch(() => undefined);
      await page.waitForLoadState('networkidle').catch(() => undefined);
      await sleep(retryWaitMs);
    }
  }

  throw new DownloadFailedError(
    `Download event was not captured after ${attempts} attempt(s).`,
  );
}

export function mapLengthLabel(length: 'short' | 'default' | 'long'): string {
  switch (length) {
    case 'short':
      return '短め';
    case 'default':
      return 'デフォルト';
    case 'long':
      return '長め';
    default:
      return 'デフォルト';
  }
}

export async function runNotebookLmAudio(options: NotebookLmAudioOptions): Promise<NotebookLmAudioResult> {
  const authPath =
    options.authPath ||
    process.env.NOTEBOOKLM_AUTH_PATH ||
    path.resolve(__dirname, '../../../../../credentials/notebooklm-auth.json');
  const timeoutMs = (options.timeoutMinutes ?? 25) * 60 * 1000;
  const keepNotebook = options.keepNotebook ?? false;

  if (!fs.existsSync(authPath)) {
    throw new SessionExpiredError(`Auth file not found at ${authPath}.`);
  }

  const outDir = path.dirname(path.resolve(options.outputPath));
  fs.mkdirSync(outDir, { recursive: true });

  const browser = await firefox.launch({ headless: !(options.headed ?? false) });
  let context;
  try {
    context = await browser.newContext({
      storageState: authPath,
      acceptDownloads: true,
    });
  } catch (e) {
    await browser.close();
    throw new SessionExpiredError(`Failed to create browser context with auth state: ${e instanceof Error ? e.message : String(e)}`);
  }

  const page = await context.newPage();
  let notebookDeleted = false;

  try {
    // 1. Open Gemini Notebook & Session Check
    await page.goto('https://notebook.google.com/', {
      waitUntil: 'domcontentloaded',
      timeout: 60000,
    });
    await page.waitForLoadState('networkidle').catch(() => undefined);
    await sleep(3000);

    const homeUrl = page.url();
    const homeText = await page.evaluate(() => document.body?.innerText?.slice(0, 1500) ?? '');
    const settledHasMarkers = /新しいノートブック|マイ ノートブック|New notebook|My notebooks/.test(homeText);

    if (
      /accounts\.google\.com|Sign in|ログイン|trynow/.test(homeUrl + homeText.slice(0, 300)) ||
      !settledHasMarkers
    ) {
      throw new SessionExpiredError('Session is not signed in or landed on sign-in page.');
    }

    // 2. Create a new notebook
    const createClicked = await clickByText(page, ['Create new', '新規作成', '新しいノートブック']);
    if (!createClicked) {
      const success = await clickExactTextButton(page, '新しいノートブック');
      if (!success) {
        throw new PermanentError('Failed to find create notebook button.', 'CREATE_NOTEBOOK_FAILED');
      }
    }

    await page.waitForLoadState('networkidle').catch(() => undefined);
    await sleep(3000);

    // Set title
    try {
      const titleInput = page.locator('input').first();
      await titleInput.click({ timeout: 5000 }).catch(() => undefined);
      await titleInput.fill(options.title);
      await page.keyboard.press('Enter');
      await sleep(1200);
    } catch {
      // Title setting is best-effort if default title placeholder is used
    }

    // 3. Add source by URL
    await page.keyboard.press('Escape').catch(() => undefined);
    await clickByText(page, ['Add source', 'ソースを追加', 'ソースの追加']);
    await sleep(2000);

    const urlInput = page
      .locator(
        'textarea[aria-label="URL を入力"], input[aria-label="URL を入力"], textarea[placeholder="リンクを貼り付ける"]',
      )
      .first();

    let panelOpen = false;
    for (let attempt = 1; attempt <= 3 && !panelOpen; attempt++) {
      await page.locator('button:has-text("ウェブサイト")').first().click().catch(() => undefined);
      panelOpen = await urlInput
        .waitFor({ state: 'visible', timeout: 6000 })
        .then(() => true)
        .catch(() => false);
    }

    if (!panelOpen) {
      throw new SourceFailedError('URL input panel never appeared.');
    }

    await urlInput.fill(options.sourceUrl);
    const insertBtn = page.locator('button:has-text("挿入")').first();
    const enabled = await page
      .waitForFunction(
        () => {
          const b = Array.from(document.querySelectorAll('button')).find(
            (e) => (e.textContent ?? '').trim() === '挿入',
          ) as HTMLButtonElement | undefined;
          return !!b && !b.disabled;
        },
        { timeout: 15000 },
      )
      .then(() => true)
      .catch(() => false);

    if (!enabled) {
      throw new SourceFailedError('Insert button did not become enabled.');
    }
    await insertBtn.click();

    // Wait for source processing
    const srcDeadline = Date.now() + 5 * 60 * 1000;
    let srcReady = false;
    while (Date.now() < srcDeadline) {
      await sleep(5000);
      const t = await page.evaluate(() => document.body?.innerText ?? '');
      if (!/Processing|処理中/.test(t.slice(0, 4000))) {
        srcReady = true;
        break;
      }
    }

    if (!srcReady) {
      throw new SourceFailedError('Source processing timed out.');
    }

    // 4. Audio Overview customisation
    await page.locator('[aria-label="音声解説"]').first().scrollIntoViewIfNeeded().catch(() => undefined);
    const focusArea = page
      .locator('textarea[aria-label="このエピソードで AI ホストが焦点を当てるべきこと"]')
      .first();

    let dialogOpen = false;
    for (let attempt = 1; attempt <= 3 && !dialogOpen; attempt++) {
      dialogOpen = await focusArea.isVisible().catch(() => false);
      if (dialogOpen) break;
      await page.locator('[aria-label="音声解説"]').first().click().catch(() => undefined);
      dialogOpen = await focusArea
        .waitFor({ state: 'visible', timeout: 10000 })
        .then(() => true)
        .catch(() => false);
    }

    if (!dialogOpen) {
      throw new GenerationTimeoutError('Audio customization dialog never opened.');
    }

    const lengthLabel = mapLengthLabel(options.length);
    await clickExactTextButton(page, lengthLabel);
    await sleep(800);

    if (options.focusText) {
      if (await focusArea.isVisible().catch(() => false)) {
        await focusArea.fill(options.focusText);
      }
    }

    let genClicked = false;
    for (let i = 0; i < 10 && !genClicked; i++) {
      genClicked = await clickExactTextButton(page, '生成');
      if (!genClicked) await sleep(1500);
    }

    if (!genClicked) {
      throw new GenerationTimeoutError('Generate button not found in dialog.');
    }

    // 5. Completion detection (Polling every 15s)
    const genStart = Date.now();
    const genDeadline = genStart + timeoutMs;
    let genDone = false;

    while (Date.now() < genDeadline) {
      await sleep(15000);
      const t = await page.evaluate(() => document.body?.innerText ?? '');
      const hasPlayer = await page
        .locator('audio, [aria-label*="再生"], [aria-label*="Play"]')
        .first()
        .isVisible()
        .catch(() => false);

      if (hasPlayer || /ダウンロード|Download/.test(t)) {
        genDone = true;
        break;
      }
    }

    const generationSeconds = Math.round((Date.now() - genStart) / 1000);
    if (!genDone) {
      throw new GenerationTimeoutError(`Audio generation timed out after ${options.timeoutMinutes ?? 25} minutes.`);
    }

    // 6. Download audio (retries + candidate-menu walk; see #260)
    const targetPath = path.resolve(options.outputPath);
    const fileSizeBytes = await downloadGeneratedAudio(page, targetPath);

    // 7. Cleanup Notebook unless keepNotebook is true.
    // notebookDeleted is reported only when the card is verified gone from
    // the home grid after a reload — never on click attempts alone.
    if (!keepNotebook) {
      try {
        notebookDeleted = await deleteNotebookByTitle(page, options.title);
      } catch (delErr) {
        console.error('Failed to delete notebook during cleanup:', delErr);
        notebookDeleted = false;
      }
    } else {
      notebookDeleted = false;
    }

    await browser.close();

    return {
      success: true,
      notebookTitle: options.title,
      outputPath: targetPath,
      generationSeconds,
      fileSizeBytes,
      notebookDeleted,
    };
  } catch (error: unknown) {
    await browser.close().catch(() => undefined);
    throw error;
  }
}
