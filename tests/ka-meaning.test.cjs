const test = require('node:test');
const assert = require('node:assert/strict');
const ctx = require('../static/chapter-context');
const ka = require('../static/georgian-linguistics');
const phases = require('../static/translation-phases');
const pack = require('../static/engine-pack');
const { preservation, senses, abstain } = require('./ka-meaning.json');
const { items } = require('../data/training/active_pack_ka.json');

test('Georgian cleanup preserves narration, objects, possessors, negative mood and agency', () => {
    for (const [source, text] of preservation) {
        const initial = ka.correctGeorgianMorphology(text, { preserveDigits: true });
        const fixed = ka.repairSourceAlignedGeorgian(source, ka.synthesizeGeorgianMorphology(initial));
        assert.equal(pack.applyPackAutofix(fixed, 'ka', { items }), text, source);
        assert.ok(!ka.diagnoseGeorgianQuality(source, text).issues.some(it => it.rule === 'prohibitive_ar'));
    }
});

test('Word senses rely on sentence evidence and defer to explicit terminology', () => {
    for (const [source, lemma, meaning] of senses) {
        assert.equal(ctx.localSenses(source).get(lemma), meaning, source);
        assert.ok(ctx.buildChunkTargetedHints(source).includes(lemma + ' => ' + meaning), source);
    }
    for (const [source, lemma] of abstain) assert.equal(ctx.localSenses(source).get(lemma), '', source);
    const chapterBrief = { polysemes: [{ lemma: 'cell', ka: 'საკანი' }] };
    const source = 'Each cell divided twice.';
    assert.equal(ka.repairSourceAlignedGeorgian(source, 'თითოეული უჯრედი ორჯერ გაიყო.', chapterBrief), 'თითოეული უჯრედი ორჯერ გაიყო.');
    const hints = ctx.buildChunkTargetedHints(source, 'en', 'ka', { chapterBrief });
    assert.ok(hints.includes('უჯრედი') && !hints.includes('საკანი'));
    const explicit = ctx.buildChunkTargetedHints('A bank approved my loan.', 'en', 'ka', { bookGlossary: { bank: 'საფინანსო დაწესებულება' } });
    assert.ok(explicit.includes('საფინანსო დაწესებულება') && !explicit.includes('ბანკი'));
    assert.equal(ctx.buildChunkTargetedHints('The bank made a loan. He sat on the bank of a river.', 'en', 'ka',
        { chapterBrief: { polysemes: [{ lemma: 'bank', ka: 'ბანკი' }] } }), '');
    assert.ok(ctx.buildChunkTargetedHints('She lost consciousness.').includes('გონება დაკარგა'));
});

test('A cleanup rule cannot introduce figures or merge translated paragraphs', () => {
    const source = 'She had 2 books.\n\nHe had 3.';
    const text = 'მას 2 წიგნი ჰქონდა.\n\nმას კი 3.';
    for (const ruleEngine of [s => s.replace('3', '33'), s => s.replace('\n\n', ' ')]) {
        assert.equal(phases.applySmartDeterministicPolish(source, text, 'ka', { ruleEngine }), text);
    }
});
