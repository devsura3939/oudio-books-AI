/* Crash-proof translation job checkpoint store:
 * Full per-book checkpoints live in IndexedDB (with automatic in-memory fallback);
 * localStorage holds ONLY tiny (<1 KB) discoverable summary pointers so even a
 * 150-chapter book NEVER approaches the 5 MB localStorage quota.
 */
(function (root, factory) {
    const api = factory(root);
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.EngbotJobStore = api;
})(typeof window === 'undefined' ? (typeof globalThis === 'undefined' ? null : globalThis) : window, function (root) {
    'use strict';

    const DB_NAME = 'EngbotTranslationJobs';
    const STORE_NAME = 'jobs';
    const SCHEMA_VERSION = 2;
    const STALE_LOCK_MS = 45000;
    const MAX_POINTER_BYTES = 1800;
    const MAX_GLOSSARY_ENTRIES = 40;
    const MAX_ROLLING_ANCHORS = 3;
    const RESUMABLE_STATUSES = new Set(['running', 'paused', 'failed']);

    function generateTabSessionId() {
        return 'tab_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8);
    }

    const TAB_SESSION_ID = generateTabSessionId();

    function hashText(value) {
        const str = String(value || '');
        let h = 2166136261;
        for (let i = 0; i < str.length; i++) {
            h ^= str.charCodeAt(i);
            h = Math.imul(h, 16777619);
        }
        return (h >>> 0).toString(16) + ':' + str.length;
    }

    function cloneSafe(value) {
        if (value === null || value === undefined) return value;
        if (typeof structuredClone === 'function') {
            try { return structuredClone(value); } catch (_) {}
        }
        return JSON.parse(JSON.stringify(value));
    }

    function boundGlossary(glossary) {
        if (!Array.isArray(glossary)) return [];
        const seen = new Set();
        const out = [];
        for (let i = 0; i < glossary.length && out.length < MAX_GLOSSARY_ENTRIES; i++) {
            const g = glossary[i];
            if (!g || typeof g !== 'object') continue;
            const en = String(g.en || '').trim();
            const ka = String(g.ka || '').trim();
            if (!en || !ka) continue;
            const k = en.toLowerCase();
            if (seen.has(k)) continue;
            seen.add(k);
            out.push({ en: en.slice(0, 120), ka: ka.slice(0, 120) });
        }
        return out;
    }

    function boundRollingAnchors(anchors) {
        if (!Array.isArray(anchors)) return [];
        return anchors
            .filter(a => a && typeof a === 'object' && (a.en || a.ka || a.src || a.tgt))
            .slice(-MAX_ROLLING_ANCHORS)
            .map(a => ({
                en: String(a.en || a.src || '').slice(-320),
                ka: String(a.ka || a.tgt || '').slice(-360),
            }));
    }

    function normalizeStatus(status) {
        const s = String(status || '').toLowerCase();
        if (s === 'running' || s === 'paused' || s === 'failed' || s === 'completed') return s;
        if (s === 'done' || s === 'complete') return 'completed';
        return 'running';
    }

    function isResumableStatus(status) {
        return RESUMABLE_STATUSES.has(normalizeStatus(status));
    }

    /**
     * Detect whether a 'running' checkpoint belongs to a dead/crashed/reloaded tab
     * or a frozen/slept worker whose heartbeat has expired.
     */
    function isStaleRunningLock(metaOrJob, {
        now = Date.now(),
        staleMs = STALE_LOCK_MS,
    } = {}) {
        if (!metaOrJob || normalizeStatus(metaOrJob.status) !== 'running') return false;
        const lastBeat = Number(metaOrJob.heartbeatAt || metaOrJob.updatedAt || 0);
        if (!lastBeat) return true;
        return (now - lastBeat) > staleMs;
    }

    /**
     * Normalize & compact a translation checkpoint so completed chapters never
     * accumulate multi-megabyte full text copies in IndexedDB or RAM, while
     * keeping exact chunk-level progress for the currently active chapter.
     */
    function compactCheckpoint(job, { activeChapterKey = null, now = Date.now(), tabSessionId = null } = {}) {
        if (!job || typeof job !== 'object') return null;
        const chapterIndex = Math.max(0, Number(job.chapterIndex ?? job.chapterIdx ?? 0) || 0);
        const totalChapters = Math.max(0, Number(job.totalChapters || 0) || 0);
        const completedSet = new Set(Array.isArray(job.completedChapterIds) ? job.completedChapterIds.map(String) : []);
        const rawChapters = (job.chapters && typeof job.chapters === 'object') ? job.chapters : {};
        const compactChapters = {};
        let partialChunks = Array.isArray(job.partialChapterChunks) ? job.partialChapterChunks.slice() : [];
        let chunksDone = Math.max(0, Number(job.currentChapterChunksDone || 0) || 0);
        let chunksTotal = Math.max(0, Number(job.currentChapterTotalChunks || 0) || 0);

        const activeKeyStr = activeChapterKey !== null && activeChapterKey !== undefined ? String(activeChapterKey) : null;

        for (const key of Object.keys(rawChapters)) {
            const cp = rawChapters[key];
            if (!cp || typeof cp !== 'object') continue;
            if (cp.status === 'complete' && key !== activeKeyStr) {
                completedSet.add(String(key));
                compactChapters[key] = {
                    status: 'complete',
                    sourceHash: cp.sourceHash || (typeof cp.source === 'string' ? hashText(cp.source) : ''),
                    chunkCount: Number(cp.chunkCount || (Array.isArray(cp.outputs) ? cp.outputs.length : 0)) || 0,
                    charCount: Number(cp.charCount || (Array.isArray(cp.outputs) ? cp.outputs.reduce((s, t) => s + (t ? t.length : 0), 0) : 0)) || 0,
                    completedAt: Number(cp.completedAt || now) || now,
                };
            } else {
                compactChapters[key] = cp;
                if (Array.isArray(cp.outputs) && (activeKeyStr === null || key === activeKeyStr)) {
                    partialChunks = cp.outputs.slice();
                    chunksDone = cp.outputs.filter(Boolean).length;
                    chunksTotal = cp.outputs.length;
                }
            }
        }

        const ts = Number(job.updatedAt || now) || now;
        const normalized = Object.assign({}, job, {
            schemaVersion: SCHEMA_VERSION,
            bookId: job.bookId,
            ownerId: job.ownerId || 'guest',
            title: String(job.title || '').slice(0, 200),
            targetLang: job.targetLang || 'ka',
            engineMode: job.engineMode || 'auto',
            chapterIndex: chapterIndex,
            chapterIdx: chapterIndex,
            totalChapters: totalChapters,
            completedChapterIds: Array.from(completedSet),
            currentChapterChunksDone: chunksDone,
            currentChapterTotalChunks: chunksTotal,
            partialChapterChunks: partialChunks,
            bookGlossary: boundGlossary(job.bookGlossary),
            rollingAnchors: boundRollingAnchors(job.rollingAnchors),
            startedAt: Number(job.startedAt || job.telemetry?.startedAt || ts) || ts,
            updatedAt: ts,
            heartbeatAt: Number(job.heartbeatAt || ts) || ts,
            tabSessionId: tabSessionId || job.tabSessionId || TAB_SESSION_ID,
            lastError: job.lastError ? String(job.lastError).slice(0, 320) : (job.error ? String(job.error).slice(0, 320) : null),
            consecutiveErrors: Math.max(0, Number(job.consecutiveErrors || 0) || 0),
            status: normalizeStatus(job.status),
            chapters: compactChapters,
        });
        return normalized;
    }

    function buildSummaryPointer(job) {
        const chapterIndex = Math.max(0, Number(job?.chapterIndex ?? job?.chapterIdx ?? 0) || 0);
        const pointer = {
            v: SCHEMA_VERSION,
            bookId: job?.bookId,
            title: String(job?.title || '').slice(0, 120),
            targetLang: job?.targetLang || 'ka',
            engineMode: job?.engineMode || 'auto',
            status: normalizeStatus(job?.status),
            mode: job?.mode === 'refine' ? 'refine' : 'translate',
            retranslate: Boolean(job?.retranslate),
            chapterIndex: chapterIndex,
            chapterIdx: chapterIndex,
            totalChapters: Math.max(0, Number(job?.totalChapters || 0) || 0),
            completedCount: Array.isArray(job?.completedChapterIds) ? job.completedChapterIds.length : 0,
            currentChapterChunksDone: Math.max(0, Number(job?.currentChapterChunksDone || 0) || 0),
            currentChapterTotalChunks: Math.max(0, Number(job?.currentChapterTotalChunks || 0) || 0),
            lastError: job?.lastError ? String(job.lastError).slice(0, 180) : null,
            consecutiveErrors: Math.max(0, Number(job?.consecutiveErrors || 0) || 0),
            tabSessionId: job?.tabSessionId || TAB_SESSION_ID,
            startedAt: Number(job?.startedAt || Date.now()) || Date.now(),
            updatedAt: Number(job?.updatedAt || Date.now()) || Date.now(),
            heartbeatAt: Number(job?.heartbeatAt || job?.updatedAt || Date.now()) || Date.now(),
        };
        let serialized = JSON.stringify(pointer);
        if (serialized.length > MAX_POINTER_BYTES) {
            pointer.title = pointer.title.slice(0, 48);
            pointer.lastError = pointer.lastError ? pointer.lastError.slice(0, 80) : null;
            serialized = JSON.stringify(pointer);
        }
        return { pointer, serialized };
    }

    function create({ indexedDBImpl, storage } = {}) {
        const idb = indexedDBImpl !== undefined ? indexedDBImpl : (typeof indexedDB !== 'undefined' ? indexedDB : null);
        const ls = storage !== undefined ? storage : (typeof localStorage !== 'undefined' ? localStorage : null);
        const memoryFallback = new Map();
        let opening = null;

        function open() {
            if (!idb || typeof idb.open !== 'function') {
                return Promise.reject(new Error('IndexedDB unavailable'));
            }
            if (!opening) {
                opening = new Promise((resolve, reject) => {
                    const request = idb.open(DB_NAME, 1);
                    request.onupgradeneeded = () => {
                        if (!request.result.objectStoreNames || !request.result.objectStoreNames.contains(STORE_NAME)) {
                            request.result.createObjectStore(STORE_NAME);
                        }
                    };
                    request.onsuccess = () => {
                        request.result.onversionchange = () => {
                            try { request.result.close(); } catch (_) {}
                            opening = null;
                        };
                        resolve(request.result);
                    };
                    request.onblocked = () => reject(new Error('Close other studio tabs to unlock checkpoint storage'));
                    request.onerror = () => reject(request.error || new Error('Checkpoint DB open failed'));
                }).catch(error => {
                    opening = null;
                    throw error;
                });
            }
            return opening;
        }

        async function transact(mode, action) {
            const db = await open();
            return new Promise((resolve, reject) => {
                const tx = db.transaction(STORE_NAME, mode);
                const request = action(tx.objectStore(STORE_NAME));
                tx.oncomplete = () => resolve(request ? request.result : undefined);
                tx.onabort = tx.onerror = () => reject(tx.error || new Error('Checkpoint storage failed'));
            });
        }

        const openOutbox = async () => {
            if (!idb) throw new Error('Translation sync requires durable browser storage');
            return open();
        };

        async function putMutation(key, entry) {
            await openOutbox();
            await transact('readwrite', store => store.put(entry, key));
        }

        async function listMutations(prefix) {
            if (!idb) throw new Error('Translation sync requires durable browser storage');
            const db = await open();
            return new Promise((resolve, reject) => {
                const tx = db.transaction(STORE_NAME, 'readonly');
                const rows = [];
                // Only walk the mutation key range. Checkpoints can contain large text.
                const range = IDBKeyRange.bound(prefix, prefix + '\uffff');
                const request = tx.objectStore(STORE_NAME).openCursor(range);
                request.onsuccess = () => {
                    const cursor = request.result;
                    if (!cursor) return;
                    rows.push([cursor.key, cursor.value]);
                    cursor.continue();
                };
                tx.oncomplete = () => resolve(rows);
                tx.onabort = tx.onerror = () => reject(tx.error || new Error('Unable to read pending translation writes'));
            });
        }

        async function acknowledgeMutation(key, mutationId) {
            const db = await openOutbox();
            return new Promise((resolve, reject) => {
                const tx = db.transaction(STORE_NAME, 'readwrite');
                const store = tx.objectStore(STORE_NAME);
                const request = store.get(key);
                request.onsuccess = () => {
                    if (request.result?.mutationId === mutationId) store.delete(key);
                };
                tx.oncomplete = () => resolve();
                tx.onabort = tx.onerror = () => reject(tx.error || new Error('Unable to acknowledge translation write'));
            });
        }

        async function withTranslationLease(key, run) {
            const db = await openOutbox();
            const leaseKey = 'translation-lease:' + key;
            const token = TAB_SESSION_ID + ':' + Date.now();
            const ttl = STALE_LOCK_MS;
            let lost = false;

            function change(operation) {
                return new Promise((resolve, reject) => {
                    const tx = db.transaction(STORE_NAME, 'readwrite');
                    const store = tx.objectStore(STORE_NAME);
                    const request = store.get(leaseKey);
                    let changed = false;
                    request.onsuccess = () => {
                        const lease = request.result;
                        const now = Date.now();
                        if (operation === 'release') {
                            if (lease?.token === token) store.delete(leaseKey);
                            return;
                        }
                        const allowed = operation === 'acquire'
                            ? !lease || lease.expiresAt <= now
                            : lease?.token === token && lease.expiresAt > now;
                        if (!allowed) return;
                        changed = true;
                        store.put({ token, expiresAt: now + ttl }, leaseKey);
                    };
                    tx.oncomplete = () => resolve(changed);
                    tx.onabort = tx.onerror = () => reject(tx.error || new Error('Unable to coordinate translation tabs'));
                });
            }

            if (!await change('acquire')) return run(null);
            const check = async () => {
                if (lost || !await change('renew')) {
                    lost = true;
                    throw new DOMException('Translation lease expired. Resume from the saved checkpoint.', 'AbortError');
                }
            };
            const timer = setInterval(() => void check().catch(() => { lost = true; }), ttl / 3);
            try {
                return await run({ check });
            } finally {
                clearInterval(timer);
                await change('release').catch(() => {});
            }
        }

        async function get(key) {
            const k = String(key);
            if (idb && typeof idb.open === 'function') {
                try {
                    const val = await transact('readonly', store => store.get(k));
                    if (val !== undefined) return val;
                } catch (_) {
                    // Fall through to memory fallback if IndexedDB is blocked/private.
                }
            }
            return memoryFallback.has(k) ? cloneSafe(memoryFallback.get(k)) : undefined;
        }

        async function put(key, value) {
            const k = String(key);
            const copy = cloneSafe(value);
            memoryFallback.set(k, copy);
            if (idb && typeof idb.open === 'function') {
                try {
                    await transact('readwrite', store => store.put(copy, k));
                    return;
                } catch (err) {
                    // If IndexedDB fails due to private browsing/quota, retain memory copy so active job keeps running
                    if (err && /unlock checkpoint storage/i.test(String(err.message || ''))) {
                        // Non-fatal fallback to memory when blocked
                        return;
                    }
                    throw err;
                }
            }
        }

        async function remove(key) {
            const k = String(key);
            memoryFallback.delete(k);
            if (idb && typeof idb.open === 'function') {
                try {
                    await transact('readwrite', store => store.delete(k));
                } catch (_) {}
            }
        }

        async function listKeys() {
            const keys = new Set(memoryFallback.keys());
            if (idb && typeof idb.open === 'function') {
                try {
                    const idbKeys = await transact('readonly', store => store.getAllKeys ? store.getAllKeys() : null);
                    if (Array.isArray(idbKeys)) idbKeys.forEach(k => keys.add(String(k)));
                } catch (_) {}
            }
            return Array.from(keys);
        }

        function writePointer(key, job, storageOverride) {
            const targetLs = storageOverride || ls;
            if (!targetLs || typeof targetLs.setItem !== 'function') return null;
            const { pointer, serialized } = buildSummaryPointer(job);
            try {
                targetLs.setItem(String(key), serialized);
            } catch (_) {
                // Never throw QuotaExceededError from compact pointer writes
            }
            return pointer;
        }

        function removePointer(key, storageOverride) {
            const targetLs = storageOverride || ls;
            if (!targetLs || typeof targetLs.removeItem !== 'function') return;
            try { targetLs.removeItem(String(key)); } catch (_) {}
        }

        async function saveCheckpoint(key, job, opts = {}) {
            if (!key || !job) return null;
            const now = opts.now || Date.now();
            const compacted = compactCheckpoint(
                Object.assign({}, job, { updatedAt: now, heartbeatAt: now }),
                { activeChapterKey: opts.activeChapterKey ?? null, now, tabSessionId: opts.tabSessionId || TAB_SESSION_ID }
            );
            await put(key, compacted);
            writePointer(key, compacted, opts.storage);
            return compacted;
        }

        async function loadCheckpoint(key, opts = {}) {
            if (!key) return null;
            const raw = await get(key);
            if (raw && typeof raw === 'object') {
                return compactCheckpoint(raw, { now: opts.now || Date.now() });
            }
            const targetLs = opts.storage || ls;
            if (targetLs && typeof targetLs.getItem === 'function') {
                try {
                    const ptrRaw = targetLs.getItem(String(key));
                    if (ptrRaw) {
                        const parsed = JSON.parse(ptrRaw);
                        if (parsed && typeof parsed === 'object' && parsed.bookId) {
                            return compactCheckpoint(parsed, { now: opts.now || Date.now() });
                        }
                    }
                } catch (_) {}
            }
            return null;
        }

        async function touchHeartbeat(key, patch = {}, opts = {}) {
            if (!key) return null;
            const now = opts.now || Date.now();
            const targetLs = opts.storage || ls;
            let pointer = null;
            if (targetLs && typeof targetLs.getItem === 'function') {
                try {
                    const raw = targetLs.getItem(String(key));
                    if (raw) pointer = JSON.parse(raw);
                } catch (_) {}
            }
            const nextPtr = Object.assign({}, pointer || {}, patch, {
                heartbeatAt: now,
                updatedAt: now,
                tabSessionId: opts.tabSessionId || TAB_SESSION_ID,
            });
            if (nextPtr.bookId) writePointer(key, nextPtr, targetLs);
            const mem = memoryFallback.get(String(key));
            if (mem && typeof mem === 'object') {
                Object.assign(mem, patch, { heartbeatAt: now, updatedAt: now, tabSessionId: opts.tabSessionId || TAB_SESSION_ID });
            }
            return nextPtr;
        }

        async function removeCheckpoint(key, opts = {}) {
            if (!key) return;
            await remove(key);
            removePointer(key, opts.storage);
        }

        function listResumablePointers(ownerPrefix, opts = {}) {
            const targetLs = opts.storage || ls;
            if (!targetLs || typeof targetLs.length !== 'number') return [];
            const now = opts.now || Date.now();
            const staleMs = opts.staleMs || STALE_LOCK_MS;
            const results = [];
            for (let i = 0; i < targetLs.length; i++) {
                const key = targetLs.key(i);
                if (!key || (ownerPrefix && !key.startsWith(ownerPrefix))) continue;
                try {
                    const raw = targetLs.getItem(key);
                    if (!raw || raw.length > 8192) continue;
                    const parsed = JSON.parse(raw);
                    if (!parsed || typeof parsed !== 'object' || !parsed.bookId) continue;
                    const status = normalizeStatus(parsed.status);
                    if (!isResumableStatus(status)) continue;
                    const stale = isStaleRunningLock(parsed, { now, staleMs });
                    results.push(Object.assign({}, parsed, {
                        key,
                        status,
                        chapterIndex: Math.max(0, Number(parsed.chapterIndex ?? parsed.chapterIdx ?? 0) || 0),
                        chapterIdx: Math.max(0, Number(parsed.chapterIndex ?? parsed.chapterIdx ?? 0) || 0),
                        isStaleLock: stale,
                        canResume: status === 'paused' || status === 'failed' || stale,
                    }));
                } catch (_) {}
            }
            results.sort((a, b) => (Number(b.updatedAt || 0) - Number(a.updatedAt || 0)));
            return results;
        }

        return {
            get,
            put,
            remove,
            listKeys,
            withTranslationLease: idb ? withTranslationLease : undefined,
            putMutation,
            listMutations,
            acknowledgeMutation,
            saveCheckpoint,
            loadCheckpoint,
            touchHeartbeat,
            removeCheckpoint,
            listResumablePointers,
            writePointer,
            removePointer,
            compactCheckpoint,
            normalizeCheckpoint: compactCheckpoint,
            buildSummaryPointer,
            isStaleRunningLock,
            isResumableStatus,
            hashText,
            TAB_SESSION_ID,
            STALE_LOCK_MS,
            SCHEMA_VERSION,
        };
    }

    const defaultInstance = create();
    return Object.assign(defaultInstance, {
        create,
        compactCheckpoint,
        normalizeCheckpoint: compactCheckpoint,
        buildSummaryPointer,
        isStaleRunningLock,
        isResumableStatus,
        hashText,
        TAB_SESSION_ID,
        STALE_LOCK_MS,
        SCHEMA_VERSION,
    });
});
