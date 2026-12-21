(function () {
    'use strict';
    let activeDialog, closeDialog, restorePending = false, readerAnchor;
    const _lastBookSyncAt = new Map();
    function bookmarkBackupKey(book) {
        const owner = (typeof getCurrentUserId === 'function' ? getCurrentUserId() : null) || 'guest';
        return 'lumina_bookmarks_v2:' + owner + ':' + (book?.id || book?.slug || '');
    }
    const store = EngbotReading.create({
        storage: localStorage,
        user: () => getCurrentUserId(),
        client: () => window.LuminaStore?.getClient?.(),
        onStatus: text => { const el = document.getElementById('readingSaveStatus'); if (el) el.textContent = text; },
        onChange: book => notifyBookmarksChanged(book),
        syncCloudBookmarks: (bookId, map) => window.LuminaStore?.syncBookBookmarks?.(bookId, map),
        fetchCloudBookmarks: bookId => window.LuminaStore?.fetchBookBookmarks?.(bookId)
    });
    const textFor = (chapter, language) => chapter['text_' + language] || chapter.text || '';
    function followAudio() {
        if (readerActive && isPlaying && !isUserManuallyNavigating && readerBook?.id === currentBook?.id && String(readerChapterId) === String(currentPlayingChapterId)) {
            readerAnchor = { book: readerBook.id, chapter: readerChapterId, page: readerCurrentPage, index: currentSentenceIndex, scrollLocked: readerMode === 'scroll' };
        }
    }
    function readIndex() {
        if (isPlaying && !isUserManuallyNavigating && String(currentPlayingChapterId) === String(readerChapterId)) return currentSentenceIndex;
        if (typeof currentSentenceIndex === 'number' && typeof readerSentenceToPageMap !== 'undefined' && readerSentenceToPageMap[currentSentenceIndex] !== undefined) {
            const sentencePage = readerSentenceToPageMap[currentSentenceIndex] + 1;
            const isDual = typeof readerMode !== 'undefined' && readerMode === 'dual' && window.innerWidth >= 900;
            const leftPage = readerCurrentPage % 2 === 0 ? readerCurrentPage - 1 : readerCurrentPage;
            if (isDual ? (sentencePage === leftPage || sentencePage === leftPage + 1) : (sentencePage === readerCurrentPage)) {
                return currentSentenceIndex;
            }
        }
        if (readerMode === 'scroll' && DOM?.readerScrollContainer) {
            if (readerAnchor?.book === readerBook?.id && String(readerAnchor.chapter) === String(readerChapterId)
                && (readerAnchor.scrollLocked || Math.abs(DOM.readerScrollContainer.scrollTop - readerAnchor.scrollTop) < 2)) return readerAnchor.index;
            const top = DOM.readerScrollContainer.getBoundingClientRect().top;
            const spans = DOM.readerScrollContainer.querySelectorAll('.reader-sentence');
            const threshold = top + 12;
            // O(log N) binary search over monotonically ordered sentence spans (avoids O(N) layout queries)
            let lo = 0, hi = spans.length - 1, firstVisible = -1;
            while (lo <= hi) {
                const mid = (lo + hi) >> 1;
                if (spans[mid].getBoundingClientRect().bottom > threshold) {
                    firstVisible = mid;
                    hi = mid - 1;
                } else {
                    lo = mid + 1;
                }
            }
            if (firstVisible >= 0) return Number(spans[firstVisible].id.replace('rsentence_', '')) || 0;
        }
        if (readerAnchor?.book === readerBook?.id && readerAnchor.chapter === readerChapterId && readerAnchor.page === readerCurrentPage) return readerAnchor.index;
        return readerPages[readerCurrentPage - 1]?.[0]?.globalIndex || 0;
    }
    function current(mode) {
        const reading = mode === 'read' || (!mode && readerActive && (!isPlaying || isPaused || isUserManuallyNavigating));
        const book = reading ? readerBook : currentBook;
        const chapterId = reading ? readerChapterId : currentPlayingChapterId;
        const language = reading ? readerLang : currentLang;
        const chapter = book?.chapters.find(c => String(c.id) === String(chapterId));
        if (!chapter || (!reading && !isPlaying)) return null;
        return { book, value: EngbotReading.position(chapter, language, prepareChapterSentences(textFor(chapter, language)), reading ? readIndex() : currentSentenceIndex, reading ? 'read' : 'listen') };
    }
    function capture(mode, immediate = false) {
        if (restorePending || !getCurrentUserId()) return;
        if (mode === 'read' && isPlaying && !isPaused && !isUserManuallyNavigating) return;
        const saved = current(mode); if (!saved) return;
        try { store.save(saved.book, 'position:' + saved.value.language, saved.value, immediate); }
        catch (_) { showToast('Could not save your place on this device.', 'error'); }
    }
    function dialog(title) {
        closeDialog?.(null);
        const el = document.createElement('dialog'); el.className = 'reading-dialog';
        const heading = document.createElement('h2'); heading.textContent = title; el.append(heading);
        document.body.append(el); activeDialog = el;
        return el;
    }
    function button(parent, label, action, primary = false) {
        const el = document.createElement('button'); el.type = 'button'; el.textContent = label;
        el.className = primary ? 'reading-primary' : ''; el.onclick = action; parent.append(el); return el;
    }
    async function choose(book, mode, preferredChapter, language) {
        const owner = getCurrentUserId();
        if (mode === 'listen' || preferredChapter != null) {
            let saved = null;
            try {
                const key = 'engbot_reading_v1:' + owner + ':' + book.id;
                const cached = JSON.parse(localStorage.getItem(key) || '{}');
                saved = cached['position:' + language]?.value;
            } catch (_) {}
            if (!saved) {
                try {
                    const rawProg = localStorage.getItem('lumina_book_progress_' + (book.id || book.slug));
                    if (rawProg) {
                        const parsed = JSON.parse(rawProg);
                        if (parsed && (!parsed.userId || parsed.userId === owner) && parsed.chapterId && book.chapters?.some(c => String(c.id) === String(parsed.chapterId))) {
                            saved = { chapterId: parsed.chapterId, sentence: parsed.sentenceIndex || 0, language };
                        }
                    }
                } catch (_) {}
                if (!saved && book.lastPlayedChapterId && book.chapters?.some(c => String(c.id) === String(book.lastPlayedChapterId))) {
                    saved = { chapterId: book.lastPlayedChapterId, sentence: book.lastPlayedSentenceIndex || 0, language };
                }
            }
            if (!saved) {
                try {
                    const entries = await store.load(book);
                    if (entries && entries['position:' + language]?.value) {
                        saved = entries['position:' + language].value;
                    }
                } catch (_) {}
            } else {
                void store.load(book).catch(() => {});
            }
            if (preferredChapter != null) {
                if (saved && String(saved.chapterId) === String(preferredChapter)) {
                    return saved;
                }
                const defaultSentence = (saved && String(saved.chapterId) === String(preferredChapter))
                    ? (saved.sentence || 0)
                    : ((book.lastPlayedChapterId && String(book.lastPlayedChapterId) === String(preferredChapter)) ? (book.lastPlayedSentenceIndex || 0) : 0);
                return { chapterId: preferredChapter, language, sentence: defaultSentence };
            }
            if (saved && book.chapters?.some(c => String(c.id) === String(saved.chapterId))) {
                return saved;
            }
            if (book.chapters && book.chapters.length > 0) {
                return { chapterId: book.chapters[0].id, language, sentence: 0 };
            }
            return null;
        }
        const el = dialog(mode === 'read' ? 'Open your book' : 'Listen to your book');
        const subtitle = document.createElement('p'); subtitle.textContent = book.title; el.append(subtitle);
        const status = document.createElement('p'); status.textContent = 'Loading your saved places…'; el.append(status);
        el.showModal();
        return new Promise(resolve => {
            let finished = false;
            const finish = value => { if (finished) return; finished = true; el.close(); el.remove(); if (activeDialog === el) { activeDialog = null; closeDialog = null; } resolve(getCurrentUserId() === owner ? value : null); };
            closeDialog = finish; el.addEventListener('cancel', e => { e.preventDefault(); finish(null); });
            button(el, 'Cancel', () => finish(null));
            void store.load(book).then(entries => {
                if (finished || getCurrentUserId() !== owner) { finish(null); return; }
                status.remove();
                const controls = document.createElement('div'); el.insertBefore(controls, el.lastChild);
                let saved = entries['position:' + language]?.value;
                if (!saved) {
                    try {
                        const rawProg = localStorage.getItem('lumina_book_progress_' + (book.id || book.slug));
                        if (rawProg) {
                            const parsed = JSON.parse(rawProg);
                            if (parsed && (!parsed.userId || parsed.userId === owner) && parsed.chapterId && book.chapters.some(c => String(c.id) === String(parsed.chapterId))) {
                                saved = { chapterId: parsed.chapterId, sentence: parsed.sentenceIndex || 0, language };
                            }
                        }
                    } catch (_) {}
                    if (!saved && book.lastPlayedChapterId && book.chapters.some(c => String(c.id) === String(book.lastPlayedChapterId))) {
                        saved = { chapterId: book.lastPlayedChapterId, sentence: book.lastPlayedSentenceIndex || 0, language };
                    }
                }
                if (saved && book.chapters.some(c => String(c.id) === String(saved.chapterId))) {
                    const chapter = book.chapters.find(c => String(c.id) === String(saved.chapterId));
                    button(controls, `Continue · ${chapter.title} · sentence ${saved.sentence + 1}`, () => finish(saved), true);
                }
                const label = document.createElement('label'); label.textContent = 'Start at a chapter'; controls.append(label);
                const select = document.createElement('select'); select.setAttribute('aria-label', 'Starting chapter');
                for (const c of book.chapters) { const option = document.createElement('option'); option.value = String(c.id); option.textContent = c.title; select.append(option); }
                if (preferredChapter != null) select.value = String(preferredChapter);
                controls.append(select);
                button(controls, 'Start selected chapter', () => finish({ chapterId: select.value, language, sentence: 0 }));
                button(controls, 'Start from the beginning', () => finish({ chapterId: book.chapters[0]?.id, language, sentence: 0 }));
                const marks = Object.entries(entries).filter(([slot, entry]) => slot.startsWith('bookmark:') && entry?.value && !entry.value.deleted && (!language || entry.value.language === language || !entry.value.language));
                if (marks.length) { const h = document.createElement('h3'); h.textContent = 'Bookmarks'; controls.append(h); }
                for (const [slot, entry] of marks) {
                    const row = document.createElement('div'); row.className = 'reading-bookmark'; controls.append(row);
                    button(row, entry.value.label || entry.value.anchor || 'Saved bookmark', () => finish(entry.value));
                    const remove = button(row, 'Remove', () => {
                        store.save(book, slot, { deleted: true }, true);
                        try {
                            const backupKey = bookmarkBackupKey(book);
                            const curBackup = JSON.parse(localStorage.getItem(backupKey) || '{}');
                            if (curBackup[slot]) {
                                curBackup[slot].value = { ...(curBackup[slot].value || {}), deleted: true };
                                curBackup[slot].observed_at = new Date().toISOString();
                                localStorage.setItem(backupKey, JSON.stringify(curBackup));
                            }
                        } catch (_) {}
                        row.remove();
                        notifyBookmarksChanged(book);
                    });
                    remove.setAttribute('aria-label', 'Remove bookmark ' + (entry.value.label || ''));
                }
            }).catch(() => { status.textContent = 'Could not load saved places. Close and try again.'; });
        });
    }
    function notifyBookmarksChanged(book) {
        try {
            if (typeof window.refreshBookmarksUI === 'function') {
                window.refreshBookmarksUI(book);
            }
        } catch (_) {}
    }
    async function syncBook(book, opts = {}) {
        if (!book || !book.id) return null;
        const owner = (typeof getCurrentUserId === 'function' ? getCurrentUserId() : null) || 'guest';
        if (book.user_id && owner !== 'guest' && book.user_id !== owner) return null;
        const syncKey = owner + ':' + String(book.id);
        const now = Date.now();
        if (!opts.force && (_lastBookSyncAt.get(syncKey) || 0) > now - 3000) {
            return store.entries(book);
        }
        _lastBookSyncAt.set(syncKey, now);
        try {
            const entries = await store.load(book);
            notifyBookmarksChanged(book);
            return entries;
        } catch (_) {
            return null;
        }
    }
    function getBookmarks(book, language) {
        if (!book) return [];
        try {
            const entries = store.entries(book);
            const backupKey = bookmarkBackupKey(book);
            let backupEntries = {};
            try { backupEntries = JSON.parse(localStorage.getItem(backupKey) || '{}'); } catch (_) {}
            const merged = { ...backupEntries, ...(entries || {}) };

            const chapterOrder = new Map();
            if (Array.isArray(book.chapters)) {
                book.chapters.forEach((c, idx) => {
                    if (c && c.id !== undefined) chapterOrder.set(String(c.id), idx);
                });
            }

            return Object.entries(merged)
                .filter(([slot, entry]) => slot.startsWith('bookmark:') && entry?.value && !entry.value.deleted && (!language || entry.value.language === language))
                .map(([slot, entry]) => ({
                    slot,
                    id: slot.replace(/^bookmark:/, ''),
                    ...entry.value
                }))
                .sort((a, b) => {
                    if (String(a.chapterId) !== String(b.chapterId)) {
                        const ia = chapterOrder.has(String(a.chapterId)) ? chapterOrder.get(String(a.chapterId)) : Number(a.chapterId);
                        const ib = chapterOrder.has(String(b.chapterId)) ? chapterOrder.get(String(b.chapterId)) : Number(b.chapterId);
                        if (Number.isFinite(ia) && Number.isFinite(ib) && ia !== ib) return ia - ib;
                        return String(a.chapterId).localeCompare(String(b.chapterId));
                    }
                    return (a.sentence || 0) - (b.sentence || 0);
                });
        } catch (_) {
            return [];
        }
    }
    function removeBookmark(book, slot) {
        if (!book || !slot) return false;
        try {
            store.save(book, slot, { deleted: true }, true);
            const backupKey = bookmarkBackupKey(book);
            try {
                const curBackup = JSON.parse(localStorage.getItem(backupKey) || '{}');
                if (curBackup[slot]) {
                    curBackup[slot].value = { ...(curBackup[slot].value || {}), deleted: true };
                    curBackup[slot].observed_at = new Date().toISOString();
                    localStorage.setItem(backupKey, JSON.stringify(curBackup));
                }
            } catch (_) {}
            notifyBookmarksChanged(book);
            return true;
        } catch (_) {
            return false;
        }
    }
    function bookmark(customSentenceIdx = null) {
        const saved = current();
        if (!saved) {
            if (typeof showToast === 'function') showToast('Open a book or start listening first.', 'info');
            return;
        }
        const theBook = saved.book;
        const targetSentence = (typeof customSentenceIdx === 'number') ? customSentenceIdx : saved.value.sentence;
        const chap = theBook.chapters.find(c => String(c.id) === String(saved.value.chapterId));
        const chapTitle = chap ? (window.EngbotCore ? window.EngbotCore.chapterTitle(chap, (typeof readerActive !== 'undefined' && readerActive) ? readerLang : currentLang) : chap.title) : ('Chapter ' + saved.value.chapterId);

        let realBookPage = null;
        let totalBookPages = null;
        let pageStr = '';
        if (chap && typeof getRealBookPageInfo === 'function') {
            let pInChap = 1;
            if (typeof readerCurrentPage !== 'undefined' && readerCurrentPage > 0) {
                pInChap = readerCurrentPage;
            } else if (typeof readerSentenceToPageMap !== 'undefined' && readerSentenceToPageMap && typeof readerSentenceToPageMap[targetSentence] === 'number') {
                pInChap = readerSentenceToPageMap[targetSentence] + 1;
            }
            const pInfo = getRealBookPageInfo(chap, pInChap, theBook);
            if (pInfo && pInfo.bookPage) {
                realBookPage = pInfo.bookPage;
                totalBookPages = pInfo.totalBookPages;
                pageStr = `Page ${realBookPage}`;
            }
        }

        const defaultLabel = pageStr
            ? `${chapTitle} · ${pageStr} (Sentence ${targetSentence + 1})`
            : `${chapTitle} · Sentence ${targetSentence + 1}`;

        const el = dialog('Bookmark this place');
        const label = document.createElement('label');
        label.textContent = 'Bookmark name';
        el.append(label);

        const input = document.createElement('input');
        input.maxLength = 120;
        input.setAttribute('aria-label', 'Bookmark name');
        input.value = defaultLabel;
        el.append(input);

        closeDialog = () => { el.close(); el.remove(); activeDialog = null; closeDialog = null; };

        button(el, 'Save bookmark', () => {
            try {
                const bmSlot = 'bookmark:' + crypto.randomUUID();
                const bmValue = {
                    ...saved.value,
                    sentence: targetSentence,
                    label: input.value.trim() || defaultLabel,
                    bookPage: realBookPage,
                    totalBookPages: totalBookPages
                };
                store.save(theBook, bmSlot, bmValue, true);
                try {
                    const backupKey = bookmarkBackupKey(theBook);
                    const curBackup = JSON.parse(localStorage.getItem(backupKey) || '{}');
                    curBackup[bmSlot] = { slot: bmSlot, value: bmValue, observed_at: new Date().toISOString() };
                    localStorage.setItem(backupKey, JSON.stringify(curBackup));
                } catch (_) {}
                closeDialog();
                if (typeof showToast === 'function') showToast('Bookmark saved & syncing across devices.', 'success');
                notifyBookmarksChanged(theBook);
            } catch (_) {
                if (typeof showToast === 'function') showToast('Bookmark could not be saved.', 'error');
            }
        }, true);
        button(el, 'Cancel', () => closeDialog());
        el.addEventListener('cancel', () => closeDialog());
        el.showModal();
        input.select();
    }
    let restoreScrollRafId = null;
    function applyRestoreAnchor(idx, chapId) {
        const anchor = document.getElementById('rsentence_' + idx);
        if (!anchor) return false;
        anchor.classList.add('reading-resume-anchor');
        anchor.setAttribute('title', 'Your saved place');
        if (readerMode === 'scroll') {
            const doScroll = () => {
                if (String(readerChapterId) !== String(chapId)) return;
                const el = document.getElementById('rsentence_' + idx);
                el?.scrollIntoView({ block: 'start', behavior: 'instant' });
                if (readerAnchor && DOM.readerScrollContainer) {
                    readerAnchor.scrollTop = DOM.readerScrollContainer.scrollTop;
                    readerAnchor.scrollLocked = true;
                }
            };
            if (typeof cancelAnimationFrame === 'function' && restoreScrollRafId !== null) {
                cancelAnimationFrame(restoreScrollRafId);
                restoreScrollRafId = null;
            }
            doScroll();
        }
        return true;
    }
    function restore(saved) {
        const chap = readerBook?.chapters.find(c => String(c.id) === String(readerChapterId)); if (!chap) return;
        restorePending = true;
        const idx = EngbotReading.resolve(saved, chap, readerLang, prepareChapterSentences(textFor(chap, readerLang)));
        readerCurrentPage = (readerSentenceToPageMap[idx] ?? 0) + 1;
        readerAnchor = { book: readerBook.id, chapter: readerChapterId, page: readerCurrentPage, index: idx };
        if (readerMode === 'scroll') {
            readerAnchor.scrollLocked = true;
        }
        renderCurrentPage();
        const applied = applyRestoreAnchor(idx, readerChapterId);
        if (!applied && readerMode === 'scroll' && typeof window !== 'undefined') {
            const targetChap = readerChapterId;
            window._pendingReaderScrollRestore = {
                chapterId: targetChap,
                sentenceIdx: idx,
                apply: () => {
                    if (String(readerChapterId) !== String(targetChap)) return;
                    if (typeof requestAnimationFrame === 'function') {
                        if (restoreScrollRafId !== null && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(restoreScrollRafId);
                        restoreScrollRafId = requestAnimationFrame(() => {
                            restoreScrollRafId = null;
                            applyRestoreAnchor(idx, targetChap);
                        });
                    } else {
                        applyRestoreAnchor(idx, targetChap);
                    }
                }
            };
        } else if (readerMode === 'scroll' && DOM.readerScrollContainer) {
            readerAnchor.scrollTop = DOM.readerScrollContainer.scrollTop;
            readerAnchor.scrollLocked = true;
        }
        restorePending = false;
        capture('read', true);
    }
    let scrollTimer;
    function releaseScrollAnchor() { if (readerAnchor) { readerAnchor.scrollLocked = false; readerAnchor.scrollTop = undefined; } }
    for (const event of ['wheel', 'touchmove', 'pointerdown']) document.getElementById('readerScrollContainer')?.addEventListener(event, releaseScrollAnchor, { passive: true });
    document.addEventListener('keydown', e => { if (readerActive && readerMode === 'scroll' && ['ArrowUp','ArrowDown','PageUp','PageDown','Home','End',' '].includes(e.key)) releaseScrollAnchor(); });
    document.getElementById('readerScrollContainer')?.addEventListener('scroll', () => {
        clearTimeout(scrollTimer); scrollTimer = setTimeout(() => { if (readerActive && readerMode === 'scroll' && !restorePending) capture('read'); }, 400);
    }, { passive: true });
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') { capture(undefined, true); store.flush(); } });
    window.addEventListener('pagehide', () => { capture(undefined, true); store.flush(); });
    window.addEventListener('online', () => {
        store.flush();
        const activeBook = (typeof readerBook !== 'undefined' && readerBook) || (typeof currentBook !== 'undefined' && currentBook);
        if (activeBook) void syncBook(activeBook, { force: true });
    });
    window.addEventListener('focus', () => {
        store.flush();
        const activeBook = (typeof readerBook !== 'undefined' && readerBook) || (typeof currentBook !== 'undefined' && currentBook);
        if (activeBook) void syncBook(activeBook);
    });
    function resetForAccountChange() {
        try { closeDialog?.(null); } catch (_) {}
        activeDialog = null;
        closeDialog = null;
        readerAnchor = null;
        restorePending = false;
        clearTimeout(scrollTimer);
        if (typeof cancelAnimationFrame === 'function' && restoreScrollRafId !== null) {
            cancelAnimationFrame(restoreScrollRafId);
            restoreScrollRafId = null;
        }
        _lastBookSyncAt.clear();
        try { store.reset?.(); } catch (_) {}
    }
    window.EngbotReadingUI = { choose, capture, bookmark, restore, readIndex, followAudio, releaseScrollAnchor, store, getBookmarks, removeBookmark, notifyBookmarksChanged, syncBook, resetForAccountChange };
})();
