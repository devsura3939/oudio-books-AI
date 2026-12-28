(function(root,factory){
    const api=factory(root);
    if(typeof module==='object'&&module.exports)module.exports=api;
    if(root)root.EngbotLocalTranslation=api.create({storage:root.localStorage,fetchImpl:root.fetch.bind(root),owner:()=>typeof root.getCurrentUserId==='function'?root.getCurrentUserId():null,document:root.document});
})(typeof window==='undefined'?null:window,function(root){
    'use strict';
    function normalizeEndpoint(value){
        const url=new URL(String(value).trim());
        const loopback=['localhost','127.0.0.1','[::1]'].includes(url.hostname);
        if(url.username||url.password||url.search||url.hash||(!loopback&&url.protocol!=='https:')||!['http:','https:'].includes(url.protocol))throw Error('Use HTTPS for a server, or HTTP for localhost.');
        return url.href.replace(/\/$/,'');
    }
    function stripThinking(raw){
        if(typeof raw!=='string')return '';
        let out=raw;
        out=out.replace(/<(?:think|thought|reasoning)>[\s\S]*?<\/(?:think|thought|reasoning)>/gi,'');
        if(/<\/(?:think|thought|reasoning)>/i.test(out)){
            out=out.replace(/^[\s\S]*?<\/(?:think|thought|reasoning)>/i,'');
        }
        out=out.replace(/<(?:think|thought|reasoning)>[\s\S]*$/i,'');
        return out.trim();
    }
    function classifyLocalModelProfile(modelId){
        const lmApi=(typeof root!=='undefined'&&root?.EngbotLmStudio?.classifyLocalModelProfile)
            ||(typeof globalThis!=='undefined'&&globalThis?.EngbotLmStudio?.classifyLocalModelProfile);
        if(typeof lmApi==='function')return lmApi(modelId);
        const rawId=String(modelId||'').trim();
        const lower=rawId.toLowerCase();
        let paramBillions=null;
        const moeMatch=lower.match(/(?:^|[^a-z0-9])(\d+)\s*x\s*(\d+(?:\.\d+)?)\s*b(?![a-z0-9]|it)/i);
        if(moeMatch){
            const total=Number(moeMatch[1])*Number(moeMatch[2]);
            if(Number.isFinite(total)&&total>0)paramBillions=total;
        }
        if(paramBillions===null){
            const matches=[];
            const re=/(?:^|[^a-z0-9])(\d+(?:\.\d+)?)\s*b(?![a-z0-9]|it)/gi;
            let m;
            while((m=re.exec(lower))!==null){
                const val=Number(m[1]);
                if(Number.isFinite(val)&&val>0&&val<=2000)matches.push(val);
            }
            if(matches.length)paramBillions=Math.max(...matches);
        }
        const isTranslationSpecialist=/(?:kona|translategemma|towerinstruct|tower[-_]?llm|alma[-_]?r?)/i.test(lower);
        const reasoning=/(?:^|[-_/\s.:])(?:qwen\s*3(?:\.\d+)?|deepseek[-_\s]*r1|qwq|o1|o3|r1|thinking|reasoning|think)(?:$|[-_/\s.:])/i.test(lower)
            &&!/(?:no[-_]?think|non[-_]?thinking)/i.test(lower);
        let tier='medium';
        if(paramBillions!==null){
            if(paramBillions>=24)tier='large';
            else if(paramBillions>=10)tier='medium';
            else tier='small';
        }else if(/(?:^|[-_/\s.:])(?:qwq|deepseek[-_\s]*r1|deepseek[-_\s]*v3|command[-_\s]*a|mistral[-_\s]*large)(?:$|[-_/\s.:])/i.test(lower)){
            tier='large';paramBillions=32;
        }else if(/(?:^|[-_/\s.:])(?:phi[-_\s]*4|mistral[-_\s]*nemo)(?:$|[-_/\s.:])/i.test(lower)){
            tier='medium';paramBillions=14;
        }else if(/(?:^|[-_/\s.:])(?:kona\s*2?|kona2|translategemma|mini|tiny|nano|small)(?:$|[-_/\s.:])/i.test(lower)){
            tier='small';paramBillions=/kona/i.test(lower)?3.8:4;
        }
        if(tier==='large'){
            return {
                modelId:rawId,tier:'large',paramBillions,mode:'direct_literary',
                maxChunkChars:(paramBillions!==null&&paramBillions>=65)?1750:1600,
                timeoutMs:180000,idleTimeoutMs:90000,slowThresholdMs:120000,concurrency:1,
                fullChapterBrief:true,useSmartProofread:true,forSmallModel:false,
                strictAcceptanceGate:false,reasoning,isTranslationSpecialist,recommendedTemperature:0.1
            };
        }
        if(tier==='small'){
            return {
                modelId:rawId,tier:'small',paramBillions,mode:'draft_anchored',
                maxChunkChars:750,timeoutMs:90000,idleTimeoutMs:45000,slowThresholdMs:55000,concurrency:1,
                fullChapterBrief:false,useSmartProofread:true,forSmallModel:true,
                strictAcceptanceGate:true,reasoning,isTranslationSpecialist,recommendedTemperature:0.08
            };
        }
        return {
            modelId:rawId,tier:'medium',paramBillions,mode:'direct_with_locks',
            maxChunkChars:1100,timeoutMs:120000,idleTimeoutMs:60000,slowThresholdMs:80000,concurrency:1,
            fullChapterBrief:true,useSmartProofread:true,forSmallModel:false,
            strictAcceptanceGate:false,reasoning,isTranslationSpecialist,recommendedTemperature:0.1
        };
    }
    function abortError(reason){
        if(reason instanceof Error&&reason.name==='AbortError')return reason;
        const err=new Error(typeof reason==='string'&&reason?reason:'The operation was aborted.');
        err.name='AbortError';
        return err;
    }
    function timeoutError(message){
        const err=new Error(message||'Local translation server timed out.');
        err.name='TimeoutError';
        err.isTimeout=true;
        return err;
    }
    function sleepWithSignal(ms,signal){
        if(signal?.aborted)return Promise.reject(abortError(signal.reason));
        const wait=Math.max(0,Number(ms)||0);
        if(!wait)return Promise.resolve();
        return new Promise((resolve,reject)=>{
            let timer;
            const onAbort=()=>{clearTimeout(timer);reject(abortError(signal.reason));};
            if(signal)signal.addEventListener('abort',onAbort,{once:true});
            timer=setTimeout(()=>{if(signal)signal.removeEventListener('abort',onAbort);resolve();},wait);
        });
    }
    function create({storage,fetchImpl,owner,document,now=Date.now,retryBackoffMs=400}){
        let controller=null;
        let queueTail=Promise.resolve();
        let queueDepth=0;
        let queueBusy=false;
        let consecutiveFailures=0;
        let lastErrorMessage='';
        const healthHistory=[];
        const unsupportedTemplateModels=new Set();
        const key=()=>{const id=owner();return id?'engbot_neural_server:'+id:null;};
        function settings(){try{const k=key();return k?JSON.parse(storage.getItem(k)||'null'):null;}catch{return null;}}
        function status(message){const el=document?.getElementById('localTranslationStatus');if(el)el.textContent=message;}
        function fillSettings(){const saved=settings();for(const [id,value]of [['localTranslationEndpoint',saved?.url||'http://127.0.0.1:8766'],['localTranslationToken',saved?.token||'']]){const el=document?.getElementById(id);if(el)el.value=value;}status(saved?'Connected server saved for this account on this device.':'Optional: connect your running translation server.');}
        function recordHealth(ok,durationMs,chars=0,errMsg=''){
            healthHistory.push({ok:Boolean(ok),durationMs:Math.max(1,Number(durationMs)||1),tokens:Math.ceil(chars/2),at:now()});
            if(healthHistory.length>12)healthHistory.shift();
            if(ok){consecutiveFailures=0;lastErrorMessage='';}
            else{consecutiveFailures++;if(errMsg)lastErrorMessage=String(errMsg);}
        }
        function getModelProfile(overrideModel){
            return classifyLocalModelProfile(overrideModel!==undefined?overrideModel:(settings()?.model||''));
        }
        function getHealthMetrics(){
            const saved=settings();
            const modelProfile=classifyLocalModelProfile(saved?.model||'');
            const okSamples=healthHistory.filter(s=>s.ok);
            const avgLatencyMs=okSamples.length?Math.round(okSamples.reduce((a,s)=>a+s.durationMs,0)/okSamples.length):0;
            const totalTokens=okSamples.reduce((a,s)=>a+s.tokens,0);
            const totalSec=okSamples.reduce((a,s)=>a+Math.max(0.05,s.durationMs/1000),0);
            const tokensPerSec=totalSec>0&&totalTokens>0?Math.round((totalTokens/totalSec)*10)/10:0;
            return {
                enabled:Boolean(saved),
                type:saved?.type||null,
                model:saved?.model||'',
                modelProfile,
                busy:Boolean(controller||queueDepth>0),
                queueDepth,
                avgLatencyMs,
                tokensPerSec,
                rollingTokPerSec:tokensPerSec,
                consecutiveFailures,
                healthy:Boolean(saved)&&consecutiveFailures<3,
                isSlow:consecutiveFailures>=3||(okSamples.length>=2&&avgLatencyMs>modelProfile.slowThresholdMs),
                slowThresholdMs:modelProfile.slowThresholdMs,
                lastError:lastErrorMessage,
            };
        }
        function enqueueSerial(taskFn,parentSignal){
            parentSignal?.throwIfAborted();
            const waitFor=queueBusy?queueTail:null;
            queueBusy=true;
            queueDepth++;
            let release;
            const gate=new Promise(resolve=>{release=resolve;});
            const nextTail=waitFor?waitFor.then(()=>gate,()=>gate):gate;
            queueTail=nextTail;
            const finish=()=>{
                queueDepth=Math.max(0,queueDepth-1);
                if(queueTail===nextTail)queueBusy=false;
                release();
            };
            if(!waitFor){
                try{return Promise.resolve(taskFn()).finally(finish);}
                catch(err){finish();return Promise.reject(err);}
            }
            return (async()=>{
                try{
                    if(parentSignal){
                        await new Promise((resolve,reject)=>{
                            if(parentSignal.aborted){reject(abortError(parentSignal.reason));return;}
                            const onAbort=()=>reject(abortError(parentSignal.reason));
                            parentSignal.addEventListener('abort',onAbort,{once:true});
                            waitFor.then(()=>{parentSignal.removeEventListener('abort',onAbort);resolve();},()=>{parentSignal.removeEventListener('abort',onAbort);resolve();});
                        });
                    }else{
                        await waitFor;
                    }
                    parentSignal?.throwIfAborted();
                    return await taskFn();
                }finally{
                    finish();
                }
            })();
        }
        async function probeLiveness(saved,parentSignal){
            const ctrl=new AbortController();
            let timer;
            const onParent=()=>ctrl.abort(parentSignal.reason);
            if(parentSignal)parentSignal.addEventListener('abort',onParent,{once:true});
            try{
                timer=setTimeout(()=>ctrl.abort(timeoutError()),3000);
                const base=normalizeEndpoint(saved.url);
                const probeUrl=saved.type==='llm'?(base.endsWith('/v1')?base+'/models':base+'/v1/models'):base+'/health';
                const res=await fetchImpl(probeUrl,{headers:{...(saved.token?{Authorization:'Bearer '+saved.token}:{})},signal:ctrl.signal});
                return Boolean(res&&res.ok);
            }catch{
                parentSignal?.throwIfAborted();
                return false;
            }finally{
                clearTimeout(timer);
                if(parentSignal)parentSignal.removeEventListener('abort',onParent);
            }
        }
        async function connect(url,token){
            const account=key();if(!account)throw Error('Sign in before connecting a translation server.');
            const endpoint=normalizeEndpoint(url);
            const tokenClean=String(token||'').trim();
            let isLlm=false;
            let detectedModel='';
            let healthy=false;
            let healthTimer;
            try{
                const hc=new AbortController();
                healthTimer=setTimeout(()=>hc.abort(timeoutError()),6000);
                const response=await fetchImpl(endpoint+'/health',{headers:{...(tokenClean?{Authorization:'Bearer '+tokenClean}:{})},signal:hc.signal});
                if(response.ok){
                    const data=await response.json();
                    if(data && (data.ready === false || (Array.isArray(data.languages) && !['en','ka'].every(l=>data.languages.includes(l))))){
                        throw Error(data.error || 'Install the English–Georgian model on the server first.');
                    }
                    if(data && data.ready) healthy=true;
                }
            }catch(err){
                if(err&&err.message&&!/fetch|connect|failed|timeout|abort|network/i.test(err.message))throw err;
            }finally{clearTimeout(healthTimer);}
            if(!healthy){
                let probeTimer;
                try{
                    const pc=new AbortController();
                    probeTimer=setTimeout(()=>pc.abort(timeoutError()),6000);
                    const base=endpoint.replace(/\/+$/,'');
                    const modelsUrl=base.endsWith('/v1')?base+'/models':base+'/v1/models';
                    const probe=await fetchImpl(modelsUrl,{headers:{...(tokenClean?{Authorization:'Bearer '+tokenClean}:{})},signal:pc.signal});
                    if(probe.ok){
                        const mData=await probe.json();
                        const rows=Array.isArray(mData?.data)?mData.data:(Array.isArray(mData?.models)?mData.models:null);
                        if(rows){
                            healthy=true;
                            isLlm=true;
                            const firstChat=rows.find(r=>{const id=typeof r==='string'?r:(r?.id||r?.name||r?.model||'');return id && !/embedding|rerank|whisper|tts/i.test(id);});
                            detectedModel=typeof firstChat==='string'?firstChat:(firstChat?.id||firstChat?.name||firstChat?.model||'');
                        }
                    }
                }catch(_){}
                finally{clearTimeout(probeTimer);}
            }
            if(!healthy){
                throw Error('Cannot connect or model not ready. Install and start the translation server, check address, ensure CORS is enabled, or verify connection token.');
            }
            if(key()!==account)throw Error('Account changed. Connect again from your current account.');
            consecutiveFailures=0;healthHistory.length=0;lastErrorMessage='';
            storage.setItem(account,JSON.stringify({url:endpoint,token:tokenClean,type:isLlm?'llm':'argos',...(detectedModel?{model:detectedModel}:{})}));
            status(isLlm?'Connected local LLM. Free translation ready without API credits.':'Connected. Local neural translation can run without API credits.');
        }
        async function enable(){const button=document?.getElementById('enableLocalTranslation');if(button)button.disabled=true;status('Checking translation server…');try{await connect(document.getElementById('localTranslationEndpoint').value,document.getElementById('localTranslationToken').value);}catch(error){status(error.message);}finally{if(button)button.disabled=false;}}
        function stop(){controller?.abort(abortError('Local translation stopped.'));controller=null;}
        function disable(){stop();consecutiveFailures=0;healthHistory.length=0;lastErrorMessage='';const account=key();if(account)storage.removeItem(account);fillSettings();status('Translation server disconnected.');}
        async function translate(text,sourceLang,targetLang,parent,opts={}){
            const preSaved=settings(),account=key();
            if(!preSaved)return null;
            const validPair=(sourceLang==='en'&&targetLang==='ka')||(preSaved.type==='llm'&&sourceLang==='ka'&&targetLang==='en');
            if(!validPair)return null;
            parent?.throwIfAborted();
            return enqueueSerial(async()=>{
                parent?.throwIfAborted();
                const saved=settings();
                if(!saved||key()!==account)return null;
                const modelProfile=classifyLocalModelProfile(saved.model||'');
                const timeoutMs=Number.isFinite(Number(opts?.timeoutMs))&&Number(opts.timeoutMs)>0?Number(opts.timeoutMs):modelProfile.timeoutMs;
                const startedAt=now();
                const maxAttempts=2;
                for(let attempt=1;attempt<=maxAttempts;attempt++){
                    parent?.throwIfAborted();
                    const own=new AbortController();controller=own;
                    let hardTimer;
                    const onParent=()=>own.abort(parent.reason);
                    if(parent)parent.addEventListener('abort',onParent,{once:true});
                    let lastStatus=0;
                    try{
                        hardTimer=setTimeout(()=>own.abort(timeoutError(`Local translation timed out after ${Math.round(timeoutMs/1000)}s.`)),Math.max(1,timeoutMs));
                        status('Local model is translating…');
                        let translatedText=null;
                        if(saved.type==='llm'){
                            const base=normalizeEndpoint(saved.url);
                            const chatUrl=base.endsWith('/v1')?base+'/chat/completions':base+'/v1/chat/completions';
                            const targetName=targetLang==='ka'?'natural, literary Georgian':'natural, idiomatic English';
                            const sourceName=sourceLang==='ka'?'Georgian':'English';
                            const sysParts=[`You are an expert bilingual literary translator from ${sourceName} into ${targetName}. Output ONLY the translated text with preserved formatting and paragraph breaks.`];
                            if(opts?.chapterBrief)sysParts.push(String(opts.chapterBrief).trim().slice(0,modelProfile.fullChapterBrief?1400:500));
                            if(opts?.glossary)sysParts.push('[Book Glossary]\n'+String(opts.glossary).trim().slice(0,900)+'\n[/Book Glossary]');
                            if(opts?.packGuidance)sysParts.push('[Active Knowledge Pack Guidance]\n'+String(opts.packGuidance).trim().slice(0,modelProfile.forSmallModel?800:1800)+'\n[/Active Knowledge Pack Guidance]');
                            const userParts=[];
                            if(opts?.contextBefore)userParts.push(`[Preceding Context]: ${String(opts.contextBefore).slice(-320)}`);
                            if(opts?.chunkHints)userParts.push(String(opts.chunkHints).trim());
                            userParts.push(`Translate the following text from ${sourceName} into ${targetName}. Output ONLY the translated text with preserved formatting.\n\n${text}`);
                            const modelKey=`${base}|${saved.model||''}`;
                            const sendRequest=async(allowThinkingKwargs)=>{
                                const sendKwargs=Boolean(allowThinkingKwargs&&modelProfile.reasoning&&!unsupportedTemplateModels.has(modelKey));
                                const body={
                                    ...(saved.model?{model:saved.model}:{}),
                                    messages:[
                                        {role:'system',content:sysParts.join('\n\n')},
                                        {role:'user',content:userParts.join('\n\n')}
                                    ],
                                    temperature:modelProfile.recommendedTemperature,
                                    max_tokens:Math.min(8192,Math.max(1024,text.length*3)),
                                    stream:false,
                                    ...(sendKwargs?{chat_template_kwargs:{enable_thinking:false}}:{})
                                };
                                const res=await fetchImpl(chatUrl,{
                                    method:'POST',
                                    headers:{'Content-Type':'application/json',...(saved.token?{Authorization:'Bearer '+saved.token}:{})},
                                    body:JSON.stringify(body),
                                    signal:own.signal
                                });
                                return {res,sentKwargs:sendKwargs};
                            };
                            let {res,sentKwargs}=await sendRequest(true);
                            if(!res.ok&&(res.status===400||res.status===422)&&sentKwargs){
                                unsupportedTemplateModels.add(modelKey);
                                ({res}=await sendRequest(false));
                            }
                            lastStatus=res.status;
                            if(!res.ok){
                                const err=Error('Local model busy (HTTP '+res.status+'); trying another translation engine.');
                                err.httpStatus=res.status;
                                throw err;
                            }
                            const resData=await res.json();
                            translatedText=stripThinking(resData.choices?.[0]?.message?.content||'')||null;
                        }else{
                            const response=await fetchImpl(normalizeEndpoint(saved.url)+'/translate',{method:'POST',headers:{'Content-Type':'application/json',...(saved.token?{Authorization:'Bearer '+saved.token}:{})},body:JSON.stringify({text,source_lang:sourceLang,target_lang:targetLang}),signal:own.signal});
                            lastStatus=response.status;
                            if(!response.ok){
                                const err=Error(response.status===429?'Local model busy; trying another translation engine.':'Local model unavailable; trying another translation engine.');
                                err.httpStatus=response.status;
                                throw err;
                            }
                            const data=await response.json();
                            translatedText=data.success===true&&typeof data.translated==='string'?data.translated:null;
                        }
                        own.signal.throwIfAborted();
                        if(key()!==account)return null;
                        if(translatedText)recordHealth(true,now()-startedAt,translatedText.length);
                        status('Local translation complete.');
                        return translatedText;
                    }catch(error){
                        clearTimeout(hardTimer);
                        if(parent)parent.removeEventListener('abort',onParent);
                        if(controller===own)controller=null;
                        parent?.throwIfAborted();
                        const httpStatus=Number(error?.httpStatus||lastStatus||0);
                        const isTransient=[429,502,503,504].includes(httpStatus)||error?.isTimeout||error?.name==='TimeoutError'||/ECONNRESET|socket hang up|disconnect|timed out/i.test(String(error?.message||''));
                        if(attempt<maxAttempts&&isTransient){
                            await sleepWithSignal(retryBackoffMs*attempt,parent);
                            const alive=await probeLiveness(saved,parent);
                            if(alive)continue;
                        }
                        recordHealth(false,now()-startedAt,0,error?.message||'Local model unavailable.');
                        status(error?.message||'Local model unavailable.');
                        return null;
                    }finally{
                        clearTimeout(hardTimer);
                        if(parent)parent.removeEventListener('abort',onParent);
                        if(controller===own)controller=null;
                    }
                }
                return null;
            },parent);
        }
        return {connect,enable,disable,stop,fillSettings,translate,enabled:()=>Boolean(settings()),classifyLocalModelProfile,stripThinking,getModelProfile,getHealthMetrics};
    }
    return {create,normalizeEndpoint,classifyLocalModelProfile,stripThinking};
});
