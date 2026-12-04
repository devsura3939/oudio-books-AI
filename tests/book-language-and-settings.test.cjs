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

test('British English narrator stays locked to EN across chapter transitions even on bilingual books', async () => {
    const store = new Map();
    const localStorageMock = {
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)),
        removeItem: (k) => store.delete(k),
    };

    const helperBlock = extractSlice('let readerTheme =', 'window.applyBookSettings = applyBookSettings;');
    const bookHasKaBlock = extractSlice('function bookHasGeorgian(book)', 'function notifyNeedsTranslation()');
    const steppersBlock = extractSlice('function playPrevChapter(', '// ── Player Rewind & Forward Helpers');
    const playChapterBlock = extractSlice('async function playChapterAudio(', 'let _lastPlayPauseToggle = 0;');

    const spokenLog = [];
    const ctx = vm.createContext({
        localStorage: localStorageMock,
        window: { speechSynthesis: { getVoices: () => [] } },
        document: { getElementById: () => null },
        CSS: { escape: (s) => s },
        EngbotCore: core,
        DOM: {
            playerDock: { classList: { remove: () => {}, add: () => {} } },
            dockCover: { classList: { remove: () => {}, add: () => {} }, src: '' },
            dockTitle: { textContent: '' },
            dockSubtitle: { textContent: '' },
            playerTotalTime: { textContent: '' },
            playerCurrentTime: { textContent: '' },
            playerProgressBar: { style: { width: '' } },
        },
        currentLang: 'en',
        readerLang: 'en',
        readerMode: 'dual',
        readerFontSize: 19,
        readerActive: false,
        readerBook: null,
        currentBook: null,
        currentPlayingChapterId: null,
        selectedVoiceURI: '',
        currentGlobalSpeed: 1.0,
        currentPitch: 1.0,
        isPlaying: false,
        isPaused: false,
        isUserManuallyNavigating: false,
        sentenceQueue: [],
        currentSentenceIndex: 0,
        secondsElapsed: 0,
        getCurrentUserId: () => 'user-1',
        engbotVoice: (id) => ({
            'en-gb-male': { id: 'en-gb-male', lang: 'en', edgeVoice: 'en-GB-RyanNeural' },
            'ka-male': { id: 'ka-male', lang: 'ka', edgeVoice: 'ka-GE-GiorgiNeural' },
        }[id] || null),
        updateLangToggleUI: () => {},
        updateReaderLangUI: () => {},
        stopSpeech: () => {},
        stopCurrentSpeechAudio: () => {},
        stopTimer: () => {},
        startTimer: () => {},
        startBackgroundKeepAlive: () => {},
        requestScreenWakeLock: () => {},
        updateMediaSession: () => {},
        renderChaptersList: () => {},
        saveActiveSession: () => {},
        formatTime: (s) => String(s),
        prepareChapterSentences: (raw, lang) => [{ text: `${lang}:${raw}`, globalIndex: 0, isParaBreak: true }],
        speakCurrentSentence: () => {
            spokenLog.push({
                chapterId: ctx.currentPlayingChapterId,
                lang: ctx.currentLang,
                text: ctx.sentenceQueue[0],
                voice: ctx.getCurrentVoiceChoice(),
            });
        },
    });

    vm.runInContext(
        helperBlock +
        '\nwindow.applyBookSettings = applyBookSettings;\n' +
        bookHasKaBlock + '\n' +
        steppersBlock + '\n' +
        playChapterBlock + '\n',
        ctx
    );

    // Bilingual book: English source + full Georgian translation attached
    const bilingualBook = {
        id: 'book_bilingual_1',
        lang: 'en',
        translatedLangs: ['ka'],
        chapters: [
            { id: 1, title: 'Chapter 1', text: 'The train departed London at dawn.', text_ka: 'მატარებელი ლონდონიდან გამთენიისას გავიდა.' },
            { id: 2, title: 'Chapter 2', text: 'Rain tapped gently against the glass.', text_ka: 'წვიმა ნაზად აკაკუნებდა მინაზე.' },
        ],
    };

    ctx.currentBook = bilingualBook;
    ctx.applyBookSettings(bilingualBook);
    ctx.saveBookSettings(bilingualBook, { lang: 'en', voiceChoice: 'preset:en-gb-male', voicePresetEn: 'en-gb-male' });
    ctx.applyBookSettings(bilingualBook);

    // Play Chapter 1 in English British narrator
    await ctx.playChapterAudio(1, 0, true);
    assert.equal(spokenLog.length, 1);
    assert.equal(spokenLog[0].chapterId, 1);
    assert.equal(spokenLog[0].lang, 'en');
    assert.equal(spokenLog[0].voice, 'preset:en-gb-male');
    assert.ok(spokenLog[0].text.startsWith('en:The train departed London'));

    // Chapter 1 ends -> seamlessly advances to Chapter 2: MUST stay English + British narrator!
    ctx.playNextChapter(true);
    await new Promise(r => setTimeout(r, 10));
    assert.equal(spokenLog.length, 2);
    assert.equal(spokenLog[1].chapterId, 2);
    assert.equal(spokenLog[1].lang, 'en');
    assert.equal(spokenLog[1].voice, 'preset:en-gb-male');
    assert.ok(spokenLog[1].text.startsWith('en:Rain tapped gently'));
});

test('PWA install prompt is strictly phone-only (never shown on PC browsers)', () => {
    const pwaSource = fs.readFileSync(path.join(ROOT, 'static', 'pwa-install.js'), 'utf8');

    function bootPwa({ userAgent, platform = 'Win32', maxTouchPoints = 0, coarse = false }) {
        const listeners = {};
        const attrs = new Map();
        let bannerAppended = false;
        const win = {
            navigator: { userAgent, platform, maxTouchPoints, standalone: false },
            location: { hostname: 'devsura3939.github.io' },
            isSecureContext: true,
            matchMedia: (q) => ({ matches: q.includes('pointer: coarse') ? coarse : false }),
            addEventListener: (ev, fn) => { listeners[ev] = fn; },
        };
        const ctx = vm.createContext({
            window: win,
            navigator: win.navigator,
            location: win.location,
            localStorage: { getItem: () => null, setItem: () => {} },
            document: {
                documentElement: {
                    lang: 'en',
                    setAttribute: (k, v) => attrs.set(k, v),
                    removeAttribute: (k) => attrs.delete(k),
                },
                head: { appendChild: () => {} },
                body: { appendChild: () => { bannerAppended = true; } },
                getElementById: () => null,
                createElement: () => ({ setAttribute: () => {}, addEventListener: () => {}, innerHTML: '' }),
            },
            setTimeout: (fn) => { fn(); return 1; },
        });
        vm.runInContext(pwaSource, ctx);
        return { win, listeners, attrs, wasBannerAppended: () => bannerAppended };
    }

    // 1. Windows PC Chrome: beforeinstallprompt MUST NOT trigger installability or banner
    const pc = bootPwa({
        userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36',
        platform: 'Win32',
        coarse: false,
    });
    assert.equal(pc.win.EngBotPWA.isPhoneBrowser(), false);
    let prevented = false;
    pc.listeners.beforeinstallprompt({ preventDefault: () => { prevented = true; }, prompt: () => {} });
    assert.equal(prevented, true);
    assert.equal(pc.win.EngBotPWA.canInstall(), false);
    assert.equal(pc.attrs.has('data-pwa-installable'), false);
    assert.equal(pc.wasBannerAppended(), false);

    // 2. macOS Desktop Chrome: also blocked
    const mac = bootPwa({
        userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36',
        platform: 'MacIntel',
        maxTouchPoints: 0,
        coarse: false,
    });
    assert.equal(mac.win.EngBotPWA.isPhoneBrowser(), false);
    mac.listeners.beforeinstallprompt({ preventDefault: () => {}, prompt: () => {} });
    assert.equal(mac.win.EngBotPWA.canInstall(), false);
    assert.equal(mac.wasBannerAppended(), false);

    // 3. Android Phone Chrome: MUST allow 1-tap install and show banner
    const android = bootPwa({
        userAgent: 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Mobile Safari/537.36',
        platform: 'Linux armv8l',
        maxTouchPoints: 5,
        coarse: true,
    });
    assert.equal(android.win.EngBotPWA.isPhoneBrowser(), true);
    android.listeners.beforeinstallprompt({ preventDefault: () => {}, prompt: () => {}, userChoice: Promise.resolve({ outcome: 'accepted' }) });
    assert.equal(android.win.EngBotPWA.canInstall(), true);
    assert.equal(android.attrs.get('data-pwa-installable'), '1');
    assert.equal(android.wasBannerAppended(), true);

    // 4. iPhone Safari: MUST allow 2-tap Add to Home Screen guide
    const iphone = bootPwa({
        userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1',
        platform: 'iPhone',
        maxTouchPoints: 5,
        coarse: true,
    });
    assert.equal(iphone.win.EngBotPWA.isPhoneBrowser(), true);
    assert.equal(iphone.win.EngBotPWA.canInstall(), true);
});
