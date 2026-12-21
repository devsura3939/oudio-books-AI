(function(root,factory) {
    const api=factory();
    if(typeof module==='object'&&module.exports) module.exports=api;
    else root.EngbotUI=api;
})(typeof globalThis!=='undefined'?globalThis:this,function(){
    function createLibraryCache(getOwner, load, ttl=10000) {
        let saved=null, pending=null, generation=0;
        return {
            invalidate(){saved=null;pending=null;generation++;},
            async read(){
                const owner=getOwner(), revision=generation;
                if(saved?.owner===owner&&Date.now()-saved.at<ttl) return saved.books;
                if(pending?.owner===owner) return pending.promise;
                const promise=Promise.resolve().then(load).then(books=>{
                    if(getOwner()!==owner) return [];
                    if(generation===revision) saved={owner,books,at:Date.now()};
                    return books;
                }).finally(()=>{if(pending?.promise===promise) pending=null;});
                pending={owner,promise};
                return promise;
            }
        };
    }
    function displayTitle(title) {
        return String(title||'Untitled book').replace(/\*{2}/g,'').replace(/_/g,' ')
            .replace(/^Final\s+/i,'').replace(/\s+Final(?=\s*(?:\(|$))/i,'').replace(/\b\d+x\d+\b/gi,'').replace(/\s+/g,' ').trim() || 'Untitled book';
    }
    function escapeSvgText(text) {
        return String(text||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
    }
    function createFallbackCoverDataUri(title, author='') {
        const cleanTitle = displayTitle(title);
        const palettes = [
            ['#101d35', '#070c17', '#3ef4c8', '#60a5fa'],
            ['#2a1522', '#0b060a', '#f3c969', '#fb7185'],
            ['#0f2620', '#060e0b', '#5eead4', '#34d399'],
            ['#171b36', '#080914', '#7dd3fc', '#a78bfa'],
            ['#261c14', '#0b0806', '#fbbf24', '#f59e0b'],
            ['#201429', '#09060d', '#e879f9', '#60a5fa']
        ];
        let hash = 0;
        for (let i = 0; i < cleanTitle.length; i++) hash = ((hash << 5) - hash + cleanTitle.charCodeAt(i)) | 0;
        const [top, bot, accent, accent2] = palettes[Math.abs(hash) % palettes.length];
        const words = cleanTitle.split(/\s+/).filter(Boolean);
        const lines = [];
        let line = '';
        for (const word of words) {
            const next = line ? `${line} ${word}` : word;
            if (next.length > 18 && line) {
                lines.push(line);
                line = word;
                if (lines.length === 3) break;
            } else {
                line = next;
            }
        }
        if (line && lines.length < 4) lines.push(line);
        if (!lines.length) lines.push('EngBot Book');
        if (lines.length === 4 && words.join(' ').length > lines.join(' ').length) {
            lines[3] = lines[3].replace(/[\s,.…]+$/, '') + '…';
        }
        const startY = 250 - (lines.length - 1) * 18;
        const titleTspans = lines.map((l, idx) =>
            `<tspan x="206" y="${startY + idx * 40}">${escapeSvgText(l.slice(0, 22))}</tspan>`
        ).join('');
        const cleanAuthor = String(author || '').trim();
        const authorEl = cleanAuthor && cleanAuthor !== 'Unknown author'
            ? `<text x="206" y="476" text-anchor="middle" fill="#cbd5e1" font-family="Inter,system-ui,sans-serif" font-size="16" opacity="0.82">${escapeSvgText(cleanAuthor.slice(0, 30))}</text>`
            : '';
        const svg =
            `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 600" width="400" height="600">` +
            `<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="${top}"/><stop offset="100%" stop-color="${bot}"/></linearGradient>` +
            `<linearGradient id="sp" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#ffffff" stop-opacity="0.16"/><stop offset="55%" stop-color="#000000" stop-opacity="0.45"/><stop offset="100%" stop-color="#000000" stop-opacity="0"/></linearGradient></defs>` +
            `<rect width="400" height="600" fill="url(#bg)"/>` +
            `<rect width="24" height="600" fill="url(#sp)"/>` +
            `<circle cx="206" cy="240" r="142" fill="none" stroke="${accent}" stroke-opacity="0.22" stroke-width="1.5"/>` +
            `<circle cx="206" cy="240" r="98" fill="none" stroke="${accent2}" stroke-opacity="0.18" stroke-width="1.2"/>` +
            `<text x="206" y="88" text-anchor="middle" fill="${accent}" font-family="monospace" font-size="11" letter-spacing="3" font-weight="700">ENGBOT EDITION</text>` +
            `<text text-anchor="middle" fill="#f8fafc" font-family="Georgia,serif" font-size="30" font-weight="600">${titleTspans}</text>` +
            `${authorEl}` +
            `<line x1="146" y1="520" x2="266" y2="520" stroke="${accent}" stroke-opacity="0.45" stroke-width="2" stroke-linecap="round"/>` +
            `</svg>`;
        return 'data:image/svg+xml;charset=UTF-8,' + encodeURIComponent(svg);
    }
    function applyCoverFallback(img) {
        if (!img || img.tagName !== 'IMG') return false;
        if (img.dataset && img.dataset.fallbackApplied === '1') return false;
        if (img.id === 'dockCover') {
            img.classList?.add('hidden');
            const fb = typeof document !== 'undefined' ? document.getElementById('dockCoverFallback') : null;
            if (fb) fb.classList?.remove('hidden');
            if (img.dataset) img.dataset.fallbackApplied = '1';
            return true;
        }
        if (img.id === 'catchMeUpCover') {
            img.classList?.add('hidden');
            const icon = typeof document !== 'undefined' ? document.getElementById('catchMeUpCoverIcon') : null;
            if (icon) icon.classList?.remove('hidden');
            if (img.dataset) img.dataset.fallbackApplied = '1';
            return true;
        }
        const isCover = img.id === 'heroCover'
            || (typeof img.closest === 'function' && Boolean(img.closest('.studio-book-cover, #scanShelfGrid')));
        if (!isCover) return false;
        if (img.dataset) img.dataset.fallbackApplied = '1';
        const card = typeof img.closest === 'function' ? img.closest('.studio-book, .glass-card') : null;
        const headingTitle = card?.querySelector?.('h4')?.textContent
            || (img.id === 'heroCover' && typeof document !== 'undefined' ? document.getElementById('heroTitle')?.textContent : '')
            || (img.getAttribute?.('alt') || '').replace(/\s*cover$/i, '')
            || 'EngBot Book';
        let nextSrc = '';
        if (typeof window !== 'undefined' && typeof window.generateDynamicStudioCover === 'function') {
            try { nextSrc = window.generateDynamicStudioCover(headingTitle) || ''; } catch (_) { nextSrc = ''; }
        }
        img.src = nextSrc || createFallbackCoverDataUri(headingTitle);
        img.classList?.add('is-fallback-cover');
        return true;
    }
    function ensureCoverImages() {
        if (typeof document === 'undefined') return;
        const hero = document.getElementById('heroCover');
        if (hero) {
            const rawSrc = (hero.getAttribute?.('src') || '').trim();
            if (!rawSrc || rawSrc === 'undefined' || rawSrc === 'null') {
                applyCoverFallback(hero);
            }
        }
    }
    function nextPaint(){return new Promise(resolve=>{
        if(typeof requestAnimationFrame==='function'&&document.visibilityState==='visible') requestAnimationFrame(()=>setTimeout(resolve,0));
        else setTimeout(resolve,0);
    });}
    const pendingActions=new Map();
    function run(key,label,operation,button){
        if(pendingActions.has(key)) return pendingActions.get(key);
        const status=document.getElementById('studioActionStatus');
        if(status){status.hidden=false;status.textContent=label;}
        const wasDisabled=button?.disabled;
        if(button){button.disabled=true;button.setAttribute('aria-busy','true');}
        const promise=nextPaint().then(operation).finally(()=>{
            pendingActions.delete(key);
            if(button){button.disabled=wasDisabled;button.removeAttribute('aria-busy');}
            if(status&&!pendingActions.size) status.hidden=true;
        });
        pendingActions.set(key,promise);
        return promise;
    }
    let installed=false;
    function install(){
        if(installed||typeof document==='undefined') return;
        installed=true;
        const drawer=document.getElementById('mobileNavDrawer');
        if(drawer) drawer.inert=!drawer.classList.contains('active');
        document.addEventListener('keydown',event=>{
            if(event.key!=='Escape') return;
            const overflowMenu=document.getElementById('readerOverflowMenu');
            if(overflowMenu&&!overflowMenu.classList.contains('hidden')){
                window.closeReaderOverflowMenu?.();
                document.getElementById('btnReaderOverflow')?.focus?.();
                event.preventDefault();
                event.stopPropagation();
                return;
            }
            const toc=document.getElementById('tocDrawer');
            if(toc&&toc.classList.contains('active')){
                window.closeToCDrawer?.();
                document.querySelector('[aria-label="Table of Contents"]')?.focus?.();
                event.preventDefault();
                event.stopPropagation();
                return;
            }
            const navDrawer=document.getElementById('mobileNavDrawer');
            if(navDrawer&&navDrawer.classList.contains('active')){
                window.closeMobileNav?.();
                document.querySelector('[aria-label="Open menu"]')?.focus?.();
                event.preventDefault();
                event.stopPropagation();
                return;
            }
            const eg2Modal=document.getElementById('eg2DocModal');
            if(eg2Modal&&!eg2Modal.classList.contains('hidden')){
                window.EmbeddingGemmaStudio?.closeInspect?.();
                event.preventDefault();
                event.stopPropagation();
            }
        });
        document.addEventListener('error',event=>{
            if(event&&event.target&&event.target.tagName==='IMG'){
                applyCoverFallback(event.target);
            }
        },true);
        ensureCoverImages();
        const actions={handleFileUpload:'Importing your book…',exportCurrentBookPDF:'Preparing your PDF…',startWholeBookTranslation:'Translating your book…'};
        Object.entries(actions).forEach(([name,label])=>{
            const original=window[name];
            if(typeof original!=='function'||original._engbotWrapped) return;
            const wrapped=function(...args){
                const activeEl=document.activeElement;
                const button=(activeEl&&typeof activeEl.closest==='function')?activeEl.closest('button'):null;
                return run(name,label,()=>original.apply(this,args),button).catch(error=>{
                    const msg=(error&&error.message)||(typeof error==='string'&&error)||'Please try again.';
                    if(typeof window.showToast==='function') window.showToast(msg,'error');
                    else console.error(error);
                });
            };
            wrapped._engbotWrapped=true;
            window[name]=wrapped;
        });
        let timer;
        ['searchInput','mobileShelfSearch'].forEach(id=>{
            const inputEl=document.getElementById(id);
            if(!inputEl||(inputEl.dataset&&inputEl.dataset.engbotSearchBound==='1')) return;
            if(inputEl.dataset) inputEl.dataset.engbotSearchBound='1';
            inputEl.addEventListener('input',event=>{
                clearTimeout(timer);
                const query=event.target.value;
                ['searchInput','mobileShelfSearch'].forEach(other=>{
                    const field=document.getElementById(other);
                    if(field&&field!==event.target&&field.value!==query) field.value=query;
                });
                if(typeof window.debouncedRenderDigitalShelf==='function'){
                    window.debouncedRenderDigitalShelf(query);
                } else {
                    timer=setTimeout(()=>window.renderDigitalShelf?.(query),120);
                }
            });
        });
        document.querySelectorAll('[data-shelf-language]').forEach(button=>{
            if(button.dataset&&button.dataset.engbotFilterBound==='1') return;
            if(button.dataset) button.dataset.engbotFilterBound='1';
            button.addEventListener('click',()=>{
                document.querySelectorAll('[data-shelf-language]').forEach(item=>item.setAttribute('aria-pressed',String(item===button)));
                window.renderDigitalShelf?.(document.getElementById('searchInput')?.value||document.getElementById('mobileShelfSearch')?.value||'');
            });
        });
    }
    if(typeof window!=='undefined'&&typeof document!=='undefined'){
        if(document.readyState==='loading') window.addEventListener('DOMContentLoaded',install,{once:true});
        else install();
    }
    return {createLibraryCache,displayTitle,nextPaint,run,createFallbackCoverDataUri,applyCoverFallback,ensureCoverImages,install};
});
