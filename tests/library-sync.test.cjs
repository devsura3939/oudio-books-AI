const {test}=require('node:test'),assert=require('node:assert/strict');
const {create}=require('../static/library-sync.js');
function setup() {
    let owner='alice';const calls=[];
    const rows={books:[{id:'book',user_id:'alice',updated_at:'1',title:'Original'}],chapters:[{id:'chapter',book_id:'book',user_id:'alice',updated_at:'1',text_content:'Original text'}]};
    let fail=false;
    const sync=create({owner:()=>owner,load:async(table,columns,ids,user)=>{
        calls.push({table,columns,ids,user});if(fail)throw Error('offline');
        return rows[table].filter(r=>r.user_id===user&&(!ids||ids.includes(r.id))).map(r=>columns==='*'?structuredClone(r):{id:r.id,updated_at:r.updated_at});
    }});
    return {sync,rows,calls,setOwner:v=>owner=v,setFail:v=>fail=v};
}
test('Unchanged libraries poll revisions without downloading book or chapter content',async()=>{
    const h=setup();await h.sync.read();h.calls.length=0;
    const read=await h.sync.read();assert.equal(read.chapters[0].text_content,'Original text');
    assert.equal(h.calls.length,2);assert.ok(h.calls.every(c=>c.columns==='id,updated_at'));
});
test('One changed chapter downloads only that row and preserves all untouched contents',async()=>{
    const h=setup();await h.sync.read();h.calls.length=0;
    h.rows.chapters[0].updated_at='2';h.rows.chapters[0].text_content='Translated';
    const result=await h.sync.read();assert.equal(result.chapters[0].text_content,'Translated');
    const fetched=h.calls.filter(c=>c.columns==='*');assert.equal(fetched.length,1);assert.deepEqual(fetched[0].ids,['chapter']);
});
test('Adds and deletions reconcile without resurrecting removed books or chapters',async()=>{
    const h=setup();await h.sync.read();h.rows.books=[];h.rows.chapters=[];
    assert.deepEqual(await h.sync.read(),{books:[],chapters:[]});
    h.rows.books.push({id:'new',user_id:'alice',updated_at:'2'});
    assert.equal((await h.sync.read()).books[0].id,'new');
});
test('Account switches and consumer edits cannot leak or poison the revision cache',async()=>{
    const h=setup();const first=await h.sync.read();first.chapters[0].text_content='Local unsaved edit';
    assert.equal((await h.sync.read()).chapters[0].text_content,'Original text');
    h.setOwner('bob');assert.deepEqual(await h.sync.read(),{books:[],chapters:[]});
    h.setOwner('alice');assert.equal((await h.sync.read()).books.length,1);
});
test('Failed reads do not mark missing content as synchronized',async()=>{
    const h=setup();h.setFail(true);await assert.rejects(h.sync.read(),/offline/);h.setFail(false);
    assert.equal((await h.sync.read()).chapters.length,1);
});
test('Large manifests fetch content in bounded batches without dropping later records',async()=>{
    const h=setup();h.rows.chapters=Array.from({length:1205},(_,i)=>({id:'c'+i,book_id:'book',user_id:'alice',updated_at:'1'}));
    assert.equal((await h.sync.read()).chapters.length,1205);
    assert.ok(h.calls.filter(c=>c.ids).every(c=>c.ids.length<=20));
    assert.ok(h.calls.filter(c=>c.ids).every(c=>c.ids.length<=15));
});
test('118-chapter Origin-scale book batches strictly <= 15 UUIDs per in.(...) request',async()=>{
    const h=setup();
    const uuids=Array.from({length:118},(_,i)=>`00000000-0000-4000-8000-${String(i).padStart(12,'0')}`);
    h.rows.chapters=uuids.map((id,i)=>({id,book_id:'book',user_id:'alice',updated_at:'1',chapter_index:i,text_content:'Origin chapter '+i}));
    const res=await h.sync.read();
    assert.equal(res.chapters.length,118);
    const idBatches=h.calls.filter(c=>c.table==='chapters'&&Array.isArray(c.ids));
    assert.equal(idBatches.length,Math.ceil(118/15));
    assert.ok(idBatches.every(c=>c.ids.length<=15),'Every in.(...) batch must be <= 15 UUIDs');
});
test('Adaptive batch halving retries 502/414/413/timeout down to smaller chunks without dropping chapters',async()=>{
    const chapters=Array.from({length:30},(_,i)=>({id:'ch-'+i,book_id:'b1',user_id:'alice',updated_at:'1',text_content:'Text '+i}));
    const books=[{id:'b1',user_id:'alice',updated_at:'1',title:'Origin'}];
    const attemptedSizes=[];
    const sync=create({
        owner:()=>'alice',
        load:async(table,columns,ids)=>{
            if(table==='books') return columns==='*'?structuredClone(books):books.map(r=>({id:r.id,updated_at:r.updated_at}));
            if(!ids) return chapters.map(r=>({id:r.id,updated_at:r.updated_at}));
            attemptedSizes.push(ids.length);
            if(ids.length>4){
                const err=new Error('502 Bad Gateway: upstream sent too big header');
                err.status=502;
                throw err;
            }
            return structuredClone(chapters.filter(c=>ids.includes(c.id)));
        }
    });
    const res=await sync.read();
    assert.equal(res.chapters.length,30,'All 30 chapters must succeed after adaptive halving');
    assert.ok(attemptedSizes.includes(15),'First attempt starts at default batch size 15');
    assert.ok(attemptedSizes.some(n=>n<=4),'Must halve batch size until requests succeed');
});
test('Adaptive halving retries 414 URI Too Long down to single row and fails fast on 401 auth errors',async()=>{
    const chapters=Array.from({length:6},(_,i)=>({id:'ch-'+i,book_id:'b1',user_id:'alice',updated_at:'1'}));
    const books=[{id:'b1',user_id:'alice',updated_at:'1'}];
    const uriAttempts=[];
    const sync414=create({
        owner:()=>'alice',
        load:async(table,columns,ids)=>{
            if(table==='books') return columns==='*'?structuredClone(books):books.map(r=>({id:r.id,updated_at:r.updated_at}));
            if(!ids) return chapters.map(r=>({id:r.id,updated_at:r.updated_at}));
            uriAttempts.push(ids.length);
            if(ids.length>1){const e=new Error('414 Request-URI Too Large');e.status=414;throw e;}
            return structuredClone(chapters.filter(c=>ids.includes(c.id)));
        }
    });
    assert.equal((await sync414.read()).chapters.length,6);
    assert.ok(uriAttempts.includes(1));

    let authCalls=0;
    const sync401=create({
        owner:()=>'alice',
        load:async(table,columns,ids)=>{
            if(table==='books') return columns==='*'?structuredClone(books):books.map(r=>({id:r.id,updated_at:r.updated_at}));
            if(!ids) return chapters.map(r=>({id:r.id,updated_at:r.updated_at}));
            authCalls++;
            const e=new Error('JWT expired');e.status=401;e.code='PGRST301';throw e;
        }
    });
    await assert.rejects(sync401.read(),/JWT expired/);
    assert.equal(authCalls,1,'Auth 401 error must fail fast without adaptive batch halving');
});
test('Changing account while loading discards the previous account response',async()=>{
    let owner='alice',release;const wait=new Promise(r=>release=r);
    const sync=create({owner:()=>owner,load:async(table,columns)=>{await wait;return table==='books'?[{id:'private',updated_at:'1'}]:[];}});
    const result=sync.read();owner='bob';release();assert.deepEqual(await result,{books:[],chapters:[]});
});
