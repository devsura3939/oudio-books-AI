(function(root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.EngbotLmStudio = api.create({storage: root.localStorage, fetchImpl: root.fetch.bind(root), owner: () => root.getCurrentUserId?.(), document: root.document});
})(typeof window === 'undefined' ? null : window, function() {
    'use strict';

    function endpoint(value) {
        const url = new URL(String(value).trim());
        const local = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
        if (url.username || url.password || url.search || url.hash || !(url.protocol === 'https:' || local && url.protocol === 'http:')) throw Error('Use HTTPS, or http://localhost:1234 on this computer.');
        url.pathname = url.pathname.replace(/\/+$/, '').replace(/\/(?:v1(?:\/models|\/chat\/completions)?|api\/v[01]\/models)$/, '') + '/v1';
        return url.href.replace(/\/$/, '');
    }

    function modelList(data) {
        const rows = Array.isArray(data?.data) ? data.data : [];
        return [...new Set(rows.filter(row => row && typeof row.id === 'string' && !/embedding|rerank|whisper|tts/i.test(row.id)).map(row => row.id.trim()).filter(Boolean))];
    }

    function modelProfiles(data) {
        const profiles = {};
        for (const row of textModels(data)) {
            const reasoning = row.capabilities?.reasoning?.allowed_options || [];
            for (const instance of row.loaded_instances || []) {
                const context = Number(instance.config?.context_length);
                if (instance.id && Number.isFinite(context) && context >= 1024) profiles[instance.id] = {context: Math.min(context, 131072), loaded: true, reasoning};
            }
            // Advertised maximum context is not the context actually allocated by JIT.
            if (row.key && !profiles[row.key]) profiles[row.key] = {context: 4096, loaded: false, reasoning};
        }
        return profiles;
    }

    function textModels(data) {
        return Array.isArray(data?.models) ? data.models.filter(row => row && (!row.type || row.type === 'llm')) : [];
    }

    /**
     * Strips hidden reasoning blocks (<think>...</think>, <thought>...</thought>,
     * template-prefilled closing </think>, and unclosed trailing <think>...)
     * so Qwen3 / DeepSeek-R1 / QwQ chain-of-thought never leaks into book text.
     */
    function stripThinking(raw) {
        if (typeof raw !== 'string') return '';
        let out = raw;
        out = out.replace(/<(?:think|thought|reasoning)>[\s\S]*?<\/(?:think|thought|reasoning)>/gi, '');
        if (/<\/(?:think|thought|reasoning)>/i.test(out)) {
            out = out.replace(/^[\s\S]*?<\/(?:think|thought|reasoning)>/i, '');
        }
        out = out.replace(/<(?:think|thought|reasoning)>[\s\S]*$/i, '');
        return out.trim();
    }

    /**
     * Classifies a local LM Studio / OpenAI-compatible model ID into an optimal
     * execution profile so 4B–8B, 12B–14B, and 24B–70B+ models each get tailored
     * chunk sizes, generous non-aborting timeouts, strict concurrency=1 KV-cache
     * serialization, and thinking suppression when needed.
     */
    function classifyLocalModelProfile(modelId) {
        const rawId = String(modelId || '').trim();
        const lower = rawId.toLowerCase();

        let paramBillions = null;
        // 1. MoE notation like mixtral-8x7b or 8x22b
        const moeMatch = lower.match(/(?:^|[^a-z0-9])(\d+)\s*x\s*(\d+(?:\.\d+)?)\s*b(?![a-z0-9]|it)/i);
        if (moeMatch) {
            const total = Number(moeMatch[1]) * Number(moeMatch[2]);
            if (Number.isFinite(total) && total > 0) paramBillions = total;
        }
        // 2. Explicit parameter count like 30b, 27b, 32b, 70b, 24b, 14b, 12b, 8b, 4b, 3.8b, 1.5b
        //    Excludes active-param suffixes like a3b / a22b and quantizations like 4bit / 8bit.
        if (paramBillions === null) {
            const matches = [];
            const re = /(?:^|[^a-z0-9])(\d+(?:\.\d+)?)\s*b(?![a-z0-9]|it)/gi;
            let m;
            while ((m = re.exec(lower)) !== null) {
                const val = Number(m[1]);
                if (Number.isFinite(val) && val > 0 && val <= 2000) matches.push(val);
            }
            if (matches.length) paramBillions = Math.max(...matches);
        }

        const isTranslationSpecialist = /(?:kona|translategemma|towerinstruct|tower[-_]?llm|alma[-_]?r?)/i.test(lower);
        const reasoning = /(?:^|[-_/\s.:])(?:qwen\s*3(?:\.\d+)?|deepseek[-_\s]*r1|qwq|o1|o3|r1|thinking|reasoning|think)(?:$|[-_/\s.:])/i.test(lower)
            && !/(?:no[-_]?think|non[-_]?thinking)/i.test(lower);

        let tier = 'medium';
        if (paramBillions !== null) {
            if (paramBillions >= 24) tier = 'large';
            else if (paramBillions >= 10) tier = 'medium';
            else tier = 'small';
        } else if (/(?:^|[-_/\s.:])(?:qwq|deepseek[-_\s]*r1|deepseek[-_\s]*v3|command[-_\s]*a|mistral[-_\s]*large)(?:$|[-_/\s.:])/i.test(lower)) {
            tier = 'large';
            paramBillions = 32;
        } else if (/(?:^|[-_/\s.:])(?:phi[-_\s]*4|mistral[-_\s]*nemo)(?:$|[-_/\s.:])/i.test(lower)) {
            tier = 'medium';
            paramBillions = 14;
        } else if (/(?:^|[-_/\s.:])(?:kona\s*2?|kona2|translategemma|mini|tiny|nano|small)(?:$|[-_/\s.:])/i.test(lower)) {
            tier = 'small';
            paramBillions = /kona/i.test(lower) ? 3.8 : 4;
        }

        if (tier === 'large') {
            const maxChunkChars = (paramBillions !== null && paramBillions >= 65) ? 1750 : 1600;
            return {
                modelId: rawId,
                tier: 'large',
                paramBillions,
                mode: 'direct_literary',
                maxChunkChars,
                timeoutMs: 180000,
                idleTimeoutMs: 90000,
                slowThresholdMs: 120000,
                concurrency: 1,
                fullChapterBrief: true,
                useSmartProofread: true,
                forSmallModel: false,
                strictAcceptanceGate: false,
                reasoning,
                isTranslationSpecialist,
                recommendedTemperature: 0.1,
            };
        }
        if (tier === 'small') {
            return {
                modelId: rawId,
                tier: 'small',
                paramBillions,
                mode: 'draft_anchored',
                maxChunkChars: 750,
                timeoutMs: 90000,
                idleTimeoutMs: 45000,
                slowThresholdMs: 55000,
                concurrency: 1,
                fullChapterBrief: false,
                useSmartProofread: true,
                forSmallModel: true,
                strictAcceptanceGate: true,
                reasoning,
                isTranslationSpecialist,
                recommendedTemperature: 0.08,
            };
        }
        return {
            modelId: rawId,
            tier: 'medium',
            paramBillions,
            mode: 'direct_with_locks',
            maxChunkChars: 1100,
            timeoutMs: 120000,
            idleTimeoutMs: 60000,
            slowThresholdMs: 80000,
            concurrency: 1,
            fullChapterBrief: true,
            useSmartProofread: true,
            forSmallModel: false,
            strictAcceptanceGate: false,
            reasoning,
            isTranslationSpecialist,
            recommendedTemperature: 0.1,
        };
    }

    const estimateTokens = value => Math.ceil(new TextEncoder().encode(String(value || '')).length / 2);

    function abortError(reason) {
        if (reason instanceof Error && reason.name === 'AbortError') return reason;
        const err = new Error(typeof reason === 'string' && reason ? reason : 'The operation was aborted.');
        err.name = 'AbortError';
        return err;
    }

    function timeoutError(message) {
        const err = new Error(message || 'LM Studio request timed out.');
        err.name = 'TimeoutError';
        err.isTimeout = true;
        return err;
    }

    function sleepWithSignal(ms, signal) {
        if (signal?.aborted) return Promise.reject(abortError(signal.reason));
        const wait = Math.max(0, Number(ms) || 0);
        if (!wait) return Promise.resolve();
        return new Promise((resolve, reject) => {
            let timer;
            const onAbort = () => {
                clearTimeout(timer);
                reject(abortError(signal.reason));
            };
            if (signal) signal.addEventListener('abort', onAbort, {once: true});
            timer = setTimeout(() => {
                if (signal) signal.removeEventListener('abort', onAbort);
                resolve();
            }, wait);
        });
    }

    function isTransientDisconnectError(err) {
        const msg = String(err?.message || err || '');
        if (/^Offline$/i.test(msg.trim()) || /Simulated network drop/i.test(msg)) return false;
        return Boolean(
            err?.isTimeout ||
            err?.name === 'TimeoutError' ||
            /ECONNRESET|ECONNREFUSED|EPIPE|ETIMEDOUT|socket hang up|disconnect|fetch failed|timed out|timeout|network changed|aborted due to idle/i.test(msg)
        );
    }

    function create({storage, fetchImpl, owner, document, now = Date.now, cloudTimeoutMs = 12000, requestTimeoutMs, retryBackoffMs = 400}) {
        const hasExplicitTimeout = Number.isFinite(Number(requestTimeoutMs)) && Number(requestTimeoutMs) > 0;
        const defaultRequestTimeoutMs = hasExplicitTimeout ? Number(requestTimeoutMs) : 90000;
        let detected = null, discovery = null, active = null, cooldown = null, runtimeProfile = null;
        let queueTail = null;
        let queueDepth = 0;
        let generation = 0;
        let consecutiveFailures = 0;
        let totalSuccesses = 0;
        let totalFailures = 0;
        let lastErrorMessage = '';
        let lastErrorKind = '';
        const healthHistory = [];
        const unsupportedTemplateModels = new Set();
        const unsupportedNativeModels = new Set();

        const field = id => document?.getElementById(id);
        const accountKey = () => owner() ? 'engbot_lm_studio:' + owner() : null;
        const status = text => { if (field('lmStudioStatus')) field('lmStudioStatus').textContent = text; };
        function settings() { try { const key = accountKey(); return key ? JSON.parse(storage.getItem(key) || 'null') : null; } catch { return null; } }
        function headers(token, contentType = 'application/json') {
            return {
                ...(contentType ? {'Content-Type': contentType} : {}),
                ...(token ? {Authorization: 'Bearer ' + token} : {})
            };
        }
        function input() { return {url: endpoint(field('lmStudioUrl').value), token: field('lmStudioToken').value.trim()}; }
        function options(models, selected, labels = {}) {
            const select = field('lmStudioModel'); if (!select) return;
            select.replaceChildren();
            for (const id of models) { const option = document.createElement('option'); option.value = id; option.textContent = labels[id] || id; select.appendChild(option); }
            if (!models.length) { const option = document.createElement('option'); option.value = ''; option.textContent = 'Detect models to choose one'; select.appendChild(option); }
            select.value = models.includes(selected) ? selected : models[0] || '';
        }
        function recordHealth(ok, durationMs, tokens = 0, errorMsg = '', errorKind = '') {
            const dur = Math.max(1, Number(durationMs) || 1);
            healthHistory.push({ok: Boolean(ok), durationMs: dur, tokens: Math.max(0, Number(tokens) || 0), at: now()});
            if (healthHistory.length > 12) healthHistory.shift();
            if (ok) {
                consecutiveFailures = 0;
                totalSuccesses++;
                lastErrorMessage = '';
                lastErrorKind = '';
            } else {
                if (errorKind === 'timeout' || errorKind === 'connection') consecutiveFailures++;
                totalFailures++;
                if (errorMsg) lastErrorMessage = String(errorMsg);
                lastErrorKind = errorKind;
            }
        }
        function fillSettings() {
            discovery?.abort(); discovery = null; detected = null;
            const saved = settings();
            if (!field('lmStudioUrl')) return;
            field('lmStudioUrl').value = saved?.url || 'http://localhost:1234/v1';
            field('lmStudioToken').value = saved?.token || ''; field('lmStudioToken').type = 'password';
            const eye = field('lmStudioTokenToggle'); if (eye) { eye.setAttribute('aria-label', 'Show LM Studio token'); eye.querySelector('span').textContent = 'visibility'; }
            field('lmStudioEnabled').checked = Boolean(saved?.enabled);
            options(saved?.models || (saved?.model ? [saved.model] : []), saved?.model, saved?.labels);
            status(saved ? 'Saved on this device. ' + (saved.enabled ? 'Primary local engine active (' + (saved.model || 'model selected') + ').' : 'Local engine disabled.') : 'Start LM Studio’s server and enable CORS, then detect models.');
        }

        async function readCatalog(url, token, signal) {
            const get = async path => {
                const response = await fetchImpl(path, {headers: headers(token, null), signal, cache: 'no-store'});
                return {status: response.status, body: response.ok ? await response.json() : null};
            };
            const [compatible, native] = await Promise.allSettled([
                get(url + '/models'),
                get(url.replace(/\/v1$/, '/api/v1/models')),
            ]);
            const compat = compatible.value?.body;
            const inventory = native.value?.body;
            const rows = textModels(inventory);
            const compatibleIds = modelList(compat);
            const models = new Set(compatibleIds);
            const labels = Object.create(null);
            for (const row of rows) {
                if (typeof row.key !== 'string' || !row.key.trim()) continue;
                models.add(row.key);
                const suffix = compatibleIds.includes(row.key) || row.loaded_instances?.length ? '' : ' (downloaded)';
                labels[row.key] = (row.display_name || row.key) + suffix;
            }
            const httpStatus = [compatible.value?.status, native.value?.status].find(code => code === 401 || code === 403)
                || compatible.value?.status || native.value?.status;
            return {models: [...models], labels, profiles: modelProfiles(inventory), rows, compatibleIds,
                hasCompatibleList: Array.isArray(compat?.data), hasInventory: Array.isArray(inventory?.models), httpStatus};
        }

        async function detect(url, token = '') {
            const account = accountKey(); if (!account) throw Error('Sign in before connecting LM Studio.');
            const normalized = endpoint(url); token = String(token).trim();
            discovery?.abort(); const controller = new AbortController(); discovery = controller; detected = null;
            let timer;
            try {
                timer = setTimeout(() => controller.abort(timeoutError('LM Studio model discovery timed out.')), 10000);
                const catalog = await readCatalog(normalized, token, controller.signal);
                if (!catalog.hasCompatibleList && !catalog.hasInventory) {
                    controller.signal.throwIfAborted();
                    if ([401, 403].includes(catalog.httpStatus)) throw Error('LM Studio rejected the token. Check its authentication settings.');
                    throw Error(catalog.httpStatus >= 400 ? 'LM Studio model discovery failed (HTTP ' + catalog.httpStatus + ').' : 'The browser could not read the LM Studio model list.');
                }
                if (account !== accountKey()) throw Error('Account changed. Detect models again.');
                if (discovery !== controller) throw abortError('Model discovery was replaced.');
                if (!catalog.models.length) throw Error('No text models found. Download or load a chat model in LM Studio.');
                detected = {account, url: normalized, token, ...catalog};
                return catalog.models;
            } finally {
                clearTimeout(timer);
                if (discovery === controller) discovery = null;
            }
        }
        async function detectFromUI() {
            const button = field('lmStudioDetect'); if (button) button.disabled = true;
            status('Detecting models…');
            try {
                const draft = input(), selected = field('lmStudioModel').value;
                const models = await detect(draft.url, draft.token);
                // Ignore a result if the user changed the endpoint or token in flight.
                const current = input(); if (current.url !== draft.url || current.token !== draft.token) { detected = null; status('Connection changed. Detect models again.'); return; }
                options(models, selected, detected?.labels); field('lmStudioEnabled').checked = true;
                const hint = detected?.hasInventory ? ' Choose one and save. A downloaded model may need to be loaded in LM Studio.' : ' This server only supplied its inference list. Load a missing model in LM Studio and detect again.';
                status(models.length + ' text model(s) found.' + hint);
            } catch (error) { status(error.message + ' Ensure the server is running, CORS is enabled, and browser local-network access is allowed.'); }
            finally { if (button) button.disabled = false; }
        }
        function save(config) {
            const account = accountKey(); if (!account) throw Error('Sign in before saving LM Studio.');
            const next = {...config, url: endpoint(config.url), token: String(config.token || '').trim()};
            const previous = settings();
            const catalog = detected?.account === account && detected.url === next.url && detected.token === next.token ? detected.models
                : previous?.url === next.url && previous.token === next.token ? previous.models : null;
            if (!catalog?.includes(next.model)) throw Error('Detect models for this connection and choose a model before saving.');
            generation++;
            active?.abort(); cooldown = null; runtimeProfile = null;
            consecutiveFailures = 0; healthHistory.length = 0; lastErrorMessage = ''; lastErrorKind = '';
            const profiles = detected?.account === account && detected.url === next.url && detected.token === next.token ? detected.profiles : previous?.profiles || {};
            const labels = detected?.account === account && detected.url === next.url && detected.token === next.token ? detected.labels : previous?.labels;
            storage.setItem(account, JSON.stringify({url: next.url, token: next.token, model: next.model, models: catalog, profiles, labels, enabled: Boolean(next.enabled)}));
            status(next.enabled ? 'Saved. LM Studio (' + next.model + ') is active as primary engine for translation, repair, and assistance.' : 'Saved. Local model is disabled.');
        }
        function saveFromUI() {
            if (!field('lmStudioUrl')) return true;
            // An untouched, disconnected card must not block saving other API settings.
            if (!settings() && !detected && !field('lmStudioEnabled').checked) return true;
            try { save({...input(), model: field('lmStudioModel').value, enabled: field('lmStudioEnabled').checked}); return true; }
            catch (error) { status(error.message); field('lmStudioDetect')?.focus(); return false; }
        }
        function disconnect() {
            generation++;
            discovery?.abort(); active?.abort(); detected = null; cooldown = null; runtimeProfile = null;
            consecutiveFailures = 0; healthHistory.length = 0; lastErrorMessage = ''; lastErrorKind = '';
            const key = accountKey(); if (key) storage.removeItem(key);
            fillSettings(); status('LM Studio disconnected.');
        }
        const enabled = () => Boolean(settings()?.enabled && settings()?.model);
        function profile() {
            const saved = settings();
            return runtimeProfile?.account === accountKey() && runtimeProfile.model === saved?.model ? runtimeProfile.profile : saved?.profiles?.[saved?.model] || {context: 4096, loaded: false};
        }
        function getModelProfile(overrideModelId) {
            return classifyLocalModelProfile(overrideModelId !== undefined ? overrideModelId : (settings()?.model || ''));
        }
        async function prepare(parent) {
            const saved = settings(), account = accountKey(); if (!saved?.enabled) return;
            runtimeProfile = {account, model:saved.model, profile:{context:4096,loaded:false}};
            const ctrl = new AbortController();
            let timer;
            const onParent = () => ctrl.abort(parent.reason);
            if (parent) {
                if (parent.aborted) parent.throwIfAborted();
                parent.addEventListener('abort', onParent, {once: true});
            }
            try {
                timer = setTimeout(() => ctrl.abort(timeoutError()), 3000);
                const response = await fetchImpl(endpoint(saved.url).replace(/\/v1$/, '/api/v1/models'), {headers: headers(saved.token, null), signal: ctrl.signal});
                const profiles = response.ok ? modelProfiles(await response.json()) : {};
                if (account === accountKey()) runtimeProfile = {account, model: saved.model, profile: profiles[saved.model] || {context: 4096, loaded:false}};
            } catch { parent?.throwIfAborted(); }
            finally {
                clearTimeout(timer);
                if (parent) parent.removeEventListener('abort', onParent);
            }
        }
        const available = () => enabled() && !(cooldown?.account === accountKey() && cooldown.until > now());

        function getHealthMetrics() {
            const saved = settings();
            const modelId = saved?.model || '';
            const modelProfile = classifyLocalModelProfile(modelId);
            const runtime = profile();
            const samples = healthHistory.slice();
            const okSamples = samples.filter(s => s.ok);
            const avgLatencyMs = okSamples.length
                ? Math.round(okSamples.reduce((acc, s) => acc + s.durationMs, 0) / okSamples.length)
                : 0;
            const totalTokens = okSamples.reduce((acc, s) => acc + s.tokens, 0);
            const totalSec = okSamples.reduce((acc, s) => acc + Math.max(0.05, s.durationMs / 1000), 0);
            const tokensPerSec = totalSec > 0 && totalTokens > 0
                ? Math.round((totalTokens / totalSec) * 10) / 10
                : 0;
            const inCooldown = Boolean(cooldown?.account === accountKey() && cooldown.until > now());
            const slowThresholdMs = modelProfile.slowThresholdMs;
            const isSlow = consecutiveFailures >= 3 || (okSamples.length >= 2 && avgLatencyMs > slowThresholdMs);
            return {
                enabled: enabled(),
                available: available(),
                healthy: enabled() && !inCooldown && consecutiveFailures < 3,
                isSlow,
                inCooldown,
                cooldownRemainingMs: inCooldown ? Math.max(0, cooldown.until - now()) : 0,
                busy: Boolean(active || queueDepth > 0),
                queueDepth,
                model: modelId,
                modelProfile,
                contextLength: runtime?.context || 4096,
                loaded: Boolean(runtime?.loaded),
                tokensPerSec,
                rollingTokPerSec: tokensPerSec,
                avgLatencyMs,
                lastLatencyMs: samples.length ? samples[samples.length - 1].durationMs : 0,
                consecutiveFailures,
                totalSuccesses,
                totalFailures,
                sampleCount: samples.length,
                slowThresholdMs,
                lastError: lastErrorMessage,
                lastErrorKind,
                chatTemplateKwargsDisabled: Boolean(saved?.model && unsupportedTemplateModels.has(`${saved.url}|${saved.model}`)),
            };
        }

        function enqueueSerial(taskFn, parentSignal) {
            parentSignal?.throwIfAborted();
            const waitFor = queueTail;
            queueDepth++;
            let release;
            const gate = new Promise(resolve => { release = resolve; });
            const nextTail = waitFor ? waitFor.then(() => gate) : gate;
            queueTail = nextTail;
            nextTail.then(() => { if (queueTail === nextTail) queueTail = null; });
            const finish = () => {
                queueDepth = Math.max(0, queueDepth - 1);
                release();
            };
            if (!waitFor) {
                try {
                    return Promise.resolve(taskFn()).finally(finish);
                } catch (error) {
                    finish();
                    return Promise.reject(error);
                }
            }
            return (async () => {
                try {
                    if (parentSignal) {
                        await new Promise((resolve, reject) => {
                            if (parentSignal.aborted) { reject(abortError(parentSignal.reason)); return; }
                            const onAbort = () => reject(abortError(parentSignal.reason));
                            parentSignal.addEventListener('abort', onAbort, {once: true});
                            waitFor.then(() => {
                                parentSignal.removeEventListener('abort', onAbort);
                                resolve();
                            }, () => {
                                parentSignal.removeEventListener('abort', onAbort);
                                resolve();
                            });
                        });
                    } else {
                        await waitFor;
                    }
                    parentSignal?.throwIfAborted();
                    return await taskFn();
                } finally {
                    finish();
                }
            })();
        }

        async function probeLiveness(saved, parentSignal) {
            parentSignal?.throwIfAborted();
            const ctrl = new AbortController();
            let timer;
            const onParent = () => ctrl.abort(parentSignal.reason);
            if (parentSignal) parentSignal.addEventListener('abort', onParent, {once: true});
            try {
                timer = setTimeout(() => ctrl.abort(timeoutError('LM Studio liveness check timed out.')), 3000);
                const res = await fetchImpl(endpoint(saved.url) + '/models', {headers: headers(saved.token, null), signal: ctrl.signal});
                return Boolean(res && res.ok);
            } catch {
                parentSignal?.throwIfAborted();
                return false;
            } finally {
                clearTimeout(timer);
                if (parentSignal) parentSignal.removeEventListener('abort', onParent);
            }
        }

        async function checkConnection(signal) {
            const saved = settings(), account = accountKey();
            if (!saved?.enabled || !saved.model) {
                return 'Connect and select an LM Studio model in Settings on this device.';
            }
            const deadline = AbortSignal.timeout(5000);
            const catalog = await readCatalog(saved.url, saved.token, signal ? AbortSignal.any([signal, deadline]) : deadline);
            signal?.throwIfAborted();
            if (account !== accountKey()) throw Error('Account changed while checking LM Studio.');
            const loadedIds = catalog.rows.find(row => row.key === saved.model)?.loaded_instances?.map(instance => instance.id) || [];
            const id = catalog.compatibleIds.includes(saved.model) || catalog.profiles[saved.model]?.loaded
                ? saved.model : loadedIds.find(instance => catalog.compatibleIds.includes(instance) || catalog.profiles[instance]?.loaded);
            if (id) {
                runtimeProfile = {account, model: saved.model, requestModel: id, profile: catalog.profiles[id] || {context: 4096, loaded: false}};
                return '';
            }
            if ([401, 403].includes(catalog.httpStatus)) return 'LM Studio rejected the API token. Check Settings before retrying.';
            if (catalog.models.includes(saved.model)) return 'The selected model is downloaded. Load it in LM Studio or enable Just-In-Time loading, then retry.';
            if (catalog.hasCompatibleList || catalog.hasInventory) return 'Could not reach the selected LM Studio model. Detect models again and select an available model.';
            return 'Could not reach LM Studio. Start its local server, enable CORS, and allow local-network access in this browser.';
        }

        async function readSseCompletion(response, controller, {idleTimeoutMs, onToken, parentSignal}) {
            const reader = response.body && typeof response.body.getReader === 'function' ? response.body.getReader() : null;
            if (!reader) {
                const fallbackData = await response.json();
                const choice = fallbackData?.choices?.[0];
                return {
                    rawContent: typeof choice?.message?.content === 'string' ? choice.message.content : '',
                    finishReason: choice?.finish_reason || 'stop',
                    tokens: Number(fallbackData?.usage?.completion_tokens) || 0,
                };
            }
            const decoder = new TextDecoder();
            let buffer = '';
            let collected = '';
            let finishReason = '';
            let usageTokens = 0;
            let tokenChunks = 0;
            let idleTimer = null;
            const armIdle = () => {
                clearTimeout(idleTimer);
                idleTimer = setTimeout(() => {
                    controller.abort(timeoutError(`LM Studio stream stalled (no tokens for ${Math.round(idleTimeoutMs / 1000)}s).`));
                }, Math.max(20, idleTimeoutMs));
            };
            armIdle();
            try {
                while (true) {
                    const {done, value} = await reader.read();
                    if (done) break;
                    parentSignal?.throwIfAborted();
                    if (value && value.byteLength > 0) {
                        armIdle();
                        buffer += decoder.decode(value, {stream: true});
                        const lines = buffer.split(/\r?\n/);
                        buffer = lines.pop() || '';
                        for (const rawLine of lines) {
                            const line = rawLine.trim();
                            if (!line || line.startsWith(':')) continue;
                            if (!line.startsWith('data:')) continue;
                            const payloadStr = line.slice(5).trim();
                            if (!payloadStr || payloadStr === '[DONE]') continue;
                            try {
                                const chunk = JSON.parse(payloadStr);
                                const choice = chunk?.choices?.[0];
                                const delta = choice?.delta?.content;
                                if (typeof delta === 'string' && delta.length > 0) {
                                    collected += delta;
                                    tokenChunks++;
                                    if (typeof onToken === 'function') {
                                        try { onToken(delta, collected); } catch (_) {}
                                    }
                                }
                                if (choice?.finish_reason) finishReason = choice.finish_reason;
                                if (Number.isFinite(Number(chunk?.usage?.completion_tokens))) {
                                    usageTokens = Number(chunk.usage.completion_tokens);
                                }
                            } catch { /* ignore malformed SSE keep-alive frame */ }
                        }
                    }
                }
                buffer += decoder.decode();
                if (buffer.trim().startsWith('data:')) {
                    const tailStr = buffer.trim().slice(5).trim();
                    if (tailStr && tailStr !== '[DONE]') {
                        try {
                            const chunk = JSON.parse(tailStr);
                            const delta = chunk?.choices?.[0]?.delta?.content;
                            if (typeof delta === 'string') collected += delta;
                            if (chunk?.choices?.[0]?.finish_reason) finishReason = chunk.choices[0].finish_reason;
                            if (Number.isFinite(Number(chunk?.usage?.completion_tokens))) usageTokens = Number(chunk.usage.completion_tokens);
                        } catch {}
                    }
                }
                return {
                    rawContent: collected,
                    finishReason: finishReason || 'stop',
                    tokens: usageTokens || tokenChunks || estimateTokens(collected),
                };
            } finally {
                clearTimeout(idleTimer);
                try { await reader.cancel(); } catch (_) {}
            }
        }

        async function text(prompt, {systemPrompt, temperature, maxTokens = 4096, signal: parent, timeoutMs, idleTimeoutMs, stream = false, onToken, retries = 0, rejectTruncated = false} = {}) {
            parent?.throwIfAborted();
            const myGen = generation;
            const accountAtCall = accountKey();
            const preSaved = settings();
            if (!preSaved?.enabled || (cooldown?.account === accountAtCall && cooldown.until > now())) return null;

            return enqueueSerial(async () => {
                parent?.throwIfAborted();
                if (myGen !== generation) return null;
                const saved = settings(), account = accountKey();
                if (!saved?.enabled || account !== accountAtCall || (cooldown?.account === account && cooldown.until > now())) return null;

                const modelProfile = classifyLocalModelProfile(saved.model);
                const effTemperature = typeof temperature === 'number' ? temperature : modelProfile.recommendedTemperature;
                const inputTokens = estimateTokens(prompt) + estimateTokens(systemPrompt) + 128;
                const outputTokens = Math.min(maxTokens, 8192, profile().context - inputTokens - 256);
                if (outputTokens < Math.min(maxTokens, 256)) {
                    const message = 'The segment is too large for the local model’s current context window.';
                    recordHealth(false, 1, 0, message, 'context_window');
                    status(message);
                    return null;
                }

                const effectiveTimeoutMs = Number.isFinite(Number(timeoutMs)) && Number(timeoutMs) > 0
                    ? Number(timeoutMs)
                    : (hasExplicitTimeout ? defaultRequestTimeoutMs : modelProfile.timeoutMs);
                const effectiveIdleTimeoutMs = Number.isFinite(Number(idleTimeoutMs)) && Number(idleTimeoutMs) > 0
                    ? Number(idleTimeoutMs)
                    : Math.min(effectiveTimeoutMs, modelProfile.idleTimeoutMs);
                const streamHardCeilingMs = Math.max(effectiveTimeoutMs * 2, effectiveIdleTimeoutMs * 4, 300000);

                const modelKey = `${saved.url}|${saved.model}`;
                const requestModel = runtimeProfile?.account === account && runtimeProfile.model === saved.model
                    ? runtimeProfile.requestModel || saved.model : saved.model;
                let native = Boolean(!stream && profile().reasoning?.includes('off') && !unsupportedNativeModels.has(modelKey));
                const isLoopback = ['localhost', '127.0.0.1', '[::1]'].includes(new URL(saved.url).hostname);
                const maxAttempts = 2; // Initial + at most 1 transient retry (never infinite!)

                const startedAt = now();
                status('Local AI (' + (saved.model || 'model') + ') is working…');

                for (let attempt = 1; attempt <= maxAttempts; attempt++) {
                    parent?.throwIfAborted();
                    const controller = new AbortController();
                    active = controller;
                    let hardTimer = null;
                    const onParentAbort = () => controller.abort(parent.reason);
                    if (parent) parent.addEventListener('abort', onParentAbort, {once: true});

                    const armHardTimer = (ms) => {
                        clearTimeout(hardTimer);
                        hardTimer = setTimeout(() => {
                            controller.abort(timeoutError(`LM Studio request timed out after ${Math.round(ms / 1000)}s.`));
                        }, Math.max(1, ms));
                    };

                    let lastStatus = 0;
                    try {
                        // Bound initial response/TTFT by effectiveTimeoutMs; extend ceiling once SSE stream flows.
                        armHardTimer(effectiveTimeoutMs);

                        const buildAndSend = async (allowThinkingKwargs) => {
                            const url = native
                                ? endpoint(saved.url).replace(/\/v1$/, '/api/v1/chat')
                                : endpoint(saved.url) + '/chat/completions';
                            const sendThinkingKwargs = Boolean(!native && allowThinkingKwargs && modelProfile.reasoning && !unsupportedTemplateModels.has(modelKey));
                            const payload = native
                                ? {model: requestModel, input: prompt, system_prompt: systemPrompt || '', temperature: effTemperature, max_output_tokens: outputTokens, reasoning: 'off', store: false, stream: false, integrations: []}
                                : {
                                    model: requestModel,
                                    messages: [...(systemPrompt ? [{role: 'system', content: systemPrompt}] : []), {role: 'user', content: prompt}],
                                    temperature: effTemperature,
                                    max_tokens: outputTokens,
                                    stream: Boolean(stream),
                                    ...(sendThinkingKwargs ? {chat_template_kwargs: {enable_thinking: false}} : {}),
                                };
                            const bodyStr = JSON.stringify(payload);
                            const reqHeaders = (!saved.token && !native && isLoopback && !stream)
                                ? {'Content-Type': 'text/plain'}
                                : headers(saved.token);
                            let response = await fetchImpl(url, {method: 'POST', headers: reqHeaders, signal: controller.signal, body: bodyStr});
                            if (!response.ok && response.status === 415 && reqHeaders['Content-Type'] === 'text/plain') {
                                response = await fetchImpl(url, {method: 'POST', headers: headers(saved.token), signal: controller.signal, body: bodyStr});
                            }
                            return {response, sentThinkingKwargs: sendThinkingKwargs};
                        };

                        let {response, sentThinkingKwargs} = await buildAndSend(true);
                        let nativeData;
                        if (native && response.ok) {
                            nativeData = await response.json().catch(() => null);
                            controller.signal.throwIfAborted();
                        }
                        if (native && ([404, 405, 415, 501].includes(response.status) ||
                            (response.ok && (!Array.isArray(nativeData?.output) || !Number.isFinite(nativeData?.stats?.total_output_tokens))))) {
                            unsupportedNativeModels.add(modelKey);
                            native = false;
                            ({response, sentThinkingKwargs} = await buildAndSend(true));
                        }

                        // Older LM Studio / OpenAI-compatible builds may return 400/422 on chat_template_kwargs:
                        // remember and retry once cleanly without it!
                        if (!response.ok && (response.status === 400 || response.status === 422) && sentThinkingKwargs) {
                            unsupportedTemplateModels.add(modelKey);
                            ({response} = await buildAndSend(false));
                        }

                        lastStatus = response.status;
                        if (!response.ok) {
                            const err = Error('LM Studio unavailable (HTTP ' + response.status + ').');
                            err.httpStatus = response.status;
                            throw err;
                        }

                        let rawContent = '';
                        let finishReason = 'stop';
                        let outTokens = 0;

                        if (native) {
                            controller.signal.throwIfAborted();
                            if (account !== accountKey() || myGen !== generation) return null;
                            const output = nativeData.output, count = nativeData.stats.total_output_tokens;
                            if (count >= outputTokens) {
                                throw Object.assign(Error(`LM Studio reached its ${outputTokens}-token output limit before finishing the translation.`), {outputKind: 'output_limit'});
                            }
                            if (output.some(item => !['message', 'reasoning'].includes(item?.type))) {
                                throw Object.assign(Error('LM Studio returned a tool response instead of a complete translation.'), {outputKind: 'invalid_output'});
                            }
                            const messages = output.filter(item => item.type === 'message');
                            if (messages.length !== 1 || typeof messages[0].content !== 'string' || !messages[0].content.trim()) {
                                throw Object.assign(Error('LM Studio returned no complete text message.'), {outputKind: 'invalid_output'});
                            }
                            rawContent = messages[0].content;
                            outTokens = count;
                        } else {
                            const contentType = String(response.headers?.get?.('content-type') || '').toLowerCase();
                            const isEventStream = Boolean(stream && (contentType.includes('text/event-stream') || (!contentType.includes('application/json') && response.body && typeof response.body.getReader === 'function')));
                            if (isEventStream) {
                                // Headers arrived: let active token flow continue past TTFT while idleTimeoutMs guards stalls.
                                armHardTimer(streamHardCeilingMs);
                                const streamed = await readSseCompletion(response, controller, {
                                    idleTimeoutMs: effectiveIdleTimeoutMs,
                                    onToken,
                                    parentSignal: parent,
                                });
                                controller.signal.throwIfAborted();
                                if (account !== accountKey() || myGen !== generation) return null;
                                rawContent = streamed.rawContent;
                                finishReason = streamed.finishReason;
                                outTokens = streamed.tokens;
                            } else {
                                const data = await response.json();
                                controller.signal.throwIfAborted();
                                if (account !== accountKey() || myGen !== generation) return null;
                                const choice = data?.choices?.[0];
                                rawContent = typeof choice?.message?.content === 'string' ? choice.message.content : '';
                                finishReason = choice?.finish_reason || 'stop';
                                outTokens = Number(data?.usage?.completion_tokens) || estimateTokens(rawContent);
                            }
                        }

                        if (rejectTruncated && finishReason === 'length') {
                            throw Object.assign(Error(`LM Studio reached its ${outputTokens}-token output limit before finishing the translation.`), {outputKind: 'output_limit'});
                        }
                        const cleaned = stripThinking(rawContent);
                        if (!cleaned || (rejectTruncated && finishReason !== 'stop')) {
                            throw Object.assign(Error('LM Studio stopped without returning a complete text response.'), {outputKind: 'invalid_output'});
                        }

                        const elapsedMs = Math.max(1, now() - startedAt);
                        recordHealth(true, elapsedMs, outTokens || estimateTokens(cleaned));
                        cooldown = null;
                        status('Local AI (' + (saved.model || 'model') + ') responded.');
                        return cleaned;
                    } catch (error) {
                        clearTimeout(hardTimer);
                        if (parent) parent.removeEventListener('abort', onParentAbort);
                        if (active === controller) active = null;

                        parent?.throwIfAborted();
                        if (account !== accountKey() || myGen !== generation) return null;

                        const httpStatus = Number(error?.httpStatus || lastStatus || 0);
                        const isRetryableHttp = [429, 502, 503, 504].includes(httpStatus);
                        const isTimeout = Boolean(error?.isTimeout || error?.name === 'TimeoutError' || controller.signal.reason?.isTimeout || controller.signal.reason?.name === 'TimeoutError');
                        const isTransientNet = isTransientDisconnectError(error) || (retries > 0 && !error?.outputKind && httpStatus === 0);
                        const shouldRetry = attempt < maxAttempts && (isRetryableHttp || isTimeout || isTransientNet);

                        if (shouldRetry) {
                            status(`Local AI transient hiccup (${httpStatus ? 'HTTP ' + httpStatus : (isTimeout ? 'timeout' : 'disconnect')}); checking liveness…`);
                            await sleepWithSignal(retryBackoffMs * attempt, parent);
                            const alive = await probeLiveness(saved, parent);
                            if (alive) {
                                status(`Local AI (${saved.model || 'model'}) alive — retrying (${attempt + 1}/${maxAttempts})…`);
                                continue;
                            }
                            const downMsg = 'LM Studio server unreachable on /v1/models after transient disconnect. Verify LM Studio server is running and model is loaded.';
                            recordHealth(false, Math.max(1, now() - startedAt), 0, downMsg, 'connection');
                            cooldown = {account, until: now() + 60000};
                            status(downMsg);
                            return null;
                        }

                        const errMsg = isTimeout ? 'LM Studio timed out before completing the response.' : (error?.message || 'LM Studio is unavailable.');
                        recordHealth(false, Math.max(1, now() - startedAt), 0, errMsg, error?.outputKind || (isTimeout ? 'timeout' : httpStatus >= 400 ? 'http_' + httpStatus : 'connection'));
                        if (!error?.outputKind) cooldown = {account, until: now() + 60000};
                        const isCors = /Failed to fetch|NetworkError|CORS|preflight/i.test(errMsg);
                        status(isCors
                            ? 'LM Studio connection failed. Verify LM Studio server is running on port 1234 with "Enable CORS" turned ON.'
                            : (attempt > 1 ? `LM Studio failed after ${attempt} attempts: ${errMsg}` : errMsg));
                        return null;
                    } finally {
                        clearTimeout(hardTimer);
                        if (parent) parent.removeEventListener('abort', onParentAbort);
                        if (active === controller) active = null;
                    }
                }
                return null;
            }, parent);
        }

        function deferUnavailable(message) {
            cooldown = {account: accountKey(), until: now() + 60000};
            lastErrorMessage = message;
            lastErrorKind = 'unavailable';
        }

        function resetCooldown() {
            cooldown = null;
            consecutiveFailures = 0;
            lastErrorMessage = '';
            lastErrorKind = '';
        }

        function abort() {
            if (active) {
                try { active.abort(abortError('LM Studio request cancelled.')); } catch (_) {}
                active = null;
            }
        }

        async function translateDirect(sourceText, targetLang = 'ka', {
            signal: parent,
            contextBefore = '',
            contextAfter = '',
            chapterBrief = '',
            glossary = '',
            packGuidance = '',
            chunkHints = '',
            timeoutMs,
            idleTimeoutMs,
            stream = false,
            onToken,
            rejectTruncated = true,
            repairReason = '',
        } = {}) {
            if (!sourceText || !sourceText.trim() || !enabled()) return null;
            const saved = settings();
            const modelProfile = classifyLocalModelProfile(saved?.model || '');
            const isKa = targetLang === 'ka';
            const langName = isKa ? 'Georgian' : 'English';

            // KV-cache-optimal layout: keep role + chapterBrief + glossary + packGuidance
            // byte-identical in systemPrompt across every chunk of the chapter.
            const sysParts = [
                isKa
                    ? 'You are an expert bilingual literary translator into Georgian. Translate the given text faithfully, preserving all proper names, numbers, dialogue, and natural literary tone. Output ONLY the direct Georgian translation, without preamble, explanations, markdown formatting, or JSON wrapper.'
                    : 'You are an expert bilingual literary translator into English. Translate the given text faithfully. Output ONLY the direct English translation, without preamble, explanations, markdown formatting, or JSON wrapper.'
            ];
            if (chapterBrief && String(chapterBrief).trim()) {
                const limit = modelProfile.fullChapterBrief ? 1400 : 500;
                sysParts.push(String(chapterBrief).trim().slice(0, limit));
            }
            if (glossary && String(glossary).trim()) {
                sysParts.push('[Book Glossary]\n' + String(glossary).trim().slice(0, 900) + '\n[/Book Glossary]');
            }
            if (packGuidance && String(packGuidance).trim()) {
                sysParts.push('[Active Knowledge Pack Guidance]\n' + String(packGuidance).trim().slice(0, modelProfile.forSmallModel ? 800 : 1800) + '\n[/Active Knowledge Pack Guidance]');
            }
            if (repairReason) {
                sysParts.push('Translate every sentence once. Keep all digits unchanged and preserve blank paragraph breaks. Translate only the marked source, never its context.');
                if (isKa) sysParts.push('Use Georgian script for personal names, including short quoted questions. Keep the speaker and the question intact. Preserve URLs and email addresses verbatim.');
                if (isKa && repairReason === 'foreign_script_leak') sysParts.push('წერე მხოლოდ ქართული მხედრულით. უცხოური სახელები გადმოეცი ქართულად, წარმოთქმის მიხედვით. Do not mix foreign letters into Georgian words. Check every word before answering.');
                if (repairReason === 'check_negation') sysParts.push('Keep the negative meaning of the original verb.');
                if (/loop|repetition/.test(repairReason)) sysParts.push('Stop at the end of the source. Do not repeat the last phrase.');
            }
            const sysMsg = sysParts.join('\n\n');

            // Dynamic per-chunk context stays strictly in the user message.
            let prompt = '';
            if (contextBefore) prompt += `[Preceding Context]: ${String(contextBefore).slice(-320)}\n\n`;
            if (chunkHints && String(chunkHints).trim()) prompt += `${String(chunkHints).trim()}\n\n`;
            prompt += `Text to translate into ${langName}:\n${sourceText.trim()}\n\nTranslation:`;
            if (contextAfter) prompt += `\n\n[Following Context]: ${String(contextAfter).slice(0, 250)}`;

            return await text(prompt, {
                systemPrompt: sysMsg,
                temperature: modelProfile.recommendedTemperature,
                maxTokens: Math.min(4096, Math.max(512, sourceText.length * 3)),
                signal: parent,
                timeoutMs: timeoutMs !== undefined ? timeoutMs : modelProfile.timeoutMs,
                idleTimeoutMs: idleTimeoutMs !== undefined ? idleTimeoutMs : modelProfile.idleTimeoutMs,
                stream,
                onToken,
                retries: 1,
                rejectTruncated,
            });
        }

        async function json(prompt, {parse, onInvalidJson, validateResponse = () => true, ...opts}) {
            const output = await text(prompt, opts); if (!output) return null;
            let parsed;
            try { parsed = parse(output); } catch (_) {}
            if (!parsed) onInvalidJson?.(output.length);
            else if (validateResponse(parsed)) return parsed;
            lastErrorMessage = 'LM Studio returned text that could not pass the requested output and source checks.';
            lastErrorKind = 'invalid_output';
            return null;
        }

        async function withFallback(cloud, prompt, opts) {
            if (!enabled()) return cloud(opts.signal);
            const controller = new AbortController();
            const signal = opts.signal ? AbortSignal.any([opts.signal, controller.signal]) : controller.signal;
            let timer;
            try {
                const result = await Promise.race([
                    Promise.resolve().then(() => cloud(signal)).catch(() => null),
                    new Promise(resolve => { timer = setTimeout(() => { controller.abort(); resolve(null); }, cloudTimeoutMs); }),
                ]);
                opts.signal?.throwIfAborted();
                if (result !== null && result !== undefined) return result;
            } finally { clearTimeout(timer); controller.abort(); }
            return json(prompt, opts);
        }

        async function withPrimary(cloud, prompt, opts) {
            if (!enabled()) return cloud(opts.signal);
            if (available()) {
                try {
                    const res = await json(prompt, opts);
                    if (res !== null && res !== undefined) return res;
                } catch (e) {
                    opts.signal?.throwIfAborted();
                }
            }
            return cloud(opts.signal);
        }

        return {
            settings,
            enabled,
            available,
            profile,
            getModelProfile,
            classifyLocalModelProfile,
            stripThinking,
            getHealthMetrics,
            checkConnection,
            deferUnavailable,
            prepare,
            fillSettings,
            detect,
            detectFromUI,
            save,
            saveFromUI,
            disconnect,
            text,
            json,
            withFallback,
            withPrimary,
            resetCooldown,
            translateDirect,
            abort,
        };
    }

    return {create, endpoint, modelList, modelProfiles, estimateTokens, classifyLocalModelProfile, stripThinking};
});
