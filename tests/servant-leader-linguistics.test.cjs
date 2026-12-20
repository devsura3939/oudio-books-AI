const test = require('node:test');
const assert = require('node:assert/strict');

const chapterContext = require('../static/chapter-context.js');
const engineCore = require('../static/engine-core.js');
const englishLing = require('../static/english-linguistics.js');
const georgianLing = require('../static/georgian-linguistics.js');

test('JS BUG-P0-1: synthesizeGeorgianMorphology never corrupts ადამიანი, copula predicates, genitive postpositions, or -მა nominatives', () => {
    const validSamples = [
        'როდესაც ადამიანი ფხიზლობს, მაშინ ადამიანი ხედავს და ადამიანი განაგრძობს შრომას.',
        'ეს შეიძლება მნიშვნელოვანი იყოს, ნაკლოვანი იყოს, დიდი იყოს ან უკეთესი იყოს.',
        'სისტემა კორუმპირებული ჩანს.',
        'საკუთარი ბუნებიდან და სულიერი დინამიკიდან გამომდინარე, საკუთარი თავისთვის და ბუნებრივი მსახურისთვის უკეთესი საზოგადოებისკენ მიისწრაფვის.',
        'ოპტიმალური შესრულებისთვის ეს არის ძალიან მარტივი მიდგომა და მოდუნებული მიდგომა.',
    ];
    for (const s of validSamples) {
        const out = georgianLing.synthesizeGeorgianMorphology(s);
        assert.equal(out, s, `Self-corruption in JS:\n  IN:  ${s}\n  OUT: ${out}`);
    }
    assert.ok(georgianLing.synthesizeGeorgianMorphology('უცნობი სივრცეში').includes('უცნობ სივრცეში'));
    assert.ok(georgianLing.synthesizeGeorgianMorphology('უცნობი ადამიანს').includes('უცნობ ადამიანს'));
    assert.ok(georgianLing.synthesizeGeorgianMorphology('ძალიან მარტივმა მიდგომა').includes('მარტივი მიდგომა'));
});

test('JS BUG-P0-2 & P0-3: leadership_ethics_essay domain, essay polysemes, sculpture guard, and clean roster parity', () => {
    const essay = [
        'The Servant as Leader',
        '',
        'The Servant as Leader Page 2',
        'The central figure of the story is Leo who accompanies the party as the servant.',
        'For both the art of withdrawal is useful. One must endure the pressure and seek alleviation of tension.',
        'John Woolman is known to the world of scholarship for his journal, a literary classic.',
        'Several trustees share a common purpose in the institution. The nurse was in charge of the ward.',
        'Not much else counts if the society fails to choose order over chaos.',
        'A King once asked Confucius for advice; Robert K. Greenleaf cites Hermann Hesse and Albert Camus.',
        'SERVANT AND LEADER',
        'The Servant as Leader Page 3',
    ].join('\n');

    const brief = chapterContext.buildChapterContextBrief(essay, 'en', 'ka', 'The Servant as Leader');
    assert.equal(brief.domain, 'leadership_ethics_essay');
    assert.equal(brief.register, 'philosophical_essay');

    const pmap = Object.fromEntries(brief.polysemes.map(p => [p.lemma, p.ka]));
    assert.equal(pmap.figure, 'ფიგურა/სილუეტი');
    assert.equal(pmap.count, 'მნიშვნელობა აქვს');
    assert.equal(pmap.order, 'წესრიგი');
    assert.equal(pmap.withdrawal, 'განრიდება/განმარტოება');
    assert.equal(pmap.scholarship, 'მეცნიერება/სამეცნიერო სამყარო');
    assert.equal(pmap.journal, 'დღიური');
    assert.equal(pmap.pressure, 'ზეწოლა/დაძაბულობა');
    assert.equal(pmap.tension, 'დაძაბულობა');
    assert.equal(pmap.trustee, 'მეურვე');
    assert.equal(pmap.charge, 'პასუხისმგებლობა/ხელმძღვანელობა');
    assert.equal(pmap.shares, 'გაზიარება');

    const charNames = new Set(brief.characters.map(c => c.name));
    for (const bad of ['Servant', 'Servant And', 'Leader', 'Page', 'Institution', 'Society', 'Are', 'Create']) {
        assert.ok(!charNames.has(bad), `Roster polluted by ${bad}`);
    }
    assert.ok(!brief.allcapsNames.includes('Servant And'));

    // Sculpture "two figures" must NEVER be overwritten as "ორი მაჩვენებელი"
    const fakeFinCtx = { polysemes: [{ lemma: 'figure', ka: 'რიცხვი' }] };
    const repSculpt = georgianLing.repairSourceAlignedGeorgian(
        'His final confrontation is with a small transparent sculpture two figures joined together.',
        'მისი საბოლოო დაპირისპირებაა პატარა გამჭვირვალე სკულპტურასთან, სადაც ორი ფიგურა ერთმანეთს უერთდება.',
        fakeFinCtx
    );
    assert.ok(repSculpt.includes('ორი ფიგურა'));
    assert.ok(!repSculpt.includes('მაჩვენებელ'));
});

test('JS BUG-P0-4 & P0-5: zero false positives on წვდომა აქვს/დატოვა, archaic Mkhedruli rejected, case government & lexical repairs match Python', () => {
    const cleanDiag = georgianLing.diagnoseGeorgianQuality(
        'He left the data behind and now has access to the archive.',
        'მან მონაცემები დატოვა და ახლა არქივზე წვდომა აქვს.'
    );
    assert.equal(cleanDiag.needsRepair, false);

    // Archaic Mkhedruli gibberish rejected in both EngbotCore and diagnoseGeorgianQuality
    const gib = 'ოჲგვფვ ჱნადჲგა, დამატებითი ინფორმაციისთვის.';
    assert.equal(engineCore.assessTranslation('for more information', gib, 'ka').ok, false);
    const gibDiag = georgianLing.diagnoseGeorgianQuality('for more information', gib);
    assert.ok(gibDiag.issues.some(i => i.rule === 'archaic_georgian_gibberish'));

    // Case government, wrappers, proper names, and leadership lexical repairs
    const cases = [
        ['He remained partly despite Wythe\'s influence.', 'ის ნაწილობრივ დარჩა უაითის გავლენასთან მიუხედავად.', 'უაითის გავლენის მიუხედავად'],
        ['A King once asked Confucius\' advice.', 'ერთხელ ბატონი მეფე კონფუცისგან სთხოვა რჩევა.', 'მეფემ კონფუცის სთხოვა'],
        ['Confucius answered wisely.', 'კონფუცი უპასუხა ბრძნულად.', 'კონფუციმ უპასუხა'],
        ['In Here, Not Out There\nA King once asked Confucius.', '„აქ, არა იქ“ სათაურით, ერთხელ მეფემ კონფუცის სთხოვა.', 'აქ, არა იქ\n\nერთხელ'],
        ['The point of mentioning George Wythe is clear.', 'გეორგ უაითის მითითების მიზანი ცხადია.', 'ჯორჯ უაითის'],
        ['Camus leaves us with a final testament.', 'კამუსმა ბოლო ანდერძი დაგვიტოვა.', 'კამიუმ'],
        ['Several trustees sustain a common purpose.', 'რამდენიმე დამნაშავე საერთო მიზანს ინარჩუნებს.', 'მეურვე'],
        ['The art of withdrawal is useful.', 'გადასვენების ხელოვნება სასარგებლოა.', 'განრიდების'],
        ['Some coercive power is overt and brutal.', 'ზოგი ბაძის ძალა ღიაა და ბრწყინვალია.', 'იძულებითი'],
        ['Some coercive power is overt and brutal.', 'ზოგი ბაძის ძალა ღიაა და ბრწყინვალია.', 'სასტიკია'],
        ['Joy is inward.', 'სიამაყე შიდაა.', 'სიხარული'],
        ['He is known to the world of scholarship for his journal.', 'ის ცნობილია სტიპენდიის სამყაროში თავისი ჟურნალით.', 'სამეცნიერო სამყაროში'],
        ['A set of choices.', 'არჩევნების სისტემა.', 'არჩევანის'],
        ['He had to endure the pressure.', 'მას წნევა უნდა აეტანა.', 'ზეწოლა'],
        ['Alleviation of tension helps.', 'ძაბვის შერბილება ეხმარება.', 'დაძაბულობის'],
        ['He must grow, I must disappear.', 'მას უნდა გაიზარდოს, მე უნდა გავქრე.', 'ის უნდა გაიზარდოს'],
        ['The urgent problems of our times.', 'ჩვენი დროს გადაუდებელი პრობლემები.', 'ჩვენი დროის'],
    ];
    for (const [src, badKa, expectedSub] of cases) {
        const d = georgianLing.diagnoseGeorgianQuality(src, badKa);
        assert.equal(d.needsRepair, true, `Expected needsRepair=true for ${badKa}`);
        const fixed = georgianLing.repairSourceAlignedGeorgian(src, badKa);
        assert.ok(fixed.includes(expectedSub), `Expected ${expectedSub} in ${fixed}`);
    }

    // Domain guards: German Georg & medical blood pressure must remain untouched
    assert.equal(
        georgianLing.repairSourceAlignedGeorgian('Georg Hegel wrote in German.', 'გეორგ ჰეგელი გერმანულად წერდა.'),
        'გეორგ ჰეგელი გერმანულად წერდა.'
    );
    assert.equal(
        georgianLing.repairSourceAlignedGeorgian('The patient\'s blood pressure normalized.', 'პაციენტის არტერიული წნევა ნორმალიზდა.'),
        'პაციენტის არტერიული წნევა ნორმალიზდა.'
    );
});

test('JS BUG-P1-1: cleanEnglishOcr & rescueCorruptedEnglishOcr fix running footers, I/l swaps, and glued compounds safely', () => {
    const dirty = [
        'The Servant as Leader Page 7',
        'True servant-Ieaders develop high-Ievel in- sights and peoplebuilding habits.',
        'It is plausiblyargued that servantfirst institutions endure in the hereand-now.',
        'The Servant as Leader Page 8',
    ].join('\n');
    const cleaned = englishLing.cleanEnglishOcr(dirty);
    assert.ok(!cleaned.includes('Page 7'));
    assert.ok(!cleaned.includes('Page 8'));
    assert.ok(cleaned.includes('servant-leaders'));
    assert.ok(cleaned.includes('high-level'));
    assert.ok(cleaned.includes('insights'));
    assert.ok(cleaned.includes('people-building'));
    assert.ok(cleaned.includes('plausibly argued'));
    assert.ok(cleaned.includes('servant-first'));
    assert.ok(cleaned.includes('here-and-now'));
    assert.ok(englishLing.cleanEnglishOcr('See Page 7 for details.').includes('See Page 7'));
});

test('JS Phase 2 Hotfix: modal ის უნდა optative guard, Title-Case English heading leak & withdrawal გაყვანა -> განრიდება', () => {
    // 1. Modal 'ის უნდა + optative' must NOT trigger nominative_experiencer or be turned into 'მას უნდა'
    const validModals = [
        ['He must grow, I must disappear.', 'ის უნდა გაიზარდოს, მე უნდა გავქრე.'],
        ['He must certainly grow.', 'ის აუცილებლად უნდა გაიზარდოს.'],
        ['He must be a servant.', 'ის უნდა იყოს მსახური.'],
        ['He must work honestly.', 'ის უნდა მუშაობდეს პატიოსნად.'],
        ['He must become stronger.', 'ის უნდა უფრო ძლიერი გახდეს.'],
        ['He must grow.', 'იგი უნდა გაიზარდოს.'],
    ];
    for (const [src, ka] of validModals) {
        const d = georgianLing.diagnoseGeorgianQuality(src, ka);
        const rules = new Set(d.issues.map(i => i.rule));
        assert.ok(!rules.has('nominative_experiencer'), `Unexpected nominative_experiencer on: ${ka}`);
        assert.ok(!rules.has('nominative_igi_aorist_or_exp'), `Unexpected nominative_igi_aorist_or_exp on: ${ka}`);
        const polished = georgianLing.synthesizeGeorgianMorphology(ka);
        assert.ok(!polished.startsWith('მას '), `Synthesizer corrupted modal to მას: ${polished}`);
    }
    const badDesire = georgianLing.diagnoseGeorgianQuality('He wants a book.', 'ის უნდა წიგნი.');
    assert.ok(badDesire.issues.some(i => i.rule === 'nominative_experiencer'));

    // 2. Title-Case English heading leak inside Georgian prose ('In Here, Not Out There')
    const leaked = '„In Here, Not Out There“ — ეს სათაური მიუთითებს, რომ ნამდვილი ცვლილება შიგნით იწყება.';
    const dLeak = georgianLing.diagnoseGeorgianQuality('"In Here, Not Out There" — this heading notes change starts within.', leaked);
    assert.ok(dLeak.issues.some(i => i.rule === 'english_phrase_leak'), `Expected english_phrase_leak: ${JSON.stringify(dLeak.issues)}`);
    assert.equal(dLeak.needsRepair, true);

    const okProper = georgianLing.diagnoseGeorgianQuality(
        'Robert Greenleaf and New York Times discuss leadership.',
        'რობერტ გრინლიფი და New York Times ლიდერობაზე მსჯელობენ.'
    );
    assert.ok(!okProper.issues.some(i => i.rule === 'english_phrase_leak'));

    // 3. Chapter-context locked withdrawal => განრიდება/განმარტოება repairs გაყვანა/გამოყვანა
    const essayCtx = {
        domain: 'leadership_ethics_essay',
        polysemes: [{ lemma: 'withdrawal', ka: 'განრიდება/განმარტოება' }],
    };
    const repaired = georgianLing.repairSourceAlignedGeorgian(
        'Periodic withdrawal renews clarity and perspective.',
        'პერიოდული გაყვანა და გამოყვანის უნარი აზროვნებას წმენდს.',
        essayCtx
    );
    assert.ok(repaired.includes('განრიდება'), `Expected განრიდება in: ${repaired}`);
    assert.ok(repaired.includes('განრიდების'), `Expected განრიდების in: ${repaired}`);

    const bankKa = 'ბანკიდან თანხის გაყვანა დასრულდა.';
    assert.equal(
        georgianLing.repairSourceAlignedGeorgian('The bank cash withdrawal was completed.', bankKa, essayCtx),
        bankKa
    );
});
