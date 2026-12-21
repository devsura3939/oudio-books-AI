(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.EngbotReading = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const _hashCache = new Map();
    const HASH_CACHE_LIMIT = 16;
    function hash(text) {
        const s = String(text);
        const cached = _hashCache.get(s);
        if (cached !== undefined) {
            _hashCache.delete(s);
            _hashCache.set(s, cached);
            return cached;
        }
        let h = 2166136261;
        for (const c of s) h = Math.imul(h ^ c.codePointAt(0), 16777619);
        const out = (h >>> 0).toString(36);
        if (_hashCache.size >= HASH_CACHE_LIMIT) {
            _hashCache.delete(_hashCache.keys().next().value);
        }
        _hashCache.set(s, out);
        return out;
    }
    function position(chapter, language, sentences, index, mode) {
        const i = Math.max(0, Math.min(Math.floor(index) || 0, sentences.length - 1));
        return { chapterId: chapter.id, language, sentence: i, anchor: (sentences[i]?.text || sentences[i] || '').slice(0, 180),
            fingerprint: hash(chapter['text_' + language] || chapter.text || ''), mode, savedAt: new Date().toISOString() };
    }
    function resolve(saved, chapter, language, sentences) {
        if (!saved || String(saved.chapterId) !== String(chapter.id) || (saved.language && saved.language !== language)) return 0;
        const index = Math.max(0, Math.min(saved.sentence || 0, sentences.length - 1));
        if (!saved.anchor) return index;
        const normalize = text => String(text || '').replace(/(?<!\S)_{12,}(?!\S)/gu, ' ').replace(/\s+/gu, ' ').trim();
        const anchor = normalize(saved.anchor);
        // A layout-engine update can change sentence boundaries without changing raw book text.
        if (saved.fingerprint === hash(chapter['text_' + language] || chapter.text || '') && (!anchor || normalize(sentences[index]?.text || sentences[index]).startsWith(anchor))) return index;
        const matches = sentences.map((s, i) => {
            const text = normalize(s.text || s);
            return anchor && text && (text.startsWith(anchor) || anchor.startsWith(text)) ? i : -1;
        }).filter(i => i >= 0);
        return matches.sort((a, b) => Math.abs(a - saved.sentence) - Math.abs(b - saved.sentence))[0] ?? index;
    }
    function merge(local, remote) {
        const next = { ...local };
        for (const row of remote) {
            const current = next[row.slot];
            const remoteTs = Date.parse(row.observed_at) || 0;
            const currentTs = Date.parse(current?.observed_at) || 0;
            if (!current || remoteTs > currentTs ||
                (!current.pending && row.observed_at === current.observed_at)) next[row.slot] = { ...row, pending: false };
        }
        return next;
    }
    function normalizeBookmarkRows(rawMap) {
        if (!rawMap || typeof rawMap !== 'object') return [];
        const rows = [];
        for (const [slot, entry] of Object.entries(rawMap)) {
            if (!String(slot).startsWith('bookmark:') || !entry || typeof entry !== 'object') continue;
            const value = entry.value && typeof entry.value === 'object' ? entry.value : null;
            if (!value) continue;
            rows.push({
                slot,
                value,
                observed_at: entry.observed_at || value.savedAt || new Date(0).toISOString()
            });
        }
        return rows;
    }
    function extractBookmarkMap(entries) {
        const out = {};
        for (const [slot, entry] of Object.entries(entries || {})) {
            if (!String(slot).startsWith('bookmark:') || !entry || !entry.value) continue;
            out[slot] = {
                slot,
                value: entry.value,
                observed_at: entry.observed_at || new Date().toISOString()
            };
        }
        return out;
    }
    function entriesSignature(entries) {
        const keys = Object.keys(entries || {}).sort();
        return keys.map(k => {
            const e = entries[k];
            return k + '@' + (e?.observed_at || '') + ':' + (e?.value?.deleted ? '1' : '0') + ':' + (e?.value?.sentence ?? '');
        }).join('|');
    }
    function create({ storage, user, client, onStatus = () => {}, onChange = () => {}, syncCloudBookmarks = null, fetchCloudBookmarks = null }) {
        const contexts = new Map(); let channel, subscribedOwner;
        function scopedBackupKey(owner, book) {
            return 'lumina_bookmarks_v2:' + owner + ':' + (book.id || book.slug);
        }
        function write(ctx, syncBookmarkBackup = true) {
            if (!ctx.deleted) {
                storage.setItem(ctx.key, JSON.stringify(ctx.entries));
                if (syncBookmarkBackup) {
                    try {
                        const bms = extractBookmarkMap(ctx.entries);
                        const bKey = scopedBackupKey(ctx.owner, ctx.book);
                        if (Object.keys(bms).length > 0) {
                            storage.setItem(bKey, JSON.stringify(bms));
                            if (ctx.book && typeof ctx.book === 'object') {
                                ctx.book.bookmarks = bms;
                            }
                        }
                    } catch (_) {}
                }
            }
        }
        function context(book) {
            const owner = user() || 'guest';
            if (book.user_id && book.user_id !== owner && owner !== 'guest') throw new Error('This book belongs to another account.');
            const key = 'engbot_reading_v1:' + owner + ':' + book.id;
            if (!contexts.has(key)) {
                let entries = {}; try { entries = JSON.parse(storage.getItem(key) || '{}'); } catch (_) {}
                if (owner !== 'guest' && Object.keys(entries).length === 0) {
                    try {
                        const guestKey = 'engbot_reading_v1:guest:' + book.id;
                        const guestEntries = JSON.parse(storage.getItem(guestKey) || '{}');
                        if (guestEntries && Object.keys(guestEntries).length > 0) {
                            entries = { ...guestEntries };
                            storage.setItem(key, JSON.stringify(entries));
                        }
                    } catch (_) {}
                }
                // Account-scoped bookmark backup
                try {
                    const bKey = scopedBackupKey(owner, book);
                    const backup = JSON.parse(storage.getItem(bKey) || '{}');
                    const rows = normalizeBookmarkRows(backup);
                    if (rows.length > 0) {
                        entries = merge(entries, rows);
                        storage.setItem(key, JSON.stringify(entries));
                    }
                } catch (_) {}
                // One-time safe migration from legacy unscoped lumina_bookmarks_<bookId> for the owning account
                try {
                    const legacyKey = 'lumina_bookmarks_' + (book.id || book.slug);
                    const migratedKey = 'lumina_bm_migrated:' + (book.id || book.slug);
                    const legacyRaw = storage.getItem(legacyKey);
                    if (legacyRaw && (!book.user_id || book.user_id === owner)) {
                        const migratedTo = storage.getItem(migratedKey);
                        if (!migratedTo || migratedTo === owner) {
                            const legacy = JSON.parse(legacyRaw || '{}');
                            const legacyRows = normalizeBookmarkRows(legacy);
                            if (legacyRows.length > 0) {
                                entries = merge(entries, legacyRows);
                                for (const row of legacyRows) {
                                    if (entries[row.slot] && !entries[row.slot].pending) {
                                        entries[row.slot] = { ...entries[row.slot], pending: true };
                                    }
                                }
                                storage.setItem(key, JSON.stringify(entries));
                                storage.setItem(scopedBackupKey(owner, book), JSON.stringify(extractBookmarkMap(entries)));
                                storage.setItem(migratedKey, owner);
                            }
                        }
                    }
                } catch (_) {}
                contexts.set(key, { key, owner, book, entries, timer: null, flushing: false });
            }
            const ctx = contexts.get(key); ctx.book = book;
            // Always fold cloud bookmarks attached to book metadata (e.g. freshly fetched via getAllBooks)
            if (book.bookmarks && typeof book.bookmarks === 'object') {
                const cloudRows = normalizeBookmarkRows(book.bookmarks);
                if (cloudRows.length > 0) {
                    const prevSig = entriesSignature(ctx.entries);
                    const merged = merge(ctx.entries, cloudRows);
                    if (entriesSignature(merged) !== prevSig) {
                        ctx.entries = merged;
                        write(ctx);
                    }
                }
            }
            const sb = client();
            if (sb && subscribedOwner !== owner && owner !== 'guest') {
                if (channel) sb.removeChannel(channel);
                subscribedOwner = owner;
                channel = sb.channel('reader-entries-' + owner).on('postgres_changes', { event: '*', schema: 'public', table: 'reader_entries', filter: 'user_id=eq.' + owner }, event => {
                    if (user() !== owner || !event.new?.slot) return;
                    for (const entry of contexts.values()) if (!entry.deleted && entry.owner === owner && (entry.rowId === event.new.book_id || entry.book?.row_id === event.new.book_id)) {
                        const prevSig = entriesSignature(entry.entries);
                        entry.entries = merge(entry.entries, [event.new]); write(entry);
                        if (entriesSignature(entry.entries) !== prevSig) {
                            try { onChange(entry.book); } catch (_) {}
                        }
                    }
                }).subscribe();
            }
            return ctx;
        }
        async function rowId(ctx) {
            if (ctx.rowId) return ctx.rowId;
            if (ctx.book.row_id) return ctx.rowId = ctx.book.row_id;
            const sb = client(); if (!sb || user() !== ctx.owner) return null;
            let q = sb.from('books').select('id').eq('user_id', ctx.owner);
            q = /^[0-9a-f-]{36}$/i.test(String(ctx.book.id)) ? q.eq('id', ctx.book.id) : q.eq('slug', String(ctx.book.id));
            const { data, error } = await q.maybeSingle().abortSignal(AbortSignal.timeout(8000));
            if (error) throw error;
            return ctx.rowId = data?.id;
        }
        async function upsertReaderEntry(sb, ctx, id, slot, entry) {
            try {
                const { data, error } = await sb.rpc('save_reader_entry', { p_book: id, p_slot: slot, p_value: entry.value, p_observed: entry.observed_at }).abortSignal(AbortSignal.timeout(8000));
                if (!error && data?.[0]) return data[0];
            } catch (_) {}
            // Fallback: direct table upsert when save_reader_entry RPC is unavailable or rejects
            const { data, error } = await sb.from('reader_entries').upsert(
                { user_id: ctx.owner, book_id: id, slot, value: entry.value, observed_at: entry.observed_at },
                { onConflict: 'user_id,book_id,slot' }
            ).select('*').abortSignal(AbortSignal.timeout(8000));
            if (error) throw error;
            return data?.[0] || { slot, value: entry.value, observed_at: entry.observed_at };
        }
        async function flushContext(ctx) {
            clearTimeout(ctx.timer);
            ctx.timer = null;
            if (ctx.deleted || ctx.flushing || user() !== ctx.owner) return;
            ctx.flushing = true;
            let succeeded = false;
            let bookmarkMirrorOk = false;
            try {
                const sb = client();
                const hasPendingBookmarks = Object.entries(ctx.entries).some(([s, e]) => s.startsWith('bookmark:') && e?.pending);
                // Layer 1: reader_entries table (positions + bookmarks)
                if (sb) {
                    try {
                        const id = await rowId(ctx);
                        if (id) {
                            for (const [slot, entry] of Object.entries(ctx.entries)) {
                                if (ctx.deleted || !entry.pending || user() !== ctx.owner) continue;
                                const ack = await upsertReaderEntry(sb, ctx, id, slot, entry);
                                if (ctx.entries[slot]?.observed_at === entry.observed_at && ack) {
                                    ctx.entries[slot] = { ...ack, pending: false }; write(ctx);
                                }
                            }
                            succeeded = true;
                        }
                    } catch (_) {}
                }
                // Layer 2: Mirror bookmarks to books.metadata.bookmarks (guaranteed cross-device sync)
                if (typeof syncCloudBookmarks === 'function' && ctx.owner !== 'guest' && user() === ctx.owner && (hasPendingBookmarks || ctx._bookmarksDirty)) {
                    try {
                        const bmMap = extractBookmarkMap(ctx.entries);
                        const mergedCloud = await syncCloudBookmarks(ctx.book.id, bmMap);
                        if (mergedCloud && typeof mergedCloud === 'object') {
                            bookmarkMirrorOk = true;
                            ctx._bookmarksDirty = false;
                            const prevSig = entriesSignature(ctx.entries);
                            const cloudRows = normalizeBookmarkRows(mergedCloud);
                            for (const [slot, entry] of Object.entries(ctx.entries)) {
                                if (slot.startsWith('bookmark:') && entry?.pending && mergedCloud[slot]?.observed_at === entry.observed_at) {
                                    ctx.entries[slot] = { ...entry, pending: false };
                                }
                            }
                            ctx.entries = merge(ctx.entries, cloudRows);
                            ctx.book.bookmarks = extractBookmarkMap(ctx.entries);
                            write(ctx);
                            if (entriesSignature(ctx.entries) !== prevSig) {
                                try { onChange(ctx.book); } catch (_) {}
                            }
                        }
                    } catch (_) {}
                }
                const stillPending = Object.values(ctx.entries).some(e => e.pending);
                if (succeeded || (bookmarkMirrorOk && !stillPending)) {
                    onStatus('Synced across devices');
                    succeeded = true;
                } else if (stillPending) {
                    onStatus('Saved on this device · sync pending');
                }
            } catch (_) { onStatus('Saved on this device · sync pending'); }
            finally {
                ctx.flushing = false;
                if (!ctx.deleted && user() === ctx.owner && (Object.values(ctx.entries).some(e => e.pending) || ctx._bookmarksDirty)) {
                    ctx.timer = setTimeout(() => flushContext(ctx), succeeded ? 250 : 15000);
                }
            }
        }
        async function load(book) {
            const ctx = context(book);
            const prevSig = entriesSignature(ctx.entries);
            let cloudBmMap = null;
            try {
                const sb = client();
                const tasks = [];
                if (sb && user() === ctx.owner) {
                    tasks.push((async () => {
                        const id = await rowId(ctx);
                        if (!id || user() !== ctx.owner) return [];
                        const { data, error } = await sb.from('reader_entries').select('*').eq('book_id', id).eq('user_id', ctx.owner).abortSignal(AbortSignal.timeout(8000));
                        if (error) throw error;
                        return data || [];
                    })().catch(() => null));
                } else {
                    tasks.push(Promise.resolve(null));
                }
                if (typeof fetchCloudBookmarks === 'function' && ctx.owner !== 'guest' && user() === ctx.owner) {
                    tasks.push(Promise.resolve(fetchCloudBookmarks(book.id)).catch(() => null));
                } else {
                    tasks.push(Promise.resolve(null));
                }
                const [readerRows, fetchedBms] = await Promise.all(tasks);
                if (Array.isArray(readerRows) && readerRows.length > 0) {
                    ctx.entries = merge(ctx.entries, readerRows);
                }
                if (fetchedBms && typeof fetchedBms === 'object') {
                    cloudBmMap = fetchedBms;
                    const cloudRows = normalizeBookmarkRows(fetchedBms);
                    if (cloudRows.length > 0) {
                        ctx.entries = merge(ctx.entries, cloudRows);
                    }
                }
                // Detect local bookmarks not yet present (or newer) in books.metadata.bookmarks and backfill cloud
                if (cloudBmMap && typeof syncCloudBookmarks === 'function') {
                    const localBms = extractBookmarkMap(ctx.entries);
                    for (const [slot, entry] of Object.entries(localBms)) {
                        const remote = cloudBmMap[slot];
                        if (!remote || (Date.parse(entry.observed_at || '') || 0) > (Date.parse(remote.observed_at || '') || 0)) {
                            ctx._bookmarksDirty = true;
                            break;
                        }
                    }
                }
                write(ctx);
                if (entriesSignature(ctx.entries) !== prevSig) {
                    try { onChange(ctx.book); } catch (_) {}
                }
            } catch (_) { onStatus('Using saved positions on this device'); }
            void flushContext(ctx);
            return ctx.entries;
        }
        function save(book, slot, value, immediate = false) {
            const ctx = context(book), previous = ctx.entries[slot];
            const now = Math.max(Date.now(), Date.parse(previous?.observed_at || '') + 1 || 0);
            ctx.entries[slot] = { slot, value, observed_at: new Date(now).toISOString(), pending: true };
            const isBookmark = String(slot).startsWith('bookmark:');
            if (isBookmark) ctx._bookmarksDirty = true;
            write(ctx, isBookmark || Boolean(ctx._bookmarksDirty)); onStatus('Place saved');
            if (!ctx.timer) ctx.timer = setTimeout(() => { ctx.timer = null; void flushContext(ctx); }, immediate ? 0 : 2500);
            if (immediate) void flushContext(ctx);
            return ctx.entries[slot];
        }
        function flush() { for (const ctx of contexts.values()) if (ctx.owner === user()) void flushContext(ctx); }
        function forget(bookId) {
            const owner = user() || 'guest';
            const key = 'engbot_reading_v1:' + owner + ':' + bookId;
            const ctx = contexts.get(key); if (ctx) { ctx.deleted = true; clearTimeout(ctx.timer); contexts.delete(key); }
            storage.removeItem(key);
            try { storage.removeItem('lumina_bookmarks_v2:' + owner + ':' + bookId); } catch (_) {}
        }
        function reset() {
            for (const ctx of contexts.values()) {
                ctx.deleted = true;
                clearTimeout(ctx.timer);
                ctx.timer = null;
            }
            contexts.clear();
            if (channel) {
                try {
                    const sb = client();
                    if (sb && typeof sb.removeChannel === 'function') sb.removeChannel(channel);
                } catch (_) {}
                channel = null;
            }
            subscribedOwner = null;
        }
        return { load, save, flush, forget, reset, entries: book => context(book).entries };
    }
    return { hash, position, resolve, merge, create };
});
