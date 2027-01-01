/* Sonara audio downloads. The standalone player needs no CDN, auth SDK or API. */
(function (root) {
    'use strict';
    const ownerKey = 'sonara.audio.owner';
    const mime = 'audio/mpeg';
    const mb = n => n<104858?Math.ceil(n/1024)+' KB':(n / 1048576).toFixed(1)+' MB';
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

    // The encoder writes 64 kbit/s constant-rate MP3 without per-part headers.
    // Joining adjacent chapters lets the native player cross boundaries even
    // when the browser suspends JS. Limit memory on long books.
    const bytesPerSecond=8000;
    function playlist(tracks,first,limit=96*1024*1024) {
        const list=[];
        let bytes=0;
        for (let i=first; ready(tracks[i]); i++) {
            const size=tracks[i].bytes;
            if (list.length && bytes+size>limit) break;
            list.push({i,start:bytes/bytesPerSecond,duration:size/bytesPerSecond});
            bytes+=size;
        }
        return list;
    }
    function locate(list,time) {
        let n=list.length-1;
        while (n>0 && list[n].start>time) n--;
        const t=list[n];
        return {i:t.i,seconds:Math.max(0,Math.min(time-t.start,t.duration))};
    }
    function restore(tracks,raw) {
        try {
            const p=JSON.parse(raw);
            if (Number.isInteger(p?.i) && ready(tracks[p.i]) && Number.isFinite(p.seconds) && p.seconds>=0) {
                if (p.seconds < tracks[p.i].bytes/bytesPerSecond) return {i:p.i,seconds:p.seconds};
                return {i:ready(tracks[p.i+1])?p.i+1:p.i,seconds:0};
            }
        } catch (_) {}
        return {i:tracks.findIndex(ready),seconds:0};
    }
    function clock(seconds) {
        const s=Math.floor(seconds);
        return (s>=3600?Math.floor(s/3600)+':':'')+String(Math.floor(s/60)%60).padStart(2,'0')+':'+String(s%60).padStart(2,'0');
    }
    const percent=(n,total)=>!total?0:n>=total?100:Math.floor(n*100/total);
    function duration(seconds) {
        if (!Number.isFinite(seconds)) return 'Estimating…';
        if (seconds<=0) return 'Complete';
        if (seconds<10) return 'Under 10 sec left';
        if (seconds<60) return 'About '+Math.ceil(seconds/5)*5+' sec left';
        const minutes=Math.ceil(seconds/60);
        if (minutes<60) return 'About '+minutes+' min left';
        return 'About '+Math.floor(minutes/60)+' hr '+minutes%60+' min left';
    }
    function estimates(job,server,now,online) {
        const ready=job.offset===job.total;
        if (ready) return {server:'Complete',device:'Ready offline'};
        if (job.stage==='paused') return {server:job.controlPending?'Pause pending':'Paused',device:'Paused'};
        if (job.stage==='error' || server?.failed) return {server:'Stopped',device:'Interrupted'};
        if (job.stage==='upload') return {server:'Waiting for upload',device:'Waiting for audio'};
        const generated=server?.generated===job.total;
        if (!online) return {server:generated?'Complete':'Last known',device:'Waiting for internet'};
        const generation=generated?'Complete':server?.retrying?'Retrying…':duration(server?.eta);
        if (job.native) return {server:generation,device:'Browser downloading…'};
        if (job.error || server?.retrying) return {server:generation,device:'Retrying…'};
        const timed=job.samples>=2 && job.msPerPart>0 && now-job.sampledAt<45000;
        const transfer=timed?(job.total-job.offset)*job.msPerPart/1000:null;
        // Narration and transfer overlap. The last part must still reach disk.
        const eta=generated?transfer:!Number.isFinite(server?.eta)?null:
            Math.max(server.eta+(timed?job.msPerPart/1000:0),transfer||0);
        return {server:generation,device:duration(eta)};
    }
    async function prepare(meta,pieces,index,request,commit,progress,signal,width=2) {
        const queue=[];
        for (let i=0; i<meta.tracks.length; i++) {
            if (index!==null && index!==i) continue;
            const track=meta.tracks[i];
            if (!track.count) throw Error('Chapter '+(i+1)+' has no text in this language.');
            for (let j=track.done; j<track.count; j++) queue.push({i,j});
        }
        // Keep at most one speculative part. Commit only in book order so a
        // failed request, pause or quota error never advances past a hole.
        const pending=new AbortController();
        const abort=()=>pending.abort();
        signal.throwIfAborted();
        signal.addEventListener('abort',abort,{once:true});
        function start(item) {
            if (!item || item.result || pending.signal.aborted) return;
            item.result=Promise.resolve().then(()=>request(pieces[item.i][item.j],pending.signal))
                .then(blob=>({blob}),error=>({error}));
        }
        try {
            for (let k=0;k<queue.length;k++) {
                signal.throwIfAborted();
                const item=queue[k], {i,j}=item, track=meta.tracks[i];
                progress(i,j,track);
                start(item);
                if (width>1) start(queue[k+1]);
                const {blob,error}=await item.result;
                delete item.result;
                signal.throwIfAborted();
                if (error) throw error;
                if (blob?.type !== mime || !blob.size || blob.size % 192 ||
                    new Uint8Array(await blob.slice(0,1).arrayBuffer())[0] !== 255) {
                    throw Error('Invalid MP3 response. Please retry.');
                }
                signal.throwIfAborted();
                const next={...track,done:j+1,bytes:track.bytes+blob.size};
                const tracks=meta.tracks.slice();
                tracks[i]=next;
                await commit({...meta,tracks},i,j,blob);
                Object.assign(track,next);
            }
        } finally {
            signal.removeEventListener('abort',abort);
            abort();
        }
    }
    if (typeof module !== 'undefined' && module.exports) {
        module.exports = {split,plan,complete,ready,savedOwner,prepare,chapterText,safeName,restore,playlist,locate,clock,percent,duration,estimates};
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
    async function assemble(book,index,last=index) {
        const first=index??0, end=last??(book.tracks.length-1);
        const tracks=book.tracks.slice(first,end+1);
        if (!tracks.length || !tracks.every(ready)) throw Error('Finish downloading first.');
        const bytes=tracks.reduce((n,t)=>n+t.bytes,0);
        if (index===null && bytes>maxFile) throw Error('This book exceeds 512 MB. Export individual chapters instead.');
        const bounds=IDBKeyRange.bound([...key(book),first],[...key(book),end,[]]);
        const blobs=await transaction(false,(_,s)=>s.getAll(bounds));
        let offset=0;
        for (const t of tracks) {
            let size=0;
            for (let j=0;j<t.count;j++) size+=blobs[offset++]?.size||0;
            if (size!==t.bytes) throw Error('Audio is missing. Remove this download and save it again.');
        }
        if (offset!==blobs.length) throw Error('Unexpected parts. Remove this download and save it again.');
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
    const lastKey=uid=>'sonara.audio.last.'+uid;
    let timeline=[], lastSaved='', mediaActions=[], pendingSeek=null;
    function position() {
        let raw;
        try {raw=localStorage.getItem(positionKey(book));} catch (_) {}
        return restore(book.tracks,raw);
    }
    function resumeLabel(p) {
        $('resume').textContent=p.i<0?'Continue listening':'Listen · Ch. '+(p.i+1)+' · '+clock(p.seconds);
    }
    function mediaState() {
        if (playing<0 || !navigator.mediaSession) return;
        try {
            const session=navigator.mediaSession;
            session.playbackState=player.paused?'paused':'playing';
            if (Number.isFinite(player.duration) && player.duration>0) {
                session.setPositionState?.({duration:player.duration,playbackRate:player.playbackRate,
                    position:Math.min(player.duration,Math.max(0,player.currentTime))});
            }
        } catch (_) {}
    }
    function chapterClock(p) {
        $('elapsed').textContent=clock(p.seconds)+' / '+clock(book.tracks[p.i].bytes/bytesPerSecond);
    }
    function showChapter(i) {
        playing=i;
        const name=(i+1)+' · '+book.tracks[i].name;
        $('now').textContent=name;
        if (navigator.mediaSession && root.MediaMetadata) {
            try {
                navigator.mediaSession.metadata=new MediaMetadata({title:name,artist:book.title,album:'Sonara · Offline'});
            } catch (_) {}
        }
    }
    function remember() {
        if (playing<0 || !book || !player.src || !active() || pendingSeek!==null || !player.readyState) return;
        const p=locate(timeline,player.currentTime);
        if (playing!==p.i) showChapter(p.i);
        chapterClock(p);
        mediaState();
        const raw=JSON.stringify(p);
        if (lastSaved===raw) return;
        try {
            localStorage.setItem(positionKey(book),raw);
            if (localStorage.getItem(lastKey(user))!==book.id) localStorage.setItem(lastKey(user),book.id);
            lastSaved=raw;
            resumeLabel(p);
        } catch (_) {note('Browser storage is full or disabled. Listening position could not be saved.');}
    }
    function seekTo(time) {
        if (playing<0 || !Number.isFinite(time) || !Number.isFinite(player.duration)) return;
        player.currentTime=Math.max(0,Math.min(time,player.duration));
    }
    function jump(delta) {
        const i=playing+delta;
        if (!ready(book?.tracks[i])) return;
        const entry=timeline.find(t=>t.i===i);
        if (!entry) return play(i);
        seekTo(entry.start);
        return player.play();
    }
    function connectMedia() {
        if (!navigator.mediaSession || mediaActions.length) return;
        const actions={
            play:()=>player.play(),pause:()=>player.pause(),stop:()=>player.pause(),
            seekbackward:d=>seekTo(player.currentTime-(d.seekOffset||15)),
            seekforward:d=>seekTo(player.currentTime+(d.seekOffset||15)),
            seekto:d=>seekTo(d.seekTime),nexttrack:()=>jump(1),previoustrack:()=>jump(-1),
        };
        for (const [action,handler] of Object.entries(actions)) {
            try {
                navigator.mediaSession.setActionHandler(action,details=>{
                    if (playing>=0 && active()) run(()=>handler(details||{}))();
                });
                mediaActions.push(action);
            } catch (_) {}
        }
    }
    function disconnectMedia() {
        if (!mediaActions.length) return;
        for (const action of mediaActions) {
            try {navigator.mediaSession.setActionHandler(action,null);} catch (_) {}
        }
        mediaActions=[];
        try {
            navigator.mediaSession.playbackState='none';
            navigator.mediaSession.metadata=null;
            navigator.mediaSession.setPositionState?.();
        } catch (_) {}
        if (!standalone) root.initMediaSessionHandlers?.();
    }
    function release() {
        playId++;
        if (player) {
            remember(); playing=-1; timeline=[]; pendingSeek=null; lastSaved='';
            disconnectMedia();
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
        clearTimeout(pollTimer); pending=null;
        clearTimeout(noticeTimer); snapshot=null;
        mini?.remove(); mini=null;
        user=null; reset();
        sources=[]; saved=[];
        if (view) {view.onclose=null; view.close(); view.remove(); view=null; player=null;}
        if (standalone) document.getElementById('offlineNote').textContent='Sign in as the administrator online to access saved audio.';
    }
    function logout() {
        const prior=user || localStorage.getItem(ownerKey);
        if (prior && transfers) transfers.current().then(job=>{
            if (job?.owner===prior) return transfers.cancel(job);
        }).catch(()=>{});
        lock();
        localStorage.removeItem(ownerKey);
    }
    function session(uid,admin) {
        if (user && (!admin || uid !== user)) {
            if (uid && uid!==user) logout();
            else lock();
        }
        if (uid && admin && transfers) {
            user=uid;
            schedule();
            // The browser may have committed IndexedDB before flushing localStorage
            // when the OS killed it. Restore the marker only after re-verification.
            if (localStorage.getItem(ownerKey)!==uid) {
                shelf(uid).then(list=>{
                    if (list.length && user===uid && active()) localStorage.setItem(ownerKey,uid);
                }).catch(()=>{});
            }
        }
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
        if (!ready(book?.tracks[i])) return;
        release();
        const rev=epoch, token=playId;
        if (!standalone && typeof isPlaying!=='undefined' && isPlaying && !isPaused) stopSpeech();
        const list=playlist(book.tracks,i);
        const blob=await assemble(book,i,list[list.length-1].i);
        check(rev);
        if (token!==playId) return;
        timeline=list;
        showChapter(i);
        chapterClock({i,seconds});
        connectMedia();
        audioUrl=URL.createObjectURL(blob);
        pendingSeek=seconds>0?seconds:null;
        player.src=audioUrl;
        $('deck').hidden=false;
        $('deck').scrollIntoView({block:'nearest'});
        $('span').textContent=list.length===1?'Chapter '+(i+1):
            'Continuous audio · Chapters '+(i+1)+'–'+(list[list.length-1].i+1);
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
    function audioEndpoint() {
        return new URL(getTTSApiEndpoint().replace(/\/api\/tts$/,'/api/admin/editions/audio'),root.location.href).href;
    }
    const transfers=root.SonaraTransfers;
    let pending=null, pollTimer, checking=false, refreshAgain=false, nextTry=0, attempts=0;
    const queued=()=>pending && pending.id===book?.id && pending.owner===user;
    function schedule(delay=0) {
        clearTimeout(pollTimer);
        if (!user || !transfers) return;
        pollTimer=setTimeout(checkQueue,delay);
    }
    let snapshot, pollingTicket, nextStatus=0, mini, noticeTimer;
    function sampled(job) {
        return snapshot?.ticket===job.ticket?snapshot.data:null;
    }
    function refreshStatus(job) {
        if (!job || job.stage!=='transfer' || document.hidden || !navigator.onLine ||
            pollingTicket===job.ticket || sampled(job)?.generated===job.total) return;
        if (snapshot?.ticket===job.ticket && Date.now()<nextStatus) return;
        pollingTicket=job.ticket;
        nextStatus=Date.now()+3500;
        // The transfer must never wait for the progress endpoint.
        transfers.status(job).then(data=>{
            if (pending?.ticket!==job.ticket || !active()) return;
            snapshot={ticket:job.ticket,data};
            if (job.live) transfers.display(job,data).catch(()=>{});
            paintTransfer();
        }).catch(()=>{
            if (pending?.ticket!==job.ticket || !active()) return;
            snapshot={ticket:job.ticket,data:sampled(job),stale:true};
            nextStatus=Date.now()+8000;
            paintTransfer();
        }).finally(()=>{if (pollingTicket===job.ticket) pollingTicket=null;});
    }
    function miniProgress(text,ready=false) {
        if (!mini) {
            mini=document.createElement('button');
            mini.type='button';mini.className='sa-mini';
            document.body.append(mini);
        }
        if (!ready) mini.onclick=run(()=>open());
        mini.setAttribute('aria-live',ready?'polite':'off');
        mini.hidden=false;
        mini.textContent=text;
        mini.classList.toggle('sa-ready',ready);
    }
    function paintTransfer() {
        const job=pending;
        if (!job || !active()) {
            if (mini && !mini.classList.contains('sa-ready')) mini.hidden=true;
            if (view) $('server').hidden=true;
            return;
        }
        const data=sampled(job);
        const stale=snapshot?.ticket===job.ticket && snapshot.stale;
        const eta=estimates(job,stale?null:data,Date.now(),navigator.onLine);
        if (stale) eta.server=data?'Last known':'Reconnecting…';
        const serverDone=data?Math.max(job.offset,data.generated):job.offset;
        const known=!!data || job.stage==='upload';
        const serverPct=known?percent(serverDone,job.total)+'%':'…';
        const prior=job.prior||0;
        if (!view?.open) {
            miniProgress('Server '+serverPct+'  ·  Saved '+percent(prior+job.offset,prior+job.total)+'%  ·  '+eta.device);
        } else if (mini) mini.hidden=true;
        if (!view || !queued()) return;
        $('server').hidden=false;
        $('rendered').max=job.total;
        if (known) $('rendered').value=serverDone;
        else $('rendered').removeAttribute('value');
        $('renderPct').textContent=serverPct;
        $('serverLabel').textContent=job.total<progress.max?'Server · remaining batch':'Generated on server';
        const size=data && data.generated===serverDone?' · '+mb(data.bytes):'';
        $('serverInfo').textContent=(known?serverDone+' of '+job.total+' parts'+size:'Checking server')+' · '+eta.server;
        $('deviceEta').textContent=eta.device;
    }
    async function claimNotice() {
        if (!transfers || !active() || document.hidden) return;
        const uid=user;
        const receipt=await transfers.takeNotice(uid);
        if (!receipt || !active() || uid!==user) return;
        const latest=await transaction(false,store=>store.get([uid,receipt.id]));
        if (!latest || !complete(latest) || !active() || uid!==user) return;
        const message='Ready offline · '+receipt.title;
        if (view?.open) {
            note(message);
        } else {
            miniProgress(message,true);
            mini.onclick=run(()=>open(null,receipt.id));
            clearTimeout(noticeTimer);
            noticeTimer=setTimeout(()=>{if (mini?.classList.contains('sa-ready')) mini.hidden=true;},15000);
        }
    }
    const readNotice=()=>claimNotice().catch(()=>{});
    root.addEventListener('sonara-ready',readNotice);
    root.navigator.serviceWorker?.addEventListener?.('message',e=>{
        if (e.data==='sonara-ready') readNotice();
        if (e.data==='sonara-control') {snapshot=null;reconnect();}
    });
    function canNotify() {
        return !!(root.Notification?.requestPermission && navigator.serviceWorker);
    }
    let pushRegistration, pushKey, pushAttempt;
    async function preparePush() {
        if (standalone || !canNotify() || !root.PushManager || pushKey) return;
        if (pushAttempt) return pushAttempt;
        const uid=user;
        pushAttempt=(async()=>{
            const token=await getSupabaseAccessToken(false);
            if (!token || !active() || uid!==user) return;
            const reg=await navigator.serviceWorker.getRegistration();
            if (!reg?.pushManager) return;
            const res=await fetch(audioEndpoint()+'/push-key',{cache:'no-store',redirect:'error',
                headers:{Authorization:'Bearer '+token}});
            if (!res.ok) return;
            const {key}=await res.json();
            const decoded=atob(key.replace(/-/g,'+').replace(/_/g,'/'));
            pushKey=Uint8Array.from(decoded,c=>c.charCodeAt(0));
            pushRegistration=reg;
        })();
        try {await pushAttempt;} finally {pushAttempt=null;}
    }
    function describeLive(enabled) {
        const button=$('live');
        button.hidden=!canNotify() || Notification.permission==='denied';
        button.setAttribute('aria-pressed',String(enabled));
        button.textContent=enabled?'Live updates on':'Live notifications';
        if (!enabled) return;
        const actionHint=root.Notification?.maxActions>0?'Use Pause or Resume in the notification.':
            'Tap the notification for controls if buttons are hidden.';
        $('notificationInfo').textContent=(pending?.live && pending.pushEnabled?
            'Background progress enabled. ':standalone?'Manage background updates in the main library. ':
            'Progress updates while the browser is running. ')+actionHint;
    }
    async function toggleLive() {
        const uid=user;
        const enable=$('live').getAttribute('aria-pressed')!=='true';
        let subscribed=false;
        if (enable) {
            // Call subscribe directly from the tap if the key is cached (iOS).
            const subscribe=()=>pushRegistration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:pushKey});
            if (pushRegistration && pushKey) {
                try {subscribed=!!await subscribe();} catch (_) {}
            }
            if (Notification.permission==='default') await Notification.requestPermission();
            if (Notification.permission!=='granted') return alertControl();
            if (!subscribed && !standalone) {
                await preparePush().catch(()=>{});
                if (pushRegistration && pushKey) {
                    try {subscribed=!!await subscribe();} catch (_) {}
                }
            }
        }
        if (!active() || user!==uid) return;
        await transfers.live(uid,enable);
        await alertControl();
        if (enable && !subscribed && view) $('notificationInfo').textContent=
            'Device updates only. Enable notifications in the main library to retry background registration.';
        if (enable && subscribed && view) $('notificationInfo').textContent=
            'Live updates enabled for whole books. Tap the notification if controls are hidden.';
        reconnect();
    }
    async function alertControl() {
        const uid=user;
        const on=canNotify() && Notification.permission==='granted' && await transfers.alerts(uid);
        if (!view || uid!==user) return;
        const live=on && await transfers.live(uid);
        if (!view || uid!==user) return;
        const button=$('notify');
        button.hidden=!canNotify() || Notification.permission==='denied';
        button.setAttribute('aria-pressed',String(!!on));
        button.textContent=on?'Ready alerts on':'Notify when ready';
        $('notificationInfo').textContent=on?'You’ll get a notification when the whole book is saved here.':
            !canNotify()?'In-app alerts only. On iPhone, open Sonara from the Home Screen.':
            Notification.permission==='denied'?'In-app alerts only. Allow notifications in browser settings for system alerts.':
            'Enable live notifications for progress, time left and download controls on supported devices.';
        describeLive(!!live);
        preparePush().catch(()=>{});
    }
    async function toggleAlerts() {
        const uid=user;
        const enable=$('notify').getAttribute('aria-pressed')!=='true';
        if (enable && Notification.permission!=='granted') {
            const result=await Notification.requestPermission();
            if (result!=='granted') return alertControl();
        }
        if (uid!==user || !active()) return;
        if (!enable) await transfers.live(uid,false);
        await transfers.alerts(uid,enable);
        await alertControl();
        reconnect();
    }
    function explain(job) {
        if (job.stage==='paused') return job.controlPending?
            'Paused here. The server will pause when it reconnects.':'Paused. Resume before the temporary server copy expires (72 hours from start).';
        if (job.stage==='error') return job.error+' Clear the queue to restart from saved parts.';
        if (job.controlPending) return 'Resuming when connected…';
        if (job.stage==='upload') {
            if (standalone) return 'Return to the library online to finish sending the book.';
            if (!navigator.onLine) return 'Waiting for internet. The book will be sent automatically when you reconnect.';
            return job.error||'Sending remaining text to the server. Keep Sonara open until accepted.';
        }
        if (!navigator.onLine) return 'Server accepted. Transfer resumes when you reconnect.';
        if (job.error) return job.error;
        if (job.native) return 'The browser is downloading in the background. Saved parts update after it finishes.';
        return 'Server accepted. You can switch apps.';
    }
    async function syncDisplay(job) {
        const old=pending;
        pending=job;
        if (view && (old?.pushEnabled!==job?.pushEnabled || old?.live!==job?.live))
            alertControl().catch(()=>{});
        refreshStatus(job);
        paintTransfer();
        if (!view || !book || (!queued() && old?.id!==book.id)) return;
        const before=book;
        const latest=await transaction(false,store=>store.get(key(before)));
        if (!view || book!==before || !active() || pending!==job) return;
        if (latest) {
            book=latest;
            for (let i=0;i<latest.tracks.length;i++) {
                if (old?.ticket!==job?.ticket || before.tracks[i].done!==book.tracks[i].done) renderRow(i);
            }
            updateSummary();
        }
        if (queued()) {
            const message=explain(job);
            if (status.textContent!==message) note(message);
        } else if (old) {
            note(complete(book)?'Book saved on this device. Ready offline.':'Paused. Saved parts are kept.');
            await refreshShelf(epoch);
        }
    }
    async function checkQueue() {
        if (checking) {refreshAgain=true;return;}
        if (!active()) return;
        checking=true;
        const uid=user;
        let repeat=false;
        try {
            let job=await transfers.current();
            if (user!==uid || !active() || (job && job.owner!==user)) return;
            if (job && job.stage!=='error') {
                repeat=true;
                if (job.stage==='upload' && !standalone && navigator.onLine && Date.now()>=nextTry) {
                    if (queued() && status.textContent!==explain(job)) note(explain(job));
                    const allowed=()=>active() && user===uid;
                    if (job.url!==audioEndpoint()) throw Error('Return to the original narration server to resume.');
                    await transfers.submit(job,getSupabaseAccessToken,allowed);
                    if (!allowed()) return;
                    job=await transfers.current();
                    if (job?.stage==='transfer') transfers.syncLater();
                }
                if (job?.notice && job.owner===uid && !standalone && navigator.onLine && job.url===audioEndpoint() &&
                    job.live!==!!job.pushEnabled && !(job.nextPushAttempt>Date.now())) {
                    // Confirm registration before telling the user they can switch apps.
                    await transfers.attachPush(job,getSupabaseAccessToken,()=>active() && user===uid);
                    job=await transfers.current();
                    if (!active() || user!==uid || (job && job.owner!==uid)) return;
                }
                if ((job?.stage==='transfer' || job?.controlPending) && navigator.onLine) {
                    await transfers.wake();
                    // A stale worker from the previous release may ignore messages.
                    if (!job.native && Date.now()-job.updated>30000) transfers.run().catch(()=>{});
                }
            }
            if (user!==uid || !active() || (job && job.owner!==user)) return;
            if (!job) readNotice();
            if (!job || job.stage!=='upload') {attempts=0;nextTry=0;}
            await syncDisplay(job);
        } catch (e) {
            repeat=true;
            nextTry=Date.now()+Math.min(60000,2000*2**Math.min(5,attempts++));
            if (queued()) note((e.message||'Connection interrupted.')+' Retrying automatically.');
        } finally {
            checking=false;
            if (refreshAgain) {refreshAgain=false;schedule();}
            else if (repeat) schedule(document.hidden?10000:pending?.stage==='paused'?5000:view?.open?1500:3000);
        }
    }
    async function togglePause() {
        if (controller || !queued() || !['transfer','paused'].includes(pending.stage)) return cancelDownload();
        check();
        const job=pending;
        const pause=job.stage==='transfer';
        $('pause').disabled=true;
        try {
            const task=transfers.toggle(job,pause);
            schedule(150);
            await task;
            const latest=await transfers.current();
            if (active() && user===job.owner && (!latest || latest.owner===user)) await syncDisplay(latest);
        } finally {
            if (view) $('pause').disabled=false;
            snapshot=null;
            reconnect();
        }
    }
    async function cancelDownload() {
        if (controller) controller.abort();
        if (!queued()) return;
        check();
        const job=pending;
        await transfers.cancel(job);
        await syncDisplay(null);
        schedule();
    }
    function reconnect() {
        nextTry=0;nextStatus=0;
        schedule();
    }
    root.addEventListener('online',reconnect);
    root.addEventListener('pageshow',reconnect);
    document.addEventListener('visibilitychange',()=>{
        if (document.hidden && pending?.stage==='transfer') transfers.wake().catch(()=>{});
        else if (!document.hidden) reconnect();
    });
    function updateSummary() {
        const done=book.tracks.filter(ready).length;
        const size=book.tracks.reduce((n,t)=>n+t.bytes,0);
        $('summary').textContent=done+' of '+book.tracks.length+' chapters saved · '+mb(size);
        progress.max=book.tracks.reduce((n,t)=>n+t.count,0)||1;
        progress.value=book.tracks.reduce((n,t)=>n+t.done,0);
        $('savedPct').textContent=percent(progress.value,progress.max)+'%';
        $('savedParts').textContent=progress.value+' of '+progress.max+' parts';
        $('deviceEta').textContent=complete(book)?'Ready offline':controller?'Downloading…':progress.value?'Partially saved':'';
        $('server').hidden=!queued();
        paintTransfer();
        $('resume').disabled=!done;
        resumeLabel(position());
        $('remove').hidden=!size;
        $('whole').disabled=!complete(book) || size>maxFile;
        $('whole').textContent=size>maxFile?'Use chapter MP3s above 512 MB':'Export book MP3';
        $('download').hidden=!pieces || complete(book) || !!controller || !!queued();
        $('download').disabled=book.tracks.some(t=>!t.count);
        $('download').textContent=progress.value?'Resume book':'Download whole book';
        $('pause').hidden=!controller && !queued();
        $('pause').textContent=queued() && pending.stage==='paused'?'Resume download':
            queued() && pending.stage==='error'?'Clear queue':'Pause download';
        $('cancel').hidden=!queued() || pending.stage!=='paused';
        $('choices').disabled=savedSelect.disabled=!!controller;
        $('remove').disabled=!!controller || !!queued();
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
            start.disabled=!!controller || !!queued();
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
        if (queued()) {note(explain(pending));schedule();}
        if (pieces && book.tracks.some(t=>!t.count)) note('Some chapters lack text in this language. Download available chapters individually.');
    }
    async function download(index) {
        if (controller || !pieces || queued()) return;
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
                if (transfers) {
                    if (await transfers.current()) throw Error('A book is already downloading. Select it in Saved audio to pause it.');
                    check(rev);
                    if (index===null) {
                        localStorage.setItem(ownerKey,user);
                        const url=audioEndpoint();
                        const task=await transfers.queue(book,pieces,url);
                        if (!task) return;
                        if (job.signal.aborted || !active() || rev!==epoch) {
                            await transfers.cancel(task);
                            throw new DOMException('Paused','AbortError');
                        }
                        pending=task;
                        nextTry=0;attempts=0;
                        note(explain(task)); schedule();
                        return;
                    }
                }
                const started=performance.now();
                let savedBytes=0, savedParts=0;
                await prepare(book,pieces,index,request,async(next,i,j,blob)=>{
                    check(rev);
                    await commit(next,i,j,blob);
                    check(rev);
                    savedBytes+=blob.size;
                    savedParts++;
                    if (savedParts===1) localStorage.setItem(ownerKey,user);
                },(i,j,t)=>{
                    location='Chapter '+(i+1)+' · part '+(j+1)+' of '+t.count;
                    updateSummary();
                    const seconds=(performance.now()-started)/1000;
                    const remaining=index===null?progress.max-progress.value:t.count-t.done;
                    const eta=savedParts>=3 && seconds>=3?' · About '+clock(remaining*seconds/savedParts)+' left':'';
                    const speed=savedParts && seconds>0?' · '+(savedBytes/bytesPerSecond/seconds).toFixed(1)+'× real time':' · Preparing audio…';
                    note(location+speed+eta);
                    if (i && j===0) renderRow(i-1);
                    renderRow(i);
                },job.signal,navigator.connection?.saveData?1:2);
                check(rev);
                cacheStatus();
                if (complete(book)) await transfers?.announce(book).catch(()=>{});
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
        if (!standalone && list.length && localStorage.getItem(ownerKey)!==user)
            localStorage.setItem(ownerKey,user);
        const last=localStorage.getItem(lastKey(user));
        list.sort((a,b)=>Number(b.id===last)-Number(a.id===last));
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
        if (controller || queued() || !confirm('Remove this recording from this browser? Your book and exported files stay unchanged.')) return;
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
        if (localStorage.getItem(lastKey(user))===target.id) localStorage.removeItem(lastKey(user));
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
                <p>Whole books continue on the server after acceptance. Temporary parts expire after 72 hours. If your phone suspends transfers, reopen Sonara to sync automatically. Keep this tab open for single chapters.</p>
              </fieldset>
              <label>Saved audio<select id="sa-saved"></select></label>
              <div id="sa-access"><a href="static/offline.html" target="_blank" rel="noopener">Open offline player ↗</a>
                <small id="sa-cache"></small></div>
              <div id="sa-status" role="status" aria-live="polite"></div>
              <a hidden id="sa-save"></a>
              <section id="sa-detail" hidden>
                <strong id="sa-title"></strong><small id="sa-voice"></small>
                <div class="sa-meter" id="sa-server" hidden>
                  <div><strong id="sa-serverLabel">Generated on server</strong><b id="sa-renderPct"></b></div>
                  <progress id="sa-rendered" aria-labelledby="sa-serverLabel"></progress>
                  <small id="sa-serverInfo"></small>
                </div>
                <div class="sa-meter">
                  <div><strong>Saved on this device</strong><b id="sa-savedPct"></b></div>
                  <progress id="sa-progress" aria-label="Audio saved on this device"></progress>
                  <div><small id="sa-savedParts"></small><small id="sa-deviceEta"></small></div>
                  <small id="sa-summary"></small>
                </div>
                <div class="sa-alerts"><button id="sa-notify" hidden>Notify when ready</button>
                    <button id="sa-live" hidden>Live notifications</button>
                    <small id="sa-notificationInfo"></small></div>
                <div class="sa-actions">
                  <button id="sa-download">Download whole book</button>
                  <button id="sa-pause" hidden>Pause download</button>
                  <button id="sa-cancel" hidden>Cancel download</button>
                  <button id="sa-resume" disabled>Continue listening</button>
                  <button id="sa-whole" disabled>Export book MP3</button>
                </div>
                <div id="sa-deck" hidden><strong id="sa-now"></strong><small id="sa-span"></small><audio id="sa-player" controls playsinline preload="metadata"></audio>
                  <div class="sa-transport">
                    <button id="sa-back" aria-label="Rewind 15 seconds">−15 s</button>
                    <span id="sa-elapsed" aria-label="Chapter time"></span>
                    <button id="sa-ahead" aria-label="Forward 15 seconds">+15 s</button>
                  </div>
                </div>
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
        view.onclose=()=>{ release(); forgetUrl(); paintTransfer(); };
        bookSelect.onchange=run(setLanguage);
        langSelect.onchange=run(setVoice);
        voiceSelect.onchange=run(choose);
        savedSelect.onchange=run(chooseSaved);
        $('notify').onclick=run(toggleAlerts);
        $('download').onclick=run(()=>download(null));
        $('live').onclick=run(toggleLive);
        $('pause').onclick=run(togglePause);
        $('cancel').onclick=run(async()=>{
            if (confirm('Cancel this download and discard the temporary server copy? Saved parts stay on this device.'))
                await cancelDownload();
        });
        $('resume').onclick=run(()=>{
            if (playing>=0 && player.src) return player.play();
            const p=position();
            return play(p.i,p.seconds);
        });
        $('back').onclick=()=>seekTo(player.currentTime-15);
        $('ahead').onclick=()=>seekTo(player.currentTime+15);
        $('whole').onclick=run(()=>exportMp3(null));
        $('remove').onclick=run(remove);
        let last=0;
        player.onloadedmetadata=()=>{
            if (pendingSeek!==null && player.src===audioUrl) {
                const target=pendingSeek;
                player.currentTime=target;
                pendingSeek=null;
            }
        };
        player.ontimeupdate=()=>{
            if (playing<0 || pendingSeek!==null) return;
            const p=locate(timeline,player.currentTime);
            if (!document.hidden) chapterClock(p);
            if (Date.now()-last>=2000 || p.i!==playing) {
                remember(); last=Date.now();
            }
        };
        player.onplay=()=>{
            if (playing<0) return;
            connectMedia();
            showChapter(playing);
            mediaState();
        };
        player.onplaying=player.onpause=player.onseeked=player.onratechange=remember;
        player.onerror=()=>{if (playing>=0) note('Playback failed. Try exporting the chapter MP3.');};
        player.onended=run(()=>{
            if (playing<0 || !player.ended) return;
            const next=timeline[timeline.length-1].i+1;
            if (ready(book?.tracks[next])) return play(next);
            release();
            if (next===book.tracks.length) {
                localStorage.removeItem(positionKey(book));
                note('End of book.');
            } else note('Next chapter is not downloaded.');
            resumeLabel(position());
        });
    }
    document.addEventListener('visibilitychange',()=>{
        if (document.hidden) remember();
        else if (user && !active()) lock();
        else if (playing>=0 && !player.paused) remember();
    });
    document.addEventListener('freeze',remember);
    root.addEventListener('pagehide',remember);
    root.addEventListener('pageshow',()=>{if (user && !active()) lock();});
    async function cacheStatus() {
        const label=$('cache');
        label.textContent='Checking offline access…';
        try {
            if (navigator.serviceWorker && root.caches) {
                const urls=['offline.html','offline-audio.css','offline-audio.js','audio-transfer.js'];
                const results=await Promise.all(urls.map(file=>caches.match(new URL('static/'+file,location.href).href)));
                if (results.every(r=>r?.ok)) {
                    label.textContent='Player available offline. Stay signed in on this browser.';
                    return;
                }
            }
        } catch (_) {}
        label.textContent='Offline player not cached yet. Reload online before leaving, or export MP3s.';
    }
    async function open(preferred,focusId) {
        if (!standalone) {
            if (!root.isCurrentUserAdmin?.()) return;
            user=String(verifiedAuthUserId);
        }
        check();
        mount();
        if (!view.open) view.showModal();
        if (mini) mini.hidden=true;
        alertControl().catch(()=>{});
        readNotice();
        if (controller) return;
        reset();
        view.scrollTop=0;
        note('Opening audio library…');
        const rev=epoch;
        await refreshShelf(rev);
        if (transfers) {
            const job=await transfers.current();
            check(rev);
            pending=job?.owner===user?job:null;
        }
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
        if (saved.length) {
            const chosen=focusId || (standalone?new URLSearchParams(location.hash.slice(1)).get('recording'):null);
            savedSelect.value=saved.some(b=>b.id===chosen)?chosen:(pending?.id || saved[0].id);
            await chooseSaved(); schedule(); return;
        }
        note(standalone?'No saved audio. Download a chapter online first.':'Open or import a book to download audio.');
    }
    root.SonaraAudio={open:preferred=>open(preferred).catch(error),session,logout,busy:()=>!!controller || playing>=0 || pending?.stage==='upload',ownsMedia:()=>!!mediaActions.length,
        pause:()=>{ player?.pause(); disconnectMedia(); }};
    if (standalone) {
        user=savedOwner(localStorage,sessionStorage);
        if (!user) lock();
        else root.SonaraAudio.open();
    }
})(globalThis);
