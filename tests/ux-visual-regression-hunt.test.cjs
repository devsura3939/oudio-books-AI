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
const studioJs = read('static/studio-ui.js');
const pwaJs = read('static/pwa-install.js');

test('Safe-area insets, overflow-x: clip sticky safety, and non-overlapping mobile toast/status layout', () => {
    // 1. overflow-x: clip prevents horizontal bleed without breaking position: sticky
    assert.match(stylesCss, /html\s*\{[\s\S]*?overflow-x:\s*clip;/);
    assert.match(stylesCss, /body\s*\{[\s\S]*?overflow-x:\s*clip;/);
    assert.match(studioCss, /html,\s*body\s*\{[\s\S]*?overflow-x:\s*clip !important;/);

    // 2. Top & bottom safe-area insets across mobile header, main stage, drawers, auth gate & standalone PWA
    assert.match(studioCss, /#appMainContainer > header\.md\\:hidden\s*\{[\s\S]*?top:\s*calc\(8px \+ env\(safe-area-inset-top, 0px\)\) !important;/);
    assert.match(studioCss, /#studioMain\s*\{[\s\S]*?padding:\s*calc\(76px \+ env\(safe-area-inset-top, 0px\)\)/);
    assert.match(studioCss, /#mobileNavDrawer \.drawer-content\s*\{[\s\S]*?padding-top:\s*env\(safe-area-inset-top, 0px\);[\s\S]*?padding-bottom:\s*env\(safe-area-inset-bottom, 0px\);/);
    assert.match(studioCss, /#tocDrawer \.drawer-content\s*\{[\s\S]*?padding-top:\s*max\(20px, env\(safe-area-inset-top, 0px\)\);[\s\S]*?padding-bottom:\s*max\(20px, env\(safe-area-inset-bottom, 0px\)\);/);
    assert.match(stylesCss, /#authGateScreen\s*\{[\s\S]*?env\(safe-area-inset-top, 0px\)[\s\S]*?env\(safe-area-inset-bottom, 0px\)/);
    assert.match(studioCss, /#readerFloatingPageIndicator\s*\{\s*bottom:\s*calc\(16px \+ env\(safe-area-inset-bottom, 0px\)\) !important;\s*\}/);

    // 3. Standalone PWA adds extra bottom clearance for #studioMain, #mobileBottomNav, #playerDock, #readerBottomToolbar
    assert.match(studioCss, /@media \(max-width:\s*767px\) and \(display-mode:\s*standalone\)\s*\{[\s\S]*?#studioMain\s*\{\s*padding-bottom:\s*calc\(292px \+ env\(safe-area-inset-bottom, 0px\)\);/);

    // 4. Mobile #globalToastContainer and #studioActionStatus are vertically separated so they never overlap
    assert.match(studioCss, /#globalToastContainer\s*\{[\s\S]*?top:\s*calc\(72px \+ env\(safe-area-inset-top, 0px\)\) !important;/);
    assert.match(studioCss, /#studioActionStatus\s*\{[\s\S]*?top:\s*calc\(128px \+ env\(safe-area-inset-top, 0px\)\) !important;/);
});

test('Mobile touch targets >= 44px and long book titles / hero subtitles truncate cleanly without card misalignment', () => {
    // 1. Mobile touch targets >= 44px
    assert.match(studioCss, /#appMainContainer > header button\s*\{\s*min-width:\s*44px;\s*min-height:\s*44px;\s*\}/);
    assert.match(studioCss, /\.hero-actions \.hero-btn-listen,\s*\.hero-actions \.hero-btn-read\s*\{[\s\S]*?min-height:\s*44px !important;/);
    assert.match(studioCss, /\.shelf-filters button\s*\{\s*flex:\s*1;\s*min-height:\s*44px;\s*\}/);
    assert.match(studioCss, /\.studio-book-actions button\s*\{\s*min-height:\s*44px;/);
    assert.match(studioCss, /#readerTopToolbar \.reader-btn\s*\{\s*min-height:\s*44px;\s*min-width:\s*44px;/);
    assert.match(studioCss, /#readerBottomToolbar button\s*\{\s*min-height:\s*44px;\s*min-width:\s*44px;/);
    assert.match(studioCss, /#readerOverflowMenu \.reader-overflow-item\s*\{\s*min-height:\s*44px;\s*\}/);
    assert.match(stylesCss, /\.sync-retry-btn\s*\{[\s\S]*?min-height:\s*44px;/);

    // 2. Long book titles (e.g. "Zero to One: Notes on Startups, or How to Build the Future") clamp strictly to 2 lines
    assert.match(studioCss, /\.studio-book h4\s*\{[\s\S]*?min-height:\s*2\.76em;[\s\S]*?max-height:\s*2\.76em;[\s\S]*?-webkit-line-clamp:\s*2;[\s\S]*?line-clamp:\s*2;[\s\S]*?overflow:\s*hidden;[\s\S]*?text-overflow:\s*ellipsis;[\s\S]*?overflow-wrap:\s*anywhere;/);
    assert.match(studioCss, /\.studio-book-meta > span:first-child\s*\{[\s\S]*?min-width:\s*0;[\s\S]*?overflow:\s*hidden;[\s\S]*?text-overflow:\s*ellipsis;[\s\S]*?white-space:\s*nowrap;/);
    assert.match(studioCss, /\.studio-book-meta \.studio-language\s*\{[\s\S]*?flex-shrink:\s*0;[\s\S]*?white-space:\s*nowrap;/);

    // 3. #heroLiveSubtitle properly enables webkit-box clamping (was missing display:-webkit-box & overflow:hidden)
    assert.match(studioCss, /#heroLiveSubtitle\s*\{[\s\S]*?display:\s*-webkit-box;[\s\S]*?-webkit-line-clamp:\s*1;[\s\S]*?-webkit-box-orient:\s*vertical;[\s\S]*?overflow:\s*hidden;/);

    // 4. Consistent 2:3 cover aspect-ratio across shelf, hero, scanner, and recap modal
    assert.match(studioCss, /#heroCover\s*\{[\s\S]*?aspect-ratio:\s*2 \/ 3;[\s\S]*?object-fit:\s*cover;/);
    assert.match(studioCss, /\.studio-book img\s*\{[\s\S]*?aspect-ratio:\s*2 \/ 3;[\s\S]*?object-fit:\s*cover;/);
    assert.match(studioCss, /#scanShelfGrid img,\s*#catchMeUpCover\s*\{[\s\S]*?aspect-ratio:\s*2 \/ 3;[\s\S]*?object-fit:\s*cover;/);
});

test('Z-index hierarchy eliminates collisions across reader toast, overflow menu, modals, bottom nav & PWA banner', () => {
    const zMatch = (src, re, label) => {
        const m = src.match(re);
        assert.ok(m, `Missing z-index rule for ${label}`);
        return Number(m[1]);
    };

    const bottomNavZ = zMatch(studioCss, /#mobileBottomNav\s*\{[\s\S]*?z-index:\s*(\d+)/, '#mobileBottomNav');
    const readerToolbarZ = zMatch(studioCss, /#readerTopToolbar,\s*#readerBottomToolbar\s*\{[\s\S]*?z-index:\s*(\d+)/, '#readerTopToolbar');
    const readerOverflowZ = zMatch(studioCss, /#readerOverflowMenu\s*\{\s*z-index:\s*(\d+)/, '#readerOverflowMenu');
    const pwaBannerZ = zMatch(pwaJs, /#engbotInstallBanner,#engbotUpdateBanner\{[^}]*z-index:(\d+)/, '#engbotInstallBanner');
    const modalZ = zMatch(stylesCss, /\.modal-overlay\s*\{[\s\S]*?z-index:\s*(\d+)/, '.modal-overlay');
    const eg2ModalZ = zMatch(studioCss, /#eg2DocModal\s*\{\s*z-index:\s*(\d+)/, '#eg2DocModal');
    const readerToastZ = zMatch(studioCss, /#readerToast\s*\{[\s\S]*?z-index:\s*(\d+)/, '#readerToast');
    const globalToastZ = zMatch(studioCss, /#globalToastContainer\s*\{\s*z-index:\s*(\d+)/, '#globalToastContainer');

    // Reader toolbars sit above eye-comfort (80) and page-turn arrows (40); overflow sits above toolbars
    assert.ok(readerToolbarZ > 80, `Expected reader toolbars z-index > 80, got ${readerToolbarZ}`);
    assert.ok(readerOverflowZ > readerToolbarZ, `Expected #readerOverflowMenu (${readerOverflowZ}) > #readerTopToolbar (${readerToolbarZ})`);

    // Reader toast sits strictly above #readerView (90) so in-reader bookmark/chapter toasts are visible
    assert.ok(readerToastZ > 90, `Expected #readerToast (${readerToastZ}) > #readerView (90)`);

    // eg2DocModal sits strictly above #mobileBottomNav (60)
    assert.ok(eg2ModalZ > bottomNavZ, `Expected #eg2DocModal (${eg2ModalZ}) > #mobileBottomNav (${bottomNavZ})`);

    // PWA install/update banner sits above bottom nav (60) & drawers (110) but strictly below modals (200) & global toasts (9999)
    assert.ok(pwaBannerZ > 110 && pwaBannerZ < modalZ, `Expected PWA banner z-index (${pwaBannerZ}) between 110 and modal (${modalZ})`);
    assert.ok(globalToastZ > modalZ && globalToastZ > readerToastZ, `Expected #globalToastContainer (${globalToastZ}) topmost`);

    // PWA banner does NOT re-introduce mobile backdrop-filter blur
    assert.equal(/backdrop-filter:\s*blur/i.test(pwaJs), false, 'pwa-install.js must not run backdrop-filter blur on mobile');
});

test('Dark, Light, and Sepia themes maintain high contrast on selects, modals, auth gate, drawers, sliders & sync UI', () => {
    // 1. Windows Chrome <select>/<option>/<optgroup> readable in BOTH Dark and Light themes (including #elevenLabsVoiceSelectKa)
    assert.match(stylesCss, /#voiceModalSelect,\s*#elevenLabsVoiceSelect,\s*#elevenLabsVoiceSelectKa,\s*\.glass-select\s*\{[\s\S]*?color-scheme:\s*dark !important;/);
    assert.match(stylesCss, /html\.theme-light select\s*\{\s*color-scheme:\s*light !important;\s*\}/);
    assert.match(stylesCss, /html\.theme-light select option\s*\{[\s\S]*?background-color:\s*#ffffff !important;[\s\S]*?color:\s*#0f172a !important;/);
    assert.match(stylesCss, /html\.theme-light #voiceModalSelect,\s*html\.theme-light #elevenLabsVoiceSelect,\s*html\.theme-light #elevenLabsVoiceSelectKa,\s*html\.theme-light \.glass-select\s*\{[\s\S]*?color-scheme:\s*light !important;[\s\S]*?background-color:\s*#f1f5f9 !important;[\s\S]*?color:\s*#0f172a !important;/);

    // 2. Light theme neutralizes dark-on-dark surfaces (Auth Gate inner card, DropZone, Cabinet Card, Voice Card, Reading Dialog, Range Sliders)
    assert.match(studioCss, /html\.theme-light #authGateScreen > div:not\(\.fixed\)\s*\{[\s\S]*?background:\s*rgba\(255, 255, 255, 0\.97\) !important;/);
    assert.match(studioCss, /html\.theme-light #dropZone,\s*html\.theme-light #cabinetUserCard,/);
    assert.match(stylesCss, /html\.theme-light \.reading-dialog\s*\{[\s\S]*?color:#0f172a;\s*background:#ffffff;/);
    assert.match(stylesCss, /html\.theme-light input\[type="range"\]\s*\{\s*background:\s*#cbd5e1;\s*\}/);
    assert.match(studioCss, /html\.theme-light[\s\S]*?#tocDrawer[\s\S]*?\.text-primary-fixed/);

    // 3. Sepia & Light reader themes boost contrast of overflow menu icons, top toolbar accents, and bookmark pins
    assert.match(studioCss, /#readerView\.reader-theme-light \.reader-overflow-menu \.text-primary-fixed,\s*#readerView\.reader-theme-sepia \.reader-overflow-menu \.text-primary-container,\s*#readerView\.reader-theme-sepia \.reader-overflow-menu \.text-primary-fixed\s*\{\s*color:\s*#0f766e !important;\s*\}/);
    assert.match(studioCss, /#readerView\.reader-theme-light \.reader-overflow-menu \.text-georgian-gold,\s*#readerView\.reader-theme-sepia \.reader-overflow-menu \.text-georgian-gold\s*\{\s*color:\s*#b45309 !important;\s*\}/);
    assert.match(stylesCss, /\.reader-theme-sepia \.reader-bookmark-pin,\s*\.reader-theme-light \.reader-bookmark-pin\s*\{\s*color:\s*#b45309 !important;\s*\}/);

    // 4. Cohesive additive sync status banner, retry button & pill styles in both dark & light themes + reduced-motion guard
    for (const cls of ['.sync-status-banner', '.sync-retry-btn', '.library-sync-pill', 'html.theme-light .sync-status-banner', 'html.theme-light .sync-retry-btn', 'html.theme-light .library-sync-pill']) {
        assert.ok(stylesCss.includes(cls), `Expected ${cls} styling in static/styles.css`);
    }
    assert.match(stylesCss, /@keyframes syncStatusPulse/);
    assert.match(stylesCss, /@media \(prefers-reduced-motion:\s*reduce\)\s*\{[\s\S]*?\.sync-status-dot[\s\S]*?animation:\s*none !important;/);

    // 5. Preserve Iteration 3 GPU budgets strictly
    assert.equal((stylesCss.match(/will-change:/g) || []).length, 0);
    assert.equal((studioCss.match(/will-change:/g) || []).length, 0);
    assert.ok((stylesCss.match(/backdrop-filter:\s*blur\(/g) || []).length <= 4);
    assert.ok((studioCss.match(/backdrop-filter:\s*blur\(/g) || []).length <= 10);
});

test('studio-ui.js prevents duplicate search/install bindings, closes reader popovers/drawers on Escape, and renders safe fallback covers', () => {
    const ui = require('../static/studio-ui.js');

    // 1. Deterministic 2:3 SVG fallback cover for books with no cover_url (e.g. Origin, The Servant as Leader, long titles, Georgian & XML chars)
    const originUri = ui.createFallbackCoverDataUri('Origin', 'Dan Brown');
    assert.ok(originUri.startsWith('data:image/svg+xml;charset=UTF-8,'));
    const decodedOrigin = decodeURIComponent(originUri.split(',')[1]);
    assert.match(decodedOrigin, /viewBox="0 0 400 600"/);
    assert.match(decodedOrigin, /Origin/);
    assert.match(decodedOrigin, /Dan Brown/);

    const longUri = ui.createFallbackCoverDataUri('Zero to One: Notes on Startups, or How to Build the Future <2026> & "More"');
    const decodedLong = decodeURIComponent(longUri.split(',')[1]);
    assert.equal(decodedLong.includes('<2026>'), false, 'SVG text must escape angle brackets');
    assert.match(decodedLong, /&lt;2026&gt;|&amp;|Zero to One/);
    assert.ok(decodedLong.includes('…'), 'Very long title must clamp cleanly with ellipsis');

    // 2. applyCoverFallback runs once per image (no infinite error loop) and handles dock/recap icons
    const heroImg = {
        tagName: 'IMG',
        id: 'heroCover',
        src: '',
        dataset: {},
        classes: new Set(),
        classList: { add(c) { heroImg.classes.add(c); } },
        getAttribute: (k) => (k === 'alt' ? 'The Servant as Leader cover' : ''),
    };
    assert.equal(ui.applyCoverFallback(heroImg), true);
    assert.equal(heroImg.dataset.fallbackApplied, '1');
    assert.ok(heroImg.src.startsWith('data:image/svg+xml;charset=UTF-8,'));
    assert.ok(heroImg.classes.has('is-fallback-cover'));
    assert.equal(ui.applyCoverFallback(heroImg), false, 'Second error on same image must not loop');

    // 3. Full DOM install() test: idempotent, marks engbotSearchBound='1', Escape priority + focus return + stopPropagation
    const docListeners = [];
    let overflowClosed = 0;
    let tocClosed = 0;
    let mobileNavClosed = 0;
    let eg2Closed = 0;
    let searchCalls = [];
    let focusLog = [];

    const mkClassList = (arr = []) => {
        const s = new Set(arr);
        return {
            add: (...c) => c.forEach((x) => s.add(x)),
            remove: (...c) => c.forEach((x) => s.delete(x)),
            contains: (c) => s.has(c),
        };
    };

    const overflowMenu = { id: 'readerOverflowMenu', classList: mkClassList([]) }; // visible
    const btnOverflow = { id: 'btnReaderOverflow', focus: () => focusLog.push('btnReaderOverflow') };
    const tocDrawer = { id: 'tocDrawer', classList: mkClassList(['active']) };
    const mobileNavDrawer = { id: 'mobileNavDrawer', inert: false, classList: mkClassList(['active']) };
    const eg2DocModal = { id: 'eg2DocModal', classList: mkClassList([]) };
    const searchListeners = [];
    const searchInput = {
        id: 'searchInput',
        value: '',
        dataset: {},
        addEventListener: (ev, fn) => searchListeners.push({ ev, fn }),
    };
    const mobileSearch = {
        id: 'mobileShelfSearch',
        value: '',
        dataset: {},
        addEventListener: (ev, fn) => searchListeners.push({ ev, fn }),
    };
    const byId = {
        readerOverflowMenu: overflowMenu,
        btnReaderOverflow: btnOverflow,
        tocDrawer,
        mobileNavDrawer,
        eg2DocModal,
        searchInput,
        mobileShelfSearch: mobileSearch,
    };

    let uploadWrapCount = 0;
    const win = {
        addEventListener: () => {},
        closeReaderOverflowMenu: () => { overflowClosed++; overflowMenu.classList.add('hidden'); },
        closeToCDrawer: () => { tocClosed++; tocDrawer.classList.remove('active'); },
        closeMobileNav: () => { mobileNavClosed++; mobileNavDrawer.classList.remove('active'); },
        EmbeddingGemmaStudio: { closeInspect: () => { eg2Closed++; eg2DocModal.classList.add('hidden'); } },
        debouncedRenderDigitalShelf: (q) => searchCalls.push(q),
        handleFileUpload: () => { uploadWrapCount++; },
    };
    const doc = {
        readyState: 'complete',
        visibilityState: 'hidden',
        activeElement: null,
        getElementById: (id) => byId[id] || null,
        querySelector: (sel) => {
            if (sel === '[aria-label="Table of Contents"]') return { focus: () => focusLog.push('tocBtn') };
            if (sel === '[aria-label="Open menu"]') return { focus: () => focusLog.push('openMenuBtn') };
            return null;
        },
        querySelectorAll: () => [],
        addEventListener: (ev, fn, capture) => docListeners.push({ ev, fn, capture: !!capture }),
    };

    const ctx = vm.createContext({ window: win, document: doc, setTimeout, clearTimeout, console });
    vm.runInContext(studioJs, ctx);

    // Calling install() a second time MUST be a no-op (zero duplicate listeners)
    const countAfterFirst = docListeners.length;
    const searchCountAfterFirst = searchListeners.length;
    ctx.EngbotUI.install();
    assert.equal(docListeners.length, countAfterFirst, 'Repeated install() must not add duplicate document listeners');
    assert.equal(searchListeners.length, searchCountAfterFirst, 'Repeated install() must not duplicate search listeners');
    assert.equal(searchInput.dataset.engbotSearchBound, '1', 'searchInput must be marked engbotSearchBound=1 to coordinate with app.js');
    assert.equal(mobileSearch.dataset.engbotSearchBound, '1', 'mobileShelfSearch must be marked engbotSearchBound=1');

    // Typing in searchInput syncs mobileShelfSearch and delegates to debouncedRenderDigitalShelf
    searchInput.value = 'Origin';
    searchListeners[0].fn({ target: searchInput });
    assert.equal(mobileSearch.value, 'Origin');
    assert.deepEqual(searchCalls, ['Origin']);

    // Escape priority order: 1) readerOverflowMenu -> 2) tocDrawer -> 3) mobileNavDrawer -> 4) eg2DocModal
    const keydownHandler = docListeners.find((l) => l.ev === 'keydown').fn;
    const fireEsc = () => {
        let prevented = false;
        let stopped = false;
        keydownHandler({ key: 'Escape', preventDefault: () => { prevented = true; }, stopPropagation: () => { stopped = true; } });
        return { prevented, stopped };
    };

    let res = fireEsc();
    assert.equal(overflowClosed, 1);
    assert.equal(tocClosed, 0);
    assert.equal(res.prevented && res.stopped, true, 'Closing overflow menu must stopPropagation so Reader stays open');

    res = fireEsc();
    assert.equal(tocClosed, 1);
    assert.equal(mobileNavClosed, 0);
    assert.equal(res.stopped, true);

    res = fireEsc();
    assert.equal(mobileNavClosed, 1);
    assert.equal(eg2Closed, 0);

    res = fireEsc();
    assert.equal(eg2Closed, 1);
    assert.deepEqual(focusLog, ['btnReaderOverflow', 'tocBtn', 'openMenuBtn']);
});

test('pwa-install.js handles SW updatefound/controllerchange without reload loops, respects active audio/reader, and cleans up timers/listeners', async () => {
    function bootPwaSw({
        hadController = true,
        engaged = false,
        lastReloadAt = 0,
        standalone = false,
        userAgent = 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/128.0.0.0 Mobile Safari/537.36',
    } = {}) {
        const winListeners = {};
        const docListeners = new Map();
        const swListeners = {};
        const regListeners = {};
        const skippedWorkers = [];
        const sessionMap = new Map();
        if (lastReloadAt) sessionMap.set('engbot_sw_last_reload', String(lastReloadAt));
        const localMap = new Map();
        const attrs = new Map();
        let reloadCount = 0;
        let updateCalls = 0;
        let clearedTimers = 0;
        let appendedNodes = [];
        let removedNodes = [];

        const reg = {
            waiting: null,
            installing: null,
            update: () => { updateCalls++; return Promise.resolve(); },
            addEventListener: (ev, fn) => { regListeners[ev] = fn; },
        };

        const swContainer = {
            controller: hadController ? { state: 'activated' } : null,
            register: () => Promise.resolve(reg),
            addEventListener: (ev, fn) => { swListeners[ev] = fn; },
        };

        const win = {
            navigator: { userAgent, platform: 'Linux armv8l', maxTouchPoints: 5, standalone, serviceWorker: swContainer },
            location: { hostname: 'devsura3939.github.io', reload: () => { reloadCount++; } },
            isSecureContext: true,
            matchMedia: (q) => ({
                matches: q.includes('standalone') ? standalone : q.includes('pointer: coarse'),
                addEventListener: () => {},
            }),
            addEventListener: (ev, fn) => { winListeners[ev] = fn; },
        };

        const makeEl = (tag) => {
            const clickFns = [];
            const el = {
                tagName: tag.toUpperCase(),
                id: '',
                innerHTML: '',
                parentNode: null,
                attrs: {},
                setAttribute: (k, v) => { el.attrs[k] = v; },
                addEventListener: (ev, fn) => { if (ev === 'click') clickFns.push(fn); },
                _click: (target) => clickFns.forEach((fn) => fn({ target })),
            };
            return el;
        };

        const body = {
            appendChild: (node) => { node.parentNode = body; appendedNodes.push(node); },
            removeChild: (node) => { node.parentNode = null; removedNodes.push(node); },
        };

        const doc = {
            visibilityState: 'visible',
            documentElement: {
                lang: 'en',
                setAttribute: (k, v) => attrs.set(k, v),
                removeAttribute: (k) => attrs.delete(k),
            },
            head: { appendChild: () => {} },
            body,
            getElementById: (id) => appendedNodes.find((n) => n.id === id && n.parentNode) || null,
            createElement: (tag) => makeEl(tag),
            querySelector: (sel) => (engaged && sel.includes('modal-overlay') ? { id: 'readerView' } : null),
            querySelectorAll: () => [],
            addEventListener: (ev, fn) => {
                if (!docListeners.has(ev)) docListeners.set(ev, new Set());
                docListeners.get(ev).add(fn);
            },
            removeEventListener: (ev, fn) => {
                docListeners.get(ev)?.delete(fn);
            },
        };

        const timers = [];
        const ctx = vm.createContext({
            window: win,
            navigator: win.navigator,
            location: win.location,
            document: doc,
            localStorage: {
                getItem: (k) => (localMap.has(k) ? localMap.get(k) : null),
                setItem: (k, v) => localMap.set(k, String(v)),
            },
            sessionStorage: {
                getItem: (k) => (sessionMap.has(k) ? sessionMap.get(k) : null),
                setItem: (k, v) => sessionMap.set(k, String(v)),
            },
            setTimeout: (fn) => { const id = timers.length + 1; timers.push(fn); return id; },
            clearTimeout: () => { clearedTimers++; },
        });
        vm.runInContext(pwaJs, ctx);
        return {
            win, doc, reg, winListeners, docListeners, swListeners, regListeners,
            skippedWorkers, timers, appendedNodes, removedNodes,
            getReloadCount: () => reloadCount,
            getUpdateCalls: () => updateCalls,
            getClearedTimers: () => clearedTimers,
        };
    }

    // 1. First-ever SW claim (hadController = false) MUST NOT trigger a surprise reload
    const fresh = bootPwaSw({ hadController: false });
    fresh.winListeners.load();
    await Promise.resolve();
    fresh.swListeners.controllerchange();
    assert.equal(fresh.getReloadCount(), 0, 'First-ever SW claim must never reload the page');

    // 2. Subsequent SW upgrade (r48 -> r49) while idle triggers exactly ONE reload (no loop on second controllerchange)
    const idleUpgrade = bootPwaSw({ hadController: true, engaged: false });
    idleUpgrade.winListeners.load();
    await Promise.resolve();
    let nwStateFn;
    let skipMsg = null;
    idleUpgrade.reg.installing = {
        state: 'installing',
        addEventListener: (ev, fn) => { if (ev === 'statechange') nwStateFn = fn; },
        postMessage: (m) => { skipMsg = m; },
    };
    idleUpgrade.regListeners.updatefound();
    idleUpgrade.reg.installing.state = 'installed';
    nwStateFn();
    assert.equal(skipMsg, 'SKIP_WAITING', 'New installed SW must receive SKIP_WAITING');
    idleUpgrade.swListeners.controllerchange();
    idleUpgrade.swListeners.controllerchange(); // second rapid fire must be ignored
    assert.equal(idleUpgrade.getReloadCount(), 1, 'SW upgrade while idle must reload exactly once');

    // 3. Reload cooldown prevents infinite reload loop if controllerchange fires again within 30s
    const cooledDown = bootPwaSw({ hadController: true, engaged: false, lastReloadAt: Date.now() - 2000 });
    cooledDown.winListeners.load();
    await Promise.resolve();
    cooledDown.swListeners.controllerchange();
    assert.equal(cooledDown.getReloadCount(), 0, 'Recent reload within 30s cooldown must NOT auto-reload loop');
    assert.ok(cooledDown.appendedNodes.some((n) => n.id === 'engbotUpdateBanner'), 'Cooldown fallback must show manual Refresh banner');

    // 4. Engaged user (active Reader or playing audio) gets non-intrusive Update Banner instead of abrupt reload; Escape cleans up listener
    const readingUpgrade = bootPwaSw({ hadController: true, engaged: true });
    readingUpgrade.winListeners.load();
    await Promise.resolve();
    readingUpgrade.swListeners.controllerchange();
    assert.equal(readingUpgrade.getReloadCount(), 0, 'Active reader/audio session must NOT be abruptly reloaded');
    const updateBanner = readingUpgrade.appendedNodes.find((n) => n.id === 'engbotUpdateBanner');
    assert.ok(updateBanner, 'Update banner must appear when user is actively reading/listening');
    assert.equal(readingUpgrade.docListeners.get('keydown').size, 1);
    for (const fn of [...readingUpgrade.docListeners.get('keydown')]) fn({ key: 'Escape' });
    assert.equal(readingUpgrade.docListeners.get('keydown').size, 0, 'Dismissing update banner via Escape must remove keydown listener');

    // 5. beforeinstallprompt timer cleanup + nested child click delegation via closest('[data-act]')
    const mobile = bootPwaSw({ hadController: true, engaged: false });
    let promptCalled = 0;
    mobile.winListeners.beforeinstallprompt({
        preventDefault: () => {},
        prompt: () => { promptCalled++; },
        userChoice: Promise.resolve({ outcome: 'accepted' }),
    });
    assert.equal(mobile.timers.length, 1);
    mobile.timers[0](); // fire install banner timer
    const installBanner = mobile.appendedNodes.find((n) => n.id === 'engbotInstallBanner');
    assert.ok(installBanner, 'Install banner should appear on Android phone');
    // Simulate clicking a child <span> inside the Install button
    installBanner._click({ closest: (sel) => (sel === '[data-act]' ? { getAttribute: () => 'install' } : null) });
    assert.equal(promptCalled, 1, 'Clicking child node inside button must still trigger install()');
    assert.equal(mobile.docListeners.get('keydown').size, 0, 'Removing install banner must clean up Escape listener');
});
