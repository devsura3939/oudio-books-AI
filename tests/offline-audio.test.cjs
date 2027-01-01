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
