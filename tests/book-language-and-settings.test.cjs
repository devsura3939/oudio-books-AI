const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const core = require(path.join(ROOT, 'static', 'engine-core.js'));
const appSource = fs.readFileSync(path.join(ROOT, 'static', 'app.js'), 'utf8');

function extractSlice(startMarker, endMarker) {
    const start = appSource.indexOf(startMarker);
    assert.ok(start >= 0, `Missing marker: ${startMarker}`);
    const end = appSource.indexOf(endMarker, start);
    assert.ok(end > start, `Missing end marker: ${endMarker}`);
    return appSource.slice(start, end);
}

test('detectBookLanguageFromPages classifies English book with Georgian imprint/cover noise as EN', () => {
    const georgianImprint = 'გამომცემლობა თბილისი სპეციალური ინგლისური გამოცემა ყველა უფლება დაცულია საქართველოში და მის ფარგლებს გარეთ. '.repeat(3);
    const englishPage = 'Chapter One. The morning light poured across the quiet library table as Elena opened the leather notebook and began reading every line carefully. '.repeat(6);
    const pages = [{ index: 1, text: georgianImprint }, ...Array.from({ length: 15 }, (_, i) => ({ index: i + 2, text: englishPage }))];
    assert.equal(core.detectBookLanguageFromPages(pages), 'en');
    assert.equal(core.bookSourceLanguage({ lang: 'ka', chapters: pages }), 'en');
});

test('detectBookLanguageFromPages classifies genuine Georgian book as KA', () => {
    const kaPage = 'თავი პირველი. დილის ნისლი ნელა იფანტებოდა მთების თავზე და ქალაქის ქუჩებში მშვიდი სიჩუმე სუფევდა. '.repeat(6);
    const pages = [{ index: 1, text: 'ISBN 978-0-123456-78-9' }, ...Array.from({ length: 8 }, (_, i) => ({ index: i + 2, text: kaPage }))];
    assert.equal(core.detectBookLanguageFromPages(pages), 'ka');
});

test('per-book settings isolate voice, language, speed, pitch, and reader appearance across books', () => {
    const store = new Map();
    const localStorageMock = {
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)),
        removeItem: (k) => store.delete(k),
    };

    const helperBlock = extractSlice('let readerTheme =', 'window.applyBookSettings = applyBookSettings;');
    const bookHasKaBlock = extractSlice('function bookHasGeorgian(book)', 'function notifyNeedsTranslation()');

    const ctx = vm.createContext({
        localStorage: localStorageMock,
        window: { speechSynthesis: { getVoices: () => [] } },
        document: { getElementById: () => null },
        CSS: { escape: (s) => s },
        EngbotCore: core,
        DOM: {},
        currentLang: 'en',
        readerLang: 'en',
        readerMode: 'dual',
        readerFontSize: 19,
        readerActive: false,
        readerBook: null,
        currentBook: null,
        selectedVoiceURI: '',
        currentGlobalSpeed: 1.0,
        currentPitch: 1.0,
        getCurrentUserId: () => 'user-1',
        engbotVoice: (id) => ({
            'en-gb-male': { id: 'en-gb-male', lang: 'en' },
            'en-us-aria': { id: 'en-us-aria', lang: 'en' },
            'ka-male': { id: 'ka-male', lang: 'ka' },
            'ka-female': { id: 'ka-female', lang: 'ka' },
            'multi-puck': { id: 'multi-puck', lang: 'multi' },
        }[id] || null),
        updateLangToggleUI: () => {},
        updateReaderLangUI: () => {},
    });

    vm.runInContext(
        helperBlock +
        '\nwindow.applyBookSettings = applyBookSettings;\n' +
        bookHasKaBlock +
        '\nfunction __snapshot() { return { currentLang, readerLang, voiceChoice: getCurrentVoiceChoice(), selectedVoiceURI, currentGlobalSpeed, currentPitch, readerTheme, readerFontSize, readerFontFamily, readerMode, readerEyeComfort }; }',
        ctx
    );

    const kaBook = {
        id: 'book_ka_1',
        lang: 'ka',
        chapters: [{ id: 1, title: 'თავი 1', text: 'ქართული წიგნის ტექსტი მოგზაურობის და მეგობრობის შესახებ.', text_ka: 'ქართული წიგნის ტექსტი მოგზაურობის და მეგობრობის შესახებ.' }],
    };
    const enBook = {
        id: 'book_en_2',
        lang: 'ka', // Simulate previously mislabeled English book with a stray Georgian letter
        translatedLangs: ['ka'],
        chapters: [{ id: 1, title: 'Chapter 1', text: 'This is a long English novel chapter about architecture and history with one stray Georgian letter ა inside.' }],
    };

    // 1. Open Georgian book and customize all its settings
    ctx.currentBook = kaBook;
    ctx.applyBookSettings(kaBook);
    let snap = ctx.__snapshot();
    assert.equal(snap.currentLang, 'ka');
    assert.equal(snap.voiceChoice, 'preset:ka-male');
    assert.equal(snap.currentGlobalSpeed, 1.0);
    assert.equal(snap.readerFontFamily, 'font-georgian-serif');

    ctx.saveBookSettings(kaBook, {
        lang: 'ka',
        voiceChoice: 'preset:ka-female',
        voicePresetKa: 'ka-female',
        speed: 1.45,
        pitch: 1.2,
        readerTheme: 'mocha',
        readerFontSize: 25,
        readerFontFamily: 'font-georgian-sans',
        readerMode: 'scroll',
        eyeComfort: true,
    });

    // 2. Open brand-new English book (even with stale KA metadata and 1 stray Georgian letter):
    //    must heal to EN and start with clean English defaults, zero bleed from kaBook!
    assert.equal(ctx.getBookPrimaryLanguage(enBook), 'en');
    assert.equal(ctx.bookHasGeorgian(enBook), false);
    assert.equal(ctx.healBookLanguageMetadata(enBook), true);
    assert.equal(enBook.lang, 'en');
    assert.deepEqual(enBook.translatedLangs, []);

    ctx.currentBook = enBook;
    ctx.applyBookSettings(enBook);
    snap = ctx.__snapshot();
    assert.equal(snap.currentLang, 'en');
    assert.equal(snap.readerLang, 'en');
    assert.equal(snap.voiceChoice, 'preset:en-gb-male');
    assert.equal(snap.selectedVoiceURI, '');
    assert.equal(snap.currentGlobalSpeed, 1.0);
    assert.equal(snap.currentPitch, 1.0);
    assert.equal(snap.readerTheme, 'sepia');
    assert.equal(snap.readerFontSize, 19);
    assert.equal(snap.readerFontFamily, 'font-serif-book');
    assert.equal(snap.readerMode, 'dual');
    assert.equal(snap.readerEyeComfort, false);

    // 3. Switch back to Georgian book: restores its own customized settings!
    ctx.currentBook = kaBook;
    ctx.applyBookSettings(kaBook);
    snap = ctx.__snapshot();
    assert.equal(snap.currentLang, 'ka');
    assert.equal(snap.voiceChoice, 'preset:ka-female');
    assert.equal(snap.currentGlobalSpeed, 1.45);
    assert.equal(snap.currentPitch, 1.2);
    assert.equal(snap.readerTheme, 'mocha');
    assert.equal(snap.readerFontSize, 25);
    assert.equal(snap.readerFontFamily, 'font-georgian-sans');
    assert.equal(snap.readerMode, 'scroll');
    assert.equal(snap.readerEyeComfort, true);
});
