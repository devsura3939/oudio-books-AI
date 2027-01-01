/* Shared by the library, offline player and service worker. Jobs are scoped
   to one recording and contain no Supabase session or refresh token. */
(function(root) {
    'use strict';
    const slot='sonara-transfer', payload=slot+'-upload', tag='sonara-audio-sync';
    const nativePrefix='sonara-audio-';
    const worker=typeof document==='undefined';
    let database;
    function open() {
        if (!database) database=new Promise((resolve,reject)=>{
            const r=indexedDB.open('sonara-audiobooks',1);
            r.onupgradeneeded=()=>{
                r.result.createObjectStore('books');
                r.result.createObjectStore('segments');
            };
            r.onerror=()=>reject(r.error);
            r.onsuccess=()=>resolve(r.result);
        }).catch(e=>{database=null;throw e;});
        return database;
    }
    // Compare the ticket and cursor inside the same transaction as the MP3.
    // A stale tab, late native response or manual pause cannot advance it twice.
    async function change(fn,read=false) {
        const db=await open();
        return new Promise((resolve,reject)=>{
            const tx=db.transaction(['books','segments'],read?'readonly':'readwrite');
            const books=tx.objectStore('books'), parts=tx.objectStore('segments');
            const r=books.get(slot);
            let result;
            tx.onabort=()=>reject(tx.error||Error('Download storage interrupted.'));
            tx.oncomplete=()=>resolve(result);
            r.onsuccess=()=>{
                try {result=fn(r.result,books,parts);}
                catch(e){tx.abort();reject(e);}
            };
        });
    }
    const current=()=>change(j=>j,true);
    const matches=(a,b)=>a && a.ticket===b.ticket;
    function patch(job,values) {
        return change((j,books)=>{
            if (!matches(j,job)) return false;
            books.put(Object.assign(j,values),slot);
            return true;
        });
    }
    async function queue(book,pieces,url) {
        const ticket=Array.from(crypto.getRandomValues(new Uint8Array(32)),n=>n.toString(16).padStart(2,'0')).join('');
        const texts=pieces.flatMap((p,i)=>p.slice(book.tracks[i].done));
        if (!texts.length) return;
        const job={ticket,owner:book.owner,id:book.id,url,offset:0,total:texts.length,stage:'upload',started:Date.now(),
            prior:book.tracks.reduce((n,t)=>n+t.done,0)};
        const data=JSON.stringify({ticket,owner:book.owner,lang:book.lang,preset:book.preset,texts});
        if (texts.length>12000 || new Blob([data]).size>20*1024*1024)
            throw Error('This book exceeds the background limit. Download individual chapters.');
        await change((old,books)=>{
            if (old) throw Error('A book is already downloading. Finish or pause it first.');
            books.put(book,[book.owner,book.id]);
            books.put(job,slot);books.put(data,payload);
        });
        return job;
    }
    const opts=(job,action)=>({method:'POST',credentials:'omit',cache:'no-store',redirect:'error',
        headers:{'Content-Type':'text/plain'},body:JSON.stringify({ticket:job.ticket,action,offset:job.offset})});
    function discard(job) {
        return fetch(job.url+'/transfer',{...opts(job,'discard'),keepalive:true}).catch(()=>{});
    }
    async function registration() {
        return worker?root.registration:await navigator.serviceWorker?.getRegistration();
    }
    const alertKey=uid=>'sonara-alerts.'+uid;
    const readyKey=uid=>'sonara-ready.'+uid;
    async function alerts(uid,enabled) {
        if (typeof enabled==='boolean') {
            await change((_,books)=>books.put(enabled,alertKey(uid)));
            return enabled;
        }
        const read=await change((_,books)=>books.get(alertKey(uid)),true);
        return read.result===true;
    }
    async function takeNotice(uid) {
        const receipt=await change((_,books)=>{
            const r=books.get(readyKey(uid));
            r.onsuccess=()=>{if (r.result) books.delete(readyKey(uid));};
            return r;
        });
        return receipt.result;
    }
    async function announce(book) {
        if (!book?.tracks?.length || !book.tracks.every(t=>t.count>0 && t.done===t.count && t.bytes>0)) return;
        try {
            const reg=await registration();
            if (reg?.showNotification && await alerts(book.owner)) {
                await reg.showNotification('Audiobook ready offline',{
                    body:book.title+' · '+book.tracks.length+(book.tracks.length===1?' chapter':' chapters')+' saved on this device.',
                    icon:new URL('static/icons/icon-192.png',reg.scope).href,
                    tag:'sonara-ready-'+book.id, data:{sonaraAudio:book.id}
                });
                return;
            }
        } catch (_) { /* Permission changed or system notifications unavailable. */ }
        // Only the first visible tab claims the fallback, even after a restart.
        await change((_,books)=>books.put({id:book.id,title:book.title},readyKey(book.owner)));
        if (worker) {
            for (const page of await root.clients.matchAll({type:'window'})) page.postMessage('sonara-ready');
        } else root.dispatchEvent(new Event('sonara-ready'));
    }
    async function status(job) {
        const res=await fetch(job.url+'/transfer',{...opts(job,'status'),signal:timeout(8000)});
        if (!res.ok) throw Error('Progress unavailable.');
        const data=await res.json();
        if (data.total!==job.total || !Number.isInteger(data.generated) ||
            data.generated<0 || data.generated>job.total) throw Error('Mismatched server progress.');
        return data;
    }
    async function cancel(job) {
        if (!job) return;
        const removed=await change((j,books)=>{
            if (!matches(j,job)) return;
            books.delete(slot);books.delete(payload);
            return j;
        });
        if (!removed) return;
        discard(removed);
        if (removed.native) {
            try {
                const r=await registration();
                await (await r.backgroundFetch.get(removed.native))?.abort();
            } catch (_) {}
        }
    }
    async function append(job,blob,elapsed=0) {
        let completed;
        if (!blob.size || blob.size%192 || blob.size>32*1024*1024 ||
            new Uint8Array(await blob.slice(0,1).arrayBuffer())[0]!==255) throw Error('Invalid MP3.');
        const success=await change((j,books,parts)=>{
            if (!matches(j,job) || j.offset!==job.offset || j.stage!=='transfer') return false;
            const key=[j.owner,j.id],r=books.get(key);
            r.onsuccess=()=>{
                const book=r.result;
                const i=book?.tracks.findIndex(t=>t.done<t.count)??-1;
                if (i<0) {books.transaction.abort();return;}
                const t=book.tracks[i];
                parts.put(blob,[...key,i,t.done]);
                t.done++; t.bytes+=blob.size;
                j.offset++; j.error=''; j.updated=Date.now();
                if (elapsed>0 && elapsed<45000) {
                    j.msPerPart=j.msPerPart?0.65*j.msPerPart+0.35*elapsed:elapsed;
                    j.samples=(j.samples||0)+1;
                    j.sampledAt=j.updated;
                }
                books.put(book,key);
                if (j.offset===j.total) {
                    const expected=book.tracks.reduce((n,t)=>n+t.count,0);
                    const count=parts.count(IDBKeyRange.bound(key,[...key,[]]));
                    count.onsuccess=()=>{
                        if (count.result!==expected || !book.tracks.every(t=>t.count && t.done===t.count)) {
                            books.transaction.abort();
                            return;
                        }
                        completed=book;
                        books.delete(slot);
                    };
                } else books.put(j,slot);
            };
            return true;
        });
        if (success) {
            job.offset++;
            // The final write transaction has committed. A second tab or late
            // worker response cannot win the cursor check and announce again.
            if (completed) await Promise.all([discard(job),announce(completed).catch(()=>{})]);
        }
        return success;
    }
    async function problem(res,job) {
        const info=await res.json().catch(()=>({}));
        const error=typeof info.detail==='string'?info.detail:'Audio service HTTP '+res.status;
        if ([400,403,404,409,413,422].includes(res.status)) {
            await patch(job,{stage:'error',error});
            return;
        }
        throw Error(error);
    }
    function timeout(ms) {
        if (AbortSignal.timeout) return AbortSignal.timeout(ms);
        const ctrl=new AbortController();
        setTimeout(()=>ctrl.abort(),ms);
        return ctrl.signal;
    }
    async function submit(job,token,allowed) {
        const read=await change((j,books)=>matches(j,job)&&j.stage==='upload'?books.get(payload):null,true);
        if (!read?.result || !allowed()) return;
        for (const refresh of [false,true]) {
            const auth=await token(refresh);
            if (!allowed()) return;
            if (!auth && !refresh) continue;
            if (!auth) throw Error('Waiting for administrator sign-in.');
            const res=await fetch(job.url+'/jobs',{method:'POST',cache:'no-store',redirect:'error',
                headers:{Authorization:'Bearer '+auth,'Content-Type':'application/json'},
                body:read.result,signal:timeout(90000)});
            if (res.status===401 && !refresh) continue;
            if (!res.ok) return problem(res,job);
            if (!(await res.json()).accepted) throw Error('Waiting for server confirmation.');
            const accepted=await change((j,books)=>{
                if (!matches(j,job)) return false;
                j.stage='transfer';j.error='';j.updated=Date.now();
                books.delete(payload);books.put(j,slot);return true;
            });
            if (!accepted) await discard(job);
            return;
        }
    }
    async function syncLater() {
        try {await (await registration())?.sync?.register(tag);} catch (_) {}
    }
    async function nativeStart(job) {
        if (!worker || !root.registration.backgroundFetch || job.skipNative) return false;
        const windows=await root.clients.matchAll({type:'window',includeUncontrolled:true});
        if (windows.some(w=>w.url.startsWith(root.registration.scope) && w.visibilityState==='visible')) return false;
        const native=nativePrefix+crypto.randomUUID();
        try {
            if (!(await patch(job,{native,nativeAt:Date.now()}))) return true;
            const request=new Request(job.url+'/transfer',opts(job,'stream'));
            const transfer=await root.registration.backgroundFetch.fetch(native,[request],{title:'Sonara · Downloading audio'});
            if (!matches(await current(),job)) await transfer.abort();
            return true;
        } catch (_) {
            await patch(job,{native:null,skipNative:true});
            return false;
        }
    }
    async function pump() {
        const until=Date.now()+150000;
        while (Date.now()<until) {
            const job=await current();
            if (!job || job.stage!=='transfer') return;
            try {
                if (job.native) {
                    const reg=await registration();
                    if (await reg?.backgroundFetch?.get(job.native) || Date.now()-job.nativeAt<60000) return;
                    await patch(job,{native:null,skipNative:true});
                    continue;
                }
                if (await nativeStart(job)) return;
                const started=Date.now();
                const res=await fetch(job.url+'/transfer',{...opts(job,'part'),signal:timeout(45000)});
                if (res.status===202) {
                    await patch(job,{error:res.headers.get('Retry-After')==='3'?'Narrator busy. Retrying automatically.':'',updated:Date.now()});
                    continue;
                }
                if (!res.ok) return await problem(res,job);
                const blob=await res.blob();
                if (!await append(job,blob,Date.now()-started)) return;
            } catch (e) {
                if (e.name==='QuotaExceededError') {
                    await patch(job,{stage:'error',error:'Storage full. Free up space, then resume.'});
                    return;
                }
                await patch(job,{error:'Transfer interrupted. Retrying automatically.'});
                throw e;
            }
        }
        await syncLater();
    }
    let busy;
    function run() {
        if (!busy) {
            const task=navigator.locks?navigator.locks.request(tag,{ifAvailable:true},lock=>lock?pump():undefined):pump();
            busy=task.finally(()=>{busy=null;});
        }
        return busy;
    }
    async function wake() {
        if (worker) return run();
        const sw=navigator.serviceWorker?.controller;
        if (sw) sw.postMessage(tag);
        else run().catch(syncLater);
    }
    async function consume(job,body,save=append) {
        const reader=body.getReader();
        let data=new Uint8Array(0);
        async function take(size) {
            const chunks=[];
            while (size) {
                if (!data.length) {
                    const next=await reader.read();
                    if (next.done) throw Error('Transfer interrupted.');
                    data=next.value;
                }
                const n=Math.min(size,data.length);
                chunks.push(data.subarray(0,n));
                data=data.subarray(n);size-=n;
            }
            return new Blob(chunks,{type:'audio/mpeg'});
        }
        try {
            while (job.offset<job.total) {
                const size=new DataView(await (await take(4)).arrayBuffer()).getUint32(0);
                if (size>32*1024*1024) throw Error('Invalid recording.');
                if (size && !await save(job,await take(size))) return;
            }
        } finally {await reader.cancel().catch(()=>{});}
    }
    async function nativeResult(event) {
        const job=await current();
        if (!job || job.native!==event.registration.id) return;
        if (event.type==='backgroundfetchabort') return cancel(job);
        if (event.type==='backgroundfetchsuccess') {
            try {
                const [record]=await event.registration.matchAll();
                await consume(job,(await record.responseReady).body);
                return;
            } catch (_) {}
        }
        await patch(job,{native:null,skipNative:true});
        await syncLater();
    }
    if (worker && root.registration) {
        root.addEventListener('notificationclick',event=>{
            const id=event.notification.data?.sonaraAudio;
            if (typeof id!=='string' || !/^[a-f0-9]{64}$/.test(id)) return;
            event.notification.close();
            const url=new URL('static/offline.html',root.registration.scope);
            url.hash='recording='+id;
            event.waitUntil(root.clients.openWindow(url.href));
        });
        root.addEventListener('message',e=>{
            if (e.data===tag) e.waitUntil(run().catch(syncLater));
        });
        root.addEventListener('sync',e=>{if (e.tag===tag) e.waitUntil(run());});
        for (const name of ['backgroundfetchsuccess','backgroundfetchfail','backgroundfetchabort']) {
            root.addEventListener(name,e=>{
                if (e.registration.id.startsWith(nativePrefix)) e.waitUntil(nativeResult(e));
            });
        }
    }
    root.SonaraTransfers={queue,current,submit,cancel,wake,syncLater,run,alerts,announce,takeNotice,status};
    if (typeof module!=='undefined') module.exports={queue,current,submit,cancel,append,consume,run,announce,status};
})(globalThis);
