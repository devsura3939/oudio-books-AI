'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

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

function makeClassList(initial = []) {
    const set = new Set(initial);
    return {
        add: (...cls) => cls.forEach(c => set.add(c)),
        remove: (...cls) => cls.forEach(c => set.delete(c)),
        toggle: (c, force) => {
            if (force === true) { set.add(c); return true; }
            if (force === false) { set.delete(c); return false; }
            if (set.has(c)) { set.delete(c); return false; }
            set.add(c);
            return true;
        },
        contains: (c) => set.has(c),
        toArray: () => [...set],
    };
}

function makeStorage(initial = {}) {
    const map = new Map(Object.entries(initial));
    return {
        _map: map,
        get length() { return map.size; },
        key(i) { return Array.from(map.keys())[i] ?? null; },
        getItem(k) { return map.has(k) ? map.get(k) : null; },
        setItem(k, v) { map.set(k, String(v)); },
        removeItem(k) { map.delete(k); },
        clear() { map.clear(); },
    };
}

function buildSyncSandbox({ cloudBooks = [], cloudError = null, storeSyncError = null, localBooksInitial = [], usingCloud = true, userId = 'user-pc-1' } = {}) {
    const localStorage = makeStorage();
    const sessionStorage = makeStorage();
    const localBooksMap = new Map(localBooksInitial.map(b => [String(b.id), structuredClone(b)]));
    const cloudSaveCalls = [];
    const cloudDeleteCalls = [];
    const forgottenSettings = [];
    const forgottenReading = [];
    const toasts = [];
    let stopSpeechCalls = 0;
    let closeReaderCalls = [];
    let closeToCDrawerCalls = 0;
    let closeRecapCalls = 0;
    let clearBuffersCalls = 0;
    let releaseWakeLockCalls = 0;
    let cacheInvalidations = 0;
    let renderShelfCalls = 0;
    let renderScanCalls = 0;
    let selectBookCalls = [];

    const bannerEl = {
        id: 'librarySyncBanner',
        hidden: true,
        dataset: {},
        classList: makeClassList(['hidden']),
    };
    const bannerIconEl = { textContent: '' };
    const bannerTextEl = { textContent: '' };
    const pillEl = {
        id: 'librarySyncPill',
        dataset: {},
        classList: makeClassList([]),
    };
    const pillIconEl = { textContent: '', classList: makeClassList([]) };
    const pillTextEl = { textContent: '' };
    const dockEl = {
        classList: makeClassList(['translate-y-0', 'opacity-100']),
    };
    const resumePillEl = { classList: makeClassList([]) };
    const dockFallbackEl = { classList: makeClassList(['hidden']) };
    const elements = {
        librarySyncBanner: bannerEl,
        librarySyncBannerIcon: bannerIconEl,
        librarySyncBannerText: bannerTextEl,
        librarySyncPill: pillEl,
        librarySyncPillIcon: pillIconEl,
        librarySyncPillText: pillTextEl,
        dockResumePill: resumePillEl,
        dockCoverFallback: dockFallbackEl,
        kindleReaderModal: { classList: makeClassList(['hidden']) },
    };

    const DOM = {
        playerDock: dockEl,
        dockTitle: { textContent: 'Old Book Ch 1' },
        dockSubtitle: { textContent: 'Old Book' },
        dockCover: { src: 'old.jpg', onerror: null, classList: makeClassList([]) },
        chaptersContainer: { classList: makeClassList([]) },
        chaptersList: { innerHTML: '<div>ch</div>' },
        booksGrid: { innerHTML: '<div>book</div>' },
        heroTitle: { textContent: 'Old Book' },
        heroAuthor: { textContent: 'Author', style: { display: 'inline' } },
        heroMetaStats: { textContent: '10 chapters' },
        heroGeorgianBadge: { classList: makeClassList([]) },
        heroLiveSubtitle: { textContent: 'Playing...' },
        heroProgressText: { textContent: '40% Completed' },
        heroProgressBarInner: { style: { width: '40%' } },
        heroProgressCircle: { style: { strokeDashoffset: 100 } },
        heroCover: { src: 'old.jpg', onerror: null },
        readerView: { classList: makeClassList(['active']) },
    };

    const fakeDb = {
        transaction() {
            return {
                objectStore() {
                    return {
                        put(b) { localBooksMap.set(String(b.id), structuredClone(b)); },
                        delete(id) { localBooksMap.delete(String(id)); },
                        getAll() {
                            const req = { result: Array.from(localBooksMap.values()).map(b => structuredClone(b)) };
                            setTimeout(() => req.onsuccess && req.onsuccess(), 0);
                            return req;
                        },
                    };
                },
                set oncomplete(fn) { setTimeout(() => fn && fn(), 0); },
                set onerror(_) {},
            };
        },
    };

    let currentCloudBooks = structuredClone(cloudBooks);
    let currentCloudError = cloudError;
    let currentStoreSyncError = storeSyncError;
    let deleteShouldFail = false;

    const LuminaStore = {
        getUserId: () => userId,
        invalidateLibraryCache: () => { cacheInvalidations++; },
        invalidate: () => { cacheInvalidations++; },
        getLastSyncError: () => currentStoreSyncError,
        getAllBooks: async () => {
            if (currentCloudError) throw currentCloudError;
            return structuredClone(currentCloudBooks);
        },
        saveBook: async (b) => {
            cloudSaveCalls.push(structuredClone(b));
            return true;
        },
        deleteBook: async (id) => {
            cloudDeleteCalls.push(id);
            if (deleteShouldFail) throw new Error('Network offline');
            currentCloudBooks = currentCloudBooks.filter(b => String(b.id) !== String(id));
            return true;
        },
        subscribeLibraryChanges: () => {},
        unsubscribeLibraryChanges: () => {},
    };

    const realtimeSlice = extractSlice(appJs, 'let realtimeRefreshTimer = null;', '// ════════════════ Low-End Device');
    const storeSlice = extractSlice(appJs, 'function getCurrentUserId() {', '// Helper: Calculate full book stats');
    const deleteBookSlice = extractSlice(appJs, 'async function deleteBook(e, bookId) {', '\nfunction renderChaptersList()');

    const ctx = {
        window: {
            LuminaStore,
            EngbotUI: {
                createLibraryCache: (getOwner, load) => ({
                    invalidate() {},
                    read: () => load(),
                }),
            },
            EngbotReadingUI: {
                store: { forget: (id) => forgottenReading.push(String(id)) },
                capture: () => {},
                syncBook: async () => {},
            },
        },
        document: {
            visibilityState: 'visible',
            body: { style: {} },
            getElementById: (id) => elements[id] || null,
            querySelector: () => null,
            querySelectorAll: () => [],
        },
        navigator: { mediaSession: { playbackState: 'playing', metadata: { title: 'Old' } } },
        localStorage,
        sessionStorage,
        DOM,
        db: fakeDb,
        usingCloud,
        currentUser: { id: userId, email: 'user@example.com' },
        currentBook: null,
        readerBook: null,
        readerActive: false,
        readerChapterId: null,
        currentPlayingChapterId: null,
        isPlaying: false,
        isPaused: false,
        sentenceQueue: [],
        currentSentenceIndex: 0,
        secondsElapsed: 0,
        isTranslatingWholeBook: false,
        _lastShelfRenderSig: 'sig-1',
        _scanShelfLastSig: 'scan-1',
        audioElement: { paused: false, src: 'blob:1', pause() { this.paused = true; } },
        LUMINA_ACTIVE_SESSION_KEY: 'lumina_active_session',
        LUMINA_LAST_BOOK_KEY: 'lumina_last_active_book_id',
        LEGACY_DEMO_BOOKS: [],
        DISCOVER_CLASSICS: [],
        confirm: () => true,
        stopSpeech: () => { stopSpeechCalls++; ctx.isPlaying = false; ctx.isPaused = false; },
        closeReader: (opts) => { closeReaderCalls.push(opts || {}); ctx.readerActive = false; DOM.readerView.classList.remove('active'); },
        closeToCDrawer: () => { closeToCDrawerCalls++; },
        closeCatchMeUpRecap: () => { closeRecapCalls++; },
        clearNarrationBuffers: () => { clearBuffersCalls++; },
        releaseScreenWakeLock: () => { releaseWakeLockCalls++; },
        forgetBookSettings: (id) => { forgottenSettings.push(String(id)); },
        renderDigitalShelf: async () => { renderShelfCalls++; },
        renderDiscoverClassics: () => {},
        renderScanShelf: async () => { renderScanCalls++; },
        selectBook: async (id, autoPlay) => { selectBookCalls.push({ id, autoPlay }); ctx.currentBook = Array.from(localBooksMap.values()).find(b => String(b.id) === String(id)) || currentCloudBooks.find(b => String(b.id) === String(id)) || null; },
        showToast: (msg, type) => { toasts.push({ msg, type }); },
        updateCabinetUI: () => {},
        deleteBookFromAllLocalDBs: async (id) => { localBooksMap.delete(String(id)); },
        console: { info() {}, warn() {}, error() {}, debug() {} },
        setTimeout: (fn, ms) => { const t = setTimeout(fn, ms); if (t?.unref) t.unref(); return t; },
        clearTimeout,
        setInterval: (fn, ms) => { const t = setInterval(fn, ms); if (t?.unref) t.unref(); return t; },
        clearInterval,
        Promise,
        Map,
        Set,
        Array,
        Object,
        Date,
        JSON,
        Math,
        Number,
        String,
        Boolean,
        Error,
        encodeURIComponent,
        structuredClone,
    };

    vm.createContext(ctx);
    vm.runInContext(realtimeSlice + '\n' + storeSlice + '\n' + deleteBookSlice, ctx);

    return {
        ctx,
        DOM,
        elements,
        localStorage,
        localBooksMap,
        cloudSaveCalls,
        cloudDeleteCalls,
        forgottenSettings,
        forgottenReading,
        toasts,
        setCloudBooks: (books) => { currentCloudBooks = structuredClone(books); },
        setCloudError: (err) => { currentCloudError = err; },
        setStoreSyncError: (err) => { currentStoreSyncError = err; },
        setDeleteShouldFail: (v) => { deleteShouldFail = v; },
        stats: () => ({
            stopSpeechCalls,
            closeReaderCalls,
            closeToCDrawerCalls,
            closeRecapCalls,
            clearBuffersCalls,
            releaseWakeLockCalls,
            cacheInvalidations,
            renderShelfCalls,
            renderScanCalls,
            selectBookCalls,
        }),
    };
}

test('1. Cloud authoritative deletion reconciliation purges PC-deleted books from Laptop/Phone IndexedDB and NEVER resurrects them', async () => {
    // Laptop has 5 stale local books including "Nexus" (deleted on PC) & "Hilda Rosner" (stale),
    // while Supabase cloud authoritatively has "Origin" (118 chapters) + "Book Keep" ONLY.
    const sb = buildSyncSandbox({
        localBooksInitial: [
            { id: 'book_nexus', user_id: 'user-pc-1', title: 'Nexus', chapters: [{ id: 1, title: 'Ch 1', text: 'old' }] },
            { id: 'book_hilda', user_id: 'user-pc-1', title: 'Translated by Hilda Rosner', chapters: [{ id: 1, title: 'Ch 1', text: 'old' }] },
            { id: 'book_keep', user_id: 'user-pc-1', title: 'Book Keep', chapters: [{ id: 1, title: 'Ch 1', text: 'local old' }], updatedAt: '2026-12-21T01:00:00Z' },
        ],
        cloudBooks: [
            { id: 'book_origin', row_id: 'uuid-origin', user_id: 'user-pc-1', title: 'Origin', chapters: Array.from({ length: 118 }, (_, i) => ({ id: i + 1, title: `Ch ${i + 1}`, text: 'Dan Brown' })), updated_at: '2026-12-21T00:15:00Z' },
            { id: 'book_keep', row_id: 'uuid-keep', user_id: 'user-pc-1', title: 'Book Keep', chapters: [{ id: 1, title: 'Ch 1', text: 'cloud fresh' }], updated_at: '2026-12-21T00:10:00Z' },
        ],
    });

    // Put deleted "book_nexus" as currently playing to verify remote deletion cleans active state too
    sb.ctx.currentBook = { id: 'book_nexus', title: 'Nexus' };
    sb.ctx.isPlaying = true;

    const books = await sb.ctx.readAllStudioBooks();
    assert.deepEqual(Array.from(books, b => b.id).sort(), ['book_keep', 'book_origin'], 'Laptop must converge to authoritative cloud books (Origin + Book Keep)');
    assert.equal(books.find(b => b.id === 'book_keep').chapters[0].text, 'cloud fresh', 'Authoritative cloud chapters must win over stale local copy');
    assert.equal(sb.localBooksMap.has('book_nexus'), false, 'Deleted book_nexus must be purged from local IndexedDB');
    assert.equal(sb.localBooksMap.has('book_hilda'), false, 'Deleted book_hilda must be purged from local IndexedDB');
    assert.equal(sb.localBooksMap.has('book_origin'), true, 'New cloud book Origin must be cached locally');
    assert.equal(sb.cloudSaveCalls.length, 0, 'Sync MUST NOT re-upload/resurrect stale local books into Supabase');
    assert.equal(sb.ctx.currentBook, null, 'Active book deleted on another device must be cleared');
    assert.equal(sb.stats().stopSpeechCalls, 1, 'Playback must stop when active book is deleted remotely');
    assert.ok(sb.forgottenSettings.includes('book_nexus'));
    assert.ok(sb.forgottenReading.includes('book_nexus'));

    // Running recoverAllLocalBooks while usingCloud=true must NEVER resurrect local books into Supabase!
    await sb.ctx.recoverAllLocalBooks();
    assert.equal(sb.cloudSaveCalls.length, 0, 'recoverAllLocalBooks must NEVER blindly push local books to Supabase when usingCloud is true');

    // Re-uploading a brand new book with a previously-deleted title on PC must NOT be nuked by a title-only tombstone on Laptop!
    sb.ctx.markBookAsDeleted('book_old_origin', 'Origin', 'book_old_origin');
    const afterTitleCollision = await sb.ctx.readAllStudioBooks();
    assert.ok(afterTitleCollision.some(b => b.id === 'book_origin'), 'Fresh cloud book with new ID must NOT be hidden/deleted by an old title-only tombstone');
    assert.equal(sb.cloudDeleteCalls.length, 0, 'Must NOT call LuminaStore.deleteBook on a brand new cloud book ID sharing an old deleted title');
});

test('2. Cloud sync failure (HTTP 502 / degraded store) preserves local books AND surfaces retryable sync warning banner', async () => {
    const sb = buildSyncSandbox({
        localBooksInitial: [
            { id: 'book_local_1', user_id: 'user-pc-1', title: 'Local Cached Book', chapters: [{ id: 1, title: 'Ch 1', text: 'cached' }] },
        ],
        cloudError: Object.assign(new Error('Bad Gateway'), { status: 502 }),
    });

    const books = await sb.ctx.readAllStudioBooks();
    assert.equal(books.length, 1, 'Cloud 502 failure must NOT wipe local cached books');
    assert.equal(books[0].id, 'book_local_1');
    assert.equal(sb.localBooksMap.has('book_local_1'), true, 'Local IndexedDB must stay completely intact on cloud 502');
    assert.equal(sb.elements.librarySyncBanner.hidden, false, 'Sync error banner must become visible');
    assert.equal(sb.elements.librarySyncBanner.classList.contains('hidden'), false);
    assert.match(sb.elements.librarySyncBannerText.textContent, /HTTP 502|unavailable|cached/i);
    assert.equal(sb.elements.librarySyncPillText.textContent, 'Sync paused');

    // Recover cloud and click retryLibrarySync -> banner hides and new cloud books appear
    sb.setCloudError(null);
    sb.setCloudBooks([
        { id: 'book_origin', user_id: 'user-pc-1', title: 'Origin', chapters: [{ id: 1, title: 'Ch 1', text: 'recovered' }] },
    ]);
    const ok = await sb.ctx.retryLibrarySync();
    assert.equal(ok, true);
    assert.ok(sb.stats().cacheInvalidations >= 1, 'Manual retry must invalidate LuminaStore cache');
    const refreshed = await sb.ctx.readAllStudioBooks();
    assert.deepEqual(Array.from(refreshed, b => b.id), ['book_origin']);
    assert.equal(sb.elements.librarySyncBanner.hidden, true, 'Sync banner must hide once cloud sync succeeds');
    assert.equal(sb.elements.librarySyncPillText.textContent, 'Synced');
});

test('3. Explicitly pending offline local upload is preserved across cloud reconciliation and auto-flushed on retry', async () => {
    const sb = buildSyncSandbox({
        localBooksInitial: [],
        cloudBooks: [{ id: 'book_existing', user_id: 'user-pc-1', title: 'Existing', chapters: [] }],
    });

    // Simulate upload while cloud saveBook fails
    sb.ctx.window.LuminaStore.saveBook = async () => { throw new Error('502 Bad Gateway'); };
    const newBook = { id: 'book_offline_origin', user_id: 'user-pc-1', title: 'Origin', chapters: [{ id: 1, title: 'Ch 1', text: 'text' }] };
    await assert.rejects(() => sb.ctx.saveBookToDB(newBook), /Cloud sync failed; local copy retained/);
    assert.equal(newBook._pendingCloudSync, true);
    assert.equal(sb.elements.librarySyncBanner.hidden, false, 'Failed upload must surface retryable sync warning');

    // Cloud read succeeds (doesn't have Origin yet) -> MUST NOT delete our pending local upload!
    const duringPending = await sb.ctx.readAllStudioBooks();
    assert.deepEqual(Array.from(duringPending, b => b.id).sort(), ['book_existing', 'book_offline_origin']);
    assert.equal(sb.localBooksMap.has('book_offline_origin'), true, 'Pending upload must NOT be purged by cloud reconciliation');

    // Network recovers -> flushPendingCloudOperations uploads it & clears pending flag
    const uploaded = [];
    sb.ctx.window.LuminaStore.saveBook = async (b) => { uploaded.push(b); return true; };
    const flushRes = await sb.ctx.flushPendingCloudOperations();
    assert.equal(flushRes.uploadsSynced, 1);
    assert.equal(uploaded[0].id, 'book_offline_origin');
    assert.equal(uploaded[0]._pendingCloudSync, undefined, 'Internal _pendingCloudSync flag must be stripped from cloud payload');
    assert.equal(sb.ctx.getPendingCloudUploadIds().size, 0);
});

test('4. Visibility / focus / online throttled re-sync obeys 15s cooldown and forces refresh on online/error', () => {
    const sb = buildSyncSandbox();
    // First visibility trigger succeeds
    assert.equal(sb.ctx.triggerLibraryResync({ reason: 'visibility' }), true);
    // Immediate focus event 1ms later is throttled by 15s cooldown (prevents double-fetch!)
    assert.equal(sb.ctx.triggerLibraryResync({ reason: 'focus' }), false);
    // Online event with force:true bypasses cooldown and invalidates LuminaStore cache
    const beforeInv = sb.stats().cacheInvalidations;
    assert.equal(sb.ctx.triggerLibraryResync({ reason: 'online', force: true }), true);
    assert.equal(sb.stats().cacheInvalidations, beforeInv + 1);

    // Static check: app.js binds visibilitychange, focus, and online to triggerLibraryResync
    assert.match(appJs, /addEventListener\('visibilitychange'[\s\S]*?triggerLibraryResync\(\{\s*reason:\s*'visibility'/);
    assert.match(appJs, /addEventListener\('focus'[\s\S]*?triggerLibraryResync\(\{\s*reason:\s*'focus'/);
    assert.match(appJs, /addEventListener\('online'[\s\S]*?triggerLibraryResync\(\{\s*reason:\s*'online',\s*force:\s*true/);
});

test('5. Deleting the currently playing/open book cleanly stops audio, closes reader without re-saving, hides dock properly, and resets hero', async () => {
    const activeBook = { id: 'book_playing', row_id: 'uuid-p', user_id: 'user-pc-1', title: 'Active Book', chapters: [{ id: 1, title: 'Ch 1', text: 'hello' }] };
    const sb = buildSyncSandbox({
        localBooksInitial: [activeBook],
        cloudBooks: [activeBook],
    });

    sb.ctx.currentBook = activeBook;
    sb.ctx.readerBook = activeBook;
    sb.ctx.readerActive = true;
    sb.ctx.isPlaying = true;
    sb.ctx.currentPlayingChapterId = 1;
    sb.ctx.sentenceQueue = ['hello'];
    sb.localStorage.setItem('lumina_book_progress_book_playing', JSON.stringify({ chapterId: 1, sentenceIndex: 3 }));
    sb.localStorage.setItem('lumina_active_session', JSON.stringify({ bookId: 'book_playing', chapterId: 1 }));
    sb.localStorage.setItem('lumina_last_active_book_id', 'book_playing');

    await sb.ctx.deleteBook({ stopPropagation() {} }, 'book_playing');

    assert.equal(sb.ctx.currentBook, null);
    assert.equal(sb.ctx.readerBook, null);
    assert.equal(sb.ctx.isPlaying, false);
    assert.deepEqual(Array.from(sb.ctx.sentenceQueue), []);
    assert.equal(sb.stats().stopSpeechCalls, 1);
    assert.equal(sb.stats().clearBuffersCalls, 1);
    assert.equal(sb.stats().releaseWakeLockCalls, 1);
    assert.equal(sb.stats().closeReaderCalls.length, 1);
    assert.equal(sb.stats().closeReaderCalls[0].skipSave, true, 'closeReader must skip saving deleted book position/session');
    // Critical Tailwind dock bug fix: MUST remove translate-y-0 and opacity-100!
    assert.equal(sb.DOM.playerDock.classList.contains('translate-y-0'), false, 'playerDock must remove translate-y-0');
    assert.equal(sb.DOM.playerDock.classList.contains('opacity-100'), false, 'playerDock must remove opacity-100');
    assert.equal(sb.DOM.playerDock.classList.contains('opacity-0'), true);
    assert.equal(sb.elements.dockResumePill.classList.contains('hidden'), true);
    assert.equal(sb.DOM.heroTitle.textContent, 'Choose your next read', 'Hero must reset cleanly when last book is deleted');
    assert.equal(sb.localStorage.getItem('lumina_book_progress_book_playing'), null);
    assert.equal(sb.localStorage.getItem('lumina_active_session'), null);
    assert.equal(sb.localStorage.getItem('lumina_last_active_book_id'), null);
    assert.deepEqual(sb.cloudDeleteCalls, ['book_playing']);
});

test('6. Account sign-out / switch purges in-memory reader/audio/sync state and unsubscribes reading-state realtime channel', async () => {
    // A. reading-state.js reset() clears pending timers and removes realtime channel
    const readingState = require('../static/reading-state.js');
    const storage = makeStorage();
    const removedChannels = [];
    const fakeChannel = {
        on() { return this; },
        subscribe() { return this; },
    };
    const fakeSb = {
        channel: () => fakeChannel,
        removeChannel: (ch) => removedChannels.push(ch),
        from: () => ({ select: () => ({ eq: () => ({ eq: () => ({ maybeSingle: () => ({ abortSignal: async () => ({ data: null }) }) }) }) }) }),
    };
    let activeOwner = 'user-A';
    const store = readingState.create({ storage, user: () => activeOwner, client: () => fakeSb });
    store.save({ id: 'b1', user_id: 'user-A' }, 'position:en', { chapterId: 1, sentence: 4 });
    store.reset();
    assert.equal(removedChannels.length, 1, 'store.reset() must remove active Supabase realtime channel on sign-out');

    // B. reading-ui.js resetForAccountChange() closes dialog, clears anchor, and calls store.reset()
    let storeResetCalled = 0;
    const readingUiCtx = vm.createContext({
        EngbotReading: { ...readingState, create: () => ({ reset: () => { storeResetCalled++; }, entries: () => ({}), load: async () => ({}), save: () => {}, flush: () => {}, forget: () => {} }) },
        localStorage: storage,
        getCurrentUserId: () => activeOwner,
        window: { addEventListener: () => {} },
        document: { getElementById: () => null, addEventListener: () => {} },
        DOM: {},
        setTimeout,
        clearTimeout,
    });
    vm.runInContext(readingUiJs, readingUiCtx);
    readingUiCtx.window.EngbotReadingUI.resetForAccountChange();
    assert.equal(storeResetCalled, 1, 'EngbotReadingUI.resetForAccountChange() must reset underlying reading-state store');

    // C. app.js logout() removes translate-y-0/opacity-100 on playerDock, nulls readerBook, resets reading UI & hero
    const logoutSlice = extractSlice(appJs, 'async function logout() {', 'window.setAuthError = setAuthError;');
    assert.match(logoutSlice, /DOM\.playerDock\.classList\.remove\('translate-y-0',\s*'opacity-100'\)/);
    assert.match(logoutSlice, /readerBook = null/);
    assert.match(logoutSlice, /closeReader\(\{\s*skipSave:\s*true\s*\}\)/);
    assert.match(logoutSlice, /EngbotReadingUI\?\.resetForAccountChange\?\.\(\)/);
    assert.match(logoutSlice, /resetHeroToEmptyState/);
});

test('7. Modal stacking z-index, topmost Escape dismissal, and sw.js r49 Supabase/API bypass + HTML-only shell caching', () => {
    // A. Modal stack assigns monotonically increasing z-index & getTopActiveModal returns most-recently-opened modal
    const modalSlice = extractSlice(appJs, 'const _modalStack = [];', 'function saveGeminiSettings()');
    const modals = {
        modalA: { id: 'modalA', style: {}, attrs: {}, classList: makeClassList([]), setAttribute(k, v) { this.attrs[k] = v; }, querySelector: () => ({ style: {}, focus() {} }) },
        modalB: { id: 'modalB', style: {}, attrs: {}, classList: makeClassList([]), setAttribute(k, v) { this.attrs[k] = v; }, querySelector: () => ({ style: {}, focus() {} }) },
    };
    const bodyClassList = makeClassList([]);
    const mCtx = vm.createContext({
        window: {},
        document: {
            activeElement: null,
            body: { classList: bodyClassList },
            getElementById: (id) => modals[id] || null,
            querySelector: (sel) => sel === '.modal-overlay.active' ? Object.values(modals).find(m => m.classList.contains('active')) || null : null,
            querySelectorAll: (sel) => sel === '.modal-overlay.active' ? Object.values(modals).filter(m => m.classList.contains('active')) : [],
        },
        currentUser: null,
        verifiedAuthUserId: null,
    });
    vm.runInContext(modalSlice, mCtx);

    // Open modalB first, then modalA (earlier in DOM!) -> modalA MUST stack ABOVE modalB and be returned by getTopActiveModal()
    mCtx.openModal('modalB');
    mCtx.openModal('modalA');
    assert.ok(Number(modals.modalA.style.zIndex) > Number(modals.modalB.style.zIndex), 'Most recently opened modal must have higher z-index');
    assert.equal(mCtx.getTopActiveModal().id, 'modalA', 'getTopActiveModal must return topmost opened modal regardless of DOM order');
    assert.equal(bodyClassList.contains('modal-open'), true);

    mCtx.closeModal('modalA');
    assert.equal(mCtx.getTopActiveModal().id, 'modalB');
    assert.equal(bodyClassList.contains('modal-open'), true, 'Body scroll lock must remain while modalB is still open');
    assert.equal(modals.modalA.style.zIndex, '', 'Closed modal must clear inline zIndex');

    mCtx.closeModal('modalB');
    assert.equal(mCtx.getTopActiveModal(), null);
    assert.equal(bodyClassList.contains('modal-open'), false, 'Body scroll lock must release when last modal closes');

    // B. Escape closes readerOverflowMenu & tocDrawer before reader
    const kbSlice = extractSlice(appJs, 'function setupKeyboardAndTouchControls()', '// If an overlay modal');
    assert.match(kbSlice, /readerOverflowMenu/);
    assert.match(kbSlice, /tocDrawer/);
    assert.match(kbSlice, /getTopActiveModal/);
    assert.match(kbSlice, /closeCatchMeUpRecap/);

    // C. sw.js r49+ never intercepts Supabase /rest/v1/, /auth/v1/, /storage/v1/, /realtime/v1/, /api/ and only caches text/html shell
    assert.match(swJs, /const CACHE_VERSION = 'engbot-v1\.59\.0-r(?:49|[5-9]\d)';/);
    const fetchListeners = [];
    const swCtx = vm.createContext({
        self: {
            registration: { scope: 'https://92.5.71.162.sslip.io/' },
            location: { origin: 'https://92.5.71.162.sslip.io' },
            addEventListener: (type, fn) => { if (type === 'fetch') fetchListeners.push(fn); },
            skipWaiting: async () => {},
            clients: { claim: async () => {} },
        },
        URL,
        Request: class FakeReq { constructor(u) { this.url = u; } },
        Response: class FakeRes { static error() { return { ok: false }; } },
        caches: { open: async () => null, keys: async () => [], delete: async () => true },
    });
    vm.runInContext(swJs, swCtx);
    assert.equal(fetchListeners.length, 1);

    for (const bypassUrl of [
        'https://92.5.71.162.sslip.io/rest/v1/chapters?select=*&id=in.(a,b)',
        'https://92.5.71.162.sslip.io/auth/v1/user',
        'https://92.5.71.162.sslip.io/storage/v1/object/book-pdfs/u/1.pdf',
        'https://92.5.71.162.sslip.io/api/tts',
    ]) {
        let responded = false;
        fetchListeners[0]({
            request: { method: 'GET', mode: 'cors', url: bypassUrl, headers: { has: () => false } },
            respondWith: () => { responded = true; },
        });
        assert.equal(responded, false, `sw.js must NEVER intercept ${bypassUrl}`);
    }

    // D. index.html bumps all modified assets to release=49 and exposes sync banner + sync pill
    for (const asset of [
        'static/styles.css',
        'static/studio-ui.css',
        'static/library-sync.js',
        'static/supabase-store.js',
        'static/studio-ui.js',
        'static/app.js',
        'static/reading-state.js',
        'static/reading-ui.js',
        'static/pwa-install.js',
    ]) {
        const escaped = asset.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        assert.match(indexHtml, new RegExp(`${escaped}\\?v=1\\.59\\.0&release=(?:49|[5-9]\\d)`), `${asset} must be bumped to release>=49`);
    }
    assert.ok(indexHtml.includes('id="librarySyncBanner"'));
    assert.ok(indexHtml.includes('id="btnRetryLibrarySync"'));
    assert.ok(indexHtml.includes('id="librarySyncPill"'));
});
