'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const lmStudio = require('../static/lm-studio.js');
const localTrans = require('../static/local-translation.js');
const phases = require('../static/translation-phases.js');
const machine = require('../static/translation-machine.js');
const core = require('../static/engine-core.js');
const kaLing = require('../static/georgian-linguistics.js');
const enLing = require('../static/english-linguistics.js');

function createStorage() {
    const map = new Map();
    return {
        getItem: k => map.has(k) ? map.get(k) : null,
        setItem: (k, v) => map.set(k, String(v)),
        removeItem: k => map.delete(k),
    };
}

async function setupLmClient(modelId, fetchImpl, extra = {}) {
    const storage = createStorage();
    let user = 'alice';
    const client = lmStudio.create({
        storage,
        owner: () => user,
        fetchImpl: async (url, init) => {
            if (url.endsWith('/v1/models')) {
                return new Response(JSON.stringify({ data: [{ id: modelId }] }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                });
            }
            if (url.includes('/api/v1/models')) {
                return new Response(JSON.stringify({
                    models: [{
                        key: modelId,
                        loaded_instances: [{ id: modelId, config: { context_length: extra.contextLength || 16384 } }],
                    }],
                }), { status: 200, headers: { 'Content-Type': 'application/json' } });
            }
            return fetchImpl(url, init);
        },
        retryBackoffMs: 10,
        ...extra,
    });
    await client.detect('http://localhost:1234');
    client.save({ url: 'http://localhost:1234', model: modelId, enabled: true });
    return { client, storage, switchUser: u => { user = u; } };
}

test('1. Model-tier detection classifies 30B/27B/32B/70B/24B large, 14B/12B medium, 8B/4B/kona2/translategemma small, and reasoning flags identically on EngbotLmStudio & EngbotLocalTranslation', () => {
    const largeModels = [
        ['qwen/qwen3-30b-a3b', true, 30],
        ['qwen3-30b', true, 30],
        ['google/gemma-3-27b-it', false, 27],
        ['qwen2.5-32b-instruct', false, 32],
        ['meta-llama/llama-3.3-70b-instruct', false, 70],
        ['mistral-small-24b-instruct-2501', false, 24],
        ['deepseek-r1-distill-qwen-32b', true, 32],
        ['qwq-32b', true, 32],
        ['mixtral-8x7b-instruct', false, 56],
        ['translategemma-27b', false, 27],
    ];
    for (const [id, expectedReasoning, expectedParams] of largeModels) {
        const p1 = lmStudio.classifyLocalModelProfile(id);
        const p2 = localTrans.classifyLocalModelProfile(id);
        assert.deepEqual(p1, p2, `Mismatch between lm-studio & local-translation for ${id}`);
        assert.equal(p1.tier, 'large', `Expected large for ${id}`);
        assert.equal(p1.mode, 'direct_literary');
        assert.ok(p1.maxChunkChars >= 1400 && p1.maxChunkChars <= 1800, `Expected 1400..1800 maxChunkChars for ${id}, got ${p1.maxChunkChars}`);
        assert.equal(p1.timeoutMs, 180000);
        assert.equal(p1.concurrency, 1);
        assert.equal(p1.fullChapterBrief, true);
        assert.equal(p1.useSmartProofread, true);
        assert.equal(p1.forSmallModel, false);
        assert.equal(p1.reasoning, expectedReasoning, `Wrong reasoning flag for ${id}`);
        assert.equal(p1.paramBillions, expectedParams, `Wrong paramBillions for ${id}`);
    }

    const mediumModels = [
        ['qwen3-14b', true, 14],
        ['gemma-12b', false, 12],
        ['gemma-3-12b-it', false, 12],
        ['translategemma-12b', false, 12],
        ['deepseek-r1-distill-qwen-14b', true, 14],
    ];
    for (const [id, expectedReasoning, expectedParams] of mediumModels) {
        const p = lmStudio.classifyLocalModelProfile(id);
        assert.equal(p.tier, 'medium', `Expected medium for ${id}`);
        assert.equal(p.mode, 'direct_with_locks');
        assert.equal(p.maxChunkChars, 1100);
        assert.equal(p.timeoutMs, 120000);
        assert.equal(p.concurrency, 1);
        assert.equal(p.fullChapterBrief, true);
        assert.equal(p.useSmartProofread, true);
        assert.equal(p.reasoning, expectedReasoning, `Wrong reasoning flag for ${id}`);
        assert.equal(p.paramBillions, expectedParams);
    }

    const smallModels = [
        ['qwen3-8b', true],
        ['qwen3-4b', true],
        ['kona2', false],
        ['translategemma', false],
        ['deepseek-r1-distill-qwen-7b', true],
        ['llama-3.2-3b-instruct', false],
    ];
    for (const [id, expectedReasoning] of smallModels) {
        const p = lmStudio.classifyLocalModelProfile(id);
        assert.equal(p.tier, 'small', `Expected small for ${id}`);
        assert.equal(p.mode, 'draft_anchored');
        assert.equal(p.maxChunkChars, 750);
        assert.equal(p.timeoutMs, 90000);
        assert.equal(p.concurrency, 1);
        assert.equal(p.forSmallModel, true);
        assert.equal(p.strictAcceptanceGate, true);
        assert.equal(p.reasoning, expectedReasoning, `Wrong reasoning flag for ${id}`);
    }

    // Quantization suffixes (4bit / 8bit) must NOT confuse size extraction
    const quant30b = lmStudio.classifyLocalModelProfile('qwen3-30b-a3b-4bit');
    assert.equal(quant30b.tier, 'large');
    assert.equal(quant30b.paramBillions, 30);

    // Generic reasoning markers (thinking, o1, r1)
    assert.equal(lmStudio.classifyLocalModelProfile('deepseek-r1').reasoning, true);
    assert.equal(lmStudio.classifyLocalModelProfile('custom-thinking-14b').reasoning, true);
    assert.equal(lmStudio.classifyLocalModelProfile('o1-local-8b').reasoning, true);
});

test('2. Reasoning <think> stripping (closed, prefilled, unclosed trailing) & chat_template_kwargs enable_thinking:false with clean 400 fallback', async () => {
    assert.equal(lmStudio.stripThinking('<think>Analyze ergative case</think>\nმან კარი გააღო.'), 'მან კარი გააღო.');
    assert.equal(lmStudio.stripThinking('prefilled thought</think>მან კარი გააღო.'), 'მან კარი გააღო.');
    assert.equal(lmStudio.stripThinking('მან კარი გააღო.<think>unclosed trailing thought'), 'მან კარი გააღო.');
    assert.equal(lmStudio.stripThinking('<think>truncated mid-reasoning without answer'), '');

    const seenPayloads = [];
    const { client } = await setupLmClient('qwen3-30b-a3b', async (_url, init) => {
        const body = JSON.parse(init.body);
        seenPayloads.push(body);
        if (body.chat_template_kwargs) {
            return new Response(JSON.stringify({ error: 'unknown field chat_template_kwargs' }), { status: 400 });
        }
        return new Response(JSON.stringify({
            choices: [{
                finish_reason: 'stop',
                message: { content: '<think>Let me translate carefully...</think>მან წერილი გახსნა.<think>double check' },
            }],
            usage: { completion_tokens: 18 },
        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });

    // Call 1: sends enable_thinking:false -> 400 -> cleanly retries WITHOUT chat_template_kwargs -> strips <think>
    const out1 = await client.text('He opened the letter.');
    assert.equal(out1, 'მან წერილი გახსნა.');
    assert.equal(seenPayloads.length, 2);
    assert.deepEqual(seenPayloads[0].chat_template_kwargs, { enable_thinking: false });
    assert.equal(seenPayloads[1].chat_template_kwargs, undefined);

    // Call 2: remembers 400 rejection so it does NOT pay a wasted 400 roundtrip on chunks 2..N
    const out2 = await client.text('She smiled softly.');
    assert.equal(out2, 'მან წერილი გახსნა.');
    assert.equal(seenPayloads.length, 3);
    assert.equal(seenPayloads[2].chat_template_kwargs, undefined);
    assert.equal(client.getHealthMetrics().chatTemplateKwargsDisabled, true);
});

test('3. Single-flight serial FIFO queue prevents concurrent LM Studio GPU thrash and cancels queued waiters cleanly', async () => {
    let inFlight = 0;
    let maxConcurrent = 0;
    const executionOrder = [];

    const { client } = await setupLmClient('qwen3-30b-a3b', async (_url, init) => {
        inFlight++;
        maxConcurrent = Math.max(maxConcurrent, inFlight);
        const body = JSON.parse(init.body);
        const tag = body.messages[body.messages.length - 1].content;
        executionOrder.push(tag);
        await new Promise(r => setTimeout(r, 25));
        inFlight--;
        return new Response(JSON.stringify({
            choices: [{ finish_reason: 'stop', message: { content: `OK:${tag}` } }],
            usage: { completion_tokens: 10 },
        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });

    const cancelSecond = new AbortController();
    const p1 = client.text('chunk-1');
    const p2 = client.text('chunk-2', { signal: cancelSecond.signal });
    const p3 = client.text('chunk-3');
    const p4 = client.text('chunk-4');

    // Cancel chunk-2 while it is waiting behind chunk-1
    cancelSecond.abort();

    const [r1, r2Err, r3, r4] = await Promise.all([
        p1,
        p2.then(() => null, err => err),
        p3,
        p4,
    ]);

    assert.equal(maxConcurrent, 1, 'LM Studio must NEVER execute more than 1 request concurrently');
    assert.equal(r1, 'OK:chunk-1');
    assert.equal(r2Err?.name, 'AbortError', 'Aborted queued request must reject immediately with AbortError');
    assert.equal(r3, 'OK:chunk-3');
    assert.equal(r4, 'OK:chunk-4');
    assert.deepEqual(executionOrder, ['chunk-1', 'chunk-3', 'chunk-4'], 'Queued tasks must execute in strict FIFO order');
});

test('4. Stall-proof SSE streaming keeps alive during slow token flow, aborts cleanly on wedged socket, and retries transient 503 after /v1/models liveness check', async () => {
    // 4a. Streaming keep-alive: total duration (~150ms) exceeds timeoutMs (85ms) & idleTimeoutMs (75ms),
    // but tokens arrive every 30ms so request MUST succeed without false timeout!
    const streamedTokens = [];
    const { client: streamClient } = await setupLmClient('qwen3-30b-a3b', async (_url, init) => {
        const body = JSON.parse(init.body);
        assert.equal(body.stream, true);
        const chunks = ['<think>ok</think>', 'მან ', 'კარი ', 'გააღო', '.'];
        const encoder = new TextEncoder();
        const stream = new ReadableStream({
            async start(controller) {
                for (const part of chunks) {
                    await new Promise(r => setTimeout(r, 30));
                    const frame = `data: ${JSON.stringify({ choices: [{ delta: { content: part } }] })}\n\n`;
                    controller.enqueue(encoder.encode(frame));
                }
                controller.enqueue(encoder.encode('data: [DONE]\n\n'));
                controller.close();
            },
        });
        return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
    });

    const streamedOut = await streamClient.text('He opened the door.', {
        stream: true,
        timeoutMs: 85,
        idleTimeoutMs: 75,
        onToken: tok => streamedTokens.push(tok),
    });
    assert.equal(streamedOut, 'მან კარი გააღო.');
    assert.ok(streamedTokens.length >= 4);

    // 4b. Wedged socket stream (emits 1 token then stalls) aborts cleanly within idleTimeoutMs
    const { client: wedgedClient } = await setupLmClient('qwen3-30b-a3b', async (_url, init) => {
        const encoder = new TextEncoder();
        const stream = new ReadableStream({
            start(controller) {
                controller.enqueue(encoder.encode(`data: ${JSON.stringify({ choices: [{ delta: { content: 'მან' } }] })}\n\n`));
                init.signal.addEventListener('abort', () => {
                    try { controller.error(init.signal.reason || new Error('aborted')); } catch (_) {}
                }, { once: true });
            },
        });
        return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
    }, { retryBackoffMs: 5 });

    const t0 = Date.now();
    const wedgedOut = await wedgedClient.text('Stalled stream', {
        stream: true,
        timeoutMs: 80,
        idleTimeoutMs: 45,
    });
    assert.equal(wedgedOut, null);
    assert.ok(Date.now() - t0 < 1500, 'Wedged SSE socket must abort promptly instead of hanging forever');

    // 4c. Transient HTTP 503 probes /v1/models liveness and recovers cleanly on attempt 2
    let chatAttempts = 0;
    let livenessProbes = 0;
    const storage = createStorage();
    const retryClient = lmStudio.create({
        storage,
        owner: () => 'alice',
        retryBackoffMs: 10,
        fetchImpl: async (url) => {
            if (url.endsWith('/v1/models')) {
                livenessProbes++;
                return new Response(JSON.stringify({ data: [{ id: 'gemma-3-27b' }] }), { status: 200 });
            }
            if (url.includes('/api/v1/models')) return new Response('', { status: 404 });
            chatAttempts++;
            if (chatAttempts === 1) return new Response('Loading model', { status: 503 });
            return new Response(JSON.stringify({
                choices: [{ finish_reason: 'stop', message: { content: 'მშვენიერი თარგმანი.' } }],
                usage: { completion_tokens: 12 },
            }), { status: 200 });
        },
    });
    await retryClient.detect('http://localhost:1234');
    retryClient.save({ url: 'http://localhost:1234', model: 'gemma-3-27b', enabled: true });
    const probesBefore = livenessProbes;
    const recovered = await retryClient.text('A lovely translation.');
    assert.equal(recovered, 'მშვენიერი თარგმანი.');
    assert.equal(chatAttempts, 2, 'Should retry transient 503 once');
    assert.equal(livenessProbes - probesBefore, 1, 'Should check /v1/models liveness before retrying');
});

test('5. getHealthMetrics() tracks rolling tok/s and latency and NEVER misclassifies a healthy 25s 30B response as slow', async () => {
    let clock = 100000;
    const { client } = await setupLmClient('qwen3-30b-a3b', async () => {
        clock += 25000; // Simulate a 25-second 30B paragraph inference
        return new Response(JSON.stringify({
            choices: [{ finish_reason: 'stop', message: { content: 'მან კარი გააღო და ეზოში გავიდა.' } }],
            usage: { completion_tokens: 100 },
        }), { status: 200 });
    }, { now: () => clock });

    for (let i = 0; i < 3; i++) {
        const out = await client.text(`Paragraph ${i + 1}`);
        assert.ok(out);
    }

    const metrics = client.getHealthMetrics();
    assert.equal(metrics.healthy, true);
    assert.equal(metrics.isSlow, false, 'Healthy 25s 30B response must NEVER be misclassified as slow');
    assert.equal(metrics.avgLatencyMs, 25000);
    assert.equal(metrics.tokensPerSec, 4);
    assert.equal(metrics.consecutiveFailures, 0);
    assert.equal(metrics.modelProfile.tier, 'large');
    assert.equal(metrics.slowThresholdMs, 120000);
});

test('6. True Local-First Zero-Backend mode runs translation + Smart-Brain cleanup + targeted APE on LM Studio with ZERO backend calls', async () => {
    let machineCalls = 0;
    let cloudCalls = 0;
    const localStages = [];

    const prevRepair = globalThis.repairSourceAlignedGeorgian;
    const prevElevate = globalThis.elevateGeorgianNativeStyle;
    const prevSynth = globalThis.synthesizeGeorgianMorphology;
    const prevEnLing = globalThis.EngbotEnglishLinguistics;
    globalThis.synthesizeGeorgianMorphology = kaLing.synthesizeGeorgianMorphology;
    globalThis.repairSourceAlignedGeorgian = kaLing.repairSourceAlignedGeorgian;
    globalThis.elevateGeorgianNativeStyle = kaLing.elevateGeorgianNativeStyle;
    globalThis.EngbotEnglishLinguistics = enLing;

    try {
        const engine = phases.create({
            machine: async () => { machineCalls++; return 'მანქანური'; },
            cloud: async () => { cloudCalls++; return { translation: 'ღრუბლოვანი' }; },
            localAvailable: () => true,
            cloudAvailable: () => true,
            assess: core.assessTranslation,
            diagnose: (src, out, tgt) => tgt === 'ka' ? kaLing.diagnoseGeorgianQuality(src, out) : enLing.diagnoseEnglishTranslation(src, out),
            scoreFluency: (src, out, tgt) => tgt === 'ka' ? kaLing.scoreGeorgianFluency(src, out) : enLing.scoreEnglishFluency(src, out),
            preferLocal: true,
            modelProfile: lmStudio.classifyLocalModelProfile('qwen3-30b-a3b'),
            local: async (prompt) => {
                localStages.push(prompt.startsWith('Re-check') ? 'proofread' : 'draft');
                // Draft intentionally includes an analytical passive & უნდა+aorist that deterministic polish fixes automatically!
                return { paragraphs: [{ id: 0, text: 'წერილი დაწერილ იქნა და მას ორი შვილი აქვს.' }], uncertain: false };
            },
        });

        const kaResult = await engine.translate('The letter was written and he has two children.', 'ka', { mode: 'quality' });
        assert.ok(kaResult.includes('დაიწერა'), `Expected elevateGeorgianNativeStyle passive fix, got: ${kaResult}`);
        assert.ok(kaResult.includes('ორი შვილი ჰყავს'), `Expected animate ჰყავს fix, got: ${kaResult}`);
        assert.equal(machineCalls, 0, 'Local-first mode must make ZERO calls to machine/Oracle backend');
        assert.equal(cloudCalls, 0, 'Local-first mode must make ZERO calls to cloud');

        // KA -> EN direction cleans with cleanKaToEnTranslation and zero backend calls
        const enEngine = phases.create({
            machine: async () => { machineCalls++; return 'fallback'; },
            cloud: async () => { cloudCalls++; return { translation: 'cloud' }; },
            localAvailable: () => true,
            cloudAvailable: () => true,
            assess: core.assessTranslation,
            preferLocal: true,
            local: async () => ({
                paragraphs: [{ id: 0, text: 'Nino Dilautenia arrived in Mtskheti, calmed down, and he remembered his grandmother.' }],
                uncertain: false,
            }),
        });
        const enResult = await enEngine.translate('ნინო დილაუთენია მიადგა მცხეთას, სული მოითქვა და ბებიას გაახსენდა.', 'en');
        assert.ok(enResult.includes('Mtskheta'), enResult);
        assert.ok(enResult.includes('caught her breath'), enResult);
        assert.ok(enResult.includes('she remembered her grandmother'), enResult);
        assert.equal(machineCalls, 0);
        assert.equal(cloudCalls, 0);

        // When LM Studio fails and allowBackendFallback is false (default), ZERO backend calls!
        const failingLocal = phases.create({
            machine: async () => { machineCalls++; return 'მანქანური'; },
            cloud: async () => { cloudCalls++; return { translation: 'ღრუბლოვანი' }; },
            localAvailable: () => true,
            cloudAvailable: () => true,
            assess: core.assessTranslation,
            preferLocal: true,
            local: async () => null,
        });
        assert.equal(await failingLocal.translate('She opened the door.', 'ka'), null);
        assert.equal(machineCalls, 0, 'Must NOT silently dump to Oracle backend when allowBackendFallback is false');
        assert.equal(cloudCalls, 0);

        // Only when allowBackendFallback: true AND local actually failed does fallback engage
        const fallbackAllowed = phases.create({
            machine: async () => { machineCalls++; return 'მან კარი გააღო.'; },
            cloud: async () => { cloudCalls++; return null; },
            localAvailable: () => true,
            cloudAvailable: () => false,
            assess: core.assessTranslation,
            preferLocal: true,
            allowBackendFallback: true,
            local: async () => null,
        });
        assert.equal(await fallbackAllowed.translate('She opened the door.', 'ka'), 'მან კარი გააღო.');
        assert.equal(machineCalls, 1);
    } finally {
        globalThis.repairSourceAlignedGeorgian = prevRepair;
        globalThis.elevateGeorgianNativeStyle = prevElevate;
        globalThis.synthesizeGeorgianMorphology = prevSynth;
        globalThis.EngbotEnglishLinguistics = prevEnLing;
    }
});

test('7. KV-cache-optimal prompt keeps systemPrompt 100% byte-identical across chapter chunks while userPrompt carries per-chunk anchors & [Chunk Locks]', async () => {
    const prevCtx = globalThis.EngbotChapterContext;
    const prevPack = globalThis.EngbotPack;
    globalThis.EngbotChapterContext = {
        buildChunkTargetedHints: (source) => {
            if (source.includes('bank')) return '[Chunk Locks]\n- bank -> ნაპირი (riverbank)\n[/Chunk Locks]';
            if (source.includes('Order')) return '[Chunk Locks]\n- the Order -> ორდენი\n[/Chunk Locks]';
            return '';
        },
    };
    globalThis.EngbotPack = {
        selectPromptBlocks: (_lang, opts) => opts.forSmallModel
            ? 'Small-model concise Georgian rules (no historical monarch examples).'
            : 'Full literary Georgian syntax & register guidance.',
    };

    try {
        const captured = [];
        const chapterBrief = '[Chapter Context Brief]\nDomain: literary_narrative\nCharacters: Robert Langdon, Edmond Kirsch\n[/Chapter Context Brief]';
        const glossary = [{ en: 'the Order', ka: 'ორდენი' }, { en: 'Bilbao', ka: 'ბილბაო' }];

        const engine = phases.create({
            machine: async () => { throw new Error('Backend must not be called'); },
            cloud: async () => { throw new Error('Cloud must not be called'); },
            localAvailable: () => true,
            cloudAvailable: () => false,
            assess: core.assessTranslation,
            preferLocal: true,
            modelProfile: lmStudio.classifyLocalModelProfile('qwen3-30b-a3b'),
            local: async (userPrompt, opts) => {
                captured.push({ systemPrompt: opts.systemPrompt, userPrompt });
                return { paragraphs: [{ id: 0, text: 'ქართული ლიტერატურული წინადადება.' }], uncertain: false };
            },
        });

        await engine.translate('Robert walked along the muddy bank.', 'ka', {
            before: '',
            chapterBrief,
            glossary,
        });
        await engine.translate('The Order gathered at midnight in Bilbao.', 'ka', {
            before: '[Previous EN -> KA Anchor]\nEN: Robert walked along the muddy bank.\nKA: რობერტი ტალახიან ნაპირს გაუყვა.',
            chapterBrief,
            glossary,
        });
        await engine.translate('Silence fell over the stone hall.', 'ka', {
            before: '[Previous EN -> KA Anchor]\nEN: The Order gathered at midnight in Bilbao.\nKA: ორდენი შუაღამისას შეიკრიბა ბილბაოში.',
            chapterBrief,
            glossary,
        });

        assert.equal(captured.length, 3);
        // CRITICAL KV-CACHE INVARIANT: systemPrompt is 100% byte-identical across all 3 chunks!
        assert.equal(captured[0].systemPrompt, captured[1].systemPrompt, 'Chunk 1 and Chunk 2 system prompts must be byte-identical for KV cache reuse');
        assert.equal(captured[1].systemPrompt, captured[2].systemPrompt, 'Chunk 2 and Chunk 3 system prompts must be byte-identical for KV cache reuse');
        assert.ok(captured[0].systemPrompt.includes('[Chapter Context Brief]'));
        assert.ok(captured[0].systemPrompt.includes('[Book Glossary]'));
        assert.ok(captured[0].systemPrompt.includes('[Active Knowledge Pack Guidance]'));
        assert.ok(captured[0].systemPrompt.includes('Full literary Georgian syntax'));

        // Per-chunk user prompts carry dynamic [Chunk Locks] and [Previous EN -> KA Anchor]
        assert.ok(captured[0].userPrompt.includes('bank -> ნაპირი'));
        assert.ok(!captured[0].userPrompt.includes('the Order -> ორდენი'));
        assert.ok(captured[1].userPrompt.includes('the Order -> ორდენი'));
        assert.ok(captured[1].userPrompt.includes('რობერტი ტალახიან ნაპირს გაუყვა'));
        assert.ok(!captured[1].userPrompt.includes('bank -> ნაპირი'));

        // Small model selects forSmallModel:true guidance!
        const smallKv = phases.buildKvPrompt('draft', {
            source: 'The king entered the hall.',
            target: 'ka',
            chapterBrief,
            glossary,
            modelProfile: lmStudio.classifyLocalModelProfile('qwen3-4b'),
        });
        assert.ok(smallKv.systemPrompt.includes('Small-model concise Georgian rules'));
        assert.ok(smallKv.systemPrompt.includes('Strict faithfulness'));
    } finally {
        globalThis.EngbotChapterContext = prevCtx;
        globalThis.EngbotPack = prevPack;
    }
});

test('8. Oversized chunk (>1000 chars) auto-bisects cleanly on paragraph boundary on local truncation/failure and recovers once with rolling anchor', async () => {
    const p1 = 'In the grand museum hall of Bilbao, Robert Langdon studied the 14 ancient glass sculptures while hundreds of guests murmured softly beneath the vaulted steel ceiling. ' +
        'The evening light poured through towering atrium windows and painted shimmering reflections across the polished limestone floor where scholars gathered in quiet anticipation. ' +
        'Every corridor hummed with whispered theories about the coming announcement and the mysterious invitation that had drawn scientists, historians, and journalists from around the globe. ' +
        'Langdon adjusted his watch and scanned the balcony overhead, certain that tonight would reshape every assumption he held about modern science and faith.';
    const p2 = 'Edmond Kirsch stepped onto the illuminated stage at 9 o clock, smiling calmly as the massive panoramic screen flickered to life with glowing constellations. ' +
        'His voice carried effortlessly across the hushed amphitheater as he promised to answer the two fundamental questions that had haunted humanity since the dawn of consciousness. ' +
        'Cameras zoomed forward from every gallery while diplomats leaned over the railings, transfixed by the swirling mathematical patterns unfolding behind the futurist. ' +
        'Outside in the cool Spanish night, rain began to tap gently against the titanium curves of the museum roof as history prepared to turn a decisive page.';
    const bigChunk = `${p1}\n\n${p2}`;
    assert.ok(bigChunk.length > 1000);

    const seenInputs = [];
    const seenAnchors = [];
    let machineCalls = 0;

    const engine = phases.create({
        machine: async () => { machineCalls++; return 'fallback'; },
        cloud: async () => null,
        localAvailable: () => true,
        cloudAvailable: () => false,
        assess: core.assessTranslation,
        preferLocal: true,
        local: async (userPrompt) => {
            const payload = JSON.parse(userPrompt.slice(userPrompt.lastIndexOf('\n') + 1));
            const joinedSrc = payload.source.map(s => s.text).join('\n\n');
            seenInputs.push(joinedSrc.length);
            if (userPrompt.includes('[Previous EN -> KA Anchor]')) seenAnchors.push(userPrompt);
            // Simulate local model truncating/failing on chunks > 900 chars!
            if (joinedSrc.length > 900) return null;
            if (joinedSrc.includes('14')) {
                return {
                    paragraphs: [{
                        id: 0,
                        text: 'ბილბაოს დიდ მუზეუმში რობერტ ლენგდონმა 14 უძველესი მინის ქანდაკება დაათვალიერა, სანამ ასობით სტუმარი ჩუმად საუბრობდა ფოლადის თაღოვანი ჭერის ქვეშ. საღამოს სინათლე მაღალი ფანჯრებიდან იღვრებოდა და გაპრიალებულ კირქვის იატაკზე მოციმციმე ანარეკლებს ხატავდა, სადაც მკვლევრები მოუთმენლად იკრიბებოდნენ. ყოველ დერეფანში ჩურჩულით განიხილავდნენ მოსალოდნელ განცხადებას და იდუმალ მოწვევას, რომელმაც მეცნიერები, ისტორიკოსები და ჟურნალისტები მთელი მსოფლიოდან შეკრიბა. ლენგდონმა საათი გაისწორა და ზედა აივანს თვალი შეავლო, დარწმუნებულმა, რომ ეს ღამე მეცნიერებისა და რწმენის შესახებ ყველა წარმოდგენას შეცვლიდა.',
                    }],
                    uncertain: false,
                };
            }
            return {
                paragraphs: [{
                    id: 0,
                    text: 'ედმონდ კირში განათებულ სცენაზე 9 საათზე ავიდა და მშვიდად გაიღიმა, როცა უზარმაზარ პანორამულ ეკრანზე მოციმციმე თანავარსკვლავედები აინთო. მისი ხმა თავისუფლად მოეფინა გაყუჩებულ ამფითეატრს, როდესაც დაჰპირდა, რომ უპასუხებდა ორ ფუნდამენტურ კითხვას, რომლებიც კაცობრიობას ცნობიერების გარიჟრაჟიდან აწუხებდა. კამერები ყველა გალერეიდან მიუახლოვდნენ, დიპლომატები კი მოაჯირებს დაეყრდნენ და ფუტურისტის უკან გაშლილ მათემატიკურ ორნამენტებს მოჯადოებულნი აკვირდებოდნენ. გარეთ, გრილ ესპანურ ღამეში, წვიმამ მუზეუმის ტიტანის სახურავზე ნაზად დაიწყო კაკუნი, სანამ ისტორია გადამწყვეტ ფურცელს შლიდა.',
                }],
                uncertain: false,
            };
        },
    });

    const out = await engine.translate(bigChunk, 'ka', { mode: 'quality' });
    assert.ok(out, 'Auto-bisect must recover oversized chunk cleanly');
    const outParas = out.split(/\n\s*\n/);
    assert.equal(outParas.length, 2, 'Paragraph break must be preserved across auto-bisect');
    assert.ok(outParas[0].includes('14'));
    assert.ok(outParas[1].includes('9'));
    assert.equal(seenInputs.length, 3, '1 initial oversized attempt + 2 bisected sub-chunk calls');
    assert.ok(seenInputs[0] > 1000);
    assert.ok(seenInputs[1] < 900 && seenInputs[2] < 900);
    assert.equal(seenAnchors.length, 1, 'Second bisected half must receive first half as rolling anchor');
    assert.equal(machineCalls, 0, 'Must recover locally without touching Oracle backend');
});

test('9. Fluency-gated acceptance rejects proofread/polish candidates that drop scoreFluency or introduce Cyrillic/Latin/repetition leaks', async () => {
    const source = 'He opened the heavy wooden door and stepped into the quiet courtyard.';
    const goodDraft = 'მან მძიმე ხის კარი გააღო და ჩუმ ეზოში შეაბიჯა.';

    // 9a. Direct unit check of shouldAcceptRefinement
    const cyrillicGate = phases.shouldAcceptRefinement({
        source,
        current: goodDraft,
        candidate: 'მან კარი გააღო და дверь შეაბიჯა.',
        target: 'ka',
        assess: () => ({ ok: true }),
    });
    assert.equal(cyrillicGate.accept, false);
    assert.equal(cyrillicGate.reason, 'cyrillic_leak');

    const repetitionGate = phases.shouldAcceptRefinement({
        source,
        current: goodDraft,
        candidate: 'მან გააღო გააღო გააღო გააღო კარი.',
        target: 'ka',
        assess: () => ({ ok: true }),
    });
    assert.equal(repetitionGate.accept, false);
    assert.equal(repetitionGate.reason, 'repetition_loop');

    const regressionGate = phases.shouldAcceptRefinement({
        source,
        current: goodDraft,
        candidate: 'ის გააღო კარი და ეზოში შევიდა.',
        target: 'ka',
        assess: core.assessTranslation,
        scoreFluency: (_s, txt) => ({ score: txt === goodDraft ? 92 : 70, suggestions: [] }),
    });
    assert.equal(regressionGate.accept, false);
    assert.equal(regressionGate.reason, 'fluency_regression');

    // 9b. End-to-end inside translation-phases: degraded proofread from a 4B model is REJECTED, keeping higher-scoring draft!
    let proofreadTried = false;
    const engineReject = phases.create({
        machine: async () => null,
        cloud: async () => null,
        localAvailable: () => true,
        cloudAvailable: () => false,
        assess: core.assessTranslation,
        preferLocal: true,
        modelProfile: lmStudio.classifyLocalModelProfile('qwen3-4b'),
        diagnose: () => ({ score: 80, criticalCount: 0, majorCount: 1, issues: [{ severity: 'major', rule: 'style', span: '', message: 'polish' }], needsRepair: true }),
        scoreFluency: (_s, txt) => ({
            score: txt.includes('ჩუმ ეზოში') ? 82 : 64,
            suggestions: ['improve flow'],
        }),
        local: async (prompt) => {
            if (prompt.startsWith('Re-check')) {
                proofreadTried = true;
                // Model hallucinates a lower-fluency rewrite
                return { paragraphs: [{ id: 0, text: 'მან გააკეთა გაღება კარისა და შევიდა სხვაგან.' }], uncertain: false };
            }
            return { paragraphs: [{ id: 0, text: goodDraft }], uncertain: false };
        },
    });
    const kept = await engineReject.translate(source, 'ka');
    assert.equal(proofreadTried, true);
    assert.equal(kept, goodDraft, 'Must keep higher-scoring candidate when proofread drops scoreFluency');

    // 9c. Genuine improvement (+10 fluency, 0 regressions) IS accepted!
    const elevated = 'მან მძიმე ხის კარი შეაღო და მყუდრო ეზოში შეაბიჯა.';
    const engineAccept = phases.create({
        machine: async () => null,
        cloud: async () => null,
        localAvailable: () => true,
        cloudAvailable: () => false,
        assess: core.assessTranslation,
        preferLocal: true,
        modelProfile: lmStudio.classifyLocalModelProfile('qwen3-30b-a3b'),
        scoreFluency: (_s, txt) => ({
            score: txt === elevated ? 95 : 78,
            suggestions: txt === elevated ? [] : ['elevate verb'],
        }),
        local: async (prompt) => {
            if (prompt.startsWith('Re-check')) return { paragraphs: [{ id: 0, text: elevated }], uncertain: false };
            return { paragraphs: [{ id: 0, text: goodDraft }], uncertain: false };
        },
    });
    assert.equal(await engineAccept.translate(source, 'ka'), elevated);
});

test('10. translation-machine.js respects 429 Retry-After with jitter and skips Oracle backend completely in preferLocal/localLmStudio mode', async () => {
    // 10a. parseRetryAfterMs handles numeric seconds and HTTP dates
    assert.equal(machine.parseRetryAfterMs('3'), 3000);
    assert.equal(machine.parseRetryAfterMs(new Response('', { status: 429, headers: { 'Retry-After': '2.5' } })), 2500);
    const futureDate = new Date(1000000 + 4000).toUTCString();
    assert.equal(machine.parseRetryAfterMs(futureDate, 1000000), 4000);

    // 10b. 429 Retry-After triggers paced sleep with jitter and retries ONCE cleanly
    const sleepWaits = [];
    let serverHits = 0;
    const pacedMachine = machine.create({
        server: '/api/server-translate',
        assess: core.assessTranslation,
        random: () => 0.5, // deterministic jitter
        retryJitterMs: 200,
        sleep: async (ms) => { sleepWaits.push(ms); },
        fetchImpl: async () => {
            serverHits++;
            if (serverHits === 1) {
                return new Response(JSON.stringify({ detail: 'Rate limited' }), {
                    status: 429,
                    headers: { 'Retry-After': '2', 'Content-Type': 'application/json' },
                });
            }
            return new Response(JSON.stringify({
                success: true,
                engine: 'kona2',
                translated: 'მან წიგნი წაიკითხა.',
            }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        },
    });
    const pacedOut = await pacedMachine.translate('He read the book.', 'en', 'ka');
    assert.equal(pacedOut, 'მან წიგნი წაიკითხა.');
    assert.equal(serverHits, 2);
    assert.equal(sleepWaits.length, 1);
    assert.ok(sleepWaits[0] >= 2000 && sleepWaits[0] <= 2200, `Expected 2000..2200ms jittered Retry-After wait, got ${sleepWaits[0]}`);

    // 10c. preferLocal / localLmStudio mode skips Oracle /api/server-translate, Google, and MyMemory completely
    let remoteCalls = 0;
    let lmDirectCalls = 0;
    const mockLm = {
        available: () => true,
        enabled: () => true,
        getModelProfile: () => lmStudio.classifyLocalModelProfile('qwen3-30b-a3b'),
        translateDirect: async () => {
            lmDirectCalls++;
            return 'მან წიგნი წაიკითხა.';
        },
    };
    const localFirstMachine = machine.create({
        server: '/api/server-translate',
        assess: core.assessTranslation,
        preferLocal: true,
        lmStudio: mockLm,
        fetchImpl: async () => { remoteCalls++; return new Response('', { status: 500 }); },
    });
    assert.equal(await localFirstMachine.translate('He read the book.', 'en', 'ka'), 'მან წიგნი წაიკითხა.');
    assert.equal(lmDirectCalls, 1);
    assert.equal(remoteCalls, 0, 'preferLocal mode must make ZERO remote backend/Google/MyMemory calls');

    // When local fails without allowBackendFallback, still ZERO remote backend calls!
    const failingLocalMachine = machine.create({
        server: '/api/server-translate',
        assess: core.assessTranslation,
        localLmStudio: true,
        lmStudio: { available: () => true, enabled: () => true, translateDirect: async () => null },
        fetchImpl: async () => { remoteCalls++; return new Response('', { status: 200 }); },
    });
    assert.equal(await failingLocalMachine.translate('Another sentence.', 'en', 'ka'), null);
    assert.equal(remoteCalls, 0, 'localLmStudio mode without allowBackendFallback must make ZERO remote calls on local failure');
});

test('11. local-translation.js LLM mode enforces FIFO serial queue, strips <think>, handles 400 fallback, and supports KA->EN', async () => {
    let inFlight = 0, maxConcurrent = 0;
    let sawKwargs = false;
    const storage = createStorage();
    const api = localTrans.create({
        storage,
        owner: () => 'alice',
        retryBackoffMs: 5,
        fetchImpl: async (url, init) => {
            if (url.endsWith('/health')) return new Response('', { status: 404 });
            if (url.endsWith('/v1/models')) return new Response(JSON.stringify({ data: [{ id: 'qwen3-14b' }] }), { status: 200 });
            const body = JSON.parse(init.body);
            if (body.chat_template_kwargs) {
                sawKwargs = true;
                return new Response('bad param', { status: 400 });
            }
            inFlight++;
            maxConcurrent = Math.max(maxConcurrent, inFlight);
            await new Promise(r => setTimeout(r, 20));
            inFlight--;
            const userMsg = body.messages[body.messages.length - 1].content;
            const out = userMsg.includes('Georgian into natural, idiomatic English')
                ? '<think>translate ka->en</think>Nino opened the door.'
                : '<think>translate en->ka</think>მან კარი გააღო.';
            return new Response(JSON.stringify({ choices: [{ message: { content: out } }] }), { status: 200 });
        },
    });

    await api.connect('http://localhost:1234', '');
    assert.equal(api.getModelProfile().tier, 'medium');
    assert.equal(api.getModelProfile().reasoning, true);

    const [kaOut, enOut] = await Promise.all([
        api.translate('She opened the door.', 'en', 'ka'),
        api.translate('ნინომ კარი გააღო.', 'ka', 'en'),
    ]);
    assert.equal(kaOut, 'მან კარი გააღო.');
    assert.equal(enOut, 'Nino opened the door.');
    assert.equal(sawKwargs, true);
    assert.equal(maxConcurrent, 1, 'local-translation.js must serialize concurrent LLM requests');
    assert.equal(api.getHealthMetrics().healthy, true);
});

test('12. Live browser Smart-Brain integration: real EngbotChapterContext.buildChunkTargetedHints & EngbotPack.selectPromptBlocks wire seamlessly into KV-cached local pipeline', async () => {
    const chapterCtx = require('../static/chapter-context.js');
    const enginePack = require('../static/engine-pack.js');
    const prevCtx = globalThis.EngbotChapterContext;
    const prevPack = globalThis.EngbotPack;
    globalThis.EngbotChapterContext = chapterCtx;
    globalThis.EngbotPack = enginePack;

    try {
        enginePack.setPack('en', {
            version: 13,
            items: [
                { type: 'prompt_block', text: 'Never confuse კედარი (cedar) with კედელი (wall). Queen Tamar built churches in medieval Georgia.' },
                { type: 'prompt_block', text: 'Preserve exact Georgian evidential mood and pronoun gender agreement.' },
            ],
        });

        const smallProfile = lmStudio.classifyLocalModelProfile('qwen3-4b');
        const largeProfile = lmStudio.classifyLocalModelProfile('qwen3-30b-a3b');

        const kvSmall = phases.buildKvPrompt('draft', {
            source: 'ნინო მიადგა მცხეთას და მეფეს აუშენებია ტაძარი უძველესი კედრის ადგილას.',
            target: 'en',
            sourceLang: 'ka',
            modelProfile: smallProfile,
        });
        assert.ok(!kvSmall.systemPrompt.includes('Queen Tamar'), 'forSmallModel:true must filter Queen Tamar out of system pack blocks');
        assert.ok(kvSmall.userPrompt.includes('[Chunk Locks'), 'Real EngbotChapterContext.buildChunkTargetedHints must inject [Chunk Locks] into userPrompt');
        assert.ok(!kvSmall.userPrompt.includes('[Chunk Locks]\n[Chunk Locks'), 'Must not double-wrap [Chunk Locks — ...] header');

        const kvLarge1 = phases.buildKvPrompt('draft', {
            source: 'Venture capital follows a power law across software startups.',
            target: 'ka',
            sourceLang: 'en',
            chapterBrief: 'Domain: technology_ai_business',
            modelProfile: largeProfile,
        });
        const kvLarge2 = phases.buildKvPrompt('draft', {
            source: 'A feedback loop accelerates self-correcting systems over time.',
            target: 'ka',
            sourceLang: 'en',
            chapterBrief: 'Domain: technology_ai_business',
            modelProfile: largeProfile,
        });
        assert.equal(kvLarge1.systemPrompt, kvLarge2.systemPrompt, 'Real chapter-context + pack must keep systemPrompt 100% byte-identical across chunks');
        assert.ok(kvLarge1.userPrompt.includes('ხარისხობრივი კანონი') || kvLarge1.userPrompt.includes('ვენჩურული კაპიტალი'), 'Nonfiction chunk locks injected for chunk 1');
        assert.ok(kvLarge2.userPrompt.includes('უკუკავშირის მარყუჟი') || kvLarge2.userPrompt.includes('თვითკორექტირებადი'), 'Nonfiction chunk locks injected for chunk 2');
    } finally {
        globalThis.EngbotChapterContext = prevCtx;
        globalThis.EngbotPack = prevPack;
    }
});

