(function(root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.EngbotLibrarySync = api;
})(typeof globalThis === 'undefined' ? this : globalThis, function() {
    'use strict';

    // Keep URL `in.(...)` lists compact (~560 bytes for 15 UUIDs) and response
    // payloads mobile-friendly so Nginx/Kong/CDN header buffers and mobile RAM
    // are never overwhelmed by 100+ chapter books.
    const DEFAULT_BATCH_SIZE = 15;
    const MAX_BATCH_SIZE = 20;
    const MAX_CACHE_SNAPSHOT_BYTES = 24 * 1024 * 1024;

    function safeClone(value) {
        if (typeof structuredClone === 'function') {
            try { return structuredClone(value); } catch (_) {}
        }
        return JSON.parse(JSON.stringify(value));
    }

    function isAuthError(error) {
        if (!error) return false;
        if (error.isAuthError === true) return true;
        const status = Number(error.status || error.statusCode || 0);
        if (status === 401 || status === 403) return true;
        const code = String(error.code || '').toUpperCase();
        if (code === 'PGRST301' || code === 'PGRST302' || code === '42501' || code === 'AUTH_SESSION_MISSING' || code === 'INVALID_JWT') {
            return true;
        }
        const name = String(error.name || '');
        if (name === 'AuthSessionMissingError' || name === 'AuthApiError') return true;
        const msg = String(error.message || error.details || error.hint || '');
        return /jwt expired|invalid jwt|not authenticated|auth session missing|invalid claim|token.*expired|unauthorized|permission denied/i.test(msg);
    }

    function isRetryableBatchError(error) {
        if (!error || isAuthError(error)) return false;
        const status = Number(error.status || error.statusCode || 0);
        if (status === 413 || status === 414 || status === 500 || status === 502 || status === 503 || status === 504) {
            return true;
        }
        const name = String(error.name || '');
        if (name === 'AbortError' || name === 'TimeoutError' || name === 'TypeError') {
            return true;
        }
        const text = String(error.message || '') + ' ' + String(error.details || '') + ' ' + String(error.code || '');
        return /\b(413|414|502|503|504)\b|bad gateway|uri too long|request-uri|too big|too large|header|payload|gateway timeout|timed?\s*out|timeout|failed to fetch|networkerror|network error|load failed|fetch failed|econnreset|socket hang up|aborted/i.test(text);
    }

    function isQuotaError(error) {
        if (!error) return false;
        const name = String(error.name || '');
        const code = Number(error.code || 0);
        if (name === 'QuotaExceededError' || code === 22 || code === 1014) return true;
        return /quota|storage.*full|disk.*full|insufficient.*space|not enough space/i.test(String(error.message || ''));
    }

    function estimateSnapshotBytes(books, chapters) {
        let chars = 256;
        for (const b of books) {
            if (!b) continue;
            chars += 256 + String(b.title || '').length + String(b.author || '').length + String(b.cover_url || '').length;
            if (b.metadata) {
                if (typeof b.metadata.coverUrl === 'string') chars += b.metadata.coverUrl.length;
                if (b.metadata.glossary) chars += 2048;
            }
        }
        for (const c of chapters) {
            if (!c) continue;
            chars += 256 + String(c.title || '').length + String(c.text_content || '').length;
            if (c.metadata && typeof c.metadata.text_ka === 'string') {
                chars += c.metadata.text_ka.length;
            }
        }
        return chars * 2;
    }

    function snapshotHasIncompleteBooks(booksMap, chaptersMap) {
        if (!booksMap || booksMap.size === 0) return false;
        let hasExpectedChapters = false;
        for (const book of booksMap.values()) {
            if (book && Number(book.total_chapters) > 0) {
                hasExpectedChapters = true;
                break;
            }
        }
        if (!hasExpectedChapters) return false;
        const counts = new Map();
        for (const chapter of chaptersMap.values()) {
            if (chapter && chapter.book_id) {
                counts.set(chapter.book_id, (counts.get(chapter.book_id) || 0) + 1);
            }
        }
        for (const book of booksMap.values()) {
            if (book && Number(book.total_chapters) > 0 && !counts.get(book.id)) {
                return true;
            }
        }
        return false;
    }

    function removeCachedSnapshot(storage, user) {
        if (!storage || !user) return Promise.resolve();
        if (typeof storage.remove === 'function') {
            return Promise.resolve().then(() => storage.remove(user)).catch(() => {});
        }
        return Promise.resolve();
    }

    // Keep authoritative content in the database. Poll only compact revisions,
    // then fetch changed rows. A full reconnect still reconciles all deletions.
    function create({owner, load, getRevision, storage, batchSize = DEFAULT_BATCH_SIZE, maxCacheBytes = MAX_CACHE_SNAPSHOT_BYTES}) {
        const initialBatchSize = Math.max(1, Math.min(MAX_BATCH_SIZE, Number(batchSize) || DEFAULT_BATCH_SIZE));
        let account = null, generation = 0, pending = null;
        let savedRevision = null, dirty = true;
        let hydrated = false, invalidations = 0;
        let deletedBooks = [];
        let saved = {books:new Map(),chapters:new Map()};

        function clear() {
            generation++;
            account = null;
            pending = null;
            savedRevision = null;
            dirty = true;
            hydrated = false;
            invalidations = 0;
            deletedBooks = [];
            saved = {books:new Map(),chapters:new Map()};
        }

        function invalidate(options) {
            dirty = true;
            savedRevision = null;
            invalidations++;
            if (options && options.clearStorage) {
                const targetUser = account || (typeof owner === 'function' ? owner() : null);
                removeCachedSnapshot(storage, targetUser);
            }
        }

        function resetCache(userOverride) {
            const targetUser = userOverride || account || (typeof owner === 'function' ? owner() : null);
            generation++;
            pending = null;
            savedRevision = null;
            dirty = true;
            hydrated = false;
            invalidations++;
            saved = {books:new Map(),chapters:new Map()};
            return removeCachedSnapshot(storage, targetUser);
        }

        function persistSnapshotSafe(user, revisionValue, booksArr, chaptersArr) {
            if (!storage || !user) return Promise.resolve();
            if (estimateSnapshotBytes(booksArr, chaptersArr) > maxCacheBytes) {
                return removeCachedSnapshot(storage, user);
            }
            const payload = {
                schema: 1,
                owner: user,
                revision: revisionValue,
                books: booksArr,
                chapters: chaptersArr,
            };
            return Promise.resolve()
                .then(() => storage.set(user, payload))
                .catch(err => {
                    // Never leave a stale pre-mutation snapshot behind when storage
                    // rejects a newer snapshot (e.g. Android QuotaExceededError).
                    if (isQuotaError(err) && typeof storage.clear === 'function') {
                        return Promise.resolve().then(() => storage.clear()).catch(() => removeCachedSnapshot(storage, user));
                    }
                    return removeCachedSnapshot(storage, user);
                });
        }

        function evictBook(bookIdOrSlug, rowId) {
            const sid = bookIdOrSlug !== undefined && bookIdOrSlug !== null ? String(bookIdOrSlug) : '';
            const rid = rowId !== undefined && rowId !== null ? String(rowId) : '';
            const removedBookIds = new Set();
            if (rid) removedBookIds.add(rid);

            for (const [id, row] of saved.books.entries()) {
                if ((sid && (String(id) === sid || String(row.slug || '') === sid)) || (rid && String(id) === rid)) {
                    removedBookIds.add(String(id));
                    saved.books.delete(id);
                }
            }
            if (removedBookIds.size > 0) {
                for (const [cid, crow] of saved.chapters.entries()) {
                    if (crow && removedBookIds.has(String(crow.book_id))) {
                        saved.chapters.delete(cid);
                    }
                }
            }
            invalidate();
            const targetUser = account || (typeof owner === 'function' ? owner() : null);
            if (!storage || !targetUser) return Promise.resolve();
            if (hydrated && saved.books.size > 0) {
                return persistSnapshotSafe(targetUser, null, [...saved.books.values()], [...saved.chapters.values()]);
            }
            return removeCachedSnapshot(storage, targetUser);
        }

        function snapshot() {
            return safeClone({books:[...saved.books.values()],chapters:[...saved.chapters.values()]});
        }

        async function fetchSliceAdaptive(table, slice, user, state) {
            try {
                const rows = await load(table, '*', slice, user);
                return Array.isArray(rows) ? rows : [];
            } catch (error) {
                if (slice.length <= 1 || !isRetryableBatchError(error)) {
                    throw error;
                }
                const mid = Math.max(1, Math.floor(slice.length / 2));
                if (mid < state.batchSize) state.batchSize = mid;
                const left = await fetchSliceAdaptive(table, slice.slice(0, mid), user, state);
                const right = await fetchSliceAdaptive(table, slice.slice(mid), user, state);
                return left.concat(right);
            }
        }

        async function loadChangedRows(table, changedIds, user) {
            const fresh = new Map();
            const state = { batchSize: initialBatchSize };
            let index = 0;
            while (index < changedIds.length) {
                const count = Math.max(1, Math.min(state.batchSize, changedIds.length - index));
                const slice = changedIds.slice(index, index + count);
                const rows = await fetchSliceAdaptive(table, slice, user, state);
                for (const row of rows) {
                    if (row && row.id !== undefined) fresh.set(row.id, row);
                }
                index += slice.length;
            }
            return fresh;
        }

        async function read(options) {
            const forceRefresh = Boolean(options && options.forceRefresh);
            const user = owner();
            if (account !== user) {clear();account=user;}
            if (!user) return {books:[],chapters:[]};
            if (forceRefresh) invalidate();
            if (pending) {
                if (!forceRefresh) return pending;
                try { await pending; } catch (_) {}
                if (owner() !== user) return {books:[],chapters:[]};
                if (!dirty) return snapshot();
            }
            const revision = generation;
            const task = (async () => {
                if (!hydrated && storage) {
                    const before = invalidations;
                    let cached;
                    try {cached = await storage.get(user);} catch (_) { /* Cache failure must not block the cloud. */ }
                    if (owner() !== user || generation !== revision) return {books:[],chapters:[]};
                    hydrated = true;
                    if (validSnapshot(cached,user)) {
                        saved = {books:new Map(cached.books.map(row=>[row.id,row])),chapters:new Map(cached.chapters.map(row=>[row.id,row]))};
                        savedRevision = cached.revision;
                        // A reconnect/write during hydration or incomplete chapter coverage still forces reconciliation.
                        dirty = before !== invalidations || before !== 0 || snapshotHasIncompleteBooks(saved.books, saved.chapters);
                    } else if (cached !== undefined && cached !== null) {
                        removeCachedSnapshot(storage, user);
                    }
                }
                const serverRevision = getRevision ? await getRevision(user) : null;
                if (owner() !== user || generation !== revision) return {books:[],chapters:[]};
                if (!dirty && serverRevision !== null && serverRevision !== '' && serverRevision === savedRevision && !snapshotHasIncompleteBooks(saved.books, saved.chapters)) {
                    return snapshot();
                }
                // Clear before I/O, so an event during the read keeps the cache dirty.
                dirty = false;
                const next = {};
                for (const table of ['books','chapters']) {
                    const rawManifest = await load(table,'id,updated_at',null,user);
                    const manifestMap = new Map();
                    for (const row of (Array.isArray(rawManifest) ? rawManifest : [])) {
                        if (row && row.id !== undefined) manifestMap.set(row.id, row);
                    }
                    const manifest = [...manifestMap.values()];
                    const changed = [];
                    for (const row of manifest) {
                        if (!row.updated_at || saved[table].get(row.id)?.updated_at !== row.updated_at) {
                            changed.push(row.id);
                        }
                    }
                    const fresh = changed.length > 0 ? await loadChangedRows(table, changed, user) : new Map();
                    // Build from the manifest, never from a union with old records.
                    // If a row disappeared during this read, don't resurrect it.
                    const changedIds = new Set(changed);
                    next[table] = new Map();
                    for (const row of manifest) {
                        const value = changedIds.has(row.id) ? fresh.get(row.id) : saved[table].get(row.id);
                        if (value) next[table].set(row.id,value);
                    }
                }
                // Drop orphaned chapters whose parent book disappeared mid-sync.
                for (const [cid, crow] of next.chapters.entries()) {
                    if (crow && crow.book_id && !next.books.has(crow.book_id)) {
                        next.chapters.delete(cid);
                    }
                }
                if (owner() !== user || generation !== revision) return {books:[],chapters:[]};
                deletedBooks.push(...[...saved.books.values()].filter(row=>!next.books.has(row.id)));
                saved = next;
                savedRevision = dirty ? null : serverRevision;
                if (storage) {
                    const booksArr = [...saved.books.values()];
                    const chaptersArr = [...saved.chapters.values()];
                    // Persistence is optional and never delays reading or playback.
                    persistSnapshotSafe(user, savedRevision, booksArr, chaptersArr);
                }
                // Consumers can edit studio objects without mutating revision caches.
                return snapshot();
            })();
            pending = task;
            try {return await task;} catch(error) {if (generation === revision) invalidate();throw error;} finally {if(pending===task)pending=null;}
        }
        return {
            read,
            clear,
            invalidate,
            resetCache,
            evictBook,
            takeDeletedBooks:()=>deletedBooks.splice(0),
        };
    }

    function validSnapshot(value, user) {
        if (!value || value.schema !== 1 || value.owner !== user ||
            !(value.revision === null || typeof value.revision === 'string')) return false;
        for (const table of ['books','chapters']) {
            if (!Array.isArray(value[table]) || value[table].some(row=>!row || typeof row.id !== 'string' || row.user_id !== user)) return false;
            if (new Set(value[table].map(row=>row.id)).size !== value[table].length) return false;
        }
        return true;
    }

    function persistentStorage(scope, indexedDB = globalThis.indexedDB) {
        let database;
        function open() {
            if (!database) database = new Promise((resolve,reject)=>{
                if (!indexedDB) return reject(new Error('Cache unavailable'));
                const request = indexedDB.open('EngbotLibraryRevisions',1);
                request.onupgradeneeded = ()=>{
                    const db = request.result;
                    if (db && (!db.objectStoreNames || !db.objectStoreNames.contains('snapshots'))) {
                        db.createObjectStore('snapshots');
                    }
                };
                request.onsuccess = ()=>{
                    const db = request.result;
                    if (db) {
                        db.onversionchange = ()=>{ try { db.close(); } catch(_){} database = null; };
                        db.onclose = ()=>{ database = null; };
                    }
                    resolve(db);
                };
                request.onerror = ()=>reject(request.error || new Error('Cache open failed'));
                request.onblocked = ()=>reject(new Error('Cache busy'));
            }).catch(error=>{database = null; throw error;});
            return database;
        }
        async function transact(user, value, mode) {
            const db = await open();
            return new Promise((resolve,reject)=>{
                let settled = false;
                function fail(err) {
                    if (settled) return;
                    settled = true;
                    if (err && err.name === 'InvalidStateError') database = null;
                    reject(err || new Error('Cache transaction failed'));
                }
                try {
                    const isWrite = mode !== 'get';
                    const tx = db.transaction('snapshots', isWrite ? 'readwrite' : 'readonly');
                    const store = tx.objectStore('snapshots');
                    const key = scope + ':' + user;
                    let request;
                    if (mode === 'set') request = store.put(value, key);
                    else if (mode === 'remove') request = store.delete(key);
                    else if (mode === 'clear') request = store.clear();
                    else request = store.get(key);
                    if (request && typeof request === 'object') {
                        request.onerror = () => fail(request.error || tx.error);
                    }
                    tx.oncomplete = () => {
                        if (settled) return;
                        settled = true;
                        resolve(request ? request.result : undefined);
                    };
                    tx.onerror = tx.onabort = () => fail(tx.error || (request && request.error));
                } catch (err) {
                    fail(err);
                }
            });
        }
        return {
            get: user => transact(user, null, 'get'),
            set: (user, value) => transact(user, value, 'set').catch(err => {
                if (isQuotaError(err)) {
                    return transact(user, null, 'remove').catch(() => {}).then(() => { throw err; });
                }
                throw err;
            }),
            remove: user => transact(user, null, 'remove'),
            clear: () => transact('', null, 'clear'),
        };
    }

    function canonical(value) {
        if (Array.isArray(value)) return value.map(canonical);
        if (value && typeof value==='object') return Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])]));
        return value;
    }

    // Compare only fields the caller owns; retain server-owned status/timestamps.
    function changedRows(desired, existing, key) {
        const indexed=new Map(existing.map(row=>[row[key],row]));
        return desired.filter(row=>{
            const old=indexed.get(row[key]);
            return !old || Object.keys(row).some(k=>JSON.stringify(canonical(row[k]))!==JSON.stringify(canonical(old[k])));
        });
    }

    return {
        create,
        changedRows,
        persistentStorage,
        validSnapshot,
        DEFAULT_BATCH_SIZE,
        MAX_BATCH_SIZE,
    };
});
