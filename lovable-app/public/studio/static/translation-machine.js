(function (root, factory) {
    const api = factory(root);
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.EngbotTranslationMachine = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (root) {
    'use strict';
    const SERVER_REQUEST_TIMEOUT_MS = 105000;
    const encoder = new TextEncoder();
    function utf8CharBytes(cp) {
        if (cp <= 0x7F) return 1;
        if (cp <= 0x7FF) return 2;
        if (cp <= 0xFFFF) return 3;
        return 4;
    }
    // Exact UTF-8 partitions: provider limits count bytes, not Georgian letters.
    function partition(text, maxBytes) {
        if (!Number.isInteger(maxBytes) || maxBytes < 4) throw new Error('Invalid translation byte limit');
        const str = String(text || '');
        const parts = [];
        let offset = 0;
        const len = str.length;
        while (offset < len) {
            let bytes = 0, end = offset, boundary = offset;
            while (end < len) {
                const cp = str.codePointAt(end);
                const charLen = cp > 0xFFFF ? 2 : 1;
                const size = utf8CharBytes(cp);
                if (bytes + size > maxBytes) break;
                bytes += size;
                const ch = str.slice(end, end + charLen);
                end += charLen;
                if (/\s/u.test(ch)) boundary = end;
            }
            if (end < len && boundary > offset + (end - offset) / 2) end = boundary;
            parts.push(str.slice(offset, end));
            offset = end;
        }
        return parts;
    }
    async function complete(text, maxBytes, translate, signal) {
        const outputs = [];
        for (const part of partition(text, maxBytes)) {
            signal?.throwIfAborted();
            if (!part.trim()) { outputs.push(part); continue; }
            const value = await translate(part.trim());
            signal?.throwIfAborted();
            if (typeof value !== 'string' || !value.trim()) return null;
            outputs.push((part.match(/^\s*/u)?.[0] || '') + value.trim() + (part.match(/\s*$/u)?.[0] || ''));
        }
        return outputs.join('');
    }
    function parseRetryAfterMs(responseOrHeader, nowMs = Date.now()) {
        if (responseOrHeader === null || responseOrHeader === undefined) return null;
        let raw = responseOrHeader;
        if (typeof responseOrHeader === 'object' && responseOrHeader.headers && typeof responseOrHeader.headers.get === 'function') {
            raw = responseOrHeader.headers.get('retry-after') || responseOrHeader.headers.get('Retry-After');
        }
        if (raw === null || raw === undefined || raw === '') return null;
        const str = String(raw).trim();
        if (!str) return null;
        if (/^\d+(?:\.\d+)?$/.test(str)) {
            const ms = Math.round(Number(str) * 1000);
            return Number.isFinite(ms) ? Math.max(0, Math.min(120000, ms)) : null;
        }
        const parsedDate = Date.parse(str);
        if (Number.isFinite(parsedDate)) {
            const delta = parsedDate - nowMs;
            return Math.max(0, Math.min(120000, Math.round(delta)));
        }
        return null;
    }
    function defaultSleepWithSignal(ms, signal) {
        if (signal?.aborted) {
            const err = signal.reason instanceof Error ? signal.reason : Object.assign(new Error('Aborted'), { name: 'AbortError' });
            return Promise.reject(err);
        }
        const wait = Math.max(0, Number(ms) || 0);
        if (!wait) return Promise.resolve();
        return new Promise((resolve, reject) => {
            let timer;
            const onAbort = () => {
                clearTimeout(timer);
                const err = signal.reason instanceof Error ? signal.reason : Object.assign(new Error('Aborted'), { name: 'AbortError' });
                reject(err);
            };
            if (signal) signal.addEventListener('abort', onAbort, { once: true });
            timer = setTimeout(() => {
                if (signal) signal.removeEventListener('abort', onAbort);
                resolve();
            }, wait);
        });
    }
    function create({
        fetchImpl = fetch,
        assess,
        offline = () => null,
        server = false,
        serverAccessToken = null,
        onEngine = () => {},
        preferLocal = false,
        localLmStudio = false,
        allowBackendFallback = false,
        lmStudio = null,
        maxRetryWaitMs = 15000,
        retryJitterMs = 350,
        now = Date.now,
        random = Math.random,
        sleep = null,
    } = {}) {
        const cooldown = new Map();
        const nextAllowedAt = new Map();
        const cache = new Map();
        const inFlight = new Map();
        let cacheChars = 0;
        const failures = new Map();
        const sleepFn = typeof sleep === 'function' ? sleep : defaultSleepWithSignal;

        function failure(provider, reason) { failures.set(provider, reason); }

        async function request(provider, url, options, signal) {
            signal?.throwIfAborted();
            if ((cooldown.get(provider) || 0) > now()) {
                failure(provider, 'temporarily paused after an earlier failure');
                return null;
            }
            const maxAttempts = provider === 'server' ? 2 : 1;
            for (let attempt = 1; attempt <= maxAttempts; attempt++) {
                signal?.throwIfAborted();
                const paceAt = nextAllowedAt.get(provider) || 0;
                if (provider === 'server' && paceAt > now()) {
                    await sleepFn(Math.min(maxRetryWaitMs, paceAt - now()), signal);
                    signal?.throwIfAborted();
                }
                const ctrl = new AbortController();
                let timer;
                const onParent = () => ctrl.abort(signal.reason);
                if (signal) signal.addEventListener('abort', onParent, { once: true });
                try {
                    const timeout = provider === 'server' ? SERVER_REQUEST_TIMEOUT_MS : 8000;
                    timer = setTimeout(() => ctrl.abort(Object.assign(new Error('Request timed out'), { name: 'TimeoutError' })), timeout);
                    const response = await fetchImpl(url, { ...options, signal: ctrl.signal });
                    clearTimeout(timer);
                    if (signal) signal.removeEventListener('abort', onParent);

                    if (!response.ok) {
                        let retryMs = parseRetryAfterMs(response, now());
                        if (retryMs === null && (response.status === 429 || response.status === 503)) {
                            try {
                                const errBody = await response.clone().json();
                                const sec = Number(errBody?.retry_after_sec ?? errBody?.retryAfterSec ?? errBody?.engine_status?.retry_after_sec);
                                if (Number.isFinite(sec) && sec > 0) retryMs = Math.min(120000, Math.round(sec * 1000));
                            } catch (_) {}
                        }
                        if (provider === 'server' && (response.status === 429 || response.status === 503)) {
                            const baseWait = retryMs !== null ? retryMs : (response.status === 429 ? 2000 : 1000);
                            const jitter = Math.round(random() * Math.min(retryJitterMs, Math.max(50, baseWait * 0.25)));
                            const pacedWait = baseWait + jitter;
                            nextAllowedAt.set(provider, now() + pacedWait);
                            if (attempt < maxAttempts && baseWait <= maxRetryWaitMs) {
                                await sleepFn(pacedWait, signal);
                                // Clear the pacing slot we just waited out so attempt 2 runs immediately without double-sleeping
                                nextAllowedAt.delete(provider);
                                continue;
                            }
                            failure(provider, response.status === 429 ? 'rate limited' : `HTTP ${response.status}`);
                            cooldown.set(provider, now() + Math.max(pacedWait, response.status === 429 ? 15000 : 10000));
                            return null;
                        }
                        failure(provider, response.status === 429 ? 'rate limited' : `HTTP ${response.status}`);
                        if ([401, 402, 403, 404, 429].includes(response.status) || response.status >= 500) {
                            const cdMs = retryMs !== null ? Math.max(retryMs, 5000) : (response.status === 429 ? 60000 : 30000);
                            cooldown.set(provider, now() + cdMs);
                        }
                        return null;
                    }
                    const jsonData = await response.json();
                    if (provider === 'server' && jsonData && typeof jsonData === 'object') {
                        const hintSec = Number(jsonData.retry_after_sec ?? jsonData.engine_status?.retry_after_sec ?? 0);
                        if (Number.isFinite(hintSec) && hintSec > 0) {
                            nextAllowedAt.set(provider, now() + Math.min(10000, Math.round(hintSec * 1000)));
                        }
                    }
                    return jsonData;
                } catch (_) {
                    clearTimeout(timer);
                    if (signal) signal.removeEventListener('abort', onParent);
                    signal?.throwIfAborted();
                    failure(provider, 'network error or timeout');
                    cooldown.set(provider, now() + 30000);
                    return null;
                }
            }
            return null;
        }

        function valid(src, output, target) { return typeof output === 'string' && assess(src, output, target).ok; }

        async function chunk(source, sourceLang, targetLang, signal, options = {}) {
            const adminRoute = (typeof window !== 'undefined' && window.EngbotAdminAiRoute?.get) ? window.EngbotAdminAiRoute.get('translate') : { id: 'auto', kind: 'auto', provider: null, model: null };
            const isLocalOnly = Boolean(options?.localOnly || options?.local_only || options?.prefer_engine === 'local_only');
            const isLocalPrimaryMode = Boolean(
                isLocalOnly ||
                preferLocal ||
                localLmStudio ||
                options?.preferLocal ||
                options?.prefer_local ||
                options?.localLmStudio ||
                options?.prefer_engine === 'lm_studio' ||
                adminRoute.kind === 'local'
            );
            const backendFallbackOk = !isLocalOnly && Boolean(options?.allowBackendFallback !== undefined ? options.allowBackendFallback : allowBackendFallback);
            const localClient = lmStudio || options.lmStudio || root?.EngbotLmStudio;
            const packVersion = root?.EngbotPack?.version?.(targetLang) || 0;
            const contextFields = [
                'context_before', 'context_after', 'chapter_context', 'chapter_brief', 'chapterBrief',
                'full_chapter_sample', 'prev_en', 'prev_ka', 'glossary', 'book_title', 'task_tier',
                'prefer_engine', 'force_model', 'packGuidance', 'pack_guidance', 'chunkHints', 'chunk_hints',
                'complexity', 'hybrid_polish', 'use_nllb_reference', 'nativeOnly',
            ];
            const key = JSON.stringify([
                sourceLang, targetLang, adminRoute.id, isLocalPrimaryMode, isLocalOnly, backendFallbackOk,
                options.book_id || '', localClient?.settings?.()?.model || '', packVersion,
                ...contextFields.map(field => options[field]), source,
            ]);
            const acceptedEngine = engine => {
                options.onAcceptedEngine?.(engine);
                onEngine(engine);
            };
            const cached = cache.get(key);
            if (cached && now() - cached.at < 600000) { acceptedEngine('cache'); return cached.text; }
            if (inFlight.has(key) && !signal?.aborted) {
                try {
                    const shared = await inFlight.get(key);
                    signal?.throwIfAborted();
                    if (shared) { acceptedEngine('coalesced'); return shared; }
                } catch (_) {
                    signal?.throwIfAborted();
                }
            }
            const runChunk = async () => {
                const accept = (rawText, engine) => {
                    let text = rawText;
                    if (targetLang === 'ka' && typeof text === 'string' && text.trim()) {
                        const repairAligned = (typeof root !== 'undefined' && root?.repairSourceAlignedGeorgian) ||
                                              (typeof globalThis !== 'undefined' && globalThis.repairSourceAlignedGeorgian) ||
                                              (typeof window !== 'undefined' && window.repairSourceAlignedGeorgian);
                        if (typeof repairAligned === 'function') {
                            try {
                                const aligned = repairAligned(source, text, options?.chapter_context || null);
                                if (typeof aligned === 'string' && aligned.trim() && valid(source, aligned, targetLang)) text = aligned;
                            } catch (_) {}
                        }
                        const elevateKa = (typeof root !== 'undefined' && root?.elevateGeorgianNativeStyle) ||
                                          (typeof globalThis !== 'undefined' && globalThis.elevateGeorgianNativeStyle) ||
                                          (typeof window !== 'undefined' && window.elevateGeorgianNativeStyle);
                        if (typeof elevateKa === 'function') {
                            try {
                                const elevated = elevateKa(text, source);
                                if (typeof elevated === 'string' && elevated.trim() && valid(source, elevated, targetLang)) text = elevated;
                            } catch (_) {}
                        }
                        const polisher = (typeof root !== 'undefined' && root.applyKaRuleEngine) ||
                                         (typeof globalThis !== 'undefined' && globalThis.applyKaRuleEngine) ||
                                         (typeof window !== 'undefined' && window.applyKaRuleEngine);
                        if (typeof polisher === 'function') {
                            try { text = polisher(text); } catch (_) {}
                        } else {
                            const synth = (typeof root !== 'undefined' && root.synthesizeGeorgianMorphology) ||
                                          (typeof globalThis !== 'undefined' && globalThis.synthesizeGeorgianMorphology) ||
                                          (typeof window !== 'undefined' && window.synthesizeGeorgianMorphology);
                            if (typeof synth === 'function') {
                                try { text = synth(text); } catch (_) {}
                            }
                        }
                    } else if (targetLang === 'en' && sourceLang === 'ka' && typeof text === 'string' && text.trim()) {
                        const enCleaner = (typeof root !== 'undefined' && (root.cleanKaToEnTranslation || root.EngbotEnglishLinguistics?.cleanKaToEnTranslation)) ||
                                          (typeof globalThis !== 'undefined' && (globalThis.cleanKaToEnTranslation || globalThis.EngbotEnglishLinguistics?.cleanKaToEnTranslation)) ||
                                          (typeof window !== 'undefined' && (window.cleanKaToEnTranslation || window.EngbotEnglishLinguistics?.cleanKaToEnTranslation));
                        if (typeof enCleaner === 'function') {
                            try {
                                const cleaned = enCleaner(source, text);
                                if (typeof cleaned === 'string' && cleaned.trim()) text = cleaned;
                            } catch (_) {}
                        }
                    }
                    if (!valid(source, text, targetLang)) { failure(engine, `quality check: ${assess(source, text, targetLang).reason || 'invalid output'}`); return null; }
                    signal?.throwIfAborted();
                    const previous = cache.get(key);
                    if (previous) cacheChars -= previous.size;
                    const size = key.length + text.length;
                    cache.delete(key); cache.set(key, { text, at: now(), size }); cacheChars += size;
                    while (cache.size > 512 || cacheChars > 1024000) {
                        const oldest = cache.keys().next().value;
                        cacheChars -= cache.get(oldest).size; cache.delete(oldest);
                    }
                    acceptedEngine(engine); return text;
                };

                const lmClient = lmStudio || options?.lmStudio
                    || (typeof globalThis !== 'undefined' && globalThis.EngbotLmStudio)
                    || (typeof window !== 'undefined' && window.EngbotLmStudio)
                    || (typeof root !== 'undefined' ? root.EngbotLmStudio : null);

                // Local-Primary / Local-Only Mode: route directly to LM Studio and skip Oracle backend completely!
                const nativeOnly = !!options.nativeOnly;
                if (isLocalPrimaryMode) {
                    if (lmClient?.available?.() || (isLocalOnly && lmClient?.enabled?.())) {
                        try {
                            options.onAttempt?.('LM Studio · Direct translation');
                            const lmProfile = lmClient.getModelProfile?.();
                            const lmDirect = await lmClient.translateDirect(source, targetLang, {
                                signal,
                                contextBefore: options?.context_before || '',
                                contextAfter: options?.context_after || '',
                                chapterBrief: options?.chapter_brief || options?.chapterBrief || (options?.chapter_context?.briefText || ''),
                                glossary: typeof options?.glossary === 'string' ? options.glossary : '',
                                packGuidance: options?.packGuidance || options?.pack_guidance || '',
                                chunkHints: options?.chunkHints || options?.chunk_hints || '',
                                timeoutMs: options?.timeoutMs || lmProfile?.timeoutMs || 120000,
                            });
                            if (valid(source, lmDirect, targetLang)) {
                                const result = accept(lmDirect, 'lm_studio');
                                if (result) return result;
                            }
                        } catch (_) {
                            signal?.throwIfAborted();
                        }
                    }
                    if (!backendFallbackOk) {
                        failure('lm_studio', lmClient?.available?.() ? 'local model returned no acceptable translation' : 'LM Studio unavailable');
                        return null;
                    }
                }

                const serverEndpoint = typeof server === 'string' && server ? server : (server ? '/api/server-translate' : null);
                if (serverEndpoint) {
                    const preferredEngine = (typeof localStorage !== 'undefined' && typeof localStorage.getItem === 'function' && localStorage.getItem('luminaPreferredTranslationEngine')) || (targetLang === 'ka' ? 'kona' : 'auto');
                    const phasesApi = (typeof globalThis !== 'undefined' && globalThis.EngbotTranslationPhases) || (typeof root !== 'undefined' && root.EngbotTranslationPhases) || null;
                    const complexity = typeof options?.complexity === 'number'
                        ? options.complexity
                        : (typeof phasesApi?.complexityScore === 'function' ? phasesApi.complexityScore(source) : undefined);
                    const taskTier = options?.task_tier || (typeof complexity === 'number' ? (complexity >= 28 ? 'big' : 'small') : 'auto');
                    const payload = { text: source, source_lang: sourceLang, target_lang: targetLang, prefer_engine: options?.prefer_engine || preferredEngine, task_tier: taskTier };
                    if (typeof complexity === 'number') payload.complexity = complexity;
                    if (options?.context_before) payload.context_before = options.context_before;
                    if (options?.context_after) payload.context_after = options.context_after;
                    if (options?.glossary) payload.glossary = options.glossary;
                    if (options?.book_id) payload.book_id = options.book_id;
                    if (options?.book_title) payload.book_title = options.book_title;
                    if (options?.chapter_context) payload.chapter_context = options.chapter_context;
                    if (options?.full_chapter_sample) payload.full_chapter_sample = options.full_chapter_sample;
                    if (options?.prev_en) payload.prev_en = options.prev_en;
                    if (options?.prev_ka) payload.prev_ka = options.prev_ka;
                    let gemModel = options?.gemini_model;
                    if (!gemModel) {
                        try {
                            if (typeof localStorage !== 'undefined' && typeof localStorage.getItem === 'function') {
                                gemModel = localStorage.getItem('geminiModel') || '';
                            }
                        } catch (_) {}
                    }
                    if (gemModel && String(gemModel).trim()) {
                        payload.gemini_model = String(gemModel).trim();
                    }
                    const headers = { 'Content-Type': 'application/json' };
                    if (payload.book_id && serverAccessToken) {
                        const token = await serverAccessToken();
                        signal?.throwIfAborted();
                        if (token) headers.Authorization = `Bearer ${token}`;
                    }
                    const forceServer = adminRoute.kind === 'server';
                    if (nativeOnly) {
                        payload.native_only = true;
                        payload.force_server = true;
                        payload.prefer_engine = 'nllb';
                        delete payload.gemini_model;
                        options.onAttempt?.('Server AI · NLLB with native model fallback');
                    } else if (forceServer) {
                        payload.force_server = true;
                        payload.prefer_engine = options?.prefer_engine || (adminRoute.provider === 'google' ? 'server_google' : (['nllb', 'hybrid_nllb_kona', 'translategemma_hybrid'].includes(adminRoute.provider) ? adminRoute.provider : 'server_kona'));
                        if (adminRoute.model) {
                            payload.force_model = adminRoute.model;
                            headers['X-Force-Model'] = String(adminRoute.model);
                        }
                    }
                    if (payload.prefer_engine) headers['X-Prefer-Engine'] = String(payload.prefer_engine);
                    if (payload.task_tier) headers['X-Task-Tier'] = String(payload.task_tier);
                    if (payload.gemini_model) headers['X-Gemini-Model'] = String(payload.gemini_model);
                    if (!forceServer && !nativeOnly) try {
                        const rawSessionKey = options?.api_key || (typeof localStorage !== 'undefined' && typeof localStorage.getItem === 'function' ? (localStorage.getItem('geminiApiKey') || localStorage.getItem('lumina_saved_gemini_key') || '') : '') || (typeof globalThis !== 'undefined' && globalThis.geminiApiKey) || (typeof window !== 'undefined' && window.geminiApiKey) || '';
                        const cleanKey = String(rawSessionKey || '').trim();
                        const isNonGeminiKey = /^(?:sk-or-|gsk_|sk-proj-|sk-ant-)/i.test(cleanKey);
                        if (cleanKey && !isNonGeminiKey) {
                            payload.api_key = cleanKey;
                            headers['X-Goog-Api-Key'] = cleanKey;
                            headers['X-Gemini-Key'] = cleanKey;
                        }
                        const customUrl = options?.checker_url || (typeof localStorage !== 'undefined' ? (localStorage.getItem('customProviderUrl') || '') : '');
                        if (customUrl) payload.checker_url = customUrl.trim();
                        const customModel = options?.checker_model || (typeof localStorage !== 'undefined' ? (localStorage.getItem('customProviderModel') || '') : '');
                        if (customModel) payload.checker_model = customModel.trim();
                    } catch (_) { /* ignore storage errors */ }
                    const data = await request('server', serverEndpoint, { method: 'POST', headers, body: JSON.stringify(payload) }, signal);
                    const engineName = data?.engine || 'server';
                    const result = data?.success !== false && !data?.needs_review && accept(data?.translated, engineName);
                    if (result) return result;
                }
                // Local AI emergency fallback when server AI is unavailable (if not already tried above)
                if (!isLocalPrimaryMode && lmClient?.available?.()) {
                    try {
                        const lmProfile = lmClient.getModelProfile?.();
                        const lmDirect = await lmClient.translateDirect(source, targetLang, {
                            signal,
                            contextBefore: options?.context_before || '',
                            contextAfter: options?.context_after || '',
                            timeoutMs: lmProfile?.timeoutMs || 60000
                        });
                        if (valid(source, lmDirect, targetLang)) {
                            const result = accept(lmDirect, 'lm_studio');
                            if (result) return result;
                        }
                    } catch (_) {
                        signal?.throwIfAborted();
                    }
                }
                if (!nativeOnly) {
                    // One Google request per complete source segment. MyMemory is a separate fallback.
                    const params = new URLSearchParams({ client: 'gtx', sl: sourceLang, tl: targetLang, dt: 't', q: source });
                    const google = await request('google', `https://translate.googleapis.com/translate_a/single?${params}`, {}, signal);
                    const rows = google?.[0];
                    if (Array.isArray(rows)) {
                        const text = rows.map(row => typeof row?.[0] === 'string' ? row[0] : '').join('');
                        const returnedSource = rows.every(row => typeof row?.[1] === 'string') ? rows.map(row => row[1]).join('') : null;
                        const covered = returnedSource === null || returnedSource.replace(/\s/g, '') === source.replace(/\s/g, '');
                        if (!covered) failure('google', 'incomplete source coverage');
                        const result = covered && accept(text, 'google'); if (result) return result;
                    }
                    const memory = await complete(source, 480, async part => {
                        const query = new URLSearchParams({ q: part, langpair: `${sourceLang}|${targetLang}` });
                        const data = await request('mymemory', `https://api.mymemory.translated.net/get?${query}`, {}, signal);
                        if (data?.quotaFinished || Number(data?.responseStatus) === 429) cooldown.set('mymemory', now() + 60000);
                        if (Number(data?.responseStatus) !== 200 || data?.quotaFinished) { if (data) failure('mymemory', data.quotaFinished ? 'quota exhausted' : `service status ${data.responseStatus}`); return null; }
                        const text = data?.responseData?.translatedText;
                        if (/MYMEMORY WARNING|QUERY LENGTH LIMIT/i.test(text || '')) return null;
                        if (!valid(part, text, targetLang)) { failure('mymemory', `quality check: ${assess(part, text, targetLang).reason || 'invalid output'}`); return null; }
                        return text;
                    }, signal);
                    if (memory) { const result = accept(memory, 'mymemory'); if (result) return result; }
                }
                let fallback = null;
                try { fallback = await offline(source, sourceLang, targetLang, signal); }
                catch (_) { signal?.throwIfAborted(); }
                signal?.throwIfAborted();
                if (valid(source, fallback, targetLang)) { acceptedEngine('offline'); return fallback; }

                return null;
            };
            const promise = runChunk();
            inFlight.set(key, promise);
            try {
                return await promise;
            } finally {
                if (inFlight.get(key) === promise) inFlight.delete(key);
            }
        }
        async function translate(text, sourceLang, targetLang, signal, options = {}) {
            failures.clear();
            signal?.throwIfAborted();
            if (!String(text || '').trim()) return '';
            if (sourceLang === targetLang) return text;
            const outputs = [];
            const accepted = new Set();
            const perPart = {...options, onAcceptedEngine: engine => accepted.add(engine)};
            for (const paragraph of String(text).split(/(\n\s*\n)/)) {
                if (!paragraph.trim()) { outputs.push(paragraph); continue; }
                const result = await complete(paragraph, 4500, part => chunk(part, sourceLang, targetLang, signal, perPart), signal);
                if (result === null) return null;
                outputs.push(result);
            }
            if (accepted.size) options.onAcceptedEngine?.(accepted.size === 1 ? accepted.values().next().value : 'mixed');
            return outputs.join('');
        }
        function resetCooldowns() { cooldown.clear(); nextAllowedAt.clear(); }
        function unpause(provider) {
            if (provider) { cooldown.delete(provider); nextAllowedAt.delete(provider); }
            else { cooldown.clear(); nextAllowedAt.clear(); }
        }
        return {
            translate,
            failures: () => Array.from(failures, ([provider, reason]) => ({ provider, reason })),
            clear: () => { cache.clear(); cacheChars = 0; cooldown.clear(); nextAllowedAt.clear(); failures.clear(); },
            resetCooldowns,
            unpause,
        };
    }
    return { partition, complete, create, parseRetryAfterMs, SERVER_REQUEST_TIMEOUT_MS };
});
