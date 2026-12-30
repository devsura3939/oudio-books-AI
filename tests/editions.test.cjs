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

test('Preflight rejects impossible files before reading, and samples the body across a book',()=>{
    assert.match(library.fileProblem({name:'bad.zip',size:1}),/Unsupported/);
    assert.match(library.fileProblem({name:'empty.PDF',size:0}),/Empty/);
    assert.match(library.fileProblem({name:'big.txt',size:104857601}),/100 MB/);
    assert.equal(library.fileProblem({name:'good.EPUB',size:10}),'');
    const pages = Array.from({length:200},(_,i)=>({text:(i<15?'Contents and rights. ':'გაზაფხული დადგა. ').repeat(1000)}));
    assert.ok(library.sampleText(pages).length < 15000);
    assert.equal(library.language('',pages),'ka');
    assert.equal(library.language('RU-ru',pages),'ru');
    assert.equal(library.language('','Introduction '.repeat(1400)+'Зимняя ночь. '.repeat(8000)),'ru');
    assert.equal(library.language('','日本語です。'),'ja');
});

test('Markdown metadata, multilingual headings, and long text are preserved for narration',()=>{
    const parser = require('../static/book-structure.js');
    const doc = parser.textDocument('---\r\ntitle: "White nights"\r\nauthor: Author\r\nlang: ru\r\n---\r\n## Глава 1\r\nНочь.\r\n## Глава 2\r\nУтро.',true);
    assert.equal(doc.title,'White nights');
    assert.equal(doc.author,'Author');
    assert.equal(doc.language,'ru');
    const blocks = parser.textChapters(doc.text,true,doc.language,doc.title);
    assert.deepEqual(blocks.map(c=>c.title),['Глава 1','Глава 2']);
    assert.equal(blocks[1].text,'Утро.');
    assert.equal(parser.needsOcr('Глава первая'),false);
    const full = 'წიგნი მაგიდაზე დევს. '.repeat(6000).trim();
    const chunks = parser.textChapters(full,false,'ka','წიგნი');
    assert.ok(chunks.every(c=>c.text.length<=18000 && c.text_ka === c.text));
    assert.equal(chunks.map(c=>c.text).join(' '),full);
});

test('Consecutive title and chapter headings do not create an empty audiobook chapter',()=>{
    const {textChapters} = require('../static/book-structure.js');
    const blocks = textChapters('# Story 1\n\n## Chapter 1\n\nThe door opened.',true,'en','Story 1');
    assert.equal(blocks.length,1);
    assert.equal(blocks[0].title,'Chapter 1');
    assert.equal(blocks[0].text,'The door opened.');
});

test('Batch failures reach the queue intact even while a standalone upload is pending',async()=>{
    const code = fs.readFileSync(require.resolve('../static/studio-ui.js'),'utf8');
    const window = {addEventListener(){},handleFileUpload:async(name,batch)=>{
        if(batch) throw Error('Damaged text in '+name);
        return name;
    }};
    const document = {readyState:'loading',getElementById:()=>null,addEventListener(){},querySelectorAll:()=>[]};
    vm.runInNewContext(code,{globalThis:window,window,document,setTimeout,clearTimeout});
    window.EngbotUI.install();
    const standalone = window.handleFileUpload('first');
    await assert.rejects(window.handleFileUpload('second',{check(){}}),/Damaged text in second/);
    assert.equal(await standalone,'first');
});

test('Russian PDF OCR requests Cyrillic and flags low-confidence or wrong-script pages',async()=>{
    const scanner = fs.readFileSync(require.resolve('../static/scanner.js'),'utf8');
    const ctx = {state:{},URL:{createObjectURL:()=>'',revokeObjectURL(){}},
        ocrLocal:async(blob,lang)=>{assert.equal(lang,'rus');return blob;}};
    vm.runInNewContext(scanner.slice(scanner.indexOf('  async function transcribeBlob('),
        scanner.indexOf('  async function searchVisualPages(')),ctx);
    const result = await ctx.transcribeBlob({text:'Глава первая',confidence:89},'rus');
    assert.equal(result.text,'Глава первая');
    assert.equal(result.warning,'');
    for (const sample of [{text:'not Cyrillic',confidence:96},{text:'Глава',confidence:25}]) {
        assert.match((await ctx.transcribeBlob(sample,'rus')).warning,/Russian OCR/);
    }
    assert.equal(ctx.state.running,false);
});

test('Russian device fallback keeps numbers, Cyrillic and locale when the network voice fails',()=>{
    const voices = [{lang:'en-GB'},{lang:'ru-RU'}];
    const ctx = {currentBook:{lang:'ru'},currentSpeechToken:0,stopCurrentSpeechAudio(){},
        currentGlobalSpeed:1,currentPitch:1,isAudioMuted:false,currentAudioVolume:1,
        startBackgroundKeepAlive(){},requestScreenWakeLock(){},updateMediaSession(){},updatePlayerUIState(){},
        SpeechSynthesisUtterance:class {},window:{EditionLibrary:library,speechSynthesis:{getVoices:()=>voices,speak(){}}}};
    const start = source.indexOf('function speakStandardSentence(');
    vm.runInNewContext(source.slice(start,source.indexOf('\n}',start)+2),ctx);
    ctx.speakStandardSentence('Глава 12.','en');
    assert.equal(ctx.window._activeUtterance.voice,voices[1]);
    assert.equal(ctx.window._activeUtterance.lang,'ru-RU');
    assert.equal(ctx.window._activeUtterance.text,'Глава 12.');
    assert.equal(library.narratorFor(ctx.currentBook,'ka'),null);
});
