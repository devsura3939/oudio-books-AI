/* Edition library. Private books stay in the user's normal store. Published
   snapshots contain one language only and are loaded on demand. */
(function (root) {
    'use strict';
    const limit = 200;
    const voices = {
        ru:'ru-RU-SvetlanaNeural', fr:'fr-FR-HenriNeural', es:'es-ES-AlvaroNeural',
        de:'de-DE-ConradNeural', it:'it-IT-DiegoNeural', uk:'uk-UA-OstapNeural',
        tr:'tr-TR-AhmetNeural', pt:'pt-BR-AntonioNeural', pl:'pl-PL-MarekNeural',
        zh:'zh-CN-YunxiNeural', ja:'ja-JP-KeitaNeural', ar:'ar-SA-HamedNeural',
    };
    function narratorFor(book, lang) {
        if (!book || lang === 'ka') return null;
        const code = book.lang;
        const voice = Object.hasOwn(voices,code) ? voices[code] : null;
        return voice ? {code,voice,locale:voice.split('-').slice(0,2).join('-')} : null;
    }
    function sampleText(input) {
        // Bound work even when a book contains hundreds of chapters.
        const parts = Array.isArray(input) ? input : [input];
        const count = Math.min(16, parts.length);
        const samples = [];
        for (let i = 0; i < count; i++) {
            const part = parts[Math.floor((i + .5) * parts.length / count)];
            const raw = String(part?.text ?? part ?? '');
            const n = raw.length <= 900 ? 1 : Math.max(1, Math.floor(16 / count));
            for (let j = 0; j < n; j++) {
                const start = Math.floor(j * raw.length / n);
                samples.push(raw.slice(start, Math.min(start + 900, Math.floor((j + 1) * raw.length / n))));
            }
        }
        return samples.join(' ');
    }
    function fileProblem(file) {
        if (!/\.(pdf|epub|txt|md)$/i.test(file.name)) return 'Unsupported format';
        if (!file.size) return 'Empty file';
        if (file.size > 100*1024*1024) return 'Over 100 MB';
        return '';
    }
    function language(value, sample = '') {
        const raw = String(value || '').trim().toLowerCase().split(/[-_]/)[0];
        const code = ({kat:'ka',geo:'ka',rus:'ru',eng:'en',deu:'de',fra:'fr',spa:'es',ukr:'uk'})[raw] || raw;
        if (/^[a-z]{2,3}$/.test(code) && code !== 'und') return code;
        const text = typeof sample === 'string' && sample.length <= 14000 ? sample : sampleText(sample);
        const count = re => (text.match(re) || []).length;
        const cyr = count(/[а-яёіїєґ]/ig), ka = count(/[ა-ჰᲐ-Ჿ]/g), latin = count(/[a-z]/ig);
        for (const [code, re] of [['ar', /[\u0621-\u064a]/g], ['zh', /[\u4e00-\u9fff]/g], ['el', /[\u0370-\u03ff]/g], ['he', /[\u05d0-\u05ea]/g]]) {
            if (count(re) > Math.max(ka, latin, cyr)) return code === 'zh' && /[\u3040-\u30ff]/.test(text) ? 'ja' : code;
        }
        if (count(/[\u3040-\u30ff]/g) > Math.max(ka, latin, cyr)) return 'ja';
        if (count(/[가-힣]/g) > Math.max(ka, latin, cyr)) return 'ko';
        if (cyr > Math.max(ka, latin)) return /[іїєґ]/i.test(text) ? 'uk' : 'ru';
        return ka > latin ? 'ka' : 'en';
    }
    function codeFor(book) {
        return language(book.lang || book.language || book.originalLang, book.chapters);
    }
    function snapshot(book, override) {
        if (!book || book.sharedEdition || !book.id || !book.chapters?.length) throw Error('Select a private book with chapters.');
        const language = override || codeFor(book);
        const chapters = book.chapters.map((c, i) => {
            const text = String(c.text || '').trim();
            if (!text) throw Error('Missing text in chapter ' + (i + 1) + ' of ' + book.title);
            return {title: String(c.title || ''), text};
        });
        return {source:String(book.id), title:book.title, author:book.author || '', language, chapters};
    }
    function readerCopy(data, user) {
        const ka = data.language === 'ka';
        return {
            id:'published_' + data.id, user_id:user, sharedEdition:true,
            title:data.title, author:data.author, lang:data.language, originalLang:data.language,
            translatedLangs:ka ? ['ka'] : [], lastPlayedChapterId:1, progressPct:0,
            chapters:data.chapters.map(({title,text},i) => ({
                id:i+1, title:title || (ka ? 'თავი ' : 'Chapter ') + (i+1), text,
                ...(ka ? {text_ka:text} : {}), word_count:text.split(/\s+/u).length,
            })),
        };
    }
    // One document in memory at a time. Publishing is fail-closed, importing
    // isolates individual failures and allows the remaining files to finish.
    async function publishBatch(items, send, progress) {
        if (!items.length || items.length > limit) throw Error('Select 1–200 editions.');
        const ids = [];
        for (const item of items) {
            progress(ids.length, item.book.title);
            const result = await send('stage', snapshot(item.book, item.language));
            ids.push(result.version);
        }
        return send('publish', {ids});
    }
    async function importBatch(files, read, report, stopped) {
        if (!files.length || files.length > limit) throw Error('Select 1–200 files.');
        const retry = [];
        let completed = 0;
        for (const file of files) {
            if (stopped()) {
                retry.push(...files.slice(completed));
                break;
            }
            try {
                const result = await read(file, completed);
                report(file, result, null);
            } catch (err) {
                retry.push(file);
                report(file, null, err);
            }
            completed++;
        }
        return retry;
    }
    if (typeof module !== 'undefined' && module.exports) {
        module.exports = {language, narratorFor, fileProblem, sampleText, snapshot, readerCopy, publishBatch, importBatch, voices};
        return;
    }

    const $ = id => document.getElementById(id);
    const node = (tag, text, cls) => {
        const el = document.createElement(tag);
        if (text != null) el.textContent = text;
        if (cls) el.className = cls;
        return el;
    };
    const action = (text, run, cls) => {
        const button = node('button', text, cls);
        button.type = 'button';
        button.onclick = async () => {
            button.disabled = true;
            try { await run(); }
            catch (err) { showToast(err.message || 'Could not finish the action.', 'error'); }
            finally { button.disabled = false; }
        };
        return button;
    };
    const adminBase = '/api/admin/editions';
    const shelfBase = '/api/library/editions';
    let session = null;
    function valid(s, admin = false) {
        if (!s || s !== session || s.uid !== getCurrentUserId() || (admin && !isCurrentUserAdmin())) {
            throw Error('Session changed. Sign in again.');
        }
    }
    async function api(s, path, body, binary = false) {
        const restricted = path.startsWith(adminBase);
        const base = String(root.LUMINA_RUNTIME_CONFIG?.API_URL || (location.hostname.endsWith('github.io') ? 'https://92.5.71.162.sslip.io' : location.origin)).replace(/\/+$/, '');
        for (const refresh of [false,true]) {
            valid(s, restricted);
            const token = await getSupabaseAccessToken(refresh);
            valid(s, restricted);
            if (!token) {
                if (!refresh) continue;
                throw Error('Sign in again to access your library.');
            }
            const headers = {Authorization:'Bearer ' + token};
            if (body) headers['Content-Type'] = binary ? 'application/octet-stream' : 'application/json';
            const res = await fetch(base + path, {
                method:body ? 'POST' : 'GET', headers, cache:'no-store',
                body:body ? (binary ? body : JSON.stringify(body)) : undefined,
                signal:AbortSignal.timeout(120000),
            });
            if (res.status === 401 && !refresh) continue;
            const data = await res.json().catch(()=>null);
            valid(s,restricted);
            if (!res.ok || !data) throw Error(typeof data?.detail === 'string' ? data.detail : 'Library request failed (HTTP ' + res.status + ').');
            return data;
        }
    }
    function reset(uid) {
        if (session && session.uid === uid && session.admin === isCurrentUserAdmin()) return;
        if (session) {
            if (currentBook?.sharedEdition) {
                cleanupActiveBookState(currentBook.id, null, '');
                resetHeroToEmptyState();
            }
            $('editionLanguage').value = '';
            $('sharedQuery').value = '';
            $('editionView').value = 'private';
            session.stop = true;
            clearQueue();
            cancelReview(false);
            $('editionResults').hidden = true;
            $('editionProgress').hidden = true;
            if ($('editionManager')?.classList.contains('active')) closeModal('editionManager');
            for (const id of ['editionRows','editionLog','sharedRows','editionStatus','sharedNotice','editionQuery','editionFiles']) {
                const el = $(id);
                if (!el) continue;
                if ('value' in el) el.value = '';
                else el.replaceChildren();
            }
            $('sharedLibrary').hidden = true;
        }
        session = uid ? {uid, admin:isCurrentUserAdmin(), shelf:[], published:[], selected:new Set(),
            overrides:new Map(), books:[], queue:[], busy:false, stop:false, archived:false, version:0} : null;
        if (session) void refresh(session);
    }
    async function refresh(s = session) {
        if (!s) return;
        const revision = ++s.version;
        try {
            const books = await api(s, shelfBase);
            if (s !== session || revision !== s.version) return;
            if (currentBook?.sharedEdition && currentBook.user_id === s.uid &&
                !books.some(b => 'published_' + b.id === currentBook.id && b.state === 'active')) {
                cleanupActiveBookState(currentBook.id, null, '');
                resetHeroToEmptyState();
            }
            s.shelf = books;
            $('sharedNotice').textContent = '';
            renderShared(s);
        } catch (err) {
            if (s !== session || revision !== s.version) return;
            $('sharedLibrary').hidden = false;
            $('sharedNotice').textContent = 'Published books unavailable. ' + err.message;
        }
    }
    function renderShared(s) {
        $('sharedLibrary').hidden = !s.shelf.length;
        const rows = $('sharedRows');
        const archived = s.shelf.filter(b => b.state === 'archived').length;
        $('sharedToggle').textContent = s.archived ? 'Back to shelf' : 'Archived (' + archived + ')';
        $('sharedHeading').textContent = s.archived ? 'Archived books' : 'Published books';
        const query = $('sharedQuery').value.trim().toLowerCase();
        const shown = s.shelf.filter(b => (b.state === 'archived') === s.archived &&
            (b.title + ' ' + b.author + ' ' + b.language).toLowerCase().includes(query));
        rows.replaceChildren();
        if (!shown.length) rows.append(node('p',query ? 'No matching editions.' : 'No books in this view.'));
        for (const item of shown) {
            const card = node('article',null,'edition-row');
            const copy = node('div',null,'edition-copy');
            copy.append(node('strong',item.title),node('small',describe(item)));
            const change = async state => {
                if (state === 'removed' && !confirm('Remove “' + item.title + '” from your account? Other readers keep their copies. Archive instead if you may want it back.')) return;
                await api(s, shelfBase + '/' + item.id, {state});
                if (state !== 'active' && currentBook?.id === 'published_' + item.id) {
                    cleanupActiveBookState(currentBook.id, null, '');
                    resetHeroToEmptyState();
                }
                s.shelf = s.shelf.filter(b => state !== 'removed' || b.id !== item.id);
                item.state = state;
                ++s.version;
                renderShared(s);
            };
            const open = async listen => {
                const result = await api(s, shelfBase + '/' + item.id);
                const book = readerCopy(result, s.uid);
                await selectBook(book.id, listen, book);
                valid(s);
                if (!listen && currentBook?.id === book.id) openCurrentBookInReader();
            };
            const tools = node('div',null,'edition-tools');
            if (!s.archived) tools.append(action('Read',()=>open(false),'ed-primary'), action('Listen',()=>open(true)));
            tools.append(action(s.archived?'Restore':'Archive',()=>change(s.archived?'active':'archived')),
                action('Remove',()=>change('removed'),'ed-danger'));
            card.append(copy,tools);
            rows.append(card);
        }
    }
    const describe = b => [b.language.toUpperCase(),b.author,b.count + (b.count === 1?' chapter':' chapters')].filter(Boolean).join(' · ');
    async function manage(s) {
        valid(s,true);
        const [published, books] = await Promise.all([api(s,adminBase),getAllBooks()]);
        valid(s,true);
        s.published = published;
        s.books = books.filter(b => !b.sharedEdition && b.chapters?.length && (!b.user_id || String(b.user_id) === s.uid));
        renderAdmin(s);
    }
    async function openManager() {
        const s = session;
        if (s?.busy) {
            if (isCurrentUserAdmin()) openModal('editionManager');
            return;
        }
        try {
            valid(s,true);
            openModal('editionManager');
            cancelReview(false);
            s.operation = 'load';
            s.selected.clear();
            $('editionStatus').textContent = 'Checking library access…';
            setBusy(s,true);
            await manage(s);
            $('editionStatus').textContent = s.books.length + ' private editions · ' + s.published.length + ' published';
        } catch (err) {
            if (s && s === session) $('editionStatus').textContent = err.message;
            else showToast(err.message, 'error');
        } finally {
            if (s && s === session && s.operation === 'load') {
                s.operation = null;
                setBusy(s,false);
            }
        }
    }
    function setBusy(s, value) {
        s.busy = value;
        $('editionControls').disabled = value;
        $('editionStop').hidden = !(value && s.operation === 'import');
        $('editionProgress').hidden = !value || s.operation === 'load';
        if (value) $('editionProgress').removeAttribute('value');
        else renderQueue(s);
    }
    function renderAdmin(s) {
        const list = $('editionRows');
        list.replaceChildren();
        const live = $('editionView').value === 'published';
        const query = $('editionQuery').value.toLowerCase().trim();
        const released = new Set(s.published.map(item=>item.source));
        const items = (live ? s.published : s.books).filter(book =>
            !query || (book.title + ' ' + (book.author || '') + ' ' + codeFor(book)).toLowerCase().includes(query));
        s.visible = items;
        const update = () => {
            const n = s.selected.size;
            $('editionSubmit').textContent = (live?'Unpublish':'Publish') + ' selected (' + n + ')';
            $('editionSubmit').disabled = !n || n > limit;
            $('editionAll').checked = !!items.length && items.every(b=>s.selected.has(b.id));
            $('editionAll').indeterminate = !$('editionAll').checked && items.some(b=>s.selected.has(b.id));
            $('editionCount').textContent = items.length + ' shown';
            $('editionClear').hidden = !n;
            $('editionAll').disabled = !items.length;
        };
        for (const book of items) {
            const row = node('div',null,'edition-row');
            const label = node('label',null,'edition-label');
            const box = node('input');
            box.type = 'checkbox';
            box.checked = s.selected.has(book.id);
            box.onchange = () => {
                if (box.checked && s.selected.size >= limit) {
                    box.checked = false;
                    $('editionStatus').textContent = 'Publish up to 200 editions at once.';
                    return;
                }
                if (box.checked) s.selected.add(book.id);
                else s.selected.delete(book.id);
                update();
            };
            const copy = node('span',null,'edition-copy');
            const sibling = book.isTranslatedEdition || book.extra?.is_translated_copy || book.is_translated_copy;
            const meta = live ? describe(book) : [
                sibling ? 'Translation' : 'Original', released.has(String(book.id)) ? 'Published' : 'Private',
                book.chapters.length + ' ch.', book.author,
            ].filter(Boolean).join(' · ');
            copy.append(node('strong', book.title),node('small',meta));
            label.append(box,copy);
            row.append(label);
            if (!live) {
                const tools = node('div',null,'edition-tools');
                const lang = node('input');
                lang.value = s.overrides.get(book.id) || codeFor(book);
                lang.className = 'ed-code';
                lang.setAttribute('aria-label','Publication language for ' + book.title);
                lang.setAttribute('title','Language code for this edition, e.g. en, ka, ru');
                lang.setAttribute('list','editionCodes');
                lang.maxLength = 3;
                lang.oninput = () => s.overrides.set(book.id,lang.value.trim().toLowerCase());
                const open = async mode => {
                    valid(s,true);
                    closeModal('editionManager');
                    navigate('library');
                    await selectBook(book.id, mode === 'listen');
                    valid(s,true);
                    if (currentBook?.id !== book.id) return;
                    if (mode === 'read') openCurrentBookInReader();
                    if (mode === 'translate') await startWholeBookTranslation(false);
                };
                tools.append(lang,action('Read',()=>open('read')),action('Listen',()=>open('listen')),action('Translate',()=>open('translate')));
                tools.append(action('Audio',()=>{
                    valid(s,true);
                    closeModal('editionManager');
                    return root.SonaraAudio.open(book);
                }));
                row.append(tools);
            }
            list.append(row);
        }
        if (!items.length) list.append(node('p',query ? 'No matching books.' : live ? 'No published editions.' : 'Import files to begin.'));
        update();
    }

    async function runOperation(name, work) {
        const s = session;
        if (!s || s.busy) return;
        valid(s,true);
        s.operation = name;
        s.stop = false;
        setBusy(s,true);
        try { await work(s); }
        catch (err) {
            if (s === session) $('editionStatus').textContent = err.message || 'Request failed. Refresh and try again.';
        } finally {
            if (s === session) {
                s.operation = null;
                setBusy(s,false);
            }
        }
    }
    function renderQueue(s) {
        $('editionQueue').hidden = !s.queue.length;
        const pending = $('editionPending');
        pending.replaceChildren();
        let bytes = 0, ready = 0;
        for (const file of s.queue) {
            const problem = fileProblem(file);
            const row = node('li',file.name + (problem ? ' · ' + problem : ''),problem?'ed-error':'');
            const remove = action('Remove', () => {
                valid(s,true);
                if (s.busy) return;
                s.queue = s.queue.filter(f=>f!==file);
                renderQueue(s);
            });
            remove.setAttribute('aria-label','Remove ' + file.name);
            row.append(remove);
            pending.append(row);
            if (!problem) { bytes += file.size; ready++; }
        }
        $('editionQueueTitle').textContent = ready + ' ready · ' + (bytes/1048576).toFixed(2) + ' MB' +
            (ready < s.queue.length ? ' · ' + (s.queue.length-ready) + ' excluded' : '');
        $('editionRetry').disabled = !ready;
        $('editionRetry').textContent = (s.retry?'Retry remaining':'Start import') + ' (' + ready + ')';
    }
    function clearQueue() {
        session.queue = [];
        session.retry = false;
        $('editionFiles').value = '';
        renderQueue(session);
    }
    function enqueue(files) {
        const s = session;
        if (!s?.admin || s.busy || s.review) return;
        valid(s,true);
        if (files.length + s.queue.length > limit) {
            $('editionStatus').textContent = 'Queue limited to 200 files. Add at most ' + (limit-s.queue.length) + ' more.';
            return;
        }
        s.queue.push(...files);
        s.retry = false;
        $('editionStatus').textContent = 'Review your files, then start the import. Identical books will be skipped.';
        $('editionPending').parentElement.open = s.queue.some(fileProblem);
        renderQueue(s);
    }
    function progressBar(done,total) {
        $('editionProgress').max = total;
        $('editionProgress').value = done;
    }
    function importFiles(files) {
        return runOperation('import', async s => {
            if (!files.length || files.length > limit) throw Error('Choose 1–200 files at once.');
            await api(s,adminBase);
            $('editionLog').replaceChildren();
            $('editionResults').hidden = false;
            $('editionResultTitle').textContent = 'Import results';
            $('editionResults').open = true;
            progressBar(0, files.length);
            const existing = new Set((await getAllBooks()).map(b=>String(b.id)));
            valid(s,true);
            const code = $('editionLanguage').value.trim().toLowerCase();
            if (code && !/^[a-z]{2,3}$/.test(code)) throw Error('Use a language code such as en, ka or ru, or leave blank for auto.');
            let added = 0, skipped = 0, review = 0, pending = 0;
            const read = async (file,index) => {
                valid(s,true);
                if (index && index % 10 === 0) await root.EngbotUI.nextPaint();
                valid(s,true);
                const progress = text => {
                    if (s === session) $('editionStatus').textContent = (index+1) + '/' + files.length + ' · ' + file.name + ' · ' + text;
                };
                if (!/\.(pdf|epub|txt|md)$/i.test(file.name)) throw Error('Unsupported format');
                if (!file.size || file.size > 100*1024*1024) throw Error('Choose a nonempty file up to 100 MB.');
                progress('Checking for duplicates…');
                const digest = await crypto.subtle.digest('SHA-256',await file.arrayBuffer());
                const id = 'import_' + Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('');
                valid(s,true);
                if (existing.has(id)) return {duplicate:true};
                const epub = /\.epub$/i.test(file.name) ? await api(s,adminBase+'/epub',file,true) : null;
                const check = () => valid(s,true);
                check();
                const result = await handleFileUpload(file, {id,code,epub,check,progress,uid:s.uid});
                check();
                if (!result) throw Error('Could not save the book. Check your file and retry.');
                existing.add(id);
                return result;
            };
            s.queue = await importBatch(files,read,(file,result,error)=>{
                if (s !== session) return;
                progressBar($('editionLog').childElementCount + 1,files.length);
                let text;
                if (error) text = 'Failed · ' + error.message;
                else if (result.duplicate) { skipped++; text = 'Already imported'; }
                else {
                    added++;
                    text = 'Added · ' + result.title + ' · ' + result.language.toUpperCase() + ' · ' + result.count + ' ch.';
                    if (result.pending) { pending++; text += ' · Cloud sync pending'; }
                    if (result.review?.length) {
                        review++;
                        text += ' · Review PDF pages ' + result.review.join(', ');
                    }
                }
                $('editionLog').prepend(node('li', file.name + ' — ' + text,error?'ed-error':''));
                $('editionResultTitle').textContent = 'Import results · ' + $('editionLog').childElementCount + ' of ' + files.length;
            },()=>s.stop || session !== s);
            valid(s,true);
            s.retry = true;
            $('editionResults').open = !!(s.queue.length || review);
            $('editionFiles').value = '';
            $('editionView').value = 'private';
            $('editionQuery').value = '';
            s.selected.clear();
            $('editionStatus').textContent = added + ' added · ' + skipped + ' duplicates · ' + review + ' to review · ' + s.queue.length + ' remaining' + (pending ? ' · ' + pending + ' pending sync' : '');
            await renderDigitalShelf();
            valid(s,true);
            await manage(s);
        });
    }
    function cancelReview(focus = true) {
        session.review = null;
        $('editionReview').hidden = true;
        $('editionReviewBooks').replaceChildren();
        if (focus) $('editionSubmit').focus();
    }
    function submit() {
        const s = session;
        if (!s || s.busy) return;
        try {
            valid(s,true);
            const live = $('editionView').value === 'published';
            const books = (live?s.published:s.books).filter(b=>s.selected.has(b.id));
            if (!books.length || books.length > limit || books.length !== s.selected.size) throw Error('Refresh and check your selection.');
            const items = books.map(book=>({book,language:s.overrides.get(book.id) ?? codeFor(book)}));
            if (!live && items.some(x=>!/^[a-z]{2,3}$/.test(x.language))) throw Error('Check the language codes for the selected books.');
            const hidden = books.filter(book => !s.visible.some(row=>row.id === book.id)).length;
            const message = live ? 'Unpublish ' + books.length + ' editions for all readers? Private books will stay in your library.'
                : 'Publish ' + books.length + ' editions to all current and future signed-in readers? Existing publications will be updated. Only publish books you have permission to share.';
            s.review = {live,books,items};
            $('editionReviewTitle').textContent = message + (hidden ? ' Includes ' + hidden + ' selected outside this filter.' : '');
            $('editionReviewBooks').replaceChildren(...items.map(x=>node('li',x.book.title + ' · ' + x.language.toUpperCase())));
            $('editionConfirm').textContent = (live ? 'Unpublish ' : 'Publish ') + books.length;
            $('editionReview').hidden = false;
            $('editionReview').querySelector('button').focus();
        } catch (err) { $('editionStatus').textContent = err.message; }
    }
    function confirmReview() {
        return runOperation('publish',async s => {
            if (!s.review) return;
            const {live,books,items} = s.review;
            cancelReview(false);
            const send = (path,data) => api(s,adminBase+'/'+path,data);
            const res = live ? await send('withdraw',{ids:books.map(b=>b.id)}) :
                await publishBatch(items,send,(n,title)=>{
                    progressBar(n,items.length);
                    $('editionStatus').textContent = 'Preparing ' + (n+1) + '/' + items.length + ' · ' + title;
                });
            valid(s,true);
            s.selected.clear();
            $('editionStatus').textContent = res.count + (live ? ' editions unpublished.' : ' editions published.');
            await Promise.all([manage(s),refresh(s)]);
        });
    }
    function install() {
        $('editionFiles').onchange = event => {
            if (event.target.files.length) enqueue([...event.target.files]);
            event.target.value = '';
        };
        const drop = $('editionDrop');
        drop.ondragover = event => {
            event.preventDefault();
            if (!session?.busy) drop.classList.add('dragging');
        };
        drop.ondragleave = () => drop.classList.remove('dragging');
        drop.ondrop = event => {
            event.preventDefault();
            drop.classList.remove('dragging');
            if (event.dataTransfer.files.length) enqueue([...event.dataTransfer.files]);
        };
        $('editionStop').onclick = () => {
            session.stop = true;
            clearQueue();
            cancelReview(false);
            $('editionResults').hidden = true;
            $('editionProgress').hidden = true;
            $('editionStatus').textContent = 'Stopping after this file…';
        };
        $('editionRetry').onclick = () => importFiles(session.queue.filter(f=>!fileProblem(f)));
        $('editionSubmit').onclick = submit;
        $('editionQuery').oninput = () => renderAdmin(session);
        $('editionView').onchange = () => {session.selected.clear(); renderAdmin(session);};
        $('editionAll').onchange = event => {
            const s = session;
            for (const item of s.visible) {
                if (!event.target.checked) s.selected.delete(item.id);
                else if (s.selected.size < limit) s.selected.add(item.id);
            }
            if (event.target.checked && s.visible.some(item=>!s.selected.has(item.id))) $('editionStatus').textContent = 'Up to 200 selected. Filter by title to narrow this list.';
            renderAdmin(s);
        };
        $('editionClear').onclick = () => {session.selected.clear(); renderAdmin(session);};
        $('sharedQuery').oninput = () => renderShared(session);
        $('sharedToggle').onclick = () => {session.archived = !session.archived; renderShared(session);};
        $('sharedRefresh').onclick = () => refresh();
        document.addEventListener('visibilitychange',()=>{ if (session && !document.hidden) void refresh(); });
        setInterval(()=>{ if (session && !document.hidden && !session.busy && !$('view-library').classList.contains('hidden')) void refresh(); },90000);
    }
    root.EditionLibrary = {openManager, clearQueue, cancelReview, confirmReview, reset, refresh, install, language, voices, narratorFor, codeFor};
})(typeof window === 'undefined' ? globalThis : window);
