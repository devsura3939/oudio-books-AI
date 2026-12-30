(function (root, factory) {
    const api = factory();
    root.EngbotBookStructure = api;
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.EngbotBookStructure = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const wordCount = text => text.trim().split(/\s+/u).filter(Boolean).length;
    function heading(line) {
        const t = line.trim(), lower = t.toLowerCase();
        if (!t || t.length > 100 || /\.{2,}|….*\d+\s*$/.test(t)) return false;
        return /^(chapter|part|book|section|volume)\s+(\d+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine|ten)(?!\p{L})/iu.test(t)
            || /^(?:глава|часть|книга|раздел|том)\s+(?:\d+|[ivxlcdm]+|первая|вторая|третья|четв[её]ртая|пятая|шестая|седьмая|восьмая|девятая|десятая)(?!\p{L})/iu.test(t)
            || /^(?:пролог|эпилог|введение|предисловие|послесловие|оглавление)\s*[:—–-]?\s*$/iu.test(t)
            || /^(prologue|epilogue|introduction|preface|foreword|afterword|appendix|conclusion|contents|table of contents|dedication|acknowledgements?)\s*[:—–-]?\s*$/iu.test(t)
            || /^(თავი|ნაწილი|წიგნი|კარი)\s+(\d+|[ivxlcdm]+|[ა-ჰ]|პირველი|მეორე|მესამე|მეოთხე|მეხუთე|მეექვსე|მეშვიდე|მერვე|მეცხრე|მეათე|მეთერთმეტე|მეთორმეტე|მეცამეტე|მეთოთხმეტე|მეთხუთმეტე|მეთექვსმეტე|მეჩვიდმეტე|მეთვრამეტე|მეცხრამეტე|მეოცე)(?!\p{L})/u.test(lower)
            || /^(პირველი|მეორე|მესამე|მეოთხე|მეხუთე|მეექვსე|მეშვიდე|მერვე|მეცხრე|მეათე)\s+თავი/u.test(lower)
            || /^(შესავალი|წინასიტყვაობა|ბოლოსიტყვაობა|დასკვნა|დანართი|პროლოგი|ეპილოგი|სარჩევი|მიძღვნა)\s*[:—–-]?\s*$/u.test(lower);
    }
    const ACAD_NUSX_MAP = {
        a:'ა', b:'ბ', g:'გ', d:'დ', e:'ე', v:'ვ', z:'ზ', T:'თ', i:'ი', k:'კ', l:'ლ',
        m:'მ', n:'ნ', o:'ო', p:'პ', J:'ჟ', r:'რ', s:'ს', t:'ტ', u:'უ', f:'ფ', q:'ქ',
        R:'ღ', y:'ყ', S:'შ', C:'ჩ', c:'ც', Z:'ძ', w:'წ', W:'ჭ', x:'ხ', j:'ჯ', h:'ჰ'
    };
    const ACAD_NUSX_FONT_RE = /acad|litnusx|acadnusx|acadmtavr|geo[_ -]?(?:times|arial|sylfaen|nusx)|bpg[_ -]?nusx|nusx/i;
    function isAcadNusxFont(fontName) {
        return !!(fontName && ACAD_NUSX_FONT_RE.test(String(fontName)));
    }
    function decodeAcadNusx(text) {
        if (!text || typeof text !== 'string') return '';
        let out = '';
        for (let i = 0; i < text.length; i++) {
            const ch = text[i];
            out += ACAD_NUSX_MAP[ch] || ch;
        }
        return out;
    }
    function sanitizeText(str) {
        if (!str || typeof str !== 'string') return '';
        var s = typeof str.toWellFormed === 'function' ? str.toWellFormed() : str.replace(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g, '');
        return s.replace(/\u0000/g, '').replace(/\\u0000/gi, '').replace(/\x0C/g, '\n').replace(/[\x00-\x08\x0B\x0E-\x1F\x7F]/g, '');
    }
    function pageLines(content) {
        const rows = [];
        const styles = (content && content.styles && typeof content.styles === 'object') ? content.styles : {};
        for (const item of content.items || []) {
            if (typeof item.str !== 'string' || !item.str) continue;
            let text = sanitizeText(item.str);
            if (!text) continue;
            const styleInfo = item.fontName ? styles[item.fontName] : null;
            const fontLabel = (styleInfo && styleInfo.fontFamily ? styleInfo.fontFamily : '') + ' ' + (item.fontName || '');
            if (isAcadNusxFont(fontLabel) && /[a-zTRSCZWJ]/.test(text) && !/[\u10A0-\u10FF]/.test(text)) {
                text = decodeAcadNusx(text);
            }
            const x = item.transform?.[4] || 0, y = item.transform?.[5] || 0;
            const size = Math.abs(item.transform?.[3] || item.height || 10);
            let row = rows.find(r => Math.abs(r.y - y) < Math.max(2, size * 0.25));
            if (!row) { row = { y, size, parts: [] }; rows.push(row); }
            row.parts.push({ text, x, end: x + (item.width || text.length * size * 0.5), size });
        }
        rows.sort((a, b) => b.y - a.y);
        const gaps = [];
        for (const row of rows) {
            row.parts.sort((a, b) => a.x - b.x);
            for (let i = 1; i < row.parts.length; i++) {
                const left = row.parts[i - 1].end, right = row.parts[i].x;
                if (right - left > Math.max(36, row.size * 3)) gaps.push({ left, right });
            }
        }
        // Repeated empty vertical space identifies two columns; sparse headings never create a column.
        const candidate = gaps.map(g => ({ x: (g.left + g.right) / 2, count: gaps.filter(h => (g.left + g.right) / 2 > h.left && (g.left + g.right) / 2 < h.right).length }))
            .sort((a, b) => b.count - a.count)[0];
        const gutter = candidate?.count >= Math.max(3, rows.length * 0.4) ? candidate.x : null;
        const join = parts => parts.reduce((text, item, i) => text + (i && !/\s$/.test(text) && !/^\s/.test(item.text) && item.x - parts[i - 1].end > item.size * 0.12 ? ' ' : '') + item.text, '').trim();
        const render = list => list.map((r, i) => (i && list[i - 1].y - r.y > Math.max(r.size, list[i - 1].size) * 2.5 ? '\n' : '') + join(r.parts)).filter(Boolean).join('\n');
        if (gutter === null) return render(rows);
        const columns = rows.filter(r => r.parts.some(p => p.end < gutter) && r.parts.some(p => p.x > gutter));
        const top = Math.max(...columns.map(r => r.y)), bottom = Math.min(...columns.map(r => r.y));
        const body = rows.filter(r => r.y <= top && r.y >= bottom);
        return [render(rows.filter(r => r.y > top)), render(body.map(r => ({ ...r, parts: r.parts.filter(p => p.x < gutter) }))),
            render(body.map(r => ({ ...r, parts: r.parts.filter(p => p.x >= gutter) }))), render(rows.filter(r => r.y < bottom))].filter(Boolean).join('\n\n');
    }
    async function outline(doc) {
        const out = [];
        async function visit(items, depth = 0) {
            for (const item of items || []) {
                try {
                    const dest = typeof item.dest === 'string' ? await doc.getDestination(item.dest) : item.dest;
                    if (Array.isArray(dest) && dest[0] != null) {
                        const index = typeof dest[0] === 'number' ? dest[0] : await doc.getPageIndex(dest[0]);
                        if (index >= 0 && index < doc.numPages) out.push({ page: index + 1, title: sanitizeText(String(item.title || '')).trim(), depth });
                    }
                } catch (_) { /* Malformed outline entries do not discard page text. */ }
                await visit(item.items, depth + 1);
            }
        }
        try { await visit(await doc.getOutline()); } catch (_) {}
        // Include outline destinations across hierarchy levels (e.g. Parts and their Chapters).
        // For entries sharing the same page, prefer the deeper/more specific chapter entry or combine them.
        const byPage = new Map();
        const sorted = [...out].filter(x => x && x.title && x.page > 0).sort((a, b) => a.depth - b.depth || a.page - b.page);
        for (const item of sorted) {
            const existing = byPage.get(item.page);
            if (!existing) {
                byPage.set(item.page, item);
            } else if (item.depth > existing.depth) {
                const combinedTitle = /^(?:part|book|volume|ნაწილი|ტომი)\b/i.test(existing.title)
                    ? `${existing.title} — ${item.title}`
                    : item.title;
                byPage.set(item.page, { ...item, title: combinedTitle });
            }
        }
        return [...byPage.values()].sort((a, b) => a.page - b.page);
    }
    function structure(pages, { isKa = false, outline = [] } = {}) {
        const list = pages.map((p, i) => ({ ...p, index: p.index ?? i + 1 })).filter(p => typeof p.text === 'string');
        const edgeCounts = new Map();
        for (const p of list) {
            const lines = p.text.split('\n').map(l => l.trim()).filter(Boolean);
            for (const line of new Set([...lines.slice(0, 2), ...lines.slice(-2)])) edgeCounts.set(line, (edgeCounts.get(line) || 0) + 1);
        }
        const chapters = []; let current;
        const push = () => {
            if (current?.text.trim()) {
                current.text = sanitizeText(current.text).trim();
                current.title = sanitizeText(current.title || '').trim();
                current.word_count = wordCount(current.text);
                current.estimated_duration_sec = Math.round(current.word_count / 140 * 60);
                if (isKa) current.text_ka = current.text;
                chapters.push({ ...current, id: chapters.length + 1 });
            }
        };
        const begin = (title, page, method) => { push(); current = { title, text: '', firstPage: page, lastPage: page, structure_method: method }; };
        const hasOutline = outline.length > 0;
        let headingCount = 0;
        for (const page of list) {
            const entry = outline.find(e => e.page === page.index);
            if (entry) begin(entry.title, page.index, 'pdf-outline');
            if (!current) begin(isKa ? 'შესავალი ნაწილი' : 'Opening', page.index, hasOutline ? 'pdf-outline' : 'page');
            if (current.text) {
                const trimmedCur = current.text.trimEnd();
                const endsTerminal = /[.!?…჻]["'”’»“\])}]?\s*$/u.test(trimmedCur);
                const curDangling = /[,;:—–-]\s*$/u.test(trimmedCur) ||
                    /(?<![\p{L}\p{N}_])(?:the|a|an|and|or|of|to|in|on|at|by|for|with|as|is|was|were|that|this|his|her|its|their|და|თუ|რომ|როგორც|მაგრამ|ხოლო|ან)\s*$/iu.test(trimmedCur);
                current.text = trimmedCur + ((!endsTerminal || curDangling) ? ' ' : '\n\n');
            }
            for (const line of page.text.split('\n')) {
                // Page numbers and repeated running headers are retained as text, never promoted to chapters.
                if (!hasOutline && heading(line) && (edgeCounts.get(line.trim()) || 0) < 3) { begin(line.trim(), page.index, 'heading'); headingCount++; }
                current.text += line + '\n';
                current.lastPage = page.index;
            }
        }
        push();
        if (!hasOutline && !headingCount) {
            chapters.length = 0;
            for (let i = 0; i < list.length; i += 8) {
                const group = list.slice(i, i + 8), text = group.map(p => p.text).join('\n\n').trim();
                if (!text) continue;
                const firstPage = group[0].index, lastPage = group.at(-1).index;
                const words = wordCount(text);
                chapters.push({ id: chapters.length + 1, title: `${isKa ? 'გვერდები' : 'Pages'} ${firstPage}–${lastPage}`, text, ...(isKa ? { text_ka: text } : {}), firstPage, lastPage, structure_method: 'page', word_count: words, estimated_duration_sec: Math.round(words / 140 * 60) });
            }
        }
        return { chapters, pageCount: list.length, method: hasOutline ? 'pdf-outline' : headingCount ? 'heading' : 'page', emptyPages: list.filter(p => !p.text.trim()).map(p => p.index) };
    }
    function needsOcr(text) {
        const raw = String(text || '');
        if (/\uFFFD/.test(raw)) return true;
        const trimmed = raw.trim();
        if (!trimmed) return true;
        const letters = (trimmed.match(/\p{L}/gu) || []).length;
        if (letters >= 20) return false;
        if (heading(trimmed)) return false;
        if (/^(?:the\s+end|finis|fin|end|contents|dedication)\b/i.test(trimmed)) return false;
        return true;
    }
    function textDocument(input, markdown = false) {
        let text = sanitizeText(input).replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n');
        const meta = {};
        const front = markdown && /^---[ \t]*\n([\s\S]{1,4000}?)\n---[ \t]*(?:\n|$)/.exec(text);
        if (front) {
            for (const line of front[1].split('\n')) {
                const field = /^(title|author|lang|language):\s*(.+)$/i.exec(line);
                if (field) meta[field[1].toLowerCase()] = field[2].trim().replace(/^(['"])(.*)\1$/,'$2');
            }
            if (Object.keys(meta).length) text = text.slice(front[0].length);
        }
        const head = text.trimStart().slice(0,1000).split('\n').slice(0,5).map(x=>x.trim());
        const first = head[0].replace(/^#\s+/,'');
        const by = head.find(line=>/^(?:by|written by|автор|ავტორი):?\s+\S/i.test(line));
        if (by) meta.author ||= by.replace(/^(?:by|written by|автор|ავტორი):?\s+/i,'');
        if ((by || (markdown && /^#\s/.test(head[0]))) && first.length < 160 && !heading(first) && first !== by) meta.title ||= first;
        return {text, title:meta.title, author:meta.author, language:meta.lang || meta.language};
    }
    function textChapters(text, markdown, language, title) {
        const ka = language === 'ka';
        const blocks = [];
        let name = title, lines = [];
        function flush() {
            // The reader displays the book and section headings above the body.
            // Remove only exact leading duplicates when substantive prose follows.
            let start = 0;
            while (start < lines.length && (!lines[start].trim() || lines[start].trim() === name ||
                lines[start].trim() === title)) start++;
            let rest = lines.slice(start === lines.length ? 0 : start).join('\n').trim();
            lines = [];
            let part = 1;
            while (rest) {
                // Keep a heading-free novel from becoming one massive pagination / TTS task.
                let end = rest.length;
                if (end > 18000) {
                    const window = rest.slice(0,18000);
                    end = Math.max(window.lastIndexOf('\n'),window.lastIndexOf('. ')+1);
                    if (end < 9000) end = window.lastIndexOf(' ');
                    if (end < 9000) end = /[\uD800-\uDBFF]/.test(window.at(-1)) ? 17999 : 18000;
                }
                const body = rest.slice(0,end).trim();
                rest = rest.slice(end).trimStart();
                const words = wordCount(body);
                blocks.push({id:blocks.length+1, title:name + (part===1?'':' · '+part), text:body,
                    ...(ka?{text_ka:body}:{}),word_count:words, estimated_duration_sec:Math.round(words*60/140)});
                part++;
            }
        }
        let headingOnly = false;
        for (const raw of text.split('\n')) {
            const md = markdown && /^#{1,3}\s+(.{1,150}?)\s*#*\s*$/.exec(raw);
            const line = md ? md[1] : raw;
            if (md || heading(line)) {
                if (!headingOnly) flush();
                name = line.trim();
                headingOnly = true;
            } else if (line.trim()) headingOnly = false;
            lines.push(line);
        }
        flush();
        return blocks;
    }
    return { textDocument, textChapters, heading, pageLines, outline, structure, needsOcr, sanitizeText, isAcadNusxFont, decodeAcadNusx };
});
