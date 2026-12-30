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
            ['#214953','#0b2b36','#ffcb87','#75cdb8'],
            ['#8a4250','#471d36','#ffda97','#dc8486'],
            ['#315583','#142548','#ffdfaa','#8cb4dd'],
            ['#315942','#102e2a','#f9cd79','#89b89a'],
            ['#604779','#2d2346','#ffb77c','#b2a1d5']
        ];
        let hash = 0;
        for (let i = 0; i < cleanTitle.length; i++) hash = ((hash << 5) - hash + cleanTitle.charCodeAt(i)) | 0;
        const [top, bot, accent, accent2] = palettes[Math.abs(hash) % palettes.length];
        const words = cleanTitle.split(/\s+/).filter(Boolean);
        const lines = [];
        let line = '';
        for (const word of words) {
            const next = line ? `${line} ${word}` : word;
            if (next.length > 14 && line) {
                lines.push(line);
                line = word;
                if (lines.length === 3) break;
            } else {
                line = next;
            }
        }
        if (line && lines.length < 4) lines.push(line);
        if (!lines.length) lines.push('Untitled book');
        if (lines.length === 4 && words.join(' ').length > lines.join(' ').length) {
            lines[3] = lines[3].replace(/[\s,.…]+$/, '') + '…';
        }
        const startY = 170 - (lines.length - 1) * 22;
        const titleTspans = lines.map((l, idx) =>
            `<tspan x="206" y="${startY + idx * 46}">${escapeSvgText(l.length > 14 ? l.slice(0, 13)+'…' : l)}</tspan>`
        ).join('');
        const cleanAuthor = String(author || '').trim();
        const authorEl = cleanAuthor && cleanAuthor !== 'Unknown author'
            ? `<text x="206" y="282" text-anchor="middle" fill="#cbd5e1" font-family="Inter,system-ui,sans-serif" font-size="20" opacity="0.82">${escapeSvgText(cleanAuthor.slice(0, 30))}</text>`
            : '';
        const svg =
            `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 600" width="400" height="600">` +
            `<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="${top}"/><stop offset="100%" stop-color="${bot}"/></linearGradient>` +
            `<linearGradient id="sp" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#ffffff" stop-opacity="0.16"/><stop offset="55%" stop-color="#000000" stop-opacity="0.45"/><stop offset="100%" stop-color="#000000" stop-opacity="0"/></linearGradient></defs>` +
            `<rect width="400" height="600" fill="url(#bg)"/>` +
            `<rect width="24" height="600" fill="url(#sp)"/>` +
            `<rect x="33" y="22" width="344" height="556" fill="none" stroke="${accent}" stroke-opacity=".6" stroke-width="2"/>` +
            `<path d="M175 60H237M206 51v18" stroke="${accent}" stroke-width="3"/>` +
            `<circle cx="206" cy="429" r="82" fill="${accent}"/>` +
            `<path d="M24 379 Q140 371 231 485 T400 418V600H24Z" fill="${accent2}"/>` +
            `<path d="M24 509 Q125 529 236 442 T400 378V600H24Z" fill="${bot}" opacity=".88"/>` +
            `<path d="M35 490 Q136 511 227 431 T377 353 M35 567H377" fill="none" stroke="${accent}" stroke-width="2"/>` +
            `<text text-anchor="middle" fill="#f8fafc" font-family="Georgia,serif" font-size="36" font-weight="600">${titleTspans}</text>` +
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
            || 'Untitled book';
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
                // Batch imports have their own progress, cancellation and per-file errors.
                // Do not share the single-upload promise or swallow parser exceptions.
                if(name==='handleFileUpload' && args[1]?.check) return original.apply(this,args);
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
