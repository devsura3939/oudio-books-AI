const {test}=require('node:test');
const assert=require('node:assert/strict');
const {split,plan,complete,ready,savedOwner,prepare}=require('../static/offline-audio.js');
const book={id:'a',title:'Story',chapters:[{text:'Story. '.repeat(350),text_ka:'ამბავი.'},{text:'Next.'}]};
const create=(b=book,lang='en',voice='en-gb-male')=>plan(b,'owner','en',lang,voice,'Narrator');
const blob=new Blob([Uint8Array.of(255),new Uint8Array(191)],{type:'audio/mpeg'});
const noop=()=>{};
test('split keeps Unicode and punctuation intact at the request boundary',()=>{
    for (const text of ['ერთი. ორი! '.repeat(400),'a'.repeat(1499)+'😺'.repeat(900),'A'.repeat(3800)]) {
        const parts=split(text);
        assert.equal(parts.join('').replaceAll(' ',''),text.replaceAll(' ',''));
        assert.ok(parts.every(s=>s.length>0 && s.length<=1500 && s.isWellFormed()));
    }
});
test('a different voice, text, or language cannot reuse the wrong audio',async()=>{
    const a=await create(), ka=await create(book,'ka','ka-male');
    assert.equal(a.meta.id,(await create()).meta.id);
    assert.notEqual(a.meta.id,(await create(book,'en','en-gb-female')).meta.id);
    assert.notEqual(a.meta.id,(await create({...book,chapters:[{text:'Changed'}]})).meta.id);
    assert.deepEqual(ka.pieces,[['ამბავი.'],[]]);
    assert.ok(!ready(ka.meta.tracks[1]) && !ready(undefined));
    assert.ok(!JSON.stringify(a.meta).includes('Next.'));
});
test('whole book resumes exactly after the last durable part and skips saved chapters',async()=>{
    const {meta,pieces}=await create();
    const seen=[];
    const job=commit=>prepare(meta,pieces,null,async()=>blob,commit,noop,new AbortController().signal);
    await assert.rejects(job((_,i,j)=>{if(j===1) throw Error('full'); seen.push([i,j]);}),/full/);
    assert.equal(meta.tracks[0].done,1);
    await prepare(meta,pieces,1,async()=>blob,(_,i,j)=>seen.push([i,j]),noop,new AbortController().signal);
    assert.equal(complete(meta),false);
    await job((_,i,j)=>seen.push([i,j]));
    assert.deepEqual(seen,[[0,0],[1,0],[0,1]]);
    assert.equal(complete(meta),true);
    await job(()=>assert.fail('duplicate'));
});
test('paused and malformed responses cannot advance the checkpoint',async()=>{
    for (const abort of [false,true]) {
        const {meta,pieces}=await create();
        const job=new AbortController();
        await assert.rejects(prepare(meta,pieces,null,async()=>{
            if (abort) job.abort();
            return abort?blob:new Blob(['Not audio'],{type:'audio/mpeg'});
        },()=>assert.fail('unusable part'),noop,job.signal),abort?/aborted/i:/Invalid MP3/);
        assert.equal(meta.tracks[0].done,0);
    }
});
test('offline access requires a matching admin and no logout',()=>{
    const data={'sonara.audio.owner':'a'};
    const local={getItem:k=>data[k]};
    const as=(id,email='ananiadevsurashvili@gmail.com')=>savedOwner(local,{getItem:()=>JSON.stringify({id,email})});
    assert.equal(as('a'),'a');
    assert.equal(as('a','reader@example.com'),null);
    assert.equal(as('b'),null);
    data.lumina_explicitly_logged_out='true';
    assert.equal(as('a'),null);
});

const {restore,playlist,locate,clock}=require('../static/offline-audio.js');
const track=s=>({done:1,count:1,bytes:s*8000});
test('native playlists cross contiguous chapters with accurate chapter-relative positions',()=>{
    const tracks=[track(8.16),track(7.2),track(2.4),{...track(5),done:0},track(2)];
    const list=playlist(tracks,0);
    assert.deepEqual(list.map(t=>t.i),[0,1,2]);
    assert.deepEqual(locate(list,8.16),{i:1,seconds:0});
    assert.deepEqual(locate(list,3),{i:0,seconds:3});
    assert.equal(locate(list,17).i,2);
    assert.ok(Math.abs(locate(list,17).seconds-1.64)<1e-6);
    assert.deepEqual(playlist(tracks,1,60000).map(t=>t.i),[1]);
    assert.deepEqual(playlist(tracks,1,1).map(t=>t.i),[1]);
    assert.deepEqual(playlist(tracks,3),[]);
    assert.deepEqual(playlist(tracks,4).map(t=>t.i),[4]);
});
test('restore handles old checkpoints, end boundaries, damaged data and partial recordings',()=>{
    const tracks=[{...track(3),done:0},track(30),track(15)];
    const pos=(i,seconds)=>restore(tracks,JSON.stringify({i,seconds}));
    assert.deepEqual(pos(2,7.26),{i:2,seconds:7.26});
    assert.deepEqual(pos(1,30),{i:2,seconds:0});
    assert.deepEqual(pos(0,1),{i:1,seconds:0});
    assert.deepEqual(pos(8,-5),{i:1,seconds:0});
    assert.deepEqual(restore(tracks,'invalid'),{i:1,seconds:0});
    assert.equal(clock(3670.1),'1:01:10');
});
test('prefetch is bounded, commits in order and respects low data mode',async()=>{
    for (const width of [1,2]) {
        const {meta,pieces}=await create();
        let inFlight=0,peak=0,calls=0;
        const commits=[];
        await prepare(meta,pieces,null,async()=>{
            peak=Math.max(peak,++inFlight);
            await new Promise(resolve=>setTimeout(resolve,++calls===1?20:1));
            inFlight--;
            return blob;
        },(_,i,j)=>commits.push([i,j]),noop,new AbortController().signal,width);
        assert.equal(peak,width);
        assert.deepEqual(commits,[[0,0],[0,1],[1,0]]);
    }
});
test('a failed speculative request cannot skip a part or discard its predecessor',async()=>{
    const {meta,pieces}=await create();
    let calls=0;
    await assert.rejects(prepare(meta,pieces,null,async()=>{
        if (++calls===2) throw Error('unavailable');
        await new Promise(resolve=>setTimeout(resolve,8));
        return blob;
    },noop,noop,new AbortController().signal),/unavailable/);
    assert.deepEqual(meta.tracks.map(t=>t.done),[1,0]);
});

const {consume}=require('../static/audio-transfer.js');
test('native transfer keeps frames ordered across arbitrary network boundaries and keepalives',async()=>{
    const job={offset:2,total:4};
    const network=new ReadableStream({start(c){
        for (const bytes of [[0,0],[0,0,0,0,0],[3,1],[2,3,0,0,0,2,4,5]]) c.enqueue(Uint8Array.from(bytes));
        c.close();
    }});
    const results=[];
    await consume(job,network,async(j,data)=>{
        assert.equal(data.type,'audio/mpeg');
        results.push([j.offset++,...new Uint8Array(await data.arrayBuffer())]);
        return true;
    });
    assert.deepEqual(results,[[2,1,2,3],[3,4,5]]);
});
test('a short background stream does not advance over an incomplete part',async()=>{
    const job={offset:0,total:2};
    const stream=new Blob([Uint8Array.from([0,0,0,1,42,0,0,0,2,42])]).stream();
    await assert.rejects(consume(job,stream,async j=>{j.offset++;return true;}),/interrupted/);
    assert.equal(job.offset,1);
});

const {estimates,percent,duration}=require('../static/offline-audio.js');
test('progress never shows complete until the last part is durable',()=>{
    assert.equal(percent(999,1000),99);
    assert.equal(percent(1000,1000),100);
    assert.equal(percent(0,0),0);
    const job={stage:'transfer',offset:6,total:10,samples:3,msPerPart:3000,sampledAt:1000};
    const server={generated:10,total:10,eta:0};
    assert.deepEqual(estimates(job,server,2000,true),{server:'Complete',device:'About 15 sec left'});
    assert.equal(estimates({...job,offset:10},server,2000,false).device,'Ready offline');
    assert.equal(estimates(job,server,50000,true).device,'Estimating…');
    assert.equal(estimates(job,server,2000,false).device,'Waiting for internet');
    assert.equal(estimates({...job,native:'job'},server,2000,true).device,'Browser downloading…');
});
test('time estimates overlap server generation with transfer and suppress stalled predictions',()=>{
    const job={stage:'transfer',offset:5,total:20,samples:3,msPerPart:2000,sampledAt:1000};
    const server={generated:10,total:20,eta:40};
    assert.deepEqual(estimates(job,server,1500,true),{server:'About 40 sec left',device:'About 45 sec left'});
    assert.equal(estimates(job,{...server,retrying:1},1500,true).device,'Retrying…');
    assert.equal(estimates(job,null,1500,true).device,'Estimating…');
    assert.equal(duration(3690),'About 1 hr 2 min left');
    assert.equal(duration(null),'Estimating…');
});
test('incomplete and empty books cannot trigger a notification',async()=>{
    const {announce}=require('../static/audio-transfer.js');
    for (const tracks of [[],[track(3),{...track(2),done:0}],[{count:0,done:0,bytes:0}],[track(0)]])
        await announce({tracks});
});

const {notificationText,notificationOptions,sameVersion,opts}=require('../static/audio-transfer.js');
test('live notification distinguishes saved parts from server generation and omits stale ETAs',()=>{
    const job={stage:'transfer',offset:2,prior:2,total:8,samples:3,msPerPart:20000,sampledAt:1000};
    const stats={generated:6,total:8,eta:30};
    assert.equal(notificationText(job,stats,2000),'Saved 40% · Server 75% · About 2 min left');
    const generated={generated:8,total:8,eta:0};
    assert.equal(notificationText(job,generated,2000),'Saved 40% · Server 100% · About 2 min left');
    assert.equal(notificationText(job,generated,90000),'Saved 40% · Server 100% · Estimating time');
    assert.match(notificationText(job,null,90000),/Server ≥25% · Estimating/);
    assert.match(notificationText({...job,controlPending:true},stats),/Reconnecting/);
    assert.match(notificationText({...job,stage:'paused',controlPending:true},stats),/Paused on device/);
    assert.match(notificationText({...job,stage:'error'},stats),/Open Sonara to retry/);
});
test('notification controls carry a revision without exposing the transfer ticket',()=>{
    const job={stage:'transfer',ticket:'private-ticket',id:'a'.repeat(64),notice:'b'.repeat(32),
        revision:4,offset:1,total:8,owner:'private-owner'};
    const options=j=>notificationOptions(j,null,'https://example.test/books/');
    const active=options(job);
    assert.deepEqual(active.actions,[{action:'pause',title:'Pause'}]);
    assert.doesNotMatch(JSON.stringify(active),/private-/);
    const paused={...job,stage:'paused',revision:5};
    assert.equal(options(paused).tag,active.tag);
    assert.deepEqual(options(paused).actions,[{action:'resume',title:'Resume'}]);
    assert.equal(options(paused).data.revision,5);
    assert.equal(sameVersion(paused,job),false);
    assert.equal(sameVersion(job,{...job,ticket:'another'}),false);
    assert.equal(sameVersion(paused,{...paused}),true);
    assert.equal(JSON.parse(opts(paused,'pause').body).revision,5);
    assert.equal(JSON.parse(opts({...job,revision:6},'resume').body).revision,6);
    assert.equal(options({...job,stage:'error'}).actions,undefined);
});
