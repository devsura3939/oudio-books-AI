/* Shared, dependency-free integrity primitives for the browser studio. */
(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.EngbotCore = api;
})(typeof window !== 'undefined' ? window : null, function () {
    'use strict';

    function normalizeLanguage(value) {
        const code = String(value || 'auto').toLowerCase().split(/[-_]/)[0];
        if (['ka', 'kat', 'geo', 'georgian'].includes(code)) return 'ka';
        if (['en', 'eng', 'english'].includes(code)) return 'en';
        return 'auto';
    }
    function scriptCounts(text) {
        const chars = Array.from(String(text || ''));
        return {
            total: chars.filter(c => /\p{L}/u.test(c)).length,
            ka: chars.filter(c => /\p{Script=Georgian}/u.test(c) && /\p{L}/u.test(c)).length,
            en: chars.filter(c => /\p{Script=Latin}/u.test(c) && /\p{L}/u.test(c)).length,
        };
    }
    function detectLanguage(text) {
        const counts = scriptCounts(text);
        if (!counts.total) return 'auto';
        return counts.ka > counts.en ? 'ka' : counts.en ? 'en' : 'auto';
    }
    // Detect English function words disguised as Georgian. Names and legitimate
    // Georgian words alone are insufficient evidence: require source overlap,
    // three different function words, and substantial output contamination.
    function transliterationLeak(source, output) {
        const pairs = {the:['თე','თუ'], of:['ოფ','ოვ'], to:['ტო'], in:['ინ'], and:['ანდ'],
            was:['ვას','ვაზ','ვოს'], were:['ვერე'], with:['ვით'], her:['ჰერ'], by:['ბი','ბაი'],
            on:['ონ'], from:['ფრომ'], this:['თის'], that:['თათ'], is:['ის'], it:['იტ']};
        const sourceWords = String(source).toLowerCase().match(/[a-z]+/g) || [];
        const outWords = String(output).toLowerCase().match(/[\p{Script=Georgian}]+/gu) || [];
        let hits = 0, kinds = 0;
        for (const [english, variants] of Object.entries(pairs)) {
            const sourceCount = sourceWords.filter(word => word === english).length;
            const count = Math.min(sourceCount, outWords.filter(word => variants.includes(word)).length);
            if (count) { hits += count; kinds++; }
        }
        return kinds >= 3 && hits >= 4 && hits / Math.max(1, outWords.length) >= 0.16;
    }
    function longestWordRun(text) {
        const words = String(text).toLowerCase().match(/\p{L}+/gu) || [];
        let longest = 0, run = 0, previous = '';
        for (const word of words) { run = word === previous ? run + 1 : 1; previous = word; longest = Math.max(longest, run); }
        return longest;
    }
    function explicitYears(text, language) {
        const yearPattern = language === 'ka'
            ? /(?<![0-9])([12][0-9]{3})\s*წ(?:ელს|ლის|ლიდან|ლამდე|ლებში)(?![ა-ჰ])/gu
            : /\b(?:in|since|during|before|after|by)\s+([12][0-9]{3})\b/gi;
        return [...text.matchAll(yearPattern)].map(match => match[1]).sort();
    }

    function translationFidelityIssue(source, candidate, target) {
        if (!['ka', 'en'].includes(target)) return null;
        const src = String(source || '').trim(), out = String(candidate || '').trim();
        const years = explicitYears(src, target === 'ka' ? 'en' : 'ka');
        const actual = explicitYears(out, target);
        if (years.length && actual.length && years.join(',') !== actual.join(',')) return 'year_mismatch';
        if (src.split(/\s+/).length > 12 || /\b(?:only|just|yet|necessarily)\b|მხოლოდ|ჯერ/i.test(src)) return null;
        const literal = target === 'ka'
            ? /^(?:I|you|he|she|we|they|it)\s+(?:do|does|did|will|can|could)\s+not\s+[^,.!?:;]+[.!?]?$/i
            : /^(?:მე|შენ|მან|ის|ჩვენ|თქვენ|მათ|ისინი)\s+(?:[ა-ჰ]+\s+){0,3}(?:არ|ვერ)\s+[ა-ჰ]+[.!?]?$/;
        const negation = target === 'ka'
            ? /(?<![ა-ჰ])(?:არ|ვერ|ნუ|ვეღარ|აღარ|არასოდეს|არასდროს|არაფერი|არავინ|ვერაფერი|ვერავინ|უარი|უარყ[ა-ჰ]+|გარეშე)(?![ა-ჰ])/
            : /\b(?:not|never|no|nothing|nobody|none|neither|without|cannot|unable|refus\w+|fail\w+|avoid\w+)\b|n['’]t\b/i;
        return literal.test(src) && !negation.test(out) ? 'check_negation' : null;
    }

    const foreignScript = /[\u0400-\u04FF\u0530-\u05FF\u0600-\u06FF\u0900-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\uFB50-\uFDFF\uFE70-\uFEFF]/u;

    // A byte order mark or a punctuation variant isn't a word. Keep every letter,
    // including letters that must still fail the script check.
    function normalizeGeorgianPunctuation(value) {
        return value.replace(/\uFEFF/g, '').replace(/[،、]/gu, ',').replace(/؟/gu, '?')
            .replace(/؛/gu, ';').replace(/。/gu, '.');
    }

    function foreignScriptSummary(text) {
        const chars = Array.from(text).filter(ch => foreignScript.test(ch));
        if (!chars.length) return null;
        const families = new Set(chars.map(ch => {
            if (/\p{Script=Cyrillic}/u.test(ch)) return 'Cyrillic';
            if (/\p{Script=Han}/u.test(ch)) return 'Han';
            if (/\p{Script=Arabic}/u.test(ch)) return 'Arabic';
            if (/\p{Script=Hebrew}/u.test(ch)) return 'Hebrew';
            if (/\p{Script=Armenian}/u.test(ch)) return 'Armenian';
            if (/[\u0900-\u0DFF]/u.test(ch)) return 'Indic';
            if (/[\u3040-\u30FF]/u.test(ch)) return 'Kana';
            if (/[\uAC00-\uD7AF]/u.test(ch)) return 'Hangul';
            if (/[\u0E00-\u0E7F]/u.test(ch)) return 'Thai';
            return 'Other';
        }));
        return {script: families.size === 1 ? families.values().next().value : 'Multiple', count: chars.length};
    }

    // Construct edits against the original offsets. Never remove an unknown word,
    // overwrite surrounding Georgian, or pass a partial repair to the caller.
    async function repairGeorgianScript(source, draft, fill, signal) {
        if (!source || !draft || typeof fill !== 'function' || foreignScript.test(source)) return null;
        const clean = normalizeGeorgianPunctuation(draft);
        const valid = text => assessTranslation(source, text, 'ka').ok &&
            (source.match(/\d+(?:[.,]\d+)*/g) || []).sort().join('|') === (text.match(/\d+(?:[.,]\d+)*/g) || []).sort().join('|') &&
            source.trim().split(/\n\s*\n/).length === text.trim().split(/\n\s*\n/).length;
        if (!foreignScript.test(clean)) return valid(clean) ? clean : null;
        if (!/[ა-ჰ]/u.test(clean) || source.length > 1600 || clean.length > 2400) return null;
        const spans = [];
        for (const word of clean.matchAll(/[\p{L}\p{M}]+/gu)) {
            if (!foreignScript.test(word[0])) continue;
            const prev = spans.at(-1);
            const end = word.index + word[0].length;
            if (prev && /^[ \t]+$/.test(clean.slice(prev.end, word.index))) {
                prev.end = end;
                prev.words++;
            } else {
                spans.push({start: word.index, end, words: 1});
            }
        }
        if (!spans.length || spans.length > 2 || spans.some(s => s.words > 3 || s.end - s.start > 48)) return null;
        let result = '', offset = 0;
        for (const {start, end, words} of spans) {
            signal?.throwIfAborted();
            const before = clean.slice(0, start), after = clean.slice(end);
            if (/\d$/u.test(before) || /^\d/u.test(after) || /(?:https?:\/\/|@)\S*$/iu.test(before) || /^\S*@/.test(after)) return null;
            const prompt = JSON.stringify({source, draft: before + '[[GAP]]' + after, replaced: clean.slice(start, end)});
            const answer = await fill(prompt);
            signal?.throwIfAborted();
            const replacement = typeof answer === 'string' ? answer.trim() : '';
            if (!/^[ა-ჰ]{1,36}(?:[ -][ა-ჰ]{1,36}){0,3}$/u.test(replacement) ||
                replacement.split(/\s+/).length > words + 1 || replacement.length > Math.max(20, (end-start)*4)) return null;
            result += clean.slice(offset, start) + replacement;
            offset = end;
        }
        result += clean.slice(offset);
        return valid(result) ? result : null;
    }

    function assessTranslation(source, output, language) {
        if (typeof output !== 'string' || !output.trim()) return { ok: false, reason: 'empty_output' };
        const src = String(source || '').trim(), out = output.trim();
        const target = normalizeLanguage(language);
        const fidelityIssue = translationFidelityIssue(src, out, target);
        if (fidelityIssue) return { ok: false, reason: fidelityIssue };
        // Standalone Roman numeral headings (I, II, III, IV...) preserved verbatim are always valid
        if (src === out && /^[IVXLCDM]{1,6}\.?$/.test(src)) return { ok: true };
        if (/```|<\/?(?:think|tool_call)\b|^\s*\{\s*"(?:translation|translated|text|output|chunk)"\s*:/i.test(out)) {
            return { ok: false, reason: 'model_markup_leak' };
        }
        if (target === 'ka' && detectLanguage(src) === 'en' && transliterationLeak(src, out)) return { ok: false, reason: 'transliterated_english' };
        if (longestWordRun(out) >= 4 && longestWordRun(out) > longestWordRun(src)) return { ok: false, reason: 'repeated_word_loop' };
        const counts = scriptCounts(out);
        if (!counts.total && scriptCounts(src).total) return { ok:false, reason:'missing_text' };
        if (target === 'ka' && foreignScript.test(out)) {
            return { ok: false, reason: 'foreign_script_leak' };
        }
        if (target === 'ka' && detectLanguage(src) === 'en' && /[\u10F1-\u10FA\u10FC-\u10FF]/u.test(out)) {
            return { ok: false, reason: 'archaic_georgian_gibberish' };
        }
        if (target === 'ka' && /(?:[\u10A0-\u10FF][A-Za-z]|(?<![A-Za-z])[a-z]{1,3}[\u10A0-\u10FF])/u.test(out)) {
            return { ok: false, reason: 'mixed_script_word_glitch' };
        }
        const isImprint = /(?:printed|bound|published|copyright|edition|london|street|road|lane|house|press|books|company|ltd|inc)\b/i.test(src);
        if (target === 'ka') {
            if (/(?:^|\n)\s*შევფუთვა\s*:|(?<![\u10A0-\u10FF])(?:მცოდნეო\s*,|აი,?\s*როგორ\s+ჟღერს\s+ეს\s*:|აი,?\s*(?:თქვენი\s+)?თარგმანი\s*:|თარგმანი\s+ქართულად\s*:|იმისათვის,?\s*რომ\s+ეს\s+ტექსტი(?:\s+ქართულად)?\s+(?:გადაითარგმნოს|ითარგმნოს|ვთარგმნოთ))/u.test(out)) {
                return { ok: false, reason: 'chatbot_meta_preamble' };
            }
            if (/^\s*(?:მზადაა|შედეგი|გასწორებული(?:\s+(?:ტექსტი|ვერსია))?|პასუხი)\s*:/u.test(out) && !/^\s*(?:ready|result|results|corrected|revised|answer|output)\s*:/i.test(src)) {
                return { ok: false, reason: 'model_preamble_leak' };
            }
            const srcNumbered = (src.match(/(?:^|\n)\s*\d{1,2}\.\s+\S/g) || []).length;
            const outNumbered = (out.match(/(?:^|\n)\s*\d{1,2}\.\s+\S/g) || []).length;
            if (outNumbered >= 3 && srcNumbered === 0) {
                return { ok: false, reason: 'unprompted_numbered_meta_list' };
            }
            if (!isImprint && /(?<![A-Za-z])[a-z]{3,}-?(?:ისგან|ისთვის|ის|ში|ზე|თან|დან|მდე|მა|ს|ით|ად)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'inflected_latin_leak' };
            }
        }
        if (target === 'ka' && !isImprint && counts.ka > 0 && counts.en >= 8) {
            // Reject hybrid English+Georgian sentences (e.g. "He studied მეტაფიზიკა and ეპისტემოლოგია.")
            const hasLowerEnPhrase = /\b(?:[A-Za-z][a-z]{1,}\s+[a-z]{2,}|[a-z]{2,}\s+[a-z]{2,})\b/.test(out);
            const hasEnFunctionWords = (out.match(/\b(?:the|and|that|this|with|from|have|was|were|are|they|their|because|through|without|however|would|could|should)\b/g) || []).length >= 2;
            if (hasLowerEnPhrase || hasEnFunctionWords) {
                return { ok: false, reason: 'untranslated_english_leak' };
            }
        }
        if (target !== 'auto' && counts.total) {
            let targetRatio = counts[target] / counts.total;
            if (targetRatio < 0.6 && counts[target] > 0) {
                const srcRawTokens = src.match(/\p{L}+/gu) || [];
                const srcProperLower = new Set(srcRawTokens.filter(w => /\p{Lu}/u.test(w)).map(w => w.toLowerCase()));
                const srcWords = isImprint ? new Set(srcRawTokens.map(w => w.toLowerCase())) : srcProperLower;
                const outTokens = out.match(/\p{L}+/gu) || [];
                let preservedChars = 0;
                for (const rawWord of outTokens) {
                    const word = rawWord.toLowerCase();
                    const stem = word.replace(/(?:-(?:ის|ით|ად|დან|თან|ზე|ში|ისთვის|მდე|მა|ს)|(?:ის|ით|ად|დან|თან|ზე|ში|ისთვის|მდე|მა|ს))$/u, '');
                    const isCapitalizedOrImprint = isImprint || /\p{Lu}/u.test(rawWord);
                    if (isCapitalizedOrImprint && (srcWords.has(word) || (stem && srcWords.has(stem)))) {
                        const latinChars = Array.from(rawWord).filter(c => /\p{Script=Latin}/u.test(c)).length;
                        preservedChars += latinChars || rawWord.length;
                    }
                }
                const nonPreserved = Math.max(counts[target], counts.total - preservedChars);
                if (nonPreserved > 0) {
                    targetRatio = counts[target] / nonPreserved;
                }
            }
            if (targetRatio < 0.6 && !(isImprint && counts[target] >= 10)) {
                return { ok: false, reason: 'wrong_script_ratio' };
            }
        }
        if (src.length >= 30 && (out.length / src.length < 0.35 || out.length / src.length > 2.8)) {
            return { ok: false, reason: 'extreme_length_ratio' };
        }
        if (target === 'ka') {
            if (/(?<![\u10A0-\u10FF])მან\s+(?:[ა-ჰ]+\s+)?(?:გაფრინდა|წავიდა|მოვიდა|დაჯდა|დადგა|გაიქცა|ჩამოვიდა|ჩავარდა|გაღვიძა|გაიღვიძა|მოკვდა|დაიღუპა|გაჩნდა)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'ergative_intransitive_discord' };
            }
            if (/(?<![\u10A0-\u10FF])[ა-ჰ]+ები\s+(?:[ა-ჰ]+\s+)?(?:იპოვეს|თქვეს|გააკეთეს|დაწერეს|წაიკითხეს|ნახეს|გახსნეს|დახურეს)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'nominative_aorist_transitive_discord' };
            }
            if (/(?<![\u10A0-\u10FF])(?:გამოიყურებოდა\s+გარეგნულად|თავის\s+გარეგნულ\s+ბიძგში|ქვებივით\s+აფრინდა\s+მათ|გიმ(?:რ|კრ)ეკის|საკმარისად\s+იყო\s+ნაპოვნი|თავსატეხების\s+ყუთებ|უაზრობის\s+კოშმარი\s+უსასრულოდ|უგემოვნო\s+ზღვაში|უცოდინარი\s+ჭეშმარიტებების|უბიძგებდა\s+მუდამ\s+გარეგნულად|თავსატეხების\s+ყუთები\s+მათში|ადამიანებს\s+არ\s+ჰქონდათ\s+მარტივი\s+წვდომა|გარედან\s+იძვრებოდნენ|გარეგნობის\s+ზღვ(?:ა|აში)|თვალების\s+გასახარებლად|თხელ(?:ი)?\s+ჰაერიდან|ცარიელ(?:ი)?\s+სიცარიელ|გარე\s+სივრც|საათების\s+განმავლობაში|გააკეთა\s+აზრი|ყურადღება\s+გადაიხადა|ადგილი\s+აიღო)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'raw_machine_calque' };
            }
            if (/(?<![\u10A0-\u10FF])(?:(?:(?:მისი|თავისი)\s+)?სუნთქვა\s+დაიჭირა|დაიჭირა\s+(?:(?:მისი|თავისი)\s+)?სუნთქვა|დაკარგა\s+სუნთქვა|სუნთქვა\s+დაკარგა|მხრები\s+შეანჯღრია|ყელი\s+გაიწმინდა|სიცილში\s+აფეთქდა|ცრემლებში\s+აფეთქდა|თავი\s+შეანჯღრია)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'somatic_idiom_calque' };
            }
            if (/(?<![\u10A0-\u10FF])(?:მას\s+)?(?:აქვს|არ\s+აქვს)\s+(?:ძაღლი|კატა|ცხენი|შვილი|მეგობარი|ძმა|და|ვაჟი|ქალიშვილი)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'animacy_possession_discord' };
            }
            if (/(?<![\u10A0-\u10FF])(?:დაკარგა\s+თავისი\s+გონება|გააკეთა\s+თავისი\s+გონება|შეცვალა\s+თავისი\s+გონება|შეინახ(?:ა|ეთ|ე)\s+გონებაში|დაიჭირა\s+(?:მისი\s+)?თვალი|დაადო\s+თვალი\s+მას|საკუთარი\s+თვალებით|შიშველი\s+ხელებით|ფეხებზე\s+იარა|გვერდი\s+გვერდით|უკან\s+და\s+წინ|სახე\s+სახესთან|არსად\s+შუაში|როგორც\s+ფაქტის\s+საკითხი|პირველ\s+შეხედვაზე|ყველა\s+მოულოდნელად|თავიდან\s+ფეხის\s+თითამდე)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'unnatural_idiom_calque' };
            }
            if (/(?<![\u10A0-\u10FF])(?:ჩურჩულით\s+თქვა|ყვირილით\s+თქვა|მისცა\s+პასუხი|გააკეთა\s+კომენტარი|გამოუშვა\s+ოხვრა|მისი\s+გული\s+ჩაიძირა|ჟრუანტელმა\s+გაიარა\s+მის\s+ხერხემალში|აიღო\s+ღრმა\s+სუნთქვა|მიდის\s+უთქმელად|ყველა\s+ალბათობაში|რომ\s+თქვა\s+სიმართლე|ეჭვის\s+(?:ყოველგვარი\s+)?ჩრდილის\s+გარეშე|არ\s+არის\s+ეჭვი,\s*რომ|მთელი\s+დღე\s+გრძელი|დროის\s+კურსში|დროიდან\s+დროში|საპირისპიროზე|ერთ\s+ხელზე|თანაბრად\s+ასე|ყველა\s+უფრო|მეტი\s+თუ\s+ნაკლები|შორს\s+მისგან)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'discourse_and_speech_calque' };
            }
            if (/(?<![\u10A0-\u10FF])(?:კარი\s+დაეჯახა|იატაკი\s+ყვიროდა|კბილები\s+ლაპარაკობდნენ|ნაბიჯები\s+ექოდ\s+ისმოდა|დააკაკუნა\s+კარებზე|დაკარგა\s+ტემპერამენტი|შეინარჩუნა\s+სიგრილე|დაჯდა\s+მის\s+ნერვებზე|გული\s+დადო\s+ამაზე|გული\s+გატეხა|იჯდა\s+გადაჯვარედინებული\s+ფეხებით|იდგა\s+ფეხის\s+თითებზე|დაეცა\s+მის\s+მუხლებზე|გადააჯვარედინა\s+თავისი\s+ხელები|დახარა\s+თავისი\s+თავი|დიდით\s+და\s+ვრცელით|ერთხელ\s+ლურჯ\s+მთვარეზე|გასწვრივ\s+და\s+გასწვრივ|უსაფრთხოდ\s+და\s+ხმით|ნელა,\s*მაგრამ\s+დარწმუნებით|მობრუნდა\s+უკან|მოშორებით\s+შებრუნდა|მოშორებით\s+შეხედა|მხედველობა\s+დაიჭირა)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'auditory_posture_motion_calque' };
            }
            if (/(?<![\u10A0-\u10FF])(?:წვიმამ\s+დაიწყო\s+მძიმედ|წვიმა\s+წამოვიდა\s+მძიმედ|ჭექა-ქუხილმა\s+გააგორა|ნისლი\s+დაჯდა\s+ხეობაზე|ქარი\s+ყვიროდა\s+ხეებში|მზე\s+სცემდა\s+დაუნდობლად|ცეცხლმა\s+თავი\s+დაწვა|მდინარე\s+გაიქცა\s+მშრალი|ტიკტიკით\s+გაუშვა\s+წუთები|შუშა\s+დაიმსხვრა\s+ნაჭრებში|გაფერმკრთალდა\s+სიჩუმეში|იყო\s+სიტყვების\s+დანაკარგში|გონება\s+ერთხელ\s+და\s+ყველასთვის|ჰქონდა\s+ცუდი\s+გრძნობა\s+ამაზე|ეს\s+გულთან\s+აიღო|თავის\s+გვერდით\s+იყო\s+სიბრაზით|ეს\s+გათენდა\s+მასზე|მოვიდა\s+თავის\s+გრძნობებში|დაინახა\s+მოტყუების\s+გავლით|მიიღო\s+გარანტირებულად|დაკარგა\s+დროის\s+კვალი|ღრმად\s+ფიქრში|ლურჯიდან\s+გარეთ|ყველა\s+შანსების\s+წინააღმდეგ|ეჭვის\s+ჩრდილის\s+მიღმა|ზემოდან\s+ქვემომდე)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'weather_resultative_cognitive_calque' };
            }
            if (/(?<![\u10A0-\u10FF])(?:მძაფრი\s+სუნი\s+ეკიდა|სუნი\s+ეკიდა\s+ჰაერში|სიცივემ\s+გაიარა\s+მის\s+ხერხემალში|ზარი\s+მის\s+ყურებში|ყურებში\s+რეკვა\s+დაიწყო|დატოვა\s+მწარე\s+გემო|სიცივემ\s+გაჭრა\s+ძვალამდე|ყველა\s+ანგარიშით|არ\s+აქვს\s+მნიშვნელობა\s+რა\s+მოხდება|სხვა\s+სიტყვებში|სიმართლე\s+სათქმელად|უკან\s+ყურების\s+გარეშე\s+გაიქცა|გაიქცა\s+უკან\s+ყურების\s+გარეშე|გააკეთა\s+თავისი\s+გზა|თავისი\s+გზა\s+გააკეთა|მიჰყვა\s+ცხელ\s+ქუსლებზე|გაიარა\s+გვერდით\s+გარშემო|მიჰყვა\s+თავისი\s+თვალებით|გაჭრა\s+მისი\s+სიტყვა|შეაწყვეტინა\s+იგი|დაარტყა\s+საუბარი|ილაპარაკა\s+უკან|გამოხატა\s+აზრი|ილაპარაკა\s+თავისი\s+გონება|დრო\s+გადიოდა\s+გარეთ|დღის\s+გავლით|გაიყინა\s+ადგილზე\s+ერთ\s+წამში|დაიჭირა\s+მომენტი|ძლივს\s+დაიჭირა\s+თავისი\s+სუნთქვა)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'sensory_transit_dialogue_temporal_calque' };
            }
            if (/(?<![\u10A0-\u10FF])(?:მზე\s+ჩადიოდა\s+ჰორიზონტზე|ჩრდილი\s+დაეცა\s+მიწაზე|მთვარე\s+ანათებდა\s+კაშკაშად|ბინდი\s+დაეცა\s+ქალაქს|სხივებმა\s+გაჭრა\s+ღრუბლები|დილის\s+სინათლე\s+გატყდა|ფანჯარა\s+გატყდა\s+თვითონ|სახლი\s+დაიწვა\s+თვითონ|წყალმა\s+დაიხრჩო\s+იგი|მოვიდა\s+შიგნით|წავიდა\s+გარეთ|ჩამოვიდა\s+დაბლა|ავიდა\s+ზემოთ|გადავიდა\s+მეორე\s+მხარეს|გამოვიდა\s+გარეთ|სრულიად\s+აშკარად|ძალიან\s+მარტივად|უკიდურესად\s+რთული|საერთოდ\s+არ\s+ეშინოდა|თითქმის\s+შეუძლებელი|აბსოლუტურად\s+დარწმუნებული|და\s+მერე\s+მან\s+თქვა|როდესაც\s+ყველაფერი\s+დასრულდა|არც\s+კი\s+შეუხედავს|ამასობაში\s+კი|ერთი\s+სიტყვით\s+რომ\s+ვთქვათ)(?![\u10A0-\u10FF])/u.test(out)) {
                return { ok: false, reason: 'environmental_ergative_deictic_calque' };
            }
        }
        if (src.toLowerCase() === out.toLowerCase() && scriptCounts(src).total >= 8 && detectLanguage(src) !== target) {
            return { ok: false, reason: 'identical_to_source' };
        }
        return { ok: true };
    }
    // Exact partitions: joining the result reproduces the original, including whitespace.
    function splitText(text, limit = 6000) {
        if (!Number.isInteger(limit) || limit < 2) throw new Error('Invalid chunk limit');
        let rest = String(text || '');
        const chunks = [];
        while (rest.length > limit) {
            const prefix = rest.slice(0, limit);
            const paragraph = prefix.lastIndexOf('\n\n');
            let end = Math.max(paragraph < 0 ? 0 : paragraph + 2, prefix.lastIndexOf(' ') + 1);
            if (end < limit / 2) end = limit;
            if (/[\uD800-\uDBFF]/.test(rest[end - 1])) end--;
            chunks.push(rest.slice(0, end));
            rest = rest.slice(end);
        }
        if (rest) chunks.push(rest);
        return chunks;
    }
    function naturalSentences(text) {
        const input = String(text || '');
        if (!input.trim()) return [];
        const protectedDots = new Set();
        const abbreviations = /\b(?:Mr|Mrs|Ms|Mme|Mlle|Dr|Prof|Gen|Col|Capt|Lt|Sgt|Maj|Gov|Sen|Rep|Sr|Jr|St|Rev|Hon|No|Vol|Ch|Sec|pp?|ed|approx|est|dept|univ|co|corp|inc|ltd|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|mon|tue|wed|thu|fri|sat|sun|vs|etc|fig|eq|al)\.|\b[A-Za-z]\.(?=[A-Za-z]\.)|\b(?:[A-Za-z]\.){2,}(?=\s+[A-Za-z]|\b)|\b(?:Ph|p|B|M)\.D\.|\b[A-Z]\.(?=\d)|(?<=(?:^|\s)[A-Z])\.(?=\s+[A-Za-z])|(?<=(?:^|\s)[\u10D0-\u10FA])\.(?=\s+[\u10D0-\u10FA])|(?<!\p{L})(?:ე\.ი\.|ე\.წ\.|ა\.შ\.|სხვ\.|მაგ\.|ქ\.|სოფ\.|დოქტ\.|პროფ\.|აკად\.|წ\.|წწ\.|სს\.|გვ\.|ტ\.|ნაწ\.|იხ\.|შდრ\.)/giu;
        for (const match of input.matchAll(abbreviations)) {
            for (let i = 0; i < match[0].length; i++) if (match[0][i] === '.') protectedDots.add(match.index + i);
        }
        const parts = []; let start = 0;
        for (let i = 0; i < input.length; i++) {
            if (!/[.!?…჻]/u.test(input[i]) || protectedDots.has(i)) continue;
            if (input[i] === '.' && /\d/.test(input[i - 1] || '') && /\d/.test(input[i + 1] || '')) continue;
            let end = i + 1;
            while (/[.!?…჻"'”’»“\])}]/u.test(input[end] || '\0')) end++;
            if (end < input.length && !/\s/u.test(input[end])) continue;
            while (/\s/u.test(input[end] || '\0')) end++;
            parts.push(input.slice(start, end)); start = end; i = end - 1;
        }
        if (start < input.length) parts.push(input.slice(start));
        return parts;
    }
    function cleanVerbatim(text) {
        return String(text || '').replace(/\r\n?/g, '\n').replace(/\u0000/g, '').trim();
    }
    // Layout-only cleanup: keep words, footnotes, identifiers and meaningful short blanks.
    // Long PDF drawing rules become paragraph boundaries, never spoken underscores.
    function readingText(text) {
        return cleanVerbatim(text)
            .replace(/(?<!\S)_{12,}(?!\S)/gu, '\n\n')
            .replace(/^[ \t]*[─━—-]{5,}[ \t]*$/gmu, '\n')
            .replace(/[ \t]+([.,;:!?])/g, '$1')
            .replace(/[ \t]+/g, ' ')
            .replace(/\n[ \t]+/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
    }
    function headingSource(title, chapterId) {
        const source = String(title || '').trim();
        // Retire titles invented by the old fixed-length importer, without regrouping chapter IDs.
        const fragment = source.match(/^(foreword|dedication)[.\s]+.{30,}\(part\s+(\d+)\)$/i);
        return fragment ? `Section ${chapterId || fragment[2]}` : source;
    }
    function localizedHeading(title, language) {
        const text = headingSource(title);
        const names = { opening:'შესავალი ნაწილი', foreword:'წინასიტყვაობა', preface:'წინასიტყვაობა', introduction:'შესავალი', prologue:'პროლოგი', epilogue:'ეპილოგი', afterword:'ბოლოსიტყვაობა', conclusion:'დასკვნა', dedication:'მიძღვნა', contents:'სარჩევი', 'table of contents':'სარჩევი', appendix:'დანართი', acknowledgments:'მადლობა', acknowledgements:'მადლობა' };
        if (language === 'en') {
            const match = Object.entries(names).find(([, ka]) => ka === text);
            return match ? match[0][0].toUpperCase() + match[0].slice(1) : null;
        }
        if (language !== 'ka') return null;
        const part = text.match(/^(.*?)\s*\(part\s+(\d+)\)$/i);
        if (part) { const base = localizedHeading(part[1], language); return base ? `${base} · ნაწილი ${part[2]}` : null; }
        if (names[text.toLowerCase()]) return names[text.toLowerCase()];
        const numbered = text.match(/^(chapter|part|book|section|volume|pages|page)\s+([\dIVXLCDM]+(?:[–-]\d+)?)\s*$/i);
        return numbered ? `${{chapter:'თავი',part:'ნაწილი',book:'წიგნი',section:'განყოფილება',volume:'ტომი',pages:'გვერდები',page:'გვერდი'}[numbered[1].toLowerCase()]} ${numbered[2]}` : null;
    }
    function chapterTitle(chapter, language) {
        const source = headingSource(chapter.title, chapter.id);
        return chapter['title_' + language] || localizedHeading(source, language) || source;
    }
    function repairIsAcceptable(source, candidate) {
        if (typeof candidate !== 'string' || !candidate.trim()) return false;
        if (/```|<\/?(?:think|tool_call)\b/i.test(candidate)) return false;
        const original = String(source || '').trim();
        if (!original) return !candidate.trim();
        const ratio = candidate.trim().length / original.length;
        if (ratio < 0.8 || ratio > 1.2) return false;
        const words = s => s.match(/[\p{L}\p{N}]+/gu) || [];
        const before = words(original), after = words(candidate);
        // Ordered subsequence agreement is stricter than unordered word-set overlap.
        let cursor = 0, matched = 0;
        for (const word of before) {
            const index = after.indexOf(word, cursor);
            if (index >= 0) { matched++; cursor = index + 1; }
        }
        const digits = s => (s.match(/\p{N}+/gu) || []).join('|');
        return (!before.length || matched / before.length >= 0.8) && digits(original) === digits(candidate);
    }
    // Capability registry: migration is confined to retired model IDs.
    function geminiModels(selected) {
        const preferred = String(selected || '').trim();
        const retired = /^gemini-(?:1\.5|2\.0)(?:-|$)/.test(preferred);
        return [...new Set([!preferred || retired ? 'gemini-2.5-flash' : preferred, 'gemini-2.5-flash', 'gemini-3.1-flash-lite', 'gemini-2.5-pro'])];
    }
    function sampleDistributedTexts(items, maxItems = 40, maxChars = 12000) {
        const list = (Array.isArray(items) ? items : [])
            .map(item => (typeof item === 'string' ? item : (item && typeof item.text === 'string' ? item.text : '')))
            .map(t => t.trim())
            .filter(Boolean);
        if (!list.length) return '';
        let chosen = list;
        if (list.length > maxItems) {
            chosen = [];
            const step = (list.length - 1) / (maxItems - 1);
            for (let i = 0; i < maxItems; i++) {
                chosen.push(list[Math.round(i * step)]);
            }
        }
        const perItemBudget = Math.max(200, Math.floor(maxChars / chosen.length));
        return chosen.map(t => t.slice(0, perItemBudget)).join(' ').slice(0, maxChars);
    }
    function detectBookLanguageFromPages(pages) {
        const sample = sampleDistributedTexts(pages, 40, 12000);
        return detectLanguage(sample);
    }
    function bookSourceLanguage(book) {
        const sample = sampleDistributedTexts(book?.chapters || [], 30, 12000);
        const detected = detectLanguage(sample);
        return detected === 'auto' ? normalizeLanguage(book?.originalLang || book?.lang || book?.language) : detected;
    }
    function reviewDecision(review) {
        if (!review || !Array.isArray(review.errors) || !['approved','needs_revision'].includes(review.verdict)) return {valid:false,blocking:[],minor:[]};
        const blocking=[],minor=[];
        for (const error of review.errors) {
            if (!error || !['minor','major','critical','blocking'].includes(error.severity)) return {valid:false,blocking:[],minor:[]};
            (error.severity==='minor'?minor:blocking).push(error);
        }
        // Minor stylistic suggestions do not invalidate an otherwise reviewed translation.
        return {valid:review.verdict==='approved'||review.errors.length>0,blocking,minor};
    }
    function providerOutputComplete(data) {
        const reason = data?.candidates?.[0]?.finishReason || data?.choices?.[0]?.finish_reason || data?.finish_reason;
        return !data?.truncated && (!reason || ['stop', 'end_turn', 'eos'].includes(String(reason).toLowerCase()));
    }
    function chapterStats(chapter = {}) {
        const declaredWords = Number(chapter.word_count);
        const words = Number.isFinite(declaredWords) && declaredWords > 0
            ? Math.round(declaredWords) : (String(chapter.text || '').match(/\S+/gu) || []).length;
        const declaredSeconds = Number(chapter.estimated_duration_sec);
        const seconds = Number.isFinite(declaredSeconds) && declaredSeconds > 0
            ? Math.round(declaredSeconds) : Math.round(words / 140 * 60);
        return { words, seconds };
    }
    function reflowNarrativeParagraphs(text) {
        if (!text || typeof text !== 'string') return '';
        const clean = cleanVerbatim(text);
        if (!clean) return '';

        const lines = clean.split(/\r?\n/);
        const paragraphs = [];
        let curPara = '';

        const headingPat = /^(?:chapter|part|book|section|volume|prologue|epilogue|preface|foreword|introduction|afterword|conclusion|appendix|თავი|ნაწილი|წიგნი|პროლოგი|ეპილოგი|შესავალი)(?![\p{L}\p{N}_])(?:\s+(?:\d+|[ivxlcdm]+|[ა-ჰ]+))?/iu;
        const standaloneRomanPat = /^[IVXLCDM]{1,6}\.?$/;
        const abbrevPat = /(?<![\p{L}\p{N}_])(?:Mr|Mrs|Ms|Dr|Prof|Gen|Col|Capt|Lt|Sr|Jr|St|Rev|Hon|No|Vol|Ch|pp?|e\.g|i\.e|vs|etc|ე\.ი|ე\.წ|ა\.შ|სხვ)\.$/iu;
        const danglingConjPat = /(?<![\p{L}\p{N}_])(?:the|a|an|and|or|of|to|in|on|at|by|for|with|as|is|was|were|that|this|his|her|its|their|და|თუ|რომ|როგორც|მაგრამ|ხოლო|ან)\s*$/iu;
        const isHeadingLine = (s) => headingPat.test(s) || (s.length <= 7 && standaloneRomanPat.test(s));
        const nextNonEmpty = (startIdx) => {
            for (let j = startIdx; j < lines.length; j++) {
                const nxt = lines[j].trim();
                if (nxt) return nxt;
            }
            return '';
        };

        for (let i = 0; i < lines.length; i++) {
            const line = lines[i].trim();
            if (!line) {
                if (curPara) {
                    const endsTerminal = /[.!?…჻]["'”’»“\])}]?\s*$/u.test(curPara) && !abbrevPat.test(curPara);
                    const isDangling = /[,;:—–-]\s*$/u.test(curPara) || danglingConjPat.test(curPara);
                    const nxt = nextNonEmpty(i + 1);
                    const nxtStartsLower = /^[a-z,;:—–-]/.test(nxt);
                    const nxtStartsUpperOrQuote = /^[A-Z„"“'—–\-]/.test(nxt);
                    const shortTitleBeforePara = curPara.length <= 80 && !isDangling && !nxtStartsLower && (nxtStartsUpperOrQuote || isHeadingLine(nxt));
                    if ((endsTerminal && !isDangling) || isHeadingLine(curPara) || shortTitleBeforePara) {
                        paragraphs.push(curPara);
                        curPara = '';
                    }
                }
                continue;
            }

            // Word-break hyphenation at line end (e.g. "mate-" + "rialization" -> "materialization")
            if (curPara && /[\p{L}\p{N}]-$/u.test(curPara) && /^[\p{L}\p{N}]/u.test(line)) {
                curPara = curPara.slice(0, -1) + line;
                continue;
            }

            const isHeading = isHeadingLine(line);
            const isDialogue = /^[—–\-\u2014\u2013„"“]/.test(line);

            if (!curPara) {
                curPara = line;
                continue;
            }

            if (isHeading || isDialogue || isHeadingLine(curPara)) {
                paragraphs.push(curPara);
                curPara = line;
                continue;
            }

            const curEndsTerminal = /[.!?…჻]["'”’»“\])}]?\s*$/u.test(curPara) && !abbrevPat.test(curPara);
            const curDangling = /[,;:—–-]\s*$/u.test(curPara) || danglingConjPat.test(curPara);
            const lineStartsLower = /^[\p{Ll}\p{Lo},;:—–-]/u.test(line);

            if (!curEndsTerminal || curDangling || lineStartsLower) {
                curPara = curPara + ' ' + line;
            } else {
                curPara = curPara + ' ' + line;
            }
        }

        if (curPara) {
            paragraphs.push(curPara);
        }

        return paragraphs.join('\n\n');
    }
    return { normalizeGeorgianPunctuation, foreignScriptSummary, repairGeorgianScript, transliterationLeak, normalizeLanguage, scriptCounts, detectLanguage, detectBookLanguageFromPages, assessTranslation, translationFidelityIssue, splitText, naturalSentences, cleanVerbatim, readingText, headingSource, localizedHeading, chapterTitle, repairIsAcceptable, geminiModels, providerOutputComplete, chapterStats, reviewDecision, bookSourceLanguage, reflowNarrativeParagraphs };
});
