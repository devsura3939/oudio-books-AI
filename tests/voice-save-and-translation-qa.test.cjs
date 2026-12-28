const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const htmlSource = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
const appSource = fs.readFileSync(path.join(ROOT, 'static', 'app.js'), 'utf8');
const core = require(path.join(ROOT, 'static', 'engine-core.js'));
const phases = require(path.join(ROOT, 'static', 'translation-phases.js'));
const geoLing = require(path.join(ROOT, 'static', 'georgian-linguistics.js'));

test('Voice modal Save & Apply button is wired to saveAndApplyVoiceModalSettings and speakCurrentSentence respects device voices', () => {
    assert.ok(
        htmlSource.includes('id="btnSaveVoiceModal" onclick="saveAndApplyVoiceModalSettings()"'),
        'voiceModal Save & Apply Settings button must call saveAndApplyVoiceModalSettings()'
    );
    assert.ok(
        appSource.includes('else if (gatewayTTSAvailable && !isDeviceVoice)'),
        'speakCurrentSentence must respect device voices even when gatewayTTSAvailable is true'
    );
    assert.ok(
        appSource.includes('narrationGeneration++;') && appSource.includes('gatewayPrefetchInFlight.clear();'),
        'clearNarrationBuffers must bump narrationGeneration and clear in-flight prefetches'
    );
});

test('saveAndApplyVoiceModalSettings persists chosen narrator, disables ElevenLabs override, flushes buffers, and restarts playback', () => {
    const store = new Map();
    const localStorageMock = {
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)),
        removeItem: (k) => store.delete(k),
    };

    const bookSettingsSlice = appSource.slice(
        appSource.indexOf('let readerTheme ='),
        appSource.indexOf('window.applyBookSettings = applyBookSettings;')
    );
    const voiceSlice = appSource.slice(
        appSource.indexOf('let _voiceModalNarratorPicked = false;'),
        appSource.indexOf('function updateTopVoiceBadge()')
    );

    const makeClassList = (initial = []) => {
        const set = new Set(initial);
        return {
            add: (...c) => c.forEach(x => set.add(x)),
            remove: (...c) => c.forEach(x => set.delete(x)),
            contains: (c) => set.has(c),
        };
    };

    const voiceSelect = {
        value: 'preset:en-gb-female',
        options: [{ value: 'preset:en-gb-male' }, { value: 'preset:en-gb-female' }, { value: 'preset:ka-female' }],
        querySelector: (sel) => {
            const m = sel.match(/option\[value="([^"]+)"\]/);
            return m && voiceSelect.options.some(o => o.value === m[1]) ? { value: m[1] } : null;
        },
        innerHTML: '',
        appendChild: () => {},
    };
    const elToggle = { checked: true };
    const elKeyInput = { value: 'sk_test_1234567890abcdef1234567890abcdef' };
    const elVoiceSelect = { value: '21m00Tcm4TlvDq8ikWAM', selectedOptions: [{ textContent: 'Rachel (Warm & Natural Female)' }] };
    const elVoiceSelectKa = { value: 'JBFqnCBsd6RMkjVDRZzb', selectedOptions: [{ textContent: 'George (Classic)' }] };
    const elKeySection = { classList: makeClassList([]) };
    const speedSlider = { value: '1.15' };
    const pitchSlider = { value: '2' };
    const pitchVal = { textContent: '0' };
    const voiceHint = { textContent: '' };

    const events = { clearedBuffers: 0, stoppedAudio: 0, spokeCurrent: 0, closedModal: '', toasts: [], setSpeeds: [] };

    const ctx = vm.createContext({
        localStorage: localStorageMock,
        window: { speechSynthesis: { getVoices: () => [], cancel: () => {} }, LuminaStore: null },
        document: {
            getElementById: (id) => ({
                voiceModal: { classList: makeClassList(['active']) },
                elevenLabsToggle: elToggle,
                elevenLabsApiKey: elKeyInput,
                elevenLabsVoiceSelect: elVoiceSelect,
                elevenLabsVoiceSelectKa: elVoiceSelectKa,
                elevenLabsCustomVoiceIdKa: { value: '', classList: makeClassList(['hidden']) },
                voiceModalSelect: voiceSelect,
                modalSpeedSlider: speedSlider,
                modalPitchSlider: pitchSlider,
            }[id] || null),
            createElement: () => ({ style: {}, appendChild: () => {} }),
        },
        CSS: { escape: (s) => s },
        EngbotCore: core,
        DOM: {
            voiceModalSelect: voiceSelect,
            voiceModalHint: voiceHint,
            elevenLabsToggle: elToggle,
            elevenLabsKeySection: elKeySection,
            elevenLabsApiKey: elKeyInput,
            elevenLabsVoiceSelect: elVoiceSelect,
            elevenLabsVoiceSelectKa: elVoiceSelectKa,
            modalSpeedSlider: speedSlider,
            modalPitchSlider: pitchSlider,
            modalPitchVal: pitchVal,
        },
        currentLang: 'en',
        readerLang: 'en',
        readerMode: 'dual',
        readerFontSize: 19,
        readerActive: false,
        readerBook: null,
        currentBook: {
            id: 'book-voice-test',
            lang: 'en',
            chapters: [{ id: 1, title: 'Ch 1', text: 'The quick brown fox jumped over the sleeping dog.' }],
        },
        selectedVoiceURI: '',
        currentGlobalSpeed: 1.0,
        currentPitch: 1.0,
        isPlaying: true,
        isPaused: false,
        elevenLabsEnabled: true,
        elevenLabsApiKey: 'sk_test_1234567890abcdef1234567890abcdef',
        elevenLabsVoiceId: 'pNInz6obpgDQGcFmaJgB',
        elevenLabsVoiceIdKa: 'nPczCjzI2devNBz1zQrb',
        getCurrentUserId: () => 'user-42',
        getActiveUserEmail: () => 'reader@example.com',
        getAccountSettingsStorageKey: (email) => `acc:${email}`,
        getCurrentAccountSettings: () => ({}),
        bookHasGeorgian: () => false,
        setGlobalSpeed: (s) => { events.setSpeeds.push(s); ctx.currentGlobalSpeed = s; },
        clearNarrationBuffers: () => { events.clearedBuffers++; },
        stopCurrentSpeechAudio: () => { events.stoppedAudio++; },
        speakCurrentSentence: () => { events.spokeCurrent++; },
        updateTopVoiceBadge: () => {},
        updateLangToggleUI: () => {},
        updateReaderLangUI: () => {},
        fetchElevenLabsUserVoices: () => {},
        showToast: (m) => { events.toasts.push(m); },
        closeModal: (id) => { events.closedModal = id; },
    });

    vm.runInContext(
        bookSettingsSlice +
        '\nwindow.applyBookSettings = applyBookSettings;\n' +
        voiceSlice +
        '\nfunction __setPicked(v) { _voiceModalNarratorPicked = v; }',
        ctx
    );

    // Case 1: User picked a narrator (Amelia) in #voiceModalSelect while ElevenLabs was ON, then clicked Save & Apply
    ctx.__setPicked(true);
    ctx.saveAndApplyVoiceModalSettings();

    assert.equal(ctx.elevenLabsEnabled, false, 'Picking an EngBot narrator must turn off ElevenLabs override');
    assert.equal(localStorageMock.getItem('lumina_voice_preset_en'), 'en-gb-female', 'Must save preferred EN voice globally');
    assert.equal(ctx.loadBookSettings(ctx.currentBook).voicePresetEn, 'en-gb-female', 'Must save voice on active book');
    assert.equal(ctx.getCurrentVoiceChoice(), 'preset:en-gb-female', 'Active voice choice must switch to en-gb-female');
    assert.ok(events.clearedBuffers >= 1, 'Must flush stale narration buffers');
    assert.equal(events.stoppedAudio, 1, 'Must stop active audio to switch voice immediately');
    assert.equal(events.spokeCurrent, 1, 'Must immediately re-speak current sentence in new voice');
    assert.equal(events.closedModal, 'voiceModal', 'Must close voiceModal after saving');

    // Case 2: New English book opened later inherits user's saved global voice preference
    const newBook = { id: 'book-brand-new', lang: 'en', chapters: [{ id: 1, text: 'A brand new English novel chapter.' }] };
    assert.equal(ctx.getDefaultBookSettings(newBook).voicePresetEn, 'en-gb-female');

    // Case 3: User toggles ElevenLabs ON, picks Rachel, and clicks bottom Save & Apply Settings
    elToggle.checked = true;
    ctx.__setPicked(false);
    events.spokeCurrent = 0;
    events.clearedBuffers = 0;
    ctx.saveAndApplyVoiceModalSettings();
    assert.equal(ctx.elevenLabsEnabled, true, 'ElevenLabs must stay enabled when user saves ElevenLabs settings');
    assert.equal(ctx.elevenLabsVoiceId, '21m00Tcm4TlvDq8ikWAM', 'ElevenLabs English voice must save via bottom button');
    assert.equal(ctx.elevenLabsVoiceIdKa, 'JBFqnCBsd6RMkjVDRZzb', 'ElevenLabs Georgian voice must save via bottom button');
    assert.ok(events.clearedBuffers >= 1, 'ElevenLabs save must flush buffers');
    assert.equal(events.spokeCurrent, 1, 'ElevenLabs save must restart live playback');

    // Case 4: onvoiceschanged firing while #voiceModal is open must NOT clobber user's dropdown selection
    voiceSelect.value = 'preset:ka-female';
    ctx.populateVoiceList({ fromVoicesChanged: true });
    assert.equal(voiceSelect.value, 'preset:ka-female', 'onvoiceschanged must preserve open modal selection');
});

test('Georgian deterministic cleaners preserve paragraphs, digits, Roman numerals, and valid Georgian phrases without corruption', () => {
    // 1. Multi-paragraph + digits preservation
    const multiPara = 'პირველი აბზაცი შეიცავს 3.14 რიცხვს და 2 საათი გავიდა.\n\nმეორე აბზაცი ასევე გრძელდება თავი I ნაწილში.';
    const cleaned = geoLing.correctGeorgianMorphology(multiPara, { preserveDigits: true });
    assert.ok(cleaned.includes('\n\n'), 'Paragraph breaks must NEVER be collapsed');
    assert.ok(cleaned.includes('3.14'), 'Decimal digits must stay intact when preserveDigits=true');
    assert.ok(cleaned.includes('2 საათი'), 'Small digits must stay intact when preserveDigits=true');
    assert.ok(cleaned.includes('თავი I'), 'Roman numeral I must never become "მე"');

    // 2. Numeral plural guard & 2nd-person experiencer & *მცხვა typo fix
    assert.ok(geoLing.correctGeorgianMorphology('ორი უფლების დაცვა.', { preserveDigits: true }).includes('ორი უფლების'));
    assert.equal(geoLing.correctGeorgianMorphology('მე სიცხე ვარ.'), 'მცხელა.');
    assert.equal(geoLing.correctGeorgianMorphology('შენ შიმშილი ხარ.'), 'გშია.');

    // 3. Synthesize morphology must NOT corrupt nominative -მა nouns, -მ conjunctions, ქვეყანაზე, or -ი stem names/loanwords
    const intactPhrases = [
        'დიდი პრობლემა და ახალი სისტემა.',
        'ცივი წვიმა და მშვიდი ხმა.',
        'საკუთარი ძმა და დიდი თემა.',
        'ეს დიდი რომ იყო, ვიცოდი.',
        'ქვეყანაზე და ქვეყნის ისტორია.',
        'გიორგიზე და ტაქსიში ვისაუბრეთ.',
        'ქალბატონი რამფორდი მოვიდა.',
    ];
    for (const phrase of intactPhrases) {
        const out = geoLing.synthesizeGeorgianMorphology(phrase);
        assert.equal(out, phrase, `Must not corrupt valid Georgian phrase: "${phrase}" -> "${out}"`);
    }
});

test('EngbotCore.assessTranslation rejects Cyrillic leaks and partial English+Georgian hybrids', () => {
    const src = 'He studied metaphysics and epistemology for many years.';
    assert.equal(core.assessTranslation(src, 'He studied მეტაფიზიკა and ეპისტემოლოგია.', 'ka').ok, false);
    assert.equal(core.assessTranslation(src, 'მან შეისწავლა მეტაფიზიკა და философия მრავალი წელი.', 'ka').reason, 'foreign_script_leak');
    assert.equal(core.assessTranslation(src, 'მან მრავალი წელი შეისწავლა მეტაფიზიკა და ეპისტემოლოგია.', 'ka').ok, true);
});

test('diagnoseGeorgianQuality flags real word/grammar/leakage/glossary errors and approves clean literary Georgian', () => {
    const src = 'In 1999, Peter said he had two loyal dogs. Do not leave the big city because he loves it.';
    const glossary = [{ en: 'Peter', ka: 'პიტერი' }];

    // Broken draft with multiple real mistakes
    const badDraft = '1998 წელს კაცმა თქვა, რომ მას აქვს ორი ძაღლები. არ წახვიდე დიდი ქალაქში because ის უყვარს.';
    const badDiag = geoLing.diagnoseGeorgianQuality(src, badDraft, glossary);
    assert.equal(badDiag.needsRepair, true);
    assert.ok(badDiag.score < 50, `Expected low score for broken draft, got ${badDiag.score}`);
    const rules = new Set(badDiag.issues.map(i => i.rule));
    assert.ok(rules.has('missing_number'), 'Should detect missing year 1999');
    assert.ok(rules.has('numeral_plural'), 'Should detect ორი ძაღლები');
    assert.ok(rules.has('prohibitive_ar'), 'Should detect არ წახვიდე');
    assert.ok(rules.has('oblique_adj_i'), 'Should detect დიდი ქალაქში');
    assert.ok(rules.has('english_word_leak'), 'Should detect leaked "because"');
    assert.ok(rules.has('nominative_experiencer'), 'Should detect ის უყვარს');
    assert.ok(rules.has('glossary_drift'), 'Should detect missing glossary name პიტერი');

    // Clean literary Georgian draft
    const goodDraft = '1999 წელს პიტერმა თქვა, რომ ორი ერთგული ძაღლი ჰყავდა. ნუ წახვალ დიდ ქალაქში, რადგან მას ის უყვარს.';
    // Note: "მას ის უყვარს" has "ის უყვარს" adjacent; idiomatic Georgian drops redundant "ის":
    const idiomaticDraft = '1999 წელს პიტერმა თქვა, რომ ორი ერთგული ძაღლი ჰყავდა. ნუ წახვალ დიდ ქალაქში, რადგან მას უყვარს იგი.';
    const goodDiag = geoLing.diagnoseGeorgianQuality(src, idiomaticDraft, glossary);
    assert.equal(goodDiag.needsRepair, false, `Clean Georgian should not need repair: ${JSON.stringify(goodDiag.issues)}`);
    assert.equal(goodDiag.score, 100);
});

test('EngbotTranslationPhases runs targeted AI proofread repair when diagnose flags defects and accepts only strictly better output', async () => {
    const source = 'In 1999, he said he had two dogs. Do not leave.';
    const flawedDraft = '1999 წელს მან თქვა, რომ მას აქვს ორი ძაღლები. არ წახვიდე.';
    const repairedDraft = '1999 წელს მან თქვა, რომ ორი ძაღლი ჰყავდა. ნუ წახვალ.';

    const stages = [];
    let cloudCalls = 0;
    const engine = phases.create({
        machine: async () => flawedDraft,
        localAvailable: () => false,
        cloudAvailable: () => true,
        assess: core.assessTranslation,
        diagnose: (src, out, tgt, gloss) => geoLing.diagnoseGeorgianQuality(src, out, gloss),
        onStage: (s) => stages.push(s),
        aiFirst: true,
        cloud: async (prompt) => {
            cloudCalls++;
            if (prompt.includes('Re-check the Georgian draft')) {
                return { paragraphs: [{ id: 0, text: repairedDraft }], uncertain: false };
            }
            return { paragraphs: [{ id: 0, text: flawedDraft }], uncertain: false };
        },
        maxCloudCalls: 100,
    });

    const finalOut = await engine.translate(source, 'ka');
    assert.equal(finalOut, repairedDraft, 'Phase translator must automatically repair flagged Georgian defects before returning');
    assert.equal(cloudCalls, 2, 'Should run initial draft + 1 targeted proofread repair');
    assert.ok(stages.some(s => s.includes('AI Proofread · Verified & Repaired')));
});

test('verifyAndRepairChapterBeforeFinish deduplicates boundary sentences and repairs flagged chapter chunks before completion', async () => {
    const source = appSource.replace(/\r\n/g, '\n');
    const start = source.indexOf('function isGeorgianProofreadImprovement(');
    const end = source.indexOf('if (typeof window !== \'undefined\') {\n    window.verifyAndRepairChapterBeforeFinish', start);
    assert.ok(start >= 0 && end > start, 'Chapter proofreader fixture has valid boundaries');
    const helperSlice = source.slice(start, end);

    let aiCalls = 0;
    const ctx = vm.createContext({
        AbortController,
        AbortSignal,
        setTimeout,
        clearTimeout,
        EngbotCore: core,
        DOM: { wbSentenceCounter: { textContent: '' }, wbLiveGeorgian: { textContent: '' } },
        window: { EngbotLmStudio: { enabled: () => false } },
        assessTranslation: core.assessTranslation,
        diagnoseGeorgianQuality: geoLing.diagnoseGeorgianQuality,
        extractTranslation: (v) => String(v || '').trim(),
        textHasMarkupLeak: (s) => /<\/?[a-z]+>/i.test(String(s || '')),
        aiTranslationAvailable: () => true,
        getBookGlossaryBlock: () => '',
        getKaRepairRules: () => '',
        applyKaRuleEngine: (t) => t,
        setTranslationStage: () => {},
        georgianQaStats: { checked: 0, violations: 0, repaired: 0 },
        cancelTranslationFlag: false,
        callGeminiJSON: async () => {
            aiCalls++;
            return { translation: 'მას ორი ერთგული ძაღლი ჰყავდა. ნუ წახვალ დიდ ქალაქში.' };
        },
    });
    vm.runInContext(helperSlice, ctx);

    const chunks = [
        'The morning sun rose quietly over the river valley. The old bell rang across the town.',
        'He had two loyal dogs. Do not leave the big city.',
    ];
    const outputs = [
        'დილის მზე მდინარის ხეობაზე მშვიდად ამოვიდა. ძველი ზარი მთელ ქალაქში გაისმა.',
        'ძველი ზარი მთელ ქალაქში გაისმა. მას აქვს ორი ძაღლები. არ წახვიდე დიდი ქალაქში.',
    ];
    const job = { telemetry: {} };
    const res = await ctx.verifyAndRepairChapterBeforeFinish(chunks, outputs, 'ka', { glossary: [] }, job, null);

    assert.equal(aiCalls, 1, 'Must invoke AI proofreader on flagged chunk');
    assert.equal(res.repaired, 1, 'Must repair the flagged chunk');
    assert.ok(res.issuesFixed >= 2, 'Must count both boundary dedupe and QA repairs');
    assert.equal(res.outputs[1], 'მას ორი ერთგული ძაღლი ჰყავდა. ნუ წახვალ დიდ ქალაქში.');
    assert.equal(job.telemetry.qaRepaired, 1);
});
