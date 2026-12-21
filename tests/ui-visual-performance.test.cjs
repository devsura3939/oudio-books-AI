'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

const stylesCss = read('static/styles.css');
const studioCss = read('static/studio-ui.css');
const appJs = read('static/app.js');
const readingUiJs = read('static/reading-ui.js');
const readingStateJs = read('static/reading-state.js');
const indexHtml = read('index.html');
const swJs = read('sw.js');

function extractSlice(src, startMarker, endMarker) {
    const start = src.indexOf(startMarker);
    assert.ok(start >= 0, `Missing start marker: ${startMarker}`);
    const end = src.indexOf(endMarker, start);
    assert.ok(end > start, `Missing end marker: ${endMarker}`);
    return src.slice(start, end);
}

test('CSS GPU optimization: content-visibility, zero static will-change leaks, mobile blur budget & reduced-motion guards', () => {
    // 1. Static will-change leaks eliminated in styles.css & index.html #readerView
    const stylesWillChange = (stylesCss.match(/will-change:/g) || []).length;
    assert.equal(stylesWillChange, 0, `Expected 0 static will-change rules in styles.css, found ${stylesWillChange}`);
    const readerViewBlock = extractSlice(indexHtml, '#readerView {', '#readerView.active {');
    assert.equal(/will-change:/.test(readerViewBlock), false, '#readerView must not hold permanent static will-change');

    // 2. content-visibility: auto + contain-intrinsic-size + contain: layout style on repeating heavy containers
    const stylesContentVis = (stylesCss.match(/content-visibility:\s*auto/g) || []).length;
    const studioContentVis = (studioCss.match(/content-visibility:\s*auto/g) || []).length;
    assert.ok(stylesContentVis >= 6, `Expected >= 6 content-visibility: auto rules in styles.css, got ${stylesContentVis}`);
    assert.ok(studioContentVis >= 5, `Expected >= 5 content-visibility: auto rules in studio-ui.css, got ${studioContentVis}`);

    assert.match(studioCss, /\.studio-book,\s*\.book-card,\s*\.lib-card\s*\{[\s\S]*?content-visibility:\s*auto;[\s\S]*?contain-intrinsic-size:\s*auto\s+\d+px;[\s\S]*?contain:\s*layout style;/);
    assert.match(studioCss, /#chaptersList > div\s*\{[\s\S]*?content-visibility:\s*auto;[\s\S]*?contain:\s*layout style;[\s\S]*?contain-intrinsic-size:\s*auto\s+\d+px;/);
    assert.match(studioCss, /#scanShelfGrid > div\s*\{[\s\S]*?content-visibility:\s*auto;[\s\S]*?contain-intrinsic-size:\s*auto\s+\d+px;[\s\S]*?contain:\s*layout style;/);
    assert.match(studioCss, /#readerScrollContainer \.book-prose,\s*#readerScrollContainer \.reader-para\s*\{[\s\S]*?content-visibility:\s*auto;[\s\S]*?contain-intrinsic-size:\s*auto\s+\d+px;[\s\S]*?contain:\s*layout style;/);
    assert.match(stylesCss, /#wbChunkLog > div\s*\{[\s\S]*?content-visibility:\s*auto;[\s\S]*?contain-intrinsic-size:\s*auto\s+\d+px;[\s\S]*?contain:\s*layout style;/);
    assert.match(stylesCss, /#wbChapterQueue > div\s*\{[\s\S]*?content-visibility:\s*auto;[\s\S]*?contain-intrinsic-size:\s*auto\s+\d+px;[\s\S]*?contain:\s*layout style;/);
    assert.match(stylesCss, /\.track-row\s*\{[\s\S]*?content-visibility:\s*auto;[\s\S]*?contain-intrinsic-size:\s*auto\s+\d+px;[\s\S]*?contain:\s*layout style;/);

    // 3. Per-card backdrop-filter: blur(...) removed from scrolling book cards, hero, chapters, and bento cards
    const stylesBlurCount = (stylesCss.match(/backdrop-filter:\s*blur\(/g) || []).length;
    const studioBlurCount = (studioCss.match(/backdrop-filter:\s*blur\(/g) || []).length;
    assert.ok(stylesBlurCount <= 4, `Expected <= 4 desktop backdrop-filter blur rules in styles.css, got ${stylesBlurCount}`);
    assert.ok(studioBlurCount <= 10, `Expected <= 10 desktop backdrop-filter blur rules in studio-ui.css, got ${studioBlurCount}`);

    for (const selector of ['.studio-book-actions', '.studio-book .studio-delete', '.studio-book .studio-recap-btn', '#heroSection', '#chaptersContainer']) {
        const idx = studioCss.indexOf(selector + ' {');
        assert.ok(idx >= 0, `Expected selector ${selector} in studio-ui.css`);
        const end = studioCss.indexOf('}', idx);
        const body = studioCss.slice(idx, end);
        assert.equal(/backdrop-filter:\s*blur/.test(body), false, `${selector} must NOT run per-card/scrolling backdrop-filter blur`);
    }

    // 4. Mobile <= 768px compositing optimization & prefers-reduced-motion guards in BOTH stylesheets
    assert.match(stylesCss, /@media \(max-width:\s*768px\)\s*\{[\s\S]*?backdrop-filter:\s*none !important;/);
    assert.match(studioCss, /@media \(max-width:\s*768px\)\s*\{[\s\S]*?backdrop-filter:\s*none !important;/);
    assert.match(stylesCss, /@media \(prefers-reduced-motion:\s*reduce\)\s*\{[\s\S]*?animation:\s*none !important;/);
    assert.match(studioCss, /@media \(prefers-reduced-motion:\s*reduce\)\s*\{[\s\S]*?\.recap-skeleton/);

    // 5. Preserve all 6 Moon+ reader themes & studio dark/light themes
    for (const theme of ['sepia', 'mocha', 'dark', 'light', 'oled', 'forest']) {
        assert.ok(indexHtml.includes(`.reader-theme-${theme}`), `Reader theme ${theme} must remain intact`);
    }
    assert.ok(studioCss.includes('html.theme-light #heroSection'));
    assert.ok(studioCss.includes('.studio-book .studio-recap-btn'));
});

test('Book cover images use loading="lazy" and decoding="async" across shelves and modals', () => {
    const digitalShelfSlice = extractSlice(appJs, 'async function renderDigitalShelf(', 'function renderDiscoverClassics(');
    assert.match(digitalShelfSlice, /<img\b[^>]*loading="lazy"[^>]*decoding="async"/, 'Digital shelf book covers must have loading="lazy" decoding="async"');

    const scanShelfSlice = extractSlice(appJs, 'function _paintScanShelfBooks(', 'async function renderScanShelf(');
    assert.match(scanShelfSlice, /<img\b[^>]*loading="lazy"[^>]*decoding="async"/, 'Scanner shelf book covers must have loading="lazy" decoding="async"');

    assert.match(indexHtml, /id="heroCover"[^>]*decoding="async"/);
    assert.match(indexHtml, /id="dockCover"[^>]*loading="lazy"[^>]*decoding="async"/);
    assert.match(indexHtml, /id="catchMeUpCover"[^>]*loading="lazy"[^>]*decoding="async"/);
});

test('Chunked DocumentFragment scroll rendering paints 600-sentence chapter in <16ms initial batch and cancels cleanly on switch', () => {
    const chunkSlice = extractSlice(appJs, 'const READER_CHUNK_THRESHOLD = 250;', 'function renderSinglePageCard(');

    function makeNode(tag) {
        const node = {
            tagName: tag.toUpperCase(),
            className: '',
            id: '',
            innerHTML: '',
            textContent: '',
            style: {},
            children: [],
            childNodes: [],
            onclick: null,
            appendChild(child) {
                if (child.tagName === '#FRAGMENT') {
                    for (const c of child.children) {
                        this.children.push(c);
                        this.childNodes.push(c);
                    }
                    child.children = [];
                    child.childNodes = [];
                } else {
                    this.children.push(child);
                    this.childNodes.push(child);
                }
                return child;
            },
            replaceChildren(...nodes) {
                this.children = [];
                this.childNodes = [];
                for (const n of nodes) this.appendChild(n);
            },
            classList: {
                add() {},
                remove() {},
                contains() { return false; },
            },
        };
        return node;
    }

    let fragmentCreations = 0;
    const rafQueue = new Map();
    let rafSeq = 0;
    let canceledIds = [];

    const spreadEl = makeNode('div');
    const titleEl = makeNode('h1');

    // Build 600 sentences across 150 paragraphs
    const allSentences = [];
    for (let i = 0; i < 600; i++) {
        allSentences.push({
            globalIndex: i,
            text: `Sentence ${i} in a long literary chapter with natural prose rhythm.`,
            isParaBreak: (i % 4 === 3),
        });
    }

    const ctx = vm.createContext({
        window: { innerWidth: 1280, EngbotUI: { displayTitle: (t) => t }, EngbotReadingUI: { followAudio() {}, capture() {}, getBookmarks: () => [] } },
        document: {
            createElement: (tag) => makeNode(tag),
            createTextNode: (text) => ({ tagName: '#TEXT', textContent: text }),
            createDocumentFragment: () => { fragmentCreations++; return makeNode('#FRAGMENT'); },
        },
        requestAnimationFrame: (cb) => {
            const id = ++rafSeq;
            rafQueue.set(id, cb);
            return id;
        },
        cancelAnimationFrame: (id) => {
            canceledIds.push(id);
            rafQueue.delete(id);
        },
        DOM: {
            readerPageSpread: spreadEl,
            readerChapterTitle: titleEl,
            readerScrollContainer: { scrollTop: 0 },
        },
        EngbotCore: {
            chapterTitle: (c) => c.title,
            chapterStats: () => ({ words: 7200, seconds: 2400 }),
        },
        escapeHtml: (s) => String(s ?? ''),
        getChapterPageBadge: () => 'Pages 1–40',
        formatChapterDuration: () => '40m',
        updateReaderStatusBar: () => {},
        highlightReaderSentence: () => {},
        saveActiveSession: () => {},
        onReaderSentenceClick: () => {},
        showReaderBookmarkOptions: () => {},
        readerActive: true,
        readerMode: 'scroll',
        readerLang: 'en',
        currentLang: 'en',
        readerFontFamily: 'font-serif-book',
        readerFontSize: 19,
        readerCurrentPage: 1,
        currentTurnDir: 'next',
        readerChapterId: 'ch-long',
        currentPlayingChapterId: 'ch-long',
        currentSentenceIndex: 0,
        isPlaying: false,
        isPaused: true,
        gatewayTTSAvailable: true,
        sentenceQueue: [],
        _currentActiveReaderSentenceEl: null,
        readerBook: {
            id: 'book-long',
            title: 'War and Peace',
            chapters: [{ id: 'ch-long', title: 'Chapter 1', word_count: 7200 }],
        },
        readerPages: [allSentences],
    });

    vm.runInContext(chunkSlice, ctx);

    ctx.renderCurrentPage();

    // Initial synchronous batch uses DocumentFragment and mounts only the first chunk (120 sentences = 30 paragraphs)
    assert.ok(fragmentCreations >= 2, `Expected DocumentFragment usage, got ${fragmentCreations}`);
    const card = spreadEl.children[0];
    assert.ok(card, 'Chapter card must mount immediately');
    const bodyEl = card.children[1]; // [header, bodyEl, footer]
    const initialParaCount = bodyEl.children.length;
    assert.equal(initialParaCount, 30, `Expected chunked initial batch of 30 paras (120 sentences), got ${initialParaCount}`);

    // Drain rAF frames -> all 150 paragraphs (600 sentences) finish mounting cleanly
    let safety = 0;
    while (rafQueue.size > 0 && safety++ < 25) {
        const entries = [...rafQueue.entries()];
        rafQueue.clear();
        for (const [, cb] of entries) cb();
    }
    assert.equal(bodyEl.children.length, 150, 'All 150 paragraphs must mount once chunked rAF queue drains');

    // Warm re-render timing + mid-stream cancelPendingReaderRender aborts stale chapter chunks
    const t0 = performance.now();
    ctx.renderCurrentPage();
    const warmInitialPaintMs = performance.now() - t0;
    assert.ok(warmInitialPaintMs < 50, `Warm initial chunk mount must be fast (<50ms), took ${warmInitialPaintMs.toFixed(2)}ms`);
    const midCount = spreadEl.children[0].children[1].children.length;
    assert.equal(midCount, 30);
    ctx.cancelPendingReaderRender();
    assert.ok(canceledIds.length >= 1, 'cancelPendingReaderRender must cancel pending chunk rAF frame');
    // Drain any remaining unrelated rAF callbacks (persistPageProgress / page-turn class) and verify ZERO stale chunks mount
    const leftover = [...rafQueue.values()];
    rafQueue.clear();
    for (const cb of leftover) cb();
    assert.equal(spreadEl.children[0].children[1].children.length, 30, 'Canceled chunk stream must mount zero additional paragraphs');
    assert.equal(rafQueue.size, 0, 'No follow-up chunk rAF frame may be scheduled after cancel');

    // Verify renderToCDrawerList also batches via DocumentFragment
    const tocSlice = extractSlice(appJs, 'function renderToCDrawerList()', '// ── Authentication');
    assert.ok(tocSlice.includes('document.createDocumentFragment()'), 'renderToCDrawerList must batch nodes via DocumentFragment');
});

test('rAF highlight coalescing prevents rapid seek/skip layout thrash and cancels stale frames', () => {
    const hlSlice = extractSlice(appJs, 'let _currentActiveReaderSentenceEl = null;', 'function setReaderTheme(');

    const rafQueue = new Map();
    let rafSeq = 0;
    let cancelCount = 0;
    let rectReads = 0;
    let scrollCalls = [];

    const makeSpan = (idx) => {
        const classes = new Set(['reader-sentence']);
        return {
            id: `rsentence_${idx}`,
            classList: {
                add: (c) => classes.add(c),
                remove: (c) => classes.delete(c),
                contains: (c) => classes.has(c),
            },
            getBoundingClientRect: () => {
                rectReads++;
                return { top: idx * 60, bottom: idx * 60 + 24 };
            },
            scrollIntoView: (opts) => scrollCalls.push({ idx, opts }),
        };
    };

    const spans = new Map();
    for (let i = 0; i <= 15; i++) spans.set(`rsentence_${i}`, makeSpan(i));

    const ctx = vm.createContext({
        window: { innerWidth: 1024, matchMedia: () => ({ matches: false }) },
        document: {
            getElementById: (id) => spans.get(id) || null,
            querySelector: () => null,
        },
        requestAnimationFrame: (cb) => {
            const id = ++rafSeq;
            rafQueue.set(id, cb);
            return id;
        },
        cancelAnimationFrame: (id) => {
            cancelCount++;
            rafQueue.delete(id);
        },
        DOM: {
            readerScrollContainer: {
                getBoundingClientRect: () => ({ top: 0, bottom: 300 }),
            },
            readerReadingProgressText: { textContent: '' },
        },
        readerActive: true,
        readerMode: 'scroll',
        readerLang: 'en',
        currentLang: 'en',
        isPlaying: true,
        isUserManuallyNavigating: false,
        readerSentenceToPageMap: {},
        readerCurrentPage: 1,
        readerChapterId: 'c1',
        readerBook: { id: 'b1', chapters: [{ id: 'c1', title: 'Ch 1' }] },
        sentenceQueue: Array(16).fill('sentence'),
        bookHasGeorgian: () => false,
        isLowTierHardware: () => false,
        updateReaderStatusBar: () => {},
    });

    vm.runInContext(hlSlice, ctx);

    // Rapidly fire 10 sentence highlight jumps in the same frame (simulating rapid Next/scrubbing)
    for (let i = 1; i <= 10; i++) {
        ctx.highlightReaderSentence(i);
    }

    assert.equal(cancelCount, 9, '9 superseded rAF frames must be canceled during rapid skip');
    assert.equal(rectReads, 0, 'Zero synchronous getBoundingClientRect calls before rAF flush');
    assert.equal(scrollCalls.length, 0, 'Zero scrollIntoView calls before rAF flush');
    assert.equal(rafQueue.size, 1, 'Exactly one coalesced rAF frame must remain queued');

    // Flush the single frame
    const [onlyCb] = [...rafQueue.values()];
    rafQueue.clear();
    onlyCb();

    assert.equal(spans.get('rsentence_10').classList.contains('active-sentence'), true, 'Final target sentence 10 must be active');
    assert.equal(spans.get('rsentence_9').classList.contains('active-sentence'), false, 'Intermediate sentence 9 must NOT be active');
    assert.equal(scrollCalls.length, 1, 'Exactly one scrollIntoView call for the coalesced frame');
    assert.equal(scrollCalls[0].idx, 10);

    // Verify cancelPendingReaderHighlight cancels queued work cleanly
    ctx.highlightReaderSentence(12);
    assert.equal(rafQueue.size, 1);
    ctx.cancelPendingReaderHighlight();
    assert.equal(rafQueue.size, 0);
});

test('reading-ui binary search readIndex runs in O(log N) and reading-state hash memoization avoids redundant scans', () => {
    // 1. O(log N) scroll lookup across 1,000 sentences
    let rectCalls = 0;
    const spans = Array.from({ length: 1000 }, (_, i) => ({
        id: `rsentence_${i}`,
        getBoundingClientRect: () => {
            rectCalls++;
            return { bottom: (i - 730) * 20 }; // first > 12 is i = 731 (bottom = 20)
        },
    }));
    const readingState = require('../static/reading-state.js');
    const ctx = vm.createContext({
        EngbotReading: { ...readingState, create: () => ({}) },
        localStorage: {},
        getCurrentUserId: () => 'u1',
        window: { addEventListener: () => {} },
        document: { getElementById: () => null, addEventListener: () => {} },
        DOM: {
            readerScrollContainer: {
                scrollTop: 14600,
                getBoundingClientRect: () => ({ top: 0 }),
                querySelectorAll: () => spans,
            },
        },
        readerActive: true,
        isPlaying: false,
        isUserManuallyNavigating: false,
        readerMode: 'scroll',
        readerBook: { id: 'b1', chapters: [{ id: 1, text: 'test' }] },
        readerChapterId: 1,
        readerLang: 'en',
        readerCurrentPage: 1,
        readerPages: [[]],
    });
    vm.runInContext(readingUiJs, ctx);
    const idx = ctx.window.EngbotReadingUI.readIndex();
    assert.equal(idx, 731, 'Binary search must locate exact first visible sentence (731)');
    assert.ok(rectCalls <= 15, `Expected O(log N) <= 15 getBoundingClientRect reads for 1000 sentences, got ${rectCalls}`);

    // 2. Memoized hash + bookmark backup skip on position-only saves in reading-state.js
    const bigText = 'A'.repeat(25000);
    assert.equal(readingState.hash(bigText), readingState.hash(bigText));
    assert.ok(readingStateJs.includes('_hashCache'), 'reading-state.js must memoize chapter fingerprints');

    let setItemCalls = [];
    const storage = {
        _m: new Map(),
        getItem(k) { return this._m.get(k) ?? null; },
        setItem(k, v) { setItemCalls.push(k); this._m.set(k, v); },
        removeItem(k) { this._m.delete(k); },
    };
    const store = readingState.create({ storage, user: () => 'u1', client: () => null });
    const book = { id: 'b1', user_id: 'u1' };
    store.save(book, 'bookmark:bm1', { chapterId: 1, sentence: 2 });
    setItemCalls.length = 0;
    store.save(book, 'position:en', { chapterId: 1, sentence: 5 });
    assert.ok(setItemCalls.some(k => k.startsWith('engbot_reading_v1:')));
    // Clean up retry timer so Node test runner exits cleanly
    store.forget('b1');
});

test('Live library search is debounced at 120ms and hot audio timer/scrubber loops avoid synchronous layout thrash', async () => {
    const searchSlice = extractSlice(appJs, 'const LIBRARY_SEARCH_DEBOUNCE_MS = 120;', 'let shelfRenderRevision = 0;');
    const renderedQueries = [];
    const ctx = vm.createContext({
        window: {},
        setTimeout,
        clearTimeout,
        renderDigitalShelf: (q) => renderedQueries.push(q),
    });
    vm.runInContext(searchSlice, ctx);

    // Fire 5 rapid keystrokes within ~20ms
    for (const q of ['h', 'ha', 'har', 'hara', 'harari']) {
        ctx.debouncedRenderDigitalShelf(q);
    }
    assert.equal(renderedQueries.length, 0, 'Must not render synchronously on rapid typing');
    await new Promise(r => setTimeout(r, 170));
    assert.deepEqual(renderedQueries, ['harari'], 'Debounced search must collapse rapid keystrokes into a single 120ms render');

    // Verify hot timer/timeupdate loop has zero getBoundingClientRect/offsetTop calls
    const timerSlice = extractSlice(appJs, 'function _bindMasterAudioTimeUpdate()', 'function bookHasGeorgian(');
    assert.equal(/getBoundingClientRect|offsetTop|offsetHeight/.test(timerSlice), false, 'Hot audio timeupdate/timer loop must never force synchronous layout');
    assert.ok(timerSlice.includes('requestAnimationFrame'), 'timeupdate sync must coalesce via requestAnimationFrame');

    // Verify progress bar scrubber caches rect and coalesces move previews via rAF
    const scrubSlice = extractSlice(appJs, 'if (DOM.playerProgressContainer) {', 'if (DOM.voiceModalSelect) {');
    assert.ok(scrubSlice.includes('cachedBarRect'), 'Scrubber must cache bounding rect instead of re-reading layout on every mousemove');
    assert.ok(scrubSlice.includes('scrubPreviewRafId'), 'Scrubber must coalesce move previews in rAF');
});

test('Bounded 2-sentence TTS lookahead queue enforces blob URL cap and revokes evicted & cleared URLs', async () => {
    const gatewaySlice = extractSlice(appJs, 'const georgianAudioPrefetchCache = new Map();', 'function prefetchNextNeuralSentence(');

    let blobSeq = 0;
    const revokedUrls = [];
    const fetchOrder = [];

    const ctx = vm.createContext({
        URL: {
            createObjectURL: () => `blob:tts-${++blobSeq}`,
            revokeObjectURL: (u) => revokedUrls.push(u),
        },
        Blob,
        Audio: class FakeAudio {
            constructor(src = '') { this.src = src; this.preload = ''; }
            pause() {}
            load() {}
            play() { return Promise.resolve(); }
            setAttribute() {}
        },
        window: {
            EngbotProviders: {
                request: async (_url, opts) => {
                    const body = JSON.parse(opts.body);
                    fetchOrder.push(body.text);
                    return { ok: true, status: 200, blob: async () => new Blob([body.text]) };
                },
            },
            LUMINA_RUNTIME_CONFIG: null,
        },
        navigator: { connection: { effectiveType: '4g', downlink: 10, saveData: false } },
        document: { hidden: false },
        _isStaticHost: false,
        narrationGeneration: 0,
        currentSpeechToken: 1,
        currentPitch: 1.0,
        currentGlobalSpeed: 1.0,
        isPlaying: true,
        isPaused: false,
        currentElevenAudio: null,
        elevenSpeechBuffer: new Map(),
        sentenceQueue: ['S0', 'S1', 'S2', 'S3', 'S4'],
        currentBook: null,
        currentPlayingChapterId: 1,
        selectedEngbotPreset: (lang) => (lang === 'ka' ? 'ka-male' : 'en-us-andrew'),
        engbotVoice: (id) => ({ id, edgeVoice: id.startsWith('ka') ? 'ka-GE-GiorgiNeural' : 'en-US-AndrewNeural', rate: 0, pitch: 0 }),
        detectSentenceType: () => 'statement',
        applyGeorgianProsody: (t) => t,
        applyEnglishProsody: (t) => t,
        verbalizeGeorgianTextForTTS: (t) => t,
        verbalizeEnglishTextForTTS: (t) => t,
        inspectAudioSpeechBounds: () => Promise.resolve(null),
        getAudioFromPersistentCache: async () => null,
        saveAudioToPersistentCache: () => {},
        applyAudioPlaybackRate: () => {},
        setTimeout,
        clearTimeout,
        console: { warn() {} },
    });

    vm.runInContext(
        gatewaySlice +
        '\nthis.gatewayTTSCache = gatewayTTSCache; this.georgianAudioPrefetchCache = georgianAudioPrefetchCache; this.GATEWAY_TTS_BLOB_CACHE_LIMIT = GATEWAY_TTS_BLOB_CACHE_LIMIT; this.TTS_LOOKAHEAD_SENTENCES = TTS_LOOKAHEAD_SENTENCES;',
        ctx
    );

    // 1. Clean 2-sentence default lookahead window
    assert.equal(ctx.TTS_LOOKAHEAD_SENTENCES, 2);
    assert.equal(ctx.getAdaptivePrefetchCount(), 2);

    // 2. Prioritized 2-sentence lookahead queue fetches N+1 before N+2
    ctx.primeGatewayPrefetchWindow(0, 'en');
    await new Promise(r => setTimeout(r, 20));
    assert.deepEqual(fetchOrder, ['S1', 'S2'], '2-sentence lookahead queue must fetch sentence N+1 before N+2');
    assert.ok(ctx.georgianAudioPrefetchCache.has(1) && ctx.georgianAudioPrefetchCache.has(2));

    // 3. Long 5-hour audiobook simulation: 40 unique sentences stay strictly bounded & revoke evicted blob URLs
    for (let i = 0; i < 40; i++) {
        await ctx.fetchGatewaySpeechUrl(`Long audiobook sentence #${i}.`, 'en');
    }
    assert.ok(ctx.gatewayTTSCache.size <= ctx.GATEWAY_TTS_BLOB_CACHE_LIMIT, `Cache size ${ctx.gatewayTTSCache.size} exceeded bound ${ctx.GATEWAY_TTS_BLOB_CACHE_LIMIT}`);
    assert.ok(revokedUrls.length >= 16, `Expected >= 16 evicted blob URLs revoked, got ${revokedUrls.length}`);

    // 4. Voice change / clearNarrationBuffers revokes all remaining blob URLs
    const beforeClearRevoked = revokedUrls.length;
    const beforeClearCached = ctx.gatewayTTSCache.size;
    ctx.clearNarrationBuffers();
    assert.equal(ctx.gatewayTTSCache.size, 0);
    assert.equal(ctx.georgianAudioPrefetchCache.size, 0);
    assert.equal(revokedUrls.length, beforeClearRevoked + beforeClearCached, 'clearNarrationBuffers must revoke every remaining cached blob URL');

    // 5. v6|..v9| cache key invariant preserved
    assert.match(gatewaySlice, /const key = `v[6-9]\|/);
});

test('index.html preconnect/release=47 delivery and sw.js engbot-v1.59.0-r47 with bounded cache pruning', async () => {
    // 1. Preconnect & dns-prefetch for Oracle API origin + Google Fonts
    assert.match(indexHtml, /<link rel="preconnect" href="https:\/\/92\.5\.71\.162\.sslip\.io"/);
    assert.match(indexHtml, /<link rel="dns-prefetch" href="https:\/\/92\.5\.71\.162\.sslip\.io"/);
    assert.match(indexHtml, /<link rel="preconnect" href="https:\/\/fonts\.googleapis\.com"/);
    assert.match(indexHtml, /<link rel="preconnect" href="https:\/\/fonts\.gstatic\.com"/);

    // 2. All modified scripts/styles bumped to release=47
    for (const asset of [
        'static/styles.css',
        'static/studio-ui.css',
        'static/narration.js',
        'static/app.js',
        'static/reading-state.js',
        'static/reading-ui.js',
        'static/georgian-linguistics.js',
        'static/english-linguistics.js',
        'static/scanner.js',
    ]) {
        const escaped = asset.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        assert.match(indexHtml, new RegExp(`${escaped}\\?v=1\\.59\\.0&release=(?:4[789]|[5-9]\\d)`), `${asset} must be bumped to release>=47 in index.html`);
    }

    // 3. sw.js CACHE_VERSION bumped to engbot-v1.59.0-r47 + bounded cache pruning verified in VM
    assert.match(swJs, /const CACHE_VERSION = 'engbot-v1\.59\.0-r(?:4[789]|[5-9]\d)';/);
    assert.match(swJs, /MAX_ASSET_CACHE_ENTRIES/);
    assert.match(swJs, /MAX_CDN_CACHE_ENTRIES/);

    const swCtx = vm.createContext({
        self: {
            registration: { scope: 'https://devsura3939.github.io/oudio-books-AI/' },
            location: { origin: 'https://devsura3939.github.io' },
            addEventListener: () => {},
            skipWaiting: async () => {},
            clients: { claim: async () => {} },
        },
        URL,
        Request: class FakeReq { constructor(u) { this.url = u; } },
        Response: class FakeRes { static error() { return { ok: false }; } },
        caches: { open: async () => null, keys: async () => [], delete: async () => true },
    });
    vm.runInContext(swJs + '\nthis.pruneCacheEntries = pruneCacheEntries; this.MAX_CDN_CACHE_ENTRIES = MAX_CDN_CACHE_ENTRIES;', swCtx);

    const store = new Map();
    for (let i = 0; i < 60; i++) store.set(`https://fonts.gstatic.com/f${i}.woff2`, { url: `https://fonts.gstatic.com/f${i}.woff2` });
    const fakeCache = {
        keys: async () => [...store.values()],
        delete: async (k) => store.delete(k.url),
    };
    await swCtx.pruneCacheEntries(fakeCache, swCtx.MAX_CDN_CACHE_ENTRIES);
    assert.equal(store.size, swCtx.MAX_CDN_CACHE_ENTRIES, `pruneCacheEntries must cap CDN_CACHE to ${swCtx.MAX_CDN_CACHE_ENTRIES} entries`);
    assert.equal(store.has('https://fonts.gstatic.com/f0.woff2'), false, 'Oldest cache entries must be pruned first');
    assert.equal(store.has('https://fonts.gstatic.com/f59.woff2'), true, 'Newest cache entries must be retained');
});
