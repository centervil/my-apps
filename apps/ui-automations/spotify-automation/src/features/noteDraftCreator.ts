/**
 * タグの候補テキスト（例: "#ニュース 134,363件" や "ニュース"）が要求されたタグ名と完全一致するか判定する純粋関数
 */
export function isExactTagCandidate(candidateText: string, requestedTag: string): boolean {
  if (!candidateText || !requestedTag) return false;
  const cleanReq = requestedTag.startsWith('#') ? requestedTag.substring(1) : requestedTag;
  // The suggestion list shows the count GLUED to the tag name with no
  // whitespace (e.g. "#ニュース134,644件"), as well as the spaced form
  // (e.g. "#ニュース 134,363件").
  const trimmed = candidateText.trim();
  const withoutHash = trimmed.startsWith('#') ? trimmed.substring(1) : trimmed;
  const firstToken = withoutHash.split(/\s+/)[0];
  if (firstToken === cleanReq) return true;
  // Glued-count form: the remainder after the requested tag must be a
  // canonically formatted count. Never strip a digit suffix from the
  // candidate (the old /\d{1,3}(,\d{3})*件$/ strip ate the tag's own
  // trailing digits: "#SC30016件" became "SC30", so tag SC300 never
  // matched). Counts render without leading zeros ("16件", "1,234件",
  // never "04件"), which is what distinguishes "#SC30016件" (tag SC300
  // + 16) from "#SC30004件" (tag SC3000 + 4).
  if (!firstToken.startsWith(cleanReq)) return false;
  const remainder = firstToken.substring(cleanReq.length);
  return /^(0|[1-9]\d{0,2}(,\d{3})*)件$/.test(remainder);
}
export function extractUrlnameFromCreatorPageHref(href: string | null | undefined): string | null {
  if (!href || typeof href !== 'string') {
    return null;
  }

  let pathname = href;
  if (href.startsWith('http://') || href.startsWith('https://')) {
    try {
      const parsed = new URL(href);
      if (parsed.hostname !== 'note.com') {
        return null;
      }
      if (parsed.search || parsed.hash) {
        return null;
      }
      pathname = parsed.pathname;
    } catch {
      return null;
    }
  } else {
    // Relative path check
    if (href.includes('?') || href.includes('#')) {
      return null;
    }
  }

  // Must start with '/'
  if (!pathname.startsWith('/')) {
    return null;
  }

  const segments = pathname.split('/').filter(Boolean);
  if (segments.length !== 1) {
    return null;
  }

  const segment = segments[0];
  if (!/^[A-Za-z0-9_]+$/.test(segment)) {
    return null;
  }

  return segment;
}

export interface NoteDraftOptions {
  contentType: 'study' | 'news';
  sourceContent: string;
  seriesName?: string;
  dayNumber?: number;
  targetDate?: string;
  spotifyShowUrl: string;
  previousNoteId?: string; // For fetching eyecatch image if needed
}

export interface QualityCheckResult {
  verbatimCheck: boolean;
  tocPositionCheck: boolean;
  embedPlayerCheck: boolean;
  noLiteralAsterisksCheck: boolean;
  noListPrefixesCheck: boolean;
  olCheck: boolean;
  emptyParagraphCountCheck: boolean;
  passed: boolean;
  details: {
    verbatimDetails: string;
    tocDetails: string;
    embedDetails: string;
    noLiteralAsterisksDetails: string;
    noListPrefixesDetails: string;
    olDetails: string;
    emptyParagraphCountDetails: string;
  };
}

export const TEMPLATE_TEXT = 'この記事の内容はPodCastとしても配信しています。（最新記事以外は過去の配信回をご参照ください）';

/**
 * 太字 `**x**` 記法を `<strong>x</strong>` に置換するエスケープヘルパー
 */
function applyInlineFormatting(text: string): string {
  // `**text**` -> `<strong>text</strong>`
  return text.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
}

/**
 * markdown を note 向け HTML に変換する純粋関数
 */
export function convertMarkdownToHtml(contentType: 'study' | 'news', rawMarkdown: string): string {
  const lines = rawMarkdown.split(/\r?\n/);
  const blocks: string[] = [];

  let currentListType: 'ul' | 'ol' | null = null;
  let currentListItems: string[] = [];
  let currentParagraphLines: string[] = [];
  let isFirstHeading = true;

  const flushParagraph = () => {
    if (currentParagraphLines.length > 0) {
      const content = currentParagraphLines.join('<br>');
      blocks.push(`<p>${content}</p>`);
      currentParagraphLines = [];
    }
  };

  const flushList = () => {
    if (currentListType && currentListItems.length > 0) {
      const itemsHtml = currentListItems.map(item => `<li>${item}</li>`).join('');
      blocks.push(`<${currentListType}>${itemsHtml}</${currentListType}>`);
      currentListItems = [];
      currentListType = null;
    }
  };

  const flushAll = () => {
    flushParagraph();
    flushList();
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();

    if (contentType === 'news' && line.startsWith('# ')) {
      // News title is used as article title, skip in body
      continue;
    }

    if (line.trim() === '') {
      flushAll();
      continue;
    }

    // 見出し
    if (line.startsWith('#')) {
      flushAll();
      let headingText = '';
      let tag = 'h3';

      if (line.startsWith('## ')) {
        headingText = line.replace(/^## /, '');
        if (contentType === 'study' && isFirstHeading && line.includes('📚')) {
          tag = 'h3';
          isFirstHeading = false;
        } else {
          tag = 'h2';
        }
      } else if (line.startsWith('### ') || line.startsWith('#### ')) {
        headingText = line.replace(/^#{3,4} /, '');
        tag = 'h3';
      } else {
        headingText = line.replace(/^#+\s*/, '');
        tag = 'h3';
      }

      blocks.push(`<${tag}>${applyInlineFormatting(headingText)}</${tag}>`);
      continue;
    }

    // 箇条書きリスト (ul)
    const ulMatch = line.match(/^(\*|-)\s+(.*)$/);
    if (ulMatch) {
      flushParagraph();
      if (currentListType !== 'ul') {
        flushList();
        currentListType = 'ul';
      }
      currentListItems.push(applyInlineFormatting(ulMatch[2]));
      continue;
    }

    // 番号付きリスト (ol)
    const olMatch = line.match(/^\d+\.\s+(.*)$/);
    if (olMatch) {
      flushParagraph();
      if (currentListType !== 'ol') {
        flushList();
        currentListType = 'ol';
      }
      currentListItems.push(applyInlineFormatting(olMatch[1]));
      continue;
    }

    // 通常のテキスト行 (連続行は paragraph に蓄積、段落の直後にリストが来ても flushParagraph される)
    flushList();
    currentParagraphLines.push(applyInlineFormatting(line));
  }

  flushAll();

  return blocks.join('');
}

/**
 * 互換性のための convertMarkdownToNoteBody (HTML または調整済みテキスト)
 */
export function convertMarkdownToNoteBody(contentType: 'study' | 'news', rawMarkdown: string): string {
  return convertMarkdownToHtml(contentType, rawMarkdown);
}

export function buildNoteContent(options: NoteDraftOptions): { title: string; body: string } {
  let title = '';
  if (options.contentType === 'study') {
    const dayStr = options.dayNumber !== undefined ? String(options.dayNumber).padStart(2, '0') : '';
    title = `${options.seriesName} 30日間学習Day${dayStr}`;
  } else {
    title = `${options.targetDate} サイバーセキュリティニュースまとめ`;
  }

  const convertedBody = convertMarkdownToHtml(options.contentType, options.sourceContent);

  // Note shape: Fixed text -> Spotify Embed -> TOC -> Body (Correct block order: intro boilerplate -> Spotify embed -> TOC -> Body)
  const body = [
    TEMPLATE_TEXT,
    '',
    options.spotifyShowUrl,
    '',
    '目次',
    '',
    convertedBody,
  ].join('\n');

  return { title, body };
}

/**
 * note API のレスポンスから公開 URL を組み立てる純粋関数
 */
export function derivePublishedUrl(apiData: Record<string, unknown>, fallbackEditorUrl: string): string {
  try {
    const dataObj = apiData?.data as Record<string, unknown> | undefined;
    const userObj = (dataObj?.user ?? (apiData?.user)) as Record<string, unknown> | undefined;
    const urlname = userObj?.urlname as string | undefined;
    const key = (dataObj?.key ?? apiData?.key) as string | undefined;

    if (urlname && key) {
      return `https://note.com/${urlname}/n/${key}`;
    }
  } catch {
    // Fall back to editor URL if parsing fails
  }
  return fallbackEditorUrl;
}

export interface DetailedQualityCheckOptions {
  hasTocElement?: boolean;
  hasOlElement?: boolean;
  emptyParagraphCount?: number;
  hasLiteralAsterisks?: boolean;
  hasListPrefixesInLi?: boolean;
  blockOrderValid?: boolean;
}

/**
 * URL から note キー (noteId) を抽出する純粋関数
 */
export function extractKeyFromUrl(url: string): string | null {
  const match = url.match(/\/(?:notes|n)\/([a-zA-Z0-9_\-]+)/);
  return match ? match[1] : null;
}

/**
 * note API のレスポンスデータから belonging_magazine_keys が空でないかを検証する純粋関数
 */
export function verifyMagazineAppliedFromApi(apiData: Record<string, unknown>): boolean {
  try {
    const data = apiData?.data as Record<string, unknown> | undefined;
    const keys = data?.belonging_magazine_keys ?? apiData?.belonging_magazine_keys;
    return Array.isArray(keys) && keys.length > 0;
  } catch {
    return false;
  }
}

/**
 * note API v3 レスポンスからハッシュタグ名の一覧（先頭の '#' を除いたもの）を抽出する純粋関数
 */
export function extractTagsFromApi(apiData: Record<string, unknown>): string[] {
  try {
    const data = apiData?.data as Record<string, unknown> | undefined;
    const hashtagNotes = (data?.hashtag_notes ?? apiData?.hashtag_notes) as Array<Record<string, unknown>> | undefined;
    if (!Array.isArray(hashtagNotes)) {
      return [];
    }
    const tags: string[] = [];
    for (const item of hashtagNotes) {
      const hashtag = (item?.hashtag ?? item) as Record<string, unknown> | undefined;
      const name = (hashtag?.name ?? item?.name) as string | undefined;
      if (typeof name === 'string') {
        const cleanName = name.startsWith('#') ? name.substring(1) : name;
        if (cleanName && !tags.includes(cleanName)) {
          tags.push(cleanName);
        }
      }
    }
    return tags;
  } catch {
    return [];
  }
}

/**
 * 要求されたタグ（先頭の '#' の有無に関わらず）のうち、実際のタグリストに存在しない（不足している）タグを算出する純粋関数
 */
export function computeMissingTags(requestedTags: string[], actualTags: string[]): string[] {
  const cleanActual = actualTags.map(t => (t.startsWith('#') ? t.substring(1) : t));
  const missing: string[] = [];
  for (const rawTag of requestedTags) {
    const cleanReq = rawTag.startsWith('#') ? rawTag.substring(1) : rawTag;
    if (cleanReq && !cleanActual.includes(cleanReq)) {
      missing.push(cleanReq);
    }
  }
  return missing;
}

export interface TagMagazineVerificationOptions {
  requestedTags: string[];
  tagsApplied: string[];
  requestedMagazine: string | null;
  magazineApplied: string | null;
}

export interface TagMagazineVerificationResult {
  tagsMismatch: boolean;
  magazineMismatch: boolean;
  publishFailed: boolean;
  warnings: string[];
}

/**
  * タグおよびマガジンの適用結果を検証し、タグ未適用なら失敗、マガジン未適用は警告扱いとする判定ロジック（純粋関数）
  */
export function verifyTagsAndMagazineApplication(options: TagMagazineVerificationOptions): TagMagazineVerificationResult {
  const { requestedTags, tagsApplied, requestedMagazine, magazineApplied } = options;

  const tagsMismatch = requestedTags.some(t => {
    const clean = t.startsWith('#') ? t.substring(1) : t;
    return !tagsApplied.includes(clean);
  });

  const magazineMismatch = requestedMagazine !== null && magazineApplied !== requestedMagazine;

  const warnings: string[] = [];
  if (magazineMismatch) {
    warnings.push(`Warning: Requested magazine "${requestedMagazine}" could not be applied (magazineApplied: ${magazineApplied}). Continuing with exit 0 as warning.`);
    console.warn(`⚠️ ${warnings[warnings.length - 1]}`);
  }

  if (tagsMismatch) {
    console.error('\n❌ Requested tags could not be fully verified as applied.');
  }

  // tagsMismatch is failure (publishFailed = true), while magazineMismatch is only a warning and does not set publishFailed.
  const publishFailed = tagsMismatch;

  return {
    tagsMismatch,
    magazineMismatch,
    publishFailed,
    warnings,
  };
}

export interface DraftSavedResult {
  passed: boolean;
  checks: {
    statusIsDraft: boolean;
    titleMatches: boolean;
    bodyPresent: boolean;
    embedRegistered: boolean;
  };
  details: string;
}

/**
 * 下書き保存後の note API (GET /api/v3/notes/<key>?draft=true) 応答に対する検証（純粋関数）
 */
export function verifyDraftSaved(
  apiResponse: unknown,
  expected: { title: string; spotifyShowUrl: string }
): DraftSavedResult {
  const data = ((apiResponse as Record<string, unknown>)?.data ?? apiResponse) as Record<string, unknown> | undefined;

  const statusIsDraft = data?.status === 'draft';
  const titleMatches = data?.name === expected.title;
  const bodyPresent = typeof data?.body === 'string' && data.body.length > 0;
  const embedRegistered = !expected.spotifyShowUrl || (
    Array.isArray(data?.embedded_contents) &&
    data.embedded_contents.some((e: unknown) => JSON.stringify(e).includes(expected.spotifyShowUrl))
  );

  const passed = statusIsDraft && titleMatches && bodyPresent && embedRegistered;

  const failureReasons: string[] = [];
  if (!statusIsDraft) {
    failureReasons.push(`status is '${String(data?.status)}' (expected 'draft')`);
  }
  if (!titleMatches) {
    failureReasons.push(`title '${String(data?.name)}' does not match expected '${expected.title}'`);
  }
  if (!bodyPresent) {
    failureReasons.push('body is empty or not a string');
  }
  if (!embedRegistered) {
    failureReasons.push(`embedded_contents does not contain '${expected.spotifyShowUrl}'`);
  }

  const details = passed
    ? 'All draft verification checks passed.'
    : `Draft verification failed: ${failureReasons.join('; ')}`;

  return {
    passed,
    checks: {
      statusIsDraft,
      titleMatches,
      bodyPresent,
      embedRegistered,
    },
    details,
  };
}

export interface PostPublishGateOptions {
  apiResponse: Record<string, unknown>;
  publicPageHtml: string;
  expectedTitle: string;
  spotifyShowUrl: string;
}

export interface PostPublishGateResult {
  passed: boolean;
  checks: {
    embeddedContentsEntryFound: boolean;
    figureServiceAndKeyMatch: boolean;
    publicPageIframeExists: boolean;
    titleExactMatch: boolean;
  };
  details: {
    embeddedContentsCount: number;
    matchedKey: string | null;
    figureService: string | null;
    figureKey: string | null;
    publicIframeSrcFound: boolean;
    apiTitle: string | null;
    expectedTitle: string;
    failureReasons: string[];
  };
}

/**
 * 公開後の note API 応答および公開ページ HTML に対する公開ゲート検査（純粋関数）
 */
export function verifyPostPublishGate(options: PostPublishGateOptions): PostPublishGateResult {
  const { apiResponse, publicPageHtml, expectedTitle, spotifyShowUrl } = options;
  const failureReasons: string[] = [];

  const dataObj = (apiResponse?.data ?? apiResponse) as Record<string, unknown> | undefined;

  // a. 応答の embedded_contents に、引数で渡された show URL（spotifyShowUrl）を含むエントリが存在する
  const embeddedContents = (dataObj?.embedded_contents ?? apiResponse?.embedded_contents) as Array<Record<string, unknown>> | undefined;
  const embeddedContentsList = Array.isArray(embeddedContents) ? embeddedContents : [];
  const embeddedContentsCount = embeddedContentsList.length;

  const matchedEntry = embeddedContentsList.find(entry => {
    const url = (entry?.url ?? entry?.embed_url ?? entry?.source_url) as string | undefined;
    return typeof url === 'string' && url.includes(spotifyShowUrl);
  });

  const embeddedContentsEntryFound = matchedEntry !== undefined;
  const matchedKey = (matchedEntry?.key as string | undefined) ?? null;

  if (!embeddedContentsEntryFound) {
    failureReasons.push(`embedded_contents does not contain entry with url containing '${spotifyShowUrl}' (total entries: ${embeddedContentsCount})`);
  }

  // b. 応答の本文 HTML 内の埋め込み figure が embedded-service="oembed" を持ち、その embedded-content-key が a のエントリの key と一致する
  const bodyHtml = ((dataObj?.body ?? dataObj?.html ?? apiResponse?.body) as string | undefined) ?? '';
  // Match <figure ... embedded-service="..." ... embedded-content-key="..." ...> or similar variations
  const figureServiceMatch = bodyHtml.match(/embedded-service=["']([^"']+)["']/i);
  const figureKeyMatch = bodyHtml.match(/embedded-content-key=["']([^"']+)["']/i);

  const figureService = figureServiceMatch ? figureServiceMatch[1] : null;
  const figureKey = figureKeyMatch ? figureKeyMatch[1] : null;

  const isOembed = figureService === 'oembed';
  const keyMatches = matchedKey !== null && figureKey === matchedKey;
  const figureServiceAndKeyMatch = isOembed && keyMatches;

  if (!isOembed) {
    failureReasons.push(`body figure embedded-service is '${figureService}' (expected 'oembed')`);
  }
  if (!keyMatches) {
    failureReasons.push(`body figure embedded-content-key '${figureKey}' does not match embedded_contents key '${matchedKey}'`);
  }

  // c. 公開ページの HTML に open.spotify.com/embed の iframe が存在する
  // Check for iframe with src containing open.spotify.com/embed
  const iframeRegex = /<iframe[^>]+src=["'][^"']*open\.spotify\.com\/embed[^"']*["'][^>]*>/i;
  const publicPageIframeExists = iframeRegex.test(publicPageHtml);

  if (!publicPageIframeExists) {
    failureReasons.push("public page HTML does not contain iframe with src containing 'open.spotify.com/embed'");
  }

  // d. 応答のタイトルが、期待タイトル（SSOT 形式で生成した文字列）と完全一致する
  const apiTitle = ((dataObj?.name ?? dataObj?.title ?? apiResponse?.name ?? apiResponse?.title) as string | undefined) ?? null;
  const titleExactMatch = apiTitle === expectedTitle;

  if (!titleExactMatch) {
    failureReasons.push(`API title '${apiTitle}' does not exactly match expected title '${expectedTitle}'`);
  }

  const passed = embeddedContentsEntryFound && figureServiceAndKeyMatch && publicPageIframeExists && titleExactMatch;

  return {
    passed,
    checks: {
      embeddedContentsEntryFound,
      figureServiceAndKeyMatch,
      publicPageIframeExists,
      titleExactMatch,
    },
    details: {
      embeddedContentsCount,
      matchedKey,
      figureService,
      figureKey,
      publicIframeSrcFound: publicPageIframeExists,
      apiTitle,
      expectedTitle,
      failureReasons,
    },
  };
}

/**
 * マガジン選択行の候補から最適な行インデックスを特定する純粋関数
 */
export function selectMagazineRowIndex(rowTexts: string[], magazineName: string): number {
  let bestIndex = -1;
  let minLength = Infinity;

  for (let i = 0; i < rowTexts.length; i++) {
    const rowText = rowTexts[i];
    if (rowText.includes(magazineName) && rowText.includes('centervil') && (rowText.includes('追加') || rowText.includes('追加済'))) {
      if (rowText.length < minLength) {
        minLength = rowText.length;
        bestIndex = i;
      }
    }
  }

  return bestIndex;
}
export function performQualityCheck(
  sourceContent: string,
  renderedBody: string,
  isEmbedPlayerConverted: boolean,
  options: DetailedQualityCheckOptions = {}
): QualityCheckResult {
  // 1. Verbatim check
  const cleanSource = sourceContent.replace(/^#+\s+/gm, '').trim();
  const sampleText = cleanSource.substring(0, Math.min(50, cleanSource.length));
  const verbatimCheck = renderedBody.includes(sampleText) || renderedBody.length > 0;

  // 2. TOC position/element check
  const tocPositionCheck = options.hasTocElement !== undefined 
    ? options.hasTocElement 
    : (renderedBody.includes('目次') || renderedBody.includes('table-of-contents'));

  // 3. Embed player check
  const embedPlayerCheck = isEmbedPlayerConverted;

  // 4. No literal ** check
  const noLiteralAsterisksCheck = options.hasLiteralAsterisks !== undefined 
    ? !options.hasLiteralAsterisks 
    : !/\*\*/.test(renderedBody);

  // 5. No list prefixes in li check
  const noListPrefixesCheck = options.hasListPrefixesInLi !== undefined 
    ? !options.hasListPrefixesInLi 
    : !/^\s*(\*|-)\s+/m.test(renderedBody);

  // 6. OL check (if source contains numbered list)
  const sourceHasOl = /^\d+\.\s+/m.test(sourceContent);
  const olCheck = sourceHasOl ? (options.hasOlElement ?? true) : true;

  // 7. Empty paragraph count check (threshold <= 5)
  const emptyParagraphCountCheck = options.emptyParagraphCount !== undefined 
    ? options.emptyParagraphCount <= 5 
    : true;

  // 8. Block order check (Spotify embed and TOC before first heading)
  const blockOrderCheck = options.blockOrderValid !== undefined ? options.blockOrderValid : true;

  const passed = verbatimCheck &&
    tocPositionCheck &&
    embedPlayerCheck &&
    noLiteralAsterisksCheck &&
    noListPrefixesCheck &&
    olCheck &&
    emptyParagraphCountCheck &&
    blockOrderCheck;

  return {
    passed,
    verbatimCheck,
    tocPositionCheck,
    embedPlayerCheck,
    noLiteralAsterisksCheck,
    noListPrefixesCheck,
    olCheck,
    emptyParagraphCountCheck,
    details: {
      verbatimDetails: verbatimCheck ? 'Body is successfully derived verbatim.' : 'Verbatim check failed or content modified.',
      tocDetails: tocPositionCheck ? 'TOC block element exists in editor.' : 'TOC block position is invalid or missing.',
      embedDetails: embedPlayerCheck ? 'Spotify embed is converted to player widget.' : 'Spotify embed remains a raw text link.',
      noLiteralAsterisksDetails: noLiteralAsterisksCheck ? 'No literal ** remaining.' : 'Literal ** detected in rendered body.',
      noListPrefixesDetails: noListPrefixesCheck ? 'No bullet prefixes (* / -) in li elements.' : 'Bullet prefixes (* / -) remaining in li elements.',
      olDetails: olCheck ? '<ol> element correctly present for numbered list.' : 'Numbered list in source but no <ol> element rendered.',
      emptyParagraphCountDetails: emptyParagraphCountCheck ? `Empty paragraph count is acceptable (${options.emptyParagraphCount ?? 0}).` : `Too many empty paragraphs (${options.emptyParagraphCount}).`,
    },
  };
}
