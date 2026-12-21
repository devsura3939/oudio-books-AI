const {test}=require('node:test');
const assert=require('node:assert/strict');
const {create,changedRows}=require('../static/library-sync.js');

test('Stable account revision avoids every manifest and full-content request',async()=>{
  let revision='1',reads=0;
  const rows={books:[{id:'b',updated_at:'1'}],chapters:[]};
  const sync=create({owner:()=> 'a',getRevision:async()=>revision,load:async table=>{reads++;return rows[table];}});
  await sync.read();reads=0;
  await sync.read();assert.equal(reads,0);
  revision='2';rows.books=[];
  assert.deepEqual(await sync.read(),{books:[],chapters:[]});
  assert.equal(sync.takeDeletedBooks()[0].id,'b');
  assert.equal(sync.takeDeletedBooks().length,0);
});
test('Events and local writes invalidate a matching revision',async()=>{
  let reads=0;
  const sync=create({owner:()=> 'a',getRevision:async()=> '1',load:async()=>{reads++;return [];}});
  await sync.read();sync.invalidate();await sync.read();assert.equal(reads,4);
});
test('Event arriving during a snapshot is reconciled by the next read',async()=>{
  let reads=0,sync;
  sync=create({owner:()=> 'a',getRevision:async()=> '1',load:async()=>{reads++;if(reads===2)sync.invalidate();return [];}});
  await sync.read();await sync.read();assert.equal(reads,4);
});
test('Missing revision RPC retains manifest fallback; other read errors preserve cache',async()=>{
  let reads=0,fail=false;
  const sync=create({owner:()=> 'a',getRevision:async()=>{if(fail)throw Error('offline');return null;},load:async()=>{reads++;return [];}});
  await sync.read();await sync.read();assert.equal(reads,4);
  fail=true;await assert.rejects(sync.read(),/offline/);
  fail=false;await sync.read();assert.equal(reads,6);
});
test('Delta saves ignore property order and server-owned fields, include real edits and additions',()=>{
  const old=[{chapter_index:0,title:'One',text_content:'Hello',metadata:{b:2,a:1},status:'done',updated_at:'now'}];
  const unchanged={chapter_index:0,title:'One',text_content:'Hello',metadata:{a:1,b:2}};
  assert.deepEqual(changedRows([unchanged],old,'chapter_index'),[]);
  const edit={...unchanged,text_content:'გამარჯობა'};
  const added={...unchanged,chapter_index:1};
  assert.deepEqual(changedRows([edit,added],old,'chapter_index'),[edit,added]);
});

function durableFixture() {
  const disk = new Map(), calls=[];
  let revision='1',owner='alice';
  const rows={books:[{id:'b',user_id:'alice',updated_at:'1'}],chapters:[{id:'c',book_id:'b',user_id:'alice',updated_at:'1',text_content:'ქართული ტექსტი'}]};
  const storage={get:async user=>structuredClone(disk.get(user)),set:async(user,value)=>disk.set(user,structuredClone(value))};
  const options={owner:()=>owner,storage,getRevision:async()=>revision,load:async(table,columns,ids,user)=>{
    calls.push({table,columns,ids});
    return structuredClone(rows[table].filter(row=>row.user_id===user&&(!ids||ids.includes(row.id))));
  }};
  return {disk,calls,rows,options,setRevision:value=>revision=value,setOwner:value=>owner=value};
}

test('Reload validates persisted account revision without downloading any chapters',async()=>{
  const h=durableFixture();await create(h.options).read();h.calls.length=0;
  const result=await create(h.options).read();
  assert.equal(result.chapters[0].text_content,'ქართული ტექსტი');assert.equal(h.calls.length,0);
});

test('Reload after remote edits downloads only changed chapters and reconciles deleted books',async()=>{
  const h=durableFixture();await create(h.options).read();h.calls.length=0;
  h.setRevision('2');h.rows.chapters[0].updated_at='2';h.rows.chapters[0].text_content='Updated';
  assert.equal((await create(h.options).read()).chapters[0].text_content,'Updated');
  assert.deepEqual(h.calls.filter(call=>call.columns==='*').map(call=>call.table),['chapters']);
  h.setRevision('3');h.rows.books=[];h.rows.chapters=[];
  const reopened=create(h.options);assert.deepEqual(await reopened.read(),{books:[],chapters:[]});
  assert.equal(reopened.takeDeletedBooks()[0].id,'b');
});

test('Persisted caches cannot cross accounts; malformed and unavailable caches recover from cloud',async()=>{
  const h=durableFixture();await create(h.options).read();h.setOwner('bob');
  h.disk.set('bob',h.disk.get('alice'));
  assert.deepEqual(await create(h.options).read(),{books:[],chapters:[]});
  h.setOwner('alice');h.disk.get('alice').chapters[0].user_id='bob';h.calls.length=0;
  assert.equal((await create(h.options).read()).chapters[0].user_id,'alice');assert.ok(h.calls.length>0);
  const badStorage={get:async()=>{throw Error('blocked');},set:async()=>{throw Error('quota');}};
  assert.equal((await create({...h.options,storage:badStorage}).read()).books.length,1);
});

test('Hydration does not hide a reconnect and an account switch discards a pending cache read',async()=>{
  const h=durableFixture();await create(h.options).read();h.calls.length=0;
  let release;const wait=new Promise(resolve=>release=resolve);
  const storage={...h.options.storage,get:async user=>{await wait;return h.options.storage.get(user);}};
  const sync=create({...h.options,storage});const pending=sync.read();sync.invalidate();release();await pending;
  assert.equal(h.calls.filter(call=>call.columns==='id,updated_at').length,2);
  let releaseAgain;const secondWait=new Promise(resolve=>releaseAgain=resolve);
  const switched=create({...h.options,storage:{...storage,get:async user=>{await secondWait;return h.options.storage.get(user);}}});
  const second=switched.read();h.setOwner('bob');releaseAgain();assert.deepEqual(await second,{books:[],chapters:[]});
});

test('Offline or missing revision never treats a disk snapshot as current cloud content',async()=>{
  const h=durableFixture();await create(h.options).read();h.calls.length=0;
  await assert.rejects(create({...h.options,getRevision:async()=>{throw Error('offline');}}).read(),/offline/);
  await create({...h.options,getRevision:async()=>null}).read();
  assert.equal(h.calls.filter(call=>call.columns==='id,updated_at').length,2);
});

test('IndexedDB QuotaExceededError fails silently without breaking sync and evicts stale cached snapshot',async()=>{
  const h=durableFixture();
  const disk=new Map();
  let removedUsers=[];
  let cleared=false;
  const staleSnap={schema:1,owner:'alice',revision:'0',books:[{id:'old',user_id:'alice',updated_at:'0'}],chapters:[]};
  disk.set('alice',staleSnap);
  const quotaStorage={
    get:async user=>structuredClone(disk.get(user)),
    set:async()=>{const err=new Error('The quota has been exceeded.');err.name='QuotaExceededError';throw err;},
    remove:async user=>{removedUsers.push(user);disk.delete(user);},
    clear:async()=>{cleared=true;disk.clear();}
  };
  const sync=create({...h.options,storage:quotaStorage});
  const res=await sync.read();
  assert.equal(res.books.length,1);
  assert.equal(res.books[0].id,'b');
  await new Promise(r=>setTimeout(r,20));
  assert.ok(cleared||removedUsers.includes('alice'),'Stale snapshot must be evicted when QuotaExceededError occurs');
  assert.equal(disk.has('alice'),false,'Stale pre-mutation snapshot must not remain in IndexedDB');
});

test('Oversized snapshot skips IndexedDB caching and evicts stale entry cleanly',async()=>{
  const h=durableFixture();
  const disk=new Map([['alice',{schema:1,owner:'alice',revision:'0',books:[{id:'old',user_id:'alice',updated_at:'0'}],chapters:[]}]]);
  let setCalls=0;
  const storage={
    get:async user=>structuredClone(disk.get(user)),
    set:async(user,val)=>{setCalls++;disk.set(user,structuredClone(val));},
    remove:async user=>{disk.delete(user);}
  };
  h.rows.chapters[0].text_content='A'.repeat(20000);
  const sync=create({...h.options,storage,maxCacheBytes:4096});
  const res=await sync.read();
  assert.equal(res.chapters[0].text_content.length,20000);
  await new Promise(r=>setTimeout(r,20));
  assert.equal(setCalls,0,'Oversized snapshot must skip storage.set');
  assert.equal(disk.has('alice'),false,'Stale entry must be removed when snapshot exceeds mobile cache cap');
});

test('evictBook removes deleted book + chapters from memory and persistent cache immediately',async()=>{
  const h=durableFixture();
  h.rows.books.push({id:'b2',slug:'nexus',user_id:'alice',updated_at:'1'});
  h.rows.chapters.push({id:'c2',book_id:'b2',user_id:'alice',updated_at:'1',text_content:'Nexus text'});
  const storage={
    get:async user=>structuredClone(h.disk.get(user)),
    set:async(user,value)=>h.disk.set(user,structuredClone(value)),
    remove:async user=>h.disk.delete(user),
  };
  const sync=create({...h.options,storage});
  const initial=await sync.read();
  assert.equal(initial.books.length,2);
  await new Promise(r=>setTimeout(r,15));
  await sync.evictBook('nexus','b2');
  const cached=h.disk.get('alice');
  assert.ok(cached,'Remaining valid book stays cached');
  assert.equal(cached.revision,null,'Eviction resets cached revision to null to force next server check');
  assert.equal(cached.books.some(b=>b.id==='b2'),false,'Deleted book must be absent from IndexedDB cache');
  assert.equal(cached.chapters.some(c=>c.book_id==='b2'),false,'Deleted book chapters must be absent from IndexedDB cache');
});

test('forceRefresh bypasses matching revision and incomplete cached book self-heals',async()=>{
  const h=durableFixture();
  const sync=create(h.options);
  await sync.read();
  h.calls.length=0;
  await sync.read();
  assert.equal(h.calls.length,0,'Normal read reuses matching revision');
  await sync.read({forceRefresh:true});
  assert.equal(h.calls.filter(c=>c.columns==='id,updated_at').length,2,'forceRefresh must re-fetch manifests');

  // Corrupt cached snapshot where book says total_chapters=118 but 0 chapters cached
  h.disk.set('alice',{
    schema:1,owner:'alice',revision:'1',
    books:[{id:'b',user_id:'alice',updated_at:'1',total_chapters:118}],
    chapters:[]
  });
  h.calls.length=0;
  const healed=await create(h.options).read();
  assert.equal(healed.chapters.length,1,'Incomplete cached book must trigger reconciliation and recover chapters');
  assert.ok(h.calls.length>0);
});
