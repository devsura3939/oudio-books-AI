const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function setup(){
  const user={id:'owner'},writes=[];let revision=1,fail=false;
  const data={books:[{id:'row',slug:'book',user_id:'owner',title:'Book',language:'en',created_at:'2026-01-01',updated_at:'1',metadata:{dateAdded:'2026-01-01'}}],chapters:[{id:'c',book_id:'row',user_id:'owner',chapter_index:0,title:'One',text_content:'Hello world',word_count:2,status:'done',metadata:{studio_id:1,text_ka:null,estimated_duration_sec:null,extra:{}},updated_at:'1'}]};
  const client={auth:{signInWithPassword:async()=>({data:{user,session:{user}}})},rpc:async()=>({data:String(revision)}),from(table){
    let op='read',value,filters=[],one=false;
    const q={select(){return q;},eq(k,v){filters.push(r=>r[k]===v);return q;},in(k,v){filters.push(r=>v.includes(r[k]));return q;},gte(k,v){filters.push(r=>r[k]>=v);return q;},order(){return q;},range(){return q;},maybeSingle(){one=true;return q;},single(){one=true;return q;},update(v){op='update';value=v;return q;},insert(v){op='insert';value=v;return q;},upsert(v){op='upsert';value=v;return q;},delete(){op='delete';return q;},then(resolve,reject){return Promise.resolve().then(()=>{
      if(op==='read'){const found=data[table].filter(r=>filters.every(f=>f(r)));return {data:structuredClone(one?found[0]:found)};}
      if(fail&&table==='chapters')return {error:Error('interrupted upload')};
      writes.push({table,op,value:structuredClone(value)});revision++;
      if(op==='update')data[table].filter(r=>filters.every(f=>f(r))).forEach(r=>Object.assign(r,value,{updated_at:String(revision)}));
      if(op==='upsert')for(const row of value){const old=data[table].find(r=>r.book_id===row.book_id&&r.chapter_index===row.chapter_index);if(old)Object.assign(old,row,{updated_at:String(revision)});else data[table].push({...row,id:'new'+row.chapter_index,updated_at:String(revision),status:'pending'});}
      if(op==='delete')data[table]=data[table].filter(r=>!filters.every(f=>f(r)));
      return {data:null};
    }).then(resolve,reject);}};return q;
  }};
  const storage={length:0,getItem:()=>null,setItem(){},removeItem(){}};
  const window={location:new URL('https://example.test/'),supabase:{createClient:()=>client},EngbotLibrarySync:require('../static/library-sync.js')};
  vm.runInNewContext(fs.readFileSync('static/supabase-store.js','utf8'),{window,localStorage:storage,sessionStorage:storage,console,structuredClone,URL,URLSearchParams,Headers,Request,fetch});
  return {store:window.LuminaStore,data,writes,setFail:v=>fail=v,window,client};
}
test('Store saves only edited chapters and resets synthesis only when narration content changes',async()=>{
  const h=setup();await h.store.signIn('reader@example.test','password');
  let book=(await h.store.getAllBooks())[0];await h.store.saveBook(book);
  assert.equal(h.writes.filter(w=>w.table==='chapters').length,0);
  h.writes.length=0;book=(await h.store.getAllBooks())[0];await h.store.saveBook(book);
  assert.equal(h.writes.length,0);
  book.chapters[0].title='New heading';await h.store.saveBook(book);
  assert.equal(h.data.chapters[0].status,'done');h.writes.length=0;
  book.chapters[0].text='გამარჯობა';await h.store.saveBook(book);
  assert.equal(h.data.chapters[0].status,'pending');
  assert.equal(h.writes.filter(w=>w.table==='chapters').length,1);
});
test('Failed checkpoint remains retryable and shrinking a book removes only obsolete chapters',async()=>{
  const h=setup();await h.store.signIn('reader@example.test','password');
  const book=(await h.store.getAllBooks())[0];book.chapters.push({id:2,title:'Two',text:'Second chapter'});
  h.setFail(true);await assert.rejects(h.store.saveBook(book),/interrupted/);
  h.setFail(false);await h.store.saveBook(book);assert.equal(h.data.chapters.length,2);
  book.chapters.pop();await h.store.saveBook(book);assert.equal(h.data.chapters.length,1);
  assert.equal(h.data.chapters[0].text_content,'Hello world');
});

test('Cloud failure in getAllBooks falls back to persistent cache snapshot',async()=>{
  const h=setup();
  const cachedBooks=[
    {id:'b1',slug:'b1',user_id:'owner',title:'Book 1',language:'en',created_at:'2026-01-01',updated_at:'1',metadata:{dateAdded:'2026-01-01'}},
    {id:'b2',slug:'b2',user_id:'owner',title:'Book 2',language:'en',created_at:'2026-01-02',updated_at:'1',metadata:{dateAdded:'2026-01-02'}}
  ];
  const cachedChapters=[
    {id:'c1',book_id:'b1',user_id:'owner',chapter_index:0,title:'Chap 1',text_content:'Content 1',word_count:2,metadata:{studio_id:1}}
  ];
  const disk=new Map([['owner',{schema:1,owner:'owner',revision:'1',books:cachedBooks,chapters:cachedChapters}]]);
  h.window.EngbotLibrarySync.persistentStorage=()=>({
    get:async user=>disk.get(user),
    set:async(user,val)=>disk.set(user,val)
  });
  await h.store.signIn('reader@example.test','password');
  h.client.rpc=async()=>{throw new Error('exceed_egress_quota');};
  const books=await h.store.getAllBooks();
  assert.equal(books.length,2);
  assert.equal(books[0].title,'Book 1');
  assert.equal(books[1].title,'Book 2');
});

test('saveBook strips null bytes, lone surrogates, and control characters for postgres compatibility', async () => {
  const h = setup(); await h.store.signIn('reader@example.test', 'password');
  const book = (await h.store.getAllBooks())[0];
  book.title = 'Kurt Vonnegut\u0000 - Sirens of Titan\\u0000';
  book.chapters[0].title = 'Chapter 1\uD800 Lone Surrogate';
  book.chapters[0].text = 'Extracted text\u0000with null byte and\x0cpagebreak\x07bell';
  book.extra = { dirty_meta: 'raw\u0000data\\u0000' };

  await h.store.saveBook(book);

  const bookWrite = h.writes.find(w => w.table === 'books');
  assert.ok(bookWrite, 'book write must exist');
  assert.equal(bookWrite.value.title, 'Kurt Vonnegut - Sirens of Titan');
  assert.ok(!bookWrite.value.title.includes('\u0000'));
  assert.ok(!bookWrite.value.title.includes('\\u0000'));
  assert.equal(bookWrite.value.metadata.extra.dirty_meta, 'rawdata');

  const chapterWrite = h.writes.find(w => w.table === 'chapters');
  assert.ok(chapterWrite, 'chapter write must exist');
  const chapterRow = chapterWrite.value[0];
  assert.ok(chapterRow);
  assert.ok(!chapterRow.title.includes('\uD800'));
  assert.ok(!chapterRow.text_content.includes('\u0000'));
  assert.ok(!chapterRow.text_content.includes('\x07'));
  assert.ok(!chapterRow.text_content.includes('\x0c'));
  assert.ok(chapterRow.text_content.includes('\n'));
});

function setupAdvanced(opts = {}) {
  const user = { id: '2b4b9033-0000-4000-8000-000000000001' };
  const writes = [];
  const reads = [];
  let revision = '1';
  let session = opts.session !== undefined ? opts.session : { access_token: 'tok-valid', expires_at: Math.floor(Date.now() / 1000) + 3600, user };
  let refreshCount = 0;
  let nextId = 1;
  const data = opts.data || { books: [], chapters: [] };
  const failUpsertIfGt = opts.failUpsertIfGt || 0;
  const failDelete = opts.failDelete || false;
  let force401Once = Boolean(opts.force401Once);

  const client = {
    auth: {
      signInWithPassword: async () => ({ data: { user, session }, error: null }),
      getSession: async () => ({ data: { session }, error: null }),
      refreshSession: async () => {
        refreshCount++;
        if (opts.refreshFails) return { data: { session: null }, error: { message: 'Refresh token invalid', status: 401 } };
        session = { access_token: 'tok-refreshed-' + refreshCount, expires_at: Math.floor(Date.now() / 1000) + 3600, user };
        return { data: { session, user }, error: null };
      },
      getUser: async () => ({ data: { user: session ? user : null }, error: session ? null : { message: 'JWT expired', status: 401 } }),
    },
    rpc: async (name) => {
      if (force401Once) {
        force401Once = false;
        return { data: null, error: { message: 'JWT expired', code: 'PGRST301', status: 401 } };
      }
      if (opts.rpcOverride) return opts.rpcOverride(name);
      return { data: revision, error: null };
    },
    from(table) {
      let op = 'read', value, filters = [], one = false, rangeBounds = null, inIds = null, columns = '*';
      const q = {
        select(cols) { columns = cols || '*'; return q; },
        eq(k, v) { filters.push(r => r[k] === v); return q; },
        in(k, v) { inIds = { k, v: v.slice() }; filters.push(r => v.includes(r[k])); return q; },
        or(expr) {
          const parts = expr.split(',');
          filters.push(r => parts.some(p => {
            const m = p.match(/^([^.]+)\.eq\.(.+)$/);
            return m && String(r[m[1]]) === m[2];
          }));
          return q;
        },
        gte(k, v) { filters.push(r => r[k] >= v); return q; },
        order() { return q; },
        range(from, to) { rangeBounds = [from, to]; return q; },
        maybeSingle() { one = true; return q; },
        single() { one = true; return q; },
        update(v) { op = 'update'; value = v; return q; },
        insert(v) { op = 'insert'; value = v; return q; },
        upsert(v) { op = 'upsert'; value = v; return q; },
        delete() { op = 'delete'; return q; },
        then(resolve, reject) {
          return Promise.resolve().then(() => {
            if (op === 'read') {
              reads.push({ table, columns, inIds, rangeBounds });
              let found = data[table].filter(r => filters.every(f => f(r)));
              if (rangeBounds) found = found.slice(rangeBounds[0], rangeBounds[1] + 1);
              if (columns === 'id,updated_at') found = found.map(r => ({ id: r.id, updated_at: r.updated_at }));
              return { data: structuredClone(one ? (found[0] || null) : found), error: null };
            }
            if (op === 'delete' && failDelete && table === 'books') {
              return { data: null, error: Object.assign(new Error('502 Bad Gateway'), { status: 502 }) };
            }
            if (op === 'upsert' && table === 'chapters' && failUpsertIfGt > 0 && value.length > failUpsertIfGt) {
              return { data: null, error: Object.assign(new Error('413 Payload Too Large'), { status: 413 }) };
            }
            writes.push({ table, op, count: Array.isArray(value) ? value.length : 1, value: structuredClone(value) });
            revision = String(Number(revision) + 1);
            if (op === 'insert') {
              const inserted = { ...value, id: '00000000-0000-4000-8000-' + String(nextId++).padStart(12, '0'), created_at: '2026-01-01', updated_at: revision };
              data[table].push(inserted);
              return { data: one ? structuredClone(inserted) : [structuredClone(inserted)], error: null };
            }
            if (op === 'update') {
              data[table].filter(r => filters.every(f => f(r))).forEach(r => Object.assign(r, value, { updated_at: revision }));
            }
            if (op === 'upsert') {
              for (const row of value) {
                const old = data[table].find(r => r.book_id === row.book_id && r.chapter_index === row.chapter_index);
                if (old) Object.assign(old, row, { updated_at: revision });
                else data[table].push({ ...row, id: '11111111-1111-4111-8111-' + String(nextId++).padStart(12, '0'), updated_at: revision });
              }
            }
            if (op === 'delete') {
              data[table] = data[table].filter(r => !filters.every(f => f(r)));
            }
            return { data: null, error: null };
          }).then(resolve, reject);
        }
      };
      return q;
    }
  };

  const disk = new Map();
  const storage = { length: 0, getItem: () => null, setItem() {}, removeItem() {} };
  const libSync = require('../static/library-sync.js');
  const wrappedSync = {
    ...libSync,
    persistentStorage: () => ({
      get: async u => structuredClone(disk.get(u)),
      set: async (u, v) => disk.set(u, structuredClone(v)),
      remove: async u => disk.delete(u),
      clear: async () => disk.clear(),
    }),
  };
  const window = {
    location: new URL('https://example.test/'),
    supabase: { createClient: () => client },
    EngbotLibrarySync: wrappedSync,
  };
  vm.runInNewContext(fs.readFileSync('static/supabase-store.js', 'utf8'), {
    window, localStorage: storage, sessionStorage: storage, console: { info() {}, warn() {}, error() {}, log() {} },
    structuredClone, URL, URLSearchParams, Headers, Request, fetch,
  });
  return {
    store: window.LuminaStore,
    data,
    writes,
    reads,
    disk,
    user,
    client,
    getRefreshCount: () => refreshCount,
    setSession: s => { session = s; },
    bumpRevision: () => { revision = String(Number(revision) + 1); },
  };
}

test('Large 118-chapter book saveBook batches upserts <= 15 chapters and halves adaptively on 413', async () => {
  const h = setupAdvanced({ failUpsertIfGt: 6 });
  await h.store.signIn('reader@example.test', 'password');
  const bigBook = {
    id: 'origin-dan-brown',
    title: 'Origin',
    author: 'Dan Brown',
    chapters: Array.from({ length: 118 }, (_, i) => ({
      id: i + 1,
      title: `Chapter ${i + 1}`,
      text: `Origin chapter ${i + 1} content. `.repeat(40),
    })),
  };
  await h.store.saveBook(bigBook);
  assert.equal(h.data.chapters.length, 118, 'All 118 chapters must be saved');
  const chapWrites = h.writes.filter(w => w.table === 'chapters' && w.op === 'upsert');
  assert.ok(chapWrites.length >= Math.ceil(118 / 6), 'Must split into small batches after 413 halving');
  assert.ok(chapWrites.every(w => w.count <= 15), 'No chapter upsert batch may exceed 15 chapters');
});

test('Pagination past PostgREST 1000-row cap loads all 1,180 chapters across 10 books without truncation', async () => {
  const uid = '2b4b9033-0000-4000-8000-000000000001';
  const books = Array.from({ length: 10 }, (_, bi) => ({
    id: `00000000-0000-4000-8000-${String(bi + 1).padStart(12, '0')}`,
    slug: `book-${bi + 1}`,
    user_id: uid,
    title: `Book ${bi + 1}`,
    language: 'en',
    created_at: `2026-01-${String(bi + 1).padStart(2, '0')}`,
    updated_at: '1',
    metadata: {},
  }));
  const chapters = [];
  for (let bi = 0; bi < 10; bi++) {
    for (let ci = 0; ci < 118; ci++) {
      const idx = bi * 118 + ci;
      chapters.push({
        id: `10000000-0000-4000-8000-${String(idx + 1).padStart(12, '0')}`,
        book_id: books[bi].id,
        user_id: uid,
        chapter_index: ci,
        title: `Ch ${ci + 1}`,
        text_content: `Text ${idx}`,
        word_count: 2,
        metadata: { studio_id: ci + 1 },
        updated_at: '1',
      });
    }
  }
  const h = setupAdvanced({ data: { books, chapters } });
  await h.store.signIn('reader@example.test', 'password');
  const loaded = await h.store.getAllBooks();
  assert.equal(loaded.length, 10);
  const totalChapters = loaded.reduce((sum, b) => sum + b.chapters.length, 0);
  assert.equal(totalChapters, 1180, 'All 1,180 chapters (> 1000 PostgREST cap) must load cleanly');
  const inReads = h.reads.filter(r => r.table === 'chapters' && r.inIds);
  assert.ok(inReads.length > 0 && inReads.every(r => r.inIds.v.length <= 15), 'Every chapter in.(...) request must be <= 15 UUIDs');
});

test('deleteBook removes book + chapters, evicts IndexedDB cache, surfaces DB errors, and reconciles last-book deletion', async () => {
  const uid = '2b4b9033-0000-4000-8000-000000000001';
  const bookId = '00000000-0000-4000-8000-000000000099';
  const h = setupAdvanced({
    data: {
      books: [{ id: bookId, slug: 'nexus', user_id: uid, title: 'Nexus', language: 'en', created_at: '2026-01-01', updated_at: '1', metadata: {} }],
      chapters: [{ id: '10000000-0000-4000-8000-000000000099', book_id: bookId, user_id: uid, chapter_index: 0, title: 'Ch 1', text_content: 'Nexus text', word_count: 2, metadata: { studio_id: 1 }, updated_at: '1' }],
    },
  });
  await h.store.signIn('reader@example.test', 'password');
  assert.equal((await h.store.getAllBooks()).length, 1);
  await new Promise(r => setTimeout(r, 15));
  assert.equal(h.disk.get(uid).books.length, 1);

  await h.store.deleteBook('nexus');
  assert.equal(h.data.books.length, 0, 'Book row deleted in Supabase');
  assert.equal(h.data.chapters.length, 0, 'Chapter rows deleted in Supabase');
  assert.equal(h.disk.has(uid), false, 'Deleted last book must be evicted from EngbotLibraryRevisions');

  // Verify DB delete failure throws instead of silently returning true
  const hFail = setupAdvanced({
    failDelete: true,
    data: {
      books: [{ id: bookId, slug: 'nexus', user_id: uid, title: 'Nexus', language: 'en', created_at: '2026-01-01', updated_at: '1', metadata: {} }],
      chapters: [],
    },
  });
  await hFail.store.signIn('reader@example.test', 'password');
  await assert.rejects(hFail.store.deleteBook('nexus'), /502/);
  assert.ok(hFail.store.lastSyncError && hFail.store.lastSyncError.status === 502);
});

test('Auth errors are never treated as an empty cloud library and expired JWT auto-refreshes once', async () => {
  const uid = '2b4b9033-0000-4000-8000-000000000001';
  const bookRow = { id: '00000000-0000-4000-8000-000000000010', slug: 'origin', user_id: uid, title: 'Origin', language: 'en', created_at: '2026-01-01', updated_at: '1', metadata: {} };

  // 1. Missing/expired session with refresh failure MUST throw auth error (NEVER return [])
  const hExpired = setupAdvanced({ session: null, refreshFails: true, data: { books: [bookRow], chapters: [] } });
  hExpired.store.setUserId(uid);
  // Ensure client is instantiated
  hExpired.store.getClient();
  await assert.rejects(
    hExpired.store.getAllBooks(),
    err => err && err.isAuthError === true
  );
  assert.equal(hExpired.store.getSyncStatus().isAuthError, true);

  // 2. Expired token returning 401 PGRST301 auto-refreshes once and succeeds
  const hRefresh = setupAdvanced({ force401Once: true, data: { books: [bookRow], chapters: [] } });
  await hRefresh.store.signIn('reader@example.test', 'password');
  const books = await hRefresh.store.getAllBooks();
  assert.equal(books.length, 1);
  assert.equal(books[0].title, 'Origin');
  assert.equal(hRefresh.getRefreshCount(), 1, 'Expired JWT must trigger one automatic refreshSession() retry');
  assert.equal(hRefresh.store.lastSyncError, null);
  assert.equal(hRefresh.store.getSyncStatus().ok, true);
});

test('Null revision RPC response falls back to manifest reconciliation instead of comparing "null" === "null"', async () => {
  const uid = '2b4b9033-0000-4000-8000-000000000001';
  const h = setupAdvanced({
    rpcOverride: async () => ({ data: null, error: null }),
    data: {
      books: [{ id: '00000000-0000-4000-8000-000000000005', slug: 'b5', user_id: uid, title: 'Book 5', language: 'en', created_at: '2026-01-01', updated_at: '1', metadata: {} }],
      chapters: [],
    },
  });
  await h.store.signIn('reader@example.test', 'password');
  assert.equal((await h.store.getAllBooks()).length, 1);
  // Delete remotely while RPC still returns null
  h.data.books = [];
  const afterRemoteDelete = await h.store.getAllBooks();
  assert.equal(afterRemoteDelete.length, 0, 'Null revision must never freeze on stale cached snapshot');
});
