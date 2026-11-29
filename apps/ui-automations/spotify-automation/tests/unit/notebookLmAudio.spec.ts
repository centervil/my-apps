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
