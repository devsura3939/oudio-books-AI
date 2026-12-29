'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8').replace(/\r\n/g, '\n');

const appJs = read('static/app.js');
const jobStoreJs = read('static/job-store.js');
const supabaseStoreJs = read('static/supabase-store.js');
const indexHtml = read('index.html');
const swJs = read('sw.js');

const core = require(path.join(ROOT, 'static', 'engine-core.js'));
const jobStoreMod = require(path.join(ROOT, 'static', 'job-store.js'));
const lmStudioMod = require(path.join(ROOT, 'static', 'lm-studio.js'));
const phasesMod = require(path.join(ROOT, 'static', 'translation-phases.js'));
const translationMachineMod = require(path.join(ROOT, 'static', 'translation-machine.js'));
const chapterCtxMod = require(path.join(ROOT, 'static', 'chapter-context.js'));
const packMod = require(path.join(ROOT, 'static', 'engine-pack.js'));
const libSyncMod = require(path.join(ROOT, 'static', 'library-sync.js'));

function section(src, start, end) {
    const a = src.indexOf(start);
    assert.ok(a >= 0, `Missing start marker: ${start}`);
    const b = src.indexOf(end, a + start.length);
    assert.ok(b > a, `Missing end marker: ${end}`);
    return src.slice(a, b);
}

function makeStorage(initial = {}) {
    const map = new Map(Object.entries(initial));
    return {
        _map: map,
        get length() { return map.size; },
        key(i) { return Array.from(map.keys())[i] ?? null; },
        getItem(k) { return map.has(String(k)) ? map.get(String(k)) : null; },
        setItem(k, v) { map.set(String(k), String(v)); },
        removeItem(k) { map.delete(String(k)); },
        clear() { map.clear(); },
        totalBytes() {
            let sum = 0;
            for (const [k, v] of map.entries()) sum += k.length + v.length;
            return sum;
        },
    };
}

function makeClassList(initial = []) {
    const set = new Set(initial);
    return {
        add: (...c) => c.forEach(x => set.add(x)),
        remove: (...c) => c.forEach(x => set.delete(x)),
        toggle: (x, force) => {
            if (force === true) { set.add(x); return true; }
            if (force === false) { set.delete(x); return false; }
            if (set.has(x)) { set.delete(x); return false; }
            set.add(x);
            return true;
        },
        contains: (x) => set.has(x),
    };
}

function setupSupabaseStoreMock({ failChapterIndexOnce = -1, mutations = new Map() } = {}) {
    const journal = {
        async putMutation(key, entry) { mutations.set(key, structuredClone(entry)); },
        async listMutations(prefix) { return [...mutations].filter(([key]) => key.startsWith(prefix)); },
        async acknowledgeMutation(key, id) {
            if (mutations.get(key)?.mutationId === id) mutations.delete(key);
        },
    };
    const uid = '2b4b9033-0000-4000-8000-000000000001';
    const bookUuid = 'aaaaaaaa-0000-4000-8000-000000000118';
    const user = { id: uid };
    const session = { access_token: 'tok-ok', expires_at: Math.floor(Date.now() / 1000) + 3600, user };
    const writes = [];
    const reads = [];
    let failedOnce = false;
    let revision = 1;

    const data = {
        books: [{
            id: bookUuid,
            slug: 'origin-118',
            user_id: uid,
            title: 'Origin',
            author: 'Dan Brown',
            language: 'en',
            total_chapters: 118,
            created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z',
            metadata: { translatedLangs: [], dateAdded: '2026-01-01T00:00:00Z' },
        }],
        chapters: Array.from({ length: 118 }, (_, i) => ({
            id: `10000000-0000-4000-8000-${String(i + 1).padStart(12, '0')}`,
            book_id: bookUuid,
            user_id: uid,
            chapter_index: i,
            title: `Chapter ${i + 1}`,
            text_content: `Origin chapter ${i + 1} English narrative paragraph.`,
            word_count: 7,
            status: 'pending',
            metadata: { studio_id: i + 1, text_ka: null, extra: {} },
            updated_at: '2026-01-01T00:00:00Z',
        })),
    };

    const client = {
        auth: {
            signInWithPassword: async () => ({ data: { user, session }, error: null }),
            getSession: async () => ({ data: { session }, error: null }),
            refreshSession: async () => ({ data: { session, user }, error: null }),
            getUser: async () => ({ data: { user }, error: null }),
        },
        rpc: async () => ({ data: String(revision), error: null }),
        from(table) {
            let op = 'read', value = null, filters = [], one = false, columns = '*';
            const q = {
                select(c) { columns = c || '*'; return q; },
                eq(k, v) { filters.push(r => r[k] === v); return q; },
                in(k, v) { filters.push(r => v.includes(r[k])); return q; },
                or(expr) {
                    const parts = expr.split(',');
                    filters.push(r => parts.some(p => {
                        const m = p.match(/^([^.]+)\.eq\.(.+)$/);
                        return m && String(r[m[1]]) === m[2];
                    }));
                    return q;
                },
                gte(k, v) { filters.push(r => r[k] >= v); return q; },
                order() { return q; },
                range() { return q; },
                maybeSingle() { one = true; return q; },
                single() { one = true; return q; },
                update(v) { op = 'update'; value = v; return q; },
                insert(v) { op = 'insert'; value = v; return q; },
                upsert(v) { op = 'upsert'; value = v; return q; },
                delete() { op = 'delete'; return q; },
                then(resolve, reject) {
                    return Promise.resolve().then(() => {
                        if (op === 'read') {
                            reads.push({ table, columns });
                            const found = data[table].filter(r => filters.every(f => f(r)));
                            return { data: structuredClone(one ? (found[0] || null) : found), error: null };
                        }
                        if (op === 'upsert' && table === 'chapters' && !failedOnce && failChapterIndexOnce >= 0 && Array.isArray(value) && value.some(r => r.chapter_index === failChapterIndexOnce)) {
                            failedOnce = true;
                            return { data: null, error: Object.assign(new Error('503 Service Unavailable'), { status: 503 }) };
                        }
                        writes.push({ table, op, rowCount: Array.isArray(value) ? value.length : 1, value: structuredClone(value) });
                        revision++;
                        if (op === 'update') {
                            data[table].filter(r => filters.every(f => f(r))).forEach(r => Object.assign(r, value));
                        } else if (op === 'upsert') {
                            for (const row of value) {
                                const old = data[table].find(r => r.book_id === row.book_id && r.chapter_index === row.chapter_index);
                                if (old) Object.assign(old, row);
                                else data[table].push({ ...row, id: `new-${row.chapter_index}` });
                            }
                        } else if (op === 'delete') {
                            data[table] = data[table].filter(r => !filters.every(f => f(r)));
                        }
                        return { data: null, error: null };
                    }).then(resolve, reject);
                },
            };
            return q;
        },
    };

    const ls = makeStorage();
    const ss = makeStorage();
    const win = {
        location: new URL('https://studio.example.test/'),
        supabase: { createClient: () => client },
        EngbotLibrarySync: libSyncMod,
        EngbotJobStore: journal,
    };
    vm.runInNewContext(supabaseStoreJs, {
        window: win,
        localStorage: ls,
        sessionStorage: ss,
        console: { info() {}, warn() {}, error() {}, log() {} },
        structuredClone,
        crypto: require("node:crypto").webcrypto,
        URL,
        URLSearchParams,
        Headers,
        Request,
        AbortSignal,
        setTimeout,
        clearTimeout,
        fetch: async () => ({ ok: true, json: async () => ({}) }),
    });
    return { store: win.LuminaStore, data, writes, reads, uid, bookUuid, ls };
}

test('chapter mutations survive store recreation and replay only after acknowledgement', async () => {
    const mutations = new Map();
    const h = setupSupabaseStoreMock({ failChapterIndexOnce: 0, mutations });
    await h.store.signIn('fixture@example.test', 'fixture');
    const book = { id: 'origin-118', row_id: h.bookUuid };
    const chapter = { id: 1, text: h.data.chapters[0].text_content, text_ka: 'სატესტო ტექსტი.' };
    const failed = await h.store.saveChapterDelta(book, chapter, 0, { nonBlocking: true, maxRetries: 0 });
    assert.equal(failed.queued, true);
    const restart = setupSupabaseStoreMock({ mutations });
    await restart.store.signIn('fixture@example.test', 'fixture');
    assert.equal(await restart.store.getPendingDeltaCount(book.id), 1);
    const flushed = await restart.store.flushPendingChapterDeltas(book.id);
    assert.equal(flushed.flushed, 1);
    assert.equal(flushed.remaining, 0);
    assert.equal(restart.data.chapters[0].metadata.text_ka, chapter.text_ka);
});

test('whole-book translation does not steal a held browser lock', async () => {
    let starts = 0;
    let requests = 0;
    const ctx = {
        window: {}, currentBook: { id: 'fixture' }, isTranslatingWholeBook: false,
        getCurrentUserId: () => 'fixture-owner', tjobKey: id => id,
        runWholeBookTranslation: () => { starts++; },
        navigator: { locks: { request: async (_key, opts, callback) => {
            requests++;
            assert.equal(opts.ifAvailable, true);
            return callback(null);
        } } },
    };
    vm.runInNewContext(section(appJs, 'async function startWholeBookTranslation(', 'const MAX_CONSECUTIVE_TRANSLATION_ERRORS'), ctx);
    await ctx.startWholeBookTranslation(true);
    assert.equal(requests, 1);
    assert.equal(starts, 0);
});

test('1. 118-chapter big-book saveChapterDelta upserts ONLY 1 chapter row per chapter (O(N), NOT O(N^2)) + queues transient errors cleanly', async () => {
    const h = setupSupabaseStoreMock({ failChapterIndexOnce: 46 });
    await h.store.signIn('origin@example.test', 'password');

    const book = {
        id: 'origin-118',
        row_id: h.bookUuid,
        title: 'Origin',
        author: 'Dan Brown',
        translatedLangs: ['ka'],
        chapters: Array.from({ length: 118 }, (_, i) => ({
            id: i + 1,
            title: `Chapter ${i + 1}`,
            text: h.data.chapters[i].text_content,
            text_ka: null,
        })),
    };

    for (let i = 0; i < 118; i++) {
        book.chapters[i].text_ka = `წარმოშობა თავი ${i + 1} ქართული თარგმანი.`;
        book.chapters[i].status = 'done';
        const res = await h.store.saveChapterDelta(book, book.chapters[i], i, {
            syncMetadata: i === 0 || i === 117,
            nonBlocking: true,
            maxRetries: 0, // force chapter 47 (index 46) to queue on its 503 failure
        });
        if (i === 46) {
            assert.equal(res.ok, false);
            assert.equal(res.queued, true, 'Transient 503 on ch 47 must queue non-blockingly');
        } else {
            assert.equal(res.ok, true);
        }
    }

    assert.equal(await h.store.getPendingDeltaCount('origin-118'), 1);
    const flushed = await h.store.flushPendingChapterDeltas('origin-118');
    assert.equal(flushed.flushed, 1);
    assert.equal(await h.store.getPendingDeltaCount('origin-118'), 0);

    const chapUpserts = h.writes.filter(w => w.table === 'chapters' && w.op === 'upsert');
    const totalRowsUpserted = chapUpserts.reduce((sum, w) => sum + w.rowCount, 0);
    assert.equal(chapUpserts.length, 118, 'Exactly 118 single-chapter upserts for a 118-chapter book');
    assert.equal(totalRowsUpserted, 118, 'O(N) total chapter rows upserted — NEVER O(N^2) (7,021 rows)!');
    assert.ok(chapUpserts.every(w => w.rowCount === 1), 'Every delta upsert must contain ONLY 1 chapter');

    const bookUpdates = h.writes.filter(w => w.table === 'books' && w.op === 'update');
    assert.equal(bookUpdates.length, 2, 'Metadata synced only when requested (first + final), not 118 times');
    assert.equal(h.reads.filter(r => r.table === 'chapters').length, 1, 'Only the failed chapter is read to detect a conflicting source before replay');
    assert.equal(h.data.chapters[46].metadata.text_ka, 'წარმოშობა თავი 47 ქართული თარგმანი.');
    assert.ok(h.store.getLastWriteAt() > 0);
});

test('1b. Self-triggered Realtime echo reloads are suppressed during active translation while remote DELETE still cleans up immediately', async () => {
    const realtimeSlice = section(appJs, 'let realtimeRefreshTimer = null;', '// ════════════════ Low-End Device');
    let getAllBooksCalls = 0;
    let deletedIds = [];
    const ctx = vm.createContext({
        window: { LuminaStore: { getLastWriteAt: () => Date.now() }, EngbotReadingUI: { store: { forget() {} } } },
        document: { visibilityState: 'visible', getElementById: () => null },
        DOM: {},
        currentUser: { id: 'u1', email: 'u@example.test' },
        usingCloud: true,
        isTranslatingWholeBook: true,
        currentBook: { id: 'origin-118', title: 'Origin' },
        readerActive: false,
        readerBook: null,
        invalidateStudioLibrary: () => {},
        flushPendingCloudOperations: async () => {},
        renderDigitalShelf: async () => {},
        renderScanShelf: async () => {},
        getAllBooks: async () => { getAllBooksCalls++; return []; },
        markBookAsDeleted: (id) => deletedIds.push(id),
        clearBookPendingCloudSync: () => {},
        deleteBookFromAllLocalDBs: async () => {},
        forgetBookSettings: () => {},
        isBookDeleted: () => false,
        selectBook: async () => {},
        resetHeroToEmptyState: () => {},
        setTimeout,
        clearTimeout,
        setInterval,
        clearInterval,
        console: { warn() {}, info() {} },
        Date,
    });
    vm.runInContext(realtimeSlice, ctx);

    // 118 chapter delta echo events arrive while translating -> ZERO full-library reloads!
    for (let i = 0; i < 118; i++) {
        ctx.scheduleRealtimeLibraryRefresh({ table: 'library_revisions', payload: { eventType: 'UPDATE' } });
    }
    assert.equal(ctx.triggerLibraryResync({ reason: 'poll' }), false, 'Background poll resync suppressed during active translation');
    await new Promise(r => setTimeout(r, 260));
    assert.equal(getAllBooksCalls, 0, 'Self-triggered Realtime echoes during translation must NOT trigger getAllBooks() reloads');

    // Remote DELETE event MUST still execute immediately even during translation!
    ctx.scheduleRealtimeLibraryRefresh({ table: 'books', payload: { eventType: 'DELETE', old: { slug: 'origin-118', id: 'uuid-1', title: 'Origin' } } });
    assert.deepEqual(deletedIds, ['origin-118'], 'Remote DELETE must still mark book deleted immediately');
    assert.equal(ctx.currentBook, null, 'Remote DELETE must clean up active book immediately even during translation');
});

test('2. EngbotJobStore compact checkpoints stay < 1 KB in localStorage, detect stale/zombie locks, and resume mid-book at exact Chapter K + Chunk M', async () => {
    const ls = makeStorage();
    const store = jobStoreMod.create({ indexedDBImpl: null, storage: ls });

    // Simulate 118-chapter job paused at Chapter 47 (index 46), Chunk 2 of 4
    const chaptersMap = {};
    for (let i = 0; i < 46; i++) {
        chaptersMap[String(i + 1)] = {
            status: 'complete',
            source: `Giant source text for chapter ${i + 1}. `.repeat(300),
            outputs: [`გიგანტური ქართული ტექსტი თავი ${i + 1}. `.repeat(300)],
        };
    }
    chaptersMap['47'] = {
        source: 'Chapter 47 source text.',
        outputs: ['Chunk 1 KA', 'Chunk 2 KA', null, null],
    };

    const key = 'lumina_tjob_user1_origin-118';
    const saved = await store.saveCheckpoint(key, {
        bookId: 'origin-118',
        ownerId: 'user1',
        title: 'Origin',
        targetLang: 'ka',
        engineMode: 'lm_studio',
        chapterIndex: 46,
        totalChapters: 118,
        chapters: chaptersMap,
        bookGlossary: Array.from({ length: 60 }, (_, i) => ({ en: `Term${i}`, ka: `ტერმინი${i}` })),
        rollingAnchors: Array.from({ length: 10 }, (_, i) => ({ en: `Anchor ${i}`, ka: `ღუზა ${i}` })),
        status: 'running',
    }, { activeChapterKey: '47', tabSessionId: 'tab_crashed_old', now: 1_000_000 });

    // Completed chapters 1..46 must be pruned (no multi-MB source/outputs arrays) while Ch 47 partial chunks stay intact!
    assert.equal(saved.completedChapterIds.length, 46);
    assert.equal(saved.chapters['1'].outputs, undefined, 'Completed chapter full outputs must be pruned from checkpoint');
    assert.ok(saved.chapters['1'].sourceHash, 'Completed chapter keeps compact sourceHash');
    assert.deepEqual(saved.partialChapterChunks, ['Chunk 1 KA', 'Chunk 2 KA', null, null]);
    assert.equal(saved.currentChapterChunksDone, 2);
    assert.equal(saved.bookGlossary.length, 40, 'Glossary bounded to 40 entries');
    assert.equal(saved.rollingAnchors.length, 3, 'Rolling anchors bounded to last 3');

    // localStorage pointer MUST stay tiny (< 1 KB) — zero 5 MB quota risk!
    const ptrStr = ls.getItem(key);
    assert.ok(ptrStr && ptrStr.length < 1024, `Expected compact <1KB localStorage pointer, got ${ptrStr?.length} bytes`);

    // Stale / zombie lock detection:
    // A. A different tab with a fresh heartbeat is still the current owner.
    assert.equal(store.isStaleRunningLock(JSON.parse(ptrStr), { now: 1_001_000, currentTabId: 'tab_fresh_reload' }), false);
    // B. Same tab but heartbeat expired (> 45s) -> stale!
    assert.equal(store.isStaleRunningLock(JSON.parse(ptrStr), { now: 1_060_000, currentTabId: 'tab_crashed_old' }), true);
    // C. Same tab with fresh heartbeat (5s old) -> live!
    assert.equal(store.isStaleRunningLock(JSON.parse(ptrStr), { now: 1_005_000, currentTabId: 'tab_crashed_old' }), false);

    // listResumablePointers discovers the crashed tab job cleanly
    const found = store.listResumablePointers('lumina_tjob_user1_', { now: 1_062_000, currentTabId: 'tab_fresh_reload' });
    assert.equal(found.length, 1);
    assert.equal(found[0].chapterIndex, 46);
    assert.equal(found[0].currentChapterChunksDone, 2);
    assert.equal(found[0].isStaleLock, true);
    assert.equal(found[0].canResume, true);
});

test('2b. A disconnected LM Studio run preserves the r52 checkpoint through reload and a switch to Server AI', async () => {
    const ls = makeStorage();
    const sharedStore = jobStoreMod.create({ indexedDBImpl: null, storage: ls });

    const chapters = Array.from({ length: 20 }, (_, i) => ({
        id: i + 1,
        title: `Chapter ${i + 1}`,
        text: `Chapter ${i + 1} sentence A about Edmond Kirsch in Bilbao. `.repeat(45) + '\n\n' +
              `Chapter ${i + 1} sentence B about Robert Langdon in Madrid. `.repeat(45),
    }));
    const book = { id: 'origin-20', title: 'Origin', lang: 'en', chapters };

    const deltaSavedChapters = [];
    const translatedCallsByChapter = new Map();

    function buildRunnerContext(bookRef, translateFn, {connectionIssue = '', local = true} = {}) {
        const serverOption = { hidden: true };
        const stopReason = { hidden: true, textContent: '' };
        const segmentDeadlines = [];
        const ctx = vm.createContext({
            EngbotCore: core,
            console: { log() {}, warn() {}, error() {}, info() {} },
            AbortController,
            AbortSignal,
            setTimeout(fn, ms) {
                if (ms >= 40000) segmentDeadlines.push(ms);
                return setTimeout(fn, ms);
            },
            clearTimeout,
            setInterval,
            clearInterval,
            DOM: {
                wbProgressPct: { textContent: '0%' },
                wbProgressBar: { style: {} },
                wbChapterLabel: { textContent: '' },
                wbLiveGeorgian: { textContent: '' },
                wbSentenceCounter: { textContent: '' },
                wbEtaRemaining: { textContent: '' },
                wbCharCounter: { textContent: '' },
            },
            window: {
                EngbotUI: { displayTitle: t => t },
                EngbotJobStore: sharedStore,
                EngbotTranslationMachine: translationMachineMod,
                __ENGBOT_RETRY_BACKOFF_MS: 0,
                EngbotLmStudio: {
                    enabled: () => true,
                    available: () => !connectionIssue && local,
                    settings: () => ({ model: 'qwen3-27b' }),
                    checkConnection: async () => connectionIssue,
                    async prepare() {},
                },
                LuminaStore: {
                    saveChapterDelta: async (_b, _c, idx) => { deltaSavedChapters.push(idx); return { ok: true }; },
                    flushPendingChapterDeltas: async () => ({ flushed: 0, remaining: 0 }),
                    isAuthError: () => false,
                },
            },
            localStorage: ls,
            luminaGatewayAvailable: false,
            geminiApiKey: '',
            groqApiKey: '',
            mistralApiKey: '',
            openRouterApiKey: '',
            customProviderUrl: '',
            getCurrentUserId: () => 'user-origin',
            currentBook: bookRef,
            isTranslatingWholeBook: false,
            cancelTranslationFlag: false,
            translationRequestController: null,
            geminiModel: 'gemini-2.5-pro',
            geminiPasses: 1,
            openRouterModel: '',
            customProviderModel: '',
            usingCloud: true,
            detectTextLang: core.detectLanguage,
            isDoubtedOrComplicatedSegment: () => false,
            scoreChunkComplexity: () => 0,
            isLmStudioSelectedAsPrimary: () => local,
            getLocalLmStudioModelProfile: () => ({ tier: 'large' }),
            getOptimalTranslationPipelineProfile: () => ({
                engineClass: local ? 'local' : 'server_kona',
                chunkCharLimit: local ? 1800 : 1050,
                maxSentences: local ? 16 : 12,
                concurrency: 1,
                localOnly: local,
            }),
            assessTranslation: core.assessTranslation,
            translationMachine: () => ({ translate: async (s) => `თავი ${s.replace(/\D+/g, '') || '1'}`, clear() {}, unpause() {}, resetCooldowns() {} }),
            saveTranslatedChapterDelta: async (_b, _c, idx) => { deltaSavedChapters.push(idx); return { ok: true, mode: 'delta' }; },
            saveBookToLocalDB: async () => {},
            saveBookToDB: async () => {},
            setTranslationStage() {},
            translationFailure() {},
            appendChunkLog() {},
            updateChunkRate() {},
            updateMiniDock() {},
            openModal() {},
            closeModal() {},
            buildChapterQueue() {},
            updateChapterQueueStatus() {},
            showToast() {},
            renderChaptersList() {},
            renderDigitalShelf() {},
            document: { getElementById: id => ({wbServerResumeOption: serverOption, wbStopReason: stopReason})[id] || null },
            getAllBooks: async () => [bookRef],
            translateChunkSmart: local ? undefined : translateFn,
            translateChunkLocal: local ? undefined : translateFn,
            translateChunkAI: translateFn,
        });
        const naturalStart = appJs.indexOf('function splitIntoNaturalSentences(');
        const naturalEnd = appJs.indexOf('document.addEventListener', naturalStart);
        vm.runInContext(appJs.slice(naturalStart, naturalEnd), ctx);
        vm.runInContext(section(appJs, 'function buildTranslationChunks(', 'async function startWholeBookTranslation('), ctx);
        vm.runInContext(section(appJs, 'const TJOB_PREFIX =', 'function buildTranslationChunks('), ctx);
        vm.runInContext(section(appJs, 'async function startWholeBookTranslation(', '// ══════════════════════════════════════════════════════════════════════════\n// ██ LOCK-SCREEN'), ctx);
        vm.runInContext(section(appJs, 'async function saveTranslatedBookEdition(', 'window.saveTranslatedBookEdition'), ctx);
        vm.runInContext(section(appJs, 'const headingTranslations =', '// When a book is translated,'), ctx);
        ctx.serverOption = serverOption;
        ctx.stopReason = stopReason;
        ctx.segmentDeadlines = segmentDeadlines;
        return ctx;
    }

    // Run 1: translate Chapters 1..8 fully + Chapter 9 Chunk 1, then simulate tab crash (cancel/abort on Ch 9 Chunk 2)!
    let ch9Calls = 0;
    let ctx1;
    ctx1 = buildRunnerContext(book, async (text) => {
        const m = text.match(/Chapter (\d+)/);
        const chNum = m ? Number(m[1]) : 0;
        translatedCallsByChapter.set(chNum, (translatedCallsByChapter.get(chNum) || 0) + 1);
        if (chNum === 9) {
            ch9Calls++;
            if (ch9Calls === 2) {
                ctx1.cancelWholeBookTranslation();
                return null;
            }
        }
        return text.split(/\n\s*\n/).map(para => (para.match(/\d+/g) || [])
            .map(n => 'თავი ' + n + ' ქართული წინადადება რომანის პერსონაჟების შესახებ.').join(' ')).join('\n\n');
    });

    await ctx1.startWholeBookTranslation();
    assert.equal(ctx1.isTranslatingWholeBook, false);
    assert.equal(deltaSavedChapters.length, 8, 'Chapters 1..8 saved via O(1) chapter delta');
    assert.ok(ls.totalBytes() < 2048, `localStorage must stay <2KB after 8 chapters, got ${ls.totalBytes()} bytes`);

    const cpMid = await sharedStore.loadCheckpoint('lumina_tjob_user-origin_origin-20');
    assert.equal(cpMid.chapterIndex, 8, 'Checkpoint stopped at Chapter 9 (0-based index 8)');
    assert.equal(cpMid.completedChapterIds.length, 8);
    assert.equal(cpMid.currentChapterChunksDone, 1, 'Chunk 1 of Chapter 9 preserved in checkpoint');

    cpMid.engineMode = 'lm_studio';
    delete cpMid.chapters['9'].segmentLayout;
    await sharedStore.saveCheckpoint('lumina_tjob_user-origin_origin-20', cpMid, {activeChapterKey: '9'});

    let disconnectedCalls = 0;
    const disconnected = buildRunnerContext(book, async () => { disconnectedCalls++; return null; }, {
        connectionIssue: 'Could not reach the selected LM Studio model.',
    });
    await disconnected.startWholeBookTranslation(true);
    assert.equal(disconnectedCalls, 0);
    assert.equal(disconnected.serverOption.hidden, false);
    assert.equal(disconnected.DOM.wbEtaRemaining.textContent, 'Paused');
    assert.equal(disconnected.stopReason.hidden, false);
    assert.match(disconnected.stopReason.textContent, /Could not reach.*\n8 of 20 chapters saved · 1 of \d+ segments saved on this device/);
    const afterDisconnect = await sharedStore.loadCheckpoint('lumina_tjob_user-origin_origin-20');
    assert.deepEqual(afterDisconnect.partialChapterChunks, cpMid.partialChapterChunks);

    // Successful HTTP responses can still fail validation. A subsequent empty result
    // and a cooldown reset must not erase the original reason or restart the chapter.
    const updates = [];
    let cloudCalls = 0, directCalls = 0;
    const rejected = buildRunnerContext(book, async () => { cloudCalls++; return null; });
    rejected.translateChunkSmart = async (src, lang, prev, next, brief, reject) => {
        reject('draft', 'invalid_json', 50);
        return null;
    };
    rejected.window.LuminaStore.createJob = async () => ({id:'job', update: async (...args) => { updates.push(args); return true; }});
    rejected.window.EngbotLmStudio.translateDirect = async (src, lang, opts) => {
        directCalls++;
        if (directCalls >= 3) return null;
        return 'ეს არის ქართული წინადადება რომანის პერსონაჟების შესახებ. '.repeat(Math.ceil(src.length / 55));
    };
    await rejected.startWholeBookTranslation(true);
    const stopped = await sharedStore.loadCheckpoint('lumina_tjob_user-origin_origin-20');
    assert.equal(stopped.status, 'paused', rejected.stopReason.textContent);
    assert.deepEqual(stopped.partialChapterChunks, cpMid.partialChapterChunks);
    assert.equal(cloudCalls, 0);
    assert.equal(directCalls, 3);
    assert.match(rejected.stopReason.textContent, /Chapter 9, segment 2.*number_mismatch/);
    const report = updates.at(-1)[4];
    assert.equal(updates.at(-1)[2], 'failed');
    assert.equal(report.saved, 1);
    assert.equal(report.events[0].stage, 'preflight');
    assert.equal(report.events[1].code, 'invalid_json');
    assert.ok(report.events.some(e => e.code === 'number_mismatch' && e.stage === 'sentence' && e.part === 1));
    assert.equal(report.events.at(-1).code, 'empty_output');
    assert.doesNotMatch(JSON.stringify(report), /Kirsch|წინადადება|Bilbao/);
    assert.equal(JSON.stringify(report.events), JSON.stringify(stopped.translationDiagnostics));

    // Fresh page with Server AI and different chunk limits still uses chapter 9's saved layout.
    const run2CallsByChapter = new Map();
    let firstTranslatedSource = null;
    const ctx2 = buildRunnerContext(book, async (text) => {
        firstTranslatedSource ??= text;
        const m = text.match(/Chapter (\d+)/);
        const chNum = m ? Number(m[1]) : 0;
        run2CallsByChapter.set(chNum, (run2CallsByChapter.get(chNum) || 0) + 1);
        return `თავი ${chNum} ქართული ლიტერატურული წინადადება ედმონდ კირშისა და რობერტ ლენგდონის შესახებ. `.repeat(Math.ceil(text.length / 75));
    }, {local: false});

    await ctx2.startWholeBookTranslation(true);
    for (let ch = 1; ch <= 8; ch++) {
        assert.equal(run2CallsByChapter.get(ch) || 0, 0, `Chapter ${ch} MUST NOT be re-translated on resume`);
    }
    const savedChunks = ctx2.buildTranslationChunks(book.chapters[8].text, 1800, 16, true).chunks;
    assert.equal(firstTranslatedSource, savedChunks[1]);
    assert.equal(run2CallsByChapter.get(9), savedChunks.length - 1, 'Chapter 9 must resume from Chunk 2 without re-translating Chunk 1');
    assert.ok(ctx2.segmentDeadlines.length > 0);
    assert.ok(ctx2.segmentDeadlines.every(ms => ms > translationMachineMod.SERVER_REQUEST_TIMEOUT_MS));
    assert.equal(book.chapters.every(c => c.text_ka && c.text_ka.length > 50), true, 'All 20 chapters completed');
    assert.equal(await sharedStore.loadCheckpoint('lumina_tjob_user-origin_origin-20'), null, 'Checkpoint cleaned up after 100% completion');

    // Reproduce the fallback that failed at part 3: keep parts 1 and 2, fix the
    // affected word locally and proceed to part 4, without retranslating the chapter.
    const sentences = [
        ['The street was empty.', 'ქუჩა ცარიელი იყო.'],
        ['A clock struck nine.', 'საათმა ცხრა დარეკა.'],
        ['The visitor at the front of the building slowly opened the door and looked around the room.', 'შენობის წინ მდგარმა სტუმარმა ნელა გააღო дверь და ოთახი მოათვალიერა.'],
        ['Nobody was there.', 'იქ არავინ იყო.'],
    ];
    const sample = {id:'script-case',lang:'en',title:'The visitor',chapters:[{id:1,title:'Chapter 1',text:sentences.map(s=>s[0]).join(' ')}]};
    const localRun = buildRunnerContext(sample, async()=>{cloudCalls++;return null;});
    let fills = 0;
    const seen = [];
    localRun.translateChunkSmart = async () => null;
    localRun.window.EngbotLmStudio.translateDirect = async text => {
        seen.push(text);
        return sentences.find(s=>s[0]===text)?.[1] || sentences.map(s=>s[1]).join(' ');
    };
    localRun.window.EngbotLmStudio.text = async prompt => {
        fills++;
        assert.equal(JSON.parse(prompt).source,sentences[2][0]);
        return 'კარი';
    };
    await localRun.startWholeBookTranslation();
    assert.equal(cloudCalls,0);
    assert.equal(fills,1,localRun.stopReason.textContent);
    assert.deepEqual(seen.slice(1),sentences.map(s=>s[0]));
    assert.match(sample.chapters[0].text_ka,/გააღო კარი და ოთახი მოათვალიერა/);
    assert.doesNotMatch(sample.chapters[0].text_ka,/дверь/);

});

test('3. 30B local LM Studio latency (35s-60s) NEVER trips isLocalSlow(), enforces concurrency=1, and sends ZERO calls to Oracle backend', async () => {
    const ls = makeStorage({
        luminaPreferredTranslationEngine: 'lm_studio',
        'engbot_lm_studio:u30b': JSON.stringify({
            url: 'http://localhost:1234/v1',
            token: '',
            model: 'qwen3-30b-a3b',
            models: ['qwen3-30b-a3b'],
            profiles: { 'qwen3-30b-a3b': { context: 32768, loaded: true, reasoning: [] } },
            enabled: true,
        }),
    });

    let activeLmRequests = 0;
    let maxConcurrentLmRequests = 0;
    let oracleCalls = [];
    let lmCalls = 0;

    const lmClient = lmStudioMod.create({
        storage: ls,
        owner: () => 'u30b',
        document: null,
        fetchImpl: async (url, init) => {
            if (String(url).includes('/api/server-translate') || String(url).includes('/api/book/glossary') || String(url).includes('/api/ai')) {
                oracleCalls.push(String(url));
                throw new Error('Oracle backend MUST NOT be called in LM Studio mode!');
            }
            activeLmRequests++;
            maxConcurrentLmRequests = Math.max(maxConcurrentLmRequests, activeLmRequests);
            lmCalls++;
            const body = JSON.parse(init.body || '{}');
            const userMsg = (body.messages || []).map(m => m.content).join('\n');
            await new Promise(r => setTimeout(r, 5));
            activeLmRequests--;
            if (userMsg.includes('"glossary"')) {
                return new Response(JSON.stringify({
                    choices: [{ message: { content: JSON.stringify({ glossary: [{ en: 'Edmond Kirsch', ka: 'ედმონდ კირში' }] }) } }],
                }));
            }
            if (userMsg.includes('"paragraphs"')) {
                return new Response(JSON.stringify({
                    choices: [{ message: { content: '<think>planning literary Georgian</think>' + JSON.stringify({ paragraphs: [{ id: 0, text: 'ედმონდ კირშმა ბილბაოს მუზეუმში სიტყვა წარმოთქვა.' }], uncertain: false }) } }],
                }));
            }
            return new Response(JSON.stringify({
                choices: [{ message: { content: 'ედმონდ კირშმა ბილბაოს მუზეუმში სიტყვა წარმოთქვა.' } }],
            }));
        },
    });

    const latencySlice = section(appJs, '// Local LM Studio Latency Tracker', 'let translationEngineStatusEl = null;');
    const profileSlice = section(appJs, 'function getOptimalTranslationPipelineProfile(', 'function translationMachine() {');
    const chunkLocalSlice = section(appJs, 'async function translateChunkLocal(', '// The local tier is the source of truth');
    const headingSlice = section(appJs, 'const headingTranslations =', '// When a book is translated,');
    const glossarySlice = section(appJs, 'async function ensureBookGlossary(', 'window.cycleSleepTimer =');

    const ctx = vm.createContext({
        window: {
            EngbotLmStudio: lmClient,
            EngbotTranslationPhases: phasesMod,
            EngbotChapterContext: chapterCtxMod,
            EngbotPack: packMod,
            EngbotAdminAiRoute: { get: () => ({ id: 'auto', kind: 'auto', provider: null }) },
            LUMINA_RUNTIME_CONFIG: { API_URL: 'https://92.5.71.162.sslip.io' },
            LuminaStore: { isReady: () => false },
        },
        EngbotCore: core,
        localStorage: ls,
        getCurrentUserId: () => 'u30b',
        geminiApiKey: 'AIza-present-but-lm-is-primary',
        groqApiKey: '',
        mistralApiKey: '',
        openRouterApiKey: '',
        customProviderUrl: '',
        serverAiStatus: { gemini_configured: true },
        phaseTranslator: null,
        phaseTranslatorOwner: null,
        phaseTranslatorPref: null,
        activeTranslationBook: { id: 'origin', title: 'Origin', glossary: [], chapters: [{ id: 1, title: 'Prologue', text: 'Edmond Kirsch spoke at the Guggenheim Museum in Bilbao.' }] },
        currentBook: null,
        activeChapterBriefObj: null,
        activeChapterContextBrief: '',
        translationRequestController: { signal: new AbortController().signal },
        assessTranslation: core.assessTranslation,
        detectTextLang: core.detectLanguage,
        applyKaRuleEngine: t => t,
        finishMachineTranslation: (_src, out) => out,
        deterministicTranslateChunk: async () => { oracleCalls.push('/api/server-translate'); return null; },
        translationMachine: () => ({ translate: async () => { oracleCalls.push('/api/server-translate'); return null; }, failures: () => [] }),
        callCloudJSON: async () => { oracleCalls.push('/api/ai'); return null; },
        parseModelJSON: (s) => {
            const clean = String(s || '').replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
            return JSON.parse(clean);
        },
        setTranslationStage: () => {},
        recordEngineUse: () => {},
        lastTranslationFailure: '',
        fetch: async (url) => { oracleCalls.push(String(url)); return { ok: false, status: 500 }; },
        AbortSignal,
        Date,
        Math,
        Number,
        String,
        Boolean,
        Array,
        Object,
        JSON,
        Map,
        Set,
        Promise,
    });
    vm.runInContext(latencySlice + '\n' + profileSlice + '\n' + chunkLocalSlice + '\n' + headingSlice + '\n' + glossarySlice, ctx);

    // 1. 35s-60s latencies on 30B model MUST NOT trip isLocalSlow()!
    for (const ms of [35000, 42000, 58000, 49000, 62000]) {
        ctx.recordLocalLatency(ms, true);
        assert.equal(ctx.isLocalSlow(), false, `30B latency ${ms}ms must NOT trip isLocalSlow()`);
    }

    // 2. Profile enforces concurrency = 1, localOnly = true, timeoutMs >= 180s
    const prof = ctx.getOptimalTranslationPipelineProfile('ka', { bookChapters: 118 });
    assert.equal(prof.engineClass, 'local');
    assert.equal(prof.concurrency, 1);
    assert.equal(prof.localOnly, true);
    assert.equal(prof.allowBackendFallback, false);
    assert.ok(prof.timeoutMs >= 180000, `30B timeout must be >= 180s, got ${prof.timeoutMs}`);

    // 3. Glossary extraction via ensureBookGlossary uses LM Studio, ZERO /api/book/glossary calls!
    const bookObj = ctx.activeTranslationBook;
    const gloss = await ctx.ensureBookGlossary(bookObj, 'ka');
    assert.ok(Array.isArray(gloss) && gloss.length === 1 && gloss[0].en === 'Edmond Kirsch');

    // 4. Phase translation + translateChunkLocal + translateChapterHeading all stay 100% on LM Studio!
    const pt = ctx.getPhaseTranslator();
    const out = await pt.translate('Edmond Kirsch spoke at the Guggenheim Museum in Bilbao.', 'ka', { mode: 'quality' });
    assert.ok(out && out.includes('ედმონდ კირშმა'));
    const directChunk = await ctx.translateChunkLocal('Edmond Kirsch spoke at the Guggenheim Museum in Bilbao.', 'ka');
    assert.ok(directChunk && directChunk.includes('ედმონდ კირშმა'));
    const heading = await ctx.translateChapterHeading({ id: 1, title: 'Bilbao Museum' }, 'ka');
    assert.ok(heading && heading.length > 0);

    assert.equal(oracleCalls.length, 0, `Expected ZERO Oracle backend calls, got: ${JSON.stringify(oracleCalls)}`);
    assert.ok(lmCalls >= 3, 'LM Studio must handle glossary, body, and heading locally');
    assert.equal(maxConcurrentLmRequests, 1, 'LM Studio must stay strictly serial (concurrency = 1)');

    // 5. Verify non-LM-Studio Oracle-routed Server Gemini caps concurrency <= 2 on big books
    ls.setItem('luminaPreferredTranslationEngine', 'ensemble');
    ctx.geminiApiKey = '';
    ctx.window.EngbotLmStudio = { enabled: () => false, available: () => false };
    const srvBigProf = ctx.getOptimalTranslationPipelineProfile('ka', { bookChapters: 118 });
    assert.ok(srvBigProf.concurrency <= 2, `Oracle-routed big book concurrency must be <= 2, got ${srvBigProf.concurrency}`);
    assert.ok(srvBigProf.interChunkDelayMs > 0, 'Oracle-routed big book must apply inter-chunk pacing');
});

test('4. Consecutive chapter failures gracefully auto-pause at threshold (3) with exact checkpoint & never wedge isTranslatingWholeBook, then resume cleanly', async () => {
    const ls = makeStorage();
    const sharedStore = jobStoreMod.create({ indexedDBImpl: null, storage: ls });

    const book = {
        id: 'origin-10',
        title: 'Origin',
        lang: 'en',
        chapters: Array.from({ length: 10 }, (_, i) => ({
            id: i + 1,
            title: `Chapter ${i + 1}`,
            text: `Chapter ${i + 1} narrative about Robert Langdon uncovering a hidden symbol in Spain.`,
        })),
    };

    const resumeBtn = { classList: makeClassList(['hidden']), style: { display: 'none' } };
    const resumeText = { textContent: '' };
    const retryBtn = { hidden: true };
    const toasts = [];
    let failCh4 = true;
    const chCalls = new Map();

    const ctx = vm.createContext({
        EngbotCore: core,
        console: { log() {}, warn() {}, error() {}, info() {} },
        AbortController,
        AbortSignal,
        setTimeout,
        clearTimeout,
        setInterval,
        clearInterval,
        DOM: {
            wbProgressPct: { textContent: '0%' },
            wbProgressBar: { style: {} },
            wbChapterLabel: { textContent: '' },
            wbLiveGeorgian: { textContent: '' },
            wbSentenceCounter: { textContent: '' },
            wbCharCounter: { textContent: '' },
        },
        window: {
            EngbotUI: { displayTitle: t => t },
            EngbotJobStore: sharedStore,
            __ENGBOT_RETRY_BACKOFF_MS: 0,
        },
        localStorage: ls,
        getCurrentUserId: () => 'u-pause',
        currentBook: book,
        isTranslatingWholeBook: false,
        cancelTranslationFlag: false,
        translationRequestController: null,
        geminiModel: 'gemini-2.5-pro',
        geminiPasses: 1,
        openRouterModel: '',
        customProviderModel: '',
        usingCloud: false,
        detectTextLang: core.detectLanguage,
        assessTranslation: core.assessTranslation,
        translationMachine: () => ({ translate: async (s) => `თავი ${s.replace(/\D+/g, '') || '1'}`, clear() {}, unpause() {}, resetCooldowns() {} }),
        saveBookToDB: async () => {},
        setTranslationStage() {},
        translationFailure() {},
        appendChunkLog() {},
        updateChunkRate() {},
        updateMiniDock() {},
        openModal() {},
        closeModal() {},
        buildChapterQueue() {},
        updateChapterQueueStatus() {},
        showToast: (msg, kind) => toasts.push({ msg, kind }),
        renderChaptersList() {},
        renderDigitalShelf() {},
        document: {
            getElementById: (id) => {
                if (id === 'wbResumeButton') return resumeBtn;
                if (id === 'wbResumeButtonText') return resumeText;
                if (id === 'wbRetryButton') return retryBtn;
                return null;
            },
        },
        getAllBooks: async () => [book],
        translateChunkAI: async (text) => {
            const m = text.match(/Chapter (\d+)/);
            const chNum = m ? Number(m[1]) : 0;
            chCalls.set(chNum, (chCalls.get(chNum) || 0) + 1);
            if (chNum === 4 && failCh4) return null;
            return `თავი ${chNum} რობერტ ლენგდონი ესპანეთში დაფარულ სიმბოლოს პოულობს.`;
        },
    });
    const naturalStart = appJs.indexOf('function splitIntoNaturalSentences(');
    const naturalEnd = appJs.indexOf('document.addEventListener', naturalStart);
    vm.runInContext(appJs.slice(naturalStart, naturalEnd), ctx);
    vm.runInContext(section(appJs, 'function buildTranslationChunks(', 'async function startWholeBookTranslation('), ctx);
    vm.runInContext(section(appJs, 'const TJOB_PREFIX =', 'function buildTranslationChunks('), ctx);
    vm.runInContext(section(appJs, 'async function startWholeBookTranslation(', '// ══════════════════════════════════════════════════════════════════════════\n// ██ LOCK-SCREEN'), ctx);
    vm.runInContext(section(appJs, 'async function saveTranslatedBookEdition(', 'window.saveTranslatedBookEdition'), ctx);
    vm.runInContext(section(appJs, 'const headingTranslations =', '// When a book is translated,'), ctx);

    await ctx.startWholeBookTranslation();

    // Must NOT stay wedged in isTranslatingWholeBook = true!
    assert.equal(ctx.isTranslatingWholeBook, false, 'isTranslatingWholeBook must reset cleanly after auto-pause');
    assert.equal(chCalls.get(4), 3, 'Chapter 4 must retry cleanly up to consecutive failure threshold (3)');

    const pausedJob = await sharedStore.loadCheckpoint('lumina_tjob_u-pause_origin-10');
    assert.equal(pausedJob.status, 'paused', 'Job must gracefully auto-pause after 3 consecutive errors');
    assert.equal(pausedJob.chapterIndex, 3, 'Checkpoint must stay pinned at exact failing Chapter 4 (index 3)');
    assert.equal(pausedJob.consecutiveErrors, 3);
    assert.ok(pausedJob.lastError && pausedJob.lastError.includes('Chapter 4'), `Expected lastError with Chapter 4, got: ${JSON.stringify(pausedJob.lastError)}`);
    assert.equal(pausedJob.completedChapterIds.length, 3, 'Chapters 1..3 preserved as completed');

    assert.match(ctx.DOM.wbChapterLabel.textContent, /Paused at Ch\. 4\/10 — Click Resume to continue/);
    assert.equal(resumeBtn.classList.contains('hidden'), false, 'Resume button must be visible');
    assert.match(resumeText.textContent, /Resume from Ch\. 4\/10|Continue Translation \(from Chapter 4\)/);

    // Compact paused pointer must survive supabase-store boot purge!
    const purgeStore = setupSupabaseStoreMock();
    purgeStore.ls.setItem('lumina_tjob_u-pause_origin-10', ls.getItem('lumina_tjob_u-pause_origin-10'));
    vm.runInNewContext(supabaseStoreJs, {
        window: { location: new URL('https://studio.example.test/'), supabase: { createClient: () => ({ auth: {} }) }, EngbotLibrarySync: libSyncMod },
        localStorage: purgeStore.ls,
        sessionStorage: makeStorage(),
        console: { info() {}, warn() {}, error() {}, log() {} },
        structuredClone, URL, URLSearchParams, Headers, Request, AbortSignal, fetch: async () => ({ ok: true }),
    });
    assert.ok(purgeStore.ls.getItem('lumina_tjob_u-pause_origin-10'), 'Paused compact checkpoint pointer must survive boot purge');

    // Now heal the failure and Resume -> Chapters 1..3 NEVER re-translated, Chapters 4..10 finish!
    failCh4 = false;
    chCalls.clear();
    await ctx.startWholeBookTranslation(true);
    assert.equal(chCalls.get(1) || 0, 0, 'Chapter 1 must NOT be re-translated');
    assert.equal(chCalls.get(2) || 0, 0, 'Chapter 2 must NOT be re-translated');
    assert.equal(chCalls.get(3) || 0, 0, 'Chapter 3 must NOT be re-translated');
    assert.equal(chCalls.get(4), 1, 'Chapter 4 translates cleanly on resume');
    assert.equal(book.chapters.every(c => c.text_ka && c.text_ka.includes('რობერტ ლენგდონი')), true);
    assert.equal(ctx.DOM.wbProgressPct.textContent, '100%');
});

test('5. Release bump: index.html assets bumped to release=61, sw.js CACHE_VERSION bumped to engbot-v1.59.0-r61, and boot purge preserves paused checkpoints', () => {
    assert.match(swJs, /const CACHE_VERSION = 'engbot-v1\.59\.0-r61';/);

    for (const asset of [
        'static/lm-studio.js',
        'static/local-translation.js',
        'static/translation-phases.js',
        'static/translation-machine.js',
        'static/chapter-context.js',
        'static/engine-pack.js',
        'static/georgian-linguistics.js',
        'static/english-linguistics.js',
        'static/job-store.js',
        'static/supabase-store.js',
        'static/app.js',
    ]) {
        const escaped = asset.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        assert.match(indexHtml, new RegExp(`${escaped}\\?v=1\\.59\\.0&release=61`), `${asset} must be bumped to release=61 in index.html`);
    }

    assert.match(indexHtml, /jp\.status === 'running' \|\| jp\.status === 'paused' \|\| jp\.status === 'failed'/, 'index.html boot purge must preserve compact paused/failed translation pointers');
});

test('Failed attempts stay bounded, render safely and only export controlled fields', async () => {
    const details = {hidden:true}, log = {}, reason = {};
    const ctx = vm.createContext({EngbotCore:core, document:{getElementById: id => ({wbDiagnostics:details,wbDiagnosticsLog:log,wbStopReason:reason})[id]}});
    vm.runInContext(section(appJs, 'function buildTranslationChunks(', 'async function startWholeBookTranslation('), ctx);
    const job = {};
    const trace = ctx.segmentDiagnostics(job, 48, 15, 310, true);
    for (let i=0; i<30; i++) trace.reject('private-text','secret-key', 'unlogged response');
    trace.reject('direct', 'wrong_script_ratio', 'Álvaro?');
    trace.reject('retry', 'empty_output');
    assert.equal(trace.last.code,'wrong_script_ratio');
    job.translationDiagnostics[0].private = 'secret-key';
    const report = ctx.translationReport(job);
    assert.equal(report.events.length,24);
    assert.doesNotMatch(JSON.stringify(report), /private|secret|unlogged|Álvaro/);
    ctx.showWholeBookStop('Paused',job);
    await ctx.reportTranslationStop({update:async()=>false},job,47,'Paused');
    assert.match(reason.textContent,/did not confirm receipt/);
    assert.equal(details.hidden,false);
    assert.match(log.textContent,/Ch. 48, segment 15/);
    assert.match(log.textContent,/wrong_script_ratio/);
    const units = ctx.translationRecoveryUnits('“Álvaro?” she asked. He looked up.\n\n“Who?” he replied.');
    assert.equal(units.length,3);
    assert.equal(units[0].text,'“Álvaro?” she asked.');
    assert.equal(units[2].separator,'\n\n');
    assert.equal(units[2].text,'“Who?” he replied.');
});

test('The job writer sends diagnostics to the owner-scoped error column only when supplied',async()=>{
    let owner = 'one', payload, filter;
    const query = {select(){return this;},eq(k,v){filter[k]=v;return this;},
        maybeSingle: async()=>({data:{id:1,book_id:1}}),update(p){payload=p;filter={};return this;}};
    filter = {};
    const ctx=vm.createContext({client:{from:()=>query},userId:owner,isReady:()=>true,filterBookById:q=>q});
    vm.runInContext(section(supabaseStoreJs,'async function createJob(', '  /**'),ctx);
    const job=await ctx.createJob(1,'parse',118,'Running','current');
    const report={version:1,events:[{code:'wrong_script_ratio'}]};
    assert.ok(await job.update(47,118,'failed','Paused',report));
    assert.deepEqual(JSON.parse(payload.error),report);
    assert.deepEqual(filter,{id:'current',user_id:'one'});
    await job.update(47,118,'running','Running');
    assert.equal('error' in payload,false);
    ctx.userId='two';
    assert.equal(await job.update(47,118,'failed','Paused',report),false);
});

function leaseFixture(replies){
    const actions=[];
    let heartbeat, clears=0;
    const ctx=vm.createContext({userId:'owner',isReady:()=>true,crypto:{randomUUID:()=> 'worker-token'},AbortSignal,DOMException,window:{},
        setInterval:fn=>{heartbeat=fn;return 1;},clearInterval:()=>{clears++;},setTimeout:fn=>fn(),
        withAuthRetry:fn=>fn(),isAuthError:()=>false,isRetryableBatchError:e=>e.retryable,
        client:{rpc:(fn,opts)=>({abortSignal:async()=>{
            assert.equal(fn,'manage_translation_lease');
            assert.equal(opts.p_token,'worker-token');
            actions.push(opts.p_action);
            const reply=replies.shift();
            if(reply==='timeout')throw Object.assign(Error('timeout'),{retryable:true});
            return {data:reply};
        }})}});
    vm.runInContext(section(supabaseStoreJs,'async function withBookTranslationLease(', 'function chapterMutationPrefix('),ctx);
    return {ctx,actions,heartbeat:()=>heartbeat(),clears:()=>clears};
}
test('A sleeping tab can resume a free lease and a failed heartbeat is retried without overlapping renewals',async()=>{
    const fixture=leaseFixture([true,'timeout',true,false,true,true]);
    await fixture.ctx.withBookTranslationLease('example',async lock=>{
        fixture.heartbeat();
        await Promise.all([lock.check(),lock.check(true)]);
        await lock.check(true);
    });
    assert.deepEqual(fixture.actions,['acquire','renew','renew','renew','acquire','release']);
    assert.equal(fixture.clears(),1);
});
test('A competing device wins a lease conflict and no further writes are authorized',async()=>{
    const f=leaseFixture([true,false,false,false]);
    await f.ctx.withBookTranslationLease('example',async lock=>{
        await assert.rejects(lock.check(true),/Another session/);
        await assert.rejects(lock.check(),/Another session/);
    });
    assert.deepEqual(f.actions,['acquire','renew','acquire','release']);
});
test('Lease retry promptly stops when accounts change or connectivity is lost',async()=>{
    const f=leaseFixture([true,'timeout','timeout','timeout',true]);
    await f.ctx.withBookTranslationLease('example',async lock=>{
        await assert.rejects(lock.check(true),/three attempts/);
        f.ctx.userId='other';
        await assert.rejects(lock.check(),/Account changed/);
    });
    assert.deepEqual(f.actions,['acquire','renew','renew','renew']);
});

test('Resuming under a lease skips obsolete empty legacy writes and retries only real translations',async()=>{
    const ack=[],sent=[];
    const entries=[['empty',{mutationId:'v1',chapter:{text_ka:null,translation_state:{ka:{mode:'refine'}}}}],
        ['valid',{mutationId:'v2',chapter:{text_ka:'ქართული ტექსტი',translation_state:{ka:{mode:'refine'}}}}]];
    const ctx=vm.createContext({userId:'one',isReady:()=>true,listPendingChapterDeltas:async()=>entries,
        window:{EngbotJobStore:{acknowledgeMutation:async(...args)=>ack.push(args)}},getPendingDeltaCount:async()=>0,
        saveChapterDelta:async(book,ch,idx,opts)=>{sent.push([ch.text_ka,opts.leaseToken]);return {ok:true};}});
    vm.runInContext(section(supabaseStoreJs,'async function flushPendingChapterDeltas(', 'async function getPendingDeltaCount('),ctx);
    await ctx.flushPendingChapterDeltas('book',{leaseToken:'valid-token',check:async()=>{}});
    assert.deepEqual(ack,[['empty','v1']]);
    assert.deepEqual(sent,[['ქართული ტექსტი','valid-token']]);
});
