(function(root,factory){
    const api=factory();
    if(typeof module==='object'&&module.exports)module.exports=api;
    if(root)root.EngbotProviders=api;
})(typeof window!=='undefined'?window:null,function(){
    let lastFailure=null;
    // Only provider names and deadlines are retained. A segment reset must not
    // undo quota backoff. Settings changes clear the deadlines immediately.
    const paused = new Map();
    function pause(provider, status, code) {
        const ms = [401,402,403].includes(status) ? 30*60000
            : status === 429 ? 5*60000
            : status >= 500 || code === 'network' || code === 'timeout' ? 90000 : 0;
        if (ms) paused.set(provider, Date.now()+ms);
    }
    function ready(provider) { return !(paused.get(provider)>Date.now()); }
    function credential(value) {
        if (typeof value !== 'string') return '';
        const key = value.trim();
        if (!key || /[\s*•…]|^\$\{|^(?:null|undefined|false|none|n\/a|redacted|placeholder|x{4,}|your[_-].*key.*)$/i.test(key)) return '';
        return key;
    }
    // Explicit choices stay pinned. Auto uses small models for ordinary prose
    // and the larger Groq model for demanding work in Quality.
    function translationModels(provider, selected, task) {
        const pinned = String(selected || '').trim();
        if (provider === 'Groq') {
            if (pinned) return [pinned];
            const large = task?.mode === 'quality' && task.demanding;
            return [large ? 'openai/gpt-oss-120b' : 'openai/gpt-oss-20b'];
        }
        if (provider === 'Gemini') {
            if (!task?.pinnedProvider && task?.mode === 'budget' && !pinned.endsWith('flash-lite')) {
                return ['gemini-3.1-flash-lite','gemini-3.5-flash-lite'];
            }
            return [...new Set([pinned || 'gemini-3.5-flash-lite', 'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'])].slice(0,2);
        }
        return pinned ? [pinned] : [];
    }
    function translationRoutes(settings, route = {}, free = false, task = null) {
        if (free || route.kind === 'local' || route.kind === 'server') return [];
        const want = id => route.kind !== 'cloud' || route.provider === 'any' || route.provider === id;
        const routes = [];
        const add = (id,name,configured) => {
            if (configured && want(id) && ready(name)) routes.push(name);
        };
        const custom = credential(settings.customKey) && credential(settings.customModel) && /^https?:\/\//i.test(settings.customUrl || '');
        add('custom','Custom provider',custom);
        const gemini = credential(settings.gemini);
        add('gemini','Gemini',gemini && !/^(?:gsk_|sk-|xai-)/i.test(gemini));
        add('groq','Groq',credential(settings.groq) && !/^xai-/i.test(settings.groq));
        add('grok','Grok',credential(settings.grok) && !/^(?:gsk_|AIza|sk-)/i.test(settings.grok));
        add('openrouter','OpenRouter',credential(settings.openrouter));
        add('mistral','Mistral',credential(settings.mistral));
        // The server may hold a copy of the same key. Never retry it via a proxy.
        add('gemini','Server Gemini',!gemini && settings.serverGemini === true);
        if (task && route.kind !== 'local') {
            // Cost is unknown on a custom URL. Never infer pricing from the name.
            const order = task.mode === 'budget'
                ? ['Groq','Gemini','Mistral','OpenRouter','Custom provider','Grok','Server Gemini']
                : ['Gemini','Groq','Mistral','OpenRouter','Custom provider','Grok','Server Gemini'];
            return routes.sort((a,b)=>order.indexOf(a)-order.indexOf(b));
        }
        return routes;
    }
    function messageFor(provider,status,code){
        const why=code==='timeout'?'request timed out. Retry this segment.'
            :code==='network'?'could not be reached. Check your connection or browser access.'
            :status===401?'rejected the API key. Check the saved key.'
            :status===402?'requires available credits.'
            :status===413?'cannot accept this request within its token budget. Use a provider with a larger limit.'
            :status===403?'denied access. Check the key permissions and model access.'
            :status===429?'reached its quota or rate limit. Retry after the provider limit resets.'
            :status===404?'could not find the selected model or endpoint.'
            :status===400||status===422?'rejected the request or model settings.'
            :status>=500?'is temporarily unavailable. Retry this segment.'
            :code==='incomplete'?'returned incomplete output. Retry this segment.'
            :'returned an invalid response. Retry this segment.';
        return `${provider} ${why}`;
    }
    function emit(event){if(typeof window!=='undefined')window.dispatchEvent(new CustomEvent('engbot-provider-status',{detail:event}));}
    function fail(provider,code,status=0){
        lastFailure={provider,code,status,message:messageFor(provider,status,code)};
        emit({phase:'failed',...lastFailure});return lastFailure;
    }
    async function request(url,init={},meta={}){
        const hostname=new URL(url,typeof location!=='undefined'?location.href:'http://localhost').hostname;
        const provider=meta.provider||({'generativelanguage.googleapis.com':'Gemini','api.groq.com':'Groq','openrouter.ai':'OpenRouter','api.elevenlabs.io':'ElevenLabs','api.mistral.ai':'Mistral'}[hostname]||'AI provider');
        const ctrl=new AbortController();const timer=setTimeout(()=>ctrl.abort(),meta.timeoutMs||45000);
        const signal=init.signal?AbortSignal.any([init.signal,ctrl.signal]):ctrl.signal;
        emit({phase:'requesting',provider});
        try{
            const priority=init.priority||meta.priority||'auto';
            const response=await (meta.fetchImpl||fetch)(url,{...init,signal,priority});
            // Keep the deadline active until the payload is received, including audio.
            const body=await response.arrayBuffer();
            if(!response.ok){pause(provider,response.status,'http');fail(provider,'http',response.status);}
            else {lastFailure=null;emit({phase:'responded',provider});}
            return new Response([204,205,304].includes(response.status)?null:body,{status:response.status,statusText:response.statusText,headers:response.headers});
        }catch(error){
            if (!init.signal?.aborted) pause(provider,0,'network');
            fail(provider,ctrl.signal.aborted||['AbortError','TimeoutError'].includes(error.name)?'timeout':'network');
            throw error;
        }finally{clearTimeout(timer);}
    }
    async function firstValid(providers,{signal,validate=()=>true,timeoutMs=12000,budgetMs=Infinity}={}) {
        const deadline=Date.now()+budgetMs;
        for (const provider of providers) {
            signal?.throwIfAborted();
            const left=deadline-Date.now();
            if (left<=0) break;
            if (provider.translation && !ready(provider.name)) continue;
            const controller=new AbortController();
            const attempt=signal?AbortSignal.any([signal,controller.signal]):controller.signal;
            let timer,abort;
            try {
                const result=await Promise.race([
                    Promise.resolve().then(()=>{attempt.throwIfAborted();return provider.run(attempt);}).catch(()=>null),
                    new Promise(resolve=>{timer=setTimeout(()=>{
                        if(provider.translation) pause(provider.name,0,'timeout');
                        fail(provider.name,'timeout');controller.abort();resolve(null);
                    },Math.min(left,provider.timeoutMs || timeoutMs));}),
                    new Promise(resolve=>{abort=()=>resolve(null);attempt.addEventListener('abort',abort,{once:true});}),
                ]);
                signal?.throwIfAborted();
                if(result!==null && result!==undefined && validate(result))return result;
                if(result!==null && result!==undefined)fail(provider.name,'invalid');
            } finally {clearTimeout(timer);attempt.removeEventListener('abort',abort);controller.abort();}
        }
        return null;
    }
    function createSpeechBuffer(synthesize,limit=6){
        const entries=new Map();
        return {
            get(key,payload){
                if(entries.has(key))return entries.get(key).promise;
                const controller=new AbortController();
                const entry={controller};
                entry.promise=Promise.resolve().then(()=>{controller.signal.throwIfAborted();return synthesize(payload,controller.signal);}).then(blob=>{controller.signal.throwIfAborted();return blob;}).catch(error=>{if(entries.get(key)===entry)entries.delete(key);throw error;});
                entries.set(key,entry);
                while(entries.size>limit){const oldest=entries.keys().next().value;entries.get(oldest).controller.abort();entries.delete(oldest);}
                return entry.promise;
            },
            clear(){for(const entry of entries.values())entry.controller.abort();entries.clear();},
            get size(){return entries.size;}
        };
    }
    return {translationRoutes,translationModels,credential,clearBackoff:()=>paused.clear(),request,firstValid,fail,messageFor,createSpeechBuffer,getFailure:()=>lastFailure,reset:()=>{lastFailure=null;}};
});
