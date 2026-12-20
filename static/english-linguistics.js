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
        t = t.replace(/(^|\n)([BCDEFGHJKLMNOPQRSTUVWXYZ])\s+([A-Z]{4,})\b/g, '$1$2$3');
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

    // ── Bidirectional KA -> EN Quality Diagnostics & Deterministic Cleanup ──
    const KA_TO_EN_PREAMBLE_RE = /^\s*(?:here\s+is\s+the\s+(?:english\s+)?translation|english\s+translation|translation|revised\s+translation|corrected\s+translation|result|answer|output)\s*:\s*/i;
    const KA_SCRIPT_IN_EN_RE = /[\u10A0-\u10FF\u1C90-\u1CBF]+/g;
    const FOREIGN_SCRIPT_IN_EN_RE = /[\u0400-\u04FF\u0530-\u05FF\u0600-\u06FF\u0900-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\uFB50-\uFDFF\uFE70-\uFEFF]/;

    const KA_PARTICLE_LEAKS = [
        ['თურმე', /(?<![\u10A0-\u10FF])თურმე(?![ა-ჰ])|\bturme\b/i, 'apparently', "Untranslated Georgian evidential particle 'თურმე' leaked into English output.", "Render 'თურმე' idiomatically as 'apparently', 'evidently', or 'it turned out'."],
        ['ხომ', /(?<![\u10A0-\u10FF])ხომ(?![ა-ჰ])|\bkhom\b/i, '', "Untranslated Georgian rhetorical particle 'ხომ' leaked into English output.", "Express 'ხომ' naturally via English tag questions ('didn't you?', 'isn't it?') or 'surely/after all'."],
        ['ნეტავ', /(?<![\u10A0-\u10FF])ნეტავ(?![ა-ჰ])|\bnetav\b/i, 'I wonder', "Untranslated Georgian optative particle 'ნეტავ' leaked into English output.", "Render 'ნეტავ' naturally as 'I wonder' or 'if only'."],
        ['მგონი', /(?<![\u10A0-\u10FF])მგონი(?![ა-ჰ])|\bmgoni\b/i, 'I think', "Untranslated Georgian epistemic particle 'მგონი' leaked into English output.", "Render 'მგონი' as 'I think' or 'perhaps'."],
        ['ჰოდა', /(?<![\u10A0-\u10FF])ჰოდა(?![ა-ჰ])|\bhoda\b/i, 'so', "Untranslated Georgian discourse particle 'ჰოდა' leaked into English output.", "Render 'ჰოდა' naturally as 'so' or 'well then'."],
    ];

    const KA_CANONICAL_TRANSLITERATIONS = [
        ['თბილის', /\b(?:Tbilissi|Tbilisy|Tbilis|Thbilisi|Tblisi|Tibilisi|Tiflis\s+city)\b/gi, 'Tbilisi'],
        ['მცხეთ', /\b(?:Mtskheti|Mcheta|Mtsketa|Mcxeta|Mckheta|Mtsheta|Mskheta|Mtxeta|Mtskhet)\b/gi, 'Mtskheta'],
        ['სვანეთ', /\b(?:Svanetia|Svanety|Svanet|Suaneti|Svanethi)\b/gi, 'Svaneti'],
        ['სვეტიცხოველ', /\b(?:Svetickhoveli|Sveticxoveli|Svetitskoveli|Svetitskhovel|Svetischoveli|Svetishoveli|Svetitskhoueli)\b/gi, 'Svetitskhoveli'],
        ['ვაჟა', /\b(?:Vaja[\s-]Pshavela|Vazha\s+Pshavela|Vazha[\s-]Fshavela|Vaja[\s-]Fshavela|Vazha[\s-]Pshavel)\b/gi, 'Vazha-Pshavela'],
        ['რუსთაველ', /\b(?:Roustaveli|Rustaweli|Rustavel)\b/gi, 'Rustaveli'],
        ['ქუთაის', /\b(?:Kutaissi|Kutaisy|Qutaisi|Kutais)\b/gi, 'Kutaisi'],
        ['ბათუმ', /\b(?:Batumy|Batoumi)\b/gi, 'Batumi'],
        ['კახეთ', /\b(?:Kaheti|Kakhetia|Kakhety|Kaxeti)\b/gi, 'Kakheti'],
        ['ყაზბეგ', /\b(?:Qazbegi|Kazbeg|Yazbegi)\b/gi, 'Kazbegi'],
        ['თუშეთ', /\b(?:Tushetia|Tushety)\b/gi, 'Tusheti'],
        ['ხევსურეთ', /\b(?:Hevsureti|Xevsureti|Khevsuretia)\b/gi, 'Khevsureti'],
        ['ფიროსმან', /\b(?:Firosmani|Piroshmani|Pirosman)\b/gi, 'Pirosmani'],
        ['ჭავჭავაძ', /\b(?:Tchavtchavadze|Chavchavadz)\b/gi, 'Chavchavadze'],
        ['საქართველო', /\b(?:Gruzia|Gruziya|Gruzija)\b/gi, 'Georgia'],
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
    ];

    const KA_TO_EN_IDIOM_CALQUES = [
        [/სული\s+მოითქვ/, /(?!)^/, /\bspoke\s+(his|her|their|my)\s+soul\b/gi, 'caught $1 breath', "Literal calque 'spoke ... soul' for Georgian idiom 'სული მოითქვა'.", "Translate 'სული მოითქვა' as 'caught her/his breath'."],
        [/ენით\s+დაკოდილ/, /(?!)^/, /\bwhose\s+tongue\s+was\s+gagged\b/gi, 'wounded by harsh words', "Mistranslation 'whose tongue was gagged' for Georgian idiom 'ენით დაკოდილი'.", "Translate 'ენით დაკოდილი' as 'wounded/stung by harsh words'."],
        [/ბებია/, /(?:დეიდა|მამიდა|ბიცოლ)/, /\bAuntie\b/g, 'Grandmother', "Kinship mistranslation 'Auntie' for Georgian 'ბებია' (grandmother).", "Translate 'ბებია' as 'Grandmother' or 'Grandma'."],
    ];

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
                if (isKaScript || !src || src.includes(kaPart)) {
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

    function cleanKaToEnTranslation(source, candidate) {
        if (!candidate || typeof candidate !== 'string') return '';
        const src = String(source || '');
        let out = candidate.trim();

        out = out.replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
        out = out.replace(/<\/?think>/gi, '').trim();
        out = out.replace(/^```[a-zA-Z0-9_-]*\s*/, '');
        out = out.replace(/\s*```$/, '').trim();
        out = out.replace(KA_TO_EN_PREAMBLE_RE, '').trim();

        for (const [kaStem, badRe, canonical] of KA_CANONICAL_TRANSLITERATIONS) {
            if (!src || src.includes(kaStem)) {
                out = out.replace(badRe, canonical);
            }
        }

        for (const [calRe, repl] of SOVIET_EN_CALQUES) {
            out = _preserveCaseReplaceEn(calRe, repl, out);
        }

        if (src) {
            for (const [kaRe, kaGuard, enBad, enRepl] of KA_TO_EN_IDIOM_CALQUES) {
                if (kaRe.test(src) && !kaGuard.test(src)) {
                    out = _preserveCaseReplaceEn(enBad, enRepl, out);
                }
            }
        }

        for (const [kaPart, pat, repl] of KA_PARTICLE_LEAKS) {
            if (!src || src.includes(kaPart) || /[\u10A0-\u10FF]/.test(out)) {
                if (repl) {
                    out = _preserveCaseReplaceEn(pat, repl, out);
                } else {
                    const delRe = new RegExp(`(?:,\\s*)?(?:${pat.source})(?:\\s*,)?`, 'gi');
                    out = out.replace(delRe, ' ');
                }
            }
        }

        out = out.replace(/[ \t]{2,}/g, ' ').replace(/\s+([.,;:!?])/g, '$1');
        out = cleanEnglishOcr(out);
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
        diagnoseEnglishTranslation,
        cleanKaToEnTranslation,
        COMMON_ENGLISH_WORDS,
        SPACED_HEADINGS,
        ENGLISH_OCR_CONFUSIONS
    };
});
