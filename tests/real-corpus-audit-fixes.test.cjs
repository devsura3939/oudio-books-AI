const { test } = require('node:test');
const assert = require('node:assert/strict');

const eng = require('../static/english-linguistics.js');
const core = require('../static/engine-core.js');
const ka = require('../static/georgian-linguistics.js');

test('Frontend English OCR never mutates were/well/its/hell/shed/lets/ordinals/decades/codes', () => {
    const prose = 'There were well-known leaders who knew its members as well as its disciples in the 19th, 20th, and 21st centuries during the 1760s and 1960s near M13 and EC4P4AH at 5pm.';
    const cleaned = eng.cleanEnglishOcr(prose);
    assert.equal(cleaned, prose);
    assert.equal(eng.repairEnglishContractions('don t you think it s time we ve left at 5 o clock?'), "don't you think it's time we've left at 5 o'clock?");
});

test('Frontend rescueCorruptedEnglishOcr repairs legacy admin book scars without breaking valid English', () => {
    const legacy = "H ERMANN wrote that there we're we'll-known pilgrims in the I9th and 2oth centuries, as we'll as the 2ist century and I96os Iife. They we're proud of it's members and funds as we'll.";
    const rescued = eng.rescueCorruptedEnglishOcr(legacy);
    assert.match(rescued, /HERMANN/);
    assert.match(rescued, /there were well-known pilgrims/);
    assert.match(rescued, /19th and 20th centuries/);
    assert.match(rescued, /as well as the 21st century/);
    assert.match(rescued, /1960s life/);
    assert.match(rescued, /They were proud of its members/);
    assert.match(rescued, /funds as well\./);

    const valid = "We're sure we'll see how we'll handle it's time.";
    assert.equal(eng.rescueCorruptedEnglishOcr(valid), valid);
});

test('Frontend EngbotCore reflows mid-sentence page breaks while protecting standalone Roman headings', () => {
    const raw = 'I\nIt was my destiny to join the pilgrimage.\n\nThey marched in more or less\n\nclosed columns, playing the reed-pipe\n\nto the girls.';
    const reflowed = core.reflowNarrativeParagraphs(raw);
    const paras = reflowed.split('\n\n');
    assert.equal(paras[0], 'I');
    assert.equal(paras[1], 'It was my destiny to join the pilgrimage.');
    assert.equal(paras[2], 'They marched in more or less closed columns, playing the reed-pipe to the girls.');
});

test('Frontend EngbotCore.assessTranslation & diagnoseGeorgianQuality catch intra-word mixed-script and Arabic Presentation Forms', () => {
    const src = 'He spoke without doubt about his own story and Simplicissimus.';
    for (const bad of [
        'მან უсомნოდ მოჰყვა საკუთარი ამბავი.',
        'მან უეჭველად მოჰყვა საკუთari ამბავი.',
        'ცეცხლი იღვrებოდა მის თვალებში.',
        'მას გაახსენდა სიმპლიცი\uFEB4იმუსის ამბავი.',
    ]) {
        assert.equal(core.assessTranslation(src, bad, 'ka').ok, false, `assessTranslation must reject: ${bad}`);
        const d = ka.diagnoseGeorgianQuality(src, bad);
        assert.equal(d.needsRepair, true);
        assert.ok(d.criticalCount >= 1);
    }
});

test('Frontend diagnoseGeorgianQuality catches vigesimal off-by-10, 6 real false friends, ALL-CAPS names & grammar', () => {
    const dVig = ka.diagnoseGeorgianQuality(
        'The dog had been dead for fifty-nine days.',
        'ძაღლი ორმოცდაცხრა დღის მკვდარი იყო.'
    );
    assert.ok(dVig.issues.some(i => i.rule === 'vigesimal_number_error'));

    const dVigOk = ka.diagnoseGeorgianQuality(
        'The dog had been dead for fifty-nine days.',
        'ძაღლი ორმოცდაცხრამეტი დღის მკვდარი იყო.'
    );
    assert.ok(!dVigOk.issues.some(i => i.rule === 'vigesimal_number_error'));

    const dCaps = ka.diagnoseGeorgianQuality(
        'RANSOM K. FERN entered the office.',
        'გამოსასყიდი K. FERN ოფისში შევიდა.'
    );
    assert.ok(dCaps.issues.some(i => i.rule === 'allcaps_name_untranslated'));

    const traps = [
        ['He smiled genially.', 'მან გენიალურად გაიღიმა.'],
        ['He was a quack.', 'ის ყაჩაღი იყო.'],
        ['An antiwar book.', 'ომისწინა წიგნი.'],
        ['They were ravenous for it.', 'მათ ეს სძულდათ.'],
        ['A glancing question.', 'თვალწარმტაცი კითხვა.'],
        ['A coy smile.', 'თავხედი ღიმილი.'],
    ];
    for (const [en, k] of traps) {
        const d = ka.diagnoseGeorgianQuality(en, k);
        assert.ok(d.issues.some(i => i.rule === 'false_friend'), `Expected false_friend for ${en} -> ${k}`);
    }

    const dGram = ka.diagnoseGeorgianQuality(
        'No names remained. He repented and looked toward distant worlds.',
        'არცერთი სახელები არ დარჩა. იგი მოინანია და შორეულ სამყაროებისკენ გაიხედა,.'
    );
    const rules = new Set(dGram.issues.map(i => i.rule));
    assert.ok(rules.has('numeral_plural'));
    assert.ok(rules.has('nominative_igi_aorist_or_exp'));
    assert.ok(rules.has('oblique_genitive_missing_i'));
    assert.ok(rules.has('broken_double_punctuation'));
});

test('Frontend correctGeorgianMorphology protects standalone Roman I, preserves -ია plurals and cleans real-corpus typos/punctuation', () => {
    const out = ka.correctGeorgianMorphology('I\n\nარცერთი სახელები არ დარჩა მაღაზებში,. ისტორიები, კომპანიები, ტექნოლოგიები, რელიგიები და მონოპოლიები. შორეულ სამყაროებისკენ გაიხედა;.');
    assert.match(out, /^I\n\n/);
    assert.doesNotMatch(out, /^მე\n/);
    assert.match(out, /არცერთი სახელი/);
    assert.match(out, /მაღაზიებში/);
    assert.match(out, /ისტორიები/);
    assert.match(out, /კომპანიები/);
    assert.match(out, /ტექნოლოგიები/);
    assert.match(out, /რელიგიები/);
    assert.match(out, /მონოპოლიები/);
    assert.match(out, /შორეული სამყაროებისკენ/);
    assert.ok(!out.includes(',.'));
    assert.ok(!out.includes(';.'));
});

test('Frontend repairSourceAlignedGeorgian deterministically fixes Georgian vigesimal off-by-10 slips', () => {
    const fixedOblique = ka.repairSourceAlignedGeorgian(
        'The materializations happened once every fifty-nine days.',
        'მატერიალიზაციები ორმოცდაცხრა დღეში ერთხელ ხდებოდა.'
    );
    assert.match(fixedOblique, /ორმოცდაცხრამეტ დღეში/);

    const fixedNom = ka.repairSourceAlignedGeorgian(
        'She was seventy-five years old.',
        'ის სამოცდახუთი წლის იყო.'
    );
    assert.match(fixedNom, /სამოცდათხუთმეტი წლის/);

    // Must NOT touch when lower decade is actually in source
    const untouched = ka.repairSourceAlignedGeorgian(
        'It happened forty-nine days ago.',
        'ეს ორმოცდაცხრა დღის წინ მოხდა.'
    );
    assert.equal(untouched, 'ეს ორმოცდაცხრა დღის წინ მოხდა.');
});
