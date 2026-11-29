import yargs from 'yargs';
import { hideBin } from 'yargs/helpers';
import fs from 'fs';
import path from 'path';
import * as dotenv from 'dotenv';
import { runNotebookLmAudio, NotebookLmAudioOptions, NotebookLmAudioResult } from './features/notebookLmAudio';
import { mapErrorToExecutionResult, saveExecutionResult } from './utils/resultReporter';

dotenv.config({ path: path.resolve(__dirname, '../../../../.env') });

export const main = async () => {
  const startTime = Date.now();
  const parser = yargs(hideBin(process.argv))
    .option('sourceUrl', {
      type: 'string',
      description: 'Source document raw URL',
      demandOption: true,
    })
    .option('title', {
      type: 'string',
      description: 'Notebook title',
      demandOption: true,
    })
    .option('length', {
      type: 'string',
      choices: ['short', 'default', 'long'] as const,
      description: 'Audio length (short | default | long)',
      demandOption: true,
    })
    .option('focusText', {
      type: 'string',
      description: 'Customization focus prompt text',
    })
    .option('outputPath', {
      type: 'string',
      description: 'Path to save downloaded audio file',
      demandOption: true,
    })
    .option('authPath', {
      type: 'string',
      description: 'Path to storage state auth JSON',
    })
    .option('keepNotebook', {
      type: 'boolean',
      description: 'Keep notebook after success',
      default: false,
    })
    .option('timeoutMinutes', {
      type: 'number',
      description: 'Timeout in minutes for generation',
      default: 25,
    })
    .option('headed', {
      type: 'boolean',
      description: 'Run browser in headed mode',
      default: false,
    })
    .help()
    .strict();

  let requestedTitle = '';
  try {
    const argv = await parser.parse();
    const {
      sourceUrl,
      title,
      length,
      focusText,
      outputPath,
      authPath,
      keepNotebook,
      timeoutMinutes,
      headed,
    } = argv;
    requestedTitle = title as string;

    const resolvedOutputPath = path.resolve(outputPath as string);
    const resultJsonPath = path.resolve(process.cwd(), 'notebooklm-audio-result.json');

    const audioOptions: NotebookLmAudioOptions = {
      sourceUrl: sourceUrl as string,
      title: title as string,
      length: length as 'short' | 'default' | 'long',
      focusText: focusText as string | undefined,
      outputPath: resolvedOutputPath,
      authPath: authPath as string | undefined,
      keepNotebook: keepNotebook as boolean,
      timeoutMinutes: timeoutMinutes as number,
      headed: headed as boolean,
    };

    const result = await runNotebookLmAudio(audioOptions);

    const execResult = {
      success: result.success,
      status: 'SUCCESS' as const,
      exitCode: 0,
      timestamp: new Date().toISOString(),
      durationMs: Date.now() - startTime,
      details: { ...result },
    };

    await saveExecutionResult(execResult, resultJsonPath);
    console.log(JSON.stringify(result, null, 2));
    process.exit(0);
  } catch (error: unknown) {
    console.error('\n❌ NotebookLM Audio CLI process failed.');
    if (error instanceof Error) {
      console.error(error.message);
    }

    const execResult = mapErrorToExecutionResult(error, startTime);
    const resultJsonPath = path.resolve(process.cwd(), 'notebooklm-audio-result.json');

    // Ensure errorCode mapping matches requirements (SESSION_EXPIRED -> exit 2)
    const err = error as Record<string, unknown>;
    const errorCode = (err.code as string) || (error instanceof Error && error.name === 'SessionExpiredError' ? 'SESSION_EXPIRED' : 'UNKNOWN');
    const exitCode = errorCode === 'SESSION_EXPIRED' ? 2 : execResult.exitCode;

    const detailedResult: NotebookLmAudioResult = {
      success: false,
      errorCode,
      notebookTitle: requestedTitle,
      notebookDeleted: false,
      message: error instanceof Error ? error.message : String(error),
    };

    const finalExecResult = {
      ...execResult,
      exitCode,
      errorCode,
      details: { ...detailedResult },
    };

    await saveExecutionResult(finalExecResult, resultJsonPath);
    // Also write notebooklm-audio-result.json explicitly as requested
    await fs.promises.writeFile(resultJsonPath, JSON.stringify(detailedResult, null, 2), 'utf-8');

    console.log(JSON.stringify(detailedResult, null, 2));
    process.exit(exitCode);
  }
};

if (require.main === module) {
  main();
}
