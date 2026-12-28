'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function makeStorage(initial = {}) {
    const map = new Map(Object.entries(initial));
    return {
        getItem: (k) => (map.has(String(k)) ? map.get(String(k)) : null),
        setItem: (k, v) => map.set(String(k), String(v)),
        removeItem: (k) => map.delete(String(k)),
        clear: () => map.clear(),
        get length() { return map.size; },
        key: (i) => [...map.keys()][i] ?? null,
        _map: map,
    };
}

function loadSupabaseStore({ localStorage, sessionStorage, client }) {
    const src = fs.readFileSync(path.join(__dirname, '../static/supabase-store.js'), 'utf8');
    const win = {
        location: new URL('https://studio.example.test/'),
        localStorage,
        sessionStorage,
        supabase: { createClient: () => client },
        EngbotLibrarySync: require('../static/library-sync.js'),
    };
    const ctx = {
        window: win,
        localStorage,
        sessionStorage,
        URL,
        URLSearchParams,
        Headers,
        Request,
        AbortSignal,
        structuredClone,
        console: { info() {}, warn() {}, error() {}, log() {} },
        fetch: async () => ({ ok: true, json: async () => ({}) }),
    };
    vm.createContext(ctx);
    vm.runInContext(src, ctx);
    return { store: win.LuminaStore, window: win };
}

test('supabase-store boot purge preserves active compact lumina_tjob_* resumable translation checkpoints', () => {
    const activeJobKey = 'lumina_tjob_user-123_book_999';
    const activeJobVal = JSON.stringify({
        bookId: 'book_999',
        title: 'The Clockmaker',
        status: 'running',
        chapterIdx: 2,
        totalChapters: 8,
        updatedAt: Date.now(),
    });
    const bloatedLegacyKey = 'lumina_tjob_user-123_legacy_huge';
    const bloatedLegacyVal = 'x'.repeat(20000);

    const ls = makeStorage({
        [activeJobKey]: activeJobVal,
        [bloatedLegacyKey]: bloatedLegacyVal,
    });
    const ss = makeStorage();

    loadSupabaseStore({ localStorage: ls, sessionStorage: ss, client: { auth: {}, from: () => ({}) } });

    assert.equal(ls.getItem(activeJobKey), activeJobVal, 'Active compact lumina_tjob_* checkpoint pointer must survive page reload');
    assert.equal(ls.getItem(bloatedLegacyKey), null, 'Bloated legacy lumina_tjob_* blob should still be purged');
});

test('supabase-store avoids PostgreSQL 22P02 invalid UUID errors for non-UUID studio slugs and invalidates cache on deleteBook', async () => {
    const calls = [];
    const booksRows = [
        { id: '11111111-1111-4111-8111-111111111111', slug: 'book_1712345678901', user_id: 'user-uuid-1111-2222-3333-444444444444', title: 'Clockmaker', metadata: { bookmarks: {} }, updated_at: '2026-01-01T00:00:00Z', created_at: '2026-01-01T00:00:00Z' },
    ];
    let deleted = false;
    const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

    function makeQuery(table) {
        const filters = [];
        let op = 'select';
        const q = {
            select() { return q; },
            update(payload) { op = 'update'; calls.push({ table, op, payload, filters }); return q; },
            delete() { op = 'delete'; calls.push({ table, op, filters }); return q; },
            eq(col, val) {
                if (col === 'id' && !UUID_RE.test(String(val))) {
                    throw new Error(`22P02 invalid input syntax for type uuid: "${val}"`);
                }
                filters.push(['eq', col, val]);
                return q;
            },
            or(expr) {
                const idMatch = expr.match(/id\.eq\.([^,)]+)/);
                if (idMatch && !UUID_RE.test(idMatch[1])) {
                    throw new Error(`22P02 invalid input syntax for type uuid: "${idMatch[1]}"`);
                }
                filters.push(['or', expr]);
                return q;
            },
            in() { return q; },
            order() { return q; },
            range() { return q; },
            abortSignal() { return q; },
            maybeSingle() {
                const payload = table === 'books'
                    ? { data: deleted ? null : booksRows[0], error: null }
                    : { data: null, error: null };
                const res = {
                    abortSignal() { return res; },
                    then(resolve, reject) { return Promise.resolve(payload).then(resolve, reject); },
                };
                return res;
            },
            then(resolve, reject) {
                if (op === 'delete' && table === 'books') deleted = true;
                const data = table === 'books' ? (deleted ? [] : booksRows) : [];
                return Promise.resolve({ data, error: null }).then(resolve, reject);
            },
        };
        return q;
    }

    const storageRemovals = [];
    const client = {
        auth: { getUser: async () => ({ data: { user: { id: 'user-uuid-1111-2222-3333-444444444444' } } }) },
        rpc: async () => ({ data: 'rev-1', error: null }),
        from: (table) => makeQuery(table),
        storage: {
            from: () => ({
                remove: async (paths) => { storageRemovals.push(...paths); return { data: [], error: null }; },
                list: async () => ({ data: [], error: null }),
            }),
        },
    };

    const userJson = JSON.stringify({ id: 'user-uuid-1111-2222-3333-444444444444', email: 'u@example.test' });
    const ls = makeStorage({ lumina_auth_user: userJson });
    const ss = makeStorage({ lumina_auth_user: userJson });
    const { store } = loadSupabaseStore({ localStorage: ls, sessionStorage: ss, client });
    await store.init();

    // Non-UUID slug operations must NEVER trigger 22P02 invalid UUID query
    const okProg = await store.updateProgress('book_1712345678901', 42, 2, 10);
    assert.equal(okProg, true, 'updateProgress must succeed for non-UUID studio slug');

    const syncedBms = await store.syncBookBookmarks('book_1712345678901', {
        'bookmark:b1': { slot: 'bookmark:b1', value: { chapterId: 1, sentence: 5 }, observed_at: '2026-01-02T00:00:00Z' },
    });
    assert.ok(syncedBms && syncedBms['bookmark:b1'], 'syncBookBookmarks must succeed for non-UUID studio slug');

    const fetchedBms = await store.fetchBookBookmarks('book_1712345678901');
    assert.ok(fetchedBms && typeof fetchedBms === 'object', 'fetchBookBookmarks must succeed for non-UUID studio slug');

    // syncBookGlossary must also work when given the book's UUID row_id
    const okGloss = await store.syncBookGlossary('11111111-1111-4111-8111-111111111111', { Order: 'ორდენი' });
    assert.equal(okGloss, true, 'syncBookGlossary must succeed for UUID book ID');

    // Prime incremental cache, then deleteBook -> subsequent getAllBooks must NOT return stale deleted book
    const beforeDel = await store.getAllBooks();
    assert.equal(beforeDel.length, 1);
    const delOk = await store.deleteBook('book_1712345678901');
    assert.equal(delOk, true);
    assert.ok(storageRemovals.some(p => p.includes('11111111-1111-4111-8111-111111111111')), 'deleteBook must resolve rowId for storage purge');
    const afterDel = await store.getAllBooks();
    assert.equal(afterDel.length, 0, 'deleteBook must invalidate incrementalLibrary cache so deleted book disappears immediately');
});

test('translation-machine never sends OpenRouter key as X-Gemini-Key / payload.api_key', async () => {
    const sent = [];
    const ls = makeStorage({
        openRouterApiKey: 'sk-or-v1-secret-openrouter-key',
    });
    const prevLS = global.localStorage;
    global.localStorage = ls;
    try {
        const tm = require('../static/translation-machine.js');
        const machine = tm.create({
            server: '/api/server-translate',
            assess: () => ({ ok: true }),
            fetchImpl: async (url, init) => {
                sent.push({ url, headers: init.headers, body: JSON.parse(init.body) });
                return {
                    ok: true,
                    json: async () => ({ success: true, translated: 'გამარჯობა მსოფლიო', engine: 'kona2' }),
                };
            },
        });
        const out = await machine.translate('Hello world', 'en', 'ka');
        assert.equal(out, 'გამარჯობა მსოფლიო');
        assert.equal(sent.length, 1);
        assert.equal(sent[0].body.api_key, undefined, 'OpenRouter key must NOT be sent as Gemini payload.api_key');
        assert.equal(sent[0].headers['X-Gemini-Key'], undefined, 'OpenRouter key must NOT be sent as X-Gemini-Key');
        assert.equal(sent[0].headers['X-Goog-Api-Key'], undefined, 'OpenRouter key must NOT be sent as X-Goog-Api-Key');
    } finally {
        global.localStorage = prevLS;
    }
});

test('scanner transcribeBlob serializes concurrent PDF OCR worker calls instead of throwing and dropping pages', async () => {
    const scannerSrc = fs.readFileSync(path.join(__dirname, '../static/scanner.js'), 'utf8');
    const funcStart = scannerSrc.indexOf('  async function transcribeBlob(');
    const funcEnd = scannerSrc.indexOf('\n  const scannerApi = {', funcStart);
    assert.ok(funcStart > 0 && funcEnd > funcStart);

    const active = { count: 0, maxConcurrent: 0 };
    const ctx = {
        state: { running: false, cancel: false, lang: 'auto' },
        URL: { createObjectURL: () => 'blob:mock', revokeObjectURL: () => {} },
        scanOnePage: async (page) => {
            active.count++;
            active.maxConcurrent = Math.max(active.maxConcurrent, active.count);
            await new Promise((r) => setTimeout(r, 25));
            page.status = 'done';
            page.text = 'Recognized page ' + page.blob.pageNum;
            page.quality = 92;
            page.engine = 'offline';
            active.count--;
        },
        Promise,
    };
    vm.createContext(ctx);
    vm.runInContext(scannerSrc.slice(funcStart, funcEnd), ctx);

    // Simulate 2-lane PDF OCR workers calling transcribeBlob concurrently
    const [r1, r2] = await Promise.all([
        ctx.transcribeBlob({ pageNum: 1 }, 'eng'),
        ctx.transcribeBlob({ pageNum: 2 }, 'eng'),
    ]);
    assert.equal(r1.text, 'Recognized page 1');
    assert.equal(r2.text, 'Recognized page 2');
    assert.equal(active.maxConcurrent, 1, 'Concurrent transcribeBlob calls must serialize cleanly');
});

test('EngbotCore.reflowNarrativeParagraphs recognizes Georgian headings and conjunctions without ASCII \\b bug', () => {
    const core = require('../static/engine-core.js');

    const raw = 'თავი 1\nპირველი აბზაცი იწყება აქ.\n\nპროლოგი\nმეორე აბზაცი აქ არის.';
    const out = core.reflowNarrativeParagraphs(raw);
    assert.ok(out.includes('თავი 1\n\nპირველი აბზაცი'), `Georgian heading 'თავი 1' must stay separated from body: ${JSON.stringify(out)}`);
    assert.ok(out.includes('პროლოგი\n\nმეორე აბზაცი'), `Georgian heading 'პროლოგი' must stay separated from body: ${JSON.stringify(out)}`);

    // Dangling Georgian conjunction before blank line must rejoin the split sentence
    const splitKa = 'მან წიგნი გახსნა და\n\nდაიწყო კითხვა.';
    const rejoined = core.reflowNarrativeParagraphs(splitKa);
    assert.equal(rejoined, 'მან წიგნი გახსნა და დაიწყო კითხვა.');
});

test('EngbotBookStructure.structure cleanly joins cross-page sentences without leaving newline+space', () => {
    const structure = require('../static/book-structure.js');

    const pages = [
        { index: 1, text: 'Chapter 1\nThe clockmaker walked along the river and' },
        { index: 2, text: 'stopped beside the stone bridge.' },
    ];
    const res = structure.structure(pages, { isKa: false });
    assert.equal(res.chapters.length, 1);
    assert.ok(
        res.chapters[0].text.includes('river and stopped beside'),
        `Cross-page sentence should join with a single space, got: ${JSON.stringify(res.chapters[0].text)}`
    );
});

test('EngbotLibrarySync.persistentStorage recovers after a transient IndexedDB open failure', async () => {
    const sync = require('../static/library-sync.js');
    let opens = 0;
    const fakeIdb = {
        open() {
            opens++;
            const req = {};
            setTimeout(() => {
                if (opens === 1) {
                    req.onblocked && req.onblocked();
                } else {
                    req.result = {
                        transaction: () => {
                            const tx = {};
                            const store = {
                                get: () => {
                                    const r = { result: { schema: 1, owner: 'u1', revision: 'r1', books: [], chapters: [] } };
                                    setTimeout(() => tx.oncomplete && tx.oncomplete(), 0);
                                    return r;
                                },
                            };
                            tx.objectStore = () => store;
                            return tx;
                        },
                    };
                    req.onsuccess && req.onsuccess();
                }
            }, 0);
            return req;
        },
    };
    const ps = sync.persistentStorage('scope', fakeIdb);
    await assert.rejects(() => ps.get('u1'), /Cache busy/);
    const recovered = await ps.get('u1');
    assert.equal(recovered.revision, 'r1', 'IndexedDB cache must recover after transient open error');
});

test('EngbotReading.merge allows valid remote row to replace local entry with missing/invalid observed_at', () => {
    const reading = require('../static/reading-state.js');
    const local = {
        'position:en': { slot: 'position:en', value: { chapterId: 1, sentence: 0 }, observed_at: '', pending: true },
    };
    const remote = [
        { slot: 'position:en', value: { chapterId: 3, sentence: 12 }, observed_at: '2026-05-01T12:00:00Z' },
    ];
    const merged = reading.merge(local, remote);
    assert.equal(merged['position:en'].value.chapterId, 3);
    assert.equal(merged['position:en'].value.sentence, 12);
});

test('EngbotLocalTranslation does not read localStorage["null"] when signed out and sends discovered model to /v1/chat/completions', async () => {
    const lt = require('../static/local-translation.js');
    const ls = makeStorage({ null: JSON.stringify({ url: 'http://127.0.0.1:8766', token: '', type: 'argos' }) });
    let signedInUser = null;
    const sentBodies = [];

    const client = lt.create({
        storage: ls,
        owner: () => signedInUser,
        fetchImpl: async (url, init) => {
            if (url.endsWith('/health')) return { ok: false, status: 404 };
            if (url.endsWith('/v1/models')) return { ok: true, json: async () => ({ data: [{ id: 'translategemma:4b' }] }) };
            if (url.endsWith('/v1/chat/completions')) {
                sentBodies.push(JSON.parse(init.body));
                return { ok: true, json: async () => ({ choices: [{ message: { content: 'გამარჯობა' } }] }) };
            }
            return { ok: false, status: 404 };
        },
    });

    assert.equal(client.enabled(), false, 'Signed-out user must NOT inherit localStorage["null"]');
    signedInUser = 'user-42';
    await client.connect('http://127.0.0.1:11434', '');
    const out = await client.translate('Hello', 'en', 'ka');
    assert.equal(out, 'გამარჯობა');
    assert.equal(sentBodies.length, 1);
    assert.equal(sentBodies[0].model, 'translategemma:4b', 'OpenAI-compatible /v1/chat/completions payload must include discovered model');
});

test('EngbotEnglishLinguistics.cleanEnglishOcr preserves e.g., i.e., U.S.A., a.m., Ph.D., and domains', () => {
    const eng = require('../static/english-linguistics.js');
    const sample = 'Use tools (e.g., clocks, i.e., springs) in the U.S.A. at 9 a.m. with Dr. Hale, Ph.D. Visit example.com.Next sentence.';
    const cleaned = eng.cleanEnglishOcr(sample);
    assert.ok(cleaned.includes('e.g.,'), `e.g. shredded: ${cleaned}`);
    assert.ok(cleaned.includes('i.e.,'), `i.e. shredded: ${cleaned}`);
    assert.ok(cleaned.includes('U.S.A.'), `U.S.A. shredded: ${cleaned}`);
    assert.ok(cleaned.includes('a.m.'), `a.m. shredded: ${cleaned}`);
    assert.ok(cleaned.includes('Ph.D.'), `Ph.D. shredded: ${cleaned}`);
    assert.ok(cleaned.includes('example.com.'), `domain shredded: ${cleaned}`);
    assert.ok(cleaned.includes('Next sentence.'));
});

test('EngbotCore.assessTranslation rejects Bengali, Devanagari, Tamil, and Armenian foreign-script leaks in Georgian', () => {
    const core = require('../static/engine-core.js');
    const src = 'The elder magistrate answered genially from the riverbank.';
    assert.equal(core.assessTranslation(src, 'უხუცესმა მოსამართლემ მდინარის ნაპირიდან თბილად უპასუხა.', 'ka').ok, true);
    assert.equal(core.assessTranslation(src, 'უხუცესმა მოსამართლემ উত্তরს უპასუხა.', 'ka').ok, false);
    assert.equal(core.assessTranslation(src, 'უხუცესმა მაஜிस्ट्रेट უპასუხა.', 'ka').ok, false);
    assert.equal(core.assessTranslation(src, 'უხუცესმა მოსამართლემ եց უპასუხა.', 'ka').ok, false);
});

test('EmbeddingGemmaStudio escapes untrusted HTML in doc cards/search results and deduplicates indexFromLibrary', async () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'embeddinggemma-studio.js'), 'utf8');
    const nodesById = {};
    function makeEl(tag) {
        const el = {
            tagName: tag.toUpperCase(),
            className: '',
            style: {},
            children: [],
            listeners: {},
            _innerHTML: '',
            textContent: '',
            innerText: '',
            classList: { add() {}, remove() {} },
            appendChild(c) { this.children.push(c); return c; },
            addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
            querySelector(sel) {
                const m = sel.match(/\[data-eg2-action="([^"]+)"\]/);
                if (m) {
                    const attr = m[1];
                    const btn = makeEl('button');
                    btn.dataset = { eg2Action: attr };
                    this.children.push(btn);
                    return btn;
                }
                return null;
            },
            scrollIntoView() {},
            remove() {},
            set innerHTML(v) { this._innerHTML = String(v); },
            get innerHTML() { return this._innerHTML; },
        };
        return el;
    }
    for (const id of ['eg2DocGrid', 'eg2IndexedCount', 'eg2SearchResults', 'eg2ResultsGrid', 'eg2ResultsLatency']) {
        nodesById[id] = makeEl('div');
    }
    const ls = makeStorage();
    const xssTitle = 'Evil <img src=x onerror=alert(1)> Book';
    const xssBody = 'Line <script>alert(2)</script> text';
    const fakeBooks = [{
        id: "b1');alert(3);//",
        title: xssTitle,
        chapters: [{ id: 1, title: 'Ch <b>1</b>', text: xssBody }],
    }];
    const documentStub = {
        readyState: 'complete',
        body: makeEl('body'),
        createElement: makeEl,
        getElementById: id => nodesById[id] || null,
        addEventListener() {},
    };
    const windowStub = {
        LUMINA_RUNTIME_CONFIG: { API_URL: '' },
        LuminaStore: { getAllBooks: async () => fakeBooks, getUserId: () => "index-test-owner" },
    };
    const ctx = vm.createContext({
        window: windowStub,
        document: documentStub,
        localStorage: ls,
        location: { hostname: 'localhost', protocol: 'http:' },
        navigator: {},
        performance: { now: () => 1 },
        fetch: async () => ({ ok: false, status: 503 }),
        AbortSignal,
        setTimeout: () => 0,
        clearTimeout() {},
        console,
    });
    vm.runInContext(src, ctx);
    await windowStub.EmbeddingGemmaStudio.indexFromLibrary();
    await windowStub.EmbeddingGemmaStudio.indexFromLibrary();

    const saved = JSON.parse(ls.getItem('eg2_oudio_docs:index-test-owner') || '[]');
    const matching = saved.filter(d => d.doc_id === "book_b1');alert(3);//_ch_1");
    assert.equal(matching.length, 1, `indexFromLibrary duplicated chapter across repeated runs: got ${matching.length}`);

    const cardHtml = nodesById.eg2DocGrid.children.map(c => c.innerHTML).join('\n');
    assert.equal(cardHtml.includes('<img src=x'), false, 'Doc grid must escape HTML in book title');
    assert.equal(cardHtml.includes('<script>'), false, 'Doc grid must escape HTML in transcription preview');
    assert.equal(cardHtml.includes('onclick='), false, 'Doc grid must never interpolate doc_id into inline onclick handler');

    await windowStub.EmbeddingGemmaStudio.search('evil');
    const searchHtml = nodesById.eg2ResultsGrid.children.map(c => c.innerHTML).join('\n');
    assert.equal(searchHtml.includes('<img src=x'), false, 'Search results must escape HTML in title');
    assert.equal(searchHtml.includes('onclick='), false, 'Search results must never interpolate doc_id into inline onclick handler');
});

test('EngbotCore.assessTranslation rejects Georgian chatbot preambles, unprompted numbered lists, and inflected lowercase Latin leaks', () => {
    const core = require('../static/engine-core.js');
    const src = 'Arthur walked beneath the stone viaduct carrying folded pamphlets toward the dock.';
    assert.equal(core.assessTranslation(src, 'ართურმა ქვის ვიადუკის ქვეშ გაიარა და დაკეცილი ბროშურები ნავსადგომისკენ წაიღო.', 'ka').ok, true);
    assert.equal(core.assessTranslation('Google released a report.', 'Google-ის ანგარიში დღეს გამოქვეყნდა.', 'ka').ok, true);

    assert.equal(core.assessTranslation(src, 'მცოდნეო, ჩემო ძვირფასო! აი, როგორ ჟღერს ეს: ართურმა ქვის ხიდის ქვეშ გაიარა.', 'ka').ok, false);
    assert.equal(core.assessTranslation(src, 'შევფუთვა:\nართურმა ქვის ხიდის ქვეშ გაიარა და ბროშურები წაიღო.', 'ka').ok, false);
    assert.equal(core.assessTranslation(src, 'იმისათვის, რომ ეს ტექსტი ქართულად გადაითარგმნოს, საჭიროა კონტექსტი.', 'ka').ok, false);

    const metaList = '1. ართურმა გაიარა.\n2. მან წაიღო ბროშურები.\n3. ის მივიდა ნავსადგომთან.';
    assert.equal(core.assessTranslation(src, metaList, 'ka').ok, false);
    const srcList = '1. First rule of the watchmaker.\n2. Second rule of the watchmaker.\n3. Third rule of the watchmaker.';
    const kaList = '1. მესაათის პირველი წესი.\n2. მესაათის მეორე წესი.\n3. მესაათის მესამე წესი.';
    assert.equal(core.assessTranslation(srcList, kaList, 'ka').ok, true);

    assert.equal(core.assessTranslation(src, 'ართურმა ქვის viaduct-ის ქვეშ გაიარა და ბროშურები წაიღო.', 'ka').ok, false);
    assert.equal(core.assessTranslation(src, 'ართურმა pamphlets-ის შეკვრა წაიღო ნავსადგომისკენ.', 'ka').ok, false);
    assert.equal(core.assessTranslation(src, 'ართური ძველ bastionში შევიდა და sternში დაიმალა.', 'ka').ok, false);
    assert.equal(core.assessTranslation(src, 'ართური ძველ dock-ის ნაპირთან გაჩერდა და წყალს დააკვირდა.', 'ka').ok, false);
});

test('Server Stats and Admin API callers send Supabase v2 Bearer tokens and retry once on 403 refresh', async () => {
    const appSrc = fs.readFileSync(path.join(__dirname, '../static/app.js'), 'utf8').replace(/\r\n/g, '\n');
    const storeSrc = fs.readFileSync(path.join(__dirname, '../static/supabase-store.js'), 'utf8').replace(/\r\n/g, '\n');

    // 1. LuminaStore exposes getAccessToken() using Supabase JS v2 getSession/refreshSession
    assert.match(storeSrc, /async function getAccessToken\(/);
    assert.match(storeSrc, /getAccessToken:\s*getAccessToken/);

    // 2. fetchServerAiStatus uses configured API_URL instead of relative '/api/settings/ai-status'
    const aiStatusStart = appSrc.indexOf('async function fetchServerAiStatus()');
    const aiStatusEnd = appSrc.indexOf('function renderAiKeyStatusPanel()', aiStatusStart);
    const aiStatusBlock = appSrc.slice(aiStatusStart, aiStatusEnd);
    assert.ok(aiStatusBlock.includes('${apiBase}/api/settings/ai-status'), 'fetchServerAiStatus must use configured API_URL');

    // 3. loadServerStats attaches Supabase v2 Bearer JWT and retries once after refreshing on HTTP 403
    const helperStart = appSrc.indexOf('async function getSupabaseAccessToken(');
    const helperEnd = appSrc.indexOf('let serverAiStatus = null;', helperStart);
    const loadStart = appSrc.indexOf('async function loadServerStats(');
    const loadEnd = appSrc.indexOf('function renderServerStats(', loadStart);
    const resetStart = appSrc.indexOf('async function resetKonaCircuitBreaker(');
    const resetEnd = appSrc.indexOf('function updateEngineSelectorUI(', resetStart);

    const fetched = [];
    let rendered = null;
    const errBanner = { classList: { hidden: true, remove() { this.hidden = false; }, add() { this.hidden = true; } } };
    const errText = { textContent: '' };

    const ctx = vm.createContext({
        currentUser: { email: 'ananiadevsurashvili@gmail.com' },
        serverStatsFetching: false,
        getOciBackendApiBase: () => 'https://92.5.71.162.sslip.io',
        renderServerStats: (d) => { rendered = d; },
        showToast: () => {},
        document: {
            getElementById: (id) => (id === 'ssErrorBanner' ? errBanner : id === 'ssErrorBannerText' ? errText : null),
        },
        window: {
            LUMINA_RUNTIME_CONFIG: { API_URL: 'https://92.5.71.162.sslip.io' },
            LuminaStore: {
                getClient: () => ({
                    auth: {
                        getSession: async () => ({ data: { session: { access_token: 'es256-stale-token' } } }),
                        refreshSession: async () => ({ data: { session: { access_token: 'es256-fresh-token' } } }),
                    },
                }),
            },
        },
        fetch: async (url, init) => {
            fetched.push({ url, headers: { ...(init?.headers || {}) }, method: init?.method || 'GET' });
            if (url.includes('/api/admin/server-stats') && init?.headers?.Authorization === 'Bearer es256-stale-token') {
                return { ok: false, status: 403 };
            }
            if (url.includes('/api/admin/server-stats') && init?.headers?.Authorization === 'Bearer es256-fresh-token') {
                return { ok: true, status: 200, json: async () => ({ status: 'online' }) };
            }
            if (url.includes('/api/admin/kona-reset')) {
                return { ok: init?.headers?.Authorization === 'Bearer es256-stale-token', status: init?.headers?.Authorization === 'Bearer es256-stale-token' ? 200 : 403 };
            }
            return { ok: false, status: 500 };
        },
        console,
        Date,
    });

    vm.runInContext(appSrc.slice(helperStart, helperEnd), ctx);
    vm.runInContext(appSrc.slice(loadStart, loadEnd), ctx);
    vm.runInContext(appSrc.slice(resetStart, resetEnd), ctx);

    await ctx.loadServerStats(true);
    assert.equal(fetched.length, 2, 'loadServerStats must send Bearer token and retry once with refreshed token on 403');
    assert.equal(fetched[0].headers.Authorization, 'Bearer es256-stale-token');
    assert.equal(fetched[1].headers.Authorization, 'Bearer es256-fresh-token');
    assert.deepEqual(rendered, { status: 'online' });

    await ctx.resetKonaCircuitBreaker();
    assert.equal(fetched[2].url, 'https://92.5.71.162.sslip.io/api/admin/kona-reset');
    assert.equal(fetched[2].headers.Authorization, 'Bearer es256-stale-token');

    // 4. EngbotTraining.createKey forwards Authorization Bearer header on /api/public/train/key/generate fallback
    const training = require('../static/training-client.js');
    const seenHeaders = [];
    const rec = await training.createKey({
        apiUrl: 'https://92.5.71.162.sslip.io',
        getAccessToken: async () => 'es256-admin-jwt',
        fetchImpl: async (url, init) => {
            seenHeaders.push({ url, auth: init?.headers?.Authorization });
            if (url.endsWith('/api/admin/training')) return { ok: false, status: 404 };
            return { ok: true, status: 200, json: async () => ({ key: 'engbot_tk_ka_verified_1234567890' }) };
        },
    });
    assert.equal(rec.key, 'engbot_tk_ka_verified_1234567890');
    assert.equal(seenHeaders[1].url, 'https://92.5.71.162.sslip.io/api/public/train/key/generate');
    assert.equal(seenHeaders[1].auth, 'Bearer es256-admin-jwt');
});
