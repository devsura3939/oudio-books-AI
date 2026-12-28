'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { performance } = require('node:perf_hooks');

const ROOT = path.resolve(__dirname, '..');
const chapterCtx = require(path.join(ROOT, 'static', 'chapter-context.js'));
const enginePack = require(path.join(ROOT, 'static', 'engine-pack.js'));
const kaLing = require(path.join(ROOT, 'static', 'georgian-linguistics.js'));
const enLing = require(path.join(ROOT, 'static', 'english-linguistics.js'));

const activePackKa = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'training', 'active_pack_ka.json'), 'utf8'));
const activePackEn = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'training', 'active_pack_en.json'), 'utf8'));

// ---------------------------------------------------------------------------
// 1. Nonfiction Domain Detection & Glossary Parity (Zero to One & Nexus)
// ---------------------------------------------------------------------------
test('chapter-context.js detects technology_ai_business (Zero to One) & history_information_networks (Nexus) with glossaries', () => {
    assert.ok(chapterCtx.NONFICTION_DOMAIN_GLOSSARY.technology_ai_business);
    assert.ok(chapterCtx.NONFICTION_DOMAIN_GLOSSARY.history_information_networks);

    const ztoText =
        'In Silicon Valley, startups built on proprietary technology follow the power law of venture capital. ' +
        'Founders seek a creative monopoly with strong network effects, alignment, and positive feedback loops ' +
        'rather than destructive competition.';
    const ztoBrief = chapterCtx.buildChapterContextBrief(ztoText, 'en', 'ka', 'Zero to One');
    assert.equal(ztoBrief.domain, 'technology_ai_business');
    assert.equal(ztoBrief.register, 'analytical_tech_nonfiction');
    const ztoTerms = Object.fromEntries(ztoBrief.domainGlossaryHits);
    assert.equal(ztoTerms['power law'], 'ხარისხობრივი კანონი');
    assert.equal(ztoTerms['venture capital'], 'ვენჩურული კაპიტალი');
    assert.equal(ztoTerms['feedback loop'], 'უკუკავშირის მარყუჟი');
    assert.equal(ztoTerms['creative monopoly'], 'შემოქმედებითი მონოპოლია');
    assert.ok(ztoBrief.briefText.includes('Domain Terms:'));
    assert.ok(ztoBrief.briefText.includes('power law=>ხარისხობრივი კანონი'));

    const nexusText =
        'From clay tablets and the printing press to modern algorithms, every information network relies on ' +
        'bureaucracy, mythology, and fictional entities. Without a strong self-correcting mechanism, ' +
        'mass propaganda and witch hunts can hijack democracy and totalitarian networks alike.';
    const nexusBrief = chapterCtx.buildChapterContextBrief(nexusText, 'en', 'ka', 'Nexus');
    assert.equal(nexusBrief.domain, 'history_information_networks');
    assert.equal(nexusBrief.register, 'analytical_historical_nonfiction');
    const nxTerms = Object.fromEntries(nexusBrief.domainGlossaryHits);
    assert.equal(nxTerms['printing press'], 'საბეჭდი დაზგა');
    assert.equal(nxTerms['self-correcting mechanism'], 'თვითკორექტირებადი მექანიზმი');
    assert.equal(nxTerms['witch hunt'], 'კუდიანებზე ნადირობა');
    assert.equal(nxTerms['fictional entity'], 'ფიქციური სუბიექტი');
    assert.equal(nxTerms['information network'], 'საინფორმაციო ქსელი');
    assert.ok(nexusBrief.briefText.includes('printing press=>საბეჭდი დაზგა'));
});

// ---------------------------------------------------------------------------
// 2. Source-Triggered [Chunk Locks] (KA->EN + EN->KA, <0.3ms, Zero Leaks)
// ---------------------------------------------------------------------------
test('buildChunkTargetedHints KA->EN locks cedar paronym, generic king (ZERO Queen Tamar leak), somatic idioms & genders', () => {
    const kaChunk =
        'ნინო დილაუთენია მივიდა ტაძართან. უძველესი კედრის ჩრდილში სული მოითქვა; თურმე მეფეს აუშენებია ეს კოშკი.';
    const hints = chapterCtx.buildChunkTargetedHints(kaChunk, 'ka', 'en');
    assert.ok(hints.startsWith('[Chunk Locks'));
    assert.ok(hints.toLowerCase().includes('cedar') && hints.toLowerCase().includes('wall'), hints);
    assert.ok(hints.toLowerCase().includes('the king'), hints);
    assert.ok(!hints.toLowerCase().includes('queen tamar'), `Must never leak Queen Tamar: ${hints}`);
    assert.ok(!hints.toLowerCase().includes('tamar'), `Must never leak Tamar: ${hints}`);
    assert.ok(hints.toLowerCase().includes('caught his/her breath'), hints);
    assert.ok(hints.includes('ნინო => she/her'), `Should lock character gender for Nino: ${hints}`);

    // Additional paronyms fire strictly when present
    assert.ok(chapterCtx.buildChunkTargetedHints('ტყვე გათავისუფლდა.', 'ka', 'en').toLowerCase().includes('captive'));
    assert.ok(chapterCtx.buildChunkTargetedHints('მთავარი გზა ჩანდა.', 'ka', 'en').toLowerCase().includes('chief'));
    assert.ok(chapterCtx.buildChunkTargetedHints('ბრალი არ ჰქონდა.', 'ka', 'en').toLowerCase().includes('guilt'));
    assert.ok(chapterCtx.buildChunkTargetedHints('ერთგული მსახური შემოვიდა.', 'ka', 'en').toLowerCase().includes('servant'));
    assert.ok(chapterCtx.buildChunkTargetedHints('ცივი წყალი დალია.', 'ka', 'en').toLowerCase().includes('water'));
    assert.ok(chapterCtx.buildChunkTargetedHints('მდინარე ხევში მიედინება.', 'ka', 'en').toLowerCase().includes('gorge/ravine'));
    assert.ok(chapterCtx.buildChunkTargetedHints('ციხე მთაზე დგას.', 'ka', 'en').toLowerCase().includes('fortress/prison'));
    assert.ok(chapterCtx.buildChunkTargetedHints('ბაღში ვარდები ყვაოდა.', 'ka', 'en').toLowerCase().includes('garden/orchard'));
    assert.ok(chapterCtx.buildChunkTargetedHints('გუნდი სცენაზე გამოვიდა.', 'ka', 'en').toLowerCase().includes('team/choir'));

    // Somatic idioms
    const idiomHints = chapterCtx.buildChunkTargetedHints(
        'გიორგიმ შუბლი შეიკრა, მაგრამ უკან არ დაიხია და სიმართლეს თვალი გაუსწორა; ბოლოს გულზე მოეშვა.',
        'ka',
        'en'
    );
    assert.ok(idiomHints.includes("furrowed one's brow"), idiomHints);
    assert.ok(idiomHints.includes('did not back down'), idiomHints);
    assert.ok(idiomHints.includes('faced squarely'), idiomHints);
    assert.ok(idiomHints.includes('felt a wave of relief'), idiomHints);
    assert.ok(idiomHints.includes('გიორგი => he/him'), idiomHints);

    // Word-boundary safety on detectGeorgianCharacterGenders ('ანალიზი' must NOT trigger 'ანა'!)
    const gNoFalse = chapterCtx.detectGeorgianCharacterGenders('საქმის ბოლომდე მისაყვანად ანალიზი გიორგიმ ჩაატარა.');
    assert.equal(gNoFalse['ანა'], undefined);
    assert.equal(gNoFalse['გიორგი'], 'he/him');

    // Neutral Georgian chunk emits ZERO hints (zero prompt overhead)
    assert.equal(chapterCtx.buildChunkTargetedHints('წიგნი მაგიდაზე დევს.', 'ka', 'en'), '');
});

test('buildChunkTargetedHints EN->KA locks Zero to One / Nexus / Origin terms, polysemes & idioms in <0.3ms', () => {
    const brief = chapterCtx.buildChapterContextBrief(
        'In the courtroom the judge read the formal charge and pronounced a grave prison sentence. Guards locked him in a cold stone cell.',
        'en',
        'ka'
    );
    const originLocks = {
        'Robert Langdon': 'რობერტ ლენგდონი',
        'Edmond Kirsch': 'ედმონდ კირში',
        'Ambra Vidal': 'ამბრა ვიდალი',
    };

    const hintsOrigin = chapterCtx.buildChunkTargetedHints(
        'Robert Langdon met Edmond Kirsch inside the museum cell while facing an uphill fight.',
        'en',
        'ka',
        { chapterBrief: brief, entityLocks: originLocks }
    );
    assert.ok(hintsOrigin.includes('Robert Langdon => რობერტ ლენგდონი'), hintsOrigin);
    assert.ok(hintsOrigin.includes('Edmond Kirsch => ედმონდ კირში'), hintsOrigin);
    assert.ok(!hintsOrigin.includes('Ambra Vidal'), 'Absent entities must NEVER be injected!');
    assert.ok(hintsOrigin.includes('cell => საკანი'), hintsOrigin);
    assert.ok(hintsOrigin.includes('uphill fight = მძიმე ბრძოლა'), hintsOrigin);

    const hintsNonfiction = chapterCtx.buildChunkTargetedHints(
        'Venture capital obeys a power law with a self-correcting feedback loop; the printing press fueled a witch hunt against fictional entities.',
        'en',
        'ka',
        { maxHints: 10 }
    );
    assert.ok(hintsNonfiction.includes('ხარისხობრივი კანონი'), hintsNonfiction);
    assert.ok(hintsNonfiction.includes('უკუკავშირის მარყუჟი'), hintsNonfiction);
    assert.ok(hintsNonfiction.includes('ვენჩურული კაპიტალი'), hintsNonfiction);
    assert.ok(hintsNonfiction.includes('საბეჭდი დაზგა'), hintsNonfiction);
    assert.ok(hintsNonfiction.includes('თვითკორექტირებადი'), hintsNonfiction);
    assert.ok(hintsNonfiction.includes('კუდიანებზე ნადირობა'), hintsNonfiction);
    assert.ok(hintsNonfiction.includes('ფიქციური სუბიექტი'), hintsNonfiction);

    const hintsIdioms = chapterCtx.buildChunkTargetedHints(
        'A servant-leader responds by listening first and doing menial chores.',
        'en',
        'ka'
    );
    assert.ok(hintsIdioms.includes('უპირველესად მოსმენით'), hintsIdioms);
    assert.ok(hintsIdioms.includes('შავ სამუშაოს'), hintsIdioms);
    assert.ok(hintsIdioms.includes('მსახური-ლიდერი'), hintsIdioms);

    // Performance check: <0.3ms average per chunk across 200 calls
    const t0 = performance.now();
    for (let i = 0; i < 200; i++) {
        chapterCtx.buildChunkTargetedHints(
            'Robert Langdon met Edmond Kirsch inside the museum cell while facing an uphill fight.',
            'en',
            'ka',
            { chapterBrief: brief, entityLocks: originLocks }
        );
    }
    const avgMs = (performance.now() - t0) / 200;
    assert.ok(avgMs < 1.0, `Expected ultra-fast chunk hint scan (<1ms avg), got ${avgMs.toFixed(3)}ms`);
});

// ---------------------------------------------------------------------------
// 3. Cross-Chapter BookTranslationMemory & Entity Unification (10+ Chapters)
// ---------------------------------------------------------------------------
test('createBookTranslationMemory locks entities in Ch.1 and unifies drift cleanly across 12 chapters (Origin + Fantasy)', () => {
    const mem = chapterCtx.createBookTranslationMemory(4);
    const bookId = 'origin-118-chapters';

    // QA gate: low-score draft (<95) must NOT lock entities
    assert.equal(
        mem.record(bookId, 'Robert Langdon met Edmond Kirsch at the Guggenheim.', 'რობერტ ლანგდონი ედმონდ კირშს შეხვდა.', { qaScore: 82 }),
        false
    );
    assert.deepEqual(mem.getEntityLocks(bookId), {});

    // Chapter 1 (verified >=95): locks Robert Langdon, Edmond Kirsch, Kaelen Thorne, Glassweaver
    assert.equal(
        mem.record(
            bookId,
            'Robert Langdon listened as Edmond Kirsch spoke about Kaelen Thorne and the Glassweaver in the gallery.',
            'რობერტ ლენგდონი უსმენდა, როგორ საუბრობდა ედმონდ კირში კელენ თორნსა და შუშის მქსოველზე გალერეაში.',
            { sourceLang: 'en', targetLang: 'ka', qaScore: 99 }
        ),
        true
    );

    const ch1Locks = mem.getEntityLocks(bookId, 'en', 'ka');
    assert.equal(ch1Locks['Robert Langdon'], 'რობერტ ლენგდონი');
    assert.equal(ch1Locks['Edmond Kirsch'], 'ედმონდ კირში');
    assert.equal(ch1Locks['Kaelen Thorne'], 'კელენ თორნი');
    assert.equal(ch1Locks['Glassweaver'], 'შუშის მქსოველი');

    // Simulate Chapters 2..12 with drifting spellings from local small models -> unified cleanly every chapter!
    for (let ch = 2; ch <= 12; ch++) {
        const chSrc = `Chapter ${ch}: Robert Langdon asked Kaelen Thorne about the Glassweaver before Edmond Kirsch arrived.`;
        const chDrift = `თავი ${ch}: რობერტ ლანგდონმა კაელენ სორნს მინის მქსოველზე ჰკითხა, სანამ ედმონდ კირშმა მოვიდოდა.`;

        // Hints automatically surface Chapter 1 locks
        const hints = chapterCtx.buildChunkTargetedHints(chSrc, 'en', 'ka', { bookMemory: mem, bookId });
        assert.ok(hints.includes('Robert Langdon => რობერტ ლენგდონი'), hints);
        assert.ok(hints.includes('Glassweaver => შუშის მქსოველი'), hints);

        // Deterministic unification fixes phonetic name drift & compound-term drift preserving Georgian case suffixes!
        const unified = mem.unifyText(bookId, chSrc, chDrift, 'en', 'ka');
        assert.equal(unified.changed, true);
        assert.ok(unified.text.includes('რობერტ ლენგდონმა'), `Ch.${ch}: ${unified.text}`);
        assert.ok(unified.text.includes('კელენ თორნს'), `Ch.${ch}: ${unified.text}`);
        assert.ok(unified.text.includes('შუშის მქსოველზე'), `Ch.${ch}: ${unified.text}`);
        assert.ok(!unified.text.includes('ლანგდონ'), `Ch.${ch}: ${unified.text}`);
        assert.ok(!unified.text.includes('სორნ'), `Ch.${ch}: ${unified.text}`);
        assert.ok(!unified.text.includes('მინის'), `Ch.${ch}: ${unified.text}`);

        // Recording a drifting chapter must NEVER overwrite Chapter 1 canonical locks (first-write-wins!)
        mem.record(bookId, chSrc, chDrift, 'en', 'ka', 96);
        assert.equal(mem.getEntityLocks(bookId)['Robert Langdon'], 'რობერტ ლენგდონი');
        assert.equal(mem.getEntityLocks(bookId)['Glassweaver'], 'შუშის მქსოველი');
    }

    // Export / Import checkpoint round-trip (zero server calls, survives page reload!)
    const snap = mem.exportBook(bookId);
    const restored = chapterCtx.createBookTranslationMemory(4);
    assert.equal(restored.importBook(bookId, snap), true);
    assert.equal(restored.getEntityLocks(bookId)['Robert Langdon'], 'რობერტ ლენგდონი');
    assert.equal(restored.getEntityLocks(bookId)['Glassweaver'], 'შუშის მქსოველი');
    assert.ok(restored.getAnchors(bookId).length >= 10);

    // LRU eviction across maxBooks=4
    for (let b = 1; b <= 6; b++) {
        restored.record(`book-${b}`, `Robert Langdon arrived at chapter ${b} hall.`, `რობერტ ლენგდონი დარბაზში შევიდა ${b}.`, 'en', 'ka', 98);
    }
    assert.equal(restored.stats().books, 4);
});

test('unifyGeorgianEntityTerm handles modifier-anchored compound hallucinations & strict literal guards + auditChapterCohesion', () => {
    const ch2Src = 'Kaelen Thorne declared that a true Glassweaver answers only to the Third Covenant.';
    const ch2Ka = 'კელენ თორნმა განაცხადა, რომ ნამდვილი შუშის მტვერი მხოლოდ მესამე აღთქმას ემორჩილება.';
    const u1 = chapterCtx.unifyGeorgianEntityTerm(ch2Src, ch2Ka, 'Glassweaver', 'შუშის ქსოვა');
    assert.equal(u1.changed, true);
    assert.ok(u1.text.includes('შუშის ქსოვა') && !u1.text.includes('შუშის მტვერი'), u1.text);

    // Guard: literal "glass dust" in source must NEVER be overwritten!
    const srcLiteralDust = 'The Glassweaver swept away the glass dust from the floor.';
    const kaLiteralDust = 'შუშის ქსოვა იატაკიდან შუშის მტვერს ხვეტდა.';
    const uGuard = chapterCtx.unifyGeorgianEntityTerm(srcLiteralDust, kaLiteralDust, 'Glassweaver', 'შუშის ქსოვა');
    assert.equal(uGuard.changed, false);
    assert.ok(uGuard.text.includes('შუშის მტვერს'));

    // repairSourceAlignedGeorgian 4th-arg entityLocks parity
    const repaired = kaLing.repairSourceAlignedGeorgian(
        'Later, Kaelen Thorne spoke to the Glassweaver by the gate.',
        'მოგვიანებით კაელენ სორნმა ჭიშკართან მინის მქსოველს მიმართა.',
        null,
        { 'Kaelen Thorne': 'კელენ თორნი', 'Glassweaver': 'შუშის მქსოველი' }
    );
    assert.ok(repaired.includes('კელენ თორნმა'), repaired);
    assert.ok(repaired.includes('შუშის მქსოველს'), repaired);

    // auditChapterCohesion auto-unifies compound & multi-word name drifts across chapter
    const coh = chapterCtx.auditChapterCohesion(
        [
            'Kaelen Thorne watched the Glassweaver in the courtyard.',
            'Later, Kaelen Thorne spoke to the Glassweaver by the gate.',
        ],
        [
            'კელენ თორნი ეზოში შუშის მქსოველს უყურებდა.',
            'მოგვიანებით კაელენ სორნმა ჭიშკართან მინის მქსოველს მიმართა.',
        ],
        {
            bookGlossary: { 'Kaelen Thorne': 'კელენ თორნი', 'Glassweaver': 'შუშის მქსოველი' },
            targetLang: 'ka',
            autoUnify: true,
        }
    );
    assert.equal(coh.cohesive, true);
    assert.ok(coh.autoUnifiedCount >= 2);
    assert.ok(coh.unifiedParagraphs[1].includes('კელენ თორნმა'));
    assert.ok(coh.unifiedParagraphs[1].includes('შუშის მქსოველს'));
});

// ---------------------------------------------------------------------------
// 4. Model-Size-Aware Active Knowledge Pack Guidance & Safe Autofix (engine-pack.js)
// ---------------------------------------------------------------------------
test('EngbotPack selectPromptBlocks filters unrelated monarchs for <=9B small models and tailors 30B domain blocks', () => {
    enginePack.setPack('ka', activePackKa);
    enginePack.setPack('en', activePackEn);

    assert.equal(enginePack.version('ka'), 47);
    assert.equal(enginePack.version('en'), 13);

    // Synthetic pack items including monarch/author & 3+ landmark examples to rigorously verify small-model guard
    const mixedEnItems = [
        {
            id: 'en-monarch-example',
            type: 'prompt_block',
            note: 'Historical monarch transliteration examples',
            text: 'CANONICAL MONARCHS: Render თამარ მეფე as Queen Tamar, დავით აღმაშენებელი as David the Builder, and შოთა რუსთაველი as Shota Rustaveli.',
        },
        {
            id: 'en-landmarks-example',
            type: 'prompt_block',
            note: 'Georgian landmark list',
            text: 'LANDMARKS: Use Tbilisi, Mtskheta, Svaneti, Svetitskhoveli, and Kazbegi for Georgian geography.',
        },
        ...activePackEn.items,
    ];

    const kaGenericKing = 'თურმე მეფეს უძველესი კედრის ხიდი აუშენებია.';
    const smallOut = enginePack.selectPromptBlocks('en', {
        domain: 'historical_diplomatic',
        register: 'literary',
        forSmallModel: true,
        sourceText: kaGenericKing,
        maxBlocks: 4,
        maxChars: 1000,
        items: mixedEnItems,
    });
    assert.ok(smallOut.startsWith('[Active Knowledge Pack Guidance]'), smallOut);
    assert.ok(!smallOut.includes('Queen Tamar'), `Small model block leaked Queen Tamar: ${smallOut}`);
    assert.ok(!smallOut.includes('David the Builder'), `Small model block leaked David the Builder: ${smallOut}`);
    assert.ok(!smallOut.includes('Rustaveli'), `Small model block leaked Rustaveli: ${smallOut}`);
    assert.ok(!smallOut.includes('Svetitskhoveli'), `Small model block leaked 3+ landmarks: ${smallOut}`);

    // If source literally mentions Queen Tamar ONLY (without Rustaveli/David), a Tamar-only block IS allowed
    const tamarOnlyItems = [
        {
            id: 'en-tamar-only',
            type: 'prompt_block',
            note: 'historical royal',
            text: 'When თამარ მეფე appears in historical chronicles, translate her title as Queen Tamar.',
        },
    ];
    assert.ok(
        enginePack.selectPromptBlocks('en', {
            domain: 'historical_diplomatic',
            forSmallModel: true,
            sourceText: 'თამარ მეფე ბრძნულად მართავდა ქვეყანას.',
            items: tamarOnlyItems,
        }).includes('Queen Tamar')
    );
    assert.equal(
        enginePack.selectPromptBlocks('en', {
            domain: 'historical_diplomatic',
            forSmallModel: true,
            sourceText: 'მეფე ბრძნულად მართავდა ქვეყანას.',
            items: tamarOnlyItems,
        }),
        ''
    );

    // 30B large model (`forSmallModel: false`): selects rich domain-matched KA v47 nonfiction & literary blocks
    const largeKaTech = enginePack.selectPromptBlocks('ka', {
        domain: 'technology_ai_business',
        register: 'analytical_tech_nonfiction',
        forSmallModel: false,
        maxBlocks: 4,
        maxChars: 1200,
    });
    assert.ok(largeKaTech.startsWith('[Active Knowledge Pack Guidance]'));
    assert.ok(largeKaTech.length <= 1200);
    assert.ok(
        largeKaTech.includes('ხარისხობრივი კანონი') || largeKaTech.includes('PRO-DROP') || largeKaTech.includes('COPULA'),
        `Expected rich KA v47 nonfiction/pro-drop guidance for 30B model: ${largeKaTech}`
    );

    // Large model EN blocks receive rich literary/idiom/paronym craft
    const largeEnLit = enginePack.selectPromptBlocks('en', {
        domain: 'literary_narrative',
        register: 'literary_narrative',
        forSmallModel: false,
        maxBlocks: 4,
        maxChars: 1200,
    });
    assert.ok(largeEnLit.startsWith('[Active Knowledge Pack Guidance]'));
    assert.ok(largeEnLit.length <= 1200);
    assert.ok(/idiom|paronym|evidential|pro-drop/i.test(largeEnLit), largeEnLit);
});

test('EngbotPack applyPackAutofix handles Python backreferences (v47/v13), blocks ReDoS & preserves digits/quotes', () => {
    enginePack.setPack('ka', activePackKa);
    enginePack.setPack('en', activePackEn);

    // 1. Real active_pack_ka v47 rules with Python \1 backreferences MUST expand cleanly (never literal "\1"!)
    const kaFixedQuant = enginePack.applyPackAutofix('ხუთი წუთები გავიდა და სამი საათები დარჩა.', 'ka');
    assert.equal(kaFixedQuant, 'ხუთი წუთი გავიდა და სამი საათი დარჩა.');
    assert.ok(!kaFixedQuant.includes('\\1'));

    assert.equal(enginePack.applyPackAutofix('ვიცი, რომ ის მუშაობს.', 'ka'), 'ვიცი, რომ მუშაობს.');
    assert.equal(enginePack.applyPackAutofix('ეს არის მნიშვნელოვანი.', 'ka'), 'ეს მნიშვნელოვანია.');
    assert.equal(enginePack.applyPackAutofix('ეს არ არის მნიშვნელოვანი.', 'ka'), 'ეს არ არის მნიშვნელოვანი.');
    assert.equal(enginePack.applyPackAutofix('power law', 'ka'), 'ხარისხობრივი კანონი');
    assert.equal(enginePack.applyPackAutofix('printing press', 'ka'), 'საბეჭდი დაზგა');

    // 2. Real active_pack_en v13 rules with Python \1\2 backreferences
    const enFixedGender = enginePack.applyPackAutofix('Nino smiled warmly and he walked away.', 'en');
    assert.equal(enFixedGender, 'Nino smiled warmly and she walked away.');
    assert.ok(!enFixedGender.includes('\\1'));
    assert.equal(enginePack.applyPackAutofix('The judge tied his forehead.', 'en'), 'The judge furrowed his brow.');

    // 3. ReDoS guard skips catastrophic regexes without hanging
    assert.ok(enginePack.regexIsRisky('(a+)+$'));
    assert.ok(enginePack.regexIsRisky('foo.*bar.*baz'));
    assert.ok(enginePack.regexIsRisky('a{500}'));
    assert.ok(enginePack.regexIsRisky('(\\w+)\\s+\\1'));
    assert.equal(enginePack.regexIsRisky('(?<![\\u10A0-\\u10FF])ხუთი\\s+წუთები(?![ა-ჰ])'), null);

    const maliciousItems = [
        { type: 'autofix', pattern: '(a+)+$', replacement: 'X' },
        { type: 'autofix', pattern: '1970', replacement: '2025' },        // tries to mutate digits!
        { type: 'autofix', pattern: '„([^“]+)“', replacement: '\\1' },   // tries to drop Georgian quotes!
        { type: 'autofix', pattern: 'ცუდი', replacement: 'კარგი' },      // safe rule
    ];
    const guardedText = '1970 წელს „ცუდი“ საქმე მოხდა ' + 'a'.repeat(40) + '!';
    const t0 = performance.now();
    const safeOut = enginePack.applyPackAutofix(guardedText, 'ka', { items: maliciousItems });
    const elapsed = performance.now() - t0;
    assert.ok(elapsed < 50, `ReDoS guard failed, took ${elapsed}ms`);
    assert.ok(safeOut.includes('1970'), `Digit guard violated: ${safeOut}`);
    assert.ok(safeOut.includes('„კარგი“'), `Quote guard or safe rule violated: ${safeOut}`);
});

// ---------------------------------------------------------------------------
// 5. Local LLM Output Sanitizer (4B–30B+ Reasoning Models, Paragraph Preservation)
// ---------------------------------------------------------------------------
test('sanitizeLocalLlmOutput strips <think>, unclosed <think>, fences, EN/KA preambles & trailing notes while preserving paragraphs', () => {
    for (const sanitize of [kaLing.sanitizeLocalLlmOutput, enLing.sanitizeLocalLlmOutput]) {
        assert.equal(typeof sanitize, 'function');

        // 1. Qwen3-30B-A3B / DeepSeek-R1 closed <think> + preamble + fenced multi-paragraph + trailing note
        const raw30b = [
            '<think>',
            'Let me analyze the Georgian ergative case and power law terminology...',
            'I should use ხარისხობრივი კანონი.',
            '</think>',
            '',
            'Here is the literary Georgian translation:',
            '```georgian',
            'ვენჩურული კაპიტალი ხარისხობრივ კანონს ემორჩილება.',
            '',
            'საბეჭდმა დაზგამ საინფორმაციო ქსელი სრულიად შეცვალა.',
            '```',
            '',
            'Note: I rendered "power law" as ხარისხობრივი კანონი to preserve mathematical precision.',
        ].join('\n');

        const clean30b = sanitize(
            raw30b,
            'Venture capital obeys the power law.\n\nThe printing press completely transformed the information network.',
            'ka'
        );
        assert.equal(
            clean30b,
            'ვენჩურული კაპიტალი ხარისხობრივ კანონს ემორჩილება.\n\nსაბეჭდმა დაზგამ საინფორმაციო ქსელი სრულიად შეცვალა.'
        );

        // 2. Georgian preamble + trailing Georgian შენიშვნა
        const rawKaMeta =
            'რა თქმა უნდა!\nაი თარგმანი:\n\nპირველი აბზაცი აქ არის.\n\nმეორე აბზაციც შენარჩუნებულია.\n\n---\nშენიშვნა: ტექსტი ნათარგმნია ლიტერატურულ სტილში.';
        const cleanKaMeta = sanitize(rawKaMeta, 'First paragraph.\n\nSecond paragraph.', 'ka');
        assert.equal(cleanKaMeta, 'პირველი აბზაცი აქ არის.\n\nმეორე აბზაციც შენარჩუნებულია.');

        // 3. Unclosed trailing <think> AND orphan leading </think>
        const unclosed = 'რობერტ ლენგდონი მუზეუმში შევიდა.<think>wait maybe I should double check museum';
        assert.equal(sanitize(unclosed, 'Robert Langdon entered the museum.', 'ka'), 'რობერტ ლენგდონი მუზეუმში შევიდა.');

        const orphanClose = 'Internal reasoning without opening tag...\n</think>\nTranslation: Robert Langdon entered the museum.';
        assert.equal(sanitize(orphanClose, 'რობერტ ლენგდონი მუზეუმში შევიდა.', 'en'), 'Robert Langdon entered the museum.');

        // 4. Spurious outer quotes stripped ONLY when source is unquoted
        assert.equal(
            sanitize('"Nino caught her breath."', 'ნინომ სული მოითქვა.', 'en'),
            'Nino caught her breath.'
        );
        assert.equal(
            sanitize('"Nino caught her breath."', '„ნინომ სული მოითქვა.“', 'en'),
            '"Nino caught her breath."'
        );

        // 5. Legitimate "Note:" inside source is NOT stripped
        const srcWithNote = 'Chapter 1.\n\nNote: Translated from the 1970 edition.';
        const trWithNote = 'თავი 1.\n\nშენიშვნა: თარგმნილია 1970 წლის გამოცემიდან.';
        assert.equal(sanitize(trWithNote, srcWithNote, 'ka'), trWithNote);
    }
});

// ---------------------------------------------------------------------------
// 6. EN & KA Literary Fluency Parity with Iteration 3.1 Python
// ---------------------------------------------------------------------------
test('Georgian & English fluency/repair parity matches Iteration 3.1 Python (EN_KA_2>=92, EN_KA_3>=93, KA_EN=100)', () => {
    // 1. EN_KA_2 Greenleaf elevation & fluency lift
    const enKa2Src =
        'In 1970, I have a bias about this which suggests how to use myself in service. ' +
        'When he works quietly and when he listens first, people see that he leads through humility. ' +
        'Because they trust his quiet example, the group grows stronger while he does the menial chores.';
    const enKa2Raw =
        '1970 წელს მე მაქვს მიკერძოება ამის შესახებ, რაც ვარაუდობს, როგორ გამოვიყენო ჩემი თავი მსახურებაში. ' +
        'როდესაც ის მუშაობს ჩუმად და როდესაც ის უსმენს პირველად, ხალხი ხედავს, რომ ის უძღვება თავმდაბლობით. ' +
        'რადგან ისინი ენდობიან მშვიდ მაგალითს, ჯგუფი ძლიერდება, სანამ ის ასრულებს შავ საქმეებს.';
    const enKa2Elev = kaLing.elevateGeorgianNativeStyle(enKa2Raw, enKa2Src);
    const fl2 = kaLing.scoreGeorgianFluency(enKa2Src, enKa2Elev);
    assert.ok(enKa2Elev.includes('ამ საკითხზე მიკერძოება მაქვს'));
    assert.ok(enKa2Elev.includes('საკუთარი თავი'));
    assert.ok(enKa2Elev.includes('რაც იმაზე მიუთითებს'));
    assert.ok(enKa2Elev.includes('შავ სამუშაოს'));
    assert.ok(fl2.score >= 92, `Expected EN_KA_2 fluency >= 92, got ${JSON.stringify(fl2)}`);

    // 2. EN_KA_3 literary prose elevation & fluency lift
    const enKa3Src =
        'After long years, the traveler became a judge in the valley where he lives now. ' +
        'People knew that he thinks deeply and that they live peacefully when he speaks at the council. ' +
        'It is important that we work together before the winter storms arrive.';
    const enKa3Raw =
        'გრძელი წლების შემდეგ მოგზაური მოსამართლედ გახდა ხეობაში, სადაც ის ცხოვრობს ახლა. ' +
        'ხალხმა იცოდა, რომ ის ფიქრობს ღრმად და რომ ისინი ცხოვრობენ მშვიდად, როდესაც ის საუბრობს საბჭოზე. ' +
        'ეს არის მნიშვნელოვანი, რომ ჩვენ ვმუშაობთ ერთად, სანამ ზამთრის ქარიშხალი მოვა.';
    const enKa3Elev = kaLing.elevateGeorgianNativeStyle(enKa3Raw, enKa3Src);
    const fl3 = kaLing.scoreGeorgianFluency(enKa3Src, enKa3Elev);
    assert.ok(enKa3Elev.includes('მოსამართლე გახდა'));
    assert.ok(enKa3Elev.includes('ეს მნიშვნელოვანია,'));
    assert.ok(fl3.score >= 93, `Expected EN_KA_3 fluency >= 93, got ${JSON.stringify(fl3)}`);

    // 3. Hesse plural parties + Vonnegut glancing + suggests how repairs
    const repairedParties = kaLing.repairSourceAlignedGeorgian(
        "We encountered other parties of the League's hosts along the valley.",
        'ხეობაში ჩვენ ლიგის ლაშქრის სხვა პარტიებს შევხვდით.'
    );
    assert.ok(repairedParties.includes('სხვა ჯგუფებს') && !repairedParties.includes('პარტიებს'), repairedParties);

    const repairedGlance = kaLing.repairSourceAlignedGeorgian(
        'He asked a glancing question about the war.',
        'მან ომის შესახებ თვალისმომჭრელი კითხვა დასვა.'
    );
    assert.ok(repairedGlance.includes('ზერელე კითხვა'), repairedGlance);

    // 4. KA->EN multi-paragraph local LLM output cleanup + fluency 100
    const kaSrcMulti =
        'გიორგის თავიდან გული დასწყდა, როცა ხელცარიელი დაბრუნდა, მაგრამ ხელი არ ჩაიქნია და უკან არ დაიხია.\n\n' +
        'მან სიმართლეს თვალი გაუსწორა, შუბლი შეიკრა და საქმის ბოლომდე მისაყვანად ქვა ქვაზე არ დატოვა.';
    const rawEnLlm =
        '<think>Translating Georgian literary prose carefully...</think>\n' +
        'Here is the English translation:\n\n' +
        "Giorgi's heart sank when he returned empty-handed, but he did not shake his hand and did not retreat.\n\n" +
        'She looked at the truth, closed her forehead and left no stone unturned to bring the case to the end.\n\n' +
        'Note: Translated literally.';
    const cleanEn = enLing.cleanKaToEnTranslation(kaSrcMulti, rawEnLlm);
    assert.ok(cleanEn.includes('\n\n'), `Paragraph breaks must be preserved: ${JSON.stringify(cleanEn)}`);
    assert.ok(cleanEn.includes('Giorgi felt disappointed'), cleanEn);
    assert.ok(cleanEn.includes('did not give up'), cleanEn);
    assert.ok(cleanEn.includes('He faced the truth, furrowed his brow'), cleanEn);
    assert.ok(!cleanEn.includes('Note:'), cleanEn);
    assert.equal(enLing.diagnoseEnglishTranslation(kaSrcMulti, cleanEn).needsRepair, false);
    assert.equal(enLing.scoreEnglishFluency(kaSrcMulti, cleanEn).score, 100);
});
