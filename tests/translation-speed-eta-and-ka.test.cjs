'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const appJs = fs.readFileSync(path.join(ROOT, 'static', 'app.js'), 'utf8');
const indexHtml = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
const phases = require(path.join(ROOT, 'static', 'translation-phases.js'));
const core = require(path.join(ROOT, 'static', 'engine-core.js'));
const ka = require(path.join(ROOT, 'static', 'georgian-linguistics.js'));

function extractFn(src, signature) {
    const start = src.indexOf(signature);
    assert.notEqual(start, -1, `Could not find ${signature}`);
    let parenDepth = 0;
    let bodyOpen = -1;
    let inStr = null;
    let esc = false;
    for (let i = src.indexOf('(', start); i < src.length; i++) {
        const ch = src[i];
        if (esc) { esc = false; continue; }
        if (inStr) {
            if (ch === '\\') { esc = true; continue; }
            if (ch === inStr) inStr = null;
            continue;
        }
        if (ch === "'" || ch === '"' || ch === '`') { inStr = ch; continue; }
        if (ch === '(') parenDepth++;
        else if (ch === ')') {
            parenDepth--;
            if (parenDepth === 0) {
                bodyOpen = src.indexOf('{', i);
                break;
            }
        }
    }
    assert.notEqual(bodyOpen, -1, `Could not find body of ${signature}`);
    let depth = 0;
    inStr = null;
    esc = false;
    for (let i = bodyOpen; i < src.length; i++) {
        const ch = src[i];
        if (esc) { esc = false; continue; }
        if (inStr) {
            if (ch === '\\') { esc = true; continue; }
            if (ch === inStr) inStr = null;
            continue;
        }
        if (ch === "'" || ch === '"' || ch === '`') { inStr = ch; continue; }
        if (ch === '{') depth++;
        else if (ch === '}') {
            depth--;
            if (depth === 0) return src.slice(start, i + 1);
        }
    }
    throw new Error(`Unclosed function ${signature}`);
}

test('createTranslationTimeTracker accurately tracks elapsed time, character-weighted EMA ETA, pause/resume, and provider switches', () => {
    const sandbox = { Math, Number, String, Date, isFinite };
    vm.createContext(sandbox);
    vm.runInContext(
        extractFn(appJs, 'function formatElapsedClock(') + '\n' +
        extractFn(appJs, 'function formatTranslationDuration(') + '\n' +
        extractFn(appJs, 'function createTranslationTimeTracker('),
        sandbox
    );

    let fakeNow = 100000;
    const tracker = sandbox.createTranslationTimeTracker({
        totalChars: 10000,
        completedChars: 0,
        initialElapsedMs: 0,
        now: () => fakeNow,
    });

    // Waiting for the first timed segment has an explicit status.
    const s0 = tracker.snapshot();
    assert.equal(s0.elapsedText, '00:00');
    assert.equal(s0.etaMs, null);
    assert.equal(s0.etaText, 'Waiting for a segment');

    // First chunk: 1000 chars took 10s (10 ms/char -> remaining 9000 chars = ~90s = ~1m 30s left)
    tracker.startUnit(1000);
    fakeNow += 10000;
    tracker.recordCompletedUnit(1000, 10000, { engineKey: 'kona2', concurrency: 1 });
    const s1 = tracker.snapshot();
    assert.equal(s1.elapsedText, '00:10');
    assert.equal(s1.pct, 10);
    assert.ok(s1.etaMs >= 85000 && s1.etaMs <= 95000, `Expected ~90s ETA, got ${s1.etaMs}`);
    assert.match(s1.etaText, /^~1m 30s left$/);
    assert.equal(s1.charsPerSec, 100);

    // During active second chunk: ETA smoothly counts down as seconds tick
    tracker.startUnit(1000);
    fakeNow += 4000;
    const sMid = tracker.snapshot();
    assert.equal(sMid.elapsedText, '00:14');
    assert.ok(sMid.etaMs < s1.etaMs, 'ETA should tick down smoothly during an active chunk');

    // Switch to fast Cloud AI (1000 chars in 1s with concurrency 2): EMA adapts rapidly downward
    fakeNow += 1000;
    tracker.recordCompletedUnit(1000, 1000, { engineKey: 'cloud_ai', concurrency: 2 });
    const sSwitch = tracker.snapshot();
    assert.ok(sSwitch.etaMs < 55000, `Expected ETA to adapt quickly after switching to Cloud AI, got ${sSwitch.etaMs}`);

    // Pause & resume preserves cumulative active elapsed time without counting idle pause duration
    const savedElapsed = sSwitch.elapsedMs;
    fakeNow += 600000; // 10 minutes paused
    const resumed = sandbox.createTranslationTimeTracker({
        totalChars: 10000,
        completedChars: 2000,
        initialElapsedMs: savedElapsed,
        now: () => fakeNow,
    });
    const sResumed = resumed.snapshot();
    assert.equal(sResumed.elapsedMs, savedElapsed);
    assert.equal(sResumed.pct, 20);

    resumed.finish();
    const sDone = resumed.snapshot();
    assert.equal(sDone.pct, 100);
    assert.equal(sDone.etaMs, 0);
    assert.equal(sDone.etaText, 'Done');

    // Duration formatter edge cases
    assert.equal(sandbox.formatTranslationDuration(3000), '< 5s');
    assert.equal(sandbox.formatTranslationDuration(42000), '42s');
    assert.equal(sandbox.formatTranslationDuration(255000), '4m 15s');
    assert.equal(sandbox.formatTranslationDuration(4320000), '1h 12m');
});

test('EngbotTranslationPhases skips throwaway machine() baseline when frontier Cloud draft succeeds cleanly', async () => {
    const calls = [];
    const engine = phases.create({
        machine: async () => { calls.push('machine'); return 'მას ეშინოდა და კარი არ გააღო.'; },
        localAvailable: () => false,
        cloudAvailable: () => true,
        local: async () => { calls.push('local'); return null; },
        cloud: async () => { calls.push('cloud'); return { translation: 'მან კარი არ გააღო, რადგან ეშინოდა.' }; },
        assess: core.assessTranslation,
        aiFirst: true,
        ensembleMode: true,
    });

    const out = await engine.translate('He did not open the door because he was afraid.', 'ka', { mode: 'quality' });
    assert.equal(out, 'მან კარი არ გააღო, რადგან ეშინოდა.');
    assert.deepEqual(calls, ['cloud'], 'Must NOT waste a slow machine/Kona2 call after Cloud draft already succeeded');
});

test('getOptimalTranslationPipelineProfile selects 3-way concurrency for Cloud and 1-slot KV-cache sweet spot for Server Kona2', () => {
    const fnSrc = extractFn(appJs, 'function getOptimalTranslationPipelineProfile(');

    // Case 1: Server-only Kona2 (no browser API key, server gemini not configured)
    const srvCtx = {
        localStorage: { getItem: () => 'ensemble' },
        window: { EngbotAdminAiRoute: { get: () => ({ id: 'auto', kind: 'auto' }) }, EngbotLmStudio: { available: () => false } },
        isLocalSlow: () => false,
        geminiApiKey: '', groqApiKey: '', mistralApiKey: '', openRouterApiKey: '', customProviderUrl: '',
        serverAiStatus: { gemini_configured: false },
    };
    vm.createContext(srvCtx);
    vm.runInContext(fnSrc, srvCtx);
    const srvProf = srvCtx.getOptimalTranslationPipelineProfile('ka');
    assert.equal(srvProf.engineClass, 'server_kona');
    assert.equal(srvProf.concurrency, 1);
    assert.equal(srvProf.chunkCharLimit, 1050);
    assert.equal(srvProf.hasRealCloud, false);

    // Case 2: Cloud Gemini API key configured
    const cloudCtx = {
        localStorage: { getItem: () => 'ensemble' },
        window: { EngbotAdminAiRoute: { get: () => ({ id: 'auto', kind: 'auto' }) }, EngbotLmStudio: { available: () => false } },
        isLocalSlow: () => false,
        geminiApiKey: 'AIza-demo-key', groqApiKey: '', mistralApiKey: '', openRouterApiKey: '', customProviderUrl: '',
        serverAiStatus: { gemini_configured: false },
    };
    vm.createContext(cloudCtx);
    vm.runInContext(fnSrc, cloudCtx);
    const cloudProf = cloudCtx.getOptimalTranslationPipelineProfile('ka');
    assert.equal(cloudProf.engineClass, 'cloud');
    assert.equal(cloudProf.concurrency, 3);
    assert.equal(cloudProf.chunkCharLimit, 2400);
    assert.equal(cloudProf.hasRealCloud, true);
});

test('Frontend Georgian mastery protects დროის and catches/fixes new morphosyntactic & false-friend errors', () => {
    const validTime = 'დროის სვლა არ ჩერდება და იმდროის მოგონებები ცოცხალია.';
    assert.equal(ka.synthesizeGeorgianMorphology(validTime), validTime);
    const timeDiag = ka.diagnoseGeorgianQuality('Time passes and memories of that time remain.', validTime);
    assert.ok(!timeDiag.issues.some(i => i.rule === 'impossible_genitive_ois'), 'Valid Georgian დროის must not trigger false positive');

    const raw = 'რათქმაუნდა, სხვათაშორის, საქართველოის ისტორია დაწერილი იქნა და მან მისცა პასუხი.';
    const fixed = ka.synthesizeGeorgianMorphology(raw);
    assert.ok(fixed.includes('რა თქმა უნდა'));
    assert.ok(fixed.includes('სხვათა შორის'));
    assert.ok(fixed.includes('საქართველოს'));
    assert.ok(fixed.includes('დაიწერა'));
    assert.ok(fixed.includes('უპასუხა'));

    const badDiag = ka.diagnoseGeorgianQuality(
        'A decade ago he read an accurate magazine about billion data prospects.',
        'დეკადა წინ ის დაწერა აკურატული მაღაზია ბილიონ დატა პროსპექტზე, რომელიც შექმნილი იქნა.'
    );
    const rules = new Set(badDiag.issues.map(i => i.rule));
    assert.ok(rules.has('nominative_transitive_aorist'));
    assert.ok(rules.has('bureaucratic_passive_ikna'));
    assert.ok(rules.has('false_friend'));
});

test('Translation progress modal includes live Elapsed, Remaining ETA, and Pace timing strip', () => {
    assert.ok(indexHtml.includes('id="wbTimingStrip"'));
    assert.ok(indexHtml.includes('id="wbElapsedTime"'));
    assert.ok(indexHtml.includes('id="wbEtaRemaining"'));
    assert.ok(indexHtml.includes('id="wbSpeedRate"'));
    assert.ok(indexHtml.includes('id="miniDockPct"'));
    assert.ok(appJs.includes('startTranslationTimeTicker()'));
    assert.ok(appJs.includes('stopTranslationTimeTicker()'));
});
