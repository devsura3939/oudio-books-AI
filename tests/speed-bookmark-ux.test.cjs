const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('Playback speed controls: persistence, clamping, DOM sync, and audio rate persistence', () => {
    const source = fs.readFileSync(require.resolve('../static/app.js'), 'utf8');

    // Setup mock DOM & localStorage
    const storage = new Map();
    const localStorageMock = {
        getItem: (k) => (storage.has(k) ? storage.get(k) : null),
        setItem: (k, v) => storage.set(k, String(v)),
        removeItem: (k) => storage.delete(k),
        clear: () => storage.clear()
    };

    const elements = {
        btnDockSpeed: { textContent: '' },
        btnDockSpeedMobile: { textContent: '' },
        modalSpeedSlider: { value: 1.0 },
        modalSpeedVal: { textContent: '' },
        playerSpeedBadgeDesktop: { textContent: '' },
        btnPlayerSpeedMobile: { textContent: '' }
    };

    const docMock = {
        getElementById: (id) => elements[id] || null,
        querySelector: () => null,
        querySelectorAll: () => [],
        createElement: () => ({ setAttribute() {}, appendChild() {}, style: {} }),
        addEventListener: () => {}
    };

    const windowMock = {
        addEventListener: () => {},
        location: { href: 'http://localhost/' }
    };

    const ctx = {
        window: windowMock,
        document: docMock,
        localStorage: localStorageMock,
        sessionStorage: localStorageMock,
        DOM: elements,
        Math,
        parseFloat,
        isNaN,
        currentElevenAudio: null,
        isPlaying: false,
        isPaused: false
    };

    // Pre-seed localStorage with 1.35x speed
    localStorageMock.setItem('lumina_playback_speed', '1.35');

    vm.createContext(ctx);
    vm.runInContext(`
        ${source.slice(source.indexOf('let currentGlobalSpeed = (function()'), source.indexOf('let currentPitch = 1.0;'))}
        ${source.slice(source.indexOf('function setGlobalSpeed(value)'), source.indexOf('function togglePlaybackLanguage()'))}
    `, ctx);

    // 1. Initial hydration from localStorage
    assert.equal(ctx.window.currentGlobalSpeed, 1.35, 'currentGlobalSpeed should initialize to 1.35 from localStorage');

    ctx.initGlobalPlaybackSpeed();
    assert.equal(elements.btnDockSpeed.textContent, '1.35x', 'btnDockSpeed must show 1.35x');
    assert.equal(elements.btnDockSpeedMobile.textContent, '1.35x', 'btnDockSpeedMobile must show 1.35x');
    assert.equal(elements.modalSpeedSlider.value, 1.35, 'modalSpeedSlider must match 1.35');
    assert.equal(elements.modalSpeedVal.textContent, '1.35x', 'modalSpeedVal must match 1.35x');

    // 2. Adjusting speed via setGlobalSpeed
    ctx.setGlobalSpeed(1.5);
    assert.equal(ctx.window.currentGlobalSpeed, 1.5);
    assert.equal(localStorageMock.getItem('lumina_playback_speed'), '1.50');
    assert.equal(elements.btnDockSpeed.textContent, '1.50x');
    assert.equal(elements.modalSpeedVal.textContent, '1.50x');

    // 3. Clamping boundary checks
    ctx.setGlobalSpeed(3.0); // should clamp to 2.0
    assert.equal(ctx.window.currentGlobalSpeed, 2.0);
    assert.equal(localStorageMock.getItem('lumina_playback_speed'), '2.00');

    ctx.setGlobalSpeed(0.2); // should clamp to 0.5
    assert.equal(ctx.window.currentGlobalSpeed, 0.5);
    assert.equal(localStorageMock.getItem('lumina_playback_speed'), '0.50');

    // 4. cycleSpeed advances by 0.05
    ctx.cycleSpeed();
    assert.equal(ctx.window.currentGlobalSpeed, 0.55);

    // 5. nudgeSpeed decreases by 0.05
    ctx.nudgeSpeed(-0.05);
    assert.equal(ctx.window.currentGlobalSpeed, 0.5);

    // 6. applyAudioPlaybackRate sets defaultPlaybackRate, playbackRate, and binds mobile events
    const listeners = {};
    const mockAudio = {
        defaultPlaybackRate: 1.0,
        playbackRate: 1.0,
        addEventListener: (event, fn) => { listeners[event] = fn; }
    };
    ctx.setGlobalSpeed(1.25);
    ctx.applyAudioPlaybackRate(mockAudio, ctx.window.currentGlobalSpeed);

    assert.equal(mockAudio.defaultPlaybackRate, 1.25, 'defaultPlaybackRate must be 1.25');
    assert.equal(mockAudio.playbackRate, 1.25, 'playbackRate must be 1.25');
    assert.equal(mockAudio.preservesPitch, true, 'preservesPitch must be true');
    assert.equal(mockAudio.mozPreservesPitch, true, 'mozPreservesPitch must be true');
    assert.equal(mockAudio.webkitPreservesPitch, true, 'webkitPreservesPitch must be true');
    assert.ok(listeners.play, 'Must attach play listener for mobile Safari/Chrome persistence');
    assert.ok(listeners.loadedmetadata, 'Must attach loadedmetadata listener');

    // Simulate mobile browser resetting playbackRate to 1.0 upon play
    mockAudio.playbackRate = 1.0;
    mockAudio.preservesPitch = false;
    listeners.play(); // trigger play event listener
    assert.equal(mockAudio.playbackRate, 1.25, 'Event listener must re-apply currentGlobalSpeed on play');
    assert.equal(mockAudio.preservesPitch, true, 'Event listener must re-apply preservesPitch on play');
});

test('EngbotReadingUI bookmark management: getBookmarks and removeBookmark', () => {
    const readingUIPath = require.resolve('../static/reading-ui.js');
    const readingSource = fs.readFileSync(readingUIPath, 'utf8');

    const storage = new Map();
    const localStorageMock = {
        getItem: (k) => (storage.has(k) ? storage.get(k) : null),
        setItem: (k, v) => storage.set(k, String(v)),
        removeItem: (k) => storage.delete(k)
    };

    let readingPositionApi = null;
    const readingStatePath = require.resolve('../static/reading-state.js');
    const readingStateModule = require(readingStatePath);

    const windowMock = {
        addEventListener: () => {},
        dispatchEvent: () => true,
        CustomEvent: class CustomEvent { constructor(type, detail) { this.type = type; this.detail = detail; } }
    };
    const ctx = {
        window: windowMock,
        document: { getElementById: () => null, addEventListener: () => {} },
        localStorage: localStorageMock,
        getCurrentUserId: () => 'test-user-123',
        EngbotReading: readingStateModule,
        crypto: { randomUUID: () => 'uuid-12345' },
        requestAnimationFrame: () => {},
        setTimeout: (fn, ms) => {
            const t = setTimeout(fn, ms);
            if (t && typeof t.unref === 'function') t.unref();
            return t;
        },
        clearTimeout: (t) => clearTimeout(t)
    };

    vm.createContext(ctx);
    vm.runInContext(readingSource, ctx);

    const store = ctx.window.EngbotReadingUI.store;
    const book = { id: 'book-abc', user_id: 'test-user-123', chapters: [{ id: 1, title: 'Chapter 1' }, { id: 2, title: 'Chapter 2' }] };

    // Save two bookmarks
    store.save(book, 'bookmark:slot-1', {
        chapterId: 1,
        sentence: 3,
        language: 'en',
        label: 'Important note',
        anchor: 'First bookmarked sentence excerpt',
        deleted: false
    }, true);

    store.save(book, 'bookmark:slot-2', {
        chapterId: 2,
        sentence: 0,
        language: 'en',
        label: 'Chapter 2 start',
        anchor: 'Second bookmarked sentence excerpt',
        deleted: false
    }, true);

    // Save a deleted bookmark (should be excluded)
    store.save(book, 'bookmark:slot-deleted', {
        chapterId: 1,
        sentence: 5,
        language: 'en',
        label: 'Deleted note',
        deleted: true
    }, true);

    const bookmarks = ctx.window.EngbotReadingUI.getBookmarks(book);
    assert.equal(bookmarks.length, 2, 'Should return exactly 2 non-deleted bookmarks');
    assert.equal(bookmarks[0].slot, 'bookmark:slot-1');
    assert.equal(bookmarks[0].sentence, 3);
    assert.equal(bookmarks[0].label, 'Important note');
    assert.equal(bookmarks[1].slot, 'bookmark:slot-2');
    assert.equal(bookmarks[1].chapterId, 2);

    // Filter by language
    const kaBookmarks = ctx.window.EngbotReadingUI.getBookmarks(book, 'ka');
    assert.equal(kaBookmarks.length, 0, 'No ka bookmarks should be returned');

    // Remove bookmark
    const removed = ctx.window.EngbotReadingUI.removeBookmark(book, 'bookmark:slot-1');
    assert.equal(removed, true, 'removeBookmark should succeed');

    const remaining = ctx.window.EngbotReadingUI.getBookmarks(book);
    assert.equal(remaining.length, 1);
    assert.equal(remaining[0].slot, 'bookmark:slot-2');

    // Clean up reading store timers so test process exits promptly
    store.forget(book.id);
});

test('Table of Contents and Reader sentence bookmark integration', () => {
    const source = fs.readFileSync(require.resolve('../static/app.js'), 'utf8');

    // Verify key functions exist in app.js
    assert.ok(source.includes('function jumpToBookmark('), 'jumpToBookmark must exist in app.js');
    assert.ok(source.includes('function removeBookmarkFromTOC('), 'removeBookmarkFromTOC must exist in app.js');
    assert.ok(source.includes('function showReaderBookmarkOptions('), 'showReaderBookmarkOptions must exist in app.js');
    assert.ok(source.includes('function refreshBookmarksUI('), 'refreshBookmarksUI must exist in app.js');
    assert.ok(source.includes('class="reader-bookmark-pin"'), 'reader-bookmark-pin must be rendered in app.js');
    assert.ok(source.includes('bookmarked-sentence has-bookmark'), 'bookmarked-sentence class must be applied in app.js');
    assert.ok(source.includes('Bookmarks (${allBookmarks.length})'), 'TOC must display Bookmarks section header');
});

test('Speech synthesis rate scaling: avoids double-speedup and preserves pitch', () => {
    const source = fs.readFileSync(require.resolve('../static/app.js'), 'utf8');

    // 1. speakFreeNeural must not compound currentGlobalSpeed into ratePct
    assert.ok(
        !source.includes('const ratePct = Math.max(-50, Math.min(50, Math.round((currentGlobalSpeed - 1.0) * 100) + finalRateDelta));'),
        'speakFreeNeural must not double-scale ratePct with currentGlobalSpeed'
    );
    assert.ok(
        source.includes('const ratePct = finalRateDelta;'),
        'speakFreeNeural must synthesize at natural baseline rate'
    );

    // 2. inspectAudioSpeechBounds must not aggressively cut sentence ends
    assert.ok(
        !source.includes('if (bounds && bounds.hasDeadSilence && bounds.end > 0.15)'),
        'Audio player must not prematurely truncate sentences via checkSpeechEnd'
    );

    // 3. applyAudioPlaybackRate sets preservesPitch
    assert.ok(
        source.includes('audio.preservesPitch = true;') && source.includes('audio.mozPreservesPitch = true;'),
        'applyAudioPlaybackRate must preserve natural pitch'
    );
});

test('Cross-device per-account bookmark sync: cloud mirror, RPC fallback, deletion tombstone, and strict account isolation', async () => {
    const readingState = require('../static/reading-state.js');

    // Simulated shared cloud backend partitioned strictly by user_id
    const cloudBooksMeta = new Map(); // `${userId}:${bookId}` -> { [slot]: entry }
    const cloudReaderEntries = new Map(); // `${userId}:${bookId}:${slot}` -> row

    function makeStorage() {
        const map = new Map();
        return {
            map,
            getItem: (k) => (map.has(k) ? map.get(k) : null),
            setItem: (k, v) => map.set(k, String(v)),
            removeItem: (k) => map.delete(k)
        };
    }

    function makeMockSupabase(activeUser, { failRpc = false } = {}) {
        return {
            channel: () => ({ on() { return this; }, subscribe() { return this; } }),
            removeChannel: () => {},
            rpc: () => ({
                abortSignal: async () => failRpc
                    ? { data: null, error: new Error('RPC unavailable') }
                    : { data: null, error: new Error('RPC unavailable') }
            }),
            from: (table) => {
                if (table === 'reader_entries') {
                    return {
                        select: () => ({
                            eq: (_c1, bookId) => ({
                                eq: (_c2, uid) => ({
                                    abortSignal: async () => {
                                        const rows = [];
                                        for (const row of cloudReaderEntries.values()) {
                                            if (row.book_id === bookId && row.user_id === uid) rows.push(row);
                                        }
                                        return { data: rows, error: null };
                                    }
                                })
                            })
                        }),
                        upsert: (payload) => ({
                            select: () => ({
                                abortSignal: async () => {
                                    const key = `${payload.user_id}:${payload.book_id}:${payload.slot}`;
                                    cloudReaderEntries.set(key, payload);
                                    return { data: [payload], error: null };
                                }
                            })
                        })
                    };
                }
                return {
                    select: () => ({
                        eq: () => ({
                            eq: () => ({
                                maybeSingle: () => ({ abortSignal: async () => ({ data: { id: 'row-zero-to-one' }, error: null }) })
                            })
                        })
                    })
                };
            }
        };
    }

    function makeSyncHooks(getUid) {
        return {
            syncCloudBookmarks: async (bookId, map) => {
                const key = `${getUid()}:${bookId}`;
                const existing = cloudBooksMeta.get(key) || {};
                const merged = { ...existing };
                for (const [slot, entry] of Object.entries(map || {})) {
                    const cur = merged[slot];
                    if (!cur || Date.parse(entry.observed_at) >= Date.parse(cur.observed_at)) {
                        merged[slot] = entry;
                    }
                }
                cloudBooksMeta.set(key, merged);
                return merged;
            },
            fetchCloudBookmarks: async (bookId) => {
                return cloudBooksMeta.get(`${getUid()}:${bookId}`) || {};
            }
        };
    }

    // 1. Laptop (Device A, Account 1) saves a Chapter 4 bookmark while RPC fails
    const laptopStorage = makeStorage();
    const laptopUser = 'user-account-1';
    const laptopBook = { id: 'zero-to-one', row_id: 'row-zero-to-one', user_id: laptopUser, chapters: [{ id: 4, title: "2 Party Like It's 1999" }] };
    const laptopStore = readingState.create({
        storage: laptopStorage,
        user: () => laptopUser,
        client: () => makeMockSupabase(laptopUser, { failRpc: true }),
        ...makeSyncHooks(() => laptopUser)
    });

    laptopStore.save(laptopBook, 'bookmark:ch4-spot', {
        chapterId: 4,
        sentence: 12,
        language: 'en',
        label: "2 Party Like It's 1999 · Page 19",
        anchor: 'In 1999 everyone was optimistic about dot-com startups.'
    }, true);

    await new Promise(r => setTimeout(r, 30));

    assert.ok(cloudBooksMeta.get('user-account-1:zero-to-one')?.['bookmark:ch4-spot'], 'Laptop bookmark must mirror to cloud books.metadata.bookmarks');
    assert.ok(cloudReaderEntries.get('user-account-1:row-zero-to-one:bookmark:ch4-spot'), 'Laptop bookmark must fall back to reader_entries upsert when RPC fails');

    // 2. Phone (Device B, Account 1, completely empty localStorage) loads the book and sees the bookmark + onChange fires
    const phoneStorage = makeStorage();
    const phoneBook = { id: 'zero-to-one', row_id: 'row-zero-to-one', user_id: laptopUser, chapters: [{ id: 4, title: "2 Party Like It's 1999" }] };
    let phoneChanges = 0;
    const phoneStore = readingState.create({
        storage: phoneStorage,
        user: () => laptopUser,
        client: () => makeMockSupabase(laptopUser),
        onChange: () => { phoneChanges++; },
        ...makeSyncHooks(() => laptopUser)
    });

    const loaded = await phoneStore.load(phoneBook);
    assert.equal(loaded['bookmark:ch4-spot']?.value?.chapterId, 4, 'Phone must receive laptop Chapter 4 bookmark from cloud');
    assert.equal(loaded['bookmark:ch4-spot']?.value?.sentence, 12, 'Phone must preserve exact bookmarked sentence');
    assert.ok(phoneChanges >= 1, 'Phone must trigger onChange to re-render TOC & reader bookmark pins');

    // 3. Deleting the bookmark on Phone propagates tombstone to Laptop and does NOT resurrect
    phoneStore.save(phoneBook, 'bookmark:ch4-spot', { deleted: true }, true);
    await new Promise(r => setTimeout(r, 30));
    const laptopReloaded = await laptopStore.load(laptopBook);
    assert.equal(laptopReloaded['bookmark:ch4-spot']?.value?.deleted, true, 'Deletion tombstone must sync back to laptop');

    // 4. Account 2 on the SAME laptop browser (shared localStorage) must NEVER see Account 1's bookmarks
    laptopStore.save(laptopBook, 'bookmark:private-acc1', { chapterId: 4, sentence: 2, label: 'Private Acc1' }, true);
    await new Promise(r => setTimeout(r, 30));

    let activeOwner = 'user-account-2';
    const acc2Store = readingState.create({
        storage: laptopStorage,
        user: () => activeOwner,
        client: () => makeMockSupabase(activeOwner),
        ...makeSyncHooks(() => activeOwner)
    });
    const acc2Book = { id: 'zero-to-one', row_id: 'row-acc2-book', user_id: 'user-account-2', chapters: [{ id: 4, title: 'Ch 4' }] };
    const acc2Entries = await acc2Store.load(acc2Book);
    const acc2BookmarkKeys = Object.keys(acc2Entries).filter(k => k.startsWith('bookmark:') && !acc2Entries[k]?.value?.deleted);
    assert.equal(acc2BookmarkKeys.length, 0, 'Account 2 on the same browser must NEVER see Account 1 bookmarks');

    laptopStore.forget(laptopBook.id);
    phoneStore.forget(phoneBook.id);
    acc2Store.forget(acc2Book.id);
});
