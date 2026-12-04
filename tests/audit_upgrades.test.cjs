'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const BookStructure = require(path.join(ROOT, 'static', 'book-structure.js'));

test('BookStructure decodes legacy Georgian AcadNusx fonts into UTF-8 Mkhedruli', () => {
    assert.equal(BookStructure.isAcadNusxFont('AcadNusx'), true);
    assert.equal(BookStructure.isAcadNusxFont('LitNusx-Regular'), true);
    assert.equal(BookStructure.isAcadNusxFont('Georgia'), false);

    assert.equal(
        BookStructure.decodeAcadNusx('saqarTvelo da vefxistyaosani — Cemi Jurnali, Zveli Wuri'),
        'საქართველო და ვეფხისტყაოსანი — ჩემი ჟურნალი, ძველი ჭური'
    );

    const rendered = BookStructure.pageLines({
        styles: { g_d0_f1: { fontFamily: 'AcadNusx' }, g_d0_f2: { fontFamily: 'Helvetica' } },
        items: [
            { str: 'qarTuli wigni', fontName: 'g_d0_f1', transform: [12, 0, 0, 12, 50, 700], width: 80 },
            { str: 'English Note', fontName: 'g_d0_f2', transform: [12, 0, 0, 12, 50, 660], width: 80 },
        ],
    });
    assert.match(rendered, /ქართული წიგნი/);
    assert.match(rendered, /English Note/);
});

test('index.html boot diet, sleep timer, reader overflow menu, Catch Me Up modal & dialog a11y', () => {
    const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');

    // Boot speed: no blocking lucide or pdf.js/jszip/html2pdf script tags in <head>
    assert.equal(html.includes('unpkg.com/lucide@latest'), false, 'Dead Lucide CDN script must be removed');
    assert.equal(html.includes('window.EngbotLazy'), true, 'On-demand EngbotLazy loader must be present');
    assert.match(html, /media="print" onload="this\.media='all'"/, 'Reader serif fonts must be non-render-blocking');

    // Phase 4 UI controls
    assert.equal(html.includes('id="btnDockSleepTimer"'), true);
    assert.equal(html.includes('id="btnDockSleepTimerMobile"'), true);
    assert.equal(html.includes('id="btnReaderOverflow"'), true);
    assert.equal(html.includes('id="readerOverflowMenu"'), true);
    assert.equal(html.includes('id="catchMeUpModal"'), true);

    // Accessibility dialog roles on modals
    assert.match(html, /id="voiceModal"[^>]*role="dialog"[^>]*aria-modal="true"/);
    assert.match(html, /id="uploadModal"[^>]*role="dialog"[^>]*aria-modal="true"/);
    assert.match(html, /id="catchMeUpModal"[^>]*role="dialog"[^>]*aria-modal="true"/);
});

test('supabase-store exports paginated chapter fetchers and book glossary sync', () => {
    const src = fs.readFileSync(path.join(ROOT, 'static', 'supabase-store.js'), 'utf8');
    assert.match(src, /async function fetchChaptersPaginated\(/);
    assert.match(src, /async function fetchBookChapters\(/);
    assert.match(src, /async function syncBookGlossary\(/);
    assert.match(src, /fetchChaptersPaginated:\s*fetchChaptersPaginated/);
    assert.match(src, /syncBookGlossary:\s*syncBookGlossary/);
});

test('Home book cards expose always-visible AI Recap button and language-aware Server LLM popup', () => {
    const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
    const appSrc = fs.readFileSync(path.join(ROOT, 'static', 'app.js'), 'utf8');
    const cssSrc = fs.readFileSync(path.join(ROOT, 'static', 'studio-ui.css'), 'utf8');

    // Book card recap button
    assert.match(appSrc, /class="studio-recap-btn" data-action="recap"/);
    assert.match(appSrc, /card\.querySelector\('\[data-action="recap"\]'\)\.onclick/);
    assert.match(cssSrc, /\.studio-book \.studio-recap-btn\s*\{/);

    // Modal controls & strict language helpers + Cloud-first priority + SSE streaming + Key Ideas
    assert.equal(html.includes('id="btnRecapLangEn"'), true);
    assert.equal(html.includes('id="btnRecapLangKa"'), true);
    assert.equal(html.includes('id="btnRecapModeStory"'), true);
    assert.equal(html.includes('id="btnRecapModeIdeas"'), true);
    assert.equal(html.includes('id="btnCatchMeUpRefresh"'), true);
    assert.match(appSrc, /function resolveBookRecapLanguage\(/);
    assert.match(appSrc, /function callCloudRecapWithPriority\(/);
    assert.match(appSrc, /function snapExcerptToSentences\(/);
    assert.match(appSrc, /\/api\/book\/recap\/stream/);
    assert.match(appSrc, /\/api\/book\/recap/);
});

test('Admin-only AI Engine Switcher is strictly hidden for regular users and dynamically lists active providers for admin', () => {
    const vm = require('node:vm');
    const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
    const appSrc = fs.readFileSync(path.join(ROOT, 'static', 'app.js'), 'utf8');
    const scannerSrc = fs.readFileSync(path.join(ROOT, 'static', 'scanner.js'), 'utf8');

    // Every admin AI bar/panel in index.html must carry data-admin-only and hidden
    for (const id of ['adminRecapAiBar', 'adminUploadOcrAiBar', 'adminAiRouterPanel']) {
        const re = new RegExp(`id="${id}"[^>]*data-admin-only[^>]*\\bhidden\\b`);
        assert.match(html, re, `${id} must carry data-admin-only and hidden`);
    }
    assert.equal(html.includes('id="adminRecapAiSelect"'), true);
    assert.equal(html.includes('id="adminTranslateAiSelect"'), true);
    assert.equal(html.includes('id="adminRepairAiSelect"'), true);
    assert.equal(html.includes('id="adminUploadOcrAiSelect"'), true);
    assert.match(scannerSrc, /adminScanAiBar/);
    assert.match(scannerSrc, /isCurrentUserAdmin/);

    // Evaluate isCurrentUserAdmin + EngbotAdminAiRoute in isolated VM
    const startIdx = appSrc.indexOf('function isCurrentUserAdmin()');
    const endIdx = appSrc.indexOf('function updateAuthUI()');
    assert.ok(startIdx >= 0 && endIdx > startIdx, 'Expected EngbotAdminAiRoute block before updateAuthUI');

    const storage = {};
    const ctx = {
        currentUser: { id: 'u1', email: 'regular.user@example.com', role: 'admin' },
        verifiedAuthUserId: 'u1',
        geminiApiKey: 'AIzaTestKey',
        groqApiKey: 'gsk_test',
        openRouterApiKey: '',
        mistralApiKey: '',
        customProviderUrl: '',
        localStorage: {
            getItem: k => (Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null),
            setItem: (k, v) => { storage[k] = String(v); },
        },
        window: {
            EngbotLmStudio: { enabled: () => false, settings: () => ({ model: '' }) },
        },
        document: { querySelectorAll: () => [], getElementById: () => null },
        location: { hostname: 'devsura3939.github.io', protocol: 'https:' },
    };
    vm.createContext(ctx);
    vm.runInContext(appSrc.slice(startIdx, endIdx), ctx);
    const router = ctx.window.EngbotAdminAiRoute;

    // 1. Regular user (even with spoofed role:'admin') cannot activate or read overrides
    assert.equal(ctx.isCurrentUserAdmin(), false);
    router.set('recap', 'server:model:qwen3.5:4b');
    assert.equal(router.get('recap').id, 'auto');

    // 2. Verified admin (ananiadevsurashvili@gmail.com) gets dynamic active-only options
    ctx.currentUser = { id: 'adm1', email: 'ananiadevsurashvili@gmail.com' };
    ctx.verifiedAuthUserId = 'adm1';
    assert.equal(ctx.isCurrentUserAdmin(), true);
    router._setServerStatusForTest({
        geminiConfigured: false,
        installedModels: ['qwen3.5:4b', 'kona2-small-3.8B:latest'],
        loadedModels: ['qwen3.5:4b', 'kona2-small-3.8B:latest'],
        visionModel: 'qwen3.5:4b',
    });

    const recapOpts = router.getOptions('recap').map(o => o.value);
    assert.ok(recapOpts.includes('auto'));
    assert.ok(recapOpts.includes('cloud:gemini'), 'Gemini active via key');
    assert.ok(recapOpts.includes('cloud:groq'), 'Groq active via key');
    assert.ok(!recapOpts.includes('cloud:openrouter'), 'Unconfigured OpenRouter must not appear');
    assert.ok(!recapOpts.includes('local:lmstudio'), 'Inactive LM Studio must not appear');
    assert.ok(recapOpts.includes('server:auto'));
    assert.ok(recapOpts.includes('server:model:qwen3.5:4b'));
    assert.ok(recapOpts.includes('server:model:kona2-small-3.8B:latest'));

    // Enabling LM Studio dynamically adds it to options
    ctx.window.EngbotLmStudio = { enabled: () => true, settings: () => ({ model: 'qwen2.5-14b' }) };
    const withLm = router.getOptions('recap').map(o => o.value);
    assert.ok(withLm.includes('local:lmstudio'));

    // OCR options include server Vision qwen3.5:4b and exclude text-only Groq
    const ocrOpts = router.getOptions('ocr').map(o => o.value);
    assert.ok(ocrOpts.includes('server:vision:qwen3.5:4b'));
    assert.ok(ocrOpts.includes('server:tesseract'));
    assert.ok(!ocrOpts.includes('cloud:groq'));

    // Selecting server model persists and parses cleanly for admin
    router.set('recap', 'server:model:qwen3.5:4b');
    assert.deepEqual({ ...router.get('recap') }, {
        id: 'server:model:qwen3.5:4b',
        kind: 'server',
        provider: 'model',
        model: 'qwen3.5:4b',
    });
});
