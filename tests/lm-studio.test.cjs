const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
const {create, endpoint, modelList, modelProfiles} = require('../static/lm-studio.js');
function fixture(fetchImpl, extra = {}) {
    const values = new Map(); let user = 'alice';
    const storage = {getItem:k=>values.get(k), setItem:(k,v)=>values.set(k,v), removeItem:k=>values.delete(k)};
    const client = create({storage, owner:()=>user, fetchImpl, cloudTimeoutMs:15, requestTimeoutMs:200, ...extra});
    return {client, values, storage, switchUser:id=>user=id};
}
const response = (content='{"translation":"ქართული ტექსტი"}', finish='stop') => new Response(JSON.stringify({choices:[{finish_reason:finish,message:{content}}]}));
async function connect(client, token='') {
    await client.detect('http://localhost:1234',token);
    client.save({url:'http://localhost:1234',token,model:'local-model',enabled:true});
}
const models = () => new Response(JSON.stringify({data:[{id:'local-model'},{id:'second-model'},{id:'text-embedding'}]}));
test('LM Studio URL normalization, supported models and transport constraints',()=>{
    for(const url of ['http://localhost:1234','http://localhost:1234/v1/','http://localhost:1234/v1/chat/completions','http://localhost:1234/api/v1/models']) assert.equal(endpoint(url),'http://localhost:1234/v1');
    assert.equal(endpoint('https://my-host.example/lm/v1'),'https://my-host.example/lm/v1');
    for(const url of ['http://192.168.1.2:1234','https://name:secret@host/v1','https://host/v1?token=secret','file:///tmp']) assert.throws(()=>endpoint(url));
    assert.deepEqual(modelList({data:[{id:'llama'},{id:'llama'},{id:'embedding-model'},{}]}),['llama']);
});
test('Detects with optional token, saves chosen model and reloads per account',async()=>{
    let auth;
    const f=fixture(async(url,init)=>{assert.ok(url.endsWith('/v1/models')); auth=init.headers.Authorization;return models();});
    await connect(f.client,'test-token'); assert.equal(auth,'Bearer test-token');
    f.client.save({...f.client.settings(),model:'second-model'});
    const restored=create({storage:f.storage,owner:()=> 'alice',fetchImpl:async()=>models()});
    assert.equal(restored.settings().model,'second-model'); assert.equal(restored.enabled(),true);
    f.switchUser('bob'); assert.equal(f.client.enabled(),false); assert.equal(f.client.settings(),null);
    f.switchUser('alice'); f.client.disconnect(); assert.equal(f.client.enabled(),false);
});
test('Changed credentials and unknown model must be detected before saving',async()=>{
    const {client}=fixture(async()=>models()); await connect(client);
    assert.throws(()=>client.save({...client.settings(),token:'different'}),/Detect models/);
    assert.throws(()=>client.save({...client.settings(),model:'missing'}),/Detect models/);
});
test('Discovery fails clearly for rejected auth and missing text models',async()=>{
    await assert.rejects(fixture(async()=>new Response('',{status:401})).client.detect('http://localhost:1234','wrong'),/rejected the token/);
    await assert.rejects(fixture(async()=>new Response('{"data":[]}')).client.detect('http://localhost:1234'),/No text models/);
});
test('Discovery includes an unloaded downloaded model and can resume after it is loaded under an alias', async () => {
    const model = 'gallery/muse-glimmer-1.5';
    let loaded = false, inferredModel;
    const {client} = fixture(async (url, options) => {
        if (url.endsWith('/api/v1/models')) return Response.json({models: [
            {key: 'local-model', type: 'llm'},
            {key: model, type: 'llm', display_name: 'Muse Glimmer 1.5', loaded_instances: loaded ? [{id: 'muse-local', config: {context_length: 8192}}] : []},
            {key: 'other', type: 'decision'},
            {key: 'vector', type: 'embedding'},
        ]});
        if (url.endsWith('/v1/models')) return Response.json({data: [{id: 'local-model'}, ...(loaded ? [{id: 'muse-local'}] : [])]});
        inferredModel = JSON.parse(options.body).model;
        return response('ქართული ტექსტი');
    });
    assert.deepEqual(await client.detect('http://localhost:1234'), ['local-model', model]);
    client.save({url: 'http://localhost:1234', model, enabled: true});
    assert.equal(client.settings().labels[model], 'Muse Glimmer 1.5 (downloaded)');
    assert.match(await client.checkConnection(), /downloaded.*Just-In-Time/);
    loaded = true;
    assert.equal(await client.checkConnection(), '');
    assert.equal(client.profile().context, 8192);
    assert.equal(await client.translateDirect('The text.'), 'ქართული ტექსტი');
    assert.equal(inferredModel, 'muse-local');
});
test('Resume preflight checks the selected model without sending a translation', async () => {
    let state = 'ready';
    const {client} = fixture(async url => {
        assert.ok(url.endsWith('/models'));
        if (state === 'offline') throw new TypeError('Failed to fetch');
        if (state === 'different') return Response.json({data: [{id: 'another-model'}]});
        return models();
    });
    assert.match(await client.checkConnection(), /Connect and select/);
    await connect(client);
    assert.equal(await client.checkConnection(), '');
    state = 'different';
    assert.match(await client.checkConnection(), /Could not reach the selected LM Studio model/);
    state = 'offline';
    assert.match(await client.checkConnection(), /local-network access/);
    state = 'ready';
    assert.equal(await client.checkConnection(), '');
});
test('Cloud success avoids local inference; failure calls the saved model without a paid key',async()=>{
    let calls=0;
    const {client}=fixture(async(url,init)=>{
        if(url.endsWith('/models'))return models(); calls++;
        const body=JSON.parse(init.body); assert.equal(body.model,'local-model'); assert.equal(body.stream,false);
        assert.equal(init.headers.Authorization,undefined); assert.equal(body.messages[0].content,'instruction');return response();
    });
    await connect(client);
    const opts={parse:JSON.parse,systemPrompt:'instruction',validateResponse:r=>!!r.translation};
    assert.deepEqual(await client.withFallback(async()=>({translation:'cloud'}),'source',opts),{translation:'cloud'});assert.equal(calls,0);
    assert.deepEqual(await client.withFallback(async()=>null,'source',opts),{translation:'ქართული ტექსტი'});assert.equal(calls,1);
});
test('A stalled paid provider is cancelled and cannot starve the local backup',async()=>{
    let aborted=false;
    const {client}=fixture(async url=>url.endsWith('/models')?models():response());await connect(client);
    const out=await client.withFallback(signal=>new Promise(resolve=>signal.addEventListener('abort',()=>{aborted=true;resolve(null);})), 'source',{parse:JSON.parse});
    assert.equal(aborted,true);assert.equal(out.translation,'ქართული ტექსტი');
});
test('Output must be complete JSON and pass the caller quality gate',async()=>{
    for(const [body,finish] of [['{"translation":"cut','length'],['not JSON','stop'],['{"translation":"bad"}','stop']]){
        const {client}=fixture(async url=>url.endsWith('/models')?models():response(body,finish));await connect(client);
        assert.equal(await client.json('source',{parse:JSON.parse,validateResponse:()=>false}),null);
    }
});
test('Unreachable server cools down; disabling backup never makes requests',async()=>{
    let calls=0, time=0;
    const {client}=fixture(async url=>{if(url.endsWith('/models'))return models();calls++;throw Error('Offline');},{now:()=>time});await connect(client);
    assert.equal(await client.text('hello'),null);assert.equal(await client.text('hello'),null);assert.equal(calls,1);
    time=60001;await client.text('hello');assert.equal(calls,2);
    client.save({...client.settings(),enabled:false});await client.text('hello');assert.equal(calls,2);
});
test('Cancellation and account changes cannot return stale local output',async()=>{
    let finish;
    const f=fixture(async(url,opts)=>url.endsWith('/models')?models():new Promise(resolve=>{finish=()=>resolve(response());}));await connect(f.client);
    const pending=f.client.text('hello');f.switchUser('bob');finish();assert.equal(await pending,null);
    f.switchUser('alice');const controller=new AbortController();controller.abort();
    await assert.rejects(f.client.text('hello',{signal:controller.signal}),{name:'AbortError'});
});
test('Application provider funnel invokes LM Studio after failed paid providers',async()=>{
    const source=fs.readFileSync('static/app.js','utf8');
    const {client}=fixture(async url=>url.endsWith('/models')?models():response());await connect(client);
    const ctx=vm.createContext({window:{EngbotLmStudio:client,EngbotProviders:require('../static/provider-runtime.js')},parseModelJSON:JSON.parse,translationRequestController:null,console:{warn(){}},geminiApiKey:'fixture',groqApiKey:'',customProviderUrl:'',openRouterApiKey:'',mistralApiKey:'',luminaGatewayAvailable:false,callGeminiJSONDirect:async()=>null});
    vm.runInContext(source.slice(source.indexOf('async function callGeminiJSON('),source.indexOf('async function callGeminiJSONDirect(')),ctx);
    assert.equal((await ctx.callGeminiJSON('source',{validateResponse:r=>Boolean(r.translation)})).translation,'ქართული ტექსტი');
});
test('Loaded instance context overrides advertised maximum; unloaded model remains conservative',()=>{
    const profiles=modelProfiles({models:[{key:'27b',max_context_length:262144,loaded_instances:[{id:'my-alias',config:{context_length:16384}}]}]});
    assert.equal(profiles['my-alias'].context,16384);assert.equal(profiles['27b'].context,4096);
});
test('Oversized prompts are refused without sending truncated input or starting inference',async()=>{
    let inference=0;
    const {client}=fixture(async url=>{if(url.endsWith('/models'))return models();inference++;return response();});await connect(client);
    assert.equal(await client.text('ტექსტი'.repeat(4000)),null);assert.equal(inference,0);
});
test('Advertised reasoning controls use native focused generation without chat storage or tools',async()=>{
    let payload;
    const f=fixture(async(url,opts)=>{
        if(url.includes('/api/v1/models'))return new Response(JSON.stringify({models:[{key:'local-model',capabilities:{reasoning:{allowed_options:['off','on']}},loaded_instances:[{id:'local-model',config:{context_length:8192}}]}]}));
        if(url.endsWith('/models'))return models();
        assert.ok(url.endsWith('/api/v1/chat'));payload=JSON.parse(opts.body);
        return new Response(JSON.stringify({output:[{type:'message',content:'{"translation":"ქართული ტექსტი"}'}],stats:{total_output_tokens:20}}));
    });
    await connect(f.client);assert.ok(await f.client.json('source',{parse:JSON.parse}));
    assert.equal(payload.reasoning,'off');assert.equal(payload.store,false);assert.deepEqual(payload.integrations,[]);
});
test('Native output at its token limit cannot be accepted as complete',async()=>{
    const f=fixture(async(url,opts)=>{
        if(url.includes('/api/v1/models'))return new Response(JSON.stringify({models:[{key:'local-model',capabilities:{reasoning:{allowed_options:['off']}},loaded_instances:[]}]}));
        if(url.endsWith('/models'))return models();
        return new Response(JSON.stringify({output:[{type:'message',content:'{"translation":"cut"}'}],stats:{total_output_tokens:JSON.parse(opts.body).max_output_tokens}}));
    });await connect(f.client);assert.equal(await f.client.json('source',{parse:JSON.parse}),null);
    assert.equal(f.client.getHealthMetrics().lastErrorKind, 'output_limit');
    assert.equal(f.client.available(), true, 'Content failures must leave the engine available for a shorter request');
});

test('Incomplete native metadata falls back to compatible chat without saving the native output', async () => {
    let nativeCalls = 0, compatibleCalls = 0;
    const {client} = fixture(async url => {
        if (url.endsWith('/api/v1/models')) return Response.json({models: [{key: 'local-model', capabilities: {reasoning: {allowed_options: ['off']}}}]});
        if (url.endsWith('/v1/models')) return models();
        if (url.endsWith('/api/v1/chat')) {
            nativeCalls++;
            return Response.json({output: [{type: 'message', content: 'შეწყვეტილი'}]});
        }
        compatibleCalls++;
        return response('სრული ქართული თარგმანი.');
    });
    await connect(client);
    assert.equal(await client.translateDirect('A complete sentence.'), 'სრული ქართული თარგმანი.');
    assert.equal(await client.translateDirect('Another complete sentence.'), 'სრული ქართული თარგმანი.');
    assert.equal(nativeCalls, 1);
    assert.equal(compatibleCalls, 2);
});
test('withPrimary executes local model first; cloud is called only if local fails',async()=>{
    let localCalls=0, cloudCalls=0;
    const {client}=fixture(async(url)=>{
        if(url.endsWith('/models'))return models();
        localCalls++;
        return response();
    });
    await connect(client);
    const opts={parse:JSON.parse,validateResponse:r=>!!r.translation};
    const out=await client.withPrimary(async()=>{cloudCalls++;return {translation:'cloud'};},'source',opts);
    assert.deepEqual(out,{translation:'ქართული ტექსტი'});
    assert.equal(localCalls,1);
    assert.equal(cloudCalls,0);

    client.save({...client.settings(),enabled:false});
    const out2=await client.withPrimary(async()=>{cloudCalls++;return {translation:'cloud'};},'source',opts);
    assert.deepEqual(out2,{translation:'cloud'});
    assert.equal(cloudCalls,1);
});


test('Canceling a queued request preserves exclusive use of the active model', async () => {
    let finishFirst;
    let actualCalls = 0;
    const { client } = fixture(async url => {
        if (url.endsWith('/models')) return models();
        actualCalls++;
        if (actualCalls === 1) return new Promise(resolve => { finishFirst = () => resolve(response()); });
        return response();
    });
    await connect(client);
    const first = client.text('A');
    const control = new AbortController();
    const canceled = client.text('B', { signal: control.signal });
    control.abort();
    await assert.rejects(canceled, { name: 'AbortError' });
    const last = client.text('C');
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(actualCalls, 1);
    finishFirst();
    await Promise.all([first, last]);
    assert.equal(actualCalls, 2);
});

test('Actual LM adapter reports parse, script, paragraph and timeout failures before retry resets', async () => {
    const phases = require('../static/translation-phases.js'), core = require('../static/engine-core.js');
    const source = 'She opened the door.';
    let answer = 'broken json';
    const {client} = fixture(async url => url.endsWith('/models') ? models() : response(answer));
    await connect(client);
    const events = [];
    const opts = {localOnly:true, _allowBisect:false, onReject:(stage,code)=>events.push([stage,code])};
    const engine = phases.create({localAvailable:()=>true,assess:core.assessTranslation,
        local:(prompt,o)=>client.json(prompt,{...o,parse:JSON.parse}),
        localOutputIssue:()=>client.getHealthMetrics().lastErrorKind});
    for (const [body,reason] of [
        ['broken json','invalid_json'],
        [JSON.stringify({translation:source}),'wrong_script_ratio'],
        [JSON.stringify({paragraphs:[{id:1,text:'კარი გააღო.'}]}),'paragraph_mismatch'],
    ]) {
        answer=body;
        assert.equal(await engine.translate(source,'ka',opts),null);
        client.resetCooldown();
        assert.deepEqual(events.pop(),['draft',reason]);
        assert.equal(events.length,0);
    }
    const slow = phases.create({localAvailable:()=>true,assess:core.assessTranslation,
        localTimeoutMs:10,local:()=>new Promise(()=>{})});
    assert.equal(await slow.translate(source,'ka',opts),null);
    assert.deepEqual(events,[['draft','timeout']]);
});

test('A local Georgian script repair fixes just the wrong word before splitting or retrying a draft', async () => {
    const phases = require('../static/translation-phases.js'), core = require('../static/engine-core.js');
    const app = fs.readFileSync(require.resolve('../static/app.js'),'utf8');
    const source = '“Álvaro?” she asked.\n\nHe opened the door at 9.';
    const draft = '„ალვარო?“ — იკითხა მან.\n\nმან 9 საათზე дверь გააღო.';
    const calls = [];
    const {client} = fixture(async (url, init) => {
        if (url.endsWith('/models')) return models();
        const request = JSON.parse(init.body);
        calls.push(request);
        return response(calls.length === 1 ? JSON.stringify({translation:draft}) : 'კარი');
    });
    await connect(client);
    const ctx = vm.createContext({EngbotCore:core,window:{EngbotLmStudio:client}});
    vm.runInContext(app.slice(app.indexOf('function buildTranslationChunks('), app.indexOf('async function startWholeBookTranslation(')),ctx);
    const job={},trace=ctx.segmentDiagnostics(job,48,15,source.length,true);
    const engine = phases.create({localAvailable:()=>true, assess:core.assessTranslation,
        local:(prompt,o)=>client.json(prompt,{...o,parse:JSON.parse}),
        localOutputIssue:()=>client.getHealthMetrics().lastErrorKind,
        repairLocalScript:ctx.repairLocalGeorgianScript, summarizeScript:core.foreignScriptSummary,
        machine:async()=>assert.fail('unexpected machine request'),cloud:async()=>assert.fail('unexpected cloud request')});
    const out=await engine.translate(source,'ka',{localOnly:true,onReject:trace.reject});
    assert.equal(out,draft.replace('дверь','კარი'));
    assert.equal(calls.length,2);
    assert.equal(engine.snapshot().localCalls,2);
    const gap=JSON.parse(calls[1].messages.at(-1).content);
    assert.equal(gap.draft,draft.replace('дверь','[[GAP]]'));
    assert.equal(gap.source,source);
    assert.equal(trace.last.code,'foreign_script_leak');
    assert.equal(trace.last.script,'Cyrillic');
    assert.equal(trace.last.count,5);
    assert.doesNotMatch(JSON.stringify(ctx.translationReport(job)),/дверь|Álvaro|ალვარო/);
});

test('Mixed-script repairs retain Georgian endings, numbers and structure, and reject unsafe completions', async () => {
    const core = require('../static/engine-core.js');
    const fix=core.repairGeorgianScript;
    const src='He opened the door at 9.', draft='მან 9 საათზე კაрი გააღო.';
    assert.equal(await fix(src,draft, async prompt=>{
        assert.equal(JSON.parse(prompt).replaced,'კაрი');
        return 'კარი';
    }), 'მან 9 საათზე კარი გააღო.');
    for(const answer of [null,'','дверь','door','კარი 10','მან კარი გააღო.','კარი\n\nკარი','კაрი']) {
        assert.equal(await fix(src,draft,async()=>answer),null);
    }
    assert.equal(await fix(src,draft.replace('9','7'),async()=> 'კარი'),null);
    assert.equal(await fix(src,draft.replace('საათზე ','საათზე\n\n'),async()=> 'კარი'),null);
    assert.equal(await fix(src,'მან 9 საათზე 门 გააღო.',async()=> 'კარი'),'მან 9 საათზე კარი გააღო.');
    const ctl=new AbortController();
    await assert.rejects(fix(src,draft,async()=>{ctl.abort();return 'კარი';},ctl.signal),/abort/i);
    assert.equal(await fix(src,'მან 9 საათზე дверь открыл.',async()=> 'კარი გააღო'),'მან 9 საათზე კარი გააღო.');
    assert.equal(await fix(src,'მან 9 часу კარი открыл.',async p=>JSON.parse(p).replaced==='часу'?'საათზე':null),null);
    assert.equal(await fix(src,'მან 9 საათზე https://site.org/дверь გააღო.',async()=>assert.fail('URL must be protected')),null);
});

test('Foreign punctuation alone is normalized without model calls, foreign letters remain rejected', async () => {
    const core = require('../static/engine-core.js');
    const src='“Is it open?” she asked.';
    const draft='„ღიაა؟“ — იკი\uFEFFთხა მან.';
    assert.equal(await core.repairGeorgianScript(src,draft,async()=>assert.fail('unexpected inference')),'„ღიაა?“ — იკითხა მან.');
    assert.equal(core.assessTranslation(src,core.normalizeGeorgianPunctuation('„ღიაა؟“ — спросила მან.'),'ka').reason,'foreign_script_leak');
    assert.deepEqual(core.foreignScriptSummary('ა门б'),{script:'Multiple',count:2});
    assert.equal(core.foreignScriptSummary('„ალვარო?“'),null);
});
