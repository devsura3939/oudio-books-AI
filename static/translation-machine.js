(function (root, factory) {
    const api = factory(root);
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.EngbotTranslationMachine = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (root) {
    'use strict';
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
    function create({ fetchImpl = fetch, assess, offline = () => null, server = false, onEngine = () => {} } = {}) {
        const cooldown = new Map();
        const cache = new Map();
        const inFlight = new Map();
        let cacheChars = 0;
        const failures = new Map();
        function failure(provider,reason) {failures.set(provider,reason);}
        async function request(provider, url, options, signal) {
            signal?.throwIfAborted();
            if ((cooldown.get(provider) || 0) > Date.now()) {failure(provider,'temporarily paused after an earlier failure');return null;}
            try {
                const timeout = provider === 'server' ? 45000 : 8000;
                const response = await fetchImpl(url, { ...options, signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(timeout)]) : AbortSignal.timeout(timeout) });
                if (!response.ok) {
                    failure(provider,response.status===429?'rate limited':`HTTP ${response.status}`);
                    if ([401, 402, 403, 404, 429].includes(response.status) || response.status >= 500) cooldown.set(provider, Date.now() + (response.status === 429 ? 60000 : 30000));
                    return null;
                }
                return await response.json();
            } catch (_) {
                signal?.throwIfAborted();
                failure(provider,'network error or timeout');
                cooldown.set(provider, Date.now() + 30000);
                return null;
            }
        }
        function valid(src, output, target) { return typeof output === 'string' && assess(src, output, target).ok; }
        async function chunk(source, sourceLang, targetLang, signal, options = {}) {
            const adminRoute = (typeof window !== 'undefined' && window.EngbotAdminAiRoute?.get) ? window.EngbotAdminAiRoute.get('translate') : { id: 'auto', kind: 'auto', provider: null, model: null };
            const glossSig = options?.glossary ? (Array.isArray(options.glossary) ? options.glossary.length : Object.keys(options.glossary).length) : 0;
            const key = JSON.stringify([sourceLang, targetLang, adminRoute.id, options?.prefer_engine || '', options?.book_id || '', glossSig, source]);
            const cached = cache.get(key);
            if (cached && Date.now() - cached.at < 600000) { onEngine('cache'); return cached.text; }
            if (inFlight.has(key) && !signal?.aborted) {
                try {
                    const shared = await inFlight.get(key);
                    signal?.throwIfAborted();
                    if (shared) { onEngine('coalesced'); return shared; }
                } catch (_) {
                    signal?.throwIfAborted();
                }
            }
            const runChunk = async () => {
            const accept = (rawText, engine) => {
                let text = rawText;
                if (targetLang === 'ka' && typeof text === 'string' && text.trim()) {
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
                if (!valid(source, text, targetLang)) {failure(engine,`quality check: ${assess(source,text,targetLang).reason || 'invalid output'}`);return null;}
                signal?.throwIfAborted();
                const previous = cache.get(key);
                if (previous) cacheChars -= previous.size;
                const size = key.length + text.length;
                cache.delete(key); cache.set(key, { text, at: Date.now(), size }); cacheChars += size;
                while (cache.size > 512 || cacheChars > 1024000) {
                    const oldest = cache.keys().next().value;
                    cacheChars -= cache.get(oldest).size; cache.delete(oldest);
                }
                onEngine(engine); return text;
            };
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
                const forceServer = adminRoute.kind === 'server';
                if (forceServer) {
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
                if (!forceServer) try {
                    const rawSessionKey = options?.api_key || (typeof localStorage !== 'undefined' && typeof localStorage.getItem === 'function' ? (localStorage.getItem('geminiApiKey') || localStorage.getItem('lumina_saved_gemini_key') || '') : '') || (typeof globalThis !== 'undefined' && globalThis.geminiApiKey) || (typeof window !== 'undefined' && window.geminiApiKey) || '';
                    const cleanKey = String(rawSessionKey || '').trim();
                    // Only forward genuine Gemini keys to /api/server-translate; never shadow server GEMINI_API_KEY with OpenRouter/Groq/OpenAI keys.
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
                const result = data?.success !== false && accept(data?.translated, engineName);
                if (result) return result;
            }
            // Local AI Priority: if server AI is unavailable, check if a connected local LM Studio model is ready to translate
            const lmClient = (typeof globalThis !== 'undefined' && globalThis.EngbotLmStudio) || (typeof window !== 'undefined' && window.EngbotLmStudio) || (typeof root !== 'undefined' ? root.EngbotLmStudio : null);
            if (lmClient?.available?.()) {
                try {
                    const lmDirect = await lmClient.translateDirect(source, targetLang, {
                        signal,
                        contextBefore: options?.context_before || '',
                        contextAfter: options?.context_after || '',
                        timeoutMs: 45000
                    });
                    if (valid(source, lmDirect, targetLang)) {
                        const result = accept(lmDirect, 'lm_studio');
                        if (result) return result;
                    }
                } catch (_) {
                    signal?.throwIfAborted();
                }
            }
            // One Google request per complete source segment. MyMemory is a separate fallback.
            const params = new URLSearchParams({ client: 'gtx', sl: sourceLang, tl: targetLang, dt: 't', q: source });
            const google = await request('google', `https://translate.googleapis.com/translate_a/single?${params}`, {}, signal);
            const rows = google?.[0];
            if (Array.isArray(rows)) {
                const text = rows.map(row => typeof row?.[0] === 'string' ? row[0] : '').join('');
                const returnedSource = rows.every(row => typeof row?.[1] === 'string') ? rows.map(row => row[1]).join('') : null;
                const covered = returnedSource === null || returnedSource.replace(/\s/g, '') === source.replace(/\s/g, '');
                if (!covered) failure('google','incomplete source coverage');
                const result = covered && accept(text, 'google'); if (result) return result;
            }
            const memory = await complete(source, 480, async part => {
                const query = new URLSearchParams({ q: part, langpair: `${sourceLang}|${targetLang}` });
                const data = await request('mymemory', `https://api.mymemory.translated.net/get?${query}`, {}, signal);
                if (data?.quotaFinished || Number(data?.responseStatus) === 429) cooldown.set('mymemory', Date.now() + 60000);
                if (Number(data?.responseStatus) !== 200 || data?.quotaFinished) {if(data)failure('mymemory',data.quotaFinished?'quota exhausted':`service status ${data.responseStatus}`);return null;}
                const text = data?.responseData?.translatedText;
                if (/MYMEMORY WARNING|QUERY LENGTH LIMIT/i.test(text || '')) return null;
                if (!valid(part,text,targetLang)) {failure('mymemory',`quality check: ${assess(part,text,targetLang).reason || 'invalid output'}`);return null;}
                return text;
            }, signal);
            if (memory) { const result = accept(memory, 'mymemory'); if (result) return result; }
            // Optional self-hosted model failures must still allow emergency AI
            // handling in the caller. Never treat a dictionary as a translator.
            let fallback = null;
            try { fallback = await offline(source, sourceLang, targetLang, signal); }
            catch (_) { signal?.throwIfAborted(); }
            signal?.throwIfAborted();
            // The connected model can be replaced independently of the app.
            if (valid(source, fallback, targetLang)) { onEngine('offline'); return fallback; }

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
            for (const paragraph of String(text).split(/(\n\s*\n)/)) {
                if (!paragraph.trim()) { outputs.push(paragraph); continue; }
                const result = await complete(paragraph, 4500, part => chunk(part, sourceLang, targetLang, signal, options), signal);
                if (result === null) return null;
                outputs.push(result);
            }
            return outputs.join('');
        }
        function resetCooldowns() { cooldown.clear(); }
        function unpause(provider) { if (provider) cooldown.delete(provider); else cooldown.clear(); }
        return {
            translate,
            failures: () => Array.from(failures, ([provider, reason]) => ({ provider, reason })),
            clear: () => { cache.clear(); cacheChars = 0; cooldown.clear(); failures.clear(); },
            resetCooldowns,
            unpause
        };
    }
    return { partition, complete, create };
});
