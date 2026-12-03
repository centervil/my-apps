// Diag: inspect the Add-source > Website panel of the spike test notebook.
import { firefox } from '@playwright/test';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function dump(page: any, label: string): Promise<void> {
  const data = await page.evaluate(() => {
    const inputs = Array.from(document.querySelectorAll('input, textarea')).map(
      (e: any) => ({
        tag: e.tagName,
        type: e.getAttribute('type'),
        placeholder: e.getAttribute('placeholder'),
        aria: e.getAttribute('aria-label'),
        visible: e.offsetParent !== null,
        value: (e.value ?? '').slice(0, 60),
      }),
    );
    const buttons = Array.from(document.querySelectorAll('button')).map(
      (e: any) => ({
        text: (e.textContent ?? '').trim().replace(/\s+/g, ' ').slice(0, 40),
        disabled: e.disabled,
        visible: e.offsetParent !== null,
      }),
    ).filter((b: any) => b.text.length > 0);
    return { inputs, buttons };
  });
  console.log(`[diag] ${label}: ${JSON.stringify(data, null, 1)}`);
}

async function main(): Promise<void> {
  const authPath = process.env.NOTEBOOKLM_AUTH_PATH ?? '';
  const notebookUrl =
    'https://notebook.google.com/notebook/25a9af29-9d84-48b8-9420-ec15ca2fe357';
  const sourceUrl =
    'https://raw.githubusercontent.com/centervil/my-docs/refs/heads/main/security-news/cybersecurity_news_2026-11-21.md';
  const browser = await firefox.launch({ headless: true });
  const context = await browser.newContext({ storageState: authPath });
  const page = await context.newPage();
  await page.goto(notebookUrl, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForLoadState('networkidle').catch(() => undefined);
  await sleep(3000);
  const addBtn = page.locator('button:has-text("ソースを追加")').first();
  await addBtn.click();
  await sleep(2000);
  const webBtn = page.locator('button:has-text("ウェブサイト")').first();
  await webBtn.click();
  await sleep(2000);
  await dump(page, 'website-panel-before-fill');
  // Fill every visible text/url input with the URL, one at a time, dumping after each.
  const inputs = page.locator('input:visible');
  const count = await inputs.count();
  console.log(`[diag] visible inputs: ${count}`);
  for (let i = 0; i < count; i++) {
    await inputs.nth(i).fill(sourceUrl).catch((e) => console.log(`[diag] fill ${i} failed: ${e}`));
    await sleep(800);
    await dump(page, `after-fill-input-${i}`);
    await inputs.nth(i).fill('').catch(() => undefined);
  }
  await page.screenshot({ path: '/home/devuser/workspace/notebooklm-spike-out/diag-website-panel.png', fullPage: false }).catch(() => undefined);
  await browser.close();
  console.log('[diag] DONE');
}

main().catch((e) => {
  console.error('[diag] fatal:', e);
  process.exit(1);
});
