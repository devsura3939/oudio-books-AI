const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function read(rel) {
    return fs.readFileSync(require.resolve('../' + rel), 'utf8');
}

function appFunction(src, name) {
    const start = src.indexOf('function ' + name + '(');
    const asyncStart = src.indexOf('async function ' + name + '(');
    const pos = (start >= 0 && (asyncStart < 0 || start < asyncStart)) ? start : asyncStart;
    assert.ok(pos >= 0, `Could not find ${name}`);
    const nextSync = src.indexOf('\nfunction ', pos + 1);
    const nextAsync = src.indexOf('\nasync function ', pos + 1);
    const ends = [nextSync, nextAsync].filter(n => n > pos);
    return src.slice(pos, ends.length ? Math.min(...ends) : src.length);
}

function makeEl(id, initialClasses = [], hiddenAttr = false) {
    const classes = new Set(initialClasses);
    const attrs = {};
    const styles = {};
    const el = {
        id,
        hidden: hiddenAttr,
        className: initialClasses.join(' '),
        innerHTML: '',
        textContent: '',
        scrolledIntoView: 0,
        classList: {
            add: (...cs) => cs.forEach(c => classes.add(c)),
            remove: (...cs) => cs.forEach(c => classes.delete(c)),
            toggle: (c, force) => {
                if (force === undefined) {
                    if (classes.has(c)) classes.delete(c);
                    else classes.add(c);
                } else if (force) {
                    classes.add(c);
                } else {
                    classes.delete(c);
                }
            },
            contains: c => classes.has(c),
        },
        setAttribute: (k, v) => { attrs[k] = String(v); if (k === 'hidden') el.hidden = true; },
        removeAttribute: (k) => { delete attrs[k]; if (k === 'hidden') el.hidden = false; },
        getAttribute: (k) => attrs[k] ?? null,
        scrollIntoView: () => { el.scrolledIntoView++; },
        style: {
            setProperty: (k, v) => { styles[k] = v; },
            removeProperty: (k) => { delete styles[k]; },
            get display() { return styles.display ?? ''; },
            set display(v) { styles.display = v; },
        },
    };
    return el;
}

test('Mobile bottom nav switches every page cleanly without stopping active audio or blocking on overlays', () => {
    const appJs = read('static/app.js');

    const views = {
        'view-library': makeEl('view-library', []),
        'view-discover': makeEl('view-discover', ['hidden']),
        'view-scanner': makeEl('view-scanner', ['hidden']),
        'view-embeddinggemma': makeEl('view-embeddinggemma', ['hidden'], true),
        'view-server-stats': makeEl('view-server-stats', ['hidden']),
    };
    const navBtns = {
        bottomNavHome: makeEl('bottomNavHome', ['text-primary-container']),
        bottomNavScanner: makeEl('bottomNavScanner', ['text-on-surface-variant']),
        bottomNavGemma: makeEl('bottomNavGemma', ['hidden', 'text-on-surface-variant'], true),
        bottomNavEngbot: makeEl('bottomNavEngbot', ['text-on-surface-variant']),
        bottomNavProfile: makeEl('bottomNavProfile', ['text-on-surface-variant']),
    };
    const heroSection = makeEl('heroSection', []);
    const accountModal = makeEl('accountCabinetModal', ['modal-overlay']);
    const recapModal = makeEl('catchMeUpModal', ['modal-overlay', 'active']);

    const byId = { ...views, ...navBtns, heroSection, accountCabinetModal: accountModal, catchMeUpModal: recapModal };

    let stopSpeechCalls = 0;
    let togglePlayPauseCalls = 0;
    let dismissDockCalls = 0;
    let readerClosed = 0;
    let drawerClosed = 0;
    let scanShelfRendered = 0;
    let egInitCalls = 0;
    let scrollCalls = [];
    let authGetUserPending = true;

    const ctx = {
        currentUser: { id: 'admin-uuid', email: 'ananiadevsurashvili@gmail.com' },
        verifiedAuthUserId: 'admin-uuid',
        isPlaying: true,
        isPaused: false,
        readerActive: true,
        stopSpeech() { stopSpeechCalls++; ctx.isPlaying = false; },
        togglePlayPause() { togglePlayPauseCalls++; ctx.isPaused = !ctx.isPaused; },
        dismissPlayerDock() { dismissDockCalls++; ctx.isPlaying = false; },
        closeReader() { readerClosed++; ctx.readerActive = false; },
        closeMobileNav() { drawerClosed++; },
        closeModal(id) { byId[id]?.classList.remove('active'); },
        openModal(id) { byId[id]?.classList.add('active'); },
        renderScanShelf() { scanShelfRendered++; },
        updateCabinetUI() {},
        updateAuthUI() {},
        stopServerStatsAutoRefresh() {},
        history: { replaceState() {} },
        localStorage: { getItem: () => null, setItem() {} },
        sessionStorage: { getItem: () => null, setItem() {} },
        document: {
            getElementById: id => byId[id] || null,
            querySelectorAll: sel => sel === '.modal-overlay.active'
                ? [accountModal, recapModal].filter(m => m.classList.contains('active'))
                : [],
        },
        window: {
            scrollTo: (arg) => scrollCalls.push(arg),
            location: { hash: '' },
            EmbeddingGemmaStudio: { init: () => { egInitCalls++; } },
            LuminaStore: {
                getClient: () => ({
                    auth: {
                        // Intentionally never resolves during tap to verify Profile opens immediately without waiting
                        getUser: () => new Promise(() => { authGetUserPending = true; }),
                    },
                }),
            },
        },
    };
    ctx.globalThis = ctx;

    vm.createContext(ctx);
    vm.runInContext(
        appFunction(appJs, 'updateBottomNavActive') + '\n' +
        appFunction(appJs, 'navToSection') + '\n' +
        appFunction(appJs, 'navigate') + '\n' +
        appFunction(appJs, 'openAccountCabinet'),
        ctx
    );

    // 1. Tap Scanner while Reader + Recap modal are open and audio is playing
    ctx.navToSection('scanner', { stopPropagation() {} });
    assert.equal(ctx.isPlaying, true, 'Switching to Scanner must NOT stop active playback');
    assert.equal(ctx.isPaused, false, 'Switching to Scanner must NOT pause active playback');
    assert.equal(stopSpeechCalls, 0);
    assert.equal(togglePlayPauseCalls, 0);
    assert.equal(dismissDockCalls, 0);
    assert.equal(readerClosed, 1, 'Open reader must be dismissed so Scanner is visible');
    assert.equal(recapModal.classList.contains('active'), false, 'Open modal must be dismissed so Scanner is visible');
    assert.equal(views['view-scanner'].classList.contains('hidden'), false);
    assert.equal(views['view-library'].classList.contains('hidden'), true);
    assert.equal(scanShelfRendered, 1);
    assert.equal(navBtns.bottomNavScanner.classList.contains('text-primary-container'), true);
    assert.equal(navBtns.bottomNavGemma.classList.contains('hidden'), true, 'updateBottomNavActive must NOT strip hidden class from bottomNavGemma');

    // 2. Tap Gemma 2 as verified admin -> clears BOTH .hidden class AND hidden attribute!
    ctx.navToSection('gemma', { stopPropagation() {} });
    assert.equal(views['view-embeddinggemma'].classList.contains('hidden'), false);
    assert.equal(views['view-embeddinggemma'].hidden, false, '#view-embeddinggemma hidden attribute must be cleared');
    assert.equal(egInitCalls, 1);
    assert.equal(navBtns.bottomNavGemma.classList.contains('text-primary-container'), true);
    assert.equal(ctx.isPlaying, true);

    // 3. Tap EngBot -> stays highlighted on EngBot (not overwritten back to Home!)
    ctx.navToSection('engbot', { stopPropagation() {} });
    assert.equal(views['view-library'].classList.contains('hidden'), false);
    assert.equal(navBtns.bottomNavEngbot.classList.contains('text-primary-container'), true);
    assert.equal(navBtns.bottomNavHome.classList.contains('text-primary-container'), false);
    assert.equal(heroSection.scrolledIntoView, 1);
    assert.equal(ctx.isPlaying, true);

    // 4. Tap Profile -> opens #accountCabinetModal synchronously even if Supabase auth.getUser() is slow/offline
    ctx.verifiedAuthUserId = null; // triggers background verification path
    ctx.navToSection('profile', { stopPropagation() {} });
    assert.equal(accountModal.classList.contains('active'), true, 'Profile modal must open immediately without waiting on network');
    assert.equal(authGetUserPending, true);
    assert.equal(ctx.isPlaying, true);

    // 5. Tap Home while Profile modal is open -> closes Profile modal and reveals Home without stopping audio
    ctx.navToSection('home', { stopPropagation() {} });
    assert.equal(accountModal.classList.contains('active'), false, 'Tapping Home must dismiss Profile modal');
    assert.equal(views['view-library'].classList.contains('hidden'), false);
    assert.equal(navBtns.bottomNavHome.classList.contains('text-primary-container'), true);
    assert.equal(ctx.isPlaying, true);
    assert.equal(stopSpeechCalls, 0);

    // 6. Scroll calls must use instant ('auto') behavior on mobile switches, never smooth jank
    assert.ok(scrollCalls.length >= 2);
    for (const c of scrollCalls) {
        assert.equal(c.behavior, 'auto');
    }
});

test('Reader bottom toolbar page turns unlock audio synchronously, advance cleanly, and keep playback running', () => {
    const appJs = read('static/app.js');

    let unlockCalls = 0;
    let speakCalls = 0;
    let renderCalls = 0;
    let highlightCalls = [];
    let playChapterCalls = [];

    const ctx = {
        readerBook: {
            id: 'b1',
            chapters: [
                { id: 1, title: 'Ch 1', text: 'a b c' },
                { id: 2, title: 'Ch 2', text: 'd e f' },
            ],
        },
        currentBook: null,
        readerChapterId: 2,
        currentPlayingChapterId: 2,
        readerLang: 'en',
        readerMode: 'single',
        readerCurrentPage: 1,
        readerPages: [
            [{ globalIndex: 0, text: 'P1 S1' }, { globalIndex: 1, text: 'P1 S2' }],
            [{ globalIndex: 2, text: 'P2 S1' }, { globalIndex: 3, text: 'P2 S2' }],
        ],
        currentSentenceIndex: 0,
        currentTurnDir: 'next',
        isPlaying: true,
        isPaused: false,
        isUserManuallyNavigating: false,
        DOM: {},
        document: {
            getElementById: () => null,
            createElement: () => makeEl('readerToast'),
            body: { appendChild() {} },
        },
        window: { innerWidth: 390, innerHeight: 844 },
        setTimeout,
        clearTimeout,
        ensureAudioUnlocked() { unlockCalls++; },
        renderCurrentPage() { renderCalls++; },
        speakCurrentSentence() { speakCalls++; },
        highlightReaderSentence(idx) { highlightCalls.push(idx); },
        paginateChapter() {
            ctx.readerPages = [
                [{ globalIndex: 0, text: 'C1 P1' }],
                [{ globalIndex: 4, text: 'C1 P2' }],
            ];
        },
        playChapterAudio(chapId, idx, force, opts) { playChapterCalls.push({ chapId, idx, force, opts }); },
        showReaderToast() {},
    };
    ctx.currentBook = ctx.readerBook;

    vm.createContext(ctx);
    const steppersStart = appJs.indexOf('function readerNextPage(');
    const steppersEnd = appJs.indexOf('async function onReaderSentenceClick(');
    assert.ok(steppersStart > 0 && steppersEnd > steppersStart);
    vm.runInContext(appJs.slice(steppersStart, steppersEnd), ctx);

    // 1. Tap Next Page while playing -> unlocks audio, goes to page 2, syncs sentence 2, keeps playing
    ctx.readerNextPage();
    assert.equal(unlockCalls, 1);
    assert.equal(ctx.readerCurrentPage, 2);
    assert.equal(ctx.currentSentenceIndex, 2);
    assert.equal(renderCalls, 1);
    assert.equal(speakCalls, 1);
    assert.equal(ctx.isPlaying, true);
    assert.equal(ctx.isPaused, false);
    assert.equal(ctx.isUserManuallyNavigating, false);

    // 2. Tap Prev Page while paused -> goes to page 1, updates sentence index, does NOT auto-resume playback
    ctx.isPaused = true;
    ctx.readerPrevPage();
    assert.equal(ctx.readerCurrentPage, 1);
    assert.equal(ctx.currentSentenceIndex, 0);
    assert.equal(speakCalls, 1, 'Paused playback must remain paused when browsing pages');
    assert.deepEqual(highlightCalls, [0]);

    // 3. Tap Prev Page from page 1 of chapter 2 while playing -> goes to last page of chapter 1 with seamlessTransition
    ctx.isPaused = false;
    ctx.readerPrevPage();
    assert.equal(ctx.readerChapterId, 1);
    assert.equal(ctx.readerCurrentPage, 2, 'Should land on last page of previous chapter');
    assert.equal(playChapterCalls.length, 1);
    assert.equal(playChapterCalls[0].idx, 4, 'Should start audio on the last page sentence index, not sentence 0');
    assert.equal(playChapterCalls[0].opts.seamlessTransition, true);
});

test('Standalone PWA CSS and HTML enforce hit-target separation, zero mobile blur lag, and fresh SW version', () => {
    const html = read('index.html');
    const studioCss = read('static/studio-ui.css');
    const stylesCss = read('static/styles.css');
    const swJs = read('sw.js');

    // Bottom nav buttons route through navToSection with event propagation guard
    assert.match(html, /onclick="navToSection\('gemma', event\)" id="bottomNavGemma" data-admin-only hidden/);
    assert.match(html, /onclick="navToSection\('scanner', event\)" id="bottomNavScanner"/);
    assert.match(html, /id="readerBottomToolbar" onclick="event\.stopPropagation\(\)"/);
    assert.match(html, /type="button" onclick="event\.stopPropagation\(\); readerNextPage\(\)"/);
    assert.match(html, /type="button" onclick="event\.stopPropagation\(\); readerPrevPage\(\)"/);

    // Mobile CSS eliminates blur lag and keeps #mobileBottomNav strictly above #playerDock
    assert.match(studioCss, /#playerDock\s*\{[\s\S]*?bottom:\s*calc\(86px \+ env\(safe-area-inset-bottom, 0px\)\) !important;[\s\S]*?z-index:\s*35 !important;[\s\S]*?backdrop-filter:\s*none !important;/);
    assert.match(studioCss, /#mobileBottomNav\s*\{[\s\S]*?z-index:\s*60 !important;[\s\S]*?backdrop-filter:\s*none !important;/);
    assert.match(studioCss, /@media \(max-width:\s*767px\) and \(display-mode:\s*standalone\)/);
    assert.match(stylesCss, /@media \(max-width:\s*767px\)\s*\{\s*html\s*\{\s*scroll-behavior:\s*auto;/);

    // Service worker and asset query strings bumped together
    assert.match(swJs, /CACHE_VERSION = 'engbot-v1\.59\.0-r(?:3[4-9]|[4-9]\d)'/);
    assert.match(html, /studio-ui\.css\?v=1\.59\.0&release=(?:3[2-9]|[4-9]\d)/);
    assert.match(html, /app\.js\?v=1\.59\.0&release=(?:3[4-9]|[4-9]\d)/);
    assert.match(html, /embeddinggemma-studio\.js\?v=2\.0\.0&release=(?:3[1-9]|[4-9]\d)/);
});

test('Reader top toolbar eliminates mobile clutter and zero buttons are duplicated with the 3-dot More menu', () => {
    const html = read('index.html');
    const studioCss = read('static/studio-ui.css');

    const topStart = html.indexOf('<header id="readerTopToolbar"');
    const topEnd = html.indexOf('</header>', topStart);
    assert.ok(topStart > 0 && topEnd > topStart);
    const topBarHtml = html.slice(topStart, topEnd);

    const overflowStart = topBarHtml.indexOf('<div id="readerOverflowMenu"');
    assert.ok(overflowStart > 0);
    const directBarHtml = topBarHtml.slice(0, overflowStart);
    const overflowHtml = topBarHtml.slice(overflowStart);

    // Count buttons visible on mobile in the right-hand direct toolbar (excluding Back button & desktop-only shortcuts)
    const rightStart = directBarHtml.indexOf('<!-- Right Actions:');
    const rightDirectHtml = directBarHtml.slice(rightStart);
    const allDirectButtons = [...rightDirectHtml.matchAll(/<button\b([^>]*)>/g)].map(m => m[1]);
    const mobileVisibleDirectButtons = allDirectButtons.filter(attrs => !attrs.includes('reader-desktop-only'));

    // Mobile direct toolbar has strictly 4 icons: Bookmark, Language, Chapters, and 3-dot More
    assert.equal(mobileVisibleDirectButtons.length, 4, `Expected exactly 4 mobile direct reader buttons, got ${mobileVisibleDirectButtons.length}`);
    assert.ok(mobileVisibleDirectButtons.some(a => a.includes('EngbotReadingUI.bookmark()')));
    assert.ok(mobileVisibleDirectButtons.some(a => a.includes('id="btnReaderLangToggle"')));
    assert.ok(mobileVisibleDirectButtons.some(a => a.includes('openToCDrawer()')));
    assert.ok(mobileVisibleDirectButtons.some(a => a.includes('id="btnReaderOverflow"')));

    // Rare / secondary actions live ONLY in More on mobile (desktop-only on top bar, mobile-only in More -> zero duplicates on either!)
    for (const action of ['startWholeBookTranslation()', 'elevateCurrentChapterProse()', "openModal('voiceModal')", "openModal('readerThemeModal')", 'toggleReaderToolbars()']) {
        const directMatch = allDirectButtons.find(a => a.includes(action));
        assert.ok(directMatch && directMatch.includes('reader-desktop-only'), `Direct toolbar button for ${action} must be desktop-only`);
        assert.match(overflowHtml, new RegExp(action.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '[^>]*reader-overflow-mobile-only'), `Overflow item for ${action} must be mobile-only (no desktop duplicate)`);
    }

    // CSS enforces deterministic offline separation without relying solely on Tailwind CDN
    assert.match(studioCss, /#readerTopToolbar \.reader-desktop-only\s*\{\s*display:\s*none !important;\s*\}/);
    assert.match(studioCss, /#readerOverflowMenu \.reader-overflow-mobile-only\s*\{\s*display:\s*none !important;\s*\}/);
});
