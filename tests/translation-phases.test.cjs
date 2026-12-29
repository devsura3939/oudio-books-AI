const {test}=require('node:test'), assert=require('node:assert/strict');
const phases=require('../static/translation-phases.js'), core=require('../static/engine-core.js');
const source='He did not open the door because he was afraid.';
const baseline='მას ეშინოდა და ამიტომ კარი არ გააღო.';
const edited='მან კარი არ გააღო, რადგან ეშინოდა.';
const approved={verdict:'approved',errors:[]};
function setup(overrides={}) {
    const calls=[];
    const engine=phases.create({machine:async()=>{calls.push('machine');return baseline;},localAvailable:()=>true,cloudAvailable:()=>true,assess:core.assessTranslation,
        local:async(prompt)=>{calls.push(prompt.startsWith('Audit')?'review':'local');return prompt.startsWith('Audit')?approved:{translation:edited};},
        cloud:async()=>{calls.push('cloud');return {translation:edited};},...overrides});
    return {engine,calls};
}
test('Quality uses machine baseline, local source-aware editor then local audit, without paid work',async()=>{
    const {engine,calls}=setup();assert.equal(await engine.translate(source,'ka',{mode:'quality'}),edited);assert.deepEqual(calls,['machine','local','review']);
});
test('Budget leaves a simple validated baseline alone, quality edits it',async()=>{
    const {engine,calls}=setup();const simple='She opened the door.';
    await engine.translate(simple,'ka',{mode:'budget'});assert.deepEqual(calls,['machine']);
    calls.length=0;await engine.translate(simple,'ka',{mode:'quality'});assert.deepEqual(calls,['machine','local']);
});
test('Local work continues beyond the 48-cloud-escalation cap and across restored budgets',async()=>{
    const {engine,calls}=setup();engine.reset({cloudCalls:48,reservedCloudTokens:180000});
    for(let i=0;i<55;i++)assert.equal(await engine.translate(source,'ka',{mode:'quality'}),edited);
    assert.equal(calls.filter(c=>c==='local').length,55);assert.equal(calls.filter(c=>c==='cloud').length,0);assert.equal(engine.snapshot().cloudCalls,48);
});
test('No baseline can be recovered with a local draft and review without paid credentials',async()=>{
    const {engine,calls}=setup({machine:async()=>null,cloudAvailable:()=>false});
    assert.equal(await engine.translate(source,'ka'),edited);assert.deepEqual(calls,['local','review']);
});

test('Missing machine baseline gives provider recovery its own deadline',async()=>{
 const {engine}=setup({machine:async()=>null,localAvailable:()=>false,cloudTimeoutMs:5,recoveryTimeoutMs:100,
  cloud:async()=>{await new Promise(r=>setTimeout(r,20));return {translation:edited};}});
 assert.equal(await engine.translate(source,'ka'),edited);
});
test('Quality sampling escalates only every twelfth difficult segment',async()=>{
    const {engine,calls}=setup();for(let i=0;i<13;i++) await engine.translate(source,'ka',{mode:'quality'});
    assert.equal(calls.filter(c=>c==='cloud').length,1);
});
test('Malformed local output escalates to cloud with the existing source and draft',async()=>{
    let prompt;
    const {engine}=setup({local:async()=>({translation:'...'}),cloud:async p=>{prompt=p;return {translation:edited};}});
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),edited);assert.ok(prompt.includes(source));assert.ok(prompt.includes(baseline));
});
test('Paid timeout preserves baseline, cools down, and cannot disable local work',async()=>{
    let cloudCalls=0,localCalls=0;
    const {engine}=setup({local:async()=>{localCalls++;return null;},cloud:async()=>{cloudCalls++;return new Promise(()=>{});},cloudTimeoutMs:10});
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),baseline);
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),baseline);assert.equal(cloudCalls,1);assert.equal(localCalls,2);
});
test('Source-grounded major errors request local repair and re-review when credits are unavailable',async()=>{
    let count=0;
    const issue={verdict:'needs_revision',errors:[{severity:'major',type:'negation',source_quote:'did not open',reason:'Preserve negation.'}]};
    const {engine}=setup({cloudAvailable:()=>false,local:async()=>{count++;return count===2?issue:count===4?approved:{translation:edited};}});
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),edited);assert.equal(count,4);
});
test('Unresolved major errors retain baseline; minor source issues cannot veto it',async()=>{
    const issue={verdict:'needs_revision',errors:[{severity:'major',type:'negation',source_quote:'did not open',reason:'Negation missing.'}]};
    const {engine}=setup({cloudAvailable:()=>false,local:async p=>p.startsWith('Audit')?issue:{translation:edited}});
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),baseline);
    assert.deepEqual(phases.reviewResult({verdict:'needs_revision',errors:[{severity:'minor',type:'style'}]},source),[]);
    assert.equal(phases.reviewResult({verdict:'approved',errors:issue.errors},source),null);
    assert.equal(phases.reviewResult({verdict:'needs_revision',errors:[{severity:'major',type:'made_up'}]},source),null);
});
test('Local edits cannot add or drop numeric facts',async()=>{
    const text='He bought 3 books and read 2 books.';
    const original='მან 3 წიგნი იყიდა და 2 წიგნი წაიკითხა.';
    const {engine}=setup({machine:async()=>original,cloudAvailable:()=>false,local:async()=>({translation:'მან 7 წიგნი იყიდა და ყველა წაიკითხა.'})});
    assert.equal(await engine.translate(text,'ka',{mode:'quality'}),original);
});
test('Local edits cannot merge or invent source paragraphs',async()=>{
    const {engine}=setup({cloudAvailable:()=>false,local:async()=>({translation:edited+'\n\n'+edited})});
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),baseline);
});
test('Comparative review can retain the stronger baseline without credits',async()=>{
    let captured;
    const {engine}=setup({cloudAvailable:()=>false,local:async p=>{if(p.startsWith('Audit')){captured=p;return {...approved,preferred:'baseline'};}return {translation:edited};}});
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),baseline);assert.ok(captured.includes(baseline));assert.ok(captured.includes(edited));
});
test('Cancellation stops pending phases promptly and never accepts late output',async()=>{
    const controller=new AbortController();let started;
    const ready=new Promise(r=>started=r);
    const {engine}=setup({local:async()=>{started();return new Promise(()=>{});}});
    const pending=engine.translate(source,'ka',{mode:'quality',signal:controller.signal});await ready;controller.abort();
    await assert.rejects(pending,{name:'AbortError'});
});
test('Phase budget prevents an unlimited repair loop',async()=>{
    let time=0,calls=0;
    const {engine}=setup({now:()=>time,phaseTimeoutMs:150,local:async()=>{calls++;time+=200;return {translation:edited,uncertain:true};}});
    // Sub-second remaining budgets are intentionally skipped.
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),baseline);assert.equal(calls,0);
});
test('No usable engine never returns fabricated completion',async()=>{
    const {engine}=setup({machine:async()=>null,local:async()=>null,cloud:async()=>null});assert.equal(await engine.translate(source,'ka'),null);
});
test('A token-limited local segment is retried in smaller parts without cloud calls', async () => {
    const text = 'Maya opened the narrow window so the fresh air could come in.\n\nShe put her blue notebook on the dusty table near the quiet garden.';
    const translations = [
        'მაიამ ვიწრო ფანჯარა გააღო, რომ სუფთა ჰაერი შემოსულიყო.',
        'მან ლურჯი რვეული მტვრიან მაგიდაზე დადო, წყნარ ბაღთან ახლოს.',
    ];
    let calls = 0;
    const {engine} = setup({
        localOnly: true,
        machine: async () => assert.fail('Local mode must not call the server'),
        cloud: async () => assert.fail('Local mode must not call cloud'),
        localOutputIssue: () => 'output_limit',
        local: async () => {
            const attempt = calls++;
            return attempt ? {translation: translations[attempt - 1]} : null;
        },
    });
    assert.equal(await engine.translate(text, 'ka'), translations.join('\n\n'));
    assert.equal(calls, 3);
});
test('Prompts preserve full source and draft while bounding reference context',()=>{
    const prompt=phases.promptFor('edit',{source,draft:baseline,target:'ka',before:'b'.repeat(10000),after:'a'.repeat(10000),glossary:'g'.repeat(10000)});
    assert.ok(prompt.includes(source));assert.ok(prompt.includes(baseline));assert.ok(prompt.length<3000);
    assert.equal(phases.segmentLimit(16384),1400);assert.ok(phases.segmentLimit(4096)<500);
});

test('Numbered paragraphs preserve structure through paid recovery after machine failure',async()=>{
 const text='He opened the door.\n\nShe stayed home.';
 const paragraphs=[{id:0,text:'მან კარი გააღო.'},{id:1,text:'ის სახლში დარჩა.'}];
 const {engine}=setup({machine:async()=>null,localAvailable:()=>false,cloud:async(prompt,opts)=>{
  assert.match(prompt,/exactly one item/);const value={paragraphs};assert.equal(opts.validateResponse(value),true);return value;
 }});
 assert.equal(await engine.translate(text,'ka'),paragraphs.map(p=>p.text).join('\n\n'));
});

test('Numbered outputs reject missing, duplicate, reordered, empty and split paragraphs',()=>{
 const text='One.\n\nTwo.';
 for(const paragraphs of [ [{id:0,text:'ერთი.'}], [{id:0,text:'ერთი.'},{id:0,text:'ორი.'}], [{id:1,text:'ორი.'},{id:0,text:'ერთი.'}], [{id:0,text:''},{id:1,text:'ორი.'}], [{id:0,text:'ერთი.\n\nმეტი.'},{id:1,text:'ორი.'}] ]) {
  assert.equal(phases.normalizeOutput(text,{paragraphs}),null);
 }
 assert.equal(phases.normalizeOutput(text,{translation:'ერთი.\n\nორი.'}).translation,'ერთი.\n\nორი.');
});

test('Optional editing caps do not strand a book when cloud is the only working translator',async()=>{
 const {engine}=setup({machine:async()=>null,localAvailable:()=>false});
 engine.reset({cloudCalls:48,reservedCloudTokens:180000});
 assert.equal(await engine.translate(source,'ka'),edited);
 assert.equal(engine.snapshot().cloudCalls,49);
});

test('When localPrimary is configured and local is available, local draft runs first as primary engine',async()=>{
    const {engine,calls}=setup({localPrimary:true});
    assert.equal(await engine.translate(source,'ka',{mode:'quality'}),edited);
    assert.deepEqual(calls,['local','machine','review']);
});


test('An optional cloud rewrite cannot replace a stronger accepted draft', async () => {
    const candidate = 'მან შიშის გამო კარი არ გააღო.';
    const { engine } = setup({
        ensembleMode: true,
        cloud: async () => ({ translation: candidate }),
        scoreFluency: (_source, text) => ({ score: text === candidate ? 86 : 94 }),
    });
    assert.equal(await engine.translate(source, 'ka'), edited);
});

test('Explicit negations survive the browser acceptance gate in both directions', () => {
    assert.equal(core.assessTranslation('She did not open the door.', 'მან კარი გააღო.', 'ka').reason, 'check_negation');
    assert.equal(core.assessTranslation('მან კარი არ გააღო.', 'She opened the door.', 'en').reason, 'check_negation');
    assert.ok(core.assessTranslation('She did not open the door.', 'მან კარი არ გააღო.', 'ka').ok);
});

test('Local-first Ensemble accepts a healthy Georgian draft without cloud credits and attributes the result',async()=>{
    const {engine,calls}=setup({preferLocal:true,ensembleMode:true,allowBackendFallback:true});
    const selected=[];
    assert.equal(await engine.translate(source,'ka',{mode:'budget',onResult:id=>selected.push(id)}),edited);
    assert.deepEqual(calls,['local']);
    assert.deepEqual(selected,['lm_studio']);
});
test('When the local draft fails and cloud credits are unavailable Ensemble uses the accepted machine result',async()=>{
    let cloud=0;
    const stages=[];
    const {engine}=setup({preferLocal:true,ensembleMode:true,allowBackendFallback:true,
        onStage:s=>stages.push(s),local:async()=>null,cloud:async()=>{cloud++;return null;},
        machine:async(s,t,signal,meta)=>{meta.onMachine('kona2');return baseline;}});
    const selected=[];
    assert.equal(await engine.translate(source,'ka',{mode:'budget',onResult:id=>selected.push(id)}),baseline);
    assert.deepEqual(selected,['kona2']);
    assert.equal(stages.filter(s=>s==='LM Studio · draft').length,1);
    assert.equal(stages.filter(s=>s==='LM Studio · edit').length,1);
    assert.equal(cloud,1);
});

test('Cloud prompts include passage guidance and late glossary matches, with locked names taking priority',()=>{
    const glossary='=== BOOK GLOSSARY ===\n' + '- English: "Unrelated" ↔ Georgian: "სხვა"\n'.repeat(50)
        + '- English: "the ledger" ↔ Georgian: "დავთარი"\n- English: "Anna" ↔ Georgian: "ანნა"';
    const prompt=phases.promptFor('draft',{source:'Anna opened the ledger.',target:'ka',glossary,
        chapterBrief:'At the shop',chunkHints:'bank means financial institution',packGuidance:'Keep formal address',
        entityLocks:{Anna:'ანა',Ann:'wrong',Peter:'irrelevant'}});
    const payload=JSON.parse(prompt.split('\n').at(-1));
    assert.match(payload.glossary,/Anna → ანა/);
    assert.match(payload.glossary,/the ledger → დავთარი/);
    assert.doesNotMatch(payload.glossary,/wrong|irrelevant|Unrelated|ანნა/);
    assert.equal(payload.passageHints,'bank means financial institution');
    assert.equal(payload.languageGuidance,'Keep formal address');
    assert.equal(payload.chapterContext,'At the shop');
});
test('Economy skips a clean routine edit, Quality can accept a short approval without rewriting the draft',async()=>{
    const tasks=[],accepted=[];
    const {engine}=setup({preferLocal:true,ensembleMode:true,cloudEditLocal:true,allowBackendFallback:true,
        cloud:async (prompt,opts)=>{
            tasks.push(opts.translationTask);
            assert.match(prompt,/"keep":true/);
            assert.equal(opts.validateResponse({keep:true}),true);
            assert.equal(opts.validateResponse({keep:true,translation:'bad'}),false);
            return {keep:true};
        }});
    for (const mode of ['budget','quality']) {
        const out=await engine.translate(source,'ka',{mode,onResult:id=>accepted.push(id)});
        assert.equal(out,edited);
    }
    assert.equal(tasks.length,1);
    assert.equal(tasks[0].mode,'quality');
    assert.equal(tasks[0].stage,'edit');
    assert.deepEqual(accepted,['lm_studio','lm_studio']);
});
test('Economy spends an edit on difficult dialogue and never accepts a bare approval as a primary draft',async()=>{
    const tasks=[];
    const {engine}=setup({aiFirst:true,ensembleMode:true,localAvailable:()=>false,
        cloud:async (prompt,opts)=>{
            tasks.push(opts.translationTask);
            assert.equal(opts.validateResponse({keep:true}),false);
            return {translation:edited};
        }});
    assert.equal(await engine.translate('"He did not open the door because he was afraid."','ka',{mode:'budget'}),edited);
    assert.equal(tasks[0].demanding,true);
    assert.equal(tasks[0].stage,'draft');
    assert.equal(tasks.length,1);
});

test('Proofreading reuses candidate analyses only inside the current segment', async () => {
    const quality = [], style = [];
    const {engine} = setup({
        diagnose: (src, text) => {
            quality.push(text);
            return {score: 98, issues: [], majorCount: 0, criticalCount: 0, needsRepair: false};
        },
        scoreFluency: (src, text) => {
            style.push(text);
            return {score: 95, suggestions: []};
        },
    });
    for (const glossary of ['one', 'two']) {
        quality.length = style.length = 0;
        await engine.translate(source, 'ka', {mode: 'quality', glossary});
        for (const calls of [quality, style]) {
            assert.deepEqual(calls, [baseline, edited]);
        }
    }
});
