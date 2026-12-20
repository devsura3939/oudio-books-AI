const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const appSource = fs.readFileSync(path.join(ROOT, 'static', 'app.js'), 'utf8');
const narration = require(path.join(ROOT, 'static', 'narration.js'));
const core = require(path.join(ROOT, 'static', 'engine-core.js'));

function extractSlice(startMarker, endMarker) {
    const start = appSource.indexOf(startMarker);
    assert.ok(start >= 0, `Missing start marker: ${startMarker}`);
    const end = appSource.indexOf(endMarker, start);
    assert.ok(end > start, `Missing end marker: ${endMarker}`);
    return appSource.slice(start, end);
}

test('ENGBOT_VOICES exposes all 6 distinct Georgian personas and 5 English Multilingual HD Neural voices', () => {
    const voicesSlice = extractSlice('const ENGBOT_VOICES = [', 'function updateVoiceModalHintText(');
    const ctx = vm.createContext({
        localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
        readerActive: false,
        readerBook: null,
        currentBook: null,
        activeBookVoiceChoice: '',
    });
    vm.runInContext(voicesSlice + '\nthis.ENGBOT_VOICES = ENGBOT_VOICES; this.engbotVoice = engbotVoice;', ctx);

    const kaPresets = ['ka-male', 'ka-actor', 'ka-classic', 'ka-female', 'ka-soft', 'ka-modern'];
    const kaVoices = kaPresets.map(id => ctx.engbotVoice(id));
    assert.ok(kaVoices.every(Boolean), 'All 6 Georgian presets must exist in ENGBOT_VOICES');

    // Distinct prosody across the 3 male voices and 3 female voices (matching backend PRESET_DEFAULT_PROSODY)
    const malePairs = ['ka-male', 'ka-actor', 'ka-classic'].map(id => {
        const v = ctx.engbotVoice(id);
        return `${v.rate}:${v.pitch}`;
    });
    assert.equal(new Set(malePairs).size, 3, `3 Georgian male presets must have distinct prosody: ${malePairs}`);

    const femalePairs = ['ka-female', 'ka-soft', 'ka-modern'].map(id => {
        const v = ctx.engbotVoice(id);
        return `${v.rate}:${v.pitch}`;
    });
    assert.equal(new Set(femalePairs).size, 3, `3 Georgian female presets must have distinct prosody: ${femalePairs}`);

    assert.equal(ctx.engbotVoice('ka-male').rate, -5);
    assert.equal(ctx.engbotVoice('ka-male').pitch, -2);
    assert.equal(ctx.engbotVoice('ka-actor').rate, 3);
    assert.equal(ctx.engbotVoice('ka-actor').pitch, 3);
    assert.equal(ctx.engbotVoice('ka-classic').rate, -10);
    assert.equal(ctx.engbotVoice('ka-classic').pitch, -5);
    assert.equal(ctx.engbotVoice('ka-female').rate, -3);
    assert.equal(ctx.engbotVoice('ka-female').pitch, -1);
    assert.equal(ctx.engbotVoice('ka-soft').rate, -9);
    assert.equal(ctx.engbotVoice('ka-soft').pitch, -4);
    assert.equal(ctx.engbotVoice('ka-modern').rate, 4);
    assert.equal(ctx.engbotVoice('ka-modern').pitch, 4);

    // Verify verified HD English lineup (en-US-AndrewNeural + 4 live-verified Multilingual HD Neural voices)
    assert.ok(ctx.engbotVoice('en-us-andrew').edgeVoice.includes('en-US-AndrewNeural'));
    assert.ok(ctx.engbotVoice('multi-puck').edgeVoice.includes('en-US-AndrewNeural'));
    assert.ok(ctx.engbotVoice('en-us-ava').edgeVoice.includes('en-US-AvaMultilingualNeural'));
    assert.ok(ctx.engbotVoice('en-us-brian').edgeVoice.includes('en-US-BrianMultilingualNeural'));
    assert.ok(ctx.engbotVoice('en-us-emma').edgeVoice.includes('en-US-EmmaMultilingualNeural'));
    assert.ok(ctx.engbotVoice('en-au-william').edgeVoice.includes('en-AU-WilliamMultilingualNeural'));
});

test('Switching across all 6 Georgian voices persists exact preset, clears stale caches, and sends exact preset to /api/tts', async () => {
    const store = new Map();
    const localStorageMock = {
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)),
        removeItem: (k) => store.delete(k),
    };

    const bookSettingsSlice = extractSlice('let readerTheme =', 'window.applyBookSettings = applyBookSettings;');
    const prosodySlice = extractSlice('function detectSentenceType(', '// ── Advanced Georgian Grammar');
    const voiceSlice = extractSlice('let _voiceModalNarratorPicked = false;', 'function openCurrentBookInReader()');
    const gatewaySlice = extractSlice('const georgianAudioPrefetchCache = new Map();', 'function prefetchNextNeuralSentence(');

    const postedPayloads = [];
    const savedIdbKeys = [];
    const revokedUrls = [];
    let blobSeq = 0;

    const voiceSelect = {
        value: 'preset:ka-male',
        options: ['ka-male', 'ka-actor', 'ka-classic', 'ka-female', 'ka-soft', 'ka-modern'].map(id => ({ value: 'preset:' + id })),
        querySelector: (sel) => {
            const m = sel.match(/option\[value="([^"]+)"\]/);
            return m && voiceSelect.options.some(o => o.value === m[1]) ? { value: m[1] } : null;
        },
        innerHTML: '',
        appendChild: () => {},
    };

    const ctx = vm.createContext({
        localStorage: localStorageMock,
        CSS: { escape: (s) => s },
        EngbotCore: core,
        URL: {
            createObjectURL: () => `blob:test-${++blobSeq}`,
            revokeObjectURL: (u) => revokedUrls.push(u),
        },
        Blob,
        inspectAudioSpeechBounds: () => Promise.resolve(null),
        Audio: class FakeAudio {
            constructor(src = '') { this.src = src; this.paused = false; }
            pause() { this.paused = true; }
            load() {}
            play() { return Promise.resolve(); }
            setAttribute() {}
        },
        window: {
            EngbotNarration: narration,
            speechSynthesis: { getVoices: () => [], cancel: () => {} },
            EngbotProviders: {
                request: async (_url, opts) => {
                    postedPayloads.push(JSON.parse(opts.body));
                    return { ok: true, status: 200, blob: async () => new Blob(['mp3']) };
                },
            },
            LUMINA_RUNTIME_CONFIG: null,
        },
        document: {
            hidden: false,
            getElementById: () => null,
            createElement: () => ({ style: {}, appendChild: () => {} }),
        },
        DOM: {
            voiceModalSelect: voiceSelect,
            voiceModalHint: { textContent: '' },
            topVoiceBadge: { textContent: '' },
        },
        _isStaticHost: false,
        narrationGeneration: 0,
        currentSpeechToken: 1,
        sentenceQueue: ['გამარჯობა, მსოფლიო.'],
        currentSentenceIndex: 0,
        currentPlayingChapterId: 1,
        currentLang: 'ka',
        readerLang: 'ka',
        readerMode: 'dual',
        readerFontSize: 19,
        readerActive: false,
        readerBook: null,
        currentBook: {
            id: 'ka-book-1',
            lang: 'ka',
            chapters: [{ id: 1, title: 'თავი 1', text: 'გამარჯობა, მსოფლიო.', text_ka: 'გამარჯობა, მსოფლიო.' }],
        },
        selectedVoiceURI: '',
        currentGlobalSpeed: 1.0,
        currentPitch: 1.0,
        isPlaying: false,
        isPaused: true,
        isAudioMuted: false,
        currentAudioVolume: 1.0,
        elevenLabsEnabled: false,
        elevenLabsApiKey: '',
        elevenSpeechBuffer: new Map(),
        getCurrentUserId: () => 'u1',
        getActiveUserEmail: () => '',
        bookHasGeorgian: () => true,
        verbalizeGeorgianTextForTTS: (t) => t,
        verbalizeEnglishTextForTTS: (t) => t,
        getAudioFromPersistentCache: async () => null,
        saveAudioToPersistentCache: (k) => savedIdbKeys.push(k),
        applyAudioPlaybackRate: () => {},
        stopCurrentSpeechAudio: () => {},
        speakCurrentSentence: () => {},
        updateLangToggleUI: () => {},
        updateReaderLangUI: () => {},
        showToast: () => {},
        closeModal: () => {},
    });

    vm.runInContext(
        bookSettingsSlice +
        '\n' + prosodySlice +
        '\n' + voiceSlice +
        '\n' + gatewaySlice +
        '\nthis.georgianAudioPrefetchCache = georgianAudioPrefetchCache; this.gatewayTTSCache = gatewayTTSCache; this.getNarrationGen = () => narrationGeneration;',
        ctx
    );

    const allSix = ['ka-male', 'ka-actor', 'ka-classic', 'ka-female', 'ka-soft', 'ka-modern'];
    for (const preset of allSix) {
        // Seed stale prefetch buffer before each switch
        ctx.georgianAudioPrefetchCache.set(0, { pause() {}, src: 'blob:stale' });
        const genBefore = ctx.getNarrationGen();

        ctx.applyVoiceChoice('preset:' + preset, { fromUserSelect: true });

        assert.equal(ctx.selectedEngbotPreset('ka'), preset, `selectedEngbotPreset('ka') must switch to ${preset}`);
        assert.equal(ctx.gatewayPresetForLang('ka'), preset, `gatewayPresetForLang('ka') must switch to ${preset}`);
        assert.equal(localStorageMock.getItem('lumina_voice_preset_ka'), preset);
        assert.equal(ctx.georgianAudioPrefetchCache.size, 0, `Stale prefetch cache must clear on switch to ${preset}`);
        assert.equal(ctx.gatewayTTSCache.size, 0, `Stale gatewayTTSCache must clear on switch to ${preset}`);
        assert.ok(ctx.getNarrationGen() > genBefore, 'narrationGeneration must bump on voice switch');

        await ctx.fetchGatewaySpeechUrl('საქართველო მშვენიერია.', 'ka');
    }

    assert.equal(postedPayloads.length, 6);
    assert.deepEqual(postedPayloads.map(p => p.preset), allSix);
    // All 6 requests must have distinct rate/pitch signatures & v7| IndexedDB cache keys
    assert.equal(new Set(postedPayloads.map(p => `${p.voice}|${p.rate}|${p.pitch}`)).size, 6);
    assert.ok(savedIdbKeys.every(k => k.startsWith('v7|')), `Expected v7| cache keys, got: ${savedIdbKeys}`);
    assert.equal(new Set(savedIdbKeys).size, 6);

    // Preview button with NO args must preview the currently highlighted dropdown voice (e.g. ka-classic)
    postedPayloads.length = 0;
    voiceSelect.value = 'preset:ka-classic';
    await ctx.testGeorgianVoicePreview();
    assert.equal(postedPayloads.length, 1);
    assert.equal(postedPayloads[0].preset, 'ka-classic');
    assert.equal(postedPayloads[0].rate, '-10%');
    assert.equal(postedPayloads[0].pitch, '-5Hz');
});

test('speakFreeGeorgianNeural preserves exact preset (never collapses ka-actor/ka-classic to ka-male) and speakFreeNeural has no ReferenceError or falsy-zero bug', async () => {
    const voicesSlice = extractSlice('const ENGBOT_VOICES = [', 'function updateVoiceModalHintText(');
    const freeNeuralSlice = extractSlice('async function speakFreeNeural(', 'const ELEVEN_V3_STYLE_TAGS = {');

    const fetchCalls = [];
    const prefetchCalls = [];
    const ctx = vm.createContext({
        localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
        readerActive: false,
        readerBook: null,
        currentBook: null,
        activeBookVoiceChoice: 'preset:ka-classic',
        currentSpeechToken: 7,
        isPlaying: true,
        isPaused: false,
        isSpeakingLock: true,
        isAudioMuted: false,
        currentAudioVolume: 1.0,
        currentGlobalSpeed: 1.0,
        currentPitch: 1.0,
        currentElevenAudio: null,
        currentSentenceIndex: 0,
        utteranceTimeout: null,
        document: { hidden: false },
        window: { EngbotNarration: narration },
        Audio: class FakeAudio {
            constructor(src = '') { this.src = src; }
            play() { return Promise.resolve(); }
            setAttribute() {}
        },
        stopCurrentSpeechAudio: () => {},
        updatePlayerUIState: () => {},
        prefetchCacheTake: () => null,
        getMasterPlaybackAudio: () => null,
        applyAudioPlaybackRate: () => {},
        startBackgroundKeepAlive: () => {},
        requestScreenWakeLock: () => {},
        updateMediaSession: () => {},
        getAdaptivePrefetchCount: () => 2,
        prefetchNextNeuralSentence: (idx, voiceId, ratePct, pitchHz, lang) => {
            prefetchCalls.push({ idx, voiceId, ratePct, pitchHz, lang });
        },
        fetchNeuralSpeechAudioUrl: async (text, voiceId, ratePct, pitchHz, lang) => {
            fetchCalls.push({ text, voiceId, ratePct, pitchHz, lang });
            return 'https://example.test/audio.mp3';
        },
        speakStandardSentence: () => { throw new Error('Should NOT fall back to Web Speech!'); },
        console: { warn() {}, error(e) { throw new Error(`Unexpected error: ${e}`); } },
    });

    vm.runInContext(voicesSlice + '\n' + freeNeuralSlice, ctx);

    // 1. ka-classic must use -10% rate and -5Hz pitch, NOT ka-male (-5%, -2Hz)!
    await ctx.speakFreeGeorgianNeural('ეპიკური წინადადება.', 'ka-GE-GiorgiNeural - ka-GE (Male)', 'ka-classic');
    assert.equal(fetchCalls.length, 1);
    assert.equal(fetchCalls[0].ratePct, -10);
    assert.equal(fetchCalls[0].pitchHz, -5);
    assert.equal(prefetchCalls.length, 2, 'Prefetch must run cleanly without GATEWAY_PREFETCH_AHEAD ReferenceError');

    // 2. ka-modern must use +4% rate and +4Hz pitch, NOT ka-female (-3%, -1Hz)!
    fetchCalls.length = 0;
    await ctx.speakFreeGeorgianNeural('თანამედროვე წინადადება.', 'ka-GE-EkaNeural - ka-GE (Female)', 'ka-modern');
    assert.equal(fetchCalls.length, 1);
    assert.equal(fetchCalls[0].ratePct, 4);
    assert.equal(fetchCalls[0].pitchHz, 4);

    // 3. Explicit rateDelta=0, pitchDelta=0 must NOT be overwritten by preset non-zero defaults
    fetchCalls.length = 0;
    await ctx.speakFreeNeural('Zero delta check.', 'en', 'en-US-AndrewNeural - en-US (Male)', 0, 0, 'en-us-andrew');
    assert.equal(fetchCalls[0].ratePct, 0);
    assert.equal(fetchCalls[0].pitchHz, 0);
});

test('Natural prosody shaping & breathing pauses are expressive and strictly ordered without lag', () => {
    const prosodySlice = extractSlice('function detectSentenceType(', '// ── Advanced Georgian Grammar');
    const ctx = vm.createContext({ window: { EngbotNarration: narration } });
    vm.runInContext(prosodySlice, ctx);

    // Georgian prosody shaping
    const kaOut = ctx.applyGeorgianProsody('„გამარჯობა…“ — თქვა მან:დროა წავიდეთ[3].');
    assert.ok(!kaOut.includes('„') && !kaOut.includes('[3]'));
    assert.ok(kaOut.includes('...'));
    assert.ok(kaOut.includes('მან: დროა'));

    // English prosody shaping preserves quotes for dialogue inflection while smoothing dashes/asides/footnotes
    const enOut = ctx.applyEnglishProsody('"Wait," she said — looking back (just once) at the gate....[5]');
    assert.ok(enOut.includes('"Wait,"'));
    assert.ok(enOut.includes(', just once,'));
    assert.ok(!enOut.includes('[5]') && !enOut.includes('....'));

    // Natural breathing pauses strictly ordered and fast-scaled
    const cont = narration.pauseMs('in the middle');
    const comma = narration.pauseMs('after a pause,');
    const period = narration.pauseMs('Sentence complete.');
    const question = narration.pauseMs('Is that true?');
    const suspense = narration.pauseMs('Wait for it...');
    const para = narration.pauseMs('End of paragraph.\n\n');

    assert.ok(cont < comma && comma < period && period < question && question < suspense && suspense < para,
        `Expected strict pause ordering, got cont=${cont} comma=${comma} period=${period} q=${question} susp=${suspense} para=${para}`);
    assert.ok(narration.pauseMs('Sentence complete.', 1.5) < period);

    // Verify speakGatewayNeural & speakFreeNeural no longer crush pauses to 8ms/25ms
    assert.ok(appSource.includes('const maxDelay = isParagraphEnd ? 110 : 50;'));
    assert.ok(!appSource.includes('const maxDelay = isParagraphEnd ? 25 : 8;'));
});
