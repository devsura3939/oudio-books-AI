'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');

const ctx = require('../static/chapter-context.js');
const ka = require('../static/georgian-linguistics.js');
const eng = require('../static/english-linguistics.js');
const core = require('../static/engine-core.js');

test('JS vigesimal ordinal off-by-10 detector & auto-repair (31st..99th) with even-decade guard', () => {
    const cases = [
        ['On the seventy-fourth day of the voyage, they sighted land.', 'მოგზაურობის სამოცდამეოთხე დღეს ხმელეთი გამოჩნდა.', 'სამოცდამეთოთხმეტე'],
        ['He sat in the fifty-third row near the aisle.', 'ის ორმოცდამესამე რიგში იჯდა.', 'ორმოცდამეცამეტე'],
        ['In the ninety-second year of her life, she finished the memoir.', 'სიცოცხლის ოთხმოცდამეორე წელს მან მემუარი დაასრულა.', 'ოთხმოცდამეთორმეტე'],
        ['They entered the thirty-eighth chamber of the archive.', 'ისინი არქივის ოცდამერვე დარბაზში შევიდნენ.', 'ოცდამეთვრამეტე'],
        ['Chapter 74th was archived in the vault.', 'სამოცდამეოთხე თავი საცავში შეინახეს.', 'სამოცდამეთოთხმეტე'],
        ['In the seventy-fourth section, the record ended.', 'სამოცდამეოთხეში ჩანაწერი დასრულდა.', 'სამოცდამეთოთხმეტეში'],
    ];
    for (const [src, wrongKa, expectedKa] of cases) {
        const diag = ka.diagnoseGeorgianQuality(src, wrongKa);
        const rules = new Set(diag.issues.map(i => i.rule));
        assert.ok(rules.has('vigesimal_ordinal_error'), `Missing vigesimal_ordinal_error for ${src}`);
        const fixed = ka.repairSourceAlignedGeorgian(src, wrongKa);
        assert.ok(fixed.includes(expectedKa), `Expected ${expectedKa} in ${fixed}`);
        const diagAfter = ka.diagnoseGeorgianQuality(src, fixed);
        assert.ok(!diagAfter.issues.some(i => i.rule === 'vigesimal_ordinal_error'));
    }

    // Even-decade guard
    const dualSrc = 'Between the sixty-fourth and seventy-fourth pages, notes were missing.';
    const dualKa = 'სამოცდამეოთხე და სამოცდამეთოთხმეტე გვერდებს შორის შენიშვნები აკლდა.';
    assert.equal(ka.repairSourceAlignedGeorgian(dualSrc, dualKa), dualKa);
    assert.ok(!ka.diagnoseGeorgianQuality(dualSrc, dualKa).issues.some(i => i.rule === 'vigesimal_ordinal_error'));
});

test('JS 1-word Georgian preamble stripper, compound magnitude drift & safe duplicate-word cleanup', () => {
    const src = 'The lantern flickered in the damp corridor.';
    for (const pre of ['მზადაა:', 'შედეგი:', 'გასწორებული:', 'პასუხი:']) {
        const dirty = `${pre} ფარანი ნესტიან დერეფანში აციმციმდა.`;
        assert.equal(ka.stripTranslationWrappers(dirty), 'ფარანი ნესტიან დერეფანში აციმციმდა.');
        assert.equal(core.assessTranslation(src, dirty, 'ka').ok, false);
        assert.ok(ka.diagnoseGeorgianQuality(src, dirty).issues.some(i => i.rule === 'markup_or_preamble_leak'));
    }
    // Mirrored header in source is allowed
    assert.equal(core.assessTranslation('Result: The patient recovered.', 'შედეგი: პაციენტი გამოჯანმრთელდა.', 'ka').ok, true);

    // Compound decade magnitude drift
    const magCases = [
        ['He worked for fifty-nine years.', 'ის ხუთი წელი მუშაობდა.'],
        ['The archive held fifty-five ledgers.', 'არქივში ხუთი დავთარი ინახებოდა.'],
        ['Thirty-four lanterns hung there.', 'იქ სამი ფარანი ეკიდა.'],
        ['Forty-two merchants signed it.', 'ოთხმა ვაჭარმა მოაწერა ხელი.'],
        ['Ninety-seven coins lay inside.', 'შიგნით ცხრა მონეტა ეწყო.'],
    ];
    for (const [mSrc, mBad] of magCases) {
        assert.ok(ka.diagnoseGeorgianQuality(mSrc, mBad).issues.some(i => i.rule === 'number_magnitude_drift'), `Missing magnitude drift for ${mSrc}`);
    }
    assert.ok(!ka.diagnoseGeorgianQuality('He waited fifty-nine days and five hours.', 'ის ორმოცდაცხრამეტი დღე და ხუთი საათი ელოდა.').issues.some(i => i.rule === 'number_magnitude_drift'));

    // Safe duplicate-word cleanup preserving valid reduplications
    assert.equal(ka.dedupeAdjacentGeorgianWords('რიყის რიყის ქვები ბზინავდა.'), 'რიყის ქვები ბზინავდა.');
    assert.equal(ka.repairSourceAlignedGeorgian('River stones gleamed.', 'რიყის რიყის ქვები ბზინავდა.'), 'რიყის ქვები ბზინავდა.');
    for (const valid of ['არა, არა, ეს შეუძლებელია!', 'ნელ-ნელა მიუახლოვდა კარს.', 'დიდი დიდი მადლობა.', 'ნელა ნელა გაიფანტა ნისლი.']) {
        assert.equal(ka.dedupeAdjacentGeorgianWords(valid), valid);
        assert.ok(!ka.diagnoseGeorgianQuality('Test sentence.', valid).issues.some(i => i.rule === 'adjacent_word_duplication'));
    }
});

test('JS domain-aware polyseme polarity (Medical, Historical, Legal, Tech/Finance) & 9 false-friend fixes', () => {
    const medChapter =
        "In the hospital clinic, the physician examined the patient's blood cell sample under the microscope. " +
        'Each damaged vessel showed signs of constriction, while the bacterial culture revealed a resistant viral strain.\n\n' +
        'After the phase II clinical trial stabilized her fever and common cold symptoms, the doctor signed the hospital discharge summary.';
    const medBrief = ctx.buildChapterContextBrief(medChapter, 'en', 'ka');
    assert.equal(medBrief.domain, 'medical_science');
    const medMap = Object.fromEntries(medBrief.polysemes.map(p => [p.lemma, p.ka]));
    assert.equal(medMap.cell, 'უჯრედი');
    assert.equal(medMap.vessel, 'სისხლძარღვი');
    assert.equal(medMap.culture, 'კულტურა');
    assert.equal(medMap.strain, 'შტამი');
    assert.equal(medMap.discharge, 'გაწერა');
    assert.equal(medMap.cold, 'გაციება');
    assert.equal(medMap.trial, 'კლინიკური კვლევა');

    const fixedMed = ka.repairSourceAlignedGeorgian(
        'The doctor noticed a change in the cell and examined the damaged vessels.',
        'ექიმმა საკანში ცვლილება შენიშნა და დაზიანებული ხომალდები შეამოწმა.',
        medBrief
    );
    assert.ok(fixedMed.includes('უჯრედში') && !fixedMed.includes('საკანში'));
    assert.ok(fixedMed.includes('სისხლძარღვები') && !fixedMed.includes('ხომალდები'));

    const histChapter =
        'At the royal court, the ambassador presented the treaty to the king and his loyal subjects. ' +
        'Count Valmont arrived from his ancestral estate to advise the monarch before the imperial decree.';
    const histBrief = ctx.buildChapterContextBrief(histChapter, 'en', 'ka');
    assert.equal(histBrief.domain, 'historical_diplomatic');
    const histMap = Object.fromEntries(histBrief.polysemes.map(p => [p.lemma, p.ka]));
    assert.equal(histMap.court, 'სამეფო კარი');
    assert.equal(histMap.subject, 'ქვეშევრდომი');
    assert.equal(histMap.estate, 'წოდება/მამული');
    assert.equal(histMap.count, 'გრაფი');

    const fixedRoyal = ka.repairSourceAlignedGeorgian('The ambassador waited at court for the king.', 'ელჩი სასამართლოში ელოდა მეფეს.', histBrief);
    assert.ok(fixedRoyal.includes('სამეფო კარზე'));

    // Courtroom first count fix
    const fixedCount = ka.repairSourceAlignedGeorgian(
        'The jury deliberated on the first count of treason.',
        'ნაფიცმა მსაჯულებმა პირველმა გრაფმა განიხილეს.'
    );
    assert.ok(fixedCount.includes('ბრალდების პირველი პუნქტი'));
    assert.ok(!fixedCount.includes('გრაფ'));

    // Tech/Finance
    const finChapter =
        'The quarterly earnings report showed strong operating margins and rising venture capital inflows. ' +
        "Company shares surged after the new semiconductor manufacturing plant expanded output, lifting shareholders' equity and pushing the exact revenue figure above two billion dollars.";
    const finBrief = ctx.buildChapterContextBrief(finChapter, 'en', 'ka');
    assert.equal(finBrief.domain, 'financial_nonfiction');
    const finMap = Object.fromEntries(finBrief.polysemes.map(p => [p.lemma, p.ka]));
    assert.equal(finMap.capital, 'კაპიტალი');
    assert.equal(finMap.figure, 'რიცხვი');
    assert.equal(finMap.plant, 'ქარხანა');
    assert.equal(finMap.equity, 'კაპიტალი/წილი');
    assert.equal(finMap.shares, 'აქციები');
    assert.equal(finMap.margin, 'მარჟა');

    // 9 False-friend deterministic repairs
    const ffCases = [
        ['Two billion dollars.', 'ორი ბილიონი დოლარი.', 'მილიარდი'],
        ['Over three decades.', 'სამი დეკადის განმავლობაში.', 'ათწლეულის'],
        ['No artificial preservatives.', 'ხელოვნური პრეზერვატივების გარეშე.', 'კონსერვანტების'],
        ['Her pale complexion.', 'მისი ფერმკრთალი კომპლექცია.', 'სახის ფერი'],
        ['The actual cost.', 'აქტუალური ხარჯი.', 'რეალური'],
        ['Accurate calculations.', 'აკურატული გათვლები.', 'ზუსტი'],
        ['At the morning meeting.', 'დილის მიტინგზე.', 'შეხვედრაზე'],
        ['Analyzed the clinical data.', 'კლინიკური დატა გააანალიზა.', 'მონაცემები'],
        ['Read in a monthly magazine.', 'ყოველთვიურ მაღაზიაში წაიკითხა.', 'ჟურნალში'],
    ];
    for (const [fSrc, fBad, fExp] of ffCases) {
        assert.ok(ka.repairSourceAlignedGeorgian(fSrc, fBad).includes(fExp), `Expected ${fExp} for ${fSrc}`);
    }
    // Magazine guard when shop is also in source
    assert.equal(
        ka.repairSourceAlignedGeorgian('She bought a magazine at the shop.', 'მან ჟურნალი მაღაზიაში იყიდა.'),
        'მან ჟურნალი მაღაზიაში იყიდა.'
    );
});

test('JS colloquial English idioms -> natural Georgian & bidirectional KA -> EN intelligence', () => {
    const idiomCases = [
        ['The exam was a piece of cake.', 'გამოცდა ნამცხვრის ნაჭერი იყო.', 'უმარტივესი საქმე'],
        ['He had to bite the bullet.', 'მას ტყვიას უკბინა მოუწია.', 'კბილი კბილს დააჭირა და გაბედა'],
        ['She felt under the weather.', 'ის ამინდის ქვეშ იყო.', 'შეუძლოდ'],
        ['We are on the same page.', 'ჩვენ იმავე გვერდზე ვართ.', 'ერთ აზრზე'],
        ['It cost an arm and a leg.', 'ეს ხელი და ფეხი დაჯდა.', 'ცეცხლის ფასი'],
        ["Let's call it a day.", 'ამას დღე დავარქვათ.', 'დღეისთვის დავამთავროთ'],
        ['Speak of the devil!', 'ეშმაკზე ლაპარაკი!', 'ძაღლი ახსენე და ჯოხი ხელში დაიჭირეო'],
        ['Break a leg tonight!', 'ფეხი მოიტეხე ამაღამ!', 'წარმატებებს გისურვებ'],
        ['Fair enough.', 'საკმარისად სამართლიანი.', 'კარგი, მართალია'],
        ['Beats me!', 'მცემს!', 'აზრზე არა ვარ'],
    ];
    for (const [iSrc, iBad, iExp] of idiomCases) {
        assert.ok(ka.diagnoseGeorgianQuality(iSrc, iBad).issues.some(i => i.rule === 'colloquial_idiom_calque'), `Missing idiom calque for ${iSrc}`);
        assert.ok(ka.repairSourceAlignedGeorgian(iSrc, iBad).includes(iExp), `Expected ${iExp} for ${iSrc}`);
    }

    // Bidirectional KA -> EN context + diagnostics + cleanup
    const kaSrc = 'თურმე ვაჟა-ფშაველა თბილისიდან მცხეთაში, სვეტიცხოველში გაემგზავრა, ხომ იცოდი, რომ სვანეთშიც წავიდა და საქართველოზე წერდა?';
    const brief = ctx.buildChapterContextBrief(kaSrc, 'ka', 'en');
    assert.equal(brief.evidentialCues, true);
    const canon = Object.fromEntries(brief.kaCanonicalNames);
    assert.equal(canon['თბილისი'], 'Tbilisi');
    assert.equal(canon['მცხეთა'], 'Mtskheta');
    assert.equal(canon['სვანეთი'], 'Svaneti');
    assert.equal(canon['სვეტიცხოველი'], 'Svetitskhoveli');
    assert.equal(canon['ვაჟა-ფშაველა'], 'Vazha-Pshavela');

    const brokenEn = "Here is the English translation: Turme Vaja-Pshavela traveled from Tbilissi to Mcheta and Svetickhoveli, ხომ for today's day he visited Svanetia on the territory of Gruzia and carried out a meeting at the given moment.";
    const diag = eng.diagnoseEnglishTranslation(kaSrc, brokenEn);
    const rules = new Set(diag.issues.map(i => i.rule));
    assert.ok(rules.has('markup_or_preamble_leak'));
    assert.ok(rules.has('georgian_script_leak'));
    assert.ok(rules.has('untranslated_ka_particle'));
    assert.ok(rules.has('georgian_name_transliteration'));
    assert.ok(rules.has('soviet_english_calque'));

    const cleaned = eng.cleanKaToEnTranslation(kaSrc, brokenEn);
    assert.ok(cleaned.includes('Apparently'));
    assert.ok(cleaned.includes('Vazha-Pshavela'));
    assert.ok(cleaned.includes('Tbilisi') && !cleaned.includes('Tbilissi'));
    assert.ok(cleaned.includes('Mtskheta') && !cleaned.includes('Mcheta'));
    assert.ok(cleaned.includes('Svetitskhoveli') && !cleaned.includes('Svetickhoveli'));
    assert.ok(cleaned.includes('Svaneti') && !cleaned.includes('Svanetia'));
    assert.ok(cleaned.includes('Georgia') && !cleaned.includes('Gruzia'));
    assert.ok(!cleaned.includes('ხომ'));
    assert.ok(cleaned.includes('held a meeting'));
    assert.equal(eng.diagnoseEnglishTranslation(kaSrc, cleaned).needsRepair, false);
});

test('JS Phase 2 live-audit regression fixes (P0-1..P0-6, P1-1..P1-3, P2-1..P2-2)', () => {
    // P0-1: NLLB corrupt pseudo-ordinals
    const srcOrd = 'Records covered the thirty-eighth, fifty-third, seventy-fourth, and ninety-second years.';
    const nllbOrd = 'ჩანაწერები მოიცავდა ოცდამეცმეტე, თხუთმეტი, შვიდმოცდაოთხმეტე და ცხრამეორე წლებს.';
    assert.ok(ka.diagnoseGeorgianQuality(srcOrd, nllbOrd).issues.some(i => i.rule === 'vigesimal_ordinal_error'));
    const fixedOrd = ka.repairSourceAlignedGeorgian(srcOrd, nllbOrd);
    assert.ok(fixedOrd.includes('ოცდამეთვრამეტე') && fixedOrd.includes('ორმოცდამეცამეტე') && fixedOrd.includes('სამოცდამეთოთხმეტე') && fixedOrd.includes('ოთხმოცდამეთორმეტე'));

    // P0-2: Medical გემი/ჭურჭელი -> სისხლძარღვი & winter cold -> გაციება & complexion tautology
    const medBrief = ctx.buildChapterContextBrief('In cardiology clinic, the patient was fighting a stubborn winter cold with fever and 50 mg aspirin. The coronary vessel wall can spasm.', 'en', 'ka');
    assert.equal(medBrief.domain, 'medical_science');
    const fixedV = ka.repairSourceAlignedGeorgian('The coronary vessel wall and narrow vessel can spasm.', 'კორონარული გემის კედელი და ვიწრო ჭურჭელი.', medBrief);
    assert.ok(fixedV.includes('სისხლძარღვის') && fixedV.includes('სისხლძარღვი') && !fixedV.includes('გემის') && !fixedV.includes('ჭურჭელი'));
    const fixedC = ka.repairSourceAlignedGeorgian('She was fighting a stubborn winter cold.', 'ის ებრძოდა ზამთრის ჯიუტ სიცივეს.', medBrief);
    assert.ok(fixedC.includes('გაციებას') && !fixedC.includes('სიცივეს'));
    assert.ok(ka.repairSourceAlignedGeorgian('Warm color returned to her complexion.', 'თბილი ფერი დაუბრუნდა მის ფერს.', medBrief).includes('მის სახეს'));

    // P0-3 & P2-1: Historical diplomatic subject/estate + demonym/city stoplist
    const histBrief = ctx.buildChapterContextBrief('The Persian shah and vizier sent an envoy. Every subject of the realm respected the merchant estate in Boston.', 'en', 'ka');
    assert.equal(histBrief.domain, 'historical_diplomatic');
    const charSet = new Set(histBrief.characters.map(c => c.name));
    assert.ok(!charSet.has('Persian') && !charSet.has('Boston'));
    const fixedH = ka.repairSourceAlignedGeorgian('Every subject of the realm respected the merchant estate.', 'სამეფოს ყოველი სუბიექტი პატივს სცემდა სავაჭრო საკუთრებას.', histBrief);
    assert.ok(fixedH.includes('ქვეშევრდომი') && fixedH.includes('ვაჭართა წოდებას'));

    // P0-4 & P1-3: Live Google/NLLB dialogue idiom calques + Deal. + vocative Mr. Davis
    const livePairs = [
        ['Cold Feet in Boston', 'ცივი ფეხები ბოსტონში', 'ბოლო წუთს დაფრთხობა'],
        ['Speak of the devil!', 'ელაპარაკე ეშმაკს!', 'ძაღლი ახსენე და ჯოხი ხელში დაიჭირეო'],
        ["If you don't bite the bullet now", 'თუ ახლა ტყვიას არ დაკბენ', 'გამბედაობას არ მოიკრებ'],
        ['costs an arm and a leg', 'ხელ-ფეხი ჯდება', 'ცეცხლის ფასი'],
        ['felt under the weather', 'ამინდში ვგრძნობ თავს', 'შეუძლოდ ვგრძნობ თავს'],
        ["You're pulling my leg", 'ფეხს მიჭერ', 'მეხუმრები'],
        ['hit the nail on the head', 'ლურსმანი დაარტყა თავზე', 'ზუსტად მიზანში მოარტყა'],
        ['spill the beans to Davis', 'ლობიო დაასხი დევისს', 'საიდუმლო გასცე'],
        ['Beats me.', 'მცემეს.', 'აზრზე არა ვარ'],
        ['be on the same page', 'ვიყოთ ერთსა და იმავე გვერდზე', 'ერთ აზრზე'],
        ['Fair enough.', 'საკმაოდ სამართლიანია.', 'კარგი, მართალია'],
        ['Deal.', 'გარიგება.', 'შევთანხმდით.'],
        ['Mr. Davis, please come in.', '— მისტერ დევისი, გთხოვ შემოდი.', 'მისტერ დევის,'],
    ];
    for (const [s, b, e] of livePairs) {
        assert.ok(ka.repairSourceAlignedGeorgian(s, b).includes(e), `Expected ${e} for ${s}`);
    }

    // P0-6 & P1-2: Finance scale=მასშტაბი (despite balance sheet), figure=მაჩვენებელი, and 3,000 -> 3000 no missing_number
    const finBrief = ctx.buildChapterContextBrief('Our quarterly balance sheet remained solid while the company reached commercial scale and the actual figure hit 3,000 accounts.', 'en', 'ka');
    const finMap = Object.fromEntries(finBrief.polysemes.map(p => [p.lemma, p.ka]));
    assert.equal(finMap.scale, 'მასშტაბი');
    assert.ok(ka.repairSourceAlignedGeorgian('The actual figure rose.', 'ფაქტობრივი ფიგურა გაიზარდა.', finBrief).includes('მაჩვენებელი'));
    assert.ok(!ka.diagnoseGeorgianQuality('We signed 3,000 enterprise clients in 2025.', '2025 წელს 3000 კორპორაციულ კლიენტს მოვაწერეთ ხელი.').issues.some(i => i.rule === 'missing_number'));

    // P1-1: KA -> EN Mtskheti, spoke her soul, Auntie, tongue was gagged, sentence omission
    const kaSrc = 'მცხეთის გზაზე ნინომ სული მოითქვა. ბებიამ უთხრა, რომ ენით დაკოდილი ადამიანი ძნელად იკურნება. ეს სიტყვები ნინომ მთელი სიცოცხლე გულთან ახლოს მიიტანა.';
    const badEn = 'On the road to Mtskheti, Nino spoke her soul. Auntie told her that a person whose tongue was gagged heals slowly.';
    const dEn = eng.diagnoseEnglishTranslation(kaSrc, badEn);
    const enRules = new Set(dEn.issues.map(i => i.rule));
    assert.ok(enRules.has('georgian_name_transliteration') && enRules.has('ka_to_en_idiom_calque') && enRules.has('sentence_omission'));
    const cEn = eng.cleanKaToEnTranslation(kaSrc, badEn);
    assert.ok(cEn.includes('Mtskheta') && cEn.includes('caught her breath') && cEn.includes('Grandmother') && cEn.includes('wounded by harsh words'));
});

