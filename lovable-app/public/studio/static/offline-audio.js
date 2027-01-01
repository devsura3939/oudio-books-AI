/* Sonara audio downloads. The standalone player needs no CDN, auth SDK or API. */
(function (root) {
    'use strict';
    const ownerKey = 'sonara.audio.owner';
    const mime = 'audio/mpeg';
    const mb = n => (n / 1048576).toFixed(1) + ' MB';
    const ready = t => t?.count > 0 && t.done === t.count;
    const complete = book => book.tracks.length > 0 && book.tracks.every(ready);
    const safeName = name => String(name).replace(/[\\/:*?"<>|\x00-\x1f]/g, '_').slice(0,100);
    const maxFile = 512 * 1024 * 1024;

    function split(text, limit = 1500) {
        const parts = [];
        let rest = String(text || '').replace(/\s+/gu,' ').trim();
        while (rest.length > limit) {
            const block = rest.slice(0,limit);
            let end = Math.max(...['. ','! ','? ','… ','。','！','？'].map(s=>block.lastIndexOf(s))) + 1;
            if (end < limit / 2) end = block.lastIndexOf(' ');
            if (end < limit / 2) end = limit;
            if (/[\uD800-\uDBFF]/.test(block[end-1])) end--;
            parts.push(rest.slice(0,end));
            rest = rest.slice(end).trimStart();
        }
        if (rest) parts.push(rest);
        return parts;
    }
    function chapterText(ch, lang, primary) {
        return lang === primary ? ch.text || ch['text_'+lang] || '' : ch['text_'+lang] || '';
    }
    function savedOwner(local, session) {
        try {
            if (local.getItem('lumina_explicitly_logged_out') === 'true') return null;
            const user = JSON.parse(session.getItem('lumina_auth_user') || local.getItem('lumina_auth_user') || 'null');
            if (user?.id && user.id === local.getItem(ownerKey) &&
                user.email?.trim().toLowerCase() === 'ananiadevsurashvili@gmail.com') return user.id;
        } catch (_) {}
        return null;
    }
    async function digest(text) {
        const bytes = await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text));
        return Array.from(new Uint8Array(bytes),n=>n.toString(16).padStart(2,'0')).join('');
    }
    async function plan(book, owner, primary, lang, preset, label) {
        const pieces = book.chapters.map(c=>split(chapterText(c,lang,primary)));
        const hashes = await Promise.all(pieces.map(p=>digest(JSON.stringify(p))));
        const id = await digest(JSON.stringify([1,book.id,lang,preset,hashes]));
        const tracks = book.chapters.map((c,i)=>({
            name:c['title_'+lang] || c.title || 'Chapter '+(i+1),count:pieces[i].length, done:0, bytes:0
        }));
        return {pieces,meta:{id,owner,sourceId:book.id,title:book.title,lang,preset,label,tracks}};
    }

    async function prepare(meta, pieces, index, request, commit, progress, signal) {
        for (let i=0; i<meta.tracks.length; i++) {
            if (index !== null && index !== i) continue;
            const track = meta.tracks[i];
            if (!track.count) throw Error('Chapter '+(i+1)+' has no text in this language.');
            for (let j=track.done; j<track.count; j++) {
                signal.throwIfAborted();
                progress(i,j,track);
                const blob = await request(pieces[i][j],signal);
                signal.throwIfAborted();
                if (blob?.type !== mime || !blob.size || blob.size % 192 ||
                    new Uint8Array(await blob.slice(0,1).arrayBuffer())[0] !== 255) {
                    throw Error('Invalid MP3 response. Please retry.');
                }
                signal.throwIfAborted();
                const next = {...track,done:j+1,bytes:track.bytes+blob.size};
                const tracks = meta.tracks.slice();
                tracks[i] = next;
                await commit({...meta,tracks},i,j,blob);
                Object.assign(track,next);
            }
        }
    }
    if (typeof module !== 'undefined' && module.exports) {
        module.exports = {split,plan,complete,ready,savedOwner,prepare,chapterText,safeName};
        return;
    }

    const standalone = document.body.classList.contains('sonara-offline');
    let database;
    function db() {
        if (!database) database = new Promise((resolve,reject)=>{
            const r = indexedDB.open('sonara-audiobooks',1);
            r.onupgradeneeded = () => {
                r.result.createObjectStore('books');
                r.result.createObjectStore('segments');
            };
            r.onerror = () => reject(r.error);
            r.onsuccess = () => resolve(r.result);
        }).catch(e=>{database=null; throw e;});
        return database;
    }
    async function transaction(write,run) {
        const database = await db();
        return new Promise((resolve,reject)=>{
            const tx = database.transaction(['books','segments'],write?'readwrite':'readonly');
            tx.onabort = ()=>reject(tx.error || Error('Storage interrupted.'));
            let result;
            try { result = run(tx.objectStore('books'),tx.objectStore('segments')); }
            catch (e) { tx.abort(); reject(e); return; }
            tx.oncomplete = ()=>resolve(result?.result);
        });
    }
    const range = keys => IDBKeyRange.bound(keys,[...keys,[]]);
    const shelf = uid=>transaction(false,books=>books.getAll(range([uid])));
    const key = b=>[b.owner,b.id];
    const commit = (book,i,j,blob)=>transaction(true,(books,parts)=>{
        parts.put(blob,[...key(book),i,j]);
        books.put(book,key(book));
    });
    async function assemble(book, index) {
        const tracks = index === null ? book.tracks : [book.tracks[index]];
        if (!tracks.length || !tracks.every(ready)) throw Error('Finish downloading first.');
        const bytes = tracks.reduce((n,t)=>n+t.bytes,0);
        if (index === null && bytes > maxFile) throw Error('This book exceeds 512 MB. Export individual chapters instead.');
        const blobs = [];
        for (const [i,t] of tracks.entries()) {
            const parts = await transaction(false,(_,s)=>s.getAll(range([...key(book),index ?? i])));
            if (parts.length !== t.count || parts.reduce((n,p)=>n+p.size,0) !== t.bytes)
                throw Error('Audio is missing. Remove this download and save it again.');
            for (const blob of parts) blobs.push(blob);
        }
        return new Blob(blobs,{type:mime});
    }

    let user, view, player, rows, status, progress, bookSelect, savedSelect, langSelect, voiceSelect;
    let sources=[], saved=[], book, pieces, controller, audioUrl, exportUrl, playing=-1, epoch=0, playId=0;
    const $ = id=>view.querySelector('#sa-'+id);
    function active() {
        if (!user || localStorage.getItem('lumina_explicitly_logged_out') === 'true') return false;
        return standalone ? savedOwner(localStorage,sessionStorage) === user :
            root.isCurrentUserAdmin?.() && String(verifiedAuthUserId) === user;
    }
    function check(revision=epoch) {
        if (!active() || revision !== epoch) throw Error('Account or book changed. Reopen downloads.');
    }
    function note(message) { if (status) status.textContent = message; }
    function error(e) {
        note(e.name === 'QuotaExceededError' ? 'Storage full. Remove a download, then resume.' :
            e.name === 'AbortError' ? 'Paused. Saved parts are kept.' : e.message || 'Could not finish. Please retry.');
    }
    const run = fn=>()=>Promise.resolve().then(fn).catch(error);
    function button(text,fn) {
        const el = document.createElement('button');
        el.type='button'; el.textContent=text; el.onclick=run(fn); return el;
    }
    function forgetUrl() {
        if (exportUrl) URL.revokeObjectURL(exportUrl);
        exportUrl=null;
        if (view) { $('save').hidden=true; $('save').removeAttribute('href'); }
    }
    const positionKey = b=>'sonara.position.'+b.owner+'.'+b.id;
    function remember() {
        if (playing < 0 || !book || !player.src || !active()) return;
        try { localStorage.setItem(positionKey(book),JSON.stringify({i:playing,seconds:player.currentTime})); } catch (_) {}
    }
    function position() {
        try {
            const p=JSON.parse(localStorage.getItem(positionKey(book)));
            if (ready(book.tracks[p.i])) return p;
        } catch (_) {}
        return {i:book.tracks.findIndex(ready),seconds:0};
    }
    function release() {
        playId++;
        if (player) {
            remember(); playing=-1;
            player.pause(); player.removeAttribute('src'); player.load();
            $('now').textContent=''; $('deck').hidden=true;
        }
        if (audioUrl) URL.revokeObjectURL(audioUrl);
        audioUrl=null;
    }
    function reset() {
        epoch++;
        release(); forgetUrl();
        book=null; pieces=null;
        rows?.replaceChildren();
        if (view) { $('detail').hidden=true; note(''); }
    }
    function lock() {
        controller?.abort(); controller=null;
        user=null; reset();
        sources=[]; saved=[];
        if (view) {view.onclose=null; view.close(); view.remove(); view=null; player=null;}
        if (standalone) document.getElementById('offlineNote').textContent='Sign in as the administrator online to access saved audio.';
    }
    function logout() {
        lock();
        localStorage.removeItem(ownerKey);
    }
    function session(uid,admin) {
        if (user && (!admin || uid !== user)) lock();
        if (uid && !admin && localStorage.getItem(ownerKey)) localStorage.removeItem(ownerKey);
    }
    root.addEventListener('storage',e=>{
        if (!user) return;
        if (!e.key || (e.key===ownerKey && e.newValue!==user) ||
            (e.key==='lumina_explicitly_logged_out' && e.newValue==='true') ||
            (e.key==='lumina_auth_user' && savedOwner(localStorage,localStorage)!==user)) lock();
    });

    async function play(i,seconds=0) {
        check();
        release();
        const rev=epoch, token=playId;
        if (!standalone && typeof isPlaying!=='undefined' && isPlaying && !isPaused) stopSpeech();
        const blob=await assemble(book,i);
        check(rev);
        if (token!==playId) return;
        playing=i;
        audioUrl=URL.createObjectURL(blob);
        player.src=audioUrl;
        $('deck').hidden=false;
        $('deck').scrollIntoView({block:'nearest'});
        $('now').textContent=(i+1)+' · '+book.tracks[i].name;
        if (seconds>0) player.currentTime=seconds;
        try { await player.play(); }
        catch (_) { if (token===playId) note('Press Play in the audio controls to start.'); }
    }
    async function exportMp3(i) {
        check();
        const rev=epoch;
        forgetUrl();
        note('Preparing MP3…');
        const blob=await assemble(book,i);
        check(rev);
        forgetUrl();
        const link=$('save');
        link.href=exportUrl=URL.createObjectURL(blob);
        link.download=safeName(book.title)+'-'+book.lang+(i===null?'':'-'+String(i+1).padStart(3,'0'))+'.mp3';
        link.textContent='Save MP3 · '+mb(blob.size);
        link.hidden=false;
        note('Your file is ready. Save it to Files or Downloads.');
        link.focus();
    }

    async function request(text,signal) {
        const url=getTTSApiEndpoint().replace(/\/api\/tts$/,'/api/admin/editions/audio');
        for (let attempt=0, refresh=false; ; ) {
            check(); signal.throwIfAborted();
            if (!navigator.onLine) throw Error('Offline. Reconnect and resume.');
            const token=await getSupabaseAccessToken(refresh);
            check(); signal.throwIfAborted();
            if (!token && !refresh) {refresh=true; continue;}
            if (!token) throw Error('Sign in again to continue.');
            const timeout=new AbortController();
            const abort=()=>timeout.abort();
            signal.addEventListener('abort',abort,{once:true});
            const timer=setTimeout(abort,110000);
            let problem;
            try {
                const res=await fetch(url,{method:'POST',cache:'no-store',signal:timeout.signal,
                    headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
                    body:JSON.stringify({owner:user,text,lang:book.lang,preset:book.preset})});
                if (res.ok) {
                    const blob=await res.blob();
                    check(); signal.throwIfAborted();
                    return blob;
                }
                if (res.status===401 && !refresh) {refresh=true;continue;}
                const detail=await res.json().catch(()=>({}));
                problem=Error(typeof detail.detail==='string'?detail.detail:'Audio service returned HTTP '+res.status);
                if (res.status!==429 && res.status<500) throw problem;
            } catch (e) {
                if (signal.aborted || (e.name!=='AbortError' && !(e instanceof TypeError))) throw e;
                problem=Error('Audio request interrupted. Check your connection.');
            } finally {clearTimeout(timer);signal.removeEventListener('abort',abort);}
            if (++attempt>2) throw problem;
            await new Promise(resolve=>setTimeout(resolve,1200*attempt));
        }
    }

    function exclusive(fn) {
        if (!navigator.locks) return fn();
        return navigator.locks.request('sonara-audio-'+user,{ifAvailable:true},lock=>{
            if (!lock) throw Error('A download is running in another tab.');
            return fn();
        });
    }
    function updateSummary() {
        const done=book.tracks.filter(ready).length;
        const size=book.tracks.reduce((n,t)=>n+t.bytes,0);
        $('summary').textContent=done+' of '+book.tracks.length+' chapters saved · '+mb(size);
        progress.max=book.tracks.reduce((n,t)=>n+t.count,0)||1;
        progress.value=book.tracks.reduce((n,t)=>n+t.done,0);
        $('resume').disabled=!done;
        $('remove').hidden=!size;
        $('whole').disabled=!complete(book) || size>maxFile;
        $('whole').textContent=size>maxFile?'Use chapter MP3s above 512 MB':'Export book MP3';
        $('download').hidden=!pieces || complete(book) || !!controller;
        $('download').disabled=book.tracks.some(t=>!t.count);
        $('download').textContent=progress.value?'Resume book':'Download whole book';
        $('pause').hidden=!controller;
        $('choices').disabled=savedSelect.disabled=!!controller;
        $('remove').disabled=!!controller;
    }
    function renderRow(i) {
        const t=book.tracks[i], row=rows.children[i];
        const description=document.createElement('div');
        const title=document.createElement('strong');
        title.textContent=(i+1)+'. '+t.name;
        const state=document.createElement('small');
        state.textContent=ready(t)?'Saved · '+mb(t.bytes):!t.count?'Text unavailable':t.done+' / '+t.count+' parts';
        description.append(title,state);
        row.replaceChildren(description);
        if (ready(t)) row.append(button('Play',()=>play(i)),button('MP3',()=>exportMp3(i)));
        else if (pieces && t.count) {
            const start=button(t.done?'Resume':'Download',()=>download(i));
            start.disabled=!!controller;
            row.append(start);
        }
    }
    function render() {
        $('detail').hidden=false;
        $('title').textContent=book.title;
        $('voice').textContent=book.lang.toUpperCase()+' · '+book.label;
        rows.replaceChildren();
        book.tracks.forEach((t,i)=>{rows.append(document.createElement('li'));renderRow(i);});
        updateSummary();
        if (pieces && book.tracks.some(t=>!t.count)) note('Some chapters lack text in this language. Download available chapters individually.');
    }
    async function download(index) {
        if (controller || !pieces) return;
        check();
        const rev=epoch;
        const job=controller=new AbortController();
        updateSummary();
        status.scrollIntoView({block:'nearest'});
        let location='';
        try {
            await exclusive(async()=>{
                check(rev);
                const latest=await transaction(false,books=>books.get(key(book)));
                check(rev);
                if (latest) book=latest;
                else if (book.tracks.some(t=>t.done)) throw Error('Removed in another tab. Reopen the book.');
                render();
                navigator.storage?.persist?.().catch(()=>{});
                await prepare(book,pieces,index,request,async(next,i,j,blob)=>{
                    check(rev);
                    await commit(next,i,j,blob);
                    check(rev);
                    localStorage.setItem(ownerKey,user);
                },(i,j,t)=>{
                    location='Chapter '+(i+1)+' · part '+(j+1)+' of '+t.count;
                    note(location+' · Preparing audio…');
                    updateSummary();
                    if (i) renderRow(i-1);
                    renderRow(i);
                },job.signal);
                check(rev);
                cacheStatus();
                note(complete(book)?'Book saved on this device. Play offline or export an MP3.':'Chapter saved on this device.');
            });
        } catch (e) {
            if (rev===epoch) { error(e); if (location) note(location+' · '+status.textContent); }
        } finally {
            if (controller===job) controller=null;
            if (rev===epoch && active()) {
                const message=status.textContent;
                render(); note(message);
                await refreshShelf(rev);
            }
        }
    }
    const languages = {ka:'Georgian',en:'English',ru:'Russian',fr:'French',es:'Spanish',de:'German',
        it:'Italian',uk:'Ukrainian',tr:'Turkish',pt:'Portuguese',pl:'Polish',zh:'Chinese',ja:'Japanese',ar:'Arabic'};
    async function refreshShelf(rev) {
        const list=await shelf(user);
        check(rev);
        saved=list;
        savedSelect.replaceChildren(new Option(list.length?'Choose a saved recording':'No downloads yet',''),
            ...list.map(b=>new Option(b.title+' · '+b.lang.toUpperCase()+' · '+b.label.split(' — ')[0]+
                ' ('+b.tracks.filter(ready).length+'/'+b.tracks.length+')',b.id)));
        savedSelect.value=list.some(b=>b.id===book?.id)?book.id:'';
    }
    const source=()=>sources[bookSelect.value];
    async function choose() {
        reset();
        savedSelect.value='';
        const b=source();
        if (!b) return;
        const rev=epoch;
        if (!voiceSelect.value) return note('No downloadable narrator for this language.');
        note('Checking saved chapters…');
        const result=await plan(b,user,getBookPrimaryLanguage(b),langSelect.value,voiceSelect.value,
            voiceSelect.selectedOptions[0].textContent);
        check(rev);
        const previous=await transaction(false,store=>store.get(key(result.meta)));
        check(rev);
        book=previous || result.meta;
        pieces=result.pieces;
        if (previous) savedSelect.value=book.id;
        note(''); render();
    }
    function setVoice() {
        const lang=langSelect.value;
        const native=root.EditionLibrary?.voices[lang];
        const voices=native?[{id:'native',label:native}]:ENGBOT_VOICES.filter(v=>v.lang===lang);
        voiceSelect.replaceChildren(...voices.map(v=>new Option(v.label,v.id)));
        const settings=source() && loadBookSettings(source());
        const preferred=lang==='ka'?settings?.voicePresetKa:settings?.voicePresetEn;
        if (voices.some(v=>v.id===preferred)) voiceSelect.value=preferred;
        return choose();
    }
    function setLanguage() {
        const b=source();
        if (!b) {
            langSelect.replaceChildren(); voiceSelect.replaceChildren();
            return choose();
        }
        const primary=getBookPrimaryLanguage(b);
        const options=[primary,...['en','ka'].filter(lang=>lang!==primary &&
            b.chapters.some(c=>c['text_'+lang]?.trim()))];
        langSelect.replaceChildren(...options.map(lang=>new Option(languages[lang] || lang,lang)));
        const preferred=loadBookSettings(b)?.lang;
        if (options.includes(preferred)) langSelect.value=preferred;
        return setVoice();
    }
    async function chooseSaved() {
        reset();
        const selected=saved.find(b=>b.id===savedSelect.value);
        bookSelect.value='';
        langSelect.replaceChildren(); voiceSelect.replaceChildren();
        if (!selected) return;
        book=selected;
        render();
        if (standalone || complete(book)) return;
        const b=sources.find(b=>b.id===selected.sourceId);
        if (b) {
            const rev=epoch;
            const result=await plan(b,user,getBookPrimaryLanguage(b),selected.lang,selected.preset,selected.label);
            check(rev);
            if (result.meta.id===selected.id) {pieces=result.pieces;render();return;}
        }
        note('The original edition has changed or is unavailable. Saved chapters are still playable.');
    }
    async function remove() {
        check();
        if (controller || !confirm('Remove this recording from this browser? Your book and exported files stay unchanged.')) return;
        const target=book, rev=epoch;
        await exclusive(async()=>{
            check(rev);
            await transaction(true,(books,parts)=>{
                books.delete(key(target));
                parts.delete(range(key(target)));
            });
        });
        check(rev);
        reset();
        localStorage.removeItem(positionKey(target));
        bookSelect.value=''; langSelect.replaceChildren(); voiceSelect.replaceChildren();
        await refreshShelf(epoch);
        if (!saved.length) localStorage.removeItem(ownerKey);
        note('Recording removed from this device.');
    }

    function mount() {
        if (view) return;
        view=document.createElement('dialog');
        view.className='sa-panel';
        view.setAttribute('aria-labelledby','sa-heading');
        view.innerHTML=`
            <header><div><small>SONARA &nbsp; / &nbsp; ON THIS DEVICE</small>
                <h2 id="sa-heading">Download audio</h2></div>
                <button id="sa-close" aria-label="Close audio downloads">Close</button></header>
            <div class="sa-content">
              <fieldset id="sa-choices">
                <label>Book<select id="sa-book"></select></label>
                <label>Language<select id="sa-lang"></select></label>
                <label>Narrator<select id="sa-preset"></select></label>
                <p>Keep this tab open while downloading. If interrupted, resume on this device. Export an MP3 to keep a separate copy.</p>
              </fieldset>
              <label>Saved audio<select id="sa-saved"></select></label>
              <div id="sa-access"><a href="static/offline.html" target="_blank" rel="noopener">Open offline player ↗</a>
                <small id="sa-cache"></small></div>
              <div id="sa-status" role="status" aria-live="polite"></div>
              <a hidden id="sa-save"></a>
              <section id="sa-detail" hidden>
                <strong id="sa-title"></strong><small id="sa-voice"></small>
                <progress id="sa-progress" aria-label="Audio saved"></progress>
                <small id="sa-summary"></small>
                <div class="sa-actions">
                  <button id="sa-download">Download whole book</button>
                  <button id="sa-pause" hidden>Pause download</button>
                  <button id="sa-resume" disabled>Continue listening</button>
                  <button id="sa-whole" disabled>Export book MP3</button>
                </div>
                <div id="sa-deck" hidden><strong id="sa-now"></strong><audio id="sa-player" controls preload="metadata"></audio></div>
                <ol id="sa-rows"></ol>
                <button id="sa-remove">Remove recording</button>
              </section>
            </div>`;
        document.body.append(view);
        player=$('player'); rows=$('rows'); status=$('status'); progress=$('progress');
        bookSelect=$('book'); savedSelect=$('saved'); langSelect=$('lang'); voiceSelect=$('preset');
        $('access').hidden=$('choices').hidden=standalone;
        if (standalone) {
            $('heading').textContent='Offline audio';
            $('close').textContent='Library';
            $('close').setAttribute('aria-label','Return to library');
            view.oncancel=e=>e.preventDefault();
        }
        $('close').onclick=()=>{ if (standalone) location.href='../?library=1'; else view.close(); };
        view.onclose=()=>{ release(); forgetUrl(); };
        bookSelect.onchange=run(setLanguage);
        langSelect.onchange=run(setVoice);
        voiceSelect.onchange=run(choose);
        savedSelect.onchange=run(chooseSaved);
        $('download').onclick=run(()=>download(null));
        $('pause').onclick=()=>controller?.abort();
        $('resume').onclick=run(()=>{const p=position();return play(p.i,p.seconds);});
        $('whole').onclick=run(()=>exportMp3(null));
        $('remove').onclick=run(remove);
        let last=0;
        player.ontimeupdate=()=>{if (Date.now()-last>4000) {remember();last=Date.now();}};
        player.onpause=remember;
        player.onerror=()=>{if (playing>=0) note('Playback failed. Try exporting the chapter MP3.');};
        player.onended=run(()=>{
            const next=playing+1;
            if (playing>=0 && ready(book?.tracks[next])) return play(next);
            if (playing>=0) {
                release();
                localStorage.removeItem(positionKey(book));
                note(next===book.tracks.length?'End of book.':'Next chapter is not downloaded.');
            }
        });
    }
    root.addEventListener('pagehide',remember);
    root.addEventListener('pageshow',()=>{if (user && !active()) lock();});
    async function cacheStatus() {
        const label=$('cache');
        label.textContent='Checking offline access…';
        try {
            if (navigator.serviceWorker && root.caches) {
                const urls=['offline.html','offline-audio.css','offline-audio.js'];
                const results=await Promise.all(urls.map(file=>caches.match(new URL('static/'+file,location.href).href)));
                if (results.every(r=>r?.ok)) {
                    label.textContent='Player available offline. Stay signed in on this browser.';
                    return;
                }
            }
        } catch (_) {}
        label.textContent='Offline player not cached yet. Reload online before leaving, or export MP3s.';
    }
    async function open(preferred) {
        if (!standalone) {
            if (!root.isCurrentUserAdmin?.()) return;
            user=String(verifiedAuthUserId);
        }
        check();
        mount();
        if (!view.open) view.showModal();
        if (controller) return;
        reset();
        view.scrollTop=0;
        note('Opening audio library…');
        const rev=epoch;
        await refreshShelf(rev);
        if (!standalone) {
            cacheStatus();
            const list=await getAllBooks().catch(()=>[]);
            check(rev);
            sources=(preferred?[preferred,...list.filter(b=>b.id!==preferred.id)]:list)
                .filter(b=>b.chapters?.length && (!b.user_id || String(b.user_id)===user));
            bookSelect.replaceChildren(new Option('Choose a book',''),...sources.map((b,i)=>new Option(b.title,String(i))));
            if (sources.length && (preferred || !saved.length)) {
                bookSelect.value='0';
                return setLanguage();
            }
        }
        if (saved.length) {savedSelect.value=saved[0].id;return chooseSaved();}
        note(standalone?'No saved audio. Download a chapter online first.':'Open or import a book to download audio.');
    }
    root.SonaraAudio={open:preferred=>open(preferred).catch(error),session,logout,pause:()=>player?.pause()};
    if (standalone) {
        user=savedOwner(localStorage,sessionStorage);
        if (!user) lock();
        else root.SonaraAudio.open();
    }
})(globalThis);
