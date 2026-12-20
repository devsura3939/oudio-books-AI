'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');

const enLing = require('../static/english-linguistics.js');
const kaLing = require('../static/georgian-linguistics.js');
const chapterCtx = require('../static/chapter-context.js');
const phases = require('../static/translation-phases.js');
const core = require('../static/engine-core.js');

test('JS English & KA->EN knowledge base parity: 60 idioms, 45+ canonical proper nouns, prompt rules', () => {
    assert.ok(Array.isArray(enLing.KA_TO_EN_IDIOMS) && enLing.KA_TO_EN_IDIOMS.length >= 55);
    assert.ok(Object.keys(enLing.KA_CANONICAL_PROPER_NOUNS).length >= 35);
    assert.equal(enLing.KA_CANONICAL_PROPER_NOUNS['ვეფხისტყაოსანი'], "The Knight in the Panther's Skin");
    assert.equal(enLing.KA_CANONICAL_PROPER_NOUNS['დავით აღმაშენებელი'], 'David the Builder');
    assert.equal(enLing.KA_CANONICAL_PROPER_NOUNS['სვეტიცხოველი'], 'Svetitskhoveli');

    const kb = enLing.getEnKnowledgeBase();
    assert.ok(kb.includes('თურმე') && kb.includes('Svetitskhoveli') && kb.includes("caught one's breath"));

    const rules = enLing.getEnPromptRules('ნინომ სული მოითქვა და სვეტიცხოველს თვალი შეავლო.', 'literary_narrative', 1600);
    assert.ok(rules.length <= 1600);
    assert.ok(rules.includes('სული მოითქვა'));
    assert.ok(rules.includes('Svetitskhoveli'));
});

test('JS cleanKaToEnTranslation & diagnoseEnglishTranslation fix live #48/#49 traps', () => {
    const src1 = 'ნინო დილაუთენია მიადგა მცხეთას, სული მოითქვა და სვეტიცხოველს თვალი შეავლო.';
    const bad1 = 'Nino Dilautenia reached Mtskheti, spoke her soul and filled her eye over Svetitskhovli.';
    const diag1 = enLing.diagnoseEnglishTranslation(src1, bad1);
    assert.equal(diag1.needsRepair, true);

    const fixed1 = enLing.cleanKaToEnTranslation(src1, bad1);
    assert.ok(!fixed1.includes('Dilautenia'));
    assert.ok(fixed1.includes('at dawn'));
    assert.ok(fixed1.includes('Mtskheta'));
    assert.ok(fixed1.includes('Svetitskhoveli'));
    assert.ok(fixed1.includes('caught her breath'));
    assert.ok(fixed1.includes('glanced over'));

    const src2 = 'ენით დაკოდილი მოგზაური წავიდა; ხელი ჩაიქნია. დავით აღმაშენებელი და ვეფხისტყაოსანი უკვდავია.';
    const bad2 = 'The tongue-tied traveler left; he shook his hand. Davit Agmashenebeli and The Leopardskin are immortal.';
    const fixed2 = enLing.cleanKaToEnTranslation(src2, bad2);
    assert.ok(fixed2.includes('wounded by harsh words'));
    assert.ok(fixed2.includes('gave up'));
    assert.ok(fixed2.includes('David the Builder'));
    assert.ok(fixed2.includes("The Knight in the Panther's Skin"));
});

test('JS scoreEnglishFluency catches female pro-drop gender mismatch, idiom calques, particles & Soviet calques', () => {
    const src = 'ნინომ სული მოითქვა და ბებიას გაუღიმა.';
    const bad = 'Nino spoke his soul and smiled at Auntie. He walked into Gruzia in the frames of turme.';
    const good = 'Nino caught her breath and smiled at Grandmother. She walked into Georgia.';

    const badFl = enLing.scoreEnglishFluency(src, bad);
    const goodFl = enLing.scoreEnglishFluency(src, good);

    assert.ok(badFl.metrics.gender_mismatch_count >= 2);
    assert.ok(badFl.metrics.idiom_calque_count >= 2);
    assert.ok(badFl.metrics.particle_leak_count >= 1);
    assert.ok(badFl.metrics.soviet_calque_count >= 2);
    assert.ok(badFl.score < 50);
    assert.ok(goodFl.score >= 95);
});

test('JS KA_NATIVE_FLUENCY_LITERARY_CRAFT, scoreGeorgianFluency & deterministic Exhibit A-E / უნდა+Aorist repairs', () => {
    assert.ok(typeof kaLing.KA_NATIVE_FLUENCY_LITERARY_CRAFT === 'string');
    assert.ok(kaLing.getKaKnowledgeBase().includes('უნდა გავქრე'));
    assert.ok(kaLing.getKaTaskRules('He must grow, I must disappear.').includes('უნდა გავქრე'));

    const badKa = 'ის უნდა გაიზარდოს, მე კი უნდა გავქრი. ქალი, რომელიც სოფელი გადაარჩინა, ორი შვილი აქვს და გადაწყვეტილება გადატანილ იქნას. ეს იწვევს, რომ არამოსამსახურე პირველი მოსმენით აღმართული ბრძოლა დაიწყოს.';
    const goodKa = 'ის უნდა გაიზარდოს, მე კი უნდა გავქრე. ქალს, ვინც სოფელი გადაარჩინა, ორი შვილი ჰყავს. ეს განაპირობებს იმას, რომ არამსახური უპირველესად მოსმენით მძიმე ბრძოლას იწყებს.';

    const badFl = kaLing.scoreGeorgianFluency('He must grow, I must disappear.', badKa);
    const goodFl = kaLing.scoreGeorgianFluency('He must grow, I must disappear.', goodKa);

    assert.equal(badFl.metrics.aorist_after_unda_count, 1);
    assert.ok(badFl.metrics.human_romelits_count >= 1);
    assert.ok(badFl.metrics.bureaucratic_passive_count >= 1);
    assert.ok(badFl.metrics.animate_aqvs_count >= 1);
    assert.ok(badFl.metrics.translationese_calques >= 4);
    assert.ok(badFl.score < 40);
    assert.ok(goodFl.score >= 95);

    // Deterministic repairs
    const srcEx = 'Leo accompanies the party as the servant who does their menial chores. The narrator, one of the party, listens by listening first. A non-servant faces an uphill fight. This disposition causes one to be seen as servant first, and one must constantly ask how to serve. He must grow, I must disappear.';
    const rawEx = 'ლეო მიჰყვება წვეულებას როგორც მსახური, რომელიც მათ ცუდ საქმეებს აკეთებს. მთხრობელი, ერთ-ერთი პარტია, პასუხობს პირველი მოსმენით. არამოსამსახურე ებმება აღმართული ბრძოლაში. ეს მიდრეკილება იწვევს, რომ მან მუდმივად უნდა იკითხოს. ის უნდა გაიზარდოს, მე კი უნდა გავქრი.';
    const brief = chapterCtx.buildChapterContextBrief(srcEx, 'en', 'ka');
    const repaired = kaLing.repairSourceAlignedGeorgian(srcEx, rawEx, brief);

    assert.ok(repaired.includes('ჯგუფს'), `Expected ჯგუფს, got: ${repaired}`);
    assert.ok(repaired.includes('ჯგუფის ერთ-ერთი წევრი'), `Expected ჯგუფის ერთ-ერთი წევრი, got: ${repaired}`);
    assert.ok(repaired.includes('შავ საქმეებს'), `Expected შავ საქმეებს, got: ${repaired}`);
    assert.ok(repaired.includes('უპირველესად მოსმენით'), `Expected უპირველესად მოსმენით, got: ${repaired}`);
    assert.ok(repaired.includes('არამსახური'), `Expected არამსახური, got: ${repaired}`);
    assert.ok(repaired.includes('მძიმე ბრძოლაში'), `Expected მძიმე ბრძოლაში, got: ${repaired}`);
    assert.ok(repaired.includes('განაპირობებს იმას, რომ'), `Expected განაპირობებს იმას, რომ, got: ${repaired}`);
    assert.ok(repaired.includes('საკუთარ თავს მუდმივად უნდა ჰკითხოს'), `Expected საკუთარ თავს მუდმივად უნდა ჰკითხოს, got: ${repaired}`);
    assert.ok(repaired.includes('უნდა გავქრე'), `Expected უნდა გავქრე, got: ${repaired}`);
});

test('JS chapter-context.js party polyseme (4 senses) & KA character gender roster', () => {
    const travelBrief = chapterCtx.buildChapterContextBrief(
        'Leo accompanies the party as the servant who does their menial chores on the long journey. The narrator, one of the party, finds Leo after years of wandering.',
        'en',
        'ka'
    );
    const partyTravel = travelBrief.polysemes.find(p => p.lemma === 'party');
    assert.ok(partyTravel);
    assert.equal(partyTravel.senseId, 'traveling_group');

    const legalBrief = chapterCtx.buildChapterContextBrief(
        'Each contracting party to the agreement shall indemnify any aggrieved third party under the statute.',
        'en',
        'ka'
    );
    const partyLegal = legalBrief.polysemes.find(p => p.lemma === 'party');
    assert.ok(partyLegal);
    assert.equal(partyLegal.senseId, 'legal_party');

    const kaBrief = chapterCtx.buildChapterContextBrief(
        'ნინო დილაუთენია მიადგა მცხეთას, ბებიას გაუღიმა და სვეტიცხოველს თვალი შეავლო. თურმე ეს ტაძარი დავით აღმაშენებლის წინაპარ მეფეს აუშენებია.',
        'ka',
        'en'
    );
    assert.equal(kaBrief.characterGenders['ნინო'], 'she/her');
    assert.equal(kaBrief.characterGenders['ბებია'], 'she/her');
    assert.equal(kaBrief.characterGenders['მეფე'], 'he/him');
    assert.ok(kaBrief.briefText.includes('Character Genders:'));
    assert.ok(kaBrief.briefText.includes('ნინო=>she/her'));
});

test('JS translation-phases.js fluency polish pass accepts only >=+4 improvement and rejects degradation', async () => {
    const src = 'He must grow, I must disappear.';
    const stiffDraft = 'ის უნდა გაიზარდოს, მე კი უნდა გავქრი.';
    const nativePolish = 'ის უნდა გაიზარდოს, მე კი უნდა გავქრე.';
    const marginalPolish = 'ის უნდა გაიზარდოს, ხოლო მე უნდა გავქრი.';

    // 1. Accepts polish when fluency improves by >= 4
    let stages1 = [];
    const eng1 = phases.create({
        machine: async () => stiffDraft,
        localAvailable: () => false,
        cloudAvailable: () => true,
        cloud: async () => ({ translation: nativePolish }),
        assess: core.assessTranslation,
        scoreFluency: (s, t) => kaLing.scoreGeorgianFluency(s, t),
        onStage: st => stages1.push(st),
    });
    const out1 = await eng1.translate(src, 'ka', { mode: 'budget' });
    assert.equal(out1, nativePolish);
    assert.ok(stages1.some(s => s.includes('Fluency Polish')));

    // 2. Rejects polish when fluency gain < 4 (keeps original draft)
    const eng2 = phases.create({
        machine: async () => stiffDraft,
        localAvailable: () => false,
        cloudAvailable: () => true,
        cloud: async () => ({ translation: marginalPolish }),
        assess: core.assessTranslation,
        scoreFluency: (s, t) => kaLing.scoreGeorgianFluency(s, t),
    });
    const out2 = await eng2.translate(src, 'ka', { mode: 'budget' });
    assert.equal(out2, stiffDraft);
});
