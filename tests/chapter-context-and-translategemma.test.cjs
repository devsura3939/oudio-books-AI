const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const ctxEngine = require('../static/chapter-context.js');
const phases = require('../static/translation-phases.js');
const core = require('../static/engine-core.js');
const ka = require('../static/georgian-linguistics.js');

const EXPECTED_35_POLYSEMES = [
    'bank', 'order', 'league', 'speaker', 'spring', 'vessel', 'sentence', 'watch',
    'passage', 'court', 'charge', 'grave', 'arms', 'spirit', 'figure', 'party',
    'cell', 'plant', 'suit', 'capital', 'bar', 'seal', 'current', 'draft', 'mine',
    'chest', 'scale', 'bow', 'light', 'cold', 'fair', 'match', 'letter', 'state', 'lead',
];

test('JS Chapter Context Engine covers all 35+ required polysemes with Python parity', () => {
    for (const lemma of EXPECTED_35_POLYSEMES) {
        assert.ok(ctxEngine.POLYSEME_LEXICON[lemma], `Missing polyseme: ${lemma}`);
        assert.ok(ctxEngine.POLYSEME_LEXICON[lemma].senses.length >= 2);
    }
});

test('JS buildChapterContextBrief handles POV/tense, dual-sense contrasts, ALL-CAPS names & Georgian T-V formality', () => {
    const page1 = [
        'I',
        'On the misty lower bank of the river stood the narrow workshop of ARTHUR V. HALE, clockmaker for fifty-nine years. A heavy river vessel drifted against the dark current along the riverbank.',
        "Inside, he wound the coiled steel spring of a brass pocket watch. Unlike the merchant's bank vault where gold loans slept, his shop kept only time.",
        'Outside, the early spring thaw melted winter snow into the river.',
    ].join('\n\n');

    const brief1 = ctxEngine.buildChapterContextBrief(page1, 'en', 'ka', 'The Clockmaker of the Lower Bank');
    assert.equal(brief1.povTense, 'third_person_past');
    assert.ok(brief1.allcapsNames.includes('Arthur V. Hale'));
    const pMap1 = Object.fromEntries(brief1.polysemes.map(p => [p.lemma, p]));
    assert.equal(pMap1.bank.ka, 'ნაპირი');
    assert.equal(pMap1.bank.contrast?.ka, 'ბანკი');
    assert.equal(pMap1.watch.ka, 'ჯიბის საათი');
    assert.equal(pMap1.vessel.ka, 'ხომალდი');
    assert.equal(pMap1.current.ka, 'დინება');
    assert.ok(pMap1.spring.contrast, 'Should detect watch coil vs seasonal spring thaw contrast');
    assert.ok(brief1.briefText.startsWith('[Chapter Context Brief]'));
    assert.ok(brief1.briefText.endsWith('[/Chapter Context Brief]'));
    assert.ok(brief1.briefText.length <= 680);
    // Deterministic for KV-cache reuse
    assert.equal(brief1.briefText, ctxEngine.buildChapterContextBrief(page1, 'en', 'ka', 'The Clockmaker of the Lower Bank').briefText);

    // Local-occurrence weighting guards (exact parity with Python):
    const capBrief = ctxEngine.buildChapterContextBrief(
        "Above the doorway hung a brass plaque engraved in firm capitals: ARTHUR V. HALE.\n\nAcross the bridge stood the merchant's bank vault full of loans and gold coins.",
        'en', 'ka'
    );
    const capMap = Object.fromEntries(capBrief.polysemes.map(p => [p.lemma, p]));
    assert.equal(capMap.capital.ka, 'მთავრული ასოები');
    assert.equal(capMap.capital.contrast, null);

    const sprBrief = ctxEngine.buildChapterContextBrief(
        'The clockshop hummed with pendulums, brass gears, escapements, and ticking watches.\n\nHe pulled his coat tight to shelter it from spring showers.',
        'en', 'ka'
    );
    const sprMap = Object.fromEntries(sprBrief.polysemes.map(p => [p.lemma, p]));
    assert.equal(sprMap.spring.ka, 'გაზაფხული');
    assert.equal(sprMap.spring.contrast, null);

    const caseBrief = ctxEngine.buildChapterContextBrief(
        'In the courtroom the judge read the formal charge and pronounced a grave prison sentence.\n\nThe prosecutor accused him of smuggling arms inside hollowed grandfather clock cases.',
        'en', 'ka'
    );
    const caseMap = Object.fromEntries(caseBrief.polysemes.map(p => [p.lemma, p]));
    assert.equal(caseMap.case.ka, 'ბუდე/ფუტლარი');
    assert.equal(caseMap.case.contrast, null);
    assert.equal(caseMap.arms.ka, 'იარაღი');

    const page2 = [
        'Elder Magistrate Bramwell entered beside the Speaker of the Order. "Do you still serve the Order?" he asked gravely. "I do," Arthur replied.',
        'Later, his younger sister Clara whispered in the kitchen, "Do not go to the court alone."',
    ].join('\n\n');
    const brief2 = ctxEngine.buildChapterContextBrief(page2, 'en', 'ka');
    assert.equal(brief2.povTense, 'third_person_past');
    assert.ok(brief2.formalNames.some(n => n.includes('Elder Magistrate Bramwell')));
    assert.ok(brief2.formalNames.includes('the Speaker'));
    assert.ok(brief2.intimateNames.some(n => n.includes('Clara')));
    assert.match(brief2.tvGuidance, /თქვენ/);
    assert.match(brief2.tvGuidance, /შენ/);

    const page3 = 'In the courtroom the judge read the formal charge of concealing arms and pronounced a harsh prison sentence of seventy-three days. Apparently the magistrate had written the verdict before trial. Guards threw him into a damp stone cell behind cold iron bars with a grave warning.';
    const brief3 = ctxEngine.buildChapterContextBrief(page3, 'en', 'ka');
    assert.equal(brief3.domain, 'legal_courtroom');
    assert.equal(brief3.evidentialCues, true);
    const pMap3 = Object.fromEntries(brief3.polysemes.map(p => [p.lemma, p]));
    assert.equal(pMap3.court.ka, 'სასამართლო');
    assert.equal(pMap3.sentence.ka, 'განაჩენი');
    assert.equal(pMap3.charge.ka, 'ბრალდება');
    assert.equal(pMap3.cell.ka, 'საკანი');
    assert.equal(pMap3.bar.ka, 'გისოსი');
    assert.equal(pMap3.arms.ka, 'იარაღი');
    assert.equal(pMap3.grave.ka, 'მძიმე/სერიოზული');
});

test('JS RollingDiscourseMemory & auditChapterCohesion detect and auto-unify cross-paragraph drift safely', () => {
    const mem = ctxEngine.createRollingDiscourseMemory({ sourceLang: 'en', targetLang: 'ka' });
    mem.record('I', 'I');
    assert.equal(mem.getLastPair(), null);
    mem.record('The clockmaker opened the door.', 'მესაათემ კარი გააღო.');
    const anchor = mem.formatAnchor();
    assert.match(anchor, /\[Previous EN -> KA Anchor/);
    assert.match(anchor, /EN: The clockmaker opened the door\./);
    assert.match(anchor, /KA: მესაათემ კარი გააღო\./);

    const srcParas = [
        'The Order kept its secret chronicle on the lower bank of the river.',
        "Inside the merchant's bank vault, gold coins gleamed behind steel doors.",
        'Guards locked him inside a damp prison cell behind cold iron bars.',
        'By dawn the members of the Order gathered beside the river.',
    ];
    const trParas = [
        'ორდენი თავის საიდუმლო ქრონიკას მდინარის ქვედა ნაპირზე ინახავდა.',
        'ვაჭრის ბანკის სარდაფში ოქროს მონეტები ფოლადის კარს მიღმა ბზინავდა.',
        'მცველებმა იგი ცივ რკინის გისოსებს მიღმა ნესტიან უჯრედში ჩაკეტეს.',
        'განთიადისას ლიგის წევრები მდინარის პირას შეიკრიბნენ.',
    ];
    const report = ctxEngine.auditChapterCohesion(srcParas, trParas, {
        bookGlossary: [{ en: 'the Order', ka: 'ორდენი' }],
        targetLang: 'ka',
        autoUnify: true,
    });
    assert.ok(report.autoUnifiedCount >= 2);
    assert.ok(!report.issues.some(i => i.paragraphIndex === 1 && i.term === 'bank'));
    assert.match(report.unifiedParagraphs[2], /საკანში/);
    assert.doesNotMatch(report.unifiedParagraphs[2], /უჯრედში/);
    assert.match(report.unifiedParagraphs[3], /ორდენის/);
    assert.doesNotMatch(report.unifiedParagraphs[3], /ლიგის/);
});

test('Frontend foreign-script guards reject Bengali, Devanagari, Tamil, Armenian & Kurdish/Arabic leaks', () => {
    const src = 'The magistrate smiled warmly and replied.';
    for (const bad of [
        'მაგისტრატმა თბილად გაიღიმა და উত্তরს გასცა.',
        'მაஜிस्ट्रेटმა თბილად გაიღიმა.',
        'მან ხმადაბლա უპასუხაեց.',
        'მێრცხალი გაფრინდა მდინარის თავზე.',
    ]) {
        assert.equal(core.assessTranslation(src, bad, 'ka').ok, false, `assessTranslation must reject: ${bad}`);
        const d = ka.diagnoseGeorgianQuality(src, bad);
        assert.equal(d.needsRepair, true);
        assert.ok(d.criticalCount >= 1);
    }
});

test('translation-phases.js forwards chapterBrief + continuity meta to machine and promptFor without bloating defaults', async () => {
    const brief = '[Chapter Context Brief]\nWord Senses: bank=>ნაპირი\n[/Chapter Context Brief]';
    const promptWithBrief = phases.promptFor('draft', {
        source: 'He stood on the bank.',
        target: 'ka',
        before: 'Previous line',
        after: 'Next line',
        glossary: 'the Order => ორდენი',
        chapterBrief: brief,
    });
    assert.ok(promptWithBrief.includes('chapterContext'));
    assert.ok(promptWithBrief.includes('bank=>ნაპირი'));

    let capturedMeta = null;
    const engine = phases.create({
        machine: async (_src, _tgt, _sig, meta) => {
            capturedMeta = meta;
            return 'ის მდინარის ნაპირზე იდგა.';
        },
        assess: core.assessTranslation,
    });
    const out = await engine.translate('He stood on the bank.', 'ka', {
        before: 'Previous anchor',
        after: 'Next para',
        chapterBrief: brief,
    });
    assert.equal(out, 'ის მდინარის ნაპირზე იდგა.');
    assert.equal(capturedMeta.before, 'Previous anchor');
    assert.equal(capturedMeta.after, 'Next para');
    assert.equal(capturedMeta.chapterBrief, brief);
});

test('Admin AI Engine Switcher exposes NLLB-200 + Hybrid Power-Up and keeps TranslateGemma translate-only opt-in', () => {
    const appJs = fs.readFileSync(require.resolve('../static/app.js'), 'utf8');
    const start = appJs.indexOf('const EngbotAdminAiRoute = (function () {');
    const end = appJs.indexOf('function onAdminAiRouteChange(', start);
    assert.ok(start > 0 && end > start, 'Could not locate EngbotAdminAiRoute');

    const ctx = {
        window: {},
        localStorage: { getItem: () => null, setItem() {} },
        isCurrentUserAdmin: () => true,
        document: { querySelectorAll: () => [], getElementById: () => null },
    };
    vm.createContext(ctx);
    vm.runInContext(appJs.slice(start, end), ctx);

    const router = ctx.window.EngbotAdminAiRoute;
    router._setServerStatusForTest({
        installedModels: ['kona2-small-3.8B:latest', 'qwen3.5:4b', 'translategemma:4b'],
        loadedModels: ['kona2-small-3.8B:latest'],
        nllbAvailable: true,
        nllbBackend: 'ctranslate2',
        translategemmaAvailable: true,
        translategemmaModel: 'translategemma:4b',
    });

    const trOpts = router.getOptions('translate').map(o => o.value);
    assert.ok(trOpts.includes('server:hybrid_nllb_kona'));
    assert.ok(trOpts.includes('server:nllb'));
    assert.ok(trOpts.includes('server:model:translategemma:4b'));
    assert.ok(trOpts.includes('server:translategemma_hybrid'));

    // TranslateGemma must NEVER be offered for recap, repair, or OCR
    for (const op of ['recap', 'repair', 'ocr']) {
        const vals = router.getOptions(op).map(o => o.value);
        assert.ok(!vals.some(v => v.includes('translategemma')), `TranslateGemma leaked into ${op} options`);
    }

    assert.deepEqual({ ...router.parse('server:nllb') }, { id: 'server:nllb', kind: 'server', provider: 'nllb', model: 'nllb-200-600m' });
    assert.deepEqual({ ...router.parse('server:hybrid_nllb_kona') }, { id: 'server:hybrid_nllb_kona', kind: 'server', provider: 'hybrid_nllb_kona', model: 'hybrid_nllb_kona' });

    const html = fs.readFileSync(require.resolve('../index.html'), 'utf8');
    assert.match(html, /static\/chapter-context\.js\?v=/);
});

test('JS P0-4 diagnoseGeorgianQuality catches chatbot leaks, Latin+KA hybrids, ergative/prohibitive errors & magnitude drift', () => {
    const dCb = ka.diagnoseGeorgianQuality(
        'He walked out onto the cold bridge.',
        'მცოდნეო, აი, როგორ ჟღერს:\n1. პირველი.\n2. მეორე.\n3. მესამე.'
    );
    const rCb = new Set(dCb.issues.map(i => i.rule));
    assert.ok(rCb.has('chatbot_preamble_leak'));
    assert.ok(rCb.has('chatbot_meta_list'));
    assert.ok(dCb.criticalCount >= 2);

    const dLat = ka.diagnoseGeorgianQuality(
        'He fled from Sorn across the viaduct past the bindery and bastion.',
        'ის Sorn-ისგან გაიქცა viaduct-ის გასწვრივ, bindery და bastionში ჩაიმალა.'
    );
    const rLat = new Set(dLat.issues.map(i => i.rule));
    assert.ok(rLat.has('latin_georgian_hybrid'));
    assert.ok(rLat.has('english_word_leak'));

    const dGr = ka.diagnoseGeorgianQuality(
        'Arthur sat down and had a key. Do not fear; do not open it. No names remained.',
        'არტურმა ჩაჯდა და არტურმა ჰქონდა გასაღები. არ გეშინი, ნუ გააღე — არა სახელები დარჩა.'
    );
    const rGr = new Set(dGr.issues.map(i => i.rule));
    assert.ok(rGr.has('ergative_named_intransitive_or_poss'));
    assert.ok(rGr.has('broken_prohibitive_geshini'));
    assert.ok(rGr.has('prohibitive_nu_aorist'));
    assert.ok(rGr.has('calque_ara_plural'));

    // Non-ergative -მა lemmas must NOT false-trigger ergative_named_intransitive_or_poss
    const dClean = ka.diagnoseGeorgianQuality(
        'Father came in as rain came and a problem appeared.',
        'მამა შევიდა, წვიმა მოვიდა და პრობლემა გაჩნდა.'
    );
    assert.ok(!dClean.issues.some(i => i.rule === 'ergative_named_intransitive_or_poss'));

    const dNum = ka.diagnoseGeorgianQuality(
        'The sentence was seventy-three days, and the walk lasted forty minutes.',
        'განაჩენი შვიდი დღე იყო, გზა კი ოთხმოც წუთს გაგრძელდა.'
    );
    assert.ok(dNum.issues.filter(i => i.rule === 'number_magnitude_drift').length >= 2);
});

test('JS P1-1 word-bounded cohesion audit & source-aligned chapter-context repairs match Python parity', () => {
    const srcParas = [
        'The river vessel drifted against the dark current of the Order.',
        'Inside his shop he wound the coiled steel spring of a pocket watch.',
        'Every spring, when snowmelt swelled the river, the Order kept its archives dry.',
        'He struck a sulfur match by the iron bars and climbed aboard the bow.',
    ];
    const trParas = [
        'სამდინარო ხომალდი ორდენის ბნელი ტენდენციისა და დინების წინააღმდეგ მიცურავდა.',
        'სახელოსნოში მან ჯიბის საათის ფოლადის ზამბარა მომართა.',
        'ყოველ გაზაფხულზე, როცა თოვლის ნადნობი მდინარეს ადიდებდა, ორდერი არქივს მშრალად ინახავდა.',
        'მან რკინის ბარებთან გოგირდის მატჩი გაჰკრა და ხომალდის მშვილდზე ავიდა.',
    ];
    const brief = ctxEngine.buildChapterContextBrief(srcParas.join('\n\n'), 'en', 'ka');
    const report = ctxEngine.auditChapterCohesion(srcParas, trParas, {
        chapterBrief: brief,
        targetLang: 'ka',
        autoUnify: true,
    });
    assert.ok(!report.issues.some(i => i.paragraphIndex === 0 && i.term === 'current'));
    assert.ok(!report.issues.some(i => i.paragraphIndex === 2 && i.term === 'spring'));
    assert.match(report.unifiedParagraphs[2], /ორდენი/);
    assert.match(report.unifiedParagraphs[3], /ასანთი/);
    assert.match(report.unifiedParagraphs[3], /გისოსებთან/);
    assert.match(report.unifiedParagraphs[3], /ცხვირზე/);

    const chCtx = {
        polysemes: [
            { lemma: 'order', ka: 'ორდენი' },
            { lemma: 'current', ka: 'დინება' },
            { lemma: 'court', ka: 'სასამართლო' },
            { lemma: 'bow', ka: 'ხომალდის ცხვირი' },
            { lemma: 'match', ka: 'ასანთი' },
            { lemma: 'bar', ka: 'გისოსი' },
            { lemma: 'cell', ka: 'საკანი' },
        ],
    };
    const srcMix = 'ARTHUR V. HALE smiled genially at the quack doctor, wrote an antiwar letter for the Order, fought the dark current to the court, struck a match near the cell bars, and stood at the bow. Do not fear, do not open it; no names remained. RANSOM K. FERN watched.';
    const rawMix = 'ARTHUR V. HALE გენიალურად გაუღიმა ყაჩაღ ექიმს, ომისწინა წერილი დაწერა ორდერისთვის, ბნელი დენის წინააღმდეგ ეზოში მივიდა, უჯრედის ბარებთან მატჩი გაჰკრა და მშვილდზე დადგა. არ გეშინი, ნუ გააღე; არა სახელები დარჩა. გამოსასყიდი K. FERN უყურებდა.';
    const repaired = ka.repairSourceAlignedGeorgian(srcMix, rawMix, chCtx);
    for (const expected of [
        'ართურ ვ. ჰეილი', 'გულთბილად', 'შარლატან', 'ანტისაომარი', 'ორდენისთვის',
        'დინების', 'სასამართლოში', 'საკნის', 'გისოსებთან', 'ასანთი', 'ცხვირზე',
        'ნუ გეშინია', 'ნუ გააღებ', 'არცერთი სახელი', 'რენსომ კ. ფერნი',
    ]) {
        assert.ok(repaired.includes(expected), `Expected '${expected}' in: ${repaired}`);
    }
});
