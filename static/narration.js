(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.EngbotNarration = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const ROMAN_VALUES = { I: 1, V: 5, X: 10, L: 50, C: 100 };
    const EN_ORDINALS = {
        1: 'First', 2: 'Second', 3: 'Third', 4: 'Fourth', 5: 'Fifth',
        6: 'Sixth', 7: 'Seventh', 8: 'Eighth', 9: 'Ninth', 10: 'Tenth',
        11: 'Eleventh', 12: 'Twelfth', 13: 'Thirteenth', 14: 'Fourteenth', 15: 'Fifteenth',
        16: 'Sixteenth', 17: 'Seventeenth', 18: 'Eighteenth', 19: 'Nineteenth', 20: 'Twentieth',
        21: 'Twenty-First', 22: 'Twenty-Second', 23: 'Twenty-Third', 24: 'Twenty-Fourth',
        25: 'Twenty-Fifth', 26: 'Twenty-Sixth', 27: 'Twenty-Seventh', 28: 'Twenty-Eighth',
        29: 'Twenty-Ninth', 30: 'Thirtieth'
    };
    const SCALE_WORDS = {
        t: 'trillion', tn: 'trillion',
        b: 'billion', bn: 'billion',
        m: 'million', mn: 'million',
        k: 'thousand'
    };
    const CURRENCY_WORDS = { '$': 'dollars', '€': 'euros', '£': 'pounds', '₾': 'lari' };
    const QUOTED_DIALOGUE_RE = /(?:"[^"\n]{2,}"|“[^”\n]{2,}”|„[^“”\n]{2,}[“”]|«[^»\n]{2,}»)/u;

    function parseRoman(token) {
        if (!token || !/^[IVXLC]+$/.test(token)) return null;
        let total = 0;
        let prev = 0;
        for (let i = token.length - 1; i >= 0; i--) {
            const val = ROMAN_VALUES[token[i]];
            if (!val) return null;
            if (val < prev) total -= val;
            else { total += val; prev = val; }
        }
        if (total < 1 || total > 99) return null;
        const tens = ['', 'X', 'XX', 'XXX', 'XL', 'L', 'LX', 'LXX', 'LXXX', 'XC'][Math.floor(total / 10)];
        const ones = ['', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX'][total % 10];
        return (tens + ones) === token ? total : null;
    }

    // Native Georgian voices model phrase intonation. Preserve the author's
    // punctuation instead of fabricating English-style rising pitch or commas.
    function normalize(text) {
        return String(text || '').normalize('NFC').replace(/\r\n?/g, '\n')
            .replace(/[\t \u00a0]+/g, ' ').replace(/ *\n */g, '\n').trim();
    }
    function terminal(text) {
        return normalize(text).replace(/["'”’»“\])}]+$/gu, '').trimEnd();
    }
    function sentenceType(text) {
        const t = terminal(text);
        if (/\?$/.test(t)) return 'question';
        if (/!$/.test(t)) return 'exclamation';
        if (/(?:\.{3}|…)$/.test(t)) return 'suspense';
        if (/^["“„«—–]/u.test(normalize(text))) return 'dialogue';
        return 'statement';
    }
    function discourseIntent(text) {
        const clean = normalize(text).replace(/\s+/g, ' ');
        if (!clean) return 'neutral';
        const t = terminal(clean);
        if (/\?$/.test(t)) return 'question';
        if (/!$/.test(t)) return 'exclamation';
        if (/(?:\.{3}|…)$/.test(t)) return 'reflective';
        if (/^["“„«—–]/u.test(clean) || QUOTED_DIALOGUE_RE.test(clean)) return 'dialogue';
        if (clean.length > 140) return 'reflective';
        return 'neutral';
    }
    function prosodyAdjustment(text, opts = {}) {
        const intent = discourseIntent(text);
        const isKa = String(opts.lang || '').toLowerCase().startsWith('ka')
            || /[\u10A0-\u10FF\u1C90-\u1CBF]/.test(String(text || ''));
        const voiceLower = String(opts.voice || '').toLowerCase();
        let rateDelta = 0;
        let pitchDelta = 0;
        if (intent === 'dialogue') {
            rateDelta = isKa ? 1 : 2;
            pitchDelta = 1;
        } else if (intent === 'reflective') {
            rateDelta = -3;
            pitchDelta = -1;
        } else if (intent === 'question') {
            rateDelta = isKa ? 0 : 1;
            pitchDelta = isKa ? 1 : 2;
        } else if (intent === 'exclamation') {
            rateDelta = 2;
            pitchDelta = isKa ? 1 : 2;
        }
        if (voiceLower.includes('andrew')) {
            pitchDelta = 0;
        }
        return { intent, rateDelta, pitchDelta };
    }
    function normalizeUniversalPauses(text) {
        let out = normalize(text);
        if (!out) return '';
        out = out.replace(/\[\s*\d+\s*\]/g, '')
            .replace(/\s*\(([^()]{2,80})\)/g, ', $1,')
            .replace(/[*_#~|]/g, '')
            .replace(/…+/g, '...')
            .replace(/\.{4,}/g, '...')
            .replace(/\.\.\.(?=[\p{L}\p{N}])/gu, '... ')
            .replace(/\s+[—–]\s+/g, ', ')
            .replace(/(\w)--+(\w)/g, '$1, $2')
            .replace(/\s+--+\s+/g, ', ')
            .replace(/(\w)[—–](\w)/g, '$1, $2')
            .replace(/([\p{L}\p{N}])([:;])([\p{L}])/gu, '$1$2 $3')
            .replace(/,\./g, '.')
            .replace(/;\./g, ';')
            .replace(/,\s*,+/g, ',')
            .replace(/([.!?])\s*,+/g, '$1')
            .replace(/,\s*([.!?])/g, '$1')
            .replace(/[ \t]+([.,;:!?])/g, '$1')
            .replace(/[ \t]+/g, ' ')
            .trim();
        return out;
    }
    function shapeEnglishUtterance(text) {
        let out = normalize(text);
        if (!out) return '';
        out = out.replace(/\[\s*\d+\s*\]/g, '')
            .replace(/([$€£₾])\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(T|tn|B|bn|M|mn|K)\b/gi, (_, sym, amt, scale) => {
                return `${amt} ${SCALE_WORDS[scale.toLowerCase()]} ${CURRENCY_WORDS[sym]}`;
            })
            .replace(/₾\s*(\d+(?:,\d{3})*(?:\.\d+)?)\b/g, '$1 lari')
            .replace(/\b(\d+(?:,\d{3})*(?:\.\d+)?)\s*₾/g, '$1 lari')
            .replace(/(-?\d+(?:\.\d+)?)\s*°\s*C\b/g, '$1 degrees Celsius')
            .replace(/(-?\d+(?:\.\d+)?)\s*°\s*F\b/g, '$1 degrees Fahrenheit')
            .replace(/(\d+(?:\.\d+)?)\s*%/g, '$1 percent')
            .replace(/\be\.g\.(?:\s*,)?/gi, 'for example,')
            .replace(/\bi\.e\.(?:\s*,)?/gi, 'that is,')
            .replace(/\bvs\.\s+/gi, 'versus ')
            .replace(/\bapprox\.\s+/gi, 'approximately ')
            .replace(/\betc\.(?!\w)/gi, 'etcetera')
            .replace(/\bFig\.\s*(\d+)/g, 'Figure $1')
            .replace(/\bCh\.\s*(\d+|[IVXLC]+)\b/g, 'Chapter $1')
            .replace(/\bVol\.\s*(\d+|[IVXLC]+)\b/g, 'Volume $1')
            .replace(/\bNo\.\s*(\d+)\b/g, 'Number $1')
            .replace(/\bpp\.\s*(\d+)\s*[-–—]\s*(\d+)/g, 'pages $1 to $2')
            .replace(/\bpp\.\s*(\d+)/g, 'pages $1')
            .replace(/\bp\.\s*(\d+)/g, 'page $1')
            .replace(/\b(Chapter|Part|Book|Volume|Act|Scene|Section)\s+([IVXLC]+)\b/g, (full, label, rom) => {
                const val = parseRoman(rom);
                return val !== null ? `${label} ${val}` : full;
            })
            .replace(/\b(King|Queen|Emperor|Empress|Pope|Tsar|Czar|Prince|Duke)\s+(?:([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+)?([IVX]+)\b/g, (full, title, name, rom) => {
                if (!name && rom === 'I') return full;
                const val = parseRoman(rom);
                if (val === null || !EN_ORDINALS[val]) return full;
                return name ? `${title} ${name} the ${EN_ORDINALS[val]}` : `${title} the ${EN_ORDINALS[val]}`;
            });
        return normalizeUniversalPauses(out);
    }
    function shapeGeorgianUtterance(text) {
        let out = normalize(text);
        if (!out) return '';
        out = out.replace(/[\u1C90-\u1CBA\u1CBD-\u1CBF]/g, ch => String.fromCharCode(ch.charCodeAt(0) - 0x0BC0));
        out = out.replace(/[\u200B-\u200D\uFEFF\uFB50-\uFDFF\uFE70-\uFEFE]/g, '')
            .replace(/\[\s*\d+\s*\]/g, '')
            .replace(/(?<![ა-ჰ])და\s*ა\.\s*შ\.(?![ა-ჰ])/g, 'და ასე შემდეგ')
            .replace(/(?<![ა-ჰ])ძვ\.?\s*წ\.?(?:\s*აღ\.?)?(?![ა-ჰ])/g, 'ძველი წელთაღრიცხვით')
            .replace(/(?<![ა-ჰ])ახ\.?\s*წ\.?(?:\s*აღ\.?)?(?![ა-ჰ])/g, 'ახალი წელთაღრიცხვით')
            .replace(/(?<![ა-ჰ])ე\.\s*ი\.(?![ა-ჰ])/g, 'ესე იგი')
            .replace(/(?<![ა-ჰ])მაგ\.(?![ა-ჰ])/g, 'მაგალითად')
            .replace(/(?<![ა-ჰ])წწ\.(?![ა-ჰ])/g, 'წლებში')
            .replace(/(?<![ა-ჰ])გვ\.(?![ა-ჰ])/g, 'გვერდი')
            .replace(/(პირველი|მეორე|მესამე|მეოთხე|მეხუთე|მეექვსე|მეშვიდე|მერვე|მეცხრე|მეათე|მე[ა-ჰ]+ე|ოცდაპირველი|ოცდამე[ა-ჰ]+ე)\s+ს\.(?![ა-ჰ])/g, '$1 საუკუნე')
            .replace(/\s*\(([^()]{2,80})\)/g, ', $1,')
            .replace(/([ა-ჰ])[„“”«»"]([ა-ჰ])/g, '$1 $2')
            .replace(/[„“”«»"`]/g, '')
            .replace(/([ა-ჰ])(?:[—–]|--+)([ა-ჰ])/g, '$1, $2')
            .replace(/\s*(?:[—–]|--+)\s+/g, ', ')
            .replace(/\s+(?:[—–]|--+)/g, ',')
            .replace(/\s+-\s+/g, ', ')
            .replace(/([ა-ჰ])-\s+([ა-ჰ])/g, '$1, $2')
            .replace(/([ა-ჰ])\s+-([ა-ჰ])/g, '$1, $2')
            .replace(/([.,!?])\s*-\s+/g, '$1 ')
            .replace(/([ა-ჰ]{5,})-([ა-ჰ]{5,})/g, '$1 $2')
            .replace(/჻/g, '.')
            .replace(/…+/g, '...')
            .replace(/\.{4,}/g, '...')
            .replace(/\.\.\.(?=[ა-ჰA-Za-z])/g, '... ')
            .replace(/([ა-ჰ])([:;,])([ა-ჰ])/g, '$1$2 $3')
            .replace(/([ა-ჰ])\s+(მაგრამ|თუმცა|თუმცაღა|ხოლო|რადგანაც|რადგან|ვინაიდან|როდესაც|სანამ|ვიდრე|რომელიც|რომელსაც|რათა)(?![ა-ჰ])/g, '$1, $2')
            .replace(/[*_#~|]/g, '')
            .replace(/,\s*,+/g, ',')
            .replace(/([.!?])\s*,+/g, '$1')
            .replace(/,\s*([.!?])/g, '$1')
            .replace(/^[,\s]+/, '')
            .replace(/[ \t]+/g, ' ')
            .trim();
        return out;
    }
    function shapeUtterance(text, lang = '') {
        const lc = String(lang || '').toLowerCase();
        if (lc.startsWith('ka') || (!lc && /[\u10A0-\u10FF\u1C90-\u1CBF]/.test(String(text || '')))) {
            return shapeGeorgianUtterance(text);
        }
        if (!lc || lc.startsWith('en')) {
            return shapeEnglishUtterance(text);
        }
        return normalizeUniversalPauses(text);
    }
    function pauseMs(text, speed = 1) {
        const t = terminal(text);
        // Calibrated for natural human audiobook breathing rhythm on top of studio trailing pad:
        // distinct paragraph breaths, thoughtful suspense/question beats, crisp clause flow,
        // scaling down smoothly at accelerated playback speeds (1.25x, 1.5x, 2.0x).
        const gap = /\n\s*\n\s*$/.test(String(text)) ? 95
            : /(?:\.{3}|…)$/.test(t) ? 45 : /[?!]$/.test(t) ? 34 : /[.჻]$/.test(t) ? 18
                : /[;:]$/.test(t) ? 10 : /[,—–]$/.test(t) ? 6 : 2;
        const spd = Math.max(0.5, Math.min(3, Number(speed) || 1));
        const speedScale = spd > 1.0 ? Math.pow(spd, 1.7) : spd;
        return Math.max(1, Math.round(gap / speedScale));
    }
    function chunks(text, limit = 200) {
        if (!Number.isInteger(limit) || limit < 2) throw new Error('Invalid speech chunk limit');
        let rest = normalize(text);
        const out = [];
        while (rest.length > limit) {
            let cut = rest.lastIndexOf(' ', limit);
            if (cut < limit / 3) cut = limit;
            // Never split a surrogate pair (e.g. emoji) between requests.
            if (/[\uD800-\uDBFF]/.test(rest[cut - 1])) cut--;
            out.push(rest.slice(0, cut));
            rest = rest.slice(cut).trimStart();
        }
        if (rest) out.push(rest);
        return out;
    }
    return {
        normalize,
        terminal,
        sentenceType,
        discourseIntent,
        prosodyAdjustment,
        shapeGeorgianUtterance,
        shapeEnglishUtterance,
        shapeUtterance,
        pauseMs,
        chunks
    };
});
