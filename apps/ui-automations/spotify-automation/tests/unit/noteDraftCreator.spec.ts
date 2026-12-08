import { test, expect } from '@playwright/test';
import { convertMarkdownToHtml, convertMarkdownToNoteBody, buildNoteContent, performQualityCheck, derivePublishedUrl,   extractTagsFromApi,
  computeMissingTags, verifyMagazineAppliedFromApi, verifyPostPublishGate, verifyDraftSaved, selectMagazineRowIndex, extractUrlnameFromCreatorPageHref, verifyTagsAndMagazineApplication, isExactTagCandidate } from '../../src/features/noteDraftCreator';

test.describe('Note Draft Creator Unit Tests', () => {
  test('convertMarkdownToHtml should handle heading mapping correctly', () => {
    const raw = '## 📚 今日のテーマ\nSome intro\n## 📖 解説\nDetails\n### サブトピック\nText\n#### マイナー';
    const html = convertMarkdownToHtml('study', raw);
    expect(html).toContain('<h3>📚 今日のテーマ</h3>');
    expect(html).toContain('<h2>📖 解説</h2>');
    expect(html).toContain('<h3>サブトピック</h3>');
    expect(html).toContain('<h3>マイナー</h3>');
  });

  test('convertMarkdownToHtml should handle ul and ol lists correctly', () => {
    const raw = '* Item A\n- Item B\n1. First\n2. Second';
    const html = convertMarkdownToHtml('study', raw);
    expect(html).toContain('<ul><li>Item A</li><li>Item B</li></ul>');
    expect(html).toContain('<ol><li>First</li><li>Second</li></ol>');
  });

  test('convertMarkdownToHtml should handle bold text and bold-only lines', () => {
    const raw = '**Bold Title**\nNormal text with **strong** word.';
    const html = convertMarkdownToHtml('study', raw);
    expect(html).toContain('<p><strong>Bold Title</strong><br>Normal text with <strong>strong</strong> word.</p>');
  });

  test('convertMarkdownToHtml should process numbered lists directly following a paragraph without empty line', () => {
    const raw = 'Paragraph line\n1. First item\n2. Second item';
    const html = convertMarkdownToHtml('study', raw);
    expect(html).toContain('<p>Paragraph line</p>');
    expect(html).toContain('<ol><li>First item</li><li>Second item</li></ol>');
  });

  test('convertMarkdownToHtml should eliminate unnecessary empty paragraphs for empty lines', () => {
    const raw = 'Line 1\n\n\nLine 2';
    const html = convertMarkdownToHtml('study', raw);
    expect(html).toBe('<p>Line 1</p><p>Line 2</p>');
    expect(html).not.toContain('<p></p>');
  });

  test('convertMarkdownToNoteBody should correctly map headings for study content', () => {
    const raw = '## 📚 今日のテーマ\nSome intro\n## 📖 解説\nDetails\n### サブトピック\nText';
    const converted = convertMarkdownToNoteBody('study', raw);
    expect(converted).toContain('<h3>📚 今日のテーマ</h3>');
    expect(converted).toContain('<h2>📖 解説</h2>');
    expect(converted).toContain('<h3>サブトピック</h3>');
  });

  test('convertMarkdownToNoteBody should omit top-level heading for news content', () => {
    const raw = '# 2025年6月10日 ニュースまとめ\n## ニュース概要\nDetails';
    const converted = convertMarkdownToNoteBody('news', raw);
    expect(converted).not.toContain('2025年6月10日 ニュースまとめ');
    expect(converted).toContain('<h2>ニュース概要</h2>');
  });

  test('buildNoteContent should build correct structure with template, embed, TOC, and body conforming to SSOT note_title_format', () => {
    const result = buildNoteContent({
      contentType: 'study',
      sourceContent: '## 📚 テーマ\n本文です',
      seriesName: 'CRISC',
      dayNumber: 3,
      spotifyShowUrl: 'https://open.spotify.com/show/12345',
    });

    expect(result.title).toBe('CRISC 30日間学習Day03');
    expect(result.body.startsWith('この記事の内容はPodCastとしても配信しています')).toBe(true);
    expect(result.body).toContain('https://open.spotify.com/show/12345');
    expect(result.body).toContain('目次');
    expect(result.body).toContain('<h3>📚 テーマ</h3>');
  });

  test('performQualityCheck should pass when all strict conditions are met', () => {
    const source = '## 📚 テーマ\n1. 項目1\nテスト本文のコンテンツ。';
    const rendered = `この記事の内容はPodCastとしても配信しています。
https://open.spotify.com/show/12345
目次
### 📚 テーマ
1. 項目1
テスト本文のコンテンツ。`;

    const qc = performQualityCheck(source, rendered, true, {
      hasTocElement: true,
      hasOlElement: true,
      emptyParagraphCount: 2,
      hasLiteralAsterisks: false,
      hasListPrefixesInLi: false,
    });
    expect(qc.passed).toBe(true);
    expect(qc.verbatimCheck).toBe(true);
    expect(qc.tocPositionCheck).toBe(true);
    expect(qc.embedPlayerCheck).toBe(true);
    expect(qc.noLiteralAsterisksCheck).toBe(true);
    expect(qc.noListPrefixesCheck).toBe(true);
    expect(qc.olCheck).toBe(true);
    expect(qc.emptyParagraphCountCheck).toBe(true);
  });

  test('performQualityCheck should fail if strict checks detect quality issues', () => {
    const source = '## 📚 テーマ\n1. 項目1\n**太字**';
    const rendered = `本文
**太字**
* リスト先頭記号`;

    const qc = performQualityCheck(source, rendered, true, {
      hasTocElement: false,
      hasOlElement: false,
      emptyParagraphCount: 8,
      hasLiteralAsterisks: true,
      hasListPrefixesInLi: true,
    });

    expect(qc.passed).toBe(false);
    expect(qc.tocPositionCheck).toBe(false);
    expect(qc.noLiteralAsterisksCheck).toBe(false);
    expect(qc.noListPrefixesCheck).toBe(false);
    expect(qc.olCheck).toBe(false);
    expect(qc.emptyParagraphCountCheck).toBe(false);
  });

  test('derivePublishedUrl should construct correct public URL when apiData has user.urlname and key', () => {
    const apiData = {
      data: {
        key: 'n0e484c8e0206',
        user: {
          urlname: 'clever_chives813'
        }
      }
    };
    const fallback = 'https://editor.note.com/notes/n0e484c8e0206/publish/';
    const result = derivePublishedUrl(apiData, fallback);
    expect(result).toBe('https://note.com/clever_chives813/n/n0e484c8e0206');
  });

  test('derivePublishedUrl should fall back to fallbackEditorUrl if apiData is missing urlname or key', () => {
    const apiData = { data: { key: 'n0e484c8e0206' } };
    const fallback = 'https://editor.note.com/notes/n0e484c8e0206/publish/';
    const result = derivePublishedUrl(apiData, fallback);
    expect(result).toBe(fallback);
  });

  test('extractTagsFromApi should correctly extract tag names and strip leading #', () => {
    const apiData = {
      data: {
        hashtag_notes: [
          { hashtag: { name: '#ニュース' } },
          { hashtag: { name: 'セキュリティ' } },
          { name: '#ニュース' }, // duplicate or alternative structure
        ],
      },
    };
    expect(extractTagsFromApi(apiData)).toEqual(['ニュース', 'セキュリティ']);

    const apiDataEmpty = { data: { hashtag_notes: [] } };
    expect(extractTagsFromApi(apiDataEmpty)).toEqual([]);

    const apiDataInvalid = {};
    expect(extractTagsFromApi(apiDataInvalid)).toEqual([]);
  });

  test('computeMissingTags should correctly identify missing tags with and without # prefix', () => {
    const requested = ['#ニュース', 'セキュリティ', '#クラウド'];
    const actual = ['セキュリティ', 'ニュース'];

    const missing = computeMissingTags(requested, actual);
    expect(missing).toEqual(['クラウド']);

    const requestedAllPresent = ['ニュース', '#セキュリティ'];
    expect(computeMissingTags(requestedAllPresent, actual)).toEqual([]);
  });

  test('verifyTagsAndMagazineApplication should treat magazine mismatch as warning (publishFailed = false) while tagsMismatch causes failure (publishFailed = true)', () => {
    // Case 1: Both tags and magazine match
    const res1 = verifyTagsAndMagazineApplication({
      requestedTags: ['ニュース'],
      tagsApplied: ['ニュース'],
      requestedMagazine: 'SC-300 30日間学習',
      magazineApplied: 'SC-300 30日間学習',
    });
    expect(res1.tagsMismatch).toBe(false);
    expect(res1.magazineMismatch).toBe(false);
    expect(res1.publishFailed).toBe(false);

    // Case 2: Magazine application fails (magazineApplied is null), but tags match -> publishFailed should be false (warning only, exit 0)
    const res2 = verifyTagsAndMagazineApplication({
      requestedTags: ['ニュース'],
      tagsApplied: ['ニュース'],
      requestedMagazine: 'SC-300 30日間学習',
      magazineApplied: null,
    });
    expect(res2.tagsMismatch).toBe(false);
    expect(res2.magazineMismatch).toBe(true);
    expect(res2.publishFailed).toBe(false);
    expect(res2.warnings.length).toBeGreaterThan(0);

    // Case 3: Tags mismatch -> publishFailed should be true (exit 1)
    const res3 = verifyTagsAndMagazineApplication({
      requestedTags: ['ニュース'],
      tagsApplied: [],
      requestedMagazine: 'SC-300 30日間学習',
      magazineApplied: null,
    });
    expect(res3.tagsMismatch).toBe(true);
    expect(res3.publishFailed).toBe(true);
  });

  test('verifyMagazineAppliedFromApi should return true when belonging_magazine_keys is non-empty', () => {
    const apiDataWithData = {
      data: {
        belonging_magazine_keys: ['m709ca5680512'],
      },
    };
    expect(verifyMagazineAppliedFromApi(apiDataWithData)).toBe(true);

    const apiDataRoot = {
      belonging_magazine_keys: ['m709ca5680512'],
    };
    expect(verifyMagazineAppliedFromApi(apiDataRoot)).toBe(true);
  });

  test('verifyMagazineAppliedFromApi should return false when belonging_magazine_keys is empty or missing', () => {
    const apiDataEmpty = {
      data: {
        belonging_magazine_keys: [],
      },
    };
    expect(verifyMagazineAppliedFromApi(apiDataEmpty)).toBe(false);

    const apiDataMissing = {
      data: {},
    };
    expect(verifyMagazineAppliedFromApi(apiDataMissing)).toBe(false);
  });

  test('verifyPostPublishGate should pass for normal case (embedded contents match oembed, iframe exists, title exact match)', () => {
    const apiResponse = {
      data: {
        name: 'CRISC 30日間学習Day03',
        body: '<p>intro</p><figure contenteditable="false" data-block-type="embed" embedded-service="oembed" embedded-content-key="key_spotify_123"></figure>',
        embedded_contents: [
          {
            key: 'key_spotify_123',
            url: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
          },
        ],
      },
    };
    const publicPageHtml = '<html><body><iframe src="https://open.spotify.com/embed/show/3433QOS89EV5rgkbeV4HWj"></iframe></body></html>';
    const result = verifyPostPublishGate({
      apiResponse,
      publicPageHtml,
      expectedTitle: 'CRISC 30日間学習Day03',
      spotifyShowUrl: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
    });

    expect(result.passed).toBe(true);
    expect(result.checks.embeddedContentsEntryFound).toBe(true);
    expect(result.checks.figureServiceAndKeyMatch).toBe(true);
    expect(result.checks.publicPageIframeExists).toBe(true);
    expect(result.checks.titleExactMatch).toBe(true);
  });

  test('verifyPostPublishGate should fail for Symptom A (figure exists but embedded_contents empty or null attributes)', () => {
    const apiResponse = {
      data: {
        name: 'CRISC 30日間学習Day03',
        body: '<p>intro</p><figure contenteditable="false" data-block-type="embed" embedded-service="null" embedded-content-key="null"></figure>',
        embedded_contents: [],
      },
    };
    const publicPageHtml = '<html><body></body></html>';
    const result = verifyPostPublishGate({
      apiResponse,
      publicPageHtml,
      expectedTitle: 'CRISC 30日間学習Day03',
      spotifyShowUrl: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
    });

    expect(result.passed).toBe(false);
    expect(result.checks.embeddedContentsEntryFound).toBe(false);
    expect(result.checks.figureServiceAndKeyMatch).toBe(false);
    expect(result.checks.publicPageIframeExists).toBe(false);
  });

  test('verifyPostPublishGate should fail for Symptom B (link paragraph only, no embedded figure or embedded_contents)', () => {
    const apiResponse = {
      data: {
        name: 'CRISC 30日間学習Day03',
        body: '<p>https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj</p>',
        embedded_contents: [],
      },
    };
    const publicPageHtml = '<html><body><p>https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj</p></body></html>';
    const result = verifyPostPublishGate({
      apiResponse,
      publicPageHtml,
      expectedTitle: 'CRISC 30日間学習Day03',
      spotifyShowUrl: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
    });

    expect(result.passed).toBe(false);
    expect(result.checks.embeddedContentsEntryFound).toBe(false);
    expect(result.checks.figureServiceAndKeyMatch).toBe(false);
    expect(result.checks.publicPageIframeExists).toBe(false);
  });

  test('verifyPostPublishGate should fail when title does not match exactly (e.g. character transposition)', () => {
    const apiResponse = {
      data: {
        name: 'CRISC 30日間学習Day30', // mismatched day
        body: '<p>intro</p><figure contenteditable="false" data-block-type="embed" embedded-service="oembed" embedded-content-key="key_spotify_123"></figure>',
        embedded_contents: [
          {
            key: 'key_spotify_123',
            url: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
          },
        ],
      },
    };
    const publicPageHtml = '<html><body><iframe src="https://open.spotify.com/embed/show/3433QOS89EV5rgkbeV4HWj"></iframe></body></html>';
    const result = verifyPostPublishGate({
      apiResponse,
      publicPageHtml,
      expectedTitle: 'CRISC 30日間学習Day03',
      spotifyShowUrl: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
    });

    expect(result.passed).toBe(false);
    expect(result.checks.titleExactMatch).toBe(false);
  });

  test('selectMagazineRowIndex should select CCSP row correctly when target is CCSP 30日間学習', () => {
    const rowTexts = [
      'CRISC・CCSP・CISA 全シリーズ まとめコンテナ 2026 centervil 追加',
      'CCSP 30日間学習 / centervil / 追加',
      'CISA 30日間学習 / centervil / 追加済',
    ];
    const index = selectMagazineRowIndex(rowTexts, 'CCSP 30日間学習');
    expect(index).toBe(1);
  });

  test('selectMagazineRowIndex should prefer specific row over container row even if container comes first or is longer', () => {
    const rowTexts = [
      'CRISC・CCSP・CISA・CISSP 全部入りコンテナ文字列 centervil 追加',
      'CCSP 30日間学習 / centervil / 追加',
    ];
    const index = selectMagazineRowIndex(rowTexts, 'CCSP 30日間学習');
    expect(index).toBe(1);
  });

  test('selectMagazineRowIndex should not select CCSP row when target is CRISC 30日間学習', () => {
    const rowTexts = [
      'CCSP 30日間学習 / centervil / 追加',
      'CRISC 30日間学習 / centervil / 追加',
    ];
    const index = selectMagazineRowIndex(rowTexts, 'CRISC 30日間学習');
    expect(index).toBe(1);
  });

  test('selectMagazineRowIndex should return -1 when no matching candidate exists', () => {
    const rowTexts = [
      'ISACA 資格まとめ / centervil / 追加',
      'CISSP 30日間学習 / otheruser / 追加',
    ];
    const index = selectMagazineRowIndex(rowTexts, 'CCSP 30日間学習');
    expect(index).toBe(-1);
  });

  test('isExactTagCandidate should correctly identify exact tag matches and reject partial matches like 競艇ニュース', () => {
    expect(isExactTagCandidate('ニュース', 'ニュース')).toBe(true);
    expect(isExactTagCandidate('#ニュース 134,363件', 'ニュース')).toBe(true);
    expect(isExactTagCandidate('#ニュース', 'ニュース')).toBe(true);
    expect(isExactTagCandidate('競艇ニュース 5,231件', 'ニュース')).toBe(false);
    expect(isExactTagCandidate('セキュリティニュース', 'ニュース')).toBe(false);
    expect(isExactTagCandidate('', 'ニュース')).toBe(false);
  });

  test('isExactTagCandidate should handle tags ending in digits (SC300)', () => {
    // Real display forms measured on note.com (2026-12-09, #254).
    expect(isExactTagCandidate('#SC30016件', 'SC300')).toBe(true);
    expect(isExactTagCandidate('#SC300', 'SC300')).toBe(true);
    expect(isExactTagCandidate('SC300', 'SC300')).toBe(true);
    // "#SC30004件" is tag SC3000 + count 4, not SC300 + count 04
    // (counts never render with a leading zero).
    expect(isExactTagCandidate('#SC30004件', 'SC300')).toBe(false);
    expect(isExactTagCandidate('#SC30004件', 'SC3000')).toBe(true);
    expect(isExactTagCandidate('#SC300問題集2件', 'SC300')).toBe(false);
    expect(isExactTagCandidate('#SC300過去問2件', 'SC300')).toBe(false);
    expect(isExactTagCandidate('#SC3000H1件', 'SC300')).toBe(false);
    expect(isExactTagCandidate('#SC300R1件', 'SC300')).toBe(false);
    expect(isExactTagCandidate('#MicrosoftSC3001件', 'SC300')).toBe(false);
    expect(isExactTagCandidate('#カーポートSC30001件', 'SC300')).toBe(false);
    // Regression: ニュース / セキュリティ keep working (#248).
    expect(isExactTagCandidate('#ニュース135,192件', 'ニュース')).toBe(true);
    expect(isExactTagCandidate('#競艇ニュース177,570件', 'ニュース')).toBe(false);
  });

  test('isExactTagCandidate should handle the real suggestion display form where the count is glued to the tag name', () => {
    // Real DOM textContent of suggestion rows (measured): no whitespace before the count
    expect(isExactTagCandidate('#ニュース134,644件', 'ニュース')).toBe(true);
    expect(isExactTagCandidate('#セキュリティ50,200件', 'セキュリティ')).toBe(true);
    expect(isExactTagCandidate('#ニュース98件', 'ニュース')).toBe(true);
    expect(isExactTagCandidate('#競艇ニュース98,765件', 'ニュース')).toBe(false);
    expect(isExactTagCandidate('#ニュースで語る11,549件', 'ニュース')).toBe(false);
    expect(isExactTagCandidate('#ニュース解説10,676件', 'ニュース')).toBe(false);
    expect(isExactTagCandidate('#セキュリティニュース155件', 'セキュリティ')).toBe(false);
  });

  test('extractUrlnameFromCreatorPageHref should correctly extract and validate urlname', () => {
    expect(extractUrlnameFromCreatorPageHref('/centerviltest2')).toBe('centerviltest2');
    expect(extractUrlnameFromCreatorPageHref('https://note.com/centerviltest2')).toBe('centerviltest2');
    expect(extractUrlnameFromCreatorPageHref(null)).toBeNull();
    expect(extractUrlnameFromCreatorPageHref(undefined)).toBeNull();
    expect(extractUrlnameFromCreatorPageHref('')).toBeNull();
    expect(extractUrlnameFromCreatorPageHref('/')).toBeNull();
    expect(extractUrlnameFromCreatorPageHref('/notes/new')).toBeNull();
    expect(extractUrlnameFromCreatorPageHref('https://example.com/centerviltest2')).toBeNull();
    expect(extractUrlnameFromCreatorPageHref('/centerviltest2?query=1')).toBeNull();
    expect(extractUrlnameFromCreatorPageHref('/centerviltest2#hash')).toBeNull();
    expect(extractUrlnameFromCreatorPageHref('/invalid-segment!')).toBeNull();
  });

  test.describe('verifyDraftSaved', () => {
    const validExpected = {
      title: 'CRISC 30日間学習Day03',
      spotifyShowUrl: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
    };

    const validApiResponse = {
      data: {
        status: 'draft',
        name: 'CRISC 30日間学習Day03',
        body: '<p>draft body content</p>',
        embedded_contents: [
          {
            key: 'key_spotify_123',
            url: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
          },
        ],
      },
    };

    test('should pass for valid draft response with matching title, body, and embed', () => {
      const result = verifyDraftSaved(validApiResponse, validExpected);
      expect(result.passed).toBe(true);
      expect(result.checks.statusIsDraft).toBe(true);
      expect(result.checks.titleMatches).toBe(true);
      expect(result.checks.bodyPresent).toBe(true);
      expect(result.checks.embedRegistered).toBe(true);
      expect(result.details).toContain('passed');
    });

    test('should pass without wrapped data property (direct object)', () => {
      const directResponse = {
        status: 'draft',
        name: 'CRISC 30日間学習Day03',
        body: '<p>draft body content</p>',
        embedded_contents: [
          {
            key: 'key_spotify_123',
            url: 'https://open.spotify.com/show/3433QOS89EV5rgkbeV4HWj',
          },
        ],
      };
      const result = verifyDraftSaved(directResponse, validExpected);
      expect(result.passed).toBe(true);
      expect(result.checks.statusIsDraft).toBe(true);
    });

    test('should pass when spotifyShowUrl is empty (embedRegistered treated as true)', () => {
      const responseWithoutEmbed = {
        data: {
          status: 'draft',
          name: 'CRISC 30日間学習Day03',
          body: '<p>draft body content</p>',
          embedded_contents: [],
        },
      };
      const result = verifyDraftSaved(responseWithoutEmbed, { title: 'CRISC 30日間学習Day03', spotifyShowUrl: '' });
      expect(result.passed).toBe(true);
      expect(result.checks.embedRegistered).toBe(true);
    });

    test('should fail when status is not draft', () => {
      const response = {
        data: {
          ...validApiResponse.data,
          status: 'published',
        },
      };
      const result = verifyDraftSaved(response, validExpected);
      expect(result.passed).toBe(false);
      expect(result.checks.statusIsDraft).toBe(false);
      expect(result.details).toContain("status is 'published'");
    });

    test('should fail when title does not match', () => {
      const response = {
        data: {
          ...validApiResponse.data,
          name: 'Wrong Title',
        },
      };
      const result = verifyDraftSaved(response, validExpected);
      expect(result.passed).toBe(false);
      expect(result.checks.titleMatches).toBe(false);
      expect(result.details).toContain("title 'Wrong Title' does not match expected");
    });

    test('should fail when body is empty or missing', () => {
      const responseEmptyBody = {
        data: {
          ...validApiResponse.data,
          body: '',
        },
      };
      const result = verifyDraftSaved(responseEmptyBody, validExpected);
      expect(result.passed).toBe(false);
      expect(result.checks.bodyPresent).toBe(false);
      expect(result.details).toContain('body is empty or not a string');

      const responseNoBody = {
        data: {
          ...validApiResponse.data,
          body: undefined,
        },
      };
      const resultNoBody = verifyDraftSaved(responseNoBody, validExpected);
      expect(resultNoBody.passed).toBe(false);
      expect(resultNoBody.checks.bodyPresent).toBe(false);
    });

    test('should fail when embed is missing or does not match spotifyShowUrl', () => {
      const responseMissingEmbed = {
        data: {
          ...validApiResponse.data,
          embedded_contents: [],
        },
      };
      const result = verifyDraftSaved(responseMissingEmbed, validExpected);
      expect(result.passed).toBe(false);
      expect(result.checks.embedRegistered).toBe(false);
      expect(result.details).toContain('embedded_contents does not contain');
    });

    test('should fail safely and not throw for null/undefined/garbage responses', () => {
      expect(() => verifyDraftSaved(null, validExpected)).not.toThrow();
      const nullResult = verifyDraftSaved(null, validExpected);
      expect(nullResult.passed).toBe(false);
      expect(nullResult.checks.statusIsDraft).toBe(false);
      expect(nullResult.checks.titleMatches).toBe(false);
      expect(nullResult.checks.bodyPresent).toBe(false);
      expect(nullResult.checks.embedRegistered).toBe(false);

      expect(() => verifyDraftSaved(undefined, validExpected)).not.toThrow();
      const undefinedResult = verifyDraftSaved(undefined, validExpected);
      expect(undefinedResult.passed).toBe(false);

      expect(() => verifyDraftSaved('garbage string', validExpected)).not.toThrow();
      const stringResult = verifyDraftSaved('garbage string', validExpected);
      expect(stringResult.passed).toBe(false);

      expect(() => verifyDraftSaved({ data: null }, validExpected)).not.toThrow();
      const dataNullResult = verifyDraftSaved({ data: null }, validExpected);
      expect(dataNullResult.passed).toBe(false);
    });
  });
});
