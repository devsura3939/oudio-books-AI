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
