(function (root, factory) {
    const api = factory();
    root.EngbotEnglishLinguistics = api;
    if (typeof module === 'object' && module.exports) {
        module.exports = api;
    }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    // ═══════════════════════════════════════════════════════════════════════════
    // ENGBOT ENGLISH LINGUISTIC KNOWLEDGE BASE & PARSER ENGINE v1.0.0
    // Publication-grade English grammar, OCR reconstruction, and linguistic rules.
    // Provides:
    // - Typography & ligature repair (fi, fl, ffi, ffl, ft, st)
    // - Spaced-out heading and title reconstruction (C H A P T E R -> CHAPTER)
    // - Contraction restoration and punctuation normalization
    // - OCR letter & digit confusion resolution (rn->m, cl->d, vv->w, 1->l/I, 0->o)
    // - English-aware quality scoring that protects short headings/epigraphs
    // - Seamless tier-escalation to server-side AI model (/api/parse-page)
    // ═══════════════════════════════════════════════════════════════════════════

    const COMMON_ENGLISH_WORDS = new Set([
        "the", "be", "is", "was", "are", "were", "been", "to", "of", "and", "a", "in", "that", "have", "has", "had", "i", "it", "for", "not", "on", "with",
        "he", "as", "you", "do", "does", "did", "at", "this", "but", "his", "by", "from", "they", "we", "say", "said", "her",
        "she", "or", "an", "will", "my", "one", "all", "would", "there", "their", "what", "so", "up",
        "out", "if", "about", "who", "get", "which", "go", "me", "when", "make", "can", "like", "time",
        "no", "just", "him", "know", "take", "people", "into", "year", "your", "good", "some", "could",
        "them", "see", "other", "than", "then", "now", "look", "only", "come", "its", "over", "think",
        "also", "back", "after", "use", "two", "how", "our", "work", "first", "well", "way", "even",
        "new", "want", "because", "any", "these", "give", "day", "most", "us", "chapter", "part",
        "book", "prologue", "epilogue", "introduction", "preface", "contents", "modern", "burn", "from",
        "clear", "close", "while", "where", "thought", "through", "before", "should", "between", "under",
        "never", "always", "something", "nothing", "everything", "himself", "herself", "themselves",
        "little", "great", "world", "again", "still", "night", "water", "head", "hand", "eyes", "life",
        "end", "story", "man", "woman", "place", "found", "long", "began", "told", "asked", "knew", "text", "paragraph"
    ]);

    const SPACED_HEADINGS = [
        "CHAPTER", "PART", "BOOK", "PROLOGUE", "EPILOGUE", "PREFACE",
        "FOREWORD", "INTRODUCTION", "CONTENTS", "CONCLUSION", "AFTERWORD",
        "APPENDIX", "DEDICATION", "ACKNOWLEDGEMENTS", "ACKNOWLEDGMENT", "THE END",
        "VOLUME", "SECTION",
        "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN",
        "ELEVEN", "TWELVE", "THIRTEEN", "FOURTEEN", "FIFTEEN", "SIXTEEN", "SEVENTEEN", "EIGHTEEN", "NINETEEN", "TWENTY",
        "FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH"
    ];

    const ENGLISH_OCR_CONFUSIONS = [
        [/\bbum\b/gi, 'burn'],
        [/\bbuming\b/gi, 'burning'],
        [/\bbumed\b/gi, 'burned'],
        [/\bmodem\b/gi, 'modern'],
        [/\bcom\b(?=\s+(?:cob|flakes|field|crop|bread))/gi, 'corn'],
        [/\bfom\b/gi, 'from'],
        [/\btum\b/gi, 'turn'],
        [/\btumed\b/gi, 'turned'],
        [/\btuming\b/gi, 'turning'],
        [/\bmoming\b/gi, 'morning'],
        [/\bdear\b(?=\s+(?:sky|water|view|glass|day|blue))/gi, 'clear'],
        [/\bdosely\b/gi, 'closely'],
        [/\bvv(\w+)/gi, 'w$1'],
        [/(\w+)vv\b/gi, '$1w'],
        [/\bvvith\b/gi, 'with'],
        [/\bvvas\b/gi, 'was'],
        [/\bvvere\b/gi, 'were'],
        [/\bvvell\b/gi, 'well'],
        [/\bvvh(\w+)/gi, 'wh$1']
    ];

    function fixEnglishLigatures(text) {
        if (!text) return "";
        return String(text)
            .replace(/\uFB00/g, "ff")
            .replace(/\uFB01/g, "fi")
            .replace(/\uFB02/g, "fl")
            .replace(/\uFB03/g, "ffi")
            .replace(/\uFB04/g, "ffl")
            .replace(/\uFB05/g, "ft")
            .replace(/\uFB06/g, "st")
            .replace(/ﬁ/g, "fi")
            .replace(/ﬂ/g, "fl")
            .replace(/ﬀ/g, "ff")
            .replace(/ﬃ/g, "ffi")
            .replace(/ﬄ/g, "ffl");
    }

    function reconstructSpacedHeadings(text) {
        if (!text) return "";
        let res = text;
        for (const word of SPACED_HEADINGS) {
            const letters = word.split('');
            const spacedPat = '(?<![A-Za-z])' + letters.map(ch => ch === ' ' ? '\\s+' : ch).join('\\s+') + '(?![A-Za-z])';
            try {
                res = res.replace(new RegExp(spacedPat, 'gi'), word);
            } catch (_) {}
        }
        res = res.replace(/([A-Z]+)\s{2,}([A-Z]+)/g, '$1 $2');
        return res;
    }

    function repairEnglishContractions(text) {
        if (!text) return "";
        let t = text;
        // Require explicit apostrophe OR horizontal whitespace so ordinary English words
        // (were, well, its, hell, shell, shed, wed, ill, id, lets, cant, wont) are NEVER mutated!
        const contractions = [
            [/\b([Dd]on|[Dd]oesn|[Dd]idn|[Ww]ouldn|[Cc]ouldn|[Ss]houldn|[Ww]asn|[Ww]eren|[Hh]asn|[Hh]aven|[Hh]adn|[Ww]on|[Cc]an|[Ii]sn|[Aa]ren)(?:[ \t]*['’`][ \t]*|[ \t]+)t\b/g, "$1't"],
            [/\b([Ii]t|[Tt]hat|[Tt]here|[Ww]hat|[Hh]e|[Ss]he|[Hh]ow|[Ww]ho)(?:[ \t]*['’`][ \t]*|[ \t]+)s\b/g, "$1's"],
            [/\b([Ii]|[Yy]ou|[Ww]e|[Tt]hey)(?:[ \t]*['’`][ \t]*|[ \t]+)ve\b/g, "$1've"],
            [/\b([Ii]|[Yy]ou|[Hh]e|[Ss]he|[Ww]e|[Tt]hey)(?:[ \t]*['’`][ \t]*|[ \t]+)ll\b/g, "$1'll"],
            [/\b([Ii]|[Yy]ou|[Hh]e|[Ss]he|[Ww]e|[Tt]hey)(?:[ \t]*['’`][ \t]*|[ \t]+)d\b/g, "$1'd"],
            [/\b([Yy]ou|[Ww]e|[Tt]hey)(?:[ \t]*['’`][ \t]*|[ \t]+)re\b/g, "$1're"],
            [/\b([Ii])(?:[ \t]*['’`][ \t]*|[ \t]+)m\b/g, "I'm"],
            [/\blet(?:[ \t]*['’`][ \t]*|[ \t]+)s\b/g, "let's"],
            [/\bLet(?:[ \t]*['’`][ \t]*|[ \t]+)s\b/g, "Let's"],
            [/\bo(?:[ \t]*['’`][ \t]*|[ \t]+)clock\b/g, "o'clock"],
            [/\bO(?:[ \t]*['’`][ \t]*|[ \t]+)clock\b/g, "O'clock"]
        ];

        for (const [pat, repl] of contractions) {
            t = t.replace(pat, repl);
        }

        // Isolated lowercase 'l' acting as pronoun 'I' before common verbs
        t = t.replace(/(^|\s)l(?=\s+(?:am|was|will|have|had|would|could|should|think|know|said|saw|felt|went|did)\b)/g, '$1I');
        return t;
    }

    function rescueCorruptedEnglishOcr(text) {
        if (!text || typeof text !== 'string') return text || "";
        let t = text;
        t = t.replace(/\b(We|we|They|they|There|there|You|you|Who|who|Which|which)\s+we['’]re\b/g, '$1 were');
        t = t.replace(/\b([A-Za-z]{3,}s)\s+we['’]re\s+(crammed|wrong|right|born|made|built|founded|created|called|known|named|used|told|given|taken|sent|left|found|lost|dead|alive|forced|driven|caught|held|kept|brought|broken|hidden|covered|filled|crowded|packed|dressed|seated|standing|waiting|looking|marching|wandering|traveling|travelling|only|never|merely|simply)\b/g, '$1 were $2');
        t = t.replace(/\b([Ww])e['’]ll-(known|schooled|worn|made|established|founded|defined|documented|written|read|paid|off|being|meaning|mannered|educated|trained|dressed|kept|lit|loved|liked|behaved|intentioned|organized|prepared|received|respected|spoken|thought|timed|to-do|traveled|travelled|versed|adjusted|balanced|built|chosen|connected|deserved|developed|disposed|done|earned|equipped|fed|formed|grounded|informed|integrated|managed|matched|placed|planned|positioned|preserved|proportioned|protected|rounded|run|seasoned|suited|supported|tested|tuned|understood|used)\b/g, '$1ell-$2');
        t = t.replace(/\b([Aa])s\s+we['’]ll\s+as\b/g, '$1s well as');
        t = t.replace(/\b([Aa])s\s+we['’]ll(?=[.,;:!?\)\]]|\s*$)/g, '$1s well');
        t = t.replace(/\b(very|quite|pretty|fairly|remarkably|exceedingly|exceptionally|perfectly|sufficiently|equally|just\s+as|may\s+as|might\s+as|all\s+too|doing|done|went|works?|worked|knew|known|all\s+is)\s+we['’]ll\b/gi, '$1 well');
        t = t.replace(/\b([Ww])e['’]ll\s+(enough|over|beyond|above|below|within|before|after|worth|aware|and\s+truly)\b/g, '$1ell $2');
        t = t.replace(/\b([Ii])t['’]s\s+(own|members|disciples|founders|authors|leaders|citizens|inhabitants|customers|users|employees|workers|products|services|profits|revenues|shares|origins|borders|walls|gates|doors|windows|streets|roads|colonies|allies|enemies|rivals|competitors|predecessors|successors|consequences|effects|results|secrets|laws|rules|principles|methods|wings|eyes|hands|feet|branches|roots|leaves|pages|chapters|words|lines|depths|heights|limits|bounds|edges|margins|air\s+pollution|\d+-year)\b/g, '$1ts $2');
        t = t.replace(/\bI(\d)(st|nd|rd|th)\b/g, '1$1$2');
        t = t.replace(/\b([1-9])o(th)\b/g, '$10$2');
        t = t.replace(/\b([2-9])i(st)\b/g, '$11$2');
        t = t.replace(/\bI(\d{2})os\b/g, '1$10s');
        t = t.replace(/\b(1\d|20)(\d)os\b/g, '$1$20s');
        t = t.replace(/\bI(ife|ived|iving|ike|iked|ikely|ittle|ong|onger|ongest|ook|ooked|ooking|ove|oved|oving|ight|ighted|ast|asted|eft|ine|ines|ater|atest|earn|earned|earning|ead|eading|eaders?|eadership|evel|evels|et|etter|etters|ost|ose|osing|arge|arger|argest|ocal|ow|ower|owest|aws?|and|ands|anguage|anguages)\b/g, 'l$1');
        t = t.replace(/\b([Ii])n-\s+(sight|sights|stitution|stitutions|stitutional|itiative|itiatives|fluence|fluences|dividual|dividuals|terest|terests|formation|tegrity|spiration|tuition|tuitive)\b/g, '$1n$2');
        t = t.replace(/\b(self|well|servant|high|low|long|short|day|face|non|co|ever|here)-\s+([a-z]{2,})\b/gi, '$1-$2');
        t = t.replace(/\b([Ss])ervantleaders\b/g, '$1ervant-leaders');
        t = t.replace(/\b([Ss])ervantleader\b/g, '$1ervant-leader');
        t = t.replace(/\b([Ss])ervantleadership\b/g, '$1ervant-leadership');
        t = t.replace(/\b([Ss])ervantfirst\b/g, '$1ervant-first');
        t = t.replace(/\b([Pp])lausiblyargued\b/g, '$1lausibly argued');
        t = t.replace(/\b([Ee])verthreatened\b/g, '$1ver-threatened');
        t = t.replace(/\b([Hh])ereand-now\b/g, '$1ere-and-now');
        t = t.replace(/\b([Dd])ayto-day\b/g, '$1ay-to-day');
        t = t.replace(/\b([Ss])eparate-fromcommunity\b/g, '$1eparate-from-community');
        t = t.replace(/\b([Pp])eoplebuilding\b/g, '$1eople-building');
        t = t.replace(/\b([Pp])eopleuser\b/g, '$1eople-user');
        t = t.replace(/(^|[\n,;:(\[—–]\s*)([BCDEFGHJKLMNPQRSTUVWXYZ])\s+([A-Z]{4,})\b/g, '$1$2$3');
        return t;
    }

    function cleanEnglishOcr(text) {
        if (!text || typeof text !== 'string') return text || "";
        let t = typeof text.toWellFormed === 'function' ? text.toWellFormed() : text.replace(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g, '');
        t = t.replace(/\u0000/g, '').replace(/\\u0000/gi, '').replace(/\x0C/g, '\n').replace(/[\x00-\x08\x0B\x0E-\x1F\x7F]/g, '');
        t = fixEnglishLigatures(t);
        t = reconstructSpacedHeadings(t);

        // Strip repeated scanner loops (IIII, =====, -----, _____)
        t = t.replace(/([A-Za-z0-9=+_\-|])\1{4,}/g, ' ');
        t = t.replace(/(?:^|\s)[=+|/_#%*~<>]{1,3}(?=\s|$)/g, ' ');

        // Strip standalone running PDF page footer lines (e.g. "The Servant as Leader Page 7") in multi-line text
        if (t.includes('\n')) {
            t = t.replace(/^[ \t]*(?!(?:See|On|Turn|Read|Go|From|In|At|By|Compare|Refer)\b)[^\n.!?]{3,80}\s+Page\s+\d{1,4}[ \t]*\r?(?:\n|$)/gm, '');
        }

        // Rejoin soft-hyphenated line breaks (word- \n word -> wordword or compound)
        const compoundPrefixes = new Set(["self", "well", "cross", "state", "half", "co", "pre", "post", "non", "multi", "twenty", "thirty", "forty", "fifty", "servant", "high", "low", "long", "short", "ever", "here", "day", "face", "people", "decision", "goal", "institution", "value"]);
        t = t.replace(/([A-Za-z]+)[-\u2010\u2011]\s*[\r\n]+\s*([A-Za-z]+)/g, function (match, before, after) {
            if (compoundPrefixes.has(before.toLowerCase()) || /^(year|old|known|conscious|made|like)$/i.test(after)) {
                return before + '-' + after;
            }
            return before + after;
        });

        // Normalize quotes and dashes
        t = t.replace(/``/g, '"').replace(/''/g, '"');
        t = t.replace(/(^|\s)[-–—]{2,}(\s|$)/g, '$1—$2');
        t = t.replace(/([A-Za-z0-9])--([A-Za-z0-9])/g, '$1—$2');

        // Digits mixed inside letters (e.g. Th1s -> This, Eng1ish -> English, b00k -> book)
        // STRICTLY protect ordinals (19th, 20th, 21st), decades (1960s, 1760s), units (100m, 5pm, 3D),
        // and UPPERCASE alphanumeric catalog/model codes (M13, H2O, B2B, EC4P4AH).
        const protectedOrdinalUnit = /^(?:\d+(?:st|nd|rd|th)|\d{2,4}s|\d+(?:am|pm|mm|cm|km|mi|ft|in|yd|kg|mg|lb|lbs|oz|ml|gb|mb|kb|tb|hz|khz|mhz|ghz|mph|kph|fps|px|em|rem|ms|ns|hr|hrs|min|sec|deg|k|m|b|t|d|x|c|f|v|w|a|s|h|l|g))$/i;
        const protectedUpperCode = /^(?:[A-Z]{1,4}\d+[A-Z0-9]*|\d+[A-Z]{1,3})$/;
        t = t.replace(/\b(?=[A-Za-z]*[0-9])(?=[0-9]*[A-Za-z])[A-Za-z0-9]{2,}\b/g, function (w) {
            if (protectedOrdinalUnit.test(w) || protectedUpperCode.test(w)) return w;
            const digits = w.match(/[0-9]/g) || [];
            const letters = w.match(/[A-Za-z]/g) || [];
            if (digits.some(d => d !== '0' && d !== '1' && d !== '5')) return w;
            if (letters.length < digits.length) return w;
            if (letters.length === digits.length && !/^[A-Za-z][01]{2}[A-Za-z]$/.test(w)) return w;
            const vowels = new Set(['a', 'e', 'i', 'o', 'u', 'y', 'A', 'E', 'I', 'O', 'U', 'Y']);
            const chars = w.split('');
            for (let idx = 0; idx < chars.length; idx++) {
                const ch = chars[idx];
                if (ch === '0') {
                    chars[idx] = (idx === 0 && w.slice(1) === w.slice(1).toLowerCase()) ? 'O' : 'o';
                } else if (ch === '1') {
                    const prevCh = idx > 0 ? chars[idx - 1] : '';
                    const nextCh = idx < chars.length - 1 ? chars[idx + 1] : '';
                    if (prevCh && !vowels.has(prevCh) && vowels.has(nextCh)) {
                        chars[idx] = 'l';
                    } else {
                        chars[idx] = idx === 0 ? 'I' : 'i';
                    }
                } else if (ch === '5') {
                    chars[idx] = idx === 0 ? 'S' : 's';
                }
            }
            return chars.join('');
        });

        // Vertical bar | between letters:
        // cl|ear -> clear (bar artifact after cl)
        t = t.replace(/(?<![a-z])cl\|/gi, 'cl');
        t = t.replace(/c\|(?=[aeiou])/gi, 'cl');
        t = t.replace(/([A-Za-z])\|([A-Za-z])/g, '$1l$2');
        t = t.replace(/\bcll(?=ear|ose|ean|ever|oth|oud|imb)/gi, 'cl');

        // Apply contraction repairs & legacy OCR rescue
        t = repairEnglishContractions(t);
        t = rescueCorruptedEnglishOcr(t);

        // Word-level confusions
        for (const [pat, repl] of ENGLISH_OCR_CONFUSIONS) {
            t = t.replace(pat, repl);
        }

        // Spacing around punctuation (preserve dotted abbreviations like e.g., i.e., U.S.A., a.m., Ph.D., and domains)
        t = t.replace(/\s+([,.;:!?])/g, '$1');
        t = t.replace(/([,;:!?])(?=[A-Za-z])/g, '$1 ');
        const commonTlds = new Set(['com', 'org', 'net', 'edu', 'gov', 'io', 'co', 'uk', 'ge', 'de', 'fr', 'ai', 'app', 'dev', 'info', 'me', 'tv', 'us', 'eu', 'ca']);
        t = t.replace(/(?<![A-Za-z0-9])[A-Za-z0-9]+(?:\.[A-Za-z]+)+/g, function (token) {
            const segs = token.split('.');
            let out = segs[0];
            for (let i = 0; i < segs.length - 1; i++) {
                const left = segs[i];
                const right = segs[i + 1];
                const keepJoined =
                    (left.length === 1 && right.length === 1 && /^[A-Za-z]$/.test(left) && /^[A-Za-z]$/.test(right)) ||
                    ((left === 'Ph' || left === 'Ed') && (right === 'D' || right === 'M')) ||
                    (left === left.toLowerCase() && right === right.toLowerCase() && commonTlds.has(right)) ||
                    (left.toLowerCase() === 'www' && right === right.toLowerCase());
                out += (keepJoined ? '.' : '. ') + right;
            }
            return out;
        });
        t = t.replace(/[ \t]{2,}/g, ' ');

        return t.trim();
    }

    function isCleanEnglishHeading(text) {
        if (!text || typeof text !== 'string') return false;
        const t = text.trim();
        if (t.length > 80) return false;
        if (/^(?:chapter|part|book|section|act|the\s+end|epilogue|prologue|contents|volume)\b/i.test(t)) return true;
        const words = t.match(/\b[A-Za-z]+\b/g) || [];
        if (words.length >= 1 && words.length <= 6) {
            const hasCommon = words.some(w => COMMON_ENGLISH_WORDS.has(w.toLowerCase()));
            const noJunk = !/[^\w\s.,;:!?'"–—\-\(\)]/.test(t);
            return hasCommon && noJunk;
        }
        return false;
    }

    function scoreEnglishText(text) {
        if (!text || typeof text !== 'string' || !text.trim()) return 0.0;
        const t = text.trim();
        const words = t.match(/\b[A-Za-z]+\b/g) || [];
        if (!words.length) return 0.05;

        // Short clean headings or titles should NOT be flagged as unreadable!
        if (words.length <= 6 && isCleanEnglishHeading(t)) {
            return 0.95;
        }

        const totalChars = (t.match(/\S/g) || []).length;
        const latinChars = (t.match(/[A-Za-z0-9.,;:!?'"–—\-\(\)]/g) || []).length;
        const charRatio = latinChars / Math.max(1, totalChars);

        const vocabHits = words.filter(w => COMMON_ENGLISH_WORDS.has(w.toLowerCase())).length;
        const vocabRatio = vocabHits / Math.max(1, words.length);

        const singleLetters = words.filter(w => w.length === 1 && !/^[ais]$/i.test(w)).length;
        const singleRatio = singleLetters / Math.max(1, words.length);

        let score = (charRatio * 0.5) + (vocabRatio * 0.4) + Math.min(0.1, words.length / 100);
        if (singleRatio > 0.15) {
            score *= Math.max(0.1, 1.0 - (singleRatio - 0.15) * 4.0);
        }

        return Math.max(0.0, Math.min(1.0, score));
    }

    /**
     * Attempts server-side AI parsing/repairing via /api/parse-page.
     * If the server is offline or fails, falls back instantly to local cleanEnglishOcr.
     */
    async function refineWithServerAi(text, imageBlob = null, pageNumber = 1) {
        const localCleaned = cleanEnglishOcr(text);
        if (typeof fetch === 'undefined') return localCleaned;

        try {
            let imageBase64 = null;
            if (imageBlob) {
                imageBase64 = await new Promise(resolve => {
                    const reader = new FileReader();
                    reader.onloadend = () => resolve(reader.result);
                    reader.onerror = () => resolve(null);
                    reader.readAsDataURL(imageBlob);
                });
            }

            const apiBase = (typeof window !== 'undefined' && window.LUMINA_RUNTIME_CONFIG?.API_URL) ? window.LUMINA_RUNTIME_CONFIG.API_URL.replace(/\/+$/, '') : (typeof location !== 'undefined' && (location.hostname.endsWith('github.io') || location.protocol === 'file:') ? 'https://92.5.71.162.sslip.io' : '');
            const response = await fetch((apiBase || '') + '/api/parse-page', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    raw_text: localCleaned,
                    image_base64: imageBase64,
                    lang: 'en',
                    page_number: pageNumber
                }),
                signal: AbortSignal.timeout ? AbortSignal.timeout(6000) : undefined
            });

            if (response.ok) {
                const data = await response.json();
                if (data && data.success && data.text) {
                    return cleanEnglishOcr(data.text);
                }
            }
        } catch (_) {
            // Server offline or timed out; seamless local fallback
        }

        return localCleaned;
    }

    // ── Bidirectional KA -> EN Native Literary Knowledge Base, Diagnostics & Cleanup ──
    const KA_TO_EN_PREAMBLE_RE = /^\s*(?:here\s+is\s+the\s+(?:english\s+)?translation|english\s+translation|translation|revised\s+translation|corrected\s+translation|result|answer|output)\s*:\s*/i;
    const KA_SCRIPT_IN_EN_RE = /[\u10A0-\u10FF\u1C90-\u1CBF]+/g;
    const FOREIGN_SCRIPT_IN_EN_RE = /[\u0400-\u04FF\u0530-\u05FF\u0600-\u06FF\u0900-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\uFB50-\uFDFF\uFE70-\uFEFF]/;

    const KA_PARTICLE_LEAKS = [
        ['თურმე', /(?<![\u10A0-\u10FF])თურმე(?![ა-ჰ])|\bturme\b/i, 'apparently', "Untranslated Georgian evidential particle 'თურმე' leaked into English output.", "Render 'თურმე' idiomatically as 'apparently', 'evidently', or 'it turned out'."],
        ['ხომ', /(?<![\u10A0-\u10FF])ხომ(?![ა-ჰ])|\bkhom\b/i, '', "Untranslated Georgian rhetorical particle 'ხომ' leaked into English output.", "Express 'ხომ' naturally via English tag questions ('didn't you?', 'isn't it?') or 'surely/after all'."],
        ['განა', /(?<![\u10A0-\u10FF])განა(?![ა-ჰ])|\bgana\b/i, 'surely', "Untranslated Georgian rhetorical question particle 'განა' leaked into English output.", "Render 'განა' naturally via rhetorical phrasing ('surely not', 'is it really', 'could it be')."],
        ['ნეტავ', /(?<![\u10A0-\u10FF])ნეტავ(?![ა-ჰ])|\bnetav\b/i, 'I wonder', "Untranslated Georgian optative particle 'ნეტავ' leaked into English output.", "Render 'ნეტავ' naturally as 'I wonder' or 'if only'."],
        ['აბა', /(?<![\u10A0-\u10FF])აბა(?![ა-ჰ])|\baba\b/i, 'well', "Untranslated Georgian conversational particle 'აბა' leaked into English output.", "Render 'აბა' naturally as 'well', 'come now', or 'of course' depending on context."],
        ['კიდეც', /(?<![\u10A0-\u10FF])კიდეც(?![ა-ჰ])|\bkidets\b/i, 'even', "Untranslated Georgian emphatic particle 'კიდეც' leaked into English output.", "Render 'კიდეც' naturally as 'even', 'in fact', or 'actually'."],
        ['მაინც', /(?<![\u10A0-\u10FF])მაინც(?![ა-ჰ])|\bmaints\b/i, 'still', "Untranslated Georgian concessive particle 'მაინც' leaked into English output.", "Render 'მაინც' naturally as 'still', 'anyway', or 'nonetheless'."],
        ['მგონი', /(?<![\u10A0-\u10FF])მგონი(?![ა-ჰ])|\bmgoni\b/i, 'I think', "Untranslated Georgian epistemic particle 'მგონი' leaked into English output.", "Render 'მგონი' as 'I think' or 'perhaps'."],
        ['ჰოდა', /(?<![\u10A0-\u10FF])ჰოდა(?![ა-ჰ])|\bhoda\b/i, 'so', "Untranslated Georgian discourse particle 'ჰოდა' leaked into English output.", "Render 'ჰოდა' naturally as 'so' or 'well then'."],
        ['ვითომ', /(?<![\u10A0-\u10FF])ვითომ(?![ა-ჰ])|\bvitom\b/i, 'supposedly', "Untranslated Georgian skeptical particle 'ვითომ' leaked into English output.", "Render 'ვითომ' naturally as 'supposedly', 'allegedly', or 'as if'."],
    ];

    const KA_CANONICAL_PROPER_NOUNS = {
        'თბილისი': 'Tbilisi',
        'მცხეთა': 'Mtskheta',
        'სვანეთი': 'Svaneti',
        'სვეტიცხოველი': 'Svetitskhoveli',
        'ვაჟა-ფშაველა': 'Vazha-Pshavela',
        'შოთა რუსთაველი': 'Shota Rustaveli',
        'ვეფხისტყაოსანი': "The Knight in the Panther's Skin",
        'ილია ჭავჭავაძე': 'Ilia Chavchavadze',
        'აკაკი წერეთელი': 'Akaki Tsereteli',
        'გალაკტიონ ტაბიძე': 'Galaktion Tabidze',
        'ნიკოლოზ ბარათაშვილი': 'Nikoloz Baratashvili',
        'სულხან-საბა ორბელიანი': 'Sulkhan-Saba Orbeliani',
        'კონსტანტინე გამსახურდია': 'Konstantine Gamsakhurdia',
        'მიხეილ ჯავახიშვილი': 'Mikheil Javakhishvili',
        'ნოდარ დუმბაძე': 'Nodar Dumbadze',
        'ჭაბუა ამირეჯიბი': 'Chabua Amirejibi',
        'ნიკო ფიროსმანი': 'Niko Pirosmani',
        'ბათუმი': 'Batumi',
        'ქუთაისი': 'Kutaisi',
        'კახეთი': 'Kakheti',
        'ყაზბეგი': 'Kazbegi',
        'თუშეთი': 'Tusheti',
        'ხევსურეთი': 'Khevsureti',
        'მტკვარი': 'Mtkvari',
        'ალაზანი': 'Alazani',
        'გელათი': 'Gelati',
        'ვარძია': 'Vardzia',
        'დავით აღმაშენებელი': 'David the Builder',
        'თამარ მეფე': 'Queen Tamar',
        'ერეკლე II': 'Erekle II',
        'საქართველო': 'Georgia',
        'მესტია': 'Mestia',
        'სიღნაღი': 'Sighnaghi',
        'თელავი': 'Telavi',
        'გორი': 'Gori',
        'ზუგდიდი': 'Zugdidi',
        'ბორჯომი': 'Borjomi',
        'რაჭა': 'Racha',
        'იმერეთი': 'Imereti',
        'სამეგრელო': 'Samegrelo',
        'გურია': 'Guria',
        'აჭარა': 'Adjara',
        'სამცხე-ჯავახეთი': 'Samtskhe-Javakheti',
        'ალავერდი': 'Alaverdi',
        'ჯვრის მონასტერი': 'Jvari Monastery',
        'ნარიყალა': 'Narikala',
        'ბაგრატი': 'Bagrati',
    };

    const KA_CANONICAL_TRANSLITERATIONS = [
        ['თბილის', /\b(?:Tbilissi|Tbilisy|Tbilis|Thbilisi|Tblisi|Tibilisi|Tbilisis|Tiflis\s+city)\b/gi, 'Tbilisi'],
        ['მცხეთ', /\b(?:Mtskheti|Mtskhetis|Mcheta|Mtsketa|Mcxeta|Mckheta|Mtsheta|Mskheta|Mtxeta|Mtskhet)\b/gi, 'Mtskheta'],
        ['სვანეთ', /\b(?:Svanetia|Svanety|Svanet|Suaneti|Svanethi|Svanetis)\b/gi, 'Svaneti'],
        ['სვეტიცხოველ', /\b(?:Svetickhoveli|Sveticxoveli|Svetitskoveli|Svetitskhovel|Svetitskhovli|Svetischoveli|Svetishoveli|Svetitskhoueli|Svetitskhovelis)\b/gi, 'Svetitskhoveli'],
        ['ვაჟა', /\b(?:Vaja[\s-]Pshavela|Vazha\s+Pshavela|Vazha[\s-]Fshavela|Vaja[\s-]Fshavela|Vazha[\s-]Pshavel)\b/gi, 'Vazha-Pshavela'],
        ['შოთა რუსთაველ', /\b(?:Shota\s+Roustaveli|Shota\s+Rustaweli|Shotha\s+Rustaveli|Shota\s+Rustavel)\b/gi, 'Shota Rustaveli'],
        ['რუსთაველ', /\b(?:Roustaveli|Rustaweli|Rustavel|Rustavelis)\b/gi, 'Rustaveli'],
        ['ვეფხისტყაოს', /\b(?:Vepkhistqaosani|Vepkhistkaosani|Vepxistyaosani|(?:The\s+)?Leopard\s*skin|Knight\s+in\s+the\s+Tiger(?:'s|’s)?\s+Skin)\b/gi, "The Knight in the Panther's Skin"],
        ['ილია ჭავჭავაძ', /\b(?:Ilya\s+Chavchavadze|Ilia\s+Tchavtchavadze|Ilya\s+Tchavtchavadze)\b/gi, 'Ilia Chavchavadze'],
        ['ჭავჭავაძ', /\b(?:Tchavtchavadze|Chavchavadz|Chavchavadzis)\b/gi, 'Chavchavadze'],
        ['წერეთელ', /\b(?:Akaky\s+Tsereteli|Akaki\s+Cereteli|Akaki\s+Tseretel)\b/gi, 'Akaki Tsereteli'],
        ['წერეთლ', /\b(?:Cereteli|Tseretel|Tseretlis)\b/gi, 'Tsereteli'],
        ['გალაკტიონ', /\b(?:Galaktion\s+Tabidse|Galaction\s+Tabidze|Galaktion\s+Tabidz)\b/gi, 'Galaktion Tabidze'],
        ['ბარათაშვილ', /\b(?:Nikoloz\s+Baratashwili|Nikolai\s+Baratashvili|Baratashvil)\b/gi, 'Nikoloz Baratashvili'],
        ['ორბელიან', /\b(?:Sulkhan\s+Saba\s+Orbeliani|Sulxan[\s-]Saba\s+Orbeliani)\b/gi, 'Sulkhan-Saba Orbeliani'],
        ['გამსახურდი', /\b(?:Konstantine\s+Gamsakhurdia'?s\s+Gamsakhurd|Konstantin\s+Gamsakhurdia|Konstantine\s+Gamsaxurdia)\b/gi, 'Konstantine Gamsakhurdia'],
        ['ჯავახიშვილ', /\b(?:Mikhail\s+Javakhishvili|Mikheil\s+Djavakhishvili|Mikheil\s+Javaxishvili)\b/gi, 'Mikheil Javakhishvili'],
        ['დუმბაძ', /\b(?:Nodar\s+Dumbadse|Nodar\s+Dumbadz)\b/gi, 'Nodar Dumbadze'],
        ['ამირეჯიბ', /\b(?:Chabua\s+Amirejib|Tchabua\s+Amirejibi)\b/gi, 'Chabua Amirejibi'],
        ['ქუთაის', /\b(?:Kutaissi|Kutaisy|Qutaisi|Kutais|Kutaisis)\b/gi, 'Kutaisi'],
        ['ბათუმ', /\b(?:Batumy|Batoumi|Batumis)\b/gi, 'Batumi'],
        ['კახეთ', /\b(?:Kaheti|Kakhetia|Kakhety|Kaxeti|Kakhetis)\b/gi, 'Kakheti'],
        ['ყაზბეგ', /\b(?:Qazbegi|Kazbeg|Yazbegi|Kazbegis)\b/gi, 'Kazbegi'],
        ['თუშეთ', /\b(?:Tushetia|Tushety|Tushetis)\b/gi, 'Tusheti'],
        ['ხევსურეთ', /\b(?:Hevsureti|Xevsureti|Khevsuretia|Khevsuretis)\b/gi, 'Khevsureti'],
        ['ფიროსმან', /\b(?:Firosmani|Piroshmani|Pirosman|Pirosmanis)\b/gi, 'Pirosmani'],
        ['მტკვ', /\b(?:Mtkvaris|Mtkvar|Kura\s+Mtkvari)\b/gi, 'Mtkvari'],
        ['ალაზ', /\b(?:Alazanis|Alazan\s+river|Alazany)\b/gi, 'Alazani'],
        ['გელათ', /\b(?:Gelatis|Gelaty|Gelath)\b/gi, 'Gelati'],
        ['ვარძი', /\b(?:Vardzias|Vardsia|Wardzia)\b/gi, 'Vardzia'],
        ['დავით აღმაშენებ', /\b(?:Davit\s+Agmashenebeli|David\s+Agmashenebeli|Davit\s+Aghmashenebeli)\b/gi, 'David the Builder'],
        ['თამარ მეფ', /\b(?:King\s+Tamar\s+Queen|Tamara\s+the\s+Queen|Mephe\s+Tamar)\b/gi, 'Queen Tamar'],
        ['ერეკლე', /\b(?:Heraclius\s+II\s+Erekle|Irakli\s+II|Erekle\s+the\s+2nd)\b/gi, 'Erekle II'],
        ['მესტი', /\b(?:Mestias|Mestyia)\b/gi, 'Mestia'],
        ['სიღნაღ', /\b(?:Signagi|Sighnagi|Signakhi|Sighnaghis)\b/gi, 'Sighnaghi'],
        ['თელავ', /\b(?:Telavy|Telavis)\b/gi, 'Telavi'],
        ['ბორჯომ', /\b(?:Borjomy|Borzhomi|Borjomis)\b/gi, 'Borjomi'],
        ['იმერეთ', /\b(?:Imeretia|Imerety|Imeretis)\b/gi, 'Imereti'],
        ['სამეგრელ', /\b(?:Mingrelia|Samegrelos)\b/gi, 'Samegrelo'],
        ['აჭარ', /\b(?:Adzharia|Ajaria|Adjaris)\b/gi, 'Adjara'],
        ['სამცხე', /\b(?:Samtskhe\s+Javakheti|Samckhe[\s-]Javakheti|Samtskhe[\s-]Javaxeti)\b/gi, 'Samtskhe-Javakheti'],
        ['ნარიყალ', /\b(?:Nariqala|Narikalas)\b/gi, 'Narikala'],
        ['საქართველო', /\b(?:Gruzia|Gruziya|Gruzija)\b/gi, 'Georgia'],
    ];

    const KA_TO_EN_IDIOMS = [
        { ka: 'სული მოითქვა', ka_stem: 'სული მოითქვ', en: "caught one's breath", literal_trap: "spoke one's soul", register: 'literary' },
        { ka: 'ენით დაკოდილი', ka_stem: 'ენით დაკოდილ', en: 'wounded by harsh words', literal_trap: 'whose tongue was gagged', register: 'literary' },
        { ka: 'თვალი შეავლო', ka_stem: 'თვალი შეავლ', en: 'glanced over', literal_trap: "filled one's eye", register: 'narrative' },
        { ka: 'გულთან ახლოს მიიტანა', ka_stem: 'გულთან ახლოს მიიტან', en: 'took to heart', literal_trap: 'brought close to the heart', register: 'general' },
        { ka: 'ხელი ჩაიქნია', ka_stem: 'ხელი ჩაიქნი', en: 'gave up / dismissed it with a wave', literal_trap: "waved one's hand down", register: 'narrative' },
        { ka: 'ფეხი აუწყო', ka_stem: 'ფეხი აუწყ', en: 'kept pace with', literal_trap: "raised one's foot to", register: 'general' },
        { ka: 'ყური დაუგდო', ka_stem: 'ყური დაუგდ', en: 'heeded / listened closely', literal_trap: 'laid down an ear', register: 'literary' },
        { ka: 'თვალი დახუჭა', ka_stem: 'თვალი დახუჭ', en: 'turned a blind eye', literal_trap: 'closed an eye on', register: 'general' },
        { ka: 'ენა ჩაუვარდა', ka_stem: 'ენა ჩაუვარდ', en: 'was left speechless', literal_trap: 'tongue fell in', register: 'narrative' },
        { ka: 'თავბრუ დაეხვა', ka_stem: 'თავბრუ დაეხვ', en: 'grew dizzy / felt overwhelmed', literal_trap: 'head-whirl wrapped around', register: 'narrative' },
        { ka: 'გული გაუტყდა', ka_stem: 'გული გაუტყდ', en: 'lost heart / was heartbroken', literal_trap: 'heart snapped', register: 'literary' },
        { ka: 'ფრთები შეესხა', ka_stem: 'ფრთები შეესხ', en: 'felt inspired / took flight', literal_trap: 'wings were poured onto', register: 'literary' },
        { ka: 'წყალს გაატანა', ka_stem: 'წყალს გაატან', en: 'threw away / let go to waste', literal_trap: 'sent with the water', register: 'literary' },
        { ka: 'ცამდე აიყვანა', ka_stem: 'ცამდე აიყვან', en: 'praised to the skies', literal_trap: 'lifted up to the sky', register: 'general' },
        { ka: 'ქვა ქვაზე არ დატოვა', ka_stem: 'ქვა ქვაზე არ დატოვ', en: 'left no stone unturned / tore to shreds', literal_trap: 'did not leave stone on stone', register: 'literary' },
        { ka: 'ჭკუაზე არ იყო', ka_stem: 'ჭკუაზე არ იყ', en: 'was beside oneself', literal_trap: "was not on one's mind", register: 'colloquial' },
        { ka: 'გული დასწყდა', ka_stem: 'გული დასწყდ', en: 'felt saddened / disappointed', literal_trap: 'heart broke off', register: 'narrative' },
        { ka: 'მხრები აიჩეჩა', ka_stem: 'მხრები აიჩეჩ', en: 'shrugged', literal_trap: "combed one's shoulders", register: 'narrative' },
        { ka: 'თავი გააქნია', ka_stem: 'თავი გააქნი', en: "shook one's head", literal_trap: "waved one's head", register: 'narrative' },
        { ka: 'ფეხი დაადგა', ka_stem: 'ფეხი დაადგ', en: 'set foot on / stepped onto', literal_trap: "placed one's leg on", register: 'narrative' },
        { ka: 'სიტყვა გაწყვიტა', ka_stem: 'სიტყვა გაწყვიტ', en: 'broke off mid-sentence / cut off', literal_trap: 'snapped the word', register: 'narrative' },
        { ka: 'თვალი ვერ მოსწყვიტა', ka_stem: 'თვალი ვერ მოსწყვიტ', en: "couldn't take one's eyes off", literal_trap: 'could not tear eye away', register: 'literary' },
        { ka: 'გული გადაუშალა', ka_stem: 'გული გადაუშალ', en: "opened one's heart / confided in", literal_trap: "spread open one's heart", register: 'literary' },
        { ka: 'კბილი კბილს დააჭირა', ka_stem: 'კბილი კბილს დააჭირ', en: "gritted one's teeth", literal_trap: 'pressed tooth against tooth', register: 'narrative' },
        { ka: 'ცივი წყალი გადაასხა', ka_stem: 'ცივი წყალი გადაასხ', en: 'poured cold water on / dampened enthusiasm', literal_trap: 'splashed cold water across', register: 'general' },
        { ka: 'თავი შეიკავა', ka_stem: 'თავი შეიკავ', en: 'held back / refrained', literal_trap: "held one's own head", register: 'general' },
        { ka: 'ხელი შეუწყო', ka_stem: 'ხელი შეუწყ', en: 'facilitated / fostered / contributed to', literal_trap: 'put a hand under', register: 'analytical' },
        { ka: 'ხელი შეუშალა', ka_stem: 'ხელი შეუშალ', en: 'hindered / stood in the way of', literal_trap: 'put a hand in between', register: 'general' },
        { ka: 'გული აუჩუყდა', ka_stem: 'გული აუჩუყდ', en: 'was deeply moved / touched', literal_trap: 'heart softened/melted', register: 'literary' },
        { ka: 'თვალი გაუსწორა', ka_stem: 'თვალი გაუსწორ', en: 'faced squarely / looked straight at', literal_trap: "straightened one's eye", register: 'literary' },
        { ka: 'თავი დააღწია', ka_stem: 'თავი დააღწი', en: 'escaped / broke free from', literal_trap: "freed one's head from", register: 'general' },
        { ka: 'სული დალია', ka_stem: 'სული დალი', en: "breathed one's last / passed away", literal_trap: "drank one's soul", register: 'literary' },
        { ka: 'ცეცხლზე ნავთი დაასხა', ka_stem: 'ცეცხლზე ნავთი', en: 'added fuel to the fire', literal_trap: 'poured kerosene on the fire', register: 'general' },
        { ka: 'წარბიც არ შეიხარა', ka_stem: 'წარბიც არ შეიხარ', en: "didn't bat an eye / didn't flinch", literal_trap: 'did not move an eyebrow', register: 'narrative' },
        { ka: 'მხარი დაუჭირა', ka_stem: 'მხარი დაუჭირ', en: 'supported / backed', literal_trap: "held one's shoulder", register: 'general' },
        { ka: 'ხელები დაიბანა', ka_stem: 'ხელები დაიბან', en: "washed one's hands of it", literal_trap: 'washed hands off', register: 'general' },
        { ka: 'ენა მოიტეხა', ka_stem: 'ენა მოიტეხ', en: "stumbled over one's words", literal_trap: "broke one's tongue", register: 'colloquial' },
        { ka: 'თავი მოიყარა', ka_stem: 'თავი მოიყარ', en: 'gathered / converged', literal_trap: 'poured heads together', register: 'narrative' },
        { ka: 'გონს მოვიდა', ka_stem: 'გონს მოვიდ', en: "came to one's senses / regained consciousness", literal_trap: 'came to mind', register: 'narrative' },
        { ka: 'სულით ხორცამდე', ka_stem: 'სულით ხორცამდ', en: 'to the very core / body and soul', literal_trap: 'from soul to flesh', register: 'literary' },
        { ka: 'გულის სიღრმეში', ka_stem: 'გულის სიღრმეში', en: "deep down / in one's heart of hearts", literal_trap: 'in the depth of heart', register: 'literary' },
        { ka: 'თვალის დახამხამებაში', ka_stem: 'თვალის დახამხამებ', en: 'in the blink of an eye', literal_trap: 'in the blinking of eye', register: 'narrative' },
        { ka: 'ერთი ამოსუნთქვით', ka_stem: 'ერთი ამოსუნთქვით', en: 'in a single breath / at one sitting', literal_trap: 'with one exhalation', register: 'literary' },
        { ka: 'ხელიდან გაუშვა', ka_stem: 'ხელიდან გაუშვ', en: 'let slip away / missed the chance', literal_trap: 'released from hand', register: 'general' },
        { ka: 'თავი გამოიჩინა', ka_stem: 'თავი გამოიჩინ', en: 'distinguished oneself / stood out', literal_trap: "showed one's head", register: 'general' },
        { ka: 'კვალი დატოვა', ka_stem: 'კვალი დატოვ', en: 'left a lasting mark', literal_trap: 'left a footprint', register: 'literary' },
        { ka: 'აზრზე მოვიდა', ka_stem: 'აზრზე მოვიდ', en: "realized / came to one's senses", literal_trap: 'came onto thought', register: 'colloquial' },
        { ka: 'გული დაიმშვიდა', ka_stem: 'გული დაიმშვიდ', en: 'reassured oneself / calmed down', literal_trap: "calmed one's heart", register: 'narrative' },
        { ka: 'შენი ჭირიმე', ka_stem: 'შენი ჭირიმე', en: 'my dear / bless your heart', literal_trap: 'may I take your plague', register: 'colloquial' },
        { ka: 'გენაცვალე', ka_stem: 'გენაცვალე', en: 'my dear / bless you', literal_trap: 'may I replace you', register: 'colloquial' },
        { ka: 'თავზე ხელი აიღო', ka_stem: 'თავზე ხელი აიღ', en: 'threw caution to the wind / grew reckless', literal_trap: "lifted hand off one's head", register: 'narrative' },
        { ka: 'ბეწვზე გადარჩა', ka_stem: 'ბეწვზე გადარჩ', en: "escaped by a hair's breadth", literal_trap: 'survived on a hair', register: 'narrative' },
        { ka: 'გული ეთანაღრებოდა', ka_stem: 'გული ეთანაღრ', en: 'felt uneasy / had misgivings', literal_trap: 'heart was aching/saddened', register: 'literary' },
        { ka: 'ყურად არ იღო', ka_stem: 'ყურად არ იღ', en: 'paid no heed to / ignored', literal_trap: 'did not take into ear', register: 'literary' },
        { ka: 'თვალში ეცა', ka_stem: 'თვალში ეც', en: "caught one's eye", literal_trap: "fell into one's eye", register: 'narrative' },
        { ka: 'თავი დაუკრა', ka_stem: 'თავი დაუკრ', en: 'bowed respectfully', literal_trap: "struck one's head to", register: 'literary' },
        { ka: 'სიტყვა მისცა', ka_stem: 'სიტყვა მისც', en: "gave one's word / promised", literal_trap: 'handed a word', register: 'general' },
        { ka: 'ხელი არ ახლო', ka_stem: 'ხელი არ ახლ', en: 'did not lay a finger on / left untouched', literal_trap: 'did not bring hand near', register: 'narrative' },
        { ka: 'სისხლი გაეყინა', ka_stem: 'სისხლი გაეყინ', en: "one's blood ran cold", literal_trap: 'blood froze in veins', register: 'narrative' },
        { ka: 'გულზე მოეშვა', ka_stem: 'გულზე მოეშვ', en: "felt a wave of relief / felt a weight lift", literal_trap: "it loosened on one's heart", register: 'narrative' },
        // Iteration 3 expansion: 30 high-frequency Georgian literary & conversational idioms
        { ka: 'ფეხი აითრია', ka_stem: 'ფეხი აითრი', en: "dragged one's feet / hesitated", literal_trap: "pulled up one's foot", register: 'narrative' },
        { ka: 'კბილი დაადგა', ka_stem: 'კბილი დაადგ', en: "set one's sights on / coveted", literal_trap: 'put a tooth on', register: 'colloquial' },
        { ka: 'ყურადღება არ მიაქცია', ka_stem: 'ყურადღება არ მიაქცი', en: 'paid no attention / brushed aside', literal_trap: 'did not turn attention', register: 'general' },
        { ka: 'ხელცარიელი', ka_stem: 'ხელცარიელ', en: 'empty-handed', literal_trap: 'hand-empty', register: 'general' },
        { ka: 'უკან არ დაიხია', ka_stem: 'უკან არ დაიხი', en: "did not back down / stood one's ground", literal_trap: 'did not step back behind', register: 'narrative' },
        { ka: 'თავი მოაბა', ka_stem: 'თავი მოაბ', en: 'managed to finish / pulled together', literal_trap: 'tied a head to', register: 'colloquial' },
        { ka: 'შუბლი შეიკრა', ka_stem: 'შუბლი შეიკრ', en: "furrowed one's brow / frowned", literal_trap: "tied one's forehead", register: 'narrative' },
        { ka: 'ცაზე ფრინავდა', ka_stem: 'ცაზე ფრინავ', en: 'was over the moon / walking on air', literal_trap: 'was flying on the sky', register: 'colloquial' },
        { ka: 'ენა მოიბრუნა', ka_stem: 'ენა მოიბრუნ', en: "found one's tongue / spoke up at last", literal_trap: "turned one's tongue around", register: 'narrative' },
        { ka: 'თვალი აეხილა', ka_stem: 'თვალი აეხილ', en: "had one's eyes opened / saw the truth", literal_trap: 'eye was peeled open', register: 'literary' },
        { ka: 'გული დაიმძიმა', ka_stem: 'გული დაიმძიმ', en: 'grew heavy-hearted / was weighed down', literal_trap: "made one's heart heavy", register: 'literary' },
        { ka: 'გული გაიმაგრა', ka_stem: 'გული გაიმაგრ', en: 'took courage / steeled oneself', literal_trap: "hardened one's heart", register: 'narrative' },
        { ka: 'ხელი გაუმართა', ka_stem: 'ხელი გაუმართ', en: "lent a helping hand / came to one's aid", literal_trap: 'straightened a hand for', register: 'general' },
        { ka: 'ხელი მოეცარა', ka_stem: 'ხელი მოეცარ', en: 'failed / came up empty', literal_trap: 'hand emptied out', register: 'narrative' },
        { ka: 'ფეხი მოიკიდა', ka_stem: 'ფეხი მოიკიდ', en: 'took root / gained a foothold', literal_trap: "hung one's foot", register: 'analytical' },
        { ka: 'ფეხზე დადგა', ka_stem: 'ფეხზე დადგ', en: "got back on one's feet / recovered", literal_trap: 'stood up on foot', register: 'general' },
        { ka: 'თავი მოიწონა', ka_stem: 'თავი მოიწონ', en: 'showed off / prided oneself', literal_trap: "liked one's own head", register: 'narrative' },
        { ka: 'თავი დაანება', ka_stem: 'თავი დაანებ', en: 'gave up on / walked away from / quit', literal_trap: "left one's head to", register: 'general' },
        { ka: 'თვალი მოჰკრა', ka_stem: 'თვალი მოჰკრ', en: 'caught sight of / spotted', literal_trap: 'struck an eye on', register: 'narrative' },
        { ka: 'თვალი დაადგა', ka_stem: 'თვალი დაადგ', en: "set one's eye on / took a fancy to", literal_trap: 'placed an eye on', register: 'colloquial' },
        { ka: 'ყური მოჰკრა', ka_stem: 'ყური მოჰკრ', en: 'overheard / caught wind of', literal_trap: 'struck an ear on', register: 'narrative' },
        { ka: 'პირი დააღო', ka_stem: 'პირი დააღ', en: 'gaped in astonishment / was stunned', literal_trap: "opened one's mouth wide", register: 'narrative' },
        { ka: 'სახე შეეცვალა', ka_stem: 'სახე შეეცვალ', en: "one's expression darkened / paled", literal_trap: 'face changed itself', register: 'narrative' },
        { ka: 'სისხლი აუდუღდა', ka_stem: 'სისხლი აუდუღდ', en: "one's blood boiled", literal_trap: 'blood boiled up', register: 'narrative' },
        { ka: 'ცრემლი მოერია', ka_stem: 'ცრემლი მოერი', en: "tears welled up in one's eyes", literal_trap: 'tears overpowered', register: 'literary' },
        { ka: 'თავი გაიმართლა', ka_stem: 'თავი გაიმართლ', en: 'justified oneself / made excuses', literal_trap: "straightened one's head", register: 'general' },
        { ka: 'სიტყვა გაუტეხა', ka_stem: 'სიტყვა გაუტეხ', en: "broke one's word / went back on a promise", literal_trap: 'snapped a word to', register: 'literary' },
        { ka: 'ნირი წაუხდა', ka_stem: 'ნირი წაუხდ', en: "lost one's composure / fell into dismay", literal_trap: 'manner spoiled', register: 'literary' },
        { ka: 'გული შეეკუმშა', ka_stem: 'გული შეეკუმშ', en: "one's heart sank / felt a pang of dread", literal_trap: 'heart shrank', register: 'literary' },
        { ka: 'ხმა ჩაუწყდა', ka_stem: 'ხმა ჩაუწყდ', en: "one's voice broke / fell silent", literal_trap: 'voice snapped off', register: 'literary' },
    ];

    const SOVIET_EN_CALQUES = [
        [/\bGruzi(?:a|ya|ja)\b/gi, 'Georgia', "Soviet/Russian exonym 'Gruzia' used instead of 'Georgia'.", "Use 'Georgia'."],
        [/\bfor\s+today(?:'s|’s)?\s+day\b/gi, 'today', "Soviet-era calque 'for today's day' (დღევანდელი დღისთვის).", "Use 'today' or 'as of today'."],
        [/\bat\s+the\s+given\s+moment\b/gi, 'at the moment', "Soviet-era calque 'at the given moment' (მოცემულ მომენტში).", "Use 'at the moment' or 'currently'."],
        [/\bin\s+the\s+frames\s+of\b/gi, 'within', "Soviet-era calque 'in the frames of'.", "Use 'within' or 'as part of'."],
        [/\bon\s+the\s+territory\s+of\b/gi, 'in', "Awkward Soviet-era calque 'on the territory of'.", "Use 'in' or 'across'."],
        [/\bcarry\s+out\s+a\s+meeting\b/gi, 'hold a meeting', "Soviet-era calque 'carry out a meeting'.", "Use 'hold a meeting'."],
        [/\bcarried\s+out\s+a\s+meeting\b/gi, 'held a meeting', "Soviet-era calque 'carried out a meeting'.", "Use 'held a meeting'."],
        [/\baccording\s+to\s+the\s+words\s+of\b/gi, 'according to', "Stiff calque 'according to the words of'.", "Use 'according to'."],
        [/\bin\s+the\s+sphere\s+of\b/gi, 'in the field of', "Soviet-era calque 'in the sphere of'.", "Use 'in the field of'."],
        [/\b(?:pay|make)\s+big\s+attention\s+to\b/gi, 'pay close attention to', "Awkward calque 'pay/make big attention to'.", "Use 'pay close attention to'."],
        [/\bfrom\s+the\s+side\s+of\b/gi, 'from', "Stiff calque 'from the side of' (მხრიდან).", "Use 'from' or 'by'."],
        [/\bquestion\s+stands\s+(?:before|in\s+front\s+of)\b/gi, 'issue faces', "Soviet-era calque 'question stands before' (საკითხი დგას).", "Use 'issue faces' or 'question confronts'."],
        [/\brealize\s+(a|the)\s+project\b/gi, 'implement $1 project', "Soviet-era false friend 'realize a project'.", "Use 'implement a project'."],
        [/\bmake\s+(?:a\s+)?control\s+over\b/gi, 'oversee', "Soviet-era calque 'make control over'.", "Use 'oversee' or 'supervise'."],
        [/\bby\s+the\s+way\s+of\s+example\b/gi, 'for example', "Awkward calque 'by the way of example'.", "Use 'for example'."],
        [/\bdecided\s+to\s+make\s+a\s+decision\b/gi, 'made a decision', "Redundant calque 'decided to make a decision'.", "Use 'made a decision' or 'decided'."],
        [/\bput\s+the\s+question\b/gi, 'raise the question', "Soviet-era calque 'put the question' (საკითხის დასმა).", "Use 'raise the question'."],
        [/\bstands\s+the\s+task\b/gi, 'faces the task', "Soviet-era calque 'stands the task'.", "Use 'faces the task'."],
        [/\bhas\s+a\s+big\s+meaning\b/gi, 'is of great significance', "Calque 'has a big meaning' (დიდი მნიშვნელობა აქვს).", "Use 'is of great significance' or 'matters greatly'."],
        [/\bplays\s+a\s+big\s+role\b/gi, 'plays a major role', "Calque 'plays a big role' (დიდ როლს თამაშობს).", "Use 'plays a major role'."],
        [/\btake\s+a\s+participation\s+in\b/gi, 'participate in', "Calque 'take a participation in'.", "Use 'participate in' or 'take part in'."],
        [/\bwith\s+the\s+aim\s+of\b/gi, 'in order to', "Wordy calque 'with the aim of' (მიზნით).", "Use 'to' or 'in order to'."],
        [/\bgave\s+an\s+order\s+about\s+that\b/gi, 'ordered that', "Wordy calque 'gave an order about that'.", "Use 'ordered that'."],
        [/\bin\s+the\s+nearest\s+future\b/gi, 'in the near future', "Soviet-era calque 'in the nearest future' (უახლოეს მომავალში).", "Use 'in the near future'."],
    ];

    const KA_TO_EN_IDIOM_CALQUES = [
        [/სული\s+მოითქვ/, /(?!)^/, /\b(?:spoke|said|breathed\s+out)\s+(his|her|their|my|our)\s+soul\b/gi, 'caught $1 breath', "Literal calque for Georgian idiom 'სული მოითქვა'.", "Translate 'სული მოითქვა' as 'caught her/his breath'."],
        [/ენით\s+დაკოდილ/, /(?!)^/, /\b(?:whose\s+tongue\s+was\s+gagged|wounded\s+(?:with|by)\s+(?:a|the)\s+tongue|stung\s+by\s+the\s+tongue|tongue-?tied)\b/gi, 'wounded by harsh words', "Mistranslation for Georgian idiom 'ენით დაკოდილი'.", "Translate 'ენით დაკოდილი' as 'wounded/stung by harsh words'."],
        [/დილაუთენია/, /(?!)^/, /\b([A-Z][a-z]{1,18})\s+Dilautenia\b/g, '$1, at dawn,', "Georgian adverb 'დილაუთენია' (at dawn / at the crack of dawn) mistranslated as surname 'Dilautenia'.", "Translate 'დილაუთენია' as 'at dawn' or 'at daybreak'."],
        [/დილაუთენია/, /(?!)^/, /\bDilautenia\b/gi, 'at dawn', "Georgian adverb 'დილაუთენია' (at dawn / at the crack of dawn) mistranslated as surname 'Dilautenia'.", "Translate 'დილაუთენია' as 'at dawn' or 'at daybreak'."],
        [/ბებია/, /(?:დეიდა|მამიდა|ბიცოლ)/, /\bAuntie\b/g, 'Grandmother', "Kinship mistranslation 'Auntie' for Georgian 'ბებია' (grandmother).", "Translate 'ბებია' as 'Grandmother' or 'Grandma'."],
        [/თვალი\s+შეავლ/, /(?!)^/, /\b(?:filled|ran)\s+(?:his|her|their|my)\s+eye\b/gi, 'glanced over', "Literal calque for Georgian idiom 'თვალი შეავლო'.", "Translate 'თვალი შეავლო' as 'glanced over' or 'cast a glance at'."],
        [/გულთან\s+ახლოს\s+მიიტან/, /(?!)^/, /\b(?:brought|carried)\s+(?:it\s+)?(?:close|near)\s+to\s+(?:his|her|their|my)\s+heart\b/gi, 'took it to heart', "Literal calque for Georgian idiom 'გულთან ახლოს მიიტანა'.", "Translate 'გულთან ახლოს მიიტანა' as 'took to heart'."],
        [/ხელი\s+(?:არ\s+|აღარ\s+|ვერ\s+)?ჩაიქნი/, /ხელი\s+ჩამოართვ/, /\b(?:did\s+not|didn't)\s+(?:shake|wave|drop)\s+(?:his|her|their|my)\s+hand\b/gi, 'did not give up', "Literal/false mistranslation for Georgian idiom 'ხელი არ ჩაიქნია'.", "Translate 'ხელი არ ჩაიქნია' as 'did not give up'."],
        [/ხელი\s+ჩაიქნი/, /ხელი\s+ჩამოართვ/, /\b(?:(?:waved|dropped)\s+(?:his|her|their|my)\s+hand\s+down|shook\s+(?:his|her|their|my)\s+hand)\b/gi, 'gave up', "Literal/false mistranslation for Georgian idiom 'ხელი ჩაიქნია'.", "Translate 'ხელი ჩაიქნია' as 'gave up' or 'dismissed it with a wave'."],
        [/ფეხი\s+აუწყ/, /მოემზად/, /\b(?:(?:raised|put)\s+(?:his|her|their|my)\s+foot\s+(?:up\s+)?to|got\s+ready\s+for)\b/gi, 'kept pace with', "Literal/false mistranslation for Georgian idiom 'ფეხი აუწყო'.", "Translate 'ფეხი აუწყო' as 'kept pace with' or 'fell into step with'."],
        [/ყური\s+დაუგდ/, /(?!)^/, /\b(?:laid\s+down|dropped|threw)\s+(?:his|her|their|my|an)\s+ear\b/gi, 'listened closely', "Literal calque for Georgian idiom 'ყური დაუგდო'.", "Translate 'ყური დაუგდო' as 'listened closely' or 'heeded'."],
        [/თვალი\s+დახუჭ/, /(?!)^/, /\b(?:closed|shut)\s+(?:his|her|their|my|an)\s+eyes?\s+on\b/gi, 'turned a blind eye to', "Literal calque for Georgian idiom 'თვალი დახუჭა'.", "Translate 'თვალი დახუჭა' as 'turned a blind eye to'."],
        [/ენა\s+ჩაუვარდ/, /(?!)^/, /\b((?:the\s+)?[A-Za-z]+)(?:'s|’s|s')\s+tongue\s+(?:fell|dropped)(?:\s+(?:out|in|inside|down))?\b/gi, '$1 was left speechless', "Literal calque for Georgian idiom 'ენა ჩაუვარდა'.", "Translate 'ენა ჩაუვარდა' as 'was left speechless'."],
        [/ენა\s+ჩაუვარდ/, /(?!)^/, /\b(?:his|her|their|my)\s+tongue\s+(?:fell|dropped)(?:\s+(?:out|in|inside|down))?\b/gi, 'was left speechless', "Literal calque for Georgian idiom 'ენა ჩაუვარდა'.", "Translate 'ენა ჩაუვარდა' as 'was left speechless'."],
        [/თავბრუ\s+დაეხვ/, /(?!)^/, /\b(?:head-?whirl|dizziness)\s+wrapped\s+(?:around\s+)?(?:him|her|them|me)\b/gi, 'grew dizzy', "Literal calque for Georgian idiom 'თავბრუ დაეხვა'.", "Translate 'თავბრუ დაეხვა' as 'grew dizzy' or 'felt overwhelmed'."],
        [/ფრთები\s+შეესხ/, /(?!)^/, /\bwings\s+(?:were\s+poured|poured)\s+(?:onto|on)\b/gi, 'felt inspired by', "Literal calque for Georgian idiom 'ფრთები შეესხა'.", "Translate 'ფრთები შეესხა' as 'felt inspired' or 'took flight'."],
        [/წყალს\s+გაატან/, /(?!)^/, /\b(?:sent|handed)\s+(?:it\s+)?(?:with|to)\s+the\s+water\b/gi, 'threw it away', "Literal calque for Georgian idiom 'წყალს გაატანა'.", "Translate 'წყალს გაატანა' as 'threw away' or 'wasted'."],
        [/ცამდე\s+აიყვან/, /(?!)^/, /\b(?:lifted|took)\s+(?:him|her|them|it)\s+up\s+to\s+the\s+sky\b/gi, 'praised them to the skies', "Literal calque for Georgian idiom 'ცამდე აიყვანა'.", "Translate 'ცამდე აიყვანა' as 'praised to the skies'."],
        [/ქვა\s+ქვაზე\s+არ\s+დატოვ/, /(?!)^/, /\bdid\s+not\s+leave\s+a?\s*stone\s+on\s+a?\s*stone\b/gi, 'left no stone unturned', "Literal calque for Georgian idiom 'ქვა ქვაზე არ დატოვა'.", "Translate 'ქვა ქვაზე არ დატოვა' as 'left no stone unturned' or 'tore to shreds'."],
        [/ჭკუაზე\s+არ\s+იყ/, /(?!)^/, /\bwas\s+not\s+on\s+(?:his|her|their|my)\s+mind\b/gi, 'was beside oneself', "Literal calque for Georgian idiom 'ჭკუაზე არ იყო'.", "Translate 'ჭკუაზე არ იყო' as 'was beside oneself'."],
        [/მხრები\s+აიჩეჩ/, /(?!)^/, /\bcombed\s+(?:his|her|their|my)\s+shoulders\b/gi, 'shrugged', "Literal calque for Georgian idiom 'მხრები აიჩეჩა'.", "Translate 'მხრები აიჩეჩა' as 'shrugged'."],
        [/თავი\s+გააქნი/, /(?!)^/, /\bwaved\s+(his|her|their|my)\s+head\b/gi, 'shook $1 head', "Literal calque for Georgian idiom 'თავი გააქნია'.", "Translate 'თავი გააქნია' as 'shook his/her head'."],
        [/თვალი\s+ვერ\s+მოსწყვიტ/, /(?!)^/, /\bcould\s+not\s+tear\s+(his|her|their|my)\s+eye\s+from\b/gi, "couldn't take $1 eyes off", "Literal calque for Georgian idiom 'თვალი ვერ მოსწყვიტა'.", "Translate 'თვალი ვერ მოსწყვიტა' as 'couldn't take his/her eyes off'."],
        [/გული\s+გადაუშალ/, /(?!)^/, /\bspread\s+open\s+(his|her|their|my)\s+heart\b/gi, 'opened $1 heart', "Literal calque for Georgian idiom 'გული გადაუშალა'.", "Translate 'გული გადაუშალა' as 'opened his/her heart'."],
        [/კბილი\s+კბილს\s+დააჭირ/, /(?!)^/, /\bpressed\s+tooth\s+(?:against|to)\s+tooth\b/gi, 'gritted his teeth', "Literal calque for Georgian idiom 'კბილი კბილს დააჭირა'.", "Translate 'კბილი კბილს დააჭირა' as 'gritted his/her teeth'."],
        [/სული\s+დალი/, /(?!)^/, /\bdrank\s+(his|her|their|my)\s+soul\b/gi, 'breathed $1 last', "Literal calque for Georgian idiom 'სული დალია'.", "Translate 'სული დალია' as 'breathed his/her last' or 'passed away'."],
        [/ცეცხლზე\s+ნავთი/, /(?!)^/, /\bpoured\s+kerosene\s+on\s+the\s+fire\b/gi, 'added fuel to the fire', "Literal calque for Georgian idiom 'ცეცხლზე ნავთი დაასხა'.", "Translate 'ცეცხლზე ნავთი დაასხა' as 'added fuel to the fire'."],
        [/წარბიც\s+არ\s+შეიხარ/, /(?!)^/, /\bdid\s+not\s+move\s+an?\s+eyebrow\b/gi, "didn't bat an eye", "Literal calque for Georgian idiom 'წარბიც არ შეიხარა'.", "Translate 'წარბიც არ შეიხარა' as 'didn't bat an eye'."],
        [/შენი\s+ჭირიმე/, /(?!)^/, /\bmay\s+I\s+take\s+your\s+plague\b/gi, 'my dear', "Literal calque for Georgian endearment 'შენი ჭირიმე'.", "Translate 'შენი ჭირიმე' as 'my dear' or 'bless your heart'."],
        [/გენაცვალე/, /(?!)^/, /\bmay\s+I\s+replace\s+you\b/gi, 'my dear', "Literal calque for Georgian endearment 'გენაცვალე'.", "Translate 'გენაცვალე' as 'my dear' or 'bless you'."],
        [/ბეწვზე\s+გადარჩ/, /(?!)^/, /\bsurvived\s+on\s+a\s+hair\b/gi, "escaped by a hair's breadth", "Literal calque for Georgian idiom 'ბეწვზე გადარჩა'.", "Translate 'ბეწვზე გადარჩა' as 'escaped by a hair's breadth'."],
        [/ყურად\s+არ\s+იღ/, /(?!)^/, /\bdid\s+not\s+take\s+(?:it\s+)?into\s+(?:his|her|their|my)\s+ear\b/gi, 'paid no heed to it', "Literal calque for Georgian idiom 'ყურად არ იღო'.", "Translate 'ყურად არ იღო' as 'paid no heed to' or 'ignored'."],
        [/თვალში\s+ეც/, /(?!)^/, /\bfell\s+into\s+(his|her|their|my)\s+eye\b/gi, 'caught $1 eye', "Literal calque for Georgian idiom 'თვალში ეცა'.", "Translate 'თვალში ეცა' as 'caught his/her eye'."],
        [/თავი\s+შეიკავ/, /(?!)^/, /\bheld\s+(?:his|her|their|my)\s+(?:own\s+)?head\b/gi, 'held back', "Literal calque for Georgian idiom 'თავი შეიკავა'.", "Translate 'თავი შეიკავა' as 'held back' or 'refrained'."],
        [/სულით\s+ხორცამდ/, /(?!)^/, /\bfrom\s+soul\s+to\s+flesh\b/gi, 'to the very core', "Literal calque for Georgian idiom 'სულით ხორცამდე'.", "Translate 'სულით ხორცამდე' as 'to the very core' or 'body and soul'."],
        [/ერთი\s+ამოსუნთქვით/, /(?!)^/, /\bwith\s+one\s+exhalation\b/gi, 'in a single breath', "Literal calque for Georgian idiom 'ერთი ამოსუნთქვით'.", "Translate 'ერთი ამოსუნთქვით' as 'in a single breath' or 'at one sitting'."],
        [/სული\s+მო[იეუვ]?თქვ|სულის\s+მოთქმ/, /დამშვიდ|დაწყნარ/, /\b(?:to\s+calm\s+down|calmed\s+down|calms\s+down|calming\s+down|calm\s+down)\b/gi, 'caught her breath', "Mistranslation 'calm down' for Georgian idiom 'სული მოითქვა' (catch one's breath).", "Translate 'სული მოითქვა' as 'caught her/his breath' or 'to catch her/his breath'."],
        [/ნეტავ[\s\S]{0,80}გვეთქვ/, /(?<![ა-ჰ])(?:შენ|თქვენ)(?![ა-ჰ])/, /\b(?:(?:If\s+only|I\s+wish|Would\s+that)\s+)?(?:you|they|he|she)\s+(?:would\s+have|should\s+have|had)\s+(?:told\s+us|said\s+to\s+us)\b/gi, 'If only we had told them', "Person flip on Georgian 1st-person plural optative 'ნეტავ ... გვეთქვა'.", "Translate 'ნეტავ ... გვეთქვა' as 'If only we had told them' or 'If only we had said'."],
        [/ნეტავ[\s\S]{0,80}გვცოდნოდ/, /(?<![ა-ჰ])(?:შენ|თქვენ)(?![ა-ჰ])/, /\b(?:(?:If\s+only|I\s+wish|Would\s+that)\s+)?(?:you|they|he|she)\s+(?:would\s+have|should\s+have|had)\s+known(?:\s+us)?\b/gi, 'If only we had known', "Person flip on Georgian 1st-person plural optative 'ნეტავ ... გვცოდნოდა'.", "Translate 'ნეტავ ... გვცოდნოდა' as 'If only we had known'."],
        [/ნეტავ[\s\S]{0,80}გვექნ/, /(?<![ა-ჰ])(?:შენ|თქვენ)(?![ა-ჰ])/, /\b(?:(?:If\s+only|I\s+wish|Would\s+that)\s+)?(?:you|they|he|she)\s+(?:would\s+have|should\s+have|had)\s+done(?:\s+(?:it\s+)?(?:for|to)\s+us)?\b/gi, 'If only we had done', "Person flip on Georgian 1st-person plural optative 'ნეტავ ... გვექნა'.", "Translate 'ნეტავ ... გვექნა' as 'If only we had done'."],
        // Iteration 3 deterministic KA -> EN idiom calque repairs (parity with Python)
        [/გული\s+დასწყდ/, /გული\s+შეეკუმშ/, /\b([A-Z][a-z]+)(?:'s|’s)\s+heart\s+sank\b/g, '$1 felt disappointed', "Literal/imprecise rendering for Georgian idiom 'გული დასწყდა'.", "Translate 'გული დასწყდა' as 'felt disappointed / saddened'."],
        [/გული\s+დასწყდ/, /(?!)^/, /\b(?:his|her|their|my)\s+heart\s+(?:broke\s+off|snapped\s+off|fell\s+short)\b/gi, 'felt disappointed', "Literal calque for Georgian idiom 'გული დასწყდა'.", "Translate 'გული დასწყდა' as 'felt disappointed / heartbroken'."],
        [/თვალი\s+გაუსწორ/, /(?!)^/, /\bstraightened\s+(?:his|her|their|my)\s+eyes?\b/gi, 'faced squarely', "Literal calque for Georgian idiom 'თვალი გაუსწორა'.", "Translate 'თვალი გაუსწორა' as 'faced squarely' or 'looked straight in the eye'."],
        [/თვალი\s+გაუსწორ/, /(?!)^/, /\b(?:looked|stared)\s+at\s+(the\s+truth|reality|the\s+facts|danger)\b/gi, 'faced $1', "Literal rendering for Georgian idiom 'თვალი გაუსწორა'.", "Translate 'თვალი გაუსწორა' as 'faced' or 'looked straight in the eye'."],
        [/ფეხი\s+აითრი/, /(?!)^/, /\b(?:pulled|lifted|dragged)\s+up\s+(his|her|their|my)\s+(?:foot|leg)\b/gi, 'dragged $1 feet', "Literal calque for Georgian idiom 'ფეხი აითრია'.", "Translate 'ფეხი აითრია' as 'dragged one's feet' or 'hesitated'."],
        [/კბილი\s+დაადგ/, /(?!)^/, /\b(?:put|placed|set)\s+(his|her|their|my)\s+tooth\s+on\b/gi, 'set $1 sights on', "Literal calque for Georgian idiom 'კბილი დაადგა'.", "Translate 'კბილი დაადგა' as 'set one's sights on'."],
        [/კბილი\s+დაადგ/, /(?!)^/, /\b(?:put|placed|set)\s+a\s+tooth\s+on\b/gi, 'set sights on', "Literal calque for Georgian idiom 'კბილი დაადგა'.", "Translate 'კბილი დაადგა' as 'set one's sights on'."],
        [/გულზე\s+მოეშვ/, /(?!)^/, /\b(?:he|she|it)\s+(?:fell|dropped|loosened|let\s+go)\s+on\s+([A-Z][a-z]+)(?:'s|’s)\s+heart\b/gi, '$1 felt a wave of relief', "Literal calque for Georgian idiom 'გულზე მოეშვა'.", "Translate 'გულზე მოეშვა' as 'felt a wave of relief'."],
        [/გულზე\s+მოეშვ/, /(?!)^/, /\b(?:(?:he|she|it)\s+(?:fell|dropped|loosened|let\s+go)|(?:it\s+)?loosened)\s+on\s+(?:his|her|their|my)\s+heart\b/gi, 'felt a wave of relief', "Literal calque for Georgian idiom 'გულზე მოეშვა'.", "Translate 'გულზე მოეშვა' as 'felt a wave of relief'."],
        [/ხელცარიელ/, /(?!)^/, /\bhand-?empty\b/gi, 'empty-handed', "Literal calque for Georgian 'ხელცარიელი'.", "Translate 'ხელცარიელი' as 'empty-handed'."],
        [/უკან\s+არ\s+დაიხი/, /(?!)^/, /\bdid\s+not\s+step\s+back\s+behind\b/gi, 'did not back down', "Literal calque for Georgian idiom 'უკან არ დაიხია'.", "Translate 'უკან არ დაიხია' as 'did not back down'."],
        [/თავი\s+მოაბ/, /(?!)^/, /\btied\s+(?:a|his|her|their|my)\s+head\s+to\b/gi, 'managed to finish', "Literal calque for Georgian idiom 'თავი მოაბა'.", "Translate 'თავი მოაბა' as 'managed to finish' or 'pulled together'."],
        [/შუბლი\s+შეიკრ/, /(?!)^/, /\b(?:tied|bound|fastened|closed|knitted|knit)\s+(his|her|their|my)\s+forehead\b/gi, 'furrowed $1 brow', "Literal calque for Georgian idiom 'შუბლი შეიკრა'.", "Translate 'შუბლი შეიკრა' as 'furrowed one's brow' or 'frowned'."],
        [/ცაზე\s+ფრინავ/, /(?!)^/, /\bwas\s+flying\s+(?:on|in)\s+the\s+sky\b/gi, 'was over the moon', "Literal calque for Georgian idiom 'ცაზე ფრინავდა'.", "Translate 'ცაზე ფრინავდა' as 'was over the moon'."],
        [/თვალი\s+აეხილ/, /(?!)^/, /\b(his|her|their|my)\s+eye\s+was\s+peeled\s+open\b/gi, '$1 eyes were opened', "Literal calque for Georgian idiom 'თვალი აეხილა'.", "Translate 'თვალი აეხილა' as 'had one's eyes opened'."],
        [/ხელი\s+გაუმართ/, /(?!)^/, /\bstraightened\s+(?:a|his|her|their|my)\s+hand\s+(?:for|to)\b/gi, 'lent a helping hand to', "Literal calque for Georgian idiom 'ხელი გაუმართა'.", "Translate 'ხელი გაუმართა' as 'lent a helping hand'."],
        [/ხელი\s+მოეცარ/, /(?!)^/, /\b(?:his|her|their|my)\s+hand\s+(?:emptied\s+out|missed\s+out)\b/gi, 'came up empty', "Literal calque for Georgian idiom 'ხელი მოეცარა'.", "Translate 'ხელი მოეცარა' as 'came up empty' or 'failed'."],
        [/ფეხი\s+მოიკიდ/, /(?!)^/, /\bhung\s+(?:his|her|their|my|its)\s+foot\b/gi, 'gained a foothold', "Literal calque for Georgian idiom 'ფეხი მოიკიდა'.", "Translate 'ფეხი მოიკიდა' as 'took root' or 'gained a foothold'."],
        [/თავი\s+მოიწონ/, /(?!)^/, /\bliked\s+(?:his|her|their|my)\s+own\s+head\b/gi, 'showed off', "Literal calque for Georgian idiom 'თავი მოიწონა'.", "Translate 'თავი მოიწონა' as 'showed off' or 'prided oneself'."],
        [/თავი\s+დაანებ/, /(?!)^/, /\bleft\s+(?:his|her|their|my)\s+head\s+to\b/gi, 'gave up on', "Literal calque for Georgian idiom 'თავი დაანება'.", "Translate 'თავი დაანება' as 'gave up on' or 'walked away from'."],
        [/თავი\s+გაიმართლ/, /(?!)^/, /\bstraightened\s+(?:his|her|their|my)\s+head\b/gi, 'made excuses', "Literal calque for Georgian idiom 'თავი გაიმართლა'.", "Translate 'თავი გაიმართლა' as 'made excuses' or 'justified oneself'."],
        [/თვალი\s+მოჰკრ/, /(?!)^/, /\bstruck\s+(?:an|his|her|their|my)\s+eye\s+on\b/gi, 'caught sight of', "Literal calque for Georgian idiom 'თვალი მოჰკრა'.", "Translate 'თვალი მოჰკრა' as 'caught sight of' or 'spotted'."],
        [/ყური\s+მოჰკრ/, /(?!)^/, /\bstruck\s+(?:an|his|her|their|my)\s+ear\s+on\b/gi, 'overheard', "Literal calque for Georgian idiom 'ყური მოჰკრა'.", "Translate 'ყური მოჰკრა' as 'overheard' or 'caught wind of'."],
        [/ცრემლი\s+მოერი/, /(?!)^/, /\btears\s+overpowered\s+(?:him|her|them|me)\b/gi, 'tears welled up', "Literal calque for Georgian idiom 'ცრემლი მოერია'.", "Translate 'ცრემლი მოერია' as 'tears welled up'."],
        [/გული\s+შეეკუმშ/, /(?!)^/, /\b(his|her|their|my)\s+heart\s+(?:shrank|shrunk|squeezed)\b/gi, '$1 heart sank', "Literal calque for Georgian idiom 'გული შეეკუმშა'.", "Translate 'გული შეეკუმშა' as 'one's heart sank'."],
        [/ხმა\s+ჩაუწყდ/, /(?!)^/, /\b(his|her|their|my)\s+voice\s+snapped(?:\s+off)?\b/gi, '$1 voice broke', "Literal calque for Georgian idiom 'ხმა ჩაუწყდა'.", "Translate 'ხმა ჩაუწყდა' as 'one's voice broke'."],
        [/სიტყვა\s+გაუტეხ/, /(?!)^/, /\bsnapped\s+(?:a|his|her|their|my)\s+word\s+to\b/gi, 'broke a promise to', "Literal calque for Georgian idiom 'სიტყვა გაუტეხა'.", "Translate 'სიტყვა გაუტეხა' as 'broke one's word'."],
        [/გული\s+გაუტყდ/, /(?!)^/, /\b(his|her|their|my)\s+heart\s+snapped\b/gi, '$1 heart broke', "Literal calque for Georgian idiom 'გული გაუტყდა'.", "Translate 'გული გაუტყდა' as 'lost heart / was heartbroken'."],
        [/ხელი\s+შეუწყ/, /(?!)^/, /\bput\s+a\s+hand\s+under\b/gi, 'fostered', "Literal calque for Georgian idiom 'ხელი შეუწყო'.", "Translate 'ხელი შეუწყო' as 'fostered / facilitated'."],
        [/ხელი\s+შეუშალ/, /(?!)^/, /\bput\s+a\s+hand\s+in\s+between\b/gi, 'stood in the way of', "Literal calque for Georgian idiom 'ხელი შეუშალა'.", "Translate 'ხელი შეუშალა' as 'hindered / stood in the way of'."],
        [/ყურადღება\s+არ\s+მიაქცი/, /(?!)^/, /\bdid\s+not\s+turn\s+attention\s+to\b/gi, 'paid no attention to', "Literal calque for Georgian 'ყურადღება არ მიაქცია'.", "Translate 'ყურადღება არ მიაქცია' as 'paid no attention to'."],
    ];

    const KA_PARONYM_LOCKS = {
        'კედარი': {
            forms: ['კედარ', 'კედრის', 'კედრებ'],
            meaning: 'cedar tree',
            confused_with: 'კედელი (wall / fortress)',
            forbidden_en: ['wall', 'walls', 'fortress wall', 'fortress walls'],
            guard_source: 'კედელ|კედლ',
            hint: "კედარი/კედრის = cedar tree (NEVER wall or fortress, which is კედელი).",
        },
        'მეფე': {
            forms: ['მეფე', 'მეფემ', 'მეფეს', 'მეფის'],
            meaning: 'king / monarch',
            confused_with: 'თამარ მეფე (Queen Tamar)',
            forbidden_en: ['Queen Tamar'],
            guard_source: 'თამარ',
            hint: "მეფე/მეფეს = king/monarch (NEVER invent 'Queen Tamar' unless თამარ is in source).",
        },
        'ტყვე': {
            forms: ['ტყვე', 'ტყვემ', 'ტყვეს', 'ტყვის', 'ტყვეებ'],
            meaning: 'captive / prisoner',
            confused_with: 'ტყე (forest / woods)',
            forbidden_en: ['forest', 'woods'],
            guard_source: 'ტყე',
            hint: "ტყვე = captive/prisoner (NEVER forest, which is ტყე).",
        },
        'მთავარი': {
            forms: ['მთავარ', 'მთავრის', 'მთავარმა', 'მთავარს'],
            meaning: 'main / chief / prince',
            confused_with: 'მთვარე (moon)',
            forbidden_en: ['moon', 'lunar'],
            guard_source: 'მთვარ',
            hint: "მთავარი = main/prince/chief (NEVER moon, which is მთვარე).",
        },
        'ბრალი': {
            forms: ['ბრალ', 'ბრალი', 'ბრალის', 'ბრალს'],
            meaning: 'guilt / blame / fault',
            confused_with: 'ბრმა (blind)',
            forbidden_en: ['blind'],
            guard_source: 'ბრმა',
            hint: "ბრალი = guilt/blame (NEVER blind, which is ბრმა).",
        },
        'მსახური': {
            forms: ['მსახურ', 'მსახური', 'მსახურმა', 'მსახურს'],
            meaning: 'servant / attendant',
            confused_with: 'სამსახური (job / employment)',
            forbidden_en: ['job', 'employment'],
            guard_source: 'სამსახურ',
            hint: "მსახური = servant/attendant (NEVER job/employment, which is სამსახური).",
        },
        'წყალი': {
            forms: ['წყალ', 'წყალი', 'წყლის', 'წყალს'],
            meaning: 'water',
            confused_with: 'წელი (year)',
            forbidden_en: ['year', 'years'],
            guard_source: 'წელ',
            hint: "წყალი = water (NEVER year, which is წელი).",
        },
        // Iteration 3 paronym locks: ხელი/ხევი, წიგნი/ციხე, ბარი/ბაღი, გული/გუნდი
        'ხელი': {
            forms: ['ხელი', 'ხელმა', 'ხელს', 'ხელის', 'ხელით', 'ხელში', 'ხელებ'],
            meaning: 'hand / arm',
            confused_with: 'ხევი (gorge / ravine)',
            forbidden_en: ['gorge', 'ravine'],
            guard_source: 'ხევ(?:ი|მა|ს|ის|ში|ით|ებ)',
            chunk_lock_requires: 'ხევ|მთ|მდინარ|კლდ',
            hint: "ხელი = hand/arm (NEVER gorge/ravine, which is ხევი).",
        },
        'ხევი': {
            forms: ['ხევი', 'ხევმა', 'ხევს', 'ხევის', 'ხევში', 'ხევით'],
            meaning: 'gorge / ravine',
            confused_with: 'ხელი (hand / arm)',
            forbidden_en: ['hand', 'hands'],
            guard_source: 'ხელ(?:ი|მა|ს|ის|ში|ით|ებ)',
            hint: "ხევი = gorge/ravine (NEVER hand, which is ხელი).",
        },
        'წიგნი': {
            forms: ['წიგნი', 'წიგნმა', 'წიგნს', 'წიგნის', 'წიგნში', 'წიგნებ'],
            meaning: 'book',
            confused_with: 'ციხე (fortress / prison)',
            forbidden_en: ['fortress', 'prison'],
            guard_source: 'ციხ(?:ე|ემ|ეს|ის|ეში|ეებ)',
            chunk_lock_requires: 'ციხ|კოშკ|გალავან|მეფ|ომ|ჯარ',
            hint: "წიგნი = book (NEVER fortress/prison, which is ციხე).",
        },
        'ციხე': {
            forms: ['ციხე', 'ციხემ', 'ციხეს', 'ციხის', 'ციხეში', 'ციხეებ'],
            meaning: 'fortress / prison',
            confused_with: 'წიგნი (book)',
            forbidden_en: ['book', 'books'],
            guard_source: 'წიგნ',
            hint: "ციხე = fortress/prison (NEVER book, which is წიგნი).",
        },
        'ბარი': {
            forms: ['ბარი', 'ბარში', 'ბარის', 'ბარს', 'ბარიდან'],
            meaning: 'lowland / plain / bar',
            confused_with: 'ბაღი (garden / orchard)',
            forbidden_en: ['garden', 'orchard'],
            guard_source: 'ბაღ(?:ი|მა|ს|ის|ში|ებ)',
            hint: "ბარი = lowland/plain/bar (NEVER garden/orchard, which is ბაღი).",
        },
        'ბაღი': {
            forms: ['ბაღი', 'ბაღში', 'ბაღის', 'ბაღს', 'ბაღებ'],
            meaning: 'garden / orchard',
            confused_with: 'ბარი (bar / lowland)',
            forbidden_en: ['tavern', 'lowland'],
            guard_source: 'ბარ(?:ი|ში|ის|ს|იდან)',
            hint: "ბაღი = garden/orchard (NEVER bar/tavern/lowland, which is ბარი).",
        },
        'გული': {
            forms: ['გული', 'გულმა', 'გულს', 'გულის', 'გულით', 'გულში'],
            meaning: 'heart',
            confused_with: 'გუნდი (choir / team / squad)',
            forbidden_en: ['choir', 'team', 'squad'],
            guard_source: 'გუნდ(?:ი|მა|ს|ის|ში|ებ)',
            chunk_lock_requires: 'გუნდ|სიმღერ|მგალობელ|მოთამაშ',
            hint: "გული = heart (NEVER choir/team, which is გუნდი).",
        },
        'გუნდი': {
            forms: ['გუნდი', 'გუნდმა', 'გუნდს', 'გუნდის', 'გუნდში', 'გუნდებ'],
            meaning: 'team / choir / squad',
            confused_with: 'გული (heart)',
            forbidden_en: ['heart', 'hearts'],
            guard_source: 'გულ(?:ი|მა|ს|ის|ით|ში)',
            hint: "გუნდი = team/choir/squad (NEVER heart, which is გული).",
        },
    };

    const KA_EN_FEMALE_PAIRS = [
        ['ნინო', /\bNino\b/i],
        ['თამარ', /\bTamar(?:a)?\b/i],
        ['მარიამ', /\bMariam\b/i],
        ['ეკა', /\bEka\b/i],
        ['ანა', /\b(?:Ana|Anna)\b/i],
        ['ქეთევან', /\bKetevan\b/i],
        ['მაია', /\b(?:Maia|Maya)\b/i],
        ['ნათია', /\bNatia\b/i],
        ['ელენე', /\bElene\b/i],
        ['სოფო', /\b(?:Sopho|Sofo)\b/i],
        ['სოფიო', /\b(?:Sophio|Sofio)\b/i],
        ['სალომე', /\bSalome\b/i],
        ['დედა', /\b(?:mother|mom|mama)\b/i],
        ['დედის', /\b(?:mother|mom|mama)\b/i],
        ['ბები', /\b(?:grandmother|grandma|granny)\b/i],
        ['გოგონ', /\b(?:girl|young\s+woman|maiden)\b/i],
        ['ქალბატონ', /\b(?:lady|woman|madam)\b/i],
        ['დედოფალ', /\bqueen\b/i],
    ];
    const KA_EN_MALE_PAIRS = [
        ['გიორგი', /\b(?:Giorgi|George)\b/i],
        ['დავით', /\b(?:Davit|David)\b/i],
        ['ირაკლი', /\bIrakli\b/i],
        ['ლევან', /\bLevan\b/i],
        ['ნიკა', /\bNika\b/i],
        ['ნიკოლოზ', /\bNikoloz\b/i],
        ['ალექსანდრე', /\b(?:Aleksandre|Alexander)\b/i],
        ['ზურაბ', /\bZurab\b/i],
        ['თორნიკე', /\bTornike\b/i],
        ['ვახტანგ', /\bVakhtang\b/i],
        ['ბექა', /\bBeka\b/i],
        ['შოთა', /\bShota\b/i],
        ['ილია', /\bIlia\b/i],
        ['აკაკი', /\bAkaki\b/i],
        ['ვაჟა', /\bVazha\b/i],
        ['ერეკლე', /\bErekle\b/i],
        ['ლუკა', /\bLuka\b/i],
        ['სანდრო', /\bSandro\b/i],
        ['გურამ', /\bGuram\b/i],
        ['ოთარ', /\bOtar\b/i],
        ['ლაშა', /\bLasha\b/i],
        ['ზაზა', /\bZaza\b/i],
        ['კახა', /\bKakha\b/i],
        ['მიხეილ', /\b(?:Mikheil|Mikhail)\b/i],
        ['მამა', /\b(?:father|dad|papa)\b/i],
        ['მამის', /\b(?:father|dad|papa)\b/i],
        ['ბაბუ', /\b(?:grandfather|grandpa)\b/i],
        ['პაპა', /\b(?:grandfather|grandpa)\b/i],
        ['პაპის', /\b(?:grandfather|grandpa)\b/i],
        ['მეფე', /\b(?:king|monarch)\b/i],
        ['ბიჭი', /\bboy\b/i],
        ['ვაჟი', /\b(?:boy|son)\b/i],
        ['ბიძა', /\buncle\b/i],
        ['ძმა', /\bbrother\b/i],
        ['ძმის', /\bbrother\b/i],
    ];
    const EN_THAT_SPLIT_RE = /(\s+that\s+)/i;
    const KA_ROM_SPLIT_RE = /(?:,\s*|\s+)რომ(?:\s+|$)/;
    const HER_POSSESSIVE_RE = /\bher\b(?=\s+(?!to\b|from\b|with\b|for\b|at\b|in\b|on\b|by\b|of\b|and\b|or\b|but\b|that\b|who\b|which\b|when\b|while\b|as\b|into\b|onto\b|about\b|after\b|before\b|because\b|if\b|then\b|so\b|out\b|up\b|down\b|away\b|back\b|over\b|through\b)[A-Za-z])/gi;

    function _splitOnce(str, re) {
        const m = str.match(re);
        if (!m || m.index === undefined) return [str];
        return [str.slice(0, m.index), m[0], str.slice(m.index + m[0].length)];
    }

    function _analyzeSentenceProdropGender(src, enS, kaS, activeGender, chunkFemaleOnly, chunkMaleOnly) {
        const enHasMaleActor = EN_MALE_ACTOR_RE.test(enS);
        const enHasFemaleActor = EN_FEMALE_ACTOR_RE.test(enS);
        const kaSFemale = kaS ? _hasKaFemaleCue(kaS) : false;
        const kaSMale = kaS ? _hasKaMaleCue(kaS) : false;

        let hasMatchedF = false;
        for (const [kaCue, enRe] of KA_EN_FEMALE_PAIRS) {
            if (_hasKaWordCue(src, kaCue) && enRe.test(enS)) { hasMatchedF = true; break; }
        }
        let hasMatchedM = false;
        for (const [kaCue, enRe] of KA_EN_MALE_PAIRS) {
            if (_hasKaWordCue(src, kaCue) && enRe.test(enS)) { hasMatchedM = true; break; }
        }

        if ((enHasMaleActor && enHasFemaleActor) || (kaSFemale && kaSMale)) {
            const enSplit = _splitOnce(enS, EN_THAT_SPLIT_RE);
            if (enSplit.length === 3) {
                const [enMat, , enSub] = enSplit;
                const kaSplit = kaS ? _splitOnce(kaS, KA_ROM_SPLIT_RE) : [kaS];
                const kaMat = kaSplit.length === 3 ? kaSplit[0] : '';
                const kaMatFemale = kaMat ? _hasKaFemaleCue(kaMat) : false;
                const kaMatMale = kaMat ? _hasKaMaleCue(kaMat) : false;

                const enMatFemale = EN_FEMALE_ACTOR_RE.test(enMat);
                const enMatMale = EN_MALE_ACTOR_RE.test(enMat);
                const enSubMale = EN_MALE_ACTOR_RE.test(enSub);
                const enSubFemale = EN_FEMALE_ACTOR_RE.test(enSub);

                if (!enMatMale && !kaMatMale && enSubMale && (kaMatFemale || enMatFemale || activeGender === 'she/her')) {
                    return { targetGender: 'she/her', scope: 'matrix', nextActive: 'she/her' };
                }
                if (!enMatFemale && !kaMatFemale && enSubFemale && (kaMatMale || enMatMale || activeGender === 'he/him')) {
                    return { targetGender: 'he/him', scope: 'matrix', nextActive: 'he/him' };
                }
            }
            return { targetGender: null, scope: 'none', nextActive: null };
        }

        let sentGender = null;
        if ((kaSFemale && !kaSMale) || (hasMatchedF && !enHasMaleActor && !kaSMale)) {
            sentGender = 'she/her';
        } else if ((kaSMale && !kaSFemale) || (hasMatchedM && !enHasFemaleActor && !kaSFemale)) {
            sentGender = 'he/him';
        }
        const nextActive = sentGender !== null ? sentGender : activeGender;

        if (!enHasMaleActor && !kaSMale && (chunkFemaleOnly || sentGender === 'she/her' || activeGender === 'she/her')) {
            return { targetGender: 'she/her', scope: 'full', nextActive: nextActive || 'she/her' };
        }
        if (!enHasFemaleActor && !kaSFemale && (chunkMaleOnly || sentGender === 'he/him' || activeGender === 'he/him')) {
            return { targetGender: 'he/him', scope: 'full', nextActive: nextActive || 'he/him' };
        }
        return { targetGender: null, scope: 'none', nextActive };
    }
    const EN_MALE_ACTOR_RE = /\b(?:Giorgi|George|Davit|David|Irakli|Levan|Nika|Nikoloz|Aleksandre|Alexander|Zurab|Tornike|Vakhtang|Beka|Shota|Ilia|Akaki|Vazha|Erekle|Luka|Sandro|Guram|Otar|Lasha|Zaza|Kakha|Mikheil|Mikhail|king|monarch|prince|father|dad|papa|grandfather|grandpa|boy|son|brother|uncle|husband|man|gentleman|knight|monk|priest|soldier|captain)\b/i;
    const EN_FEMALE_ACTOR_RE = /\b(?:Nino|Tamara?|Mariam|Eka|Ana|Anna|Ketevan|Maia|Maya|Natia|Elene|Sopho|Sophio|Sofo|Salome|mother|mom|mama|grandmother|grandma|granny|girl|woman|lady|madam|queen|sister|aunt|wife|daughter)\b/i;
    const EN_MALE_PRON_RE = /\b(?:he|him|his|himself)\b/gi;
    const EN_FEMALE_PRON_RE = /\b(?:she|her|hers|herself)\b/gi;

    const KA_FEMALE_CUES = [
        'ნინო', 'თამარ', 'მარიამ', 'ეკა', 'ანა', 'ქეთევან', 'მაია', 'ელენე',
        'სოფო', 'სოფიო', 'ნათია', 'მზია', 'მანანა', 'ლალი', 'ლია', 'ნაირა',
        'სალომე', 'თეა', 'ხათუნა', 'დედა', 'დედის', 'ბები', 'გოგონ', 'ქალბატონ', 'დედოფალ',
    ];
    const KA_MALE_CUES = [
        'გიორგი', 'დავით', 'ირაკლი', 'ლევან', 'ნიკა', 'ნიკოლოზ', 'ალექსანდრე',
        'ზურაბ', 'თორნიკე', 'ვახტანგ', 'ბექა', 'შოთა', 'ილია', 'აკაკი', 'ვაჟა',
        'ერეკლე', 'ლუკა', 'სანდრო', 'გურამ', 'ოთარ', 'ლაშა', 'ზაზა', 'კახა', 'მიხეილ',
        'მამა', 'მამის', 'პაპა', 'პაპის', 'პაპამ', 'ბაბუ', 'მეფე', 'ბიჭი', 'ბიჭის', 'ვაჟი', 'ვაჟის', 'ბიძა', 'ძმა', 'ძმის',
    ];
    const KA_CASE_SUFFIX_PAT = '(?:ი|მ|მა|ს|სა|ის|სი|ით|თი|ად|ო|ებ[ა-ჰ]*)?';
    const KA_FEMALE_CUE_RE = new RegExp(
        `(?<![\\u10A0-\\u10FF])(?:(?:ნინო|თამარ|მარიამ|ქეთევან|ელენე|სოფიო|ნათია|მანანა|ნაირა|სალომე|ხათუნა|ბები|გოგონ|ქალბატონ|დედოფალ)[ა-ჰ]{0,4}|(?:ეკა|ანა|მაია|სოფო|მზია|ლალი|ლია|თეა|დედა|დედის)${KA_CASE_SUFFIX_PAT})(?![ა-ჰ])`
    );
    const KA_MALE_CUE_RE = new RegExp(
        `(?<![\\u10A0-\\u10FF])(?:(?:გიორგი|დავით|ირაკლი|ლევან|ნიკოლოზ|ალექსანდრ|ზურაბ|თორნიკე|ვახტანგ|აკაკი|ერეკლე|სანდრო|გურამ|ოთარ|მიხეილ|ბაბუ|მეფე|ბიჭ|ვაჟ)[ა-ჰ]{0,4}|(?:ნიკა|ბექა|შოთა|ილია|ვაჟა|ლუკა|ლაშა|ზაზა|კახა|მამა|მამის|პაპა|პაპის|პაპამ|ბიძა|ძმა|ძმის)${KA_CASE_SUFFIX_PAT})(?![ა-ჰ])`
    );
    function _hasKaFemaleCue(text) {
        return Boolean(text && KA_FEMALE_CUE_RE.test(text));
    }
    function _hasKaMaleCue(text) {
        return Boolean(text && KA_MALE_CUE_RE.test(text));
    }
    function _hasKaWordCue(text, cue) {
        if (!text || !cue) return false;
        const esc = cue.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        return new RegExp(`(?<![\\u10A0-\\u10FF])${esc}${KA_CASE_SUFFIX_PAT}(?![ა-ჰ])`).test(text);
    }

    const EN_LITERARY_KNOWLEDGE_BLOCKS = {
        idioms: "NATIVE KA->EN IDIOM MASTERY: Never translate Georgian somatic or figurative idioms word-for-word. Render naturally into literary English: სული მოითქვა -> caught one's breath; ენით დაკოდილი -> wounded by harsh words; თვალი შეავლო -> glanced over; გულთან ახლოს მიიტანა -> took to heart; ხელი ჩაიქნია -> gave up / dismissed it with a wave; ფეხი აუწყო -> kept pace with; ყური დაუგდო -> heeded / listened closely; თვალი დახუჭა -> turned a blind eye; ენა ჩაუვარდა -> was left speechless; თავბრუ დაეხვა -> grew dizzy / felt overwhelmed; გული გაუტყდა -> lost heart; ფრთები შეესხა -> felt inspired / took flight; წყალს გაატანა -> threw away / wasted; ცამდე აიყვანა -> praised to the skies; ქვა ქვაზე არ დატოვა -> left no stone unturned / tore to shreds; ჭკუაზე არ იყო -> was beside oneself; გული დასწყდა -> felt saddened; მხრები აიჩეჩა -> shrugged; თავი გააქნია -> shook one's head; თვალი ვერ მოსწყვიტა -> couldn't take one's eyes off; გული გადაუშალა -> opened one's heart; კბილი კბილს დააჭირა -> gritted one's teeth; ცივი წყალი გადაასხა -> poured cold water on.",
        evidentials_and_particles: "GEORGIAN SERIES III EVIDENTIALS & MODAL PARTICLES: Never leave Georgian particles untranslated or romanized (turme/khom/gana/netav/aba). Series III perfect verbs (-ია/-ა with dative subject) and თურმე express unwitnessed discovery or inference -> render naturally with 'apparently', 'evidently', 'it turned out', or 'they say' (e.g. თურმე მეფეს აუშენებია -> 'It turned out the king had built it' / 'Evidently, the king had built it'). Render ხომ via natural English tag questions or 'surely/after all'; განა via rhetorical incredulity ('surely not', 'could it really be'); ნეტავ via 'I wonder' or 'if only'; აბა via 'well / come now'; კიდეც via 'even / in fact'; მაინც via 'still / nonetheless'.",
        cultural_proper_nouns: "CANONICAL GEORGIAN CULTURAL & HISTORICAL NAMES: Always use standard modern English spellings (never oblique stems like *Mtskheti/*Svanethi/*Kakhetis or Russian 'Gruzia'): თბილისი->Tbilisi, მცხეთა->Mtskheta, სვანეთი->Svaneti, სვეტიცხოველი->Svetitskhoveli, ვაჟა-ფშაველა->Vazha-Pshavela, შოთა რუსთაველი->Shota Rustaveli, ვეფხისტყაოსანი->The Knight in the Panther's Skin, ილია ჭავჭავაძე->Ilia Chavchavadze, აკაკი წერეთელი->Akaki Tsereteli, გალაკტიონ ტაბიძე->Galaktion Tabidze, ბათუმი->Batumi, ქუთაისი->Kutaisi, კახეთი->Kakheti, ყაზბეგი->Kazbegi, მტკვარი->Mtkvari, ალაზანი->Alazani, გელათი->Gelati, ვარძია->Vardzia, დავით აღმაშენებელი->David the Builder, თამარ მეფე->Queen Tamar, ერეკლე II->Erekle II.",
        gender_and_prodrop: "GEORGIAN PRO-DROP & PRONOUN GENDER RESOLUTION: Georgian 3rd-person pronouns (ის/მან/მას/მისი) are genderless and often omitted. Track named characters and kinship terms carefully (e.g., ნინო, თამარ, დედა, ბებია -> she/her; გიორგი, დავით, მამა, მეფე -> he/him) and keep pronoun gender 100% consistent across sentences. Never mistranslate ბებია as 'Auntie' (always Grandmother/Grandma).",
        literary_craft_and_calques: "PUBLICATION-GRADE ENGLISH LITERARY CRAFT: Eliminate Soviet/Russian-influenced English calques ('for today's day' -> 'today', 'in the frames of' -> 'within', 'on the territory of' -> 'in', 'carry out a meeting' -> 'hold a meeting', 'realize a project' -> 'implement a project', 'in the sphere of' -> 'in the field of'). Vary sentence openings and rhythm; convert Georgian „…“ quotes to crisp English \"...\" typography. Contrastive examples: [KA] ნინომ სული მოითქვა და სვეტიცხოველს თვალი შეავლო -> [EN] Nino caught her breath and cast a glance over Svetitskhoveli. [KA] თურმე ეს ტაძარი მეფეს აუშენებია -> [EN] As it turned out, the king himself had built this cathedral.",
    };

    function getEnKnowledgeBase() {
        return Object.values(EN_LITERARY_KNOWLEDGE_BLOCKS).join('\n\n');
    }

    function getEnPromptRules(source = '', domain = '', maxChars = 2400) {
        const src = String(source || '').trim();
        const parts = [EN_LITERARY_KNOWLEDGE_BLOCKS.literary_craft_and_calques];
        if (!src || /(?:თურმე|ხომ|განა|ნეტავ|აბა|კიდეც|მაინც|მგონი|ჰოდა|ვითომ|ებია|ულა)/.test(src)) {
            parts.push(EN_LITERARY_KNOWLEDGE_BLOCKS.evidentials_and_particles);
        }
        if (src) {
            const matchedIdioms = KA_TO_EN_IDIOMS.filter(it => src.includes(it.ka_stem)).map(it => `${it.ka} => ${it.en}`);
            parts.push(matchedIdioms.length ? `SOURCE IDIOMS (render idiomatically): ${matchedIdioms.slice(0, 10).join('; ')}.` : EN_LITERARY_KNOWLEDGE_BLOCKS.idioms);
        } else {
            parts.push(EN_LITERARY_KNOWLEDGE_BLOCKS.idioms);
        }
        if (src) {
            const matchedNames = [];
            for (const [kaName, enName] of Object.entries(KA_CANONICAL_PROPER_NOUNS)) {
                const stem = (kaName.length >= 5 && /[იაეოუ]$/.test(kaName)) ? kaName.slice(0, -1) : kaName;
                if (src.includes(stem)) matchedNames.push(`${kaName}=>${enName}`);
            }
            if (matchedNames.length) parts.push(`CANONICAL GEORGIAN NAMES: ${matchedNames.slice(0, 12).join('; ')}.`);
            else if (['historical_diplomatic', 'literary_narrative', 'cultural'].includes(domain)) parts.push(EN_LITERARY_KNOWLEDGE_BLOCKS.cultural_proper_nouns);
        } else {
            parts.push(EN_LITERARY_KNOWLEDGE_BLOCKS.cultural_proper_nouns);
        }
        if (src) {
            const matchedParonyms = [];
            for (const info of Object.values(KA_PARONYM_LOCKS)) {
                const guardRe = info.guard_source ? new RegExp(info.guard_source) : null;
                if (info.forms.some(f => src.includes(f)) && (!guardRe || !guardRe.test(src))) {
                    matchedParonyms.push(info.hint);
                }
            }
            if (matchedParonyms.length) parts.push(`PARONYM LOCKS: ${matchedParonyms.slice(0, 5).join(' ')}`);
        }
        parts.push(EN_LITERARY_KNOWLEDGE_BLOCKS.gender_and_prodrop);

        let assembled = '';
        for (const block of parts) {
            const sep = assembled ? '\n\n' : '';
            if (assembled.length + sep.length + block.length <= maxChars) {
                assembled += sep + block;
            } else {
                const remaining = maxChars - assembled.length - sep.length;
                if (remaining >= 120) {
                    const cut = block.slice(0, remaining).replace(/\s+\S*$/, '').replace(/[ ,;:]+$/, '');
                    assembled += sep + cut + '.';
                }
                break;
            }
        }
        return assembled;
    }

    function scoreEnglishFluency(source, candidate, chapterContext = null) {
        const src = String(source || '').trim();
        const cand = String(candidate || '').trim();
        if (!cand) {
            return {
                score: 0,
                metrics: {
                    script_leak_count: 0,
                    particle_leak_count: 0,
                    idiom_calque_count: 0,
                    soviet_calque_count: 0,
                    transliteration_error_count: 0,
                    gender_mismatch_count: 0,
                    repetitive_starter_count: 0,
                    sentence_rhythm_penalty: 0,
                },
                suggestions: ['Produce a complete, natural English translation.'],
            };
        }

        const suggestions = [];
        const kaScriptHits = cand.match(KA_SCRIPT_IN_EN_RE) || [];
        const foreignHits = cand.match(new RegExp(FOREIGN_SCRIPT_IN_EN_RE.source, 'g')) || [];
        const script_leak_count = kaScriptHits.length + foreignHits.length;
        if (script_leak_count) suggestions.push('Remove all non-Latin/Georgian script leaks from English output.');

        let particle_leak_count = 0;
        for (const [kaPart, pat, , , fix] of KA_PARTICLE_LEAKS) {
            const m = cand.match(pat);
            if (m) {
                const isKaScript = /[\u10A0-\u10FF\u1C90-\u1CBF]/.test(m[0]);
                if (isKaScript || (src && src.includes(kaPart)) || (kaPart !== 'აბა' && kaPart !== 'განა')) {
                    particle_leak_count++;
                    suggestions.push(fix);
                }
            }
        }

        let idiom_calque_count = 0;
        if (src) {
            for (const [kaRe, kaGuard, enBad, , , fix] of KA_TO_EN_IDIOM_CALQUES) {
                if (kaRe.test(src) && !kaGuard.test(src)) {
                    const reClone = new RegExp(enBad.source, enBad.flags.replace('g', ''));
                    if (reClone.test(cand)) {
                        idiom_calque_count++;
                        suggestions.push(fix);
                    }
                }
            }
        }

        let soviet_calque_count = 0;
        for (const [calRe, , , fix] of SOVIET_EN_CALQUES) {
            const reClone = new RegExp(calRe.source, calRe.flags.replace('g', ''));
            if (reClone.test(cand)) {
                soviet_calque_count++;
                suggestions.push(fix);
            }
        }

        let transliteration_error_count = 0;
        for (const [kaStem, badRe, canonical] of KA_CANONICAL_TRANSLITERATIONS) {
            if (!src || src.includes(kaStem)) {
                const reClone = new RegExp(badRe.source, badRe.flags.replace('g', ''));
                if (reClone.test(cand)) {
                    transliteration_error_count++;
                    suggestions.push(`Use canonical English spelling "${canonical}".`);
                }
            }
        }

        let gender_mismatch_count = 0;
        if (src && /[\u10A0-\u10FF]/.test(src)) {
            let hasFemale = _hasKaFemaleCue(src);
            let hasMale = _hasKaMaleCue(src);
            if (chapterContext && typeof chapterContext === 'object') {
                const cg = chapterContext.character_genders || chapterContext.characterGenders || {};
                if (cg && typeof cg === 'object') {
                    const vals = Object.values(cg).map(v => String(v).toLowerCase());
                    if (vals.some(v => v.includes('she'))) hasFemale = true;
                    if (vals.some(v => v.includes('he') && !v.includes('she'))) hasMale = true;
                }
            }
            const chunkFemaleOnly = hasFemale && !hasMale;
            const chunkMaleOnly = hasMale && !hasFemale;
            let activeGender = chunkFemaleOnly ? 'she/her' : (chunkMaleOnly ? 'he/him' : null);

            const srcSents = src.split(/[.!?…]+/).map(s => s.trim()).filter(Boolean);
            const candSents = cand.split(/[.!?…]+/).map(s => s.trim()).filter(Boolean);
            const aligned = srcSents.length === candSents.length && candSents.length > 0;

            let femaleMismatchHits = 0;
            let maleMismatchHits = 0;
            for (let idx = 0; idx < candSents.length; idx++) {
                const enS = candSents[idx];
                const kaS = aligned ? srcSents[idx] : '';
                const analysis = _analyzeSentenceProdropGender(src, enS, kaS, activeGender, chunkFemaleOnly, chunkMaleOnly);
                activeGender = analysis.nextActive;
                if (analysis.scope === 'none' || !analysis.targetGender) continue;
                const checkSpan = analysis.scope === 'matrix' ? _splitOnce(enS, EN_THAT_SPLIT_RE)[0] : enS;
                if (analysis.targetGender === 'she/her') {
                    const maleProns = checkSpan.match(EN_MALE_PRON_RE) || [];
                    femaleMismatchHits += maleProns.length;
                } else if (analysis.targetGender === 'he/him') {
                    const femaleProns = checkSpan.match(EN_FEMALE_PRON_RE) || [];
                    maleMismatchHits += femaleProns.length;
                }
            }
            gender_mismatch_count = femaleMismatchHits + maleMismatchHits;
            if (femaleMismatchHits) {
                suggestions.push('Georgian source sentence centers on a female character without male referents; replace mismatched he/him/his with she/her.');
            }
            if (maleMismatchHits) {
                suggestions.push('Georgian source sentence centers on a male character without female referents; replace mismatched she/her with he/him/his.');
            }
        }

        const sents = cand.split(/[.!?]+/).map(s => s.trim()).filter(s => s.split(/\s+/).filter(Boolean).length >= 3);
        let repetitive_starter_count = 0;
        if (sents.length >= 3) {
            const starters = Object.create(null);
            for (const s of sents) {
                const mFirst = s.match(/^["'“”‘’(\s]*([A-Za-z]+)/);
                if (mFirst) {
                    const w = mFirst[1].toLowerCase();
                    starters[w] = (starters[w] || 0) + 1;
                }
            }
            for (const [w, cnt] of Object.entries(starters)) {
                if (cnt >= 3 && cnt / sents.length >= 0.5) {
                    repetitive_starter_count += cnt - 2;
                    suggestions.push(`Vary repetitive sentence openings starting with "${w}".`);
                }
            }
        }

        let sentence_rhythm_penalty = 0;
        if (sents.length) {
            const avgWords = sents.reduce((acc, s) => acc + s.split(/\s+/).filter(Boolean).length, 0) / sents.length;
            if (avgWords > 48) {
                sentence_rhythm_penalty = 6;
                suggestions.push('Break overly long run-on sentences into clearer, better-paced English prose.');
            }
        }

        const penalty =
            Math.min(45, script_leak_count * 25) +
            Math.min(28, particle_leak_count * 14) +
            Math.min(36, idiom_calque_count * 14) +
            Math.min(28, soviet_calque_count * 10) +
            Math.min(24, transliteration_error_count * 10) +
            Math.min(24, gender_mismatch_count * 12) +
            Math.min(12, repetitive_starter_count * 4) +
            sentence_rhythm_penalty;
        const score = Math.max(0, Math.min(100, 100 - penalty));

        return {
            score,
            metrics: {
                script_leak_count,
                particle_leak_count,
                idiom_calque_count,
                soviet_calque_count,
                transliteration_error_count,
                gender_mismatch_count,
                repetitive_starter_count,
                sentence_rhythm_penalty,
            },
            suggestions: [...new Set(suggestions)],
        };
    }

    function _preserveCaseReplaceEn(re, repl, text) {
        const gRe = new RegExp(re.source, re.flags.includes('g') ? re.flags : re.flags + 'g');
        return String(text || '').replace(gRe, (...args) => {
            const orig = args[0];
            let expanded = repl;
            for (let idx = 1; idx < args.length - 2; idx++) {
                expanded = expanded.replace(new RegExp(`\\$${idx}`, 'g'), args[idx] || '');
            }
            if (orig && /[A-Z]/.test(orig[0]) && expanded && /[a-z]/.test(expanded[0])) {
                return expanded[0].toUpperCase() + expanded.slice(1);
            }
            return expanded;
        });
    }

    function diagnoseEnglishTranslation(source, candidate, glossary = null) {
        const issues = [];
        const src = String(source || '').trim();
        const cand = String(candidate || '').trim();
        if (!cand) {
            return {
                score: 0,
                issues: [{ severity: 'critical', rule: 'empty_output', span: '', message: 'English translation is empty.', fix: 'Translate the Georgian source completely into natural English.' }],
                criticalCount: 1, critical_count: 1,
                majorCount: 0, major_count: 0,
                minorCount: 0, minor_count: 0,
                needsRepair: true, needs_repair: true,
            };
        }

        const add = (severity, rule, message, fix, span = '') => {
            issues.push({ severity, rule, span, message, fix });
        };

        if (/```|<\/?(?:think|tool_call|output|translation)\b/i.test(cand) || KA_TO_EN_PREAMBLE_RE.test(cand)) {
            add('critical', 'markup_or_preamble_leak', 'Model wrapper or preamble leaked into English translation.', 'Output ONLY clean English prose with no headers, tags, or fences.');
        }

        for (const [kaPart, pat, , msg, fix] of KA_PARTICLE_LEAKS) {
            const m = cand.match(pat);
            if (m) {
                const isKaScript = /[\u10A0-\u10FF\u1C90-\u1CBF]/.test(m[0]);
                if (isKaScript || (src && src.includes(kaPart)) || (!src && kaPart !== 'აბა')) {
                    add('major', 'untranslated_ka_particle', msg, fix, m[0]);
                }
            }
        }

        const kaHits = cand.match(KA_SCRIPT_IN_EN_RE);
        if (kaHits) {
            const sample = [...new Set(kaHits)].slice(0, 4).join(', ');
            add('critical', 'georgian_script_leak', `Georgian characters leaked into English translation (${sample}).`, 'Translate or transliterate every Georgian word into pure English.', sample);
        }

        if (FOREIGN_SCRIPT_IN_EN_RE.test(cand)) {
            add('critical', 'foreign_script_leak', 'Foreign non-Latin script leaked into English translation.', 'Remove non-Latin characters and write clean English prose.');
        }

        for (const [kaStem, badRe, canonical] of KA_CANONICAL_TRANSLITERATIONS) {
            if (!src || src.includes(kaStem)) {
                const reClone = new RegExp(badRe.source, badRe.flags.replace('g', ''));
                const m = cand.match(reClone);
                if (m) {
                    add('major', 'georgian_name_transliteration', `Broken transliteration "${m[0]}" for Georgian name "${kaStem}…".`, `Use canonical English spelling "${canonical}".`, m[0]);
                }
            }
        }

        for (const [calRe, , msg, fix] of SOVIET_EN_CALQUES) {
            const reClone = new RegExp(calRe.source, calRe.flags.replace('g', ''));
            const m = cand.match(reClone);
            if (m) {
                add('major', 'soviet_english_calque', `${msg} Found: "${m[0]}"`, fix, m[0]);
            }
        }

        if (src) {
            for (const [kaRe, kaGuard, enBad, , msg, fix] of KA_TO_EN_IDIOM_CALQUES) {
                if (kaRe.test(src) && !kaGuard.test(src)) {
                    const reClone = new RegExp(enBad.source, enBad.flags.replace('g', ''));
                    const m = cand.match(reClone);
                    if (m) {
                        add('major', 'ka_to_en_idiom_calque', `${msg} Found: "${m[0]}"`, fix, m[0]);
                    }
                }
            }
            if (src.includes('მეფე') && !src.includes('თამარ') && /\bQueen\s+Tamar\b/i.test(cand)) {
                add('major', 'ka_paronym_drift', 'Georgian "მეფე" hallucinated as "Queen Tamar" without "თამარ" in source.', 'Translate "მეფე" as "the king" or "monarch".', 'Queen Tamar');
            }
            if (/(?:კედარ|კედრის|კედრებ)/.test(src) && !/(?:კედელ|კედლ)/.test(src)) {
                const mCed = cand.match(/\b(?:fortress\s+walls?|(?:ancient|old|oldest)\s+walls?)\b/i);
                if (mCed) {
                    add('major', 'ka_paronym_drift', `Georgian "კედარი/კედრის" (cedar tree) confused with "კედელი" (wall): "${mCed[0]}".`, 'Translate "კედარი/კედრის" as "cedar" / "cedar tree".', mCed[0]);
                }
            }
            if (/(?<![\u10A0-\u10FF])ხევ(?:ი|მა|ს|ის|ში|ით)(?![ა-ჰ])/.test(src) && !/(?<![\u10A0-\u10FF])ხელ(?:ი|მა|ს|ის|ში|ით|ებ)/.test(src)) {
                const mKhev = cand.match(/\b(?:deep|narrow|mountain|dark|rocky)\s+hands?\b/i);
                if (mKhev) {
                    add('major', 'ka_paronym_drift', `Georgian "ხევი" (gorge/ravine) confused with "ხელი" (hand): "${mKhev[0]}".`, 'Translate "ხევი" as "gorge" or "ravine".', mKhev[0]);
                }
            }
            if (/(?<![\u10A0-\u10FF])ციხ(?:ე|ემ|ეს|ის|ეში|ეებ)(?![ა-ჰ])/.test(src) && !/წიგნ/.test(src)) {
                const mTsikh = cand.match(/\b(?:ancient|stone|mountain|old)\s+books?\b/i);
                if (mTsikh) {
                    add('major', 'ka_paronym_drift', `Georgian "ციხე" (fortress/prison) confused with "წიგნი" (book): "${mTsikh[0]}".`, 'Translate "ციხე" as "fortress" or "prison".', mTsikh[0]);
                }
            }
            if (/(?<![\u10A0-\u10FF])ბაღ(?:ი|მა|ს|ის|ში|ებ)(?![ა-ჰ])/.test(src) && !/(?<![\u10A0-\u10FF])ბარ(?:ი|ში|ის|ს|იდან)(?![ა-ჰ])/.test(src)) {
                const mBag = cand.match(/\b(?:blooming|green|quiet|royal|old)\s+(?:bar|tavern)\b/i);
                if (mBag) {
                    add('major', 'ka_paronym_drift', `Georgian "ბაღი" (garden/orchard) confused with "ბარი" (bar/lowland): "${mBag[0]}".`, 'Translate "ბაღი" as "garden" or "orchard".', mBag[0]);
                }
            }
        }

        if (src && src.length >= 120) {
            const srcSents = src.split(/[.!?…]+/).filter(s => s.trim().length >= 8);
            const candSents = cand.split(/[.!?…]+/).filter(s => s.trim().length >= 6);
            if (srcSents.length >= 3 && candSents.length <= Math.floor(srcSents.length * 0.67)) {
                add('major', 'sentence_omission', `Georgian source has ${srcSents.length} sentences, but English draft has only ${candSents.length} (possible dropped sentence).`, 'Translate every single Georgian sentence completely with nothing omitted.');
            }
            if (cand.length < src.length * 0.55) {
                add('major', 'short_output_ratio', 'English translation is suspiciously short compared to Georgian source.', 'Restore any omitted clauses or sentences from the Georgian source.');
            }
        }

        if (glossary && src) {
            const pairs = [];
            if (Array.isArray(glossary)) {
                for (const g of glossary) {
                    if (g && typeof g.en === 'string' && typeof g.ka === 'string' && g.en.trim().length >= 2 && g.ka.trim().length >= 2) {
                        pairs.push([g.en.trim(), g.ka.trim()]);
                    }
                }
            } else if (typeof glossary === 'object') {
                const map = glossary.mappings && typeof glossary.mappings === 'object' ? glossary.mappings : glossary;
                for (const [k, v] of Object.entries(map)) {
                    if (typeof k === 'string' && typeof v === 'string' && k.trim().length >= 2 && v.trim().length >= 2 && !['title', 'tone', 'engine', 'target_lang'].includes(k)) {
                        pairs.push([k.trim(), v.trim()]);
                    }
                }
            }
            for (const [enTerm, kaTerm] of pairs.slice(0, 18)) {
                const kaToks = kaTerm.match(/[ა-ჰ]{3,}/g) || [];
                if (kaToks.length && kaToks.some(t => src.includes((t.length >= 5 && /[იაეოუ]$/.test(t)) ? t.slice(0, -1) : t))) {
                    const esc = enTerm.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
                    if (!new RegExp(`\\b${esc}\\b`, 'i').test(cand)) {
                        add('major', 'glossary_drift', `Glossary term "${kaTerm}" should be rendered as "${enTerm}".`, `Use "${enTerm}" consistently for "${kaTerm}".`, enTerm);
                    }
                }
            }
        }

        const criticalCount = issues.filter(i => i.severity === 'critical').length;
        const majorCount = issues.filter(i => i.severity === 'major').length;
        const minorCount = issues.filter(i => i.severity === 'minor').length;
        const score = Math.max(0, 100 - criticalCount * 35 - majorCount * 16 - minorCount * 4);
        const needsRepair = criticalCount > 0 || majorCount > 0;
        return {
            score,
            issues,
            criticalCount, critical_count: criticalCount,
            majorCount, major_count: majorCount,
            minorCount, minor_count: minorCount,
            needsRepair, needs_repair: needsRepair,
        };
    }

    function _flipPronounsToFemaleEn(text) {
        let fixed = _preserveCaseReplaceEn(/\bhimself\b/gi, 'herself', text);
        fixed = _preserveCaseReplaceEn(/\bhim\b/gi, 'her', fixed);
        fixed = _preserveCaseReplaceEn(/\bhis\b(?=[.,;:!?)\]"”’]*(?:\s*$))/gi, 'hers', fixed);
        fixed = _preserveCaseReplaceEn(/\bhis\b/gi, 'her', fixed);
        fixed = _preserveCaseReplaceEn(/\bhe\b/gi, 'she', fixed);
        return fixed;
    }

    function _flipPronounsToMaleEn(text) {
        let fixed = _preserveCaseReplaceEn(/\bherself\b/gi, 'himself', text);
        fixed = _preserveCaseReplaceEn(/\bhers\b/gi, 'his', fixed);
        fixed = _preserveCaseReplaceEn(HER_POSSESSIVE_RE, 'his', fixed);
        fixed = _preserveCaseReplaceEn(/\bher\b/gi, 'him', fixed);
        fixed = _preserveCaseReplaceEn(/\bshe\b/gi, 'he', fixed);
        return fixed;
    }

    function _repairSentenceLevelGenderEn(src, text) {
        if (!src || !text || !/[\u10A0-\u10FF]/.test(src)) return text;
        const chunkHasFemale = _hasKaFemaleCue(src);
        const chunkHasMale = _hasKaMaleCue(src);
        const chunkFemaleOnly = chunkHasFemale && !chunkHasMale;
        const chunkMaleOnly = chunkHasMale && !chunkHasFemale;
        let activeGender = chunkFemaleOnly ? 'she/her' : (chunkMaleOnly ? 'he/him' : null);

        const parts = String(text).split(/([.!?…]+(?:\s+|$))/);
        const srcSents = src.split(/[.!?…]+/).map(s => s.trim()).filter(Boolean);
        const nonEmptyIndices = [];
        for (let i = 0; i < parts.length; i += 2) {
            if (parts[i].trim()) nonEmptyIndices.push(i);
        }
        const aligned = srcSents.length === nonEmptyIndices.length && nonEmptyIndices.length > 0;

        for (let ord = 0; ord < nonEmptyIndices.length; ord++) {
            const pIdx = nonEmptyIndices[ord];
            const enS = parts[pIdx];
            const kaS = aligned ? srcSents[ord] : '';
            const analysis = _analyzeSentenceProdropGender(src, enS, kaS, activeGender, chunkFemaleOnly, chunkMaleOnly);
            activeGender = analysis.nextActive;
            if (analysis.scope === 'none' || !analysis.targetGender) continue;

            if (analysis.scope === 'matrix') {
                const enSplit = _splitOnce(enS, EN_THAT_SPLIT_RE);
                if (enSplit.length === 3) {
                    const [enMat, sep, enSub] = enSplit;
                    if (analysis.targetGender === 'she/her' && /\b(?:he|him|his|himself)\b/i.test(enMat)) {
                        parts[pIdx] = _flipPronounsToFemaleEn(enMat) + sep + enSub;
                    } else if (analysis.targetGender === 'he/him' && /\b(?:she|her|hers|herself)\b/i.test(enMat)) {
                        parts[pIdx] = _flipPronounsToMaleEn(enMat) + sep + enSub;
                    }
                }
            } else {
                if (analysis.targetGender === 'she/her' && /\b(?:he|him|his|himself)\b/i.test(enS)) {
                    parts[pIdx] = _flipPronounsToFemaleEn(enS);
                } else if (analysis.targetGender === 'he/him' && /\b(?:she|her|hers|herself)\b/i.test(enS)) {
                    parts[pIdx] = _flipPronounsToMaleEn(enS);
                }
            }
        }
        return parts.join('');
    }

    function _selectBreathPossessiveEn(src, sentence) {
        if (/\b(?:she|her|hers|herself)\b/i.test(sentence)) return 'her';
        if (EN_FEMALE_ACTOR_RE.test(sentence) && !EN_MALE_ACTOR_RE.test(sentence)) return 'her';
        if (/\b(?:I|my|me|myself)\b/.test(sentence) || src.includes('მოვითქვი')) return 'my';
        if (/\b(?:we|our|us|ourselves)\b/i.test(sentence) || src.includes('მოვითქვით')) return 'our';
        if (/\b(?:they|their|them|themselves)\b/i.test(sentence) || src.includes('მოითქვეს')) return 'their';
        if (/\b(?:you|your|yourself)\b/i.test(sentence)) return 'your';
        if (_hasKaFemaleCue(src) && !_hasKaMaleCue(src)) return 'her';
        return 'his';
    }

    const _LOCAL_LLM_PREAMBLE_FILLER_RE = /^\s*(?:sure!?|certainly!?|of\s+course!?|here\s+you\s+go!?|okay!?|რა\s+თქმა\s+უნდა!?|სიამოვნებით!?)[ \t]*\n+/i;
    const _LOCAL_LLM_EN_PREAMBLE_RE = /^\s*(?:#{1,4}[ \t]+)?(?:\*\*)?(?:(?:sure|certainly|of\s+course)[,!.]?\s+)?(?:here\s+is\s+(?:the\s+|your\s+)?|here['’]s\s+(?:the\s+|your\s+)?)?(?:(?:natural|literary|accurate|polished|corrected|revised|final|faithful|full|complete|direct)\s+){0,2}(?:(?:georgian|english|ka|en)\s+)?(?:translation|translated\s+text|rendering|version|output|result|answer)(?:\s+(?:into|in)\s+(?:georgian|english))?(?:\*\*)?\s*:\s*/i;
    const _LOCAL_LLM_KA_PREAMBLE_RE = /^\s*(?:#{1,4}[ \t]+)?(?:\*\*)?(?:(?:რა\s+თქმა\s+უნდა|სიამოვნებით|მცოდნეო)[,!.]?\s+)?(?:აი,?\s+|აქ\s+არის\s+)?(?:(?:ლიტერატურული|ბუნებრივი|ზუსტი|გასწორებული|შესწორებული|საბოლოო)\s+)?(?:(?:ქართული|ინგლისური)\s+)?(?:თარგმანი|ტექსტი|ვერსია|შედეგი|პასუხი|მზადაა|გასწორებული|როგორ\s+ჟღერს)(?:\*\*)?\s*:\s*/i;
    const _LOCAL_LLM_TRAILING_NOTE_RE = /\n[ \t]*(?:(?:---|___|\*\*\*)[ \t]*\n+)?[ \t]*(?:\*\*)?(?:translator['’]?s?\s+notes?|notes?|translation\s+notes?|explanation|commentary|comments?|remarks?|შენიშვნა|შენიშვნები|მთარგმნელის\s+შენიშვნა|განმარტება|კომენტარი)(?:\*\*)?\s*:[\s\S]*$/i;
    const _LOCAL_LLM_TRAILING_SIGNOFF_RE = /\n[ \t]*(?:---|___|\*\*\*)[ \t]*\n[ \t]*(?:I\s+(?:have\s+)?(?:translated|preserved|kept|rendered)|Let\s+me\s+know|Hope\s+this\s+helps|Feel\s+free|თუ\s+გსურთ|იმედია)[\s\S]*$/i;
    const _LOCAL_LLM_INLINE_NOTE_RE = /[ \t]+(?:\((?:(?:translator['’]?s?\s+)?note|შენიშვნა)\s*:[^)\n]{3,280}\)|\[(?:(?:translator['’]?s?\s+)?note|შენიშვნა)\s*:[^\]\n]{3,280}\])\s*$/i;

    function sanitizeLocalLlmOutput(rawText, source = '', targetLang = 'en') {
        if (!rawText || typeof rawText !== 'string') return '';
        const src = String(source || '');
        let out = rawText.replace(/\r\n?/g, '\n');

        out = out.replace(/<(?:think|thinking|thought|reasoning)>[\s\S]*?<\/(?:think|thinking|thought|reasoning)>/gi, '');
        out = out.replace(/^[\s\S]*?<\/(?:think|thinking|thought|reasoning)>\s*/i, '');
        out = out.replace(/<(?:think|thinking|thought|reasoning)>[\s\S]*$/i, '');
        out = out.replace(/<tool_call>[\s\S]*?<\/tool_call>/gi, '');
        out = out.replace(/<\/?(?:translation|output|result|translated_text|response|answer)>/gi, '');

        out = out.trim();
        if (!out) return '';

        const wholeFence = out.match(/^```[a-zA-Z0-9_-]*[ \t]*\n?([\s\S]*?)\n?[ \t]*```$/);
        if (wholeFence) {
            out = wholeFence[1].trim();
        } else {
            out = out.replace(/^[ \t]*```[a-zA-Z0-9_-]*[ \t]*$/gm, '').trim();
        }

        for (let pass = 0; pass < 3; pass++) {
            const before = out;
            out = out.replace(_LOCAL_LLM_PREAMBLE_FILLER_RE, '');
            out = out.replace(_LOCAL_LLM_EN_PREAMBLE_RE, '');
            out = out.replace(_LOCAL_LLM_KA_PREAMBLE_RE, '');
            out = out.replace(KA_TO_EN_PREAMBLE_RE, '');
            const innerFence = out.match(/^```[a-zA-Z0-9_-]*[ \t]*\n?([\s\S]*?)\n?[ \t]*```$/);
            if (innerFence) out = innerFence[1].trim();
            out = out.trim();
            if (out === before) break;
        }

        const srcHasNote = /\b(?:note|notes|translator['’]?s?\s+note|commentary)\s*:|შენიშვნა\s*:/i.test(src);
        if (!srcHasNote) {
            const noteMatch = out.match(_LOCAL_LLM_TRAILING_NOTE_RE);
            if (noteMatch && out.slice(0, noteMatch.index).replace(/\s+/g, '').length >= 8) {
                out = out.slice(0, noteMatch.index).trim();
            }
            const signoffMatch = out.match(_LOCAL_LLM_TRAILING_SIGNOFF_RE);
            if (signoffMatch && out.slice(0, signoffMatch.index).replace(/\s+/g, '').length >= 8) {
                out = out.slice(0, signoffMatch.index).trim();
            }
            const inlineMatch = out.match(_LOCAL_LLM_INLINE_NOTE_RE);
            if (inlineMatch && out.slice(0, inlineMatch.index).replace(/\s+/g, '').length >= 8) {
                out = out.slice(0, inlineMatch.index).trim();
            }
        }

        const srcTrim = src.trim();
        const srcQuoted = /^[„“"«']/.test(srcTrim);
        if (!srcQuoted && out.length >= 6) {
            if (out.startsWith('"') && out.endsWith('"') && out.indexOf('"', 1) === out.length - 1) {
                out = out.slice(1, -1).trim();
            } else if (out.startsWith('„') && out.endsWith('“') && out.indexOf('“', 1) === out.length - 1) {
                out = out.slice(1, -1).trim();
            }
        }

        const paragraphs = out
            .split(/\n[ \t]*\n+/)
            .map(para => para
                .split('\n')
                .map(line => line.replace(/[ \t]{2,}/g, ' ').trim())
                .filter(Boolean)
                .join('\n')
            )
            .filter(Boolean);

        void targetLang;
        return paragraphs.join('\n\n').trim();
    }

    function cleanKaToEnTranslation(source, candidate) {
        if (!candidate || typeof candidate !== 'string') return '';
        const src = String(source || '');
        let out = sanitizeLocalLlmOutput(candidate, src, 'en');
        if (!out) return '';

        for (const [kaStem, badRe, canonical] of KA_CANONICAL_TRANSLITERATIONS) {
            if (!src || src.includes(kaStem)) {
                out = out.replace(badRe, canonical);
            }
        }

        for (const [calRe, repl] of SOVIET_EN_CALQUES) {
            out = _preserveCaseReplaceEn(calRe, repl, out);
        }

        if (src) {
            out = _repairSentenceLevelGenderEn(src, out);
        }

        if (src) {
            if (/(?:სული\s+მო[იეუვ]?თქვ|სულის\s+მოთქმ)/.test(src) && !/(?:დამშვიდ|დაწყნარ)/.test(src)) {
                const parts = out.split(/([.!?…]+(?:\s+|$))/);
                for (let idx = 0; idx < parts.length; idx += 2) {
                    let seg = parts[idx];
                    if (/\bcalm(?:ed|s|ing)?\s+down\b/i.test(seg)) {
                        const poss = _selectBreathPossessiveEn(src, seg);
                        seg = _preserveCaseReplaceEn(/\bto\s+calm\s+down\b/gi, `to catch ${poss} breath`, seg);
                        seg = _preserveCaseReplaceEn(/\bcalmed\s+down\b/gi, `caught ${poss} breath`, seg);
                        seg = _preserveCaseReplaceEn(/\bcalms\s+down\b/gi, `catches ${poss} breath`, seg);
                        seg = _preserveCaseReplaceEn(/\bcalming\s+down\b/gi, `catching ${poss} breath`, seg);
                        seg = _preserveCaseReplaceEn(/\bcalm\s+down\b/gi, `catch ${poss} breath`, seg);
                        parts[idx] = seg;
                    }
                }
                out = parts.join('');
            }
            for (const [kaRe, kaGuard, enBad, enRepl] of KA_TO_EN_IDIOM_CALQUES) {
                if (kaRe.source === 'სული\\s+მო[იეუვ]?თქვ|სულის\\s+მოთქმ') continue;
                if (kaRe.test(src) && !kaGuard.test(src)) {
                    out = _preserveCaseReplaceEn(enBad, enRepl, out);
                }
            }
            if (src.includes('მეფე') && !src.includes('თამარ')) {
                out = _preserveCaseReplaceEn(/\bQueen\s+Tamar\b/gi, 'the king', out);
                out = out.replace(/\b(the)\s+the\s+king\b/gi, '$1 king');
            }
            if (/(?:კედარ|კედრის|კედრებ)/.test(src) && !/(?:კედელ|კედლ)/.test(src)) {
                out = _preserveCaseReplaceEn(/\bfortress\s+walls\b/gi, 'cedar trees', out);
                out = _preserveCaseReplaceEn(/\bfortress\s+wall\b/gi, 'cedar tree', out);
                out = _preserveCaseReplaceEn(/\b(ancient|old|oldest|tall|great)\s+walls?\b/gi, '$1 cedar', out);
            }
            if (/(?<![\u10A0-\u10FF])ხევ(?:ი|მა|ს|ის|ში|ით)(?![ა-ჰ])/.test(src) && !/(?<![\u10A0-\u10FF])ხელ(?:ი|მა|ს|ის|ში|ით|ებ)/.test(src)) {
                out = _preserveCaseReplaceEn(/\b(deep|narrow|mountain|dark|rocky)\s+hands?\b/gi, '$1 gorge', out);
            }
            if (/(?<![\u10A0-\u10FF])ციხ(?:ე|ემ|ეს|ის|ეში|ეებ)(?![ა-ჰ])/.test(src) && !/წიგნ/.test(src)) {
                out = _preserveCaseReplaceEn(/\b(ancient|stone|mountain|old)\s+books?\b/gi, '$1 fortress', out);
            }
            if (/(?<![\u10A0-\u10FF])ბაღ(?:ი|მა|ს|ის|ში|ებ)(?![ა-ჰ])/.test(src) && !/(?<![\u10A0-\u10FF])ბარ(?:ი|ში|ის|ს|იდან)(?![ა-ჰ])/.test(src)) {
                out = _preserveCaseReplaceEn(/\b(blooming|green|quiet|royal|old)\s+(?:bar|tavern)\b/gi, '$1 garden', out);
            }
        }

        for (const [kaPart, pat, repl] of KA_PARTICLE_LEAKS) {
            if ((src && src.includes(kaPart)) || /[\u10A0-\u10FF]/.test(out) || (!src && kaPart !== 'აბა')) {
                if (repl) {
                    out = _preserveCaseReplaceEn(pat, repl, out);
                } else {
                    const delRe = new RegExp(`(?:,\\s*)?(?:${pat.source})(?:\\s*,)?`, 'gi');
                    out = out.replace(delRe, ' ');
                }
            }
        }

        out = out.replace(/;\s+(She|He|They|Her|His|Their|It|We)\b/g, (_, p) => '; ' + p.toLowerCase());
        out = out.replace(/[ \t]{2,}/g, ' ').replace(/[ \t]+([.,;:!?])/g, '$1');
        // Clean each paragraph individually so cleanEnglishOcr never collapses intentional \n\n breaks
        if (/\n\s*\n/.test(out)) {
            out = out.split(/\n[ \t]*\n+/).map(p => cleanEnglishOcr(p)).filter(Boolean).join('\n\n');
        } else {
            out = cleanEnglishOcr(out);
        }
        return out.trim();
    }

    return {
        cleanEnglishOcr,
        fixEnglishLigatures,
        reconstructSpacedHeadings,
        repairEnglishContractions,
        rescueCorruptedEnglishOcr,
        isCleanEnglishHeading,
        scoreEnglishText,
        refineWithServerAi,
        sanitizeLocalLlmOutput,
        diagnoseEnglishTranslation,
        cleanKaToEnTranslation,
        scoreEnglishFluency,
        getEnKnowledgeBase,
        getEnPromptRules,
        EN_LITERARY_KNOWLEDGE_BLOCKS,
        KA_TO_EN_IDIOMS,
        KA_CANONICAL_PROPER_NOUNS,
        KA_PARONYM_LOCKS,
        COMMON_ENGLISH_WORDS,
        SPACED_HEADINGS,
        ENGLISH_OCR_CONFUSIONS
    };
});
