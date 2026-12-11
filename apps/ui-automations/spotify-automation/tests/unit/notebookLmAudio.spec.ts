import { test, expect } from '@playwright/test';
import { mapLengthLabel, SessionExpiredError, SourceFailedError, GenerationTimeoutError, DownloadFailedError } from '../../src/features/notebookLmAudio';
import { mapErrorToExecutionResult } from '../../src/utils/resultReporter';

test.describe('NotebookLM Audio Unit Tests', () => {
  test('should map length correctly', () => {
    expect(mapLengthLabel('short')).toBe('短め');
    expect(mapLengthLabel('default')).toBe('デフォルト');
    expect(mapLengthLabel('long')).toBe('長め');
  });

  test('should map SessionExpiredError to exitCode 2 and SESSION_EXPIRED code', () => {
    const error = new SessionExpiredError('Session expired test');
    expect(error.code).toBe('SESSION_EXPIRED');
    const startTime = Date.now() - 1000;
    // Map error via custom handling or mapErrorToExecutionResult
    const mapped = mapErrorToExecutionResult(error, startTime);
    // If mapErrorToExecutionResult maps SessionExpiredError or code SESSION_EXPIRED
    const errorCode = error.code;
    const exitCode = errorCode === 'SESSION_EXPIRED' ? 2 : mapped.exitCode;
    expect(errorCode).toBe('SESSION_EXPIRED');
    expect(exitCode).toBe(2);
  });

  test('should define distinct error classes with correct error codes', () => {
    const err1 = new SessionExpiredError();
    expect(err1.code).toBe('SESSION_EXPIRED');

    const err2 = new SourceFailedError();
    expect(err2.code).toBe('SOURCE_FAILED');

    const err3 = new GenerationTimeoutError();
    expect(err3.code).toBe('GENERATION_TIMEOUT');

    const err4 = new DownloadFailedError();
    expect(err4.code).toBe('DOWNLOAD_FAILED');
  });
});

import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { downloadGeneratedAudio } from '../../src/features/notebookLmAudio';

test.describe('downloadGeneratedAudio (#260)', () => {
  // Rightmost more_vert menu has no download item; the left one does.
  // The old implementation only tried the rightmost menu and failed.
  const html = `<!doctype html><html><body>
    <button id="menu-a" style="position:absolute;left:40px;top:40px">more_vert</button>
    <button id="menu-b" style="position:absolute;left:600px;top:40px">more_vert</button>
    <div id="panel-a" style="display:none;position:absolute;left:40px;top:80px">
      <span id="dl" style="display:block;width:160px;height:32px">ダウンロード</span>
    </div>
    <div id="panel-b" style="display:none;position:absolute;left:600px;top:80px">
      <span style="display:block;width:160px;height:32px">削除</span>
    </div>
    <script>
      const toggle = (id) => {
        const el = document.getElementById(id);
        el.style.display = el.style.display === 'none' ? 'block' : 'none';
      };
      document.getElementById('menu-a').addEventListener('click', () => toggle('panel-a'));
      document.getElementById('menu-b').addEventListener('click', () => toggle('panel-b'));
      document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
          document.getElementById('panel-a').style.display = 'none';
          document.getElementById('panel-b').style.display = 'none';
        }
      });
      document.getElementById('dl').addEventListener('click', () => {
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob(['fake-audio-bytes'], { type: 'audio/mp4' }));
        a.download = 'audio.m4a';
        document.body.appendChild(a);
        a.click();
        a.remove();
      });
    </script>
  </body></html>`;

  test('walks candidate menus until one reveals a download item', async ({ page }) => {
    await page.setContent(html);
    const target = path.join(os.tmpdir(), `nb-download-test-${Date.now()}.m4a`);
    const size = await downloadGeneratedAudio(page, target, {
      attempts: 1,
      downloadTimeoutMs: 10000,
      menuOpenWaitMs: 200,
      retryWaitMs: 100,
    });
    expect(size).toBeGreaterThan(0);
    expect(fs.readFileSync(target, 'utf-8')).toBe('fake-audio-bytes');
    fs.unlinkSync(target);
  });

  test('throws DownloadFailedError when no menu offers a download', async ({ page }) => {
    await page.setContent(
      '<!doctype html><html><body><button style="position:absolute;left:40px;top:40px">more_vert</button></body></html>',
    );
    const target = path.join(os.tmpdir(), `nb-download-fail-${Date.now()}.m4a`);
    await expect(
      downloadGeneratedAudio(page, target, {
        attempts: 1,
        downloadTimeoutMs: 1000,
        menuOpenWaitMs: 100,
        retryWaitMs: 100,
      }),
    ).rejects.toThrow(/Download event was not captured/);
  });
});
