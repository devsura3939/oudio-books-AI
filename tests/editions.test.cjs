const {test} = require('node:test');
const assert = require('node:assert/strict');
const library = require('../static/editions.js');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../static/app.js'),'utf8');
const privateBook = i => ({id:'sample'+i,title:'Sample',author:'Tester',lang:'en',bookmarks:['note'],
    chapters:[{title:'Start',text:'The first.',text_ka:'პირველი.',metadata:{private:true}}]});

test('A 200-file queue is sequential, isolates per-file failure, and resumes at a file boundary', async()=>{
    const files = Array.from({length:200},(_,i)=>i);
    let active = 0, added = 0;
    const read = async i => {
        assert.equal(active++,0);
        await Promise.resolve();
        active--;
        if(i===92) throw Error('bad PDF');
        return {id:i};
    };
    const retry = await library.importBatch(files,read,(file,result,err)=>{
        if(file===92) assert.equal(err.message,'bad PDF');
        else {assert.equal(result.id,file);added++;}
    },()=>false);
    assert.deepEqual(retry,[92]);
    assert.equal(added,199);
    let stop = false;
    assert.deepEqual(await library.importBatch(files,read,()=>{stop=true;},()=>stop),files.slice(1));
    await assert.rejects(library.importBatch([...files,200],read,()=>{},()=>false),/200/);
});

test('A single failed stage never publishes a subset. Originals and translated siblings stay separate.', async()=>{
    const items = Array.from({length:200},(_,i)=>({book:privateBook(i)}));
    items[1] = {book:{...privateBook('0_ka'),lang:'ka',isTranslatedEdition:true,chapters:[{title:'თავი',text:'პირველი.'}]}};
    const sent = [];
    const send = async (path,data) => {sent.push([path,data]);return {version:data.source};};
    await library.publishBatch(items,send,()=>{});
    assert.equal(sent.length,201);
    assert.equal(sent.at(-1)[0],'publish');
    assert.equal(sent.at(-1)[1].ids.length,200);
    assert.deepEqual(sent[0][1].chapters,[{title:'Start',text:'The first.'}]);
    assert.equal(sent[0][1].bookmarks,undefined);
    assert.equal(sent[1][1].language,'ka');
    assert.equal(sent[1][1].chapters[0].text,'პირველი.');
    const copy = library.readerCopy({...sent[1][1],id:'abc'},'reader');
    assert.equal(copy.user_id,'reader');
    assert.equal(copy.chapters[0].text_ka,'პირველი.');
    assert.throws(()=>library.snapshot(copy),/private/);
    let publishes=0;
    await assert.rejects(library.publishBatch(items, async (path,data)=>{
        if(path==='publish') publishes++;
        if(data.source==='sample198') throw Error('offline');
        return {version:data.source};
    },()=>{}), /offline/);
    assert.equal(publishes,0);
});

test('Text, EPUB and PDF imports reuse the app parser, without autoplay, and preserve language',async()=>{
    const saves = [];
    let closed = false;
    const ctx = {
        isCurrentUserAdmin:()=>true,DOM:{},document:{getElementById:()=>null},console,
        window:{EditionLibrary:library,EngbotUI:{nextPaint:async()=>{}},EngbotBookStructure:require('../static/book-structure.js')},
        EngbotCore:require('../static/engine-core.js'), cleanBookTitle:x=>x,generateDynamicStudioCover:()=>'',usingCloud:true,
        clearBookTombstone:()=>{},saveBookToDB:async b=>saves.push(b),
        renderPdfPageAsCover:async()=>'',detectBookStructure:(...args)=>ctx.window.EngbotBookStructure.structure(...args),
        pdfPageLines:()=> 'A long paragraph for a sample page. '.repeat(80),
        pdfjsLib:{getDocument:()=>({promise:Promise.resolve({numPages:1,getPage:async()=>({getTextContent:async()=>({}),cleanup(){}}),
            getMetadata:async()=>({info:{Title:'Sample'}}),getOutline:async()=>[],destroy:async()=>{closed=true;}})})},
    };
    vm.runInNewContext(source.slice(source.indexOf('async function handleFileUpload('), source.indexOf('function pdfPageLines(')),ctx);
    const opts={id:'one',uid:'test',check(){},progress(){}};
    await ctx.handleFileUpload({name:'sample.txt',text:async()=>'Первая глава. Тихая ночь.'},opts);
    await ctx.handleFileUpload({name:'test.epub'},{...opts,id:'two',epub:{language:'ka-GE',chapters:[{title:'თავი',text:'გაზაფხული.'}]}});
    await ctx.handleFileUpload({name:'test.pdf',arrayBuffer:async()=>new ArrayBuffer(1)},{...opts,id:'three'});
    assert.deepEqual(saves.map(b=>b.lang),['ru','ka','en']);
    assert.ok(closed);
    assert.equal(saves[1].chapters[0].text_ka,'გაზაფხული.');
    assert.equal(saves[0].user_id,'test');
    await assert.rejects(ctx.handleFileUpload({name:'empty.txt',text:async()=>''},opts),/Missing chapter text/);
    ctx.isCurrentUserAdmin=()=>false;
    await assert.rejects(ctx.handleFileUpload({name:'x.txt'},opts),/Administrator/);
});
