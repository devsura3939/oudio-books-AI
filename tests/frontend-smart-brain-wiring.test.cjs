'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const appSource = fs.readFileSync(path.join(ROOT, 'static', 'app.js'), 'utf8');
const machineMod = require(path.join(ROOT, 'static', 'translation-machine.js'));
const kaLing = require(path.join(ROOT, 'static', 'georgian-linguistics.js'));
const enLing = require(path.join(ROOT, 'static', 'english-linguistics.js'));
const core = require(path.join(ROOT, 'static', 'engine-core.js'));

function extractFunctionSlice(source, fnHeader, nextHeader) {
    const start = source.indexOf(fnHeader);
    assert.ok(start >= 0, `Could not find ${fnHeader}`);
    const end = source.indexOf(nextHeader, start);
    assert.ok(end > start, `Could not find ${nextHeader} after ${fnHeader}`);
    return source.slice(start, end);
}

test('Cable 1: getPhaseTranslator wires diagnoseEnglishTranslation (en) AND scoreFluency (ka + en) into EngbotTranslationPhases.create', () => {
    const slice = extractFunctionSlice(appSource, 'function getPhaseTranslator() {', 'function translationMachine() {');
    let capturedConfig = null;
    const ctx = vm.createContext({
        window: {
            EngbotTranslationPhases: {
                create: (cfg) => { capturedConfig = cfg; return { translate: async () => '' }; }
            },
            EngbotAdminAiRoute: { get: () => ({ id: 'auto', kind: 'auto', provider: null }) },
            EngbotLmStudio: { available: () => false },
            EngbotEnglishLinguistics: enLing,
            scoreGeorgianFluency: kaLing.scoreGeorgianFluency,
        },
        localStorage: { getItem: () => 'ensemble' },
        getCurrentUserId: () => 'u1',
        getOptimalTranslationPipelineProfile: () => ({ hasLocal: false, hasRealCloud: true, concurrency: 2 }),
        phaseTranslator: null,
        phaseTranslatorOwner: null,
        phaseTranslatorPref: null,
        activeTranslationBook: { id: 'b1', glossary: [] },
        currentBook: null,
        activeChapterBriefObj: { domain: 'literary_narrative' },
        assessTranslation: core.assessTranslation,
        diagnoseGeorgianQuality: kaLing.diagnoseGeorgianQuality,
        scoreGeorgianFluency: kaLing.scoreGeorgianFluency,
        applyKaRuleEngine: (t) => t,
        deterministicTranslateChunk: async () => '',
        callCloudJSON: async () => null,
        isLocalSlow: () => false,
        recordLocalLatency: () => {},
        setTranslationStage: () => {},
        recordEngineUse: () => {},
        parseModelJSON: (x) => x,
    });
    vm.runInContext(slice + '\ngetPhaseTranslator();', ctx);

    assert.ok(capturedConfig, 'EngbotTranslationPhases.create must be invoked');
    assert.equal(typeof capturedConfig.diagnose, 'function');
    assert.equal(typeof capturedConfig.scoreFluency, 'function');

    // EN diagnose path routes to diagnoseEnglishTranslation
    const enDiag = capturedConfig.diagnose(
        'ნინო დილაუთენია მიადგა მცხეთას.',
        'Nino Dilautenia reached Mtskheti.',
        'en'
    );
    assert.equal(enDiag.needsRepair, true);
    assert.ok(enDiag.issues.length >= 2);

    // KA scoreFluency path routes to scoreGeorgianFluency
    const kaFl = capturedConfig.scoreFluency(
        'He must grow, I must disappear.',
        'ის უნდა გაიზარდოს, მე კი უნდა გავქრი.',
        'ka'
    );
    assert.equal(kaFl.metrics.aorist_after_unda_count, 1);
    assert.ok(kaFl.score < 90);

    // EN scoreFluency path routes to scoreEnglishFluency (including sentence-level gender!)
    const enFl = capturedConfig.scoreFluency(
        'ნინო დილაუთენია მიადგა მცხეთას, სული მოითქვა. თურმე ტაძარი მეფეს აუშენებია.',
        'Nino, at dawn, arrived in Mtskheta, calmed down, and he remembered his grandmother. The king built the cathedral.',
        'en'
    );
    assert.ok(enFl.metrics.gender_mismatch_count >= 2);
    assert.ok(enFl.score < 80);
});

test('Cable 2: finishMachineTranslation runs repairSourceAlignedGeorgian + elevateGeorgianNativeStyle (ka) and cleanKaToEnTranslation (en)', () => {
    const slice = extractFunctionSlice(appSource, 'function finishMachineTranslation(', 'async function translateChunkLocal(');
    const ctx = vm.createContext({
        EngbotCore: core,
        window: {
            elevateGeorgianNativeStyle: kaLing.elevateGeorgianNativeStyle,
            EngbotEnglishLinguistics: enLing,
        },
        activeChapterBriefObj: null,
        synthesizeGeorgianMorphology: (t) => t,
        repairSourceAlignedGeorgian: kaLing.repairSourceAlignedGeorgian,
        elevateGeorgianNativeStyle: kaLing.elevateGeorgianNativeStyle,
        applyKaRuleEngine: (t) => t,
        assessTranslation: core.assessTranslation,
    });
    vm.runInContext(slice, ctx);

    // KA path elevates analytical passive + pleonasm + animate ჰყავს + menial chores + უნდა+Optative
    const kaOut = ctx.finishMachineTranslation(
        'He must grow, I must disappear. Leo does their menial chores.',
        'ის უნდა გაიზარდოს, მე კი უნდა გავქრი. ლეო ასრულებს მათ ცუდ საქმეებს. წერილი დაწერილ იქნა და მას ორი შვილი აქვს.',
        'ka'
    );
    assert.ok(kaOut.includes('უნდა გავქრე'), `Expected optative fix: ${kaOut}`);
    assert.ok(kaOut.includes('შავ სამუშაოს'), `Expected menial chores elevation: ${kaOut}`);
    assert.ok(kaOut.includes('დაიწერა'), `Expected synthetic passive: ${kaOut}`);
    assert.ok(kaOut.includes('ორი შვილი ჰყავს'), `Expected animate ჰყავს: ${kaOut}`);

    // EN path cleans KA -> EN sentence-level gender, breath idiom, transliteration & paronyms
    const enOut = ctx.finishMachineTranslation(
        'ნინო დილაუთენია მიადგა მცხეთას, სული მოითქვა და ბებიას გაახსენდა. თურმე ტაძარი მეფეს აუშენებია.',
        'Nino Dilautenia reached Mtskheti, calmed down, and he remembered his grandmother. Apparently Queen Tamar built the cathedral.',
        'en'
    );
    assert.ok(!enOut.includes('Dilautenia'));
    assert.ok(enOut.includes('Mtskheta'));
    assert.ok(enOut.includes('caught her breath'));
    assert.ok(enOut.includes('she remembered her grandmother'));
    assert.ok(!enOut.includes('Queen Tamar'));
    assert.ok(enOut.toLowerCase().includes('the king'));
});

test('Cable 3 & 4: translateChunkLocal passes book_title, chapter_context, gemini_model, prev_en, prev_ka AND translation-machine forwards all fields to /api/server-translate', async () => {
    const slice = extractFunctionSlice(appSource, 'async function translateChunkLocal(', '// The local tier is the source of truth');
    let capturedOpts = null;
    const ctx = vm.createContext({
        translationRequestController: { signal: new AbortController().signal },
        activeTranslationBook: { id: 'book-42', title: 'The Servant as Leader', glossary: [{ en: 'Order', ka: 'ორდენი' }] },
        currentBook: null,
        activeChapterContextBrief: '[Chapter Context Brief]\nDomain: leadership\n[/Chapter Context Brief]',
        activeChapterBriefObj: { version: 'chapter-context-v1', domain: 'leadership_ethics_essay', book_title: 'The Servant as Leader' },
        geminiModel: 'gemini-2.5-pro',
        localStorage: { getItem: () => 'gemini-2.5-pro' },
        window: { EngbotAdminAiRoute: { get: () => ({ id: 'srv-nllb', kind: 'server', provider: 'hybrid_nllb_kona' }) } },
        detectTextLang: () => 'en',
        translationMachine: () => ({
            translate: async (clean, srcLang, tgtLang, sig, opts) => {
                capturedOpts = opts;
                return 'ლეო მიჰყვება ჯგუფს.';
            },
            failures: () => [],
        }),
        finishMachineTranslation: (_src, out) => out,
        recordEngineUse: () => {},
        lastTranslationFailure: '',
    });
    vm.runInContext(slice, ctx);

    const anchorBefore = '[Previous EN -> KA Anchor — reference only, do NOT translate or repeat]:\nEN: Leo vanished from the valley.\nKA: ლეო ხეობიდან გაუჩინარდა.';
    await ctx.translateChunkLocal('Leo accompanies the party.', 'ka', anchorBefore, 'The group fell apart.', '');

    assert.equal(capturedOpts.book_id, 'book-42');
    assert.equal(capturedOpts.book_title, 'The Servant as Leader');
    assert.deepEqual(capturedOpts.chapter_context, { version: 'chapter-context-v1', domain: 'leadership_ethics_essay', book_title: 'The Servant as Leader' });
    assert.equal(capturedOpts.gemini_model, 'gemini-2.5-pro');
    assert.equal(capturedOpts.prev_en, 'Leo vanished from the valley.');
    assert.equal(capturedOpts.prev_ka, 'ლეო ხეობიდან გაუჩინარდა.');
    assert.equal(capturedOpts.prefer_engine, 'hybrid_nllb_kona');

    // Now verify translation-machine.js forwards ALL fields to /api/server-translate AND preserves forceServer engine!
    let sentPayload = null;
    let sentHeaders = null;
    const prevWindow = global.window;
    global.window = {
        EngbotAdminAiRoute: { get: () => ({ id: 'srv-hybrid', kind: 'server', provider: 'hybrid_nllb_kona', model: null }) },
        EngbotEnglishLinguistics: enLing,
    };
    try {
        const tm = machineMod.create({
            server: '/api/server-translate',
            assess: core.assessTranslation,
            fetchImpl: async (_url, init) => {
                sentPayload = JSON.parse(init.body);
                sentHeaders = init.headers;
                return new Response(JSON.stringify({ success: true, engine: 'hybrid_nllb_kona', translated: 'ლეო მიჰყვება ჯგუფს.' }));
            },
        });
        const out = await tm.translate('Leo accompanies the party.', 'en', 'ka', undefined, {
            book_id: 'book-42',
            book_title: 'The Servant as Leader',
            chapter_context: { domain: 'leadership_ethics_essay' },
            full_chapter_sample: 'Leo accompanies the party as the servant.',
            prev_en: 'Leo vanished.',
            prev_ka: 'ლეო გაუჩინარდა.',
            gemini_model: 'gemini-2.5-pro',
        });
        assert.equal(out, 'ლეო მიჰყვება ჯგუფს.');
        assert.equal(sentPayload.book_title, 'The Servant as Leader');
        assert.deepEqual(sentPayload.chapter_context, { domain: 'leadership_ethics_essay' });
        assert.equal(sentPayload.full_chapter_sample, 'Leo accompanies the party as the servant.');
        assert.equal(sentPayload.prev_en, 'Leo vanished.');
        assert.equal(sentPayload.prev_ka, 'ლეო გაუჩინარდა.');
        assert.equal(sentPayload.gemini_model, 'gemini-2.5-pro');
        assert.equal(sentHeaders['X-Gemini-Model'], 'gemini-2.5-pro');
        // Line 141 bug fix: forceServer must NOT clobber hybrid_nllb_kona -> server_kona!
        assert.equal(sentPayload.force_server, true);
        assert.equal(sentPayload.prefer_engine, 'hybrid_nllb_kona');
    } finally {
        global.window = prevWindow;
    }
});

test('Cable 5: translation-machine accept() runs cleanKaToEnTranslation for KA -> EN AND preserves nllb / translategemma_hybrid under forceServer', async () => {
    const prevWindow = global.window;
    global.window = {
        EngbotAdminAiRoute: { get: () => ({ id: 'srv-tg', kind: 'server', provider: 'translategemma_hybrid', model: null }) },
        EngbotEnglishLinguistics: enLing,
    };
    try {
        let capturedEngine = null;
        const tm = machineMod.create({
            server: '/api/server-translate',
            assess: core.assessTranslation,
            fetchImpl: async (_url, init) => {
                capturedEngine = JSON.parse(init.body).prefer_engine;
                return new Response(JSON.stringify({
                    success: true,
                    engine: 'translategemma_hybrid',
                    translated: 'Nino Dilautenia arrived in Mtskheti, calmed down, and he remembered his grandmother. Apparently Queen Tamar built this cathedral.'
                }));
            },
        });
        const src = 'ნინო დილაუთენია მიადგა მცხეთას, სული მოითქვა და ბებიას მოყოლილი ამბავი გაახსენდა. თურმე ეს ტაძარი მეფეს აუშენებია.';
        const cleaned = await tm.translate(src, 'ka', 'en');
        assert.equal(capturedEngine, 'translategemma_hybrid');
        assert.ok(cleaned.includes('Mtskheta'));
        assert.ok(cleaned.includes('caught her breath'));
        assert.ok(cleaned.includes('she remembered her grandmother'));
        assert.ok(!cleaned.includes('Queen Tamar'));
        assert.ok(cleaned.toLowerCase().includes('the king'));
    } finally {
        global.window = prevWindow;
    }
});

test('JS elevateGeorgianNativeStyle achieves full parity: 20+ passives, pleonasms, human ვინც, animate ჰყავს, გახდა nominative, Hesse/Greenleaf fixes', () => {
    assert.equal(typeof kaLing.elevateGeorgianNativeStyle, 'function');

    const passivePairs = [
        ['აღმოჩენა გაკეთებულ იქნა.', 'აღმოჩენა გაკეთდა.'],
        ['დადგენილება მიღებულ იქნა.', 'დადგენილება მიიღეს.'],
        ['წიგნი შექმნილ იქნა.', 'წიგნი შეიქმნა.'],
        ['წერილი დაწერილ იქნა.', 'წერილი დაიწერა.'],
        ['სიმართლე ნათქვამ იქნა.', 'სიმართლე ითქვა.'],
        ['დავალება შესრულებულ იქნა.', 'დავალება შესრულდა.'],
        ['ღვაწლი აღიარებულ იქნა.', 'ღვაწლი აღიარეს.'],
        ['ნაშრომი გამოქვეყნებულ იქნა.', 'ნაშრომი გამოქვეყნდა.'],
        ['სკოლა დაფუძნებულ იქნა.', 'სკოლა დაფუძნდა.'],
        ['საკითხი გადაწყვეტილ იქნა.', 'საკითხი გადაწყდა.'],
        ['გეგმა განხორციელებულ იქნა.', 'გეგმა განხორციელდა.'],
        ['მიზეზი დადგენილ იქნა.', 'მიზეზი დადგინდა.'],
        ['ბრძანება დამტკიცებულ იქნა.', 'ბრძანება დამტკიცდა.'],
        ['სამუშაო დასრულებულ იქნა.', 'სამუშაო დასრულდა.'],
        ['წიგნი გადაცემულ იქნა.', 'წიგნი გადაეცა.'],
        ['მაცნე გაგზავნილ იქნა.', 'მაცნე გაიგზავნა.'],
        ['მეთოდი გამოყენებულ იქნა.', 'მეთოდი გამოიყენეს.'],
        ['სხდომა გადატანილ იქნას.', 'სხდომა გადაიტანონ.'],
        ['მშვიდობა შენარჩუნებულ იყოს.', 'მშვიდობა შენარჩუნდეს.'],
        ['ეს არ უნდა იქნას მიჩნეული.', 'ეს არ უნდა მიიჩნიონ.'],
    ];
    for (const [bad, good] of passivePairs) {
        assert.equal(kaLing.elevateGeorgianNativeStyle(bad), good);
    }

    // Pleonastic conjunctions & superlative
    assert.equal(kaLing.elevateGeorgianNativeStyle('თუმცა წვიმდა, მაგრამ წავედით.'), 'თუმცა წვიმდა, წავედით.');
    assert.equal(kaLing.elevateGeorgianNativeStyle('რადგან დრო ცოტაა, ამიტომ ვიჩქაროთ.'), 'რადგან დრო ცოტაა, ვიჩქაროთ.');
    assert.equal(kaLing.elevateGeorgianNativeStyle('ყველაზე უფრო მნიშვნელოვანი გზა.'), 'ყველაზე მნიშვნელოვანი გზა.');

    // Singular human nominative ', რომელიც ' -> ', ვინც ' (oblique & non-human untouched!)
    assert.equal(kaLing.elevateGeorgianNativeStyle('ადამიანი, რომელიც უსმენს, სწავლობს.'), 'ადამიანი, ვინც უსმენს, სწავლობს.');
    assert.equal(kaLing.elevateGeorgianNativeStyle('ადამიანი, რომელსაც ვესაუბრე, წავიდა.'), 'ადამიანი, რომელსაც ვესაუბრე, წავიდა.');
    assert.equal(kaLing.elevateGeorgianNativeStyle('წიგნი, რომელიც წავიკითხე, კარგია.'), 'წიგნი, რომელიც წავიკითხე, კარგია.');

    // Animate possession აქვს -> ჰყავს (and conjunction 'და' protected!)
    assert.equal(kaLing.elevateGeorgianNativeStyle('მას ორი შვილი აქვს და უმცროსი და აქვს.'), 'მას ორი შვილი ჰყავს და უმცროსი და ჰყავს.');
    assert.equal(kaLing.elevateGeorgianNativeStyle('მას სახლი აქვს და აქვს წიგნიც.'), 'მას სახლი აქვს და აქვს წიგნიც.');

    // Hesse / Vonnegut / Greenleaf grammar polish
    assert.equal(kaLing.elevateGeorgianNativeStyle('მას სურდა, სასულიერო პირად გამხდარიყო.'), 'მას სურდა, სასულიერო პირი გამხდარიყო.');
    assert.equal(kaLing.elevateGeorgianNativeStyle('გადასცით მას ეს წერილი.'), 'გადაეცით მას ეს წერილი.');
    assert.equal(kaLing.elevateGeorgianNativeStyle('ეს წიგნი არის მცდელობა ახსნას ლიდერობა.'), 'ეს წიგნი ცდილობს ახსნას ლიდერობა.');
    assert.equal(kaLing.elevateGeorgianNativeStyle('ლეო აკეთებს შავ საქმეებს.', 'Leo does their menial chores.'), 'ლეო აკეთებს შავ სამუშაოს.');
});

test('JS KA->EN parity: KA_PARONYM_LOCKS, sentence-level gender repair, სული მოითქვა, ნეტავ 1pl optative', () => {
    for (const lemma of ['კედარი', 'მეფე', 'ტყვე', 'მთავარი', 'ბრალი', 'მსახური', 'წყალი']) {
        assert.ok(enLing.KA_PARONYM_LOCKS[lemma], `JS missing KA_PARONYM_LOCKS.${lemma}`);
    }

    // Mixed single sentence guard
    const mixedSrc = 'ნინომ მეფეს შეხედა და მის სიტყვებს ყური დაუგდო.';
    const mixedEn = 'Nino looked at the king and listened closely to his words.';
    assert.equal(enLing.scoreEnglishFluency(mixedSrc, mixedEn).metrics.gender_mismatch_count, 0);
    assert.equal(enLing.cleanKaToEnTranslation(mixedSrc, mixedEn), mixedEn);

    // ნეტავ 1pl optative person flip
    assert.ok(
        enLing.cleanKaToEnTranslation('ნეტავ თავიდანვე გვეთქვა სიმართლე.', 'You would have told us the truth from the beginning.')
            .startsWith('If only we had told them')
    );
    assert.ok(
        enLing.cleanKaToEnTranslation('ნეტავ ადრევე გვცოდნოდა.', 'You would have known earlier.')
            .startsWith('If only we had known')
    );
    assert.ok(
        enLing.cleanKaToEnTranslation('ნეტავ სხვანაირად გვექნა.', 'You would have done it for us differently.')
            .startsWith('If only we had done')
    );
});

test('JS KA_EN_1 4-sentence cross-sentence + matrix-clause pro-drop gender carryover & semicolon normalization parity', () => {
    const src =
        'ნინო დილაუთენია მიადგა მცხეთას და სვეტიცხოვლის ეზოში შედგა. ' +
        'გრძელი გზით დაღლილმა წამით სული მოითქვა, ძველ ქვის კედლებს თვალი შეავლო და ბებიის მოყოლილი ამბავი გაახსენდა. ' +
        'ბებია ხშირად ეუბნებოდა, რომ თურმე ეს წმინდა ტაძარი მეფეს აუშენებია უძველესი კედრის ადგილას. ' +
        'ნინომ ბებიის სიტყვები გულთან ახლოს მიიტანა; იგი ჩუმად იდგა და ხეობას გადაჰყურებდა.';
    const rawGoogle =
        'Nino, at dawn, arrived in Mtskheta and stood in the courtyard of Svetitskhoveli. ' +
        "Tired of the long journey, he took a moment to catch her breath, looked at the old stone walls and remembered his grandmother's story. " +
        'His grandmother often told him that the king had built this holy temple on the site of an ancient cedar. ' +
        "Nino took her grandmother's words to heart; She stood silently looking out over the valley.";

    const flBefore = enLing.scoreEnglishFluency(src, rawGoogle);
    assert.equal(flBefore.metrics.gender_mismatch_count, 4);
    assert.ok(flBefore.score < 80);

    const cleaned = enLing.cleanKaToEnTranslation(src, rawGoogle);
    assert.ok(cleaned.includes('she took a moment to catch her breath'), cleaned);
    assert.ok(cleaned.includes("remembered her grandmother's story"), cleaned);
    assert.ok(cleaned.includes('Her grandmother often told her that the king had built this holy temple'), cleaned);
    assert.ok(cleaned.includes('; she stood silently'), cleaned);
    assert.ok(!cleaned.includes('; She '), cleaned);
    assert.ok(!cleaned.includes('His grandmother'), cleaned);
    assert.ok(!cleaned.includes('told him'), cleaned);

    const flAfter = enLing.scoreEnglishFluency(src, cleaned);
    assert.equal(flAfter.metrics.gender_mismatch_count, 0);
    assert.equal(flAfter.score, 100);

    // Mixed single-clause guard must remain untouched
    const mixedSrc = 'ნინომ მეფეს შეხედა და მის სიტყვებს ყური დაუგდო.';
    const mixedEn = 'Nino looked at the king and listened to his words.';
    assert.equal(enLing.scoreEnglishFluency(mixedSrc, mixedEn).metrics.gender_mismatch_count, 0);
    assert.equal(enLing.cleanKaToEnTranslation(mixedSrc, mixedEn), mixedEn);
});
