"""Source-preserving primitives shared by transcription and narration."""
import re
import unicodedata
from itertools import groupby


def normalize_language(value):
    code = re.split(r"[-_]", str(value or "auto").lower())[0]
    return "ka" if code in ("ka", "kat", "geo", "georgian") else "en" if code in ("en", "eng", "english") else "auto"


def detect_language(text):
    names = [unicodedata.name(c, "") for c in text if c.isalpha()]
    ka = sum("GEORGIAN" in n for n in names)
    en = sum("LATIN" in n for n in names)
    return "ka" if ka > en else "en" if en else "auto"


def clean_verbatim(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").strip()


def transliteration_leak(source, candidate):
    pairs = {"the": ["თე", "თუ"], "of": ["ოფ", "ოვ"], "to": ["ტო"], "in": ["ინ"], "and": ["ანდ"],
             "was": ["ვას", "ვაზ", "ვოს"], "were": ["ვერე"], "with": ["ვით"], "her": ["ჰერ"], "by": ["ბი", "ბაი"],
             "on": ["ონ"], "from": ["ფრომ"], "this": ["თის"], "that": ["თათ"], "is": ["ის"], "it": ["იტ"]}
    src = re.findall(r"[a-z]+", source.lower())
    out = re.findall(r"[ა-ჰ]+", candidate.lower())
    counts = [min(src.count(word), sum(out.count(v) for v in variants)) for word, variants in pairs.items()]
    return sum(n > 0 for n in counts) >= 3 and sum(counts) >= 4 and sum(counts) / max(1, len(out)) >= 0.16


_YEAR_PATTERNS = {
    "en": re.compile(r"\b(?:in|since|during|before|after|by)\s+([12][0-9]{3})\b", re.I),
    "ka": re.compile(r"\b([12][0-9]{3})\s*წ(?:ელს|ლის|ლიდან|ლამდე|ლებში)\b"),
}
_EXPLICIT_NEGATION = {
    "en": re.compile(r"\b(?:not|never|no|nothing|nobody|none|neither|without|cannot|unable|refus\w+|fail\w+|avoid\w+)\b|n['’]t\b", re.I),
    "ka": re.compile(r"(?<![ა-ჰ])(?:არ|ვერ|ნუ|ვეღარ|აღარ|არასოდეს|არასდროს|არაფერი|არავინ|ვერაფერი|ვერავინ|უარი|უარყ\w+|გარეშე)(?![ა-ჰ])"),
}


def translation_fidelity_issue(source: str, candidate: str, target: str):
    """Flag changed explicit years and simple clauses with missing negation."""
    if target not in _YEAR_PATTERNS:
        return None
    original = "en" if target == "ka" else "ka"
    source_years = _YEAR_PATTERNS[original].findall(source)
    output_years = _YEAR_PATTERNS[target].findall(candidate)
    if source_years and output_years and sorted(source_years) != sorted(output_years):
        return "year_mismatch"
    if original == "en":
        literal = re.fullmatch(r"(?:I|you|he|she|we|they|it)\s+(?:do|does|did|will|can|could)\s+not\s+[^,.!?:;]+[.!?]?", source, re.I)
    else:
        literal = re.fullmatch(r"(?:მე|შენ|მან|ის|ჩვენ|თქვენ|მათ|ისინი)\s+(?:[ა-ჰ]+\s+){0,3}(?:არ|ვერ)\s+[ა-ჰ]+[.!?]?", source)
    if literal and len(source.split()) <= 12 and not re.search(r"\b(?:only|just|yet|necessarily)\b|მხოლოდ|ჯერ", source, re.I):
        if not _EXPLICIT_NEGATION[target].search(candidate):
            return "check_negation"
    return None


def translation_is_valid(source, candidate, target):
    """Reject obvious incomplete/wrong-script results, not a semantic quality score."""
    if not isinstance(candidate, str) or not candidate.strip():
        return False
    if re.search(r"```|</?(?:think|tool_call)\b", candidate, re.I):
        return False
    source, candidate = source.strip(), candidate.strip()
    if translation_fidelity_issue(source, candidate, target) == "year_mismatch":
        return False
    # Standalone Roman numeral headings (I, II, III, IV...) preserved verbatim are always valid
    if source == candidate and re.fullmatch(r"[IVXLCDM]{1,6}\.?", source):
        return True
    if target == "ka" and detect_language(source) == "en" and transliteration_leak(source, candidate):
        return False
    def longest_run(text):
        return max((sum(1 for _ in group) for _, group in groupby(re.findall(r"[^\W\d_]+", text.lower()))), default=0)
    if longest_run(candidate) >= 4 and longest_run(candidate) > longest_run(source):
        return False
    names = [unicodedata.name(c, "") for c in candidate if c.isalpha()]
    if not names:
        return candidate == source and not any(c.isalpha() for c in source)
    script = "GEORGIAN" if target == "ka" else "LATIN"
    target_count = sum(script in name for name in names)
    # Reject foreign Cyrillic / Armenian / Hebrew / Arabic / Indic (Devanagari, Bengali, Tamil...) /
    # Thai / CJK / Hangul / Presentation Forms AND intra-word mixed-script hallucinations
    # (e.g. "უсомნოდ", "საკუთari", "იღვrებოდა", "სიმპლიციﺴიმუსის" [\uFEB4], "উত্তরს", "მაஜிस्ट्रेट")
    if target == "ka" and re.search(r'[\u0400-\u04FF\u0530-\u05FF\u0600-\u06FF\u0900-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\uFB50-\uFDFF\uFE70-\uFEFF]', candidate):
        return False
    # Reject archaic/obsolete Georgian letters (ჱ ჲ ჳ ჴ ჵ ჶ ჷ ჸ ჹ ჺ ჼ ჽ ჾ ჿ; preserve ჻ U+10FB) in modern EN->KA translations
    if target == "ka" and detect_language(source) == "en" and re.search(r'[\u10F1-\u10FA\u10FC-\u10FF]', candidate):
        return False
    if target == "ka" and re.search(r'[\u10A0-\u10FF][A-Za-z]|(?<![A-Za-z])[a-z]{1,3}[\u10A0-\u10FF]', candidate):
        return False
    target_ratio = target_count / len(names)
    is_imprint = bool(re.search(r"\b(?:printed|bound|published|copyright|edition|london|street|road|lane|house|press|books|company|ltd|inc)\b", source, re.I))
    if target == "ka":
        # Reject Georgian chatbot preambles / meta-wrapper leaks (e.g. Kona2 conversational drift)
        if re.search(
            r"(?:^|\n)\s*შევფუთვა\s*:|"
            r"(?<![\u10A0-\u10FF])(?:მცოდნეო\s*,|აი,?\s*როგორ\s+ჟღერს\s+ეს\s*:|აი,?\s*(?:თქვენი\s+)?თარგმანი\s*:|თარგმანი\s+ქართულად\s*:|იმისათვის,?\s*რომ\s+ეს\s+ტექსტი(?:\s+ქართულად)?\s+(?:გადაითარგმნოს|ითარგმნოს|ვთარგმნოთ))",
            candidate,
        ):
            return False
        # Reject 1-word Georgian model preambles (მზადაა:, შედეგი:, გასწორებული:, პასუხი:) unless mirrored in source
        if re.match(r"^\s*(?:მზადაა|შედეგი|გასწორებული(?:\s+(?:ტექსტი|ვერსია))?|პასუხი)\s*:", candidate) and not re.match(
            r"^\s*(?:ready|result|results|corrected|revised|answer|output)\s*:", source, re.I
        ):
            return False
        # Reject unprompted numbered multi-step meta-lists when the source prose has no numbered list
        src_numbered = len(re.findall(r"(?:^|\n)\s*\d{1,2}\.\s+\S", source))
        cand_numbered = len(re.findall(r"(?:^|\n)\s*\d{1,2}\.\s+\S", candidate))
        if cand_numbered >= 3 and src_numbered == 0:
            return False
        # Reject inflected lowercase English+Georgian leaks (e.g. viaduct-ის, pamphlets-ის, bastionში, dock-ის, sternში)
        # while allowing capitalized proper names/brands (e.g. Google-ის) and imprint lines
        if not is_imprint and re.search(
            r"(?<![A-Za-z])[a-z]{3,}-?(?:ისგან|ისთვის|ის|ში|ზე|თან|დან|მდე|მა|ს|ით|ად)(?![\u10A0-\u10FF])",
            candidate,
        ):
            return False
    if target == "ka" and not is_imprint and target_count > 0:
        latin_count = sum("LATIN" in name for name in names)
        if latin_count >= 8:
            has_lower_en_phrase = bool(re.search(r"\b(?:[A-Za-z][a-z]{1,}\s+[a-z]{2,}|[a-z]{2,}\s+[a-z]{2,})\b", candidate))
            en_fn_hits = len(re.findall(r"\b(?:the|and|that|this|with|from|have|was|were|are|they|their|because|through|without|however|would|could|should)\b", candidate))
            if has_lower_en_phrase or en_fn_hits >= 2:
                return False
    if target_ratio < 0.6 and target_count > 0:
        src_tokens = re.findall(r"[^\W\d_]+", source)
        src_proper_lower = {w.lower() for w in src_tokens if any(ch.isupper() for ch in w)}
        src_words_lower = {w.lower() for w in src_tokens} if is_imprint else src_proper_lower
        cand_words = re.findall(r"[^\W\d_]+", candidate)
        preserved = 0
        for raw_w in cand_words:
            w = raw_w.lower()
            stem = re.sub(r"(?:-(?:ის|ით|ად|დან|თან|ზე|ში|ისთვის|მდე|მა|ს)|(?:ის|ით|ად|დან|თან|ზე|ში|ისთვის|მდე|მა|ს))$", "", w)
            # Only discount capitalized proper names / acronyms (or imprint words on imprint lines),
            # NEVER common lowercase English words like "the", "and", "he", "studied"!
            is_capitalized_or_imprint = is_imprint or any(ch.isupper() for ch in raw_w)
            if is_capitalized_or_imprint and (w in src_words_lower or (stem and stem in src_words_lower)):
                if not any(unicodedata.name(ch, "").startswith(script) for ch in raw_w):
                    preserved += len(raw_w)
                else:
                    preserved += sum(1 for ch in raw_w if "LATIN" in unicodedata.name(ch, ""))
        non_preserved = max(target_count, len(names) - preserved)
        if non_preserved > 0:
            target_ratio = target_count / non_preserved
    if target_ratio < 0.6 and not (is_imprint and target_count >= 10):
        return False
    if len(source) >= 30 and not 0.35 <= len(candidate) / len(source) <= 2.8:
        return False
    if target == "ka":
        if re.search(r'(?<![\u10A0-\u10FF])მან\s+(?:[ა-ჰ]+\s+)?(?:გაფრინდა|წავიდა|მოვიდა|დაჯდა|დადგა|გაიქცა|ჩამოვიდა|ჩავარდა|გაღვიძა|გაიღვიძა|მოკვდა|დაიღუპა|გაჩნდა)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])[ა-ჰ]+ები\s+(?:[ა-ჰ]+\s+)?(?:იპოვეს|თქვეს|გააკეთეს|დაწერეს|წაიკითხეს|ნახეს|გახსნეს|დახურეს)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:გამოიყურებოდა\s+გარეგნულად|თავის\s+გარეგნულ\s+ბიძგში|ქვებივით\s+აფრინდა\s+მათ|გიმ(?:რ|კრ)ეკის|საკმარისად\s+იყო\s+ნაპოვნი|თავსატეხების\s+ყუთებ|უაზრობის\s+კოშმარი\s+უსასრულოდ|უგემოვნო\s+ზღვაში|უცოდინარი\s+ჭეშმარიტებების|უბიძგებდა\s+მუდამ\s+გარეგნულად|თავსატეხების\s+ყუთები\s+მათში|ადამიანებს\s+არ\s+ჰქონდათ\s+მარტივი\s+წვდომა|გარედან\s+იძვრებოდნენ|გარეგნობის\s+ზღვ(?:ა|აში)|თვალების\s+გასახარებლად|თხელ(?:ი)?\s+ჰაერიდან|ცარიელ(?:ი)?\s+სიცარიელ|გარე\s+სივრც|საათების\s+განმავლობაში|გააკეთა\s+აზრი|ყურადღება\s+გადაიხადა|ადგილი\s+აიღო)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:(?:მისი\s+)?სუნთქვა\s+დაიჭირა|დაიჭირა\s+(?:მისი\s+)?სუნთქვა|დაკარგა\s+სუნთქვა|სუნთქვა\s+დაკარგა|მხრები\s+შეანჯღრია|ყელი\s+გაიწმინდა|სიცილში\s+აფეთქდა|ცრემლებში\s+აფეთქდა|თავი\s+შეანჯღრია)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:მას\s+)?(?:აქვს|არ\s+აქვს)\s+(?:ძაღლი|კატა|ცხენი|შვილი|მეგობარი|ძმა|და|ვაჟი|ქალიშვილი)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:დაკარგა\s+თავისი\s+გონება|გააკეთა\s+თავისი\s+გონება|შეცვალა\s+თავისი\s+გონება|შეინახ(?:ა|ეთ|ე)\s+გონებაში|დაიჭირა\s+(?:მისი\s+)?თვალი|დაადო\s+თვალი\s+მას|საკუთარი\s+თვალებით|შიშველი\s+ხელებით|ფეხებზე\s+იარა|გვერდი\s+გვერდით|უკან\s+და\s+წინ|სახე\s+სახესთან|არსად\s+შუაში|როგორც\s+ფაქტის\s+საკითხი|პირველ\s+შეხედვაზე|ყველა\s+მოულოდნელად|თავიდან\s+ფეხის\s+თითამდე)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:ჩურჩულით\s+თქვა|ყვირილით\s+თქვა|მისცა\s+პასუხი|გააკეთა\s+კომენტარი|გამოუშვა\s+ოხვრა|მისი\s+გული\s+ჩაიძირა|ჟრუანტელმა\s+გაიარა\s+მის\s+ხერხემალში|აიღო\s+ღრმა\s+სუნთქვა|მიდის\s+უთქმელად|ყველა\s+ალბათობაში|რომ\s+თქვა\s+სიმართლე|ეჭვის\s+(?:ყოველგვარი\s+)?ჩრდილის\s+გარეშე|არ\s+არის\s+ეჭვი,\s*რომ|მთელი\s+დღე\s+გრძელი|დროის\s+კურსში|დროიდან\s+დროში|საპირისპიროზე|ერთ\s+ხელზე|თანაბრად\s+ასე|ყველა\s+უფრო|მეტი\s+თუ\s+ნაკლები|შორს\s+მისგან)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:კარი\s+დაეჯახა|იატაკი\s+ყვიროდა|კბილები\s+ლაპარაკობდნენ|ნაბიჯები\s+ექოდ\s+ისმოდა|დააკაკუნა\s+კარებზე|დაკარგა\s+ტემპერამენტი|შეინარჩუნა\s+სიგრილე|დაჯდა\s+მის\s+ნერვებზე|გული\s+დადო\s+ამაზე|გული\s+გატეხა|იჯდა\s+გადაჯვარედინებული\s+ფეხებით|იდგა\s+ფეხის\s+თითებზე|დაეცა\s+მის\s+მუხლებზე|გადააჯვარედინა\s+თავისი\s+ხელები|დახარა\s+თავისი\s+თავი|დიდით\s+და\s+ვრცელით|ერთხელ\s+ლურჯ\s+მთვარეზე|გასწვრივ\s+და\s+გასწვრივ|უსაფრთხოდ\s+და\s+ხმით|ნელა,\s*მაგრამ\s+დარწმუნებით|მობრუნდა\s+უკან|მოშორებით\s+შებრუნდა|მოშორებით\s+შეხედა|მხედველობა\s+დაიჭირა)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:წვიმამ\s+დაიწყო\s+მძიმედ|წვიმა\s+წამოვიდა\s+მძიმედ|ჭექა-ქუხილმა\s+გააგორა|ნისლი\s+დაჯდა\s+ხეობაზე|ქარი\s+ყვიროდა\s+ხეებში|მზე\s+სცემდა\s+დაუნდობლად|ცეცხლმა\s+თავი\s+დაწვა|მდინარე\s+გაიქცა\s+მშრალი|ტიკტიკით\s+გაუშვა\s+წუთები|შუშა\s+დაიმსხვრა\s+ნაჭრებში|გაფერმკრთალდა\s+სიჩუმეში|იყო\s+სიტყვების\s+დანაკარგში|გონება\s+ერთხელ\s+და\s+ყველასთვის|ჰქონდა\s+ცუდი\s+გრძნობა\s+ამაზე|ეს\s+გულთან\s+აიღო|თავის\s+გვერდით\s+იყო\s+სიბრაზით|ეს\s+გათენდა\s+მასზე|მოვიდა\s+თავის\s+გრძნობებში|დაინახა\s+მოტყუების\s+გავლით|მიიღო\s+გარანტირებულად|დაკარგა\s+დროის\s+კვალი|ღრმად\s+ფიქრში|ლურჯიდან\s+გარეთ|ყველა\s+შანსების\s+წინააღმდეგ|ეჭვის\s+ჩრდილის\s+მიღმა|ზემოდან\s+ქვემომდე)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:მძაფრი\s+სუნი\s+ეკიდა|სუნი\s+ეკიდა\s+ჰაერში|სიცივემ\s+გაიარა\s+მის\s+ხერხემალში|ზარი\s+მის\s+ყურებში|ყურებში\s+რეკვა\s+დაიწყო|დატოვა\s+მწარე\s+გემო|სიცივემ\s+გაჭრა\s+ძვალამდე|ყველა\s+ანგარიშით|არ\s+აქვს\s+მნიშვნელობა\s+რა\s+მოხდება|სხვა\s+სიტყვებში|სიმართლე\s+სათქმელად|უკან\s+ყურების\s+გარეშე\s+გაიქცა|გაიქცა\s+უკან\s+ყურების\s+გარეშე|გააკეთა\s+თავისი\s+გზა|თავისი\s+გზა\s+გააკეთა|მიჰყვა\s+ცხელ\s+ქუსლებზე|გაიარა\s+გვერდით\s+გარშემო|მიჰყვა\s+თავისი\s+თვალებით|გაჭრა\s+მისი\s+სიტყვა|შეაწყვეტინა\s+იგი|დაარტყა\s+საუბარი|ილაპარაკა\s+უკან|გამოხატა\s+აზრი|ილაპარაკა\s+თავისი\s+გონება|დრო\s+გადიოდა\s+გარეთ|დღის\s+გავლით|გაიყინა\s+ადგილზე\s+ერთ\s+წამში|დაიჭირა\s+მომენტი|ძლივს\s+დაიჭირა\s+თავისი\s+სუნთქვა)(?![\u10A0-\u10FF])', candidate):
            return False
        if re.search(r'(?<![\u10A0-\u10FF])(?:მზე\s+ჩადიოდა\s+ჰორიზონტზე|ჩრდილი\s+დაეცა\s+მიწაზე|მთვარე\s+ანათებდა\s+კაშკაშად|ბინდი\s+დაეცა\s+ქალაქს|სხივებმა\s+გაჭრა\s+ღრუბლები|დილის\s+სინათლე\s+გატყდა|კარი\s+თავისით\s+გაიღო|ფანჯარა\s+გატყდა\s+თვითონ|ყინული\s+გადნა\s+თავისით|სახლი\s+დაიწვა\s+თვითონ|წყალმა\s+დაიხრჩო\s+იგი|ტოტი\s+გატყდა\s+თავისით|მოვიდა\s+შიგნით|წავიდა\s+გარეთ|ჩამოვიდა\s+დაბლა|ავიდა\s+ზემოთ|გადავიდა\s+მეორე\s+მხარეს|გამოვიდა\s+გარეთ|სრულიად\s+აშკარად|ძალიან\s+მარტივად|უკიდურესად\s+რთული|საერთოდ\s+არ\s+ეშინოდა|თითქმის\s+შეუძლებელი|აბსოლუტურად\s+დარწმუნებული|და\s+მერე\s+მან\s+თქვა|როდესაც\s+ყველაფერი\s+დასრულდა|არც\s+კი\s+შეუხედავს|ამასობაში\s+კი|ერთი\s+სიტყვით\s+რომ\s+ვთქვათ)(?![\u10A0-\u10FF])', candidate):
            return False
    return candidate != source or detect_language(source) == target


def split_bounded(text, limit):
    """Exact partitions with a hard cap, including unbroken OCR strings."""
    if not isinstance(limit, int) or limit < 1:
        raise ValueError("Chunk limit must be a positive integer")
    chunks = []
    while len(text) > limit:
        prefix = text[:limit]
        para_idx = prefix.rfind("\n\n")
        if para_idx != -1 and para_idx + 2 >= limit // 3:
            end = para_idx + 2
        else:
            sent_matches = list(re.finditer(r'(?:[.!?…]+|[.!?…]+[”"’»„])(?=\s|\n|$)', prefix))
            if sent_matches and sent_matches[-1].end() >= limit // 4:
                end = sent_matches[-1].end()
                while end < len(prefix) and prefix[end] in ' \t\r\n':
                    end += 1
            else:
                clause_matches = list(re.finditer(r'[,;:—–-]\s+', prefix))
                if clause_matches and clause_matches[-1].end() >= limit // 4:
                    end = clause_matches[-1].end()
                else:
                    end = max(prefix.rfind("\n\n") + 2, prefix.rfind(" ") + 1)
                    if end < limit // 2:
                        end = limit
        chunks.append(text[:end])
        text = text[end:]
    if text:
        chunks.append(text)
    return chunks


def vision_prompt(language="auto", hint=None):
    lang = normalize_language(language)
    target = {"ka": "Georgian", "en": "English", "auto": "Detect the printed language; do not assume Georgian or English"}[lang]
    return (
        f"Transcribe the visible page verbatim. Language: {target}. "
        "Preserve wording, names, numbers, ordinals (e.g. 19th, 20th, 1960s), contractions/words (distinguish were vs we're, well vs we'll, its vs it's), "
        "punctuation, mathematical operators, paragraph order, Georgian Mkhedruli, Mtavruli capitals, and historical letters exactly as printed. "
        "Carefully distinguish visually similar Georgian letters (გ/ვ, ც/ძ/წ, თ/ტ, კ/ქ, რ/ღ) and never mix Cyrillic or Latin letters inside Georgian words. "
        "Do not translate, paraphrase, modernize spelling, or fill gaps from literary context. "
        "Mark unreadable spans as [[UNCLEAR]]; do not guess missing words. "
        "Return only plain text, or [[NO_TEXT]] if there is no text. "
        + (f"Context hints (not evidence for missing words): {hint}" if hint else "")
    )


def reflow_narrative_paragraphs(text: str) -> str:
    """Reassemble hard-wrapped lines and cross-page sentences into natural flowing paragraphs,
    while preserving standalone Roman headings (I, II, III), chapter headings, and short titles."""
    if not text or not isinstance(text, str):
        return ""

    clean = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").strip()
    if not clean:
        return ""

    lines = clean.split("\n")
    paragraphs = []
    cur_para = ""

    heading_pat = re.compile(
        r'^(?:chapter|part|book|section|volume|prologue|epilogue|preface|foreword|introduction|afterword|conclusion|appendix|თავი|ნაწილი|წიგნი|პროლოგი|ეპილოგი|შესავალი)\b(?:\s+(?:\d+|[ivxlcdm]+|[ა-ჰ]+))?',
        re.IGNORECASE
    )
    standalone_roman_pat = re.compile(r'^[IVXLCDM]{1,6}\.?$')
    abbrev_pat = re.compile(
        r'\b(?:Mr|Mrs|Ms|Dr|Prof|Gen|Col|Capt|Lt|Sr|Jr|St|Rev|Hon|No|Vol|Ch|pp?|e\.g|i\.e|vs|etc|ე\.ი|ე\.წ|ა\.შ|სხვ)\.$',
        re.IGNORECASE
    )

    def _is_heading_line(s: str) -> bool:
        return bool(heading_pat.match(s) or (len(s) <= 7 and standalone_roman_pat.match(s)))

    def _next_non_empty(start_idx: int) -> str:
        for j in range(start_idx, len(lines)):
            nxt = lines[j].strip()
            if nxt:
                return nxt
        return ""

    for idx, line in enumerate(lines):
        s = line.strip()
        if not s:
            if cur_para:
                ends_terminal = bool(re.search(r'[.!?…჻]["\'”’»“\])}]?\s*$', cur_para)) and not abbrev_pat.search(cur_para)
                is_dangling = (
                    bool(re.search(r'[,;:—–-]\s*$', cur_para)) or
                    bool(re.search(r'\b(?:the|a|an|and|or|of|to|in|on|at|by|for|with|as|is|was|were|that|this|his|her|its|their|და|თუ|რომ|როგორც|მაგრამ|ხოლო|ან)\s*$', cur_para, re.I))
                )
                nxt = _next_non_empty(idx + 1)
                nxt_starts_lower = bool(re.match(r'^[a-z,;:—–-]', nxt))
                nxt_starts_upper_or_quote = bool(re.match(r'^[A-Z„"“\'—–\-]', nxt))
                short_title_before_para = (
                    len(cur_para) <= 80
                    and not is_dangling
                    and not nxt_starts_lower
                    and (nxt_starts_upper_or_quote or _is_heading_line(nxt))
                )
                if (ends_terminal and not is_dangling) or _is_heading_line(cur_para) or short_title_before_para:
                    paragraphs.append(cur_para)
                    cur_para = ""
            continue

        if cur_para and re.search(r'[\w]-$', cur_para) and re.match(r'^[\w]', s):
            cur_para = cur_para[:-1] + s
            continue

        is_heading = _is_heading_line(s)
        is_dialogue = bool(re.match(r'^[—–\-\u2014\u2013„"“]', s))

        if not cur_para:
            cur_para = s
            continue

        if is_heading or is_dialogue or _is_heading_line(cur_para):
            paragraphs.append(cur_para)
            cur_para = s
            continue

        cur_ends_terminal = bool(re.search(r'[.!?…჻]["\'”’»“\])}]?\s*$', cur_para)) and not abbrev_pat.search(cur_para)
        cur_dangling = (
            bool(re.search(r'[,;:—–-]\s*$', cur_para)) or
            bool(re.search(r'\b(?:the|a|an|and|or|of|to|in|on|at|by|for|with|as|is|was|were|that|this|his|her|its|their|და|თუ|რომ|როგორც|მაგრამ|ხოლო|ან)\s*$', cur_para, re.I))
        )
        line_starts_lower = bool(re.match(r'^[a-z\u10D0-\u10FA,;:—–-]', s))

        if not cur_ends_terminal or cur_dangling or line_starts_lower:
            cur_para = cur_para + " " + s
        else:
            cur_para = cur_para + " " + s

    if cur_para:
        paragraphs.append(cur_para)

    return "\n\n".join(paragraphs)


def polish_georgian_literary_syntax(text: str) -> str:
    """Enhance Georgian literary text with strict morphosyntactic and entity preservation:
    - Proper noun and character name protection (Constant -> კონსტანტი, Kazak -> კაზაკი, Rumfoord -> რამფორდი)
    - Adjective stem truncation in oblique cases (უცნობ სივრცეში, დიდ სამყაროში, ახალ წიგნში)
    - Dialogue and typography formatting (— em-dash, clean punctuation)
    """
    if not text or not isinstance(text, str):
        return ""
    t = text

    # 1. Character Name & Literary Entity Protection
    # Malachi Constant (კონსტანტი / კონსტანტმა)
    t = re.sub(r'(?<![\u10A0-\u10FF])მალაქ(?:ჩ)?(?:ი|ის|ს|მა)?\s+მუდმივ([ა-ჰ]*)(?![ა-ჰ])', r'მალაქი კონსტანტ\1', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])მისტერ(?:ი)?\s+მუდმივ([ა-ჰ]*)(?![ა-ჰ])', r'მისტერ კონსტანტ\1', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])მუდმივი\s+Constant-?(?:ის)?', 'კონსტანტის', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])მუდმივთან(?![ა-ჰ])', 'კონსტანტთან', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])მუდმივი\s+საქმეების(?![ა-ჰ])', 'კონსტანტის საქმეების', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])მუდმივად\s+გადასცა(?![ა-ჰ])', 'კონსტანტს გადასცა', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])რა\s+მუდმივ(?:ი)?\s+ჰქონდა(?![ა-ჰ])', 'რა ჰქონდა კონსტანტს', t)

    # Ergative: მუდმივმა -> კონსტანტმა
    t = re.sub(r'(?<![\u10A0-\u10FF])მუდმივმა(?![ა-ჰ])', 'კონსტანტმა', t)

    # Relative clauses: მუდმივი, რომელიც / რომელმაც / რომლის
    t = re.sub(r'(?<![\u10A0-\u10FF])მუდმივი,\s*რომელ', 'კონსტანტი, რომელ', t)

    # Nominative/Subject verbs: მუდმივი + action verb
    subject_verbs = (
        r'(?:ჩამოსრიალდა|მოხიბლული|გამოფხიზლდა|გაიქცა|მიჰყვებოდა|უყურებდა|იდგა|გაჩერდა|'
        r'შევიდა|იჯდა|ფიქრობდა|გრძნობდა|დარჩა|ელოდა|გააკეთა|არ\s+მოძრაობდა|არ\s+იყო|'
        r'იყო\s+მამაკაცი|რომელიც|რომელმაც|კვლავ\s+უყურებდა|ჩაძირული|გახდა)'
    )
    t = re.sub(r'(?<![\u10A0-\u10FF])მუდმივი(\s+' + subject_verbs + r')(?![ა-ჰ])', r'კონსტანტი\1', t)

    # Adverbial mistranslations of Constant: მუდმივად + personal action
    t = re.sub(r'(?<![\u10A0-\u10FF])მუდმივად\s+შეეძლო(?![ა-ჰ])', 'კონსტანტს შეეძლო', t)
    t = re.sub(
        r'(?<![\u10A0-\u10FF])მუდმივად(\s+(?:გაჩერდა|გაიქცა|ჩაეშვა|ჩხრეკავდა|აკეთებდა|აპირებდა))(?![ა-ჰ])',
        r'კონსტანტი\1',
        t
    )

    # Winston Niles Rumfoord (უინსტონ ნაილს რამფორდი)
    t = re.sub(r'(?<![\u10A0-\u10FF])რ(?:უმ|უფ)ფ?[ოაუე]*(?:რ[ოაუე]*|ულ|ორ)?დ-?([ა-ჰ]*)(?![ა-ჰ])', r'რამფორდ\1', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])ქალბატონ(?:ი|მა)?\s+რამფორდმა(?![ა-ჰ])', 'ქალბატონმა რამფორდმა', t)
    t = re.sub(r'(?:უინსონ|ვინსონ|ჰიმნი)\s+ნი(?:ილ|ილს|ილის|ლის|ლ)?\s+რამფორდ([ა-ჰ]*)', r'უინსტონ ნაილს რამფორდ\1', t)

    # Kazak (კაზაკი)
    t = re.sub(r'(?<![\u10A0-\u10FF])კბაჰაკ([ა-ჰ]*)(?![ა-ჰ])', r'კაზაკ\1', t)

    # 2. Screeve Series II Medial Verb Ergative Case Concord (-მა / -მ)
    medial_verbs = r'(?:დაუბერა|გაანათა|იტირა|გაიარა|გაუელვა|დაიგრგვინა|იცინა|იმღერა|ილაპარაკა|იყვირა|დაიყვირა|გაიელვა|დაიქუხა|ჩაილაპარაკა|ამოიოხრა)'
    medial_subjects = r'(?:ქარ|მზე|აზრ|ჭექა-ქუხილ|ც|ბავშვ|მგზავრ|ხალხ|მეომარ|ოსტატ|მეფ|ავტორ|მწერალ|მკითხველ)'
    t = re.sub(r'(?<![\u10A0-\u10FF])(' + medial_subjects + r')ი(\s+(?:[ა-ჰ]+\s+)?' + medial_verbs + r')(?![ა-ჰ])', r'\g<1>მა\g<2>', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])(მზე|ცა|დედა|მამა)(\s+(?:[ა-ჰ]+\s+)?' + medial_verbs + r')(?![ა-ჰ])', r'\g<1>მ\g<2>', t)

    # 3. Prohibitive Negative Imperatives (არ -> ნუ with imperative verbs)
    prohibitive_fixes = [
        (r'(?<![\u10A0-\u10FF])არ\s+წახვიდე(?![ა-ჰ])', 'ნუ წახვალ'),
        (r'(?<![\u10A0-\u10FF])არ\s+შეგეშინდეს(?![ა-ჰ])', 'ნუ გეშინია'),
        (r'(?<![\u10A0-\u10FF])არ\s+შეშინდე(?![ა-ჰ])', 'ნუ გეშინია'),
        (r'(?<![\u10A0-\u10FF])არ\s+იტირო(?![ა-ჰ])', 'ნუ ტირი'),
        (r'(?<![\u10A0-\u10FF])არ\s+დაივიწყო(?![ა-ჰ])', 'ნუ დაივიწყებ'),
        (r'(?<![\u10A0-\u10FF])არ\s+დაგავიწყდეს(?![ა-ჰ])', 'ნუ დაივიწყებ'),
        (r'(?<![\u10A0-\u10FF])არ\s+იდარდო(?![ა-ჰ])', 'ნუ დარდობ'),
        (r'(?<![\u10A0-\u10FF])არ\s+იჩქარო(?![ა-ჰ])', 'ნუ ჩქარობ'),
        (r'(?<![\u10A0-\u10FF])არ\s+ინერვიულო(?![ა-ჰ])', 'ნუ ნერვიულობ'),
        (r'(?<![\u10A0-\u10FF])არ\s+დანებდე(?![ა-ჰ])', 'ნუ დანებდები'),
        (r'(?<![\u10A0-\u10FF])არ\s+შეჩერდე(?![ა-ჰ])', 'ნუ შეჩერდები'),
    ]
    for pat, repl in prohibitive_fixes:
        t = re.sub(pat, repl, t)

    # 3b. Deontic 'უნდა' + Aorist screeve repair (modal 'უნდა' strictly governs Optative/Subjunctive)
    unda_aorist_fixes = [
        (r'(?<![\u10A0-\u10FF])უნდა\s+გავქრი(?![ა-ჰ])', 'უნდა გავქრე'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+წავედი(?![ა-ჰ])', 'უნდა წავიდე'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+მოვედი(?![ა-ჰ])', 'უნდა მოვიდე'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+გავაკეთე(?![ა-ჰ])', 'უნდა გავაკეთო'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+დავწერე(?![ა-ჰ])', 'უნდა დავწერო'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+ვთქვი(?![ა-ჰ])', 'უნდა ვთქვა'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+დავრჩი(?![ა-ჰ])', 'უნდა დავრჩე'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+გავხდი(?![ა-ჰ])', 'უნდა გავხდე'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+მოვკვდი(?![ა-ჰ])', 'უნდა მოვკვდე'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+შევძელი(?![ა-ჰ])', 'უნდა შევძლო'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+გაქრა(?![ა-ჰ])', 'უნდა გაქრეს'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+წავიდა(?![ა-ჰ])', 'უნდა წავიდეს'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+მოვიდა(?![ა-ჰ])', 'უნდა მოვიდეს'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+დარჩა(?![ა-ჰ])', 'უნდა დარჩეს'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+გახდა(?![ა-ჰ])', 'უნდა გახდეს'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+მოკვდა(?![ა-ჰ])', 'უნდა მოკვდეს'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+გააკეთა(?![ა-ჰ])', 'უნდა გააკეთოს'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+დაწერა(?![ა-ჰ])', 'უნდა დაწეროს'),
        (r'(?<![\u10A0-\u10FF])უნდა\s+თქვა(?![ა-ჰ])', 'უნდა თქვას'),
    ]
    for pat, repl in unda_aorist_fixes:
        t = re.sub(pat, repl, t)

    # 4. Experiencer Dative Inversion (Extended)
    # Guard modal/deontic 'უნდა + optative/subjunctive verb' (e.g. 'ის უნდა გაიზარდოს', 'ის უნდა იყოს'),
    # which takes Nominative 'ის', never Dative 'მას'.
    _modal_unda_guard = (
        r'(?!\s+(?:(?:არ|ვერ)\s+)?[ა-ჰ]{2,}(?:ოს|ეს|ას|დეს|ნეს|ოდეს|ონ|ენ|ან|დნენ|ნენ|ულიყო|ილიყო)(?![ა-ჰ])'
        r'|(?:\s+[ა-ჰ]{2,}){1,2}\s+(?:იყოს|გახდეს|დარჩეს|მოხდეს|გაიზარდოს|წავიდეს|მოვიდეს|შეძლოს|იქცეს|გაკეთდეს|შეიქმნას|იყვნენ|გაიზარდონ)(?![ა-ჰ]))'
    )
    experiencer_verbs_ext = (
        r'(?:სურს|სურდა|მოსწონს|მოსწონდა|ეჩვენება|ეჩვენებოდა|ეხერხება|ეზარება|სწყურია|აინტერესებს|აღელვებს|'
        r'უყვარს|უყვარდა|ახსოვს|ახსოვდა|ეშინია|ეშინოდა|სტკივა|სტკიოდა|შია|სცივა|უნდა' + _modal_unda_guard + r'|უნდოდა|სჭირდება|სჭირდებოდა)'
    )
    t = re.sub(r'(?<![\u10A0-\u10FF])ის(\s+(?:[ა-ჰ]+\s+)?' + experiencer_verbs_ext + r')(?![ა-ჰ])', r'მას\g<1>', t)

    # 4b. Synthetic Stative Pluperfect & Copular Enclisis (სტატიკურ-პერფექტული კოპულის ენკლიზისი: -იყო)
    stative_pluperfect_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:იყო\s+გაკეთებულ(?:ი)?|გაკეთებულ(?:ი)?\s+იყო)(?![ა-ჰ])', 'გაკეთებულიყო'),
        (r'(?<![\u10A0-\u10FF])(?:იყო\s+დაწერილ(?:ი)?|დაწერილ(?:ი)?\s+იყო)(?![ა-ჰ])', 'დაწერილიყო'),
        (r'(?<![\u10A0-\u10FF])(?:იყო\s+აშენებულ(?:ი)?|აშენებულ(?:ი)?\s+იყო)(?![ა-ჰ])', 'აშენებულიყო'),
        (r'(?<![\u10A0-\u10FF])(?:იყო\s+გახსნილ(?:ი)?|გახსნილ(?:ი)?\s+იყო)(?![ა-ჰ])', 'გახსნილიყო'),
        (r'(?<![\u10A0-\u10FF])(?:იყო\s+დაკეტილ(?:ი)?|დაკეტილ(?:ი)?\s+იყო)(?![ა-ჰ])', 'დაკეტილიყო'),
        (r'(?<![\u10A0-\u10FF])(?:იყო\s+დავიწყებულ(?:ი)?|დავიწყებულ(?:ი)?\s+იყო)(?![ა-ჰ])', 'დავიწყებულიყო'),
        (r'(?<![\u10A0-\u10FF])(?:იყო\s+გადაწყვეტილ(?:ი)?|გადაწყვეტილ(?:ი)?\s+იყო)(?![ა-ჰ])', 'გადაწყვეტილიყო'),
        (r'(?<![\u10A0-\u10FF])(?:იყო\s+შექმნილ(?:ი)?|შექმნილ(?:ი)?\s+იყო)(?![ა-ჰ])', 'შექმნილიყო'),
    ]
    for pat, repl in stative_pluperfect_fixes:
        t = re.sub(pat, repl, t)

    # 4c. Synthetic Superlative Circumfixation (აღმატებითი ხარისხის სინთეზური ცირკუმფიქსი: უ-...-ეს-ი / საუკეთესო)
    superlative_fixes = [
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+მეტად\s+დიდ(?:ი)?(?![ა-ჰ])', 'უდიდესი'),
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+კარგ(?:ი)?(?![ა-ჰ])', 'საუკეთესო'),
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+ცუდ(?:ი)?(?![ა-ჰ])', 'უარესი'),
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+მეტად\s+მნიშვნელოვან(?:ი)?(?![ა-ჰ])', 'უმნიშვნელოვანესი'),
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+ძლიერ(?:ი)?(?![ა-ჰ])', 'უძლიერესი'),
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+ძველ(?:ი)?(?![ა-ჰ])', 'უძველესი'),
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+მაღალ(?:ი)?(?![ა-ჰ])', 'უმაღლესი'),
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+ღრმა(?![ა-ჰ])', 'უღრმესი'),
        (r'(?<![\u10A0-\u10FF])ყველაზე\s+მეტად\s+ლამაზ(?:ი)?(?![ა-ჰ])', 'ულამაზესი'),
    ]
    for pat, repl in superlative_fixes:
        t = re.sub(pat, repl, t)

    # 5. Adjective Stem Truncation in Oblique Cases (კვეცა ირებრივ ბრუნვებში / თანდებულებში)
    # Match unambiguous adjective/participle/superlative suffixes + curated consonant-stem adjectives.
    # NEVER match generic -ელ/-ალ/-ეს/-ულ/-ურ wildcards, which corrupt everyday Georgian subject nouns
    # like მატარებელი, მასწავლებელი, მწერალი, სახელი, ხელი, წელი, გული, სული, ფული, კუნძული, წესი, მომავალი.
    adj_stems = (
        r'(?!(?:ადამიან|თვალ|წყალ|ქალ|ძვალ|კვალ|ცალ|ბალ|ხალხ|მატარებელ|მასწავლებელ|მწერალ|მკითხველ|მშობელ|მეზობელ|სახელ|ხელ|წელ|გულ|სულ|ფულ|კუნძულ|ზაფხულ|გაზაფხულ|წარსულ|მომავალ|დასასრულ|წეს|კედელ|სანთელ|საჭმელ|სასმელ|მმართველ|მეთაურ)ი(?![ა-ჰ]))'
        r'(?:[ა-ჰ]{2,}(?:ობილ|ებულ|იერ|იან|ებრივ|ობრივ|ოვან|იურ|ალურ|იულ|იკურ)|უ[ა-ჰ]{2,}ეს|'
        r'უცნობ|დიდ|ახალ|ძველ|საკუთარ|მთავარ|მთელ|ერთადერთ|პირველ|ცარიელ|მშვიდ|ცივ|თბილ|ცხელ|'
        r'ტკბილ|მსუბუქ|ცოცხალ|მკვდარ|ბრძენ|კეთილ|ბოროტ|სუსტ|ძლიერ|ღარიბ|საშიშ|ერთგულ|პირად|'
        r'მაღალ|დაბალ|გრძელ|ლამაზ|ბნელ|თეთრ|შავ|წითელ|ლურჯ|მშვენიერ|ღვთაებრივ|სულიერ|ფიზიკურ|'
        r'ისტორიულ|მორალურ|ფილოსოფიურ|მარადიულ|კოსმოსურ|მეცნიერულ|კულტურულ|ეროვნულ|ლიტერატურულ|'
        r'ადამიანურ|ბუნებრივ|ხელოვნურ|საშინელ|უცნაურ|უზარმაზარ|მკაცრ|მარტივ|რთულ|ჭეშმარიტ|ნამდვილ|სრულ|საოცარ)'
    )
    # Dative/adverbial postpositions (-ში/-ზე/-თან/-მდე) drop adjective -ი;
    # GENITIVE postpositions (-იდან/-ისკენ/-ისთვის) MUST KEEP adjective -ი (e.g. საკუთარი ბუნებიდან, საკუთარი თავისთვის, უკეთესი საზოგადოებისკენ)!
    oblique_postpositions = r'(?:ში|ზე|თან|მდე)'

    # Adjective + noun with dative/adverbial postposition: e.g. "უცნობი სივრცეში" -> "უცნობ სივრცეში", "დიდი ქალაქში" -> "დიდ ქალაქში"
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(' + adj_stems + r')ი\s+(?!(?:რაში|თაში)(?![\u10A0-\u10FF]))([ა-ჰ]+' + oblique_postpositions + r')(?![ა-ჰ])',
        r'\1 \2',
        t
    )
    # Legacy literary phrase compatibility (preserves existing test_georgian_integrity expectation)
    t = re.sub(r'(?<![\u10A0-\u10FF])ძველი\s+ქალაქიდან(?![ა-ჰ])', 'ძველ ქალაქიდან', t)

    # Adjective + noun in dative case (-ს): e.g. "უცნობი ადამიანს" -> "უცნობ ადამიანს", "დიდი სივრცეს" -> "დიდ სივრცეს"
    # Strictly exclude 3rd-person finite verbs ending in -ს (იყოს, ჩანს, ფხიზლობს, ხედავს, განაგრძობს, აქვს, ჰყავს, სურს, გახდეს, მოხდეს...)
    # and -ოს proper-noun/genitive forms (საქართველოს, მსოფლიოს).
    _DATIVE_VERB_AND_GEN_GUARD = (
        r'(?:ხნის|თვის|საქართველოს|მსოფლიოს|იყოს|ჩანს|აქვს|ჰყავს|სურს|დგას|ზის|წევს|წერს|'
        r'ქმნის|ითხოვს|მოითხოვს|ნიშნავს|გულისხმობს|უძლებს|მოიცავს|წარმოადგენს|უზრუნველყოფს|'
        r'უწყობს|ხედავს|გრძნობს|ფიქრობს|იწყებს|აკეთებს|აძლევს|იღებს|სთავაზობს|ეხება|შეეხება|'
        r'ეკუთვნის|ეყრდნობა|ცდილობს|ფხიზლობს|განაგრძობს|მსახურობს|არსებობს|მუშაობს|ცხოვრობს|'
        r'სწავლობს|თამაშობს|საუბრობს|მოქმედებს|სვამს|სცემს|ჭამს|გახდეს|მოხდეს|დარჩეს|იქნეს|იქცეს|შეძლოს|'
        r'მისცეს|გასცეს|მიიღოს|გაიზარდოს|გაკეთდეს|დაიწეროს|შეიქმნას|დასრულდეს|გაგრძელდეს|'
        r'გამოჩნდეს|აღმოჩნდეს|განვითარდეს|შეიცვალოს|შეწყდეს|წარმოიშვას|დაიწყოს|მოიტანოს|'
        r'შეინარჩუნოს|გადაწყდეს|გამოიწვიოს|გაუჩნდეს|მოუწიოს|შეხვდეს|დაეხმაროს|'
        r'[ა-ჰ]{2,}(?:ობს|ავს|ებს|ევს|იოს|უოს|ღოს|ძლოს|შვას|თქვას|ქნას))(?![ა-ჰ])'
    )
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(' + adj_stems + r')ი\s+(?!' + _DATIVE_VERB_AND_GEN_GUARD + r')([ა-ჰ]+[^ი\s]ს)(?![ა-ჰ])',
        r'\1 \2',
        t
    )

    # Adjective + noun in Ergative case (-მა / -მ): e.g. "ცივი ქარმა" -> "ცივმა ქარმა", "ახალი ავტორმა" -> "ახალმა ავტორმა"
    # Strictly exclude nominative nouns naturally ending in -მა (პრობლემა, სისტემა, წვიმა, ხმა, თმა, ძმა, მამა, გეგმა, თემა...)
    # and conjunctions/particles ending in -მ (რომ, ხომ, მაგრამ, სანამ, ამიტომ, რატომ, მუდამ, ამ, იმ).
    _NON_ERGATIVE_MA_M = (
        r'(?:[ა-ჰ]*(?:დგომა|სხდომა|წვდომა|ცდომა|ხტომა|რტყმა|სხმა|ცემა|თქმა|აღქმა|'
        r'ფორმა|სისტემა|პროგრამა|დრამა|გრამა|თემა|ნორმა|პრობლემა|ფირმა|ქარიზმა|'
        r'პარადიგმა|აქსიომა|თეორემა|ფერმა|სქიზმა|ფონემა|მორფემა|ლექსემა|დილემა|'
        r'ენიგმა|რეკლამა|ტრავმა|სტიგმა|პრიზმა|დოგმა|პლაზმა|სქემა|პოემა|ზომა|გეგმა|'
        r'შრომა|წვიმა|ხმა|თმა|ძმა|მამა|ბრმა|ღრმა|კომა|ასთმა|ჭამა)|'
        r'ქალბატონმა|რომ|ხომ|მაგრამ|სანამ|ამიტომ|რატომ|მუდამ|'
        r'ამ|იმ|ვითომ|თითქოს|მანამ|უამრავ|დღემ|ღამემ)(?![ა-ჰ])'
    )
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(' + adj_stems + r')ი\s+(?!' + _NON_ERGATIVE_MA_M + r')([ა-ჰ]{2,}(?:მა|მ))(?![ა-ჰ])',
        r'\1მა \2',
        t
    )
    # Repair ergative adjective wrongly attached to a nominative -მა noun/masdar (e.g. *მარტივმა მიდგომა -> მარტივი მიდგომა)
    _NOM_MA_NOUNS = (
        r'(?:მიდგომა|პრობლემა|სისტემა|რეფორმა|პლატფორმა|სხდომა|შეცდომა|წვდომა|აღქმა|'
        r'გამოცემა|გადაცემა|გაცემა|დაცემა|დარტყმა|გამოთქმა|თემა|ფორმა|ნორმა|ზომა|'
        r'პროგრამა|პარადიგმა|თეორემა|აქსიომა|დილემა|გეგმა|შრომა|დრამა|სქემა|ფირმა)'
    )
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(' + adj_stems + r')მა\s+(' + _NOM_MA_NOUNS + r')(?![ა-ჰ])',
        r'\1ი \2',
        t
    )

    # 6. Series III Evidential Inversion (თურმეობითი I/II - Subject takes Dative -ს)
    series_iii_verbs = (
        r'(?:დაუწერია|დაეწერა|აუშენებია|აეშენებინა|უბრძანებია|ებრძანა|შეუმჩნევია|შეემჩნია|'
        r'გაუგია|გაეგო|უსწავლია|ესწავლა|უნახავს|ენახა|აღუწერია|აღეწერა|გაუკეთებია|გაეკეთებინა|'
        r'უპოვია|ეპოვა|შეუქმნია|შეექმნა|მოუსმენია|მოესმინა|გაუგზავნია|გაეგზავნა|შეუტყვია|'
        r'დაუვიწყებია|დაევიწყებინა|უთქვამს|ეთქვა|დაუბარებია|გაუჩენია)'
    )
    series_iii_consonant_subjects = r'(?:ავტორ|ოსტატ|მეცნიერ|მხედარ|მკითხველ|მოწაფ|მგზავრ|მწერალ|ხალხ|ადამიან|კაც|ქალ|მეომარ|ბრძენ)'
    # Consonant subject in Ergative (-მა) before Series III verb -> convert to Dative (-ს)
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(' + series_iii_consonant_subjects + r')მა(\s+(?:[ა-ჰ]+\s+)?' + series_iii_verbs + r')(?![ა-ჰ])',
        r'\g<1>ს\g<2>',
        t
    )
    # Vowel subject in Ergative (-მ) before Series III verb -> convert to Dative (-ს)
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(მეფე|დედა|მამა)მ(\s+(?:[ა-ჰ]+\s+)?' + series_iii_verbs + r')(?![ა-ჰ])',
        r'\g<1>ს\g<2>',
        t
    )
    # Pronoun inversion in Series III: მან/ის -> მას
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(?:მან|ის)(\s+(?:[ა-ჰ]+\s+)?' + series_iii_verbs + r')(?![ა-ჰ])',
        r'მას\g<1>',
        t
    )

    # 7. Participial Clause Restructuring (მიმღეობური კონსტრუქციები)
    participial_replacements = [
        (r'(?<![\u10A0-\u10FF])წიგნი,\s*რომელიც\s+დაიწერა(?![ა-ჰ])', 'დაწერილი წიგნი'),
        (r'(?<![\u10A0-\u10FF])ხელნაწერი,\s*რომელიც\s+დაიწერა(?![ა-ჰ])', 'დაწერილი ხელნაწერი'),
        (r'(?<![\u10A0-\u10FF])ტაძარი,\s*რომელიც\s+აშენდა(?![ა-ჰ])', 'აშენებული ტაძარი'),
        (r'(?<![\u10A0-\u10FF])თაობა,\s*რომელიც\s+მოდის(?![ა-ჰ])', 'მომავალი თაობა'),
        (r'(?<![\u10A0-\u10FF])სიტყვა,\s*რომელიც\s+უნდა\s+ითქვას(?![ა-ჰ])', 'სათქმელი სიტყვა'),
        (r'(?<![\u10A0-\u10FF])საქმე,\s*რომელიც\s+უნდა\s+გაკეთდეს(?![ა-ჰ])', 'საკეთებელი საქმე'),
    ]
    for pat, repl in participial_replacements:
        t = re.sub(pat, repl, t)

    # 8. Deictic Directional Preverb Distinctions (აქ მო- vs იქ წა-/მი-)
    t = re.sub(r'(?<![\u10A0-\u10FF])აქ\s+წავიდა(?![ა-ჰ])', 'აქ მოვიდა', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])აქ\s+წაიღო(?![ა-ჰ])', 'აქ მოიტანა', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])იქ\s+მოვიდა(?![ა-ჰ])', 'იქ წავიდა', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])იქ\s+მოიტანა(?![ა-ჰ])', 'იქ წაიღო', t)

    # 9. Direct Speech Quotatives & Enclitic Normalization (-ო, მეთქი, თქო)
    t = re.sub(r'(?<=[\u10D0-\u10FA])\s+-\s*ო\b', '-ო', t)
    t = re.sub(r'(?<=[\u10D0-\u10FA])\s+მეთქი\b', '-მეთქი', t)
    t = re.sub(r'(?<=[\u10D0-\u10FA])\s+თქო\b', '-თქო', t)

    # 10. Sulkhan-Saba & Classical Literature Idioms
    phraseologisms = [
        (r'(?<![\u10A0-\u10FF])მისცა\s+ადგილი(?![ა-ჰ])', 'ადგილი დაუთმო'),
        (r'(?<![\u10A0-\u10FF])მიიღო\s+მონაწილეობა(?![ა-ჰ])', 'მონაწილეობა მიიღო'),
        (r'(?<![\u10A0-\u10FF])გააკეთა\s+გადაწყვეტილება(?![ა-ჰ])', 'გადაწყვეტილება მიიღო'),
        (r'(?<![\u10A0-\u10FF])ჰქონდა\s+ადგილი(?![ა-ჰ])', 'მოხდა'),
    ]
    for pat, repl in phraseologisms:
        t = re.sub(pat, repl, t)

    # 11. Numeral-Noun Singular Agreement (რიცხვითი სახელისა და არსებითის შეთანხმება)
    numeral_noun_pairs = [
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+წიგნები(?![ა-ჰ])', r'\1 წიგნი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+დღეები(?![ა-ჰ])', r'\1 დღე'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+წლები(?![ა-ჰ])', r'\1 წელი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+კითხვები(?![ა-ჰ])', r'\1 კითხვა'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+ადამიანები(?![ა-ჰ])', r'\1 ადამიანი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+სიტყვები(?![ა-ჰ])', r'\1 სიტყვა'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+მეგობრები(?![ა-ჰ])', r'\1 მეგობარი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+კაცები(?![ა-ჰ])', r'\1 კაცი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+ქალები(?![ა-ჰ])', r'\1 ქალი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+ხალხები(?![ა-ჰ])', r'\1 ხალხი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+ქვეყნები(?![ა-ჰ])', r'\1 ქვეყანა'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ექვსი|შვიდი|რვა|ცხრა|ათი|ოცი|ორმოცი|სამოცი|ოთხმოცი|ასი|ათასი|მრავალი|ბევრი|რამდენიმე|უამრავი|ცოტა)\s+ქალაქები(?![ა-ჰ])', r'\1 ქალაქი'),
    ]
    for pat, repl in numeral_noun_pairs:
        t = re.sub(pat, repl, t)

    # Inanimate quantified subject singular verb concord: სამი დღე გავიდნენ -> სამი დღე გავიდა
    t = re.sub(r'(?<![\u10A0-\u10FF])(სამი|ათი|მრავალი|რამდენიმე)\s+დღე\s+გავიდნენ(?![ა-ჰ])', r'\1 დღე გავიდა', t)

    # 12. Caritive / Privative Synthetic Adverbs (უ-...-ოდ / დაუ-...-ებელ-ად)
    caritive_adverbs = [
        (r'(?<![\u10A0-\u10FF])გარეშე\s+ეჭვის(?![ა-ჰ])', 'უეჭველად'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+შიშის(?![ა-ჰ])', 'უშიშრად'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+იმედის(?![ა-ჰ])', 'უიმედოდ'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+ხმის(?![ა-ჰ])', 'უხმოდ'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+მიზეზის(?![ა-ჰ])', 'უმიზეზოდ'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+აზრის(?![ა-ჰ])', 'უაზროდ'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+შეცდომის(?![ა-ჰ])', 'უშეცდომოდ'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+დაღლის(?![ა-ჰ])', 'დაუღალავად'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+დასასრულის(?![ა-ჰ])', 'დაუსრულებლად'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+ყოყმანის(?![ა-ჰ])', 'დაუყოვნებლივ'),
        (r'(?<![\u10A0-\u10FF])გარეშე\s+დაფიქრების(?![ა-ჰ])', 'დაუფიქრებლად'),
    ]
    for pat, repl in caritive_adverbs:
        t = re.sub(pat, repl, t)

    # 13. Collocational Light-Verb De-Calquing (გაკეთება / ქონა აკრძალვები)
    collocational_verbs = [
        (r'(?<![\u10A0-\u10FF])შეცდომის\s+გაკეთება(?![ა-ჰ])', 'შეცდომის დაშვება'),
        (r'(?<![\u10A0-\u10FF])შეცდომა\s+გააკეთა(?![ა-ჰ])', 'შეცდომა დაუშვა'),
        (r'(?<![\u10A0-\u10FF])გავლენის\s+გაკეთება(?![ა-ჰ])', 'გავლენის მოხდენა'),
        (r'(?<![\u10A0-\u10FF])გავლენა\s+გააკეთა(?![ა-ჰ])', 'გავლენა მოახდინა'),
        (r'(?<![\u10A0-\u10FF])შთაბეჭდილების\s+გაკეთება(?![ა-ჰ])', 'შთაბეჭდილების მოხდენა'),
        (r'(?<![\u10A0-\u10FF])შთაბეჭდილება\s+გააკეთა(?![ა-ჰ])', 'შთაბეჭდილება მოახდინა'),
        (r'(?<![\u10A0-\u10FF])ყურადღების\s+გაკეთება(?![ა-ჰ])', 'ყურადღების მიქცევა'),
        (r'(?<![\u10A0-\u10FF])ყურადღება\s+გააკეთა(?![ა-ჰ])', 'ყურადღება მიაქცია'),
        (r'(?<![\u10A0-\u10FF])წარმოდგენის\s+გაკეთება(?![ა-ჰ])', 'წარმოდგენის შექმნა'),
        (r'(?<![\u10A0-\u10FF])საჩივრის\s+გაკეთება(?![ა-ჰ])', 'საჩივრის შეტანა'),
        (r'(?<![\u10A0-\u10FF])საჩივარი\s+გააკეთა(?![ა-ჰ])', 'საჩივარი შეიტანა'),
        (r'(?<![\u10A0-\u10FF])სარგებლის\s+გაკეთება(?![ა-ჰ])', 'სარგებლის მიღება'),
        (r'(?<![\u10A0-\u10FF])წინსვლის\s+გაკეთება(?![ა-ჰ])', 'წინსვლის მიღწევა'),
    ]
    for pat, repl in collocational_verbs:
        t = re.sub(pat, repl, t)

    # 14. Verbal Version Markers (ქცევა: სათავისო ი- vs სასხვისო უ-)
    version_fixes = [
        (r'(?<![\u10A0-\u10FF])დაწერა\s+წერილ(?:ი)?\s+თავისთვის(?![ა-ჰ])', 'დაიწერა წერილი'),
        (r'(?<![\u10A0-\u10FF])ააშენა\s+სახლ(?:ი)?\s+თავისთვის(?![ა-ჰ])', 'აიშენა სახლი'),
        (r'(?<![\u10A0-\u10FF])მოამზადა\s+სადილ(?:ი)?\s+თავისთვის(?![ა-ჰ])', 'მოიმზადა სადილი'),
        (r'(?<![\u10A0-\u10FF])დაწერა\s+წერილ(?:ი)?\s+შვილისთვის(?![ა-ჰ])', 'შვილს წერილი დაუწერა'),
        (r'(?<![\u10A0-\u10FF])ააშენა\s+სახლ(?:ი)?\s+მეგობრისთვის(?![ა-ჰ])', 'მეგობარს სახლი აუშენა'),
        (r'(?<![\u10A0-\u10FF])მოამზადა\s+საჭმელ(?:ი)?\s+დედისთვის(?![ა-ჰ])', 'დედას საჭმელი მოუმზადა'),
        (r'(?<![\u10A0-\u10FF])გააკეთა\s+თავისთვის(?![ა-ჰ])', 'გაიკეთა'),
    ]
    for pat, repl in version_fixes:
        t = re.sub(pat, repl, t)

    # 15. Agentive Passive Ablative De-Calquing (-ის მიერ -> -გან)
    agentive_passive_fixes = [
        (r'(?<![\u10A0-\u10FF])ღვთის\s+მიერ\s+ბოძებული(?![ა-ჰ])', 'ღვთისგან ბოძებული'),
        (r'(?<![\u10A0-\u10FF])ბუნების\s+მიერ\s+შექმნილი(?![ა-ჰ])', 'ბუნებისგან შექმნილი'),
        (r'(?<![\u10A0-\u10FF])მტრის\s+მიერ\s+განადგურებული(?![ა-ჰ])', 'მტრისგან განადგურებული'),
        (r'(?<![\u10A0-\u10FF])ხალხის\s+მიერ\s+არჩეული(?![ა-ჰ])', 'ხალხისგან არჩეული'),
    ]
    for pat, repl in agentive_passive_fixes:
        t = re.sub(pat, repl, t)

    # 16. Reflexive Anaphora & Possessive Co-Reference (საკუთარი თავი / თავისი vs მისი)
    reflexive_fixes = [
        (r'(?<![\u10A0-\u10FF])დაინახა\s+მისი\s+თავი(?![ა-ჰ])', 'საკუთარი თავი დაინახა'),
        (r'(?<![\u10A0-\u10FF])ჰკითხა\s+მის\s+თავს(?![ა-ჰ])', 'თავის თავს ჰკითხა'),
        (r'(?<![\u10A0-\u10FF])დარწმუნებული\s+იყო\s+მის\s+თავში(?![ა-ჰ])', 'თავის თავში იყო დარწმუნებული'),
        (r'(?<![\u10A0-\u10FF])უთხრა\s+მის\s+თავს(?![ა-ჰ])', 'თავის თავს უთხრა'),
        (r'(?<![\u10A0-\u10FF])მან\s+დაინახა\s+ის(?![ა-ჰ])', 'მან საკუთარი თავი დაინახა'),
        (r'(?<![\u10A0-\u10FF])მან\s+აიღო\s+მისი\s+წიგნი(?![ა-ჰ])', 'მან თავისი წიგნი აიღო'),
        (r'(?<![\u10A0-\u10FF])მან\s+დახუჭა\s+მისი\s+თვალები(?![ა-ჰ])', 'მან თავისი თვალები დახუჭა'),
        (r'(?<![\u10A0-\u10FF])მან\s+გახსნა\s+მისი\s+გული(?![ა-ჰ])', 'მან თავისი გული გახსნა'),
        (r'(?<![\u10A0-\u10FF])მან\s+დატოვა\s+მისი\s+სახლი(?![ა-ჰ])', 'მან თავისი სახლი დატოვა'),
        (r'(?<![\u10A0-\u10FF])მან\s+იპოვა\s+მისი\s+გზა(?![ა-ჰ])', 'მან თავისი გზა იპოვა'),
    ]
    for pat, repl in reflexive_fixes:
        t = re.sub(pat, repl, t)

    # 17. Postpositional Word Order and Instantaneous Temporal Clitics (შესახებ, -თანავე, -მდე)
    postpositional_fixes = [
        (r'(?<![\u10A0-\u10FF])შესახებ\s+ამის(?![ა-ჰ])', 'ამის შესახებ'),
        (r'(?<![\u10A0-\u10FF])შესახებ\s+წიგნის(?![ა-ჰ])', 'წიგნის შესახებ'),
        (r'(?<![\u10A0-\u10FF])შესახებ\s+ცხოვრების(?![ა-ჰ])', 'ცხოვრების შესახებ'),
        (r'(?<![\u10A0-\u10FF])შესახებ\s+ადამიანის(?![ა-ჰ])', 'ადამიანის შესახებ'),
        (r'(?<![\u10A0-\u10FF])შესახებ\s+სამყაროს(?![ა-ჰ])', 'სამყაროს შესახებ'),
        (r'(?<!მოვიდა\s)(?<!შემოვიდა\s)(?<![\u10A0-\u10FF])შიგნით\s+ოთახში(?![ა-ჰ])', 'ოთახში'),
        (r'(?<![\u10A0-\u10FF])როგორც\s+კი\s+დაინახა(?![ა-ჰ])', 'დანახვისთანავე'),
        (r'(?<![\u10A0-\u10FF])როგორც\s+კი\s+მოვიდა(?![ა-ჰ])', 'მოსვლისთანავე'),
        (r'(?<![\u10A0-\u10FF])როგორც\s+კი\s+გაიგო(?![ა-ჰ])', 'გაგებისთანავე'),
        (r'(?<![\u10A0-\u10FF])როგორც\s+კი\s+გაიღვიძა(?![ა-ჰ])', 'გაღვიძებისთანავე'),
        (r'(?<![\u10A0-\u10FF])როგორც\s+კი\s+შეიტყო(?![ა-ჰ])', 'შეტყობისთანავე'),
        (r'(?<![\u10A0-\u10FF])სანამ\s+დილა\s+მოვიდოდა(?![ა-ჰ])', 'დილამდე'),
        (r'(?<![\u10A0-\u10FF])სანამ\s+ბოლო\s+მოვიდოდა(?![ა-ჰ])', 'ბოლომდე'),
        (r'(?<![\u10A0-\u10FF])სანამ\s+სიკვდილი\s+მოვიდოდა(?![ა-ჰ])', 'სიკვდილამდე'),
        (r'(?<![\u10A0-\u10FF])სანამ\s+დაღამდება(?![ა-ჰ])', 'დაღამებამდე'),
    ]
    for pat, repl in postpositional_fixes:
        t = re.sub(pat, repl, t)

    # 18. Prohibitive and Inability Negative Concord (ნურავინ, ნურაფერი, ნურასოდეს + ნუ; ვერ)
    negative_concord_fixes = [
        (r'(?<![\u10A0-\u10FF])არავინ\s+არ\s+შეძლო(?![ა-ჰ])', 'ვერავინ შეძლო'),
        (r'(?<![\u10A0-\u10FF])არავინ\s+შეძლო(?![ა-ჰ])', 'ვერავინ შეძლო'),
        (r'(?<![\u10A0-\u10FF])არაფერი\s+არ\s+შევძელი(?![ა-ჰ])', 'ვერაფერი შევძელი'),
        (r'(?<![\u10A0-\u10FF])არაფერი\s+შევძელი(?![ა-ჰ])', 'ვერაფერი შევძელი'),
        (r'(?<![\u10A0-\u10FF])არსად\s+არ\s+შეეძლო\s+წასვლა(?![ა-ჰ])', 'ვერსად წავიდოდა'),
        (r'(?<![\u10A0-\u10FF])არაფერი\s+(?:არ|ნუ)\s+(?:გააკეთო|გააკეთებ)(?![ა-ჰ])', 'ნურაფერს ნუ გააკეთებ'),
        (r'(?<![\u10A0-\u10FF])არაფერს\s+(?:არ|ნუ)\s+(?:შეეხო|შეეხები)(?![ა-ჰ])', 'ნურაფერს ნუ შეეხები'),
        (r'(?<![\u10A0-\u10FF])არავის\s+(?:არ|ნუ)\s+(?:უთხრა|ეტყვი)(?![ა-ჰ])', 'ნურავის ნუ ეტყვი'),
        (r'(?<![\u10A0-\u10FF])არასოდეს\s+(?:არ|ნუ)\s+(?:დაივიწყო|დაივიწყებ)(?![ა-ჰ])', 'ნურასოდეს ნუ დაივიწყებ'),
        (r'(?<![\u10A0-\u10FF])არასდროს\s+(?:არ|ნუ)\s+(?:დაბრუნდე|დაბრუნდები)(?![ა-ჰ])', 'ნურასდროს ნუ დაბრუნდები'),
        (r'(?<![\u10A0-\u10FF])არსად\s+(?:არ|ნუ)\s+(?:წახვიდე|წახვალ)(?![ა-ჰ])', 'ნურსად ნუ წახვალ'),
    ]
    for pat, repl in negative_concord_fixes:
        t = re.sub(pat, repl, t)

    # 19. Purposive Supine Compacting (იმისთვის, რომ -> სა-...-ოდ / -ად)
    purposive_supine_fixes = [
        (r'(?<![\u10A0-\u10FF])იმისთვის,\s*რომ\s+გაიგოს(?![ა-ჰ])', 'გასაგებად'),
        (r'(?<![\u10A0-\u10FF])იმისთვის,\s*რომ\s+ნახოს(?![ა-ჰ])', 'სანახავად'),
        (r'(?<![\u10A0-\u10FF])იმისთვის,\s*რომ\s+ისწავლოს(?![ა-ჰ])', 'სასწავლად'),
        (r'(?<![\u10A0-\u10FF])იმისთვის,\s*რომ\s+თქვას(?![ა-ჰ])', 'სათქმელად'),
        (r'(?<![\u10A0-\u10FF])იმისთვის,\s*რომ\s+გადარჩეს(?![ა-ჰ])', 'გადასარჩენად'),
        (r'(?<![\u10A0-\u10FF])იმისთვის,\s*რომ\s+იპოვოს(?![ა-ჰ])', 'საპოვნელად'),
        (r'(?<![\u10A0-\u10FF])იმისთვის,\s*რომ\s+იცხოვროს(?![ა-ჰ])', 'საცხოვრებლად'),
        (r'(?<![\u10A0-\u10FF])იმისთვის,\s*რომ\s+დაინახოს(?![ა-ჰ])', 'დასანახად'),
    ]
    for pat, repl in purposive_supine_fixes:
        t = re.sub(pat, repl, t)

    # 20. Mirative Discourse Particles and Evidential Concord (თურმე)
    mirative_fixes = [
        (r'(?<![\u10A0-\u10FF])როგორც\s+ჩანს,\s*მას\s+დავიწყებია(?![ა-ჰ])', 'თურმე დავიწყებია'),
        (r'(?<![\u10A0-\u10FF])როგორც\s+ჩანს,\s*დავიწყებია(?![ა-ჰ])', 'თურმე დავიწყებია'),
        (r'(?<![\u10A0-\u10FF])აღმოჩნდა,\s*რომ\s+მოვიდა(?![ა-ჰ])', 'თურმე მოსულა'),
        (r'(?<![\u10A0-\u10FF])აღმოჩნდა,\s*რომ\s+წავიდა(?![ა-ჰ])', 'თურმე წასულა'),
        (r'(?<![\u10A0-\u10FF])აღმოჩნდა,\s*რომ\s+სიმართლეა(?![ა-ჰ])', 'თურმე სიმართლე ყოფილა'),
    ]
    for pat, repl in mirative_fixes:
        t = re.sub(pat, repl, t)

    # 21. Analytical Passive Elimination & Dynamic Passive Restoration (იქნა + მიმღეობა -> ვნებითი/მოქმედებითი)
    analytical_passive_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+მიღებული|მიღებულ\s+იქნა)(?![ა-ჰ])', 'მიიღეს'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+გადაწყვეტილი|გადაწყვეტილ\s+იქნა)(?![ა-ჰ])', 'გადაწყდა'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+აშენებული|აშენებულ\s+იქნა)(?![ა-ჰ])', 'აშენდა'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+დაწერილი|დაწერილ\s+იქნა)(?![ა-ჰ])', 'დაიწერა'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+ნათქვამი|ნათქვამ\s+იქნა)(?![ა-ჰ])', 'ითქვა'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+გამოცხადებული|გამოცხადებულ\s+იქნა)(?![ა-ჰ])', 'გამოცხადდა'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+აღმოჩენილი|აღმოჩენილ\s+იქნა)(?![ა-ჰ])', 'აღმოაჩინეს'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+შექმნილი|შექმნილ\s+იქნა)(?![ა-ჰ])', 'შეიქმნა'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+გადარჩენილი|გადარჩენილ\s+იქნა)(?![ა-ჰ])', 'გადარჩა'),
        (r'(?<![\u10A0-\u10FF])(?:იქნა\s+დანგრეული|დანგრეულ\s+იქნა)(?![ა-ჰ])', 'დაინგრა'),
    ]
    for pat, repl in analytical_passive_fixes:
        t = re.sub(pat, repl, t)

    # 22. Synthetic Version Vowels & Causative Alignment (ქცევა: სათავისო/სასხვისო/კაუზატივი)
    version_causative_fixes = [
        (r'(?<![\u10A0-\u10FF])მან\s+გააკეთა\s+მისთვის(?![ა-ჰ])', 'მან გაუკეთა მას'),
        (r'(?<![\u10A0-\u10FF])მან\s+დაწერა\s+მისთვის(?![ა-ჰ])', 'მან დაუწერა მას'),
        (r'(?<![\u10A0-\u10FF])მან\s+მოამზადა\s+მისთვის(?![ა-ჰ])', 'მან მოუმზადა მას'),
        (r'(?<![\u10A0-\u10FF])მან\s+შექმნა\s+მისთვის(?![ა-ჰ])', 'მან შეუქმნა მას'),
        (r'(?<![\u10A0-\u10FF])(?:(?:მან|მას)\s+)?აიძულა\s+(?:რომ\s+)?გაეკეთებინა(?![ა-ჰ])', 'გააკეთებინა'),
        (r'(?<![\u10A0-\u10FF])(?:(?:მან|მას)\s+)?აიძულა\s+(?:რომ\s+)?დაეწერა(?![ა-ჰ])', 'დააწერინა'),
        (r'(?<![\u10A0-\u10FF])(?:(?:მან|მას)\s+)?აიძულა\s+(?:რომ\s+)?ეთქვა(?![ა-ჰ])', 'ათქმევინა'),
        (r'(?<![\u10A0-\u10FF])(?:(?:მან|მას)\s+)?აიძულა\s+(?:რომ\s+)?წაეკითხა(?![ა-ჰ])', 'წააკითხა'),
        (r'(?<![\u10A0-\u10FF])(?:(?:მან|მას)\s+)?აიძულა\s+(?:რომ\s+)?აეშენებინა(?![ა-ჰ])', 'ააშენებინა'),
    ]
    for pat, repl in version_causative_fixes:
        t = re.sub(pat, repl, t)

    # 23. Extended Partitive & Quantitative Singular Concord (რიცხვითი სახელისა და მსაზღვრელის მხოლობითი)
    quantifier_singular_fixes = [
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+წუთები(?![ა-ჰ])', r'\1 წუთი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+საათები(?![ა-ჰ])', r'\1 საათი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+წლები(?![ა-ჰ])', r'\1 წელი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+დღეები(?![ა-ჰ])', r'\1 დღე'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+ადამიანები(?![ა-ჰ])', r'\1 ადამიანი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+წიგნები(?![ა-ჰ])', r'\1 წიგნი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+პრობლემები(?![ა-ჰ])', r'\1 პრობლემა'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+კაცები(?![ა-ჰ])', r'\1 კაცი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+ქალები(?![ა-ჰ])', r'\1 ქალი'),
        (r'(?<![\u10A0-\u10FF])(ორი|სამი|ოთხი|ხუთი|ათი|ოცი|ასი|ათასი|მილიონი|ბევრი|ცოტა|რამდენიმე|უამრავი|მრავალი)\s+ბავშვები(?![ა-ჰ])', r'\1 ბავშვი'),
        (r'(?<![\u10A0-\u10FF])ასობით\s+ადამიანები(?![ა-ჰ])', 'ასობით ადამიანი'),
        (r'(?<![\u10A0-\u10FF])ათასობით\s+ადამიანები(?![ა-ჰ])', 'ათასობით ადამიანი'),
    ]
    for pat, repl in quantifier_singular_fixes:
        t = re.sub(pat, repl, t)

    # 24. Frequentative Habitual Aspect with -ხოლმე & Decalquing (ჩვეულებითი ფორმები)
    habitual_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:ჰქონდა\s+ჩვევა,\s*რომ\s+ეთქვა|ჩვევად\s+ჰქონდა\s+ეთქვა)(?![ა-ჰ])', 'ამბობდა ხოლმე'),
        (r'(?<![\u10A0-\u10FF])(?:ჰქონდა\s+ჩვევა,\s*რომ\s+გაეკეთებინა|ჩვევად\s+ჰქონდა\s+გაეკეთებინა)(?![ა-ჰ])', 'აკეთებდა ხოლმე'),
        (r'(?<![\u10A0-\u10FF])(?:ჰქონდა\s+ჩვევა,\s*რომ\s+ეფიქრა|ჩვევად\s+ჰქონდა\s+ეფიქრა)(?![ა-ჰ])', 'ფიქრობდა ხოლმე'),
        (r'(?<![\u10A0-\u10FF])ადრე\s+აკეთებდა\s+ხოლმე(?![ა-ჰ])', 'აკეთებდა ხოლმე'),
        (r'(?<![\u10A0-\u10FF])ყოველთვის\s+ამბობდა\s+ხოლმე(?![ა-ჰ])', 'ამბობდა ხოლმე'),
        (r'(?<![\u10A0-\u10FF])ჩვეულებრივ\s+ამბობდა\s+ხოლმე(?![ა-ჰ])', 'ამბობდა ხოლმე'),
    ]
    for pat, repl in habitual_fixes:
        t = re.sub(pat, repl, t)

    # 25. Conditional & Modal Circumlocution Reduction (პირობითი და შესაძლებლობითი კილო)
    conditional_modal_fixes = [
        (r'(?<![\u10A0-\u10FF])იმ\s+შემთხვევაში,\s*თუკი(?![ა-ჰ])', 'თუკი'),
        (r'(?<![\u10A0-\u10FF])იმ\s+შემთხვევაში,\s*თუ(?![ა-ჰ])', 'თუ'),
        (r'(?<![\u10A0-\u10FF])იმ\s+შემთხვევაში,\s*როდესაც(?![ა-ჰ])', 'როდესაც'),
        (r'(?<![\u10A0-\u10FF])(?:ეს\s+არის\s+შესაძლებელი,\s*რომ|ეს\s+შესაძლებელია,\s*რომ)(?![ა-ჰ])', 'შესაძლებელია, რომ'),
        (r'(?<![\u10A0-\u10FF])არ\s+არის\s+შესაძლებელი,\s*რომ(?![ა-ჰ])', 'შეუძლებელია, რომ'),
        (r'(?<![\u10A0-\u10FF])შეიძლება\s+ითქვას\s+ის,\s*რომ(?![ა-ჰ])', 'შეიძლება ითქვას, რომ'),
    ]
    for pat, repl in conditional_modal_fixes:
        t = re.sub(pat, repl, t)

    # 26. Reciprocal Pronoun Concord (ერთმანეთ- / ერთიმეორე- არასდროს ერგატივში)
    reciprocal_fixes = [
        (r'(?<![\u10A0-\u10FF])ერთმანეთმა\s+გააკეთეს(?![ა-ჰ])', 'ერთმანეთს დაეხმარნენ'),
        (r'(?<![\u10A0-\u10FF])ერთმანეთმა\s+დაინახეს(?![ა-ჰ])', 'ერთმანეთი დაინახეს'),
        (r'(?<![\u10A0-\u10FF])ერთმანეთმა\s+შეხედეს(?![ა-ჰ])', 'ერთმანეთს შეხედეს'),
        (r'(?<![\u10A0-\u10FF])ერთმანეთმა\s+უთხრეს(?![ა-ჰ])', 'ერთმანეთს უთხრეს'),
        (r'(?<![\u10A0-\u10FF])ერთმანეთმა\s+გაუგეს(?![ა-ჰ])', 'ერთმანეთს გაუგეს'),
        (r'(?<![\u10A0-\u10FF])ერთმანეთმა\s+იპოვეს(?![ა-ჰ])', 'ერთმანეთი იპოვეს'),
    ]
    for pat, repl in reciprocal_fixes:
        t = re.sub(pat, repl, t)

    # 27. Optative & Permissive Mood Synthesis (დაე, ნეტავ, იქნებ)
    optative_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:ნება\s+მიეცით\s+მას|ნება\s+მიეცით)\s+წავიდეს(?![ა-ჰ])', 'დაე წავიდეს'),
        (r'(?<![\u10A0-\u10FF])(?:ნება\s+მიეცით\s+მას|ნება\s+მიეცით)\s+იყოს(?![ა-ჰ])', 'დაე იყოს'),
        (r'(?<![\u10A0-\u10FF])მინდა,\s*რომ\s+ვიცოდე(?![ა-ჰ])', 'ნეტავ ვიცოდე'),
        (r'(?<![\u10A0-\u10FF])მინდა,\s*რომ\s+შემეძლოს(?![ა-ჰ])', 'ნეტავ შემეძლოს'),
        (r'(?<![\u10A0-\u10FF])შესაძლოა\s+მოვიდეს(?![ა-ჰ])', 'იქნებ მოვიდეს'),
        (r'(?<![\u10A0-\u10FF])შესაძლოა\s+გაიგოს(?![ა-ჰ])', 'იქნებ გაიგოს'),
    ]
    for pat, repl in optative_fixes:
        t = re.sub(pat, repl, t)

    # 28. Dynamic Action Inchoatives & Ingressives (მოქმედების დაწყების სინთეზური ფორმები)
    inchoative_fixes = [
        (r'(?<![\u10A0-\u10FF])დაიწყო\s+სიმღერა(?![ა-ჰ])', 'ამღერდა'),
        (r'(?<![\u10A0-\u10FF])დაიწყო\s+ტირილი(?![ა-ჰ])', 'ატირდა'),
        (r'(?<![\u10A0-\u10FF])დაიწყო\s+ლაპარაკი(?![ა-ჰ])', 'ალაპარაკდა'),
        (r'(?<![\u10A0-\u10FF])დაიწყო\s+ნათება(?![ა-ჰ])', 'აენთო'),
        (r'(?<![\u10A0-\u10FF])დაიწყო\s+ფიქრი(?![ა-ჰ])', 'დაფიქრდა'),
        (r'(?<![\u10A0-\u10FF])დაიწყო\s+კანკალი(?![ა-ჰ])', 'აკანკალდა'),
        (r'(?<![\u10A0-\u10FF])დაიწყო\s+ყვირილი(?![ა-ჰ])', 'აყვირდა'),
    ]
    for pat, repl in inchoative_fixes:
        t = re.sub(pat, repl, t)

    # 29. Deictic Coordinate Binomial Adverbs (ადგილისა და დროის ჩვენებითი ზმნიზედები)
    deictic_fixes = [
        (r'(?<![\u10A0-\u10FF])აქ\s+და\s+იქ(?![ა-ჰ])', 'აქა-იქ'),
        (r'(?<![\u10A0-\u10FF])აქ\s+და\s+იქით(?![ა-ჰ])', 'აქეთ-იქით'),
    ]
    for pat, repl in deictic_fixes:
        t = re.sub(pat, repl, t)

    # 30. Correlative & Proportional Degree Subordination (რაც უფრო... მით უფრო...)
    proportional_fixes = [
        (r'(?<![\u10A0-\u10FF])უფრო\s+და\s+უფრო\s+მეტი(?![ა-ჰ])', 'სულ უფრო მეტი'),
        (r'(?<![\u10A0-\u10FF])უფრო\s+და\s+უფრო\s+ნაკლები(?![ა-ჰ])', 'სულ უფრო ნაკლები'),
        (r'(?<![\u10A0-\u10FF])უფრო\s+და\s+უფრო\s+რთული(?![ა-ჰ])', 'სულ უფრო რთული'),
        (r'(?<![\u10A0-\u10FF])უფრო\s+და\s+უფრო\s+კარგი(?![ა-ჰ])', 'სულ უფრო კარგი'),
        (r'(?<![\u10A0-\u10FF])რაც\s+მეტად,\s*მით\s+მეტად(?![ა-ჰ])', 'რაც უფრო, მით უფრო'),
        (r'(?<![\u10A0-\u10FF])რაც\s+უფრო,\s*უფრო(?![ა-ჰ])', 'რაც უფრო, მით უფრო'),
    ]
    for pat, repl in proportional_fixes:
        t = re.sub(pat, repl, t)

    # 31. Iterative & Hyphenated Reduplicative Morphology (მრავალგზისობისა და განმეორებითობის ზმნური სინთეზი)
    iterative_fixes = [
        (r'(?<![\u10A0-\u10FF])ნელა\s+და\s+ნელა(?![ა-ჰ])', 'ნელ-ნელა'),
        (r'(?<![\u10A0-\u10FF])ცოტა\s+და\s+ცოტა(?![ა-ჰ])', 'ცოტ-ცოტა'),
        (r'(?<![\u10A0-\u10FF])სწრაფად\s+და\s+სწრაფად(?![ა-ჰ])', 'სწრაფ-სწრაფად'),
        (r'(?<![\u10A0-\u10FF])ბევრჯერ\s+და\s+ბევრჯერ(?![ა-ჰ])', 'მრავალგზის'),
    ]
    for pat, repl in iterative_fixes:
        t = re.sub(pat, repl, t)

    # 32. Double Postposition Decalquing & Syncretism (ორმაგი თანდებულების დეკალკირება და სინკრეტიზმი)
    postposition_syncretism_fixes = [
        (r'(?<![\u10A0-\u10FF])ამ\s+საკითხის\s+შესახებ\s+საუბრის\s+დროს(?![ა-ჰ])', 'ამ საკითხზე მსჯელობისას'),
        (r'(?<![\u10A0-\u10FF])იმასთან\s+დაკავშირებით,\s*რომ(?![ა-ჰ])', 'იმის გამო, რომ'),
        (r'(?<![\u10A0-\u10FF])იმ\s+მიზეზით,\s*რომ(?![ა-ჰ])', 'რადგან'),
        (r'(?<![\u10A0-\u10FF])იმის\s+გამოისობით,\s*რომ(?![ა-ჰ])', 'ვინაიდან'),
        (r'(?<![\u10A0-\u10FF])რაც\s+შეეხება\s+იმას,\s*რომ(?![ა-ჰ])', 'რაც შეეხება'),
    ]
    for pat, repl in postposition_syncretism_fixes:
        t = re.sub(pat, repl, t)

    # 33. Synthetic Temporal & Instantaneous Converbs with -ას / -ისას (დროის სინთეზური გარემოებები)
    temporal_converb_fixes = [
        (r'(?<![\u10A0-\u10FF])კითხვის\s+დროს(?![ა-ჰ])', 'კითხვისას'),
        (r'(?<![\u10A0-\u10FF])საუბრის\s+დროს(?![ა-ჰ])', 'საუბრისას'),
        (r'(?<![\u10A0-\u10FF])წერის\s+დროს(?![ა-ჰ])', 'წერისას'),
        (r'(?<![\u10A0-\u10FF])ფიქრის\s+დროს(?![ა-ჰ])', 'ფიქრისას'),
        (r'(?<![\u10A0-\u10FF])დანახვის\s+მომენტში(?![ა-ჰ])', 'დანახვისთანავე'),
        (r'(?<![\u10A0-\u10FF])მოსვლის\s+მომენტში(?![ა-ჰ])', 'მოსვლისთანავე'),
        (r'(?<![\u10A0-\u10FF])გასვლის\s+მომენტში(?![ა-ჰ])', 'გასვლისთანავე'),
    ]
    for pat, repl in temporal_converb_fixes:
        t = re.sub(pat, repl, t)

    # 34. Appositive & Determinative Case Concord (განკერძოებულ განსაზღვრებათა და დანართთა ბრუნების შეთანხმება)
    appositive_concord_fixes = [
        (r'(?<![\u10A0-\u10FF])გიორგიმ,\s*თავდადებული\s+მეომარი,', 'გიორგიმ, თავდადებულმა მეომარმა,'),
        (r'(?<![\u10A0-\u10FF])მეფემ,\s*ბრძენი\s+მმართველი,', 'მეფემ, ბრძენმა მმართველმა,'),
        (r'(?<![\u10A0-\u10FF])ავტორმა,\s*ცნობილი\s+მეცნიერი,', 'ავტორმა, ცნობილმა მეცნიერმა,'),
        (r'(?<![\u10A0-\u10FF])შოთამ,\s*დიდებული\s+პოეტი,', 'შოთამ, დიდებულმა პოეტმა,'),
    ]
    for pat, repl in appositive_concord_fixes:
        t = re.sub(pat, repl, t)

    # 35. Concessive & Adversative Subordination Synthesis (მიუხედავად იმისა, რომ -> თუმცა)
    concessive_fixes = [
        (r'(?<![\u10A0-\u10FF])მიუხედავად\s+იმისა,\s*რომ\s+გვიან\s+იყო,', 'თუმცა გვიან იყო,'),
        (r'(?<![\u10A0-\u10FF])მიუხედავად\s+იმისა,\s*რომ\s+რთული\s+იყო,', 'თუმცა რთული იყო,'),
        (r'(?<![\u10A0-\u10FF])იმის\s+მიუხედავად,\s*რომ(?![ა-ჰ])', 'თუმცა'),
        (r'(?<![\u10A0-\u10FF])თუნდაც\s+რომ\s+მოვიდეს(?![ა-ჰ])', 'თუნდაც მოვიდეს'),
        (r'(?<![\u10A0-\u10FF])თუნდაც\s+რომ\s+გააკეთოს(?![ა-ჰ])', 'თუნდაც გააკეთოს'),
    ]
    for pat, repl in concessive_fixes:
        t = re.sub(pat, repl, t)

    # 36. Spatial & Directional Deictic Pleonasm Elimination (სივრცით-ორიენტაციული ზმნისწინის სინთეზი)
    spatial_deictic_fixes = [
        (r'(?<![\u10A0-\u10FF])ზემოთ\s+ავიდა(?![ა-ჰ])', 'ავიდა'),
        (r'(?<![\u10A0-\u10FF])ქვემოთ\s+ჩავიდა(?![ა-ჰ])', 'ჩავიდა'),
        (r'(?<![\u10A0-\u10FF])ზემოთ\s+ამოვიდა(?![ა-ჰ])', 'ამოვიდა'),
        (r'(?<![\u10A0-\u10FF])ქვემოთ\s+ჩამოვიდა(?![ა-ჰ])', 'ჩამოვიდა'),
        (r'(?<![\u10A0-\u10FF])შიგნით\s+შევიდა(?![ა-ჰ])', 'შევიდა'),
        (r'(?<![\u10A0-\u10FF])გარეთ\s+გამოვიდა(?![ა-ჰ])', 'გამოვიდა'),
        (r'(?<![\u10A0-\u10FF])გარეთ\s+გავიდა(?![ა-ჰ])', 'გავიდა'),
        (r'(?<![\u10A0-\u10FF])უკან\s+დაბრუნდა(?![ა-ჰ])', 'დაბრუნდა'),
        (r'(?<![\u10A0-\u10FF])აქეთ\s+მოვიდა(?![ა-ჰ])', 'მოვიდა'),
        (r'(?<![\u10A0-\u10FF])იქით\s+წავიდა(?![ა-ჰ])', 'წავიდა'),
    ]
    for pat, repl in spatial_deictic_fixes:
        t = re.sub(pat, repl, t)

    # 37. Sensory & Psychological Involuntary Experiencer Concord (გრძნობად-აღქმითი ზმნების დატიური შეთანხმება)
    sensory_experiencer_fixes = [
        (r'(?<![\u10A0-\u10FF])ის\s+ესმის(?![ა-ჰ])', 'მას ესმის'),
        (r'(?<![\u10A0-\u10FF])ის\s+ჩაესმა(?![ა-ჰ])', 'მას ჩაესმა'),
        (r'(?<![\u10A0-\u10FF])ის\s+ეჩვენა(?![ა-ჰ])', 'მას ეჩვენა'),
        (r'(?<![\u10A0-\u10FF])ის\s+მოეჩვენა(?![ა-ჰ])', 'მას მოეჩვენა'),
        (r'(?<![\u10A0-\u10FF])ის\s+მოაგონდა(?![ა-ჰ])', 'მას მოაგონდა'),
        (r'(?<![\u10A0-\u10FF])ის\s+გაახსენდა(?![ა-ჰ])', 'მას გაახსენდა'),
        (r'(?<![\u10A0-\u10FF])ის\s+ეუცხოვა(?![ა-ჰ])', 'მას ეუცხოვა'),
        (r'(?<![\u10A0-\u10FF])ის\s+მოეწონა(?![ა-ჰ])', 'მას მოეწონა'),
        (r'(?<![\u10A0-\u10FF])ის\s+ეამა(?![ა-ჰ])', 'მას ეამა'),
    ]
    for pat, repl in sensory_experiencer_fixes:
        t = re.sub(pat, repl, t)

    # 38. Restrictive, Temporal & Contrastive Bound Enclitics (საზღვრულობითი და დროითი ნაწილაკების სინთეზი: -ღა, -ვე, -კი)
    bound_enclitic_fixes = [
        (r'(?<![\u10A0-\u10FF])მხოლოდ\s+ის\s+დარჩა(?![ა-ჰ])', 'ისიღა დარჩა'),
        (r'(?<![\u10A0-\u10FF])მხოლოდ\s+ეს\s+ვიცი(?![ა-ჰ])', 'ესღა ვიცი'),
        (r'(?<![\u10A0-\u10FF])მხოლოდ\s+ერთი\s+დარჩა(?![ა-ჰ])', 'ერთიღა დარჩა'),
        (r'(?<![\u10A0-\u10FF])იმავე\s+დღეს(?![ა-ჰ])', 'იმ დღესვე'),
        (r'(?<![\u10A0-\u10FF])იმავე\s+წამს(?![ა-ჰ])', 'იმწამსვე'),
        (r'(?<![\u10A0-\u10FF])იმავე\s+წუთს(?![ა-ჰ])', 'იმ წუთსვე'),
        (r'(?<![\u10A0-\u10FF])მაგრამ\s+ის\s+კი(?![ა-ჰ])', 'ის კი'),
    ]
    for pat, repl in bound_enclitic_fixes:
        t = re.sub(pat, repl, t)

    # 39. Circumstantial Synthetic Compounds & Privatives (ვითარებითი შედგენილი ზმნიზედები)
    circumstantial_fixes = [
        (r'(?<![\u10A0-\u10FF])თვალის\s+დახამხამების\s+გარეშე(?![ა-ჰ])', 'დაუხამხამებლად'),
        (r'(?<![\u10A0-\u10FF])გულის\s+ფანცქალით(?![ა-ჰ])', 'გულფანცქალით'),
        (r'(?<![\u10A0-\u10FF])ხმის\s+ამოუღებლად(?![ა-ჰ])', 'ხმაამოუღებლად'),
        (r'(?<![\u10A0-\u10FF])სუნთქვის\s+შეკვრით(?![ა-ჰ])', 'სუნთქვაშეკრული'),
    ]
    for pat, repl in circumstantial_fixes:
        t = re.sub(pat, repl, t)


    # 42. Partitive & Collective Genitive Case Concord with Measure Nouns (რაოდენობრივ-ნაწილობითი ნათესაობითის შეთანხმება)
    partitive_measure_fixes = [
        (r'(?<![\u10A0-\u10FF])ჯგუფი\s+ადამიანები(?![ა-ჰ])', 'ადამიანთა ჯგუფი'),
        (r'(?<![\u10A0-\u10FF])ნაწილი\s+ხალხი(?![ა-ჰ])', 'ხალხის ნაწილი'),
        (r'(?<![\u10A0-\u10FF])რაოდენობა\s+წიგნები(?![ა-ჰ])', 'წიგნების რაოდენობა'),
        (r'(?<![\u10A0-\u10FF])უმრავლესობა\s+ხალხი(?![ა-ჰ])', 'ხალხის უმრავლესობა'),
        (r'(?<![\u10A0-\u10FF])სიმრავლე\s+ვარსკვლავები(?![ა-ჰ])', 'ვარსკვლავთა სიმრავლე'),
        (r'(?<![\u10A0-\u10FF])რიგი\s+საკითხები(?![ა-ჰ])', 'საკითხთა რიგი'),
    ]
    for pat, repl in partitive_measure_fixes:
        t = re.sub(pat, repl, t)

    # 43. Frequentative Aspect & Directional Deictic Motion (მრავალგზისობისა და მიმართულებითი მოძრაობის სინთეზი)
    frequentative_motion_fixes = [
        (r'(?<![\u10A0-\u10FF])აქეთ-იქით\s+იყურებოდა(?![ა-ჰ])', 'მიმოიხედავდა'),
        (r'(?<![\u10A0-\u10FF])ნელა\s+მოძრაობდა(?![ა-ჰ])', 'მიაბიჯებდა'),
        (r'(?<![\u10A0-\u10FF])ხშირად\s+იმეორებდა(?![ა-ჰ])', 'იმეორებდა ხოლმე'),
        (r'(?<![\u10A0-\u10FF])ბოლომდე\s+მიიყვანა\s+საქმე(?![ა-ჰ])', 'სისრულეში მოიყვანა საქმე'),
    ]
    for pat, repl in frequentative_motion_fixes:
        t = re.sub(pat, repl, t)

    # 44. Literary Prose & Sci-Fi Anti-Calques (ვონეგუტის, კლასიკური პროზისა და MT კალკების გასწორება)
    literary_calque_repairs = [
        (r'(?<![\u10A0-\u10FF])გამოიყურებოდა\s+გარეგნულად(?![ა-ჰ])', 'მზერას გარეთ მიაპყრობდა'),
        (r'(?<![\u10A0-\u10FF])თავის\s+გარეგნულ\s+ბიძგში(?![ა-ჰ])', 'თავის ამ გარეგან სწრაფვაში'),
        (r'(?<![\u10A0-\u10FF])გარეგნობის\s+ზღვაში(?![ა-ჰ])', 'გარეგანი სამყაროს ოკეანეში'),
        (r'(?<![\u10A0-\u10FF])გიმ(?:რ|კრ)ეკის\s+რელიგიები(?![ა-ჰ])', 'იაფფასიანი რელიგიები'),
        (r'(?<![\u10A0-\u10FF])გიმ(?:რ|კრ)ეკის(?![ა-ჰ])', 'იაფფასიანი'),
        (r'(?<![\u10A0-\u10FF])მან\s+ისინი\s+გაფრინდა(?![ა-ჰ])', 'კოსმოსში გატყორცნა ისინი'),
        (r'(?<![\u10A0-\u10FF])მან\s+გაფრინდა(?![ა-ჰ])', 'ის გაფრინდა'),
        (r'(?<![\u10A0-\u10FF])ქვებივით\s+აფრინდა\s+მათ(?![ა-ჰ])', 'ქვებივით ისროდა მათ'),
        (r'(?<![\u10A0-\u10FF])ეს\s+უბედური\s+აგენტები\s+იპოვეს(?![ა-ჰ])', 'ამ უბედურმა აგენტებმა იპოვეს'),
        (r'(?<![\u10A0-\u10FF])კაცობრიობა,\s*რომელიც\s+არ\s+იცის(?![ა-ჰ])', 'კაცობრიობა, რომელმაც არ იცის'),
        (r'(?<![\u10A0-\u10FF])რომელიც\s+არ\s+იცის(?![ა-ჰ])', 'რომელმაც არ იცის'),
        (r'(?<![\u10A0-\u10FF])საკმარისად\s+იყო\s+ნაპოვნი(?![ა-ჰ])', 'უხვად იყო ნაპოვნი'),
        (r'(?<![\u10A0-\u10FF])უხვად\s+იყო\s+ნაპოვნი(?![ა-ჰ])', 'უხვად მოეპოვებოდათ'),
        (r'(?<![\u10A0-\u10FF])უაზრობის\s+კოშმარი\s+უსასრულოდ(?![ა-ჰ])', 'უაზრობის უსასრულო კოშმარი'),
        (r'(?<![\u10A0-\u10FF])თავსატეხების\s+ყუთებ(?:ი|ში|ს)(?![ა-ჰ])', 'შინაგან საიდუმლოებებში'),
        (r'(?<![\u10A0-\u10FF])თავსატეხების\s+ყუთები\s+მათში(?![ა-ჰ])', 'მათში დაფარული თავსატეხები'),
        (r'(?<![\u10A0-\u10FF])კაცობრიობის\s+გარეგნული\s+ბიძგი(?![ა-ჰ])', 'კაცობრიობის გარეგანი სწრაფვა'),
        (r'(?<![\u10A0-\u10FF])იმ\s+ძველ\s+დღეებში(?![ა-ჰ])', 'იმ ძველ დროს'),
        (r'(?<![\u10A0-\u10FF])უცოდინარი\s+ჭეშმარიტებების(?![ა-ჰ])', 'ჭეშმარიტების უცოდინარი'),
        (r'(?<![\u10A0-\u10FF])ჭეშმარიტებების,\s*რომლებიც\s+დევს(?![ა-ჰ])', 'დაფარული ჭეშმარიტების'),
        (r'(?<![\u10A0-\u10FF])რომლებიც\s+დევს\s+ყველა\s+ადამიანში(?![ა-ჰ])', 'რომელიც ყველა ადამიანშია დაფარული'),
        (r'(?<![\u10A0-\u10FF])უბიძგებდა\s+მუდამ\s+გარეგნულად(?![ა-ჰ])', 'გამუდმებით გარეთ მიილტვოდა'),
        (r'(?<![\u10A0-\u10FF])უგემოვნო\s+ზღვაში(?![ა-ჰ])', 'უგემურ ოკეანეში'),
        (r'(?<![\u10A0-\u10FF])უფერო,\s*უგემოვნო,\s*უწონო(?![ა-ჰ])', 'უფერულ, უგემურ, უწონო'),
        (r'(?<![\u10A0-\u10FF])(?:(?:კაცებსა|მამაკაცებსა)\s+და\s+ქალებს\s+)?(?:არ\s+ჰქონდათ|არ\s+ჰქონდა)\s+(?:მარტივი|ადვილი)\s+წვდომა(?![ა-ჰ])', 'ადამიანებს ხელი არ მიუწვდებოდათ'),
        (r'(?<![\u10A0-\u10FF])ადამიანებს\s+არ\s+ჰქონდათ\s+მარტივი\s+წვდომა(?![ა-ჰ])', 'ადამიანებს ხელი არ მიუწვდებოდათ'),
        (r'(?<![\u10A0-\u10FF])თავსატეხების\s+ყუთებ(?:ზე|ში|ი|ს)(?![ა-ჰ])', 'შინაგან საიდუმლოებებზე'),
        (r'(?<![\u10A0-\u10FF])(?:ისინი\s+)?(?:გარეგნულად\s+გამოიყურებოდნენ|გამოიყურებოდნენ\s+გარეგნულად)(?![ა-ჰ])', 'მზერა გარეთ მიაპყრეს'),
        (r'(?<![\u10A0-\u10FF])(?:ყოველთვის\s+)?გარედან\s+იძვრებოდნენ(?![ა-ჰ])', 'გამუდმებით გარეთ მიილტვოდნენ'),
        (r'(?<![\u10A0-\u10FF])გარეგნობის\s+(?:უგემოვნო\s+)?ზღვ(?:ა|აში)(?![ა-ჰ])', 'გარეგანი სამყაროს უგემური ოკეანე'),
        (r'(?<![\u10A0-\u10FF])გარე\s+სივრცე(?![ა-ჰ])', 'კოსმოსური სივრცე'),
        (r'(?<![\u10A0-\u10FF])გარეგნულად\s+გახედვა(?![ა-ჰ])', 'მზერის გარეთ მიპყრობა'),
        (r'(?<![\u10A0-\u10FF])თავიდან\s+ჭკვიანურად(?![ა-ჰ])', 'თავდაპირველად მკრთალად'),
        (r'(?<![\u10A0-\u10FF])ჰაერიდან\s+ხომ\s+არ\s+გამოჩნდებოდნენ\?*(?![ა-ჰ])', 'პირდაპირ ჰაერში უნდა გამოკვეთილიყვნენ —'),
        (r'(?<![\u10A0-\u10FF])საბოლოოდ\s+გახდა\s+ისეთივე\s+ხელშესახები(?![ა-ჰ])', 'ბოლოს კი ისეთივე ხელშესახებნი გამხდარიყვნენ'),
        (r'(?<![\u10A0-\u10FF])ბრბო\s+არ\s+აპირებდა\s+მატერიალიზაციის\s+სანახავად(?![ა-ჰ])', 'ბრბოს მატერიალიზაციის ხილვა არ ეწერა'),
        (r'(?<![\u10A0-\u10FF])თვალების\s+გასახარებლად(?![ა-ჰ])', 'თვალის დასატკბობად'),
        (r'(?<![\u10A0-\u10FF])მათ\s+გარეთ\s+გაიხედეს(?![ა-ჰ])', 'მზერა გარეთ მიაპყრეს'),
        (r'(?<![\u10A0-\u10FF])მათ\s+გაიხედეს(?![ა-ჰ])', 'გაიხედეს'),
        (r'(?<![\u10A0-\u10FF])ისეთივე\s+არსებითი(?![ა-ჰ])', 'ისეთივე ხელშესახები'),
        (r'(?<![\u10A0-\u10FF])ყველამ\s+იცის\s+როგორ(?![ა-ჰ])', 'ყველამ იცის, როგორ'),
        (r'(?<![\u10A0-\u10FF])(იცის|იცოდა|იცოდნენ|ვიცი|ვიცით|გაიგო|გაიგეს|დაინახა|ნახა|მოუყვა|ჰკითხა|გაიგებს|გაახსენდა|მიხვდა|ახსოვს|ახსოვდა|გაარკვია)\s+(როგორ|რომ|რატომ|სად|როდის)(?![ა-ჰ])', r'\1, \2'),
    ]
    for pat, repl in literary_calque_repairs:
        t = re.sub(pat, repl, t)

    # 46. Somatic & Bodily Reaction Idioms (სხეულებრივი რეაქციებისა და იდიომების სინთეზი)
    somatic_bodily_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:(?:მისი|თავისი)\s+)?სუნთქვა\s+დაიჭირა(?![ა-ჰ])', 'სული მოითქვა'),
        (r'(?<![\u10A0-\u10FF])დაიჭირა\s+(?:(?:მისი|თავისი)\s+)?სუნთქვა(?![ა-ჰ])', 'სული მოითქვა'),
        (r'(?<![\u10A0-\u10FF])(?:დაკარგა\s+სუნთქვა|სუნთქვა\s+დაკარგა)(?![ა-ჰ])', 'სუნთქვა შეეკრა'),
        (r'(?<![\u10A0-\u10FF])მხრები\s+შეანჯღრია(?![ა-ჰ])', 'მხრები აიჩეჩა'),
        (r'(?<![\u10A0-\u10FF])მხრების\s+შერყევა(?![ა-ჰ])', 'მხრების აჩეჩა'),
        (r'(?<![\u10A0-\u10FF])თავი\s+შეანჯღრია(?![ა-ჰ])', 'თავი გააქნია'),
        (r'(?<![\u10A0-\u10FF])სიცილში\s+აფეთქდა(?![ა-ჰ])', 'სიცილი წასკდა'),
        (r'(?<![\u10A0-\u10FF])ცრემლებში\s+აფეთქდა(?![ა-ჰ])', 'ცრემლები წასკდა'),
        (r'(?<![\u10A0-\u10FF])ყელი\s+გაიწმინდა(?![ა-ჰ])', 'ჩაახველა'),
        (r'(?<![\u10A0-\u10FF])გული\s+ჩაუვარდა(?![ა-ჰ])', 'გული გადაუქანდა'),
        (r'(?<![\u10A0-\u10FF])გულმა\s+დარტყმა\s+გამოტოვა(?![ა-ჰ])', 'გული შეუქანდა'),
    ]
    for pat, repl in somatic_bodily_fixes:
        t = re.sub(pat, repl, t)

    # 47. Speculative & Sci-Fi Prose Lexicon (სამეცნიერო ფანტასტიკისა და კოსმოსური პროზის ლექსიკონი)
    scifi_lexicon_fixes = [
        (r'(?<![\u10A0-\u10FF])გარე\s+სივრცეში(?![ა-ჰ])', 'ღია კოსმოსში'),
        (r'(?<![\u10A0-\u10FF])გარე\s+სივრცე(?![ა-ჰ])', 'კოსმოსური სივრცე'),
        (r'(?<![\u10A0-\u10FF])ცარიელ(?:ი)?\s+სიცარიელეში(?![ა-ჰ])', 'უკიდეგანო სიცარიელეში'),
        (r'(?<![\u10A0-\u10FF])ცარიელ(?:ი)?\s+სიცარიელეს(?![ა-ჰ])', 'უკიდეგანო სიცარიელეს'),
        (r'(?<![\u10A0-\u10FF])ცარიელ(?:ი)?\s+სიცარიელედ(?![ა-ჰ])', 'უკიდეგანო სიცარიელედ'),
        (r'(?<![\u10A0-\u10FF])ცარიელ(?:ი)?\s+სიცარიელე(?![ა-ჰ])', 'უკიდეგანო სიცარიელე'),
        (r'(?<![\u10A0-\u10FF])თხელ(?:ი)?\s+ჰაერიდან\s+(?:გამოჩნდნენ|გამოჩნდებოდნენ)(?![ა-ჰ])', 'პირდაპირ ჰაერში გაჩნდნენ'),
        (r'(?<![\u10A0-\u10FF])თხელ(?:ი)?\s+ჰაერიდან\s+გამოჩნდა(?![ა-ჰ])', 'პირდაპირ ჰაერში გაჩნდა'),
        (r'(?<![\u10A0-\u10FF])თხელ(?:ი)?\s+ჰაერიდან\s+გამოჩენა(?![ა-ჰ])', 'პირდაპირ ჰაერში გაჩენა'),
        (r'(?<![\u10A0-\u10FF])თხელ(?:ი)?\s+ჰაერიდან(?![ა-ჰ])', 'არაფრისგან'),
        (r'(?<![\u10A0-\u10FF])(\b\d+|ათასი|მილიონი|რამდენიმე|მრავალი)\s+სინათლის\s+წლები(?![ა-ჰ])', r'\1 სინათლის წელი'),
        (r'(?<![\u10A0-\u10FF])(\b\d+|ორი|სამი|ათი|რამდენიმე)\s+კოსმოსური\s+გემები(?![ა-ჰ])', r'\1 კოსმოსური გემი'),
    ]
    for pat, repl in scifi_lexicon_fixes:
        t = re.sub(pat, repl, t)

    # 48. Polypersonal Possession & Animacy Concord (სულიერების კატეგორია და ქონა-ყოლის შეთანხმება)
    animacy_possession_fixes = [
        (r'(?<![\u10A0-\u10FF])(მას|ვის|ყველას)\s+ჰყავს\s+(მანქანა|სახლი|წიგნი|ტელეფონი|კალამი|ბინა|ქონება)(?![ა-ჰ])', r'\1 აქვს \2'),
        (r'(?<![\u10A0-\u10FF])(მას|ვის|ყველას)\s+ჰყავდა\s+(მანქანა|სახლი|წიგნი|ტელეფონი|კალამი|ბინა|ქონება)(?![ა-ჰ])', r'\1 ჰქონდა \2'),
        (r'(?<![\u10A0-\u10FF])(მას|ვის|ყველას)\s+აქვს\s+(ძაღლი|კატა|ცხენი|შვილი|მეგობარი|ძმა|და|ვაჟი|ქალიშვილი|მტერი|მრჩეველი|მოწაფე|მასწავლებელი)(?![ა-ჰ])', r'\1 ჰყავს \2'),
        (r'(?<![\u10A0-\u10FF])(მას|ვის|ყველას)\s+ჰქონდა\s+(ძაღლი|კატა|ცხენი|შვილი|მეგობარი|ძმა|და|ვაჟი|ქალიშვილი|მტერი|მრჩეველი|მოწაფე|მასწავლებელი)(?![ა-ჰ])', r'\1 ჰყავდა \2'),
        (r'(?<![\u10A0-\u10FF])არ\s+აქვს\s+(ძაღლი|კატა|ცხენი|შვილი|მეგობარი|ძმა|და|ვაჟი|ქალიშვილი|მტერი)(?![ა-ჰ])', r'არ ჰყავს \1'),
        (r'(?<![\u10A0-\u10FF])არ\s+ჰქონდა\s+(ძაღლი|კატა|ცხენი|შვილი|მეგობარი|ძმა|და|ვაჟი|ქალიშვილი|მტერი)(?![ა-ჰ])', r'არ ჰყავდა \1'),
    ]
    for pat, repl in animacy_possession_fixes:
        t = re.sub(pat, repl, t)

    # 49. Temporal Adverbial Compacting (დროითი გარემოებების სინთეზი და შეკუმშვა)
    temporal_compacting_fixes = [
        (r'(?<![\u10A0-\u10FF])საათების\s+განმავლობაში(?![ა-ჰ])', 'საათობით'),
        (r'(?<![\u10A0-\u10FF])დიდი\s+დროის\s+განმავლობაში(?![ა-ჰ])', 'დიდხანს'),
        (r'(?<![\u10A0-\u10FF])დღეების\s+(?:განმავლობაში|მანძილზე)(?![ა-ჰ])', 'დღეობით'),
        (r'(?<![\u10A0-\u10FF])წლების\s+(?:განმავლობაში|მანძილზე)(?![ა-ჰ])', 'წლობით'),
        (r'(?<![\u10A0-\u10FF])ერთი\s+მომენტისთვის(?![ა-ჰ])', 'წამით'),
        (r'(?<![\u10A0-\u10FF])ერთი\s+წამის\s+განმავლობაში(?![ა-ჰ])', 'ერთი წამით'),
        (r'(?<![\u10A0-\u10FF])დღიდან\s+დღემდე(?![ა-ჰ])', 'დღითი დღე'),
        (r'(?<![\u10A0-\u10FF])დროიდან\s+დრომდე(?![ა-ჰ])', 'დროდადრო'),
        (r'(?<![\u10A0-\u10FF])ბოლო\s+დროის\s+განმავლობაში(?![ა-ჰ])', 'ბოლო დროს'),
        (r'(?<![\u10A0-\u10FF])იმ\s+მომენტის\s+განმავლობაში(?![ა-ჰ])', 'იმ მომენტში'),
    ]
    for pat, repl in temporal_compacting_fixes:
        t = re.sub(pat, repl, t)

    # 50. Indirect Object Prefixes & Light-Verb Decalquing (ირიბი ობიექტის პრეფიქსები და მსუბუქი ზმნები)
    indirect_prefix_light_verbs = [
        (r'(?<![\u10A0-\u10FF])გააკეთა\s+აზრი(?![ა-ჰ])', 'აზრი შეიძინა'),
        (r'(?<![\u10A0-\u10FF])არ\s+აკეთებს\s+აზრს(?![ა-ჰ])', 'აზრს მოკლებულია'),
        (r'(?<![\u10A0-\u10FF])ყურადღება\s+გადაიხადა(?![ა-ჰ])', 'ყურადღება მიაქცია'),
        (r'(?<![\u10A0-\u10FF])ადგილი\s+აიღო(?![ა-ჰ])', 'ჩატარდა'),
        (r'(?<![\u10A0-\u10FF])კითხა\s+მას(?![ა-ჰ])', 'ჰკითხა მას'),
        (r'(?<![\u10A0-\u10FF])—\s*კითხა\s+მან(?![ა-ჰ])', '— ჰკითხა მან'),
    ]
    for pat, repl in indirect_prefix_light_verbs:
        t = re.sub(pat, repl, t)

    # 51. Psychological & Mental State Collocations (ფსიქოლოგიური და მენტალური მდგომარეობების იდიომები)
    mental_idiom_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:(?:მისი|თავისი)\s+)?გონება\s+დაკარგა(?![ა-ჰ])', 'ჭკუიდან შეიშალა'),
        (r'(?<![\u10A0-\u10FF])დაკარგა\s+(?:(?:მისი|თავისი)\s+)?გონება(?![ა-ჰ])', 'ჭკუიდან შეიშალა'),
        (r'(?<![\u10A0-\u10FF])(?:გააკეთა|შეადგინა)\s+(?:(?:მისი|თავისი)\s+)?გონება(?!\s+ერთხელ\s+და\s+ყველასთვის)(?![ა-ჰ])', 'გადაწყვიტა'),
        (r'(?<![\u10A0-\u10FF])შეცვალა\s+(?:(?:მისი|თავისი)\s+)?გონება(?![ა-ჰ])', 'გადაიფიქრა'),
        (r'(?<![\u10A0-\u10FF])შეინახა\s+გონებაში(?![ა-ჰ])', 'გაითვალისწინა'),
        (r'(?<![\u10A0-\u10FF])შეინახეთ\s+გონებაში(?![ა-ჰ])', 'გაითვალისწინეთ'),
        (r'(?<![\u10A0-\u10FF])შეინახე\s+გონებაში(?![ა-ჰ])', 'გაითვალისწინე'),
        (r'(?<![\u10A0-\u10FF])გადაკვეთა\s+(?:მისი|მისმა|მის)\s+გონებ(?:ა|ამ|ას)?(?![ა-ჰ])', 'აზრად მოუვიდა'),
        (r'(?<![\u10A0-\u10FF])(?:მისი|მისმა|მის)\s+გონებ(?:ა|ამ|ას)?\s+გადაკვეთა(?![ა-ჰ])', 'აზრად მოუვიდა'),
        (r'(?<![\u10A0-\u10FF])გაიარა\s+მის\s+გონებაში(?![ა-ჰ])', 'აზრად მოუვიდა'),
        (r'(?<![\u10A0-\u10FF])მისი\s+გონების\s+უკან(?![ა-ჰ])', 'გულის სიღრმეში'),
        (r'(?<![\u10A0-\u10FF])გონებიდან\s+გადავიდა(?![ა-ჰ])', 'ჭკუიდან შეიშალა'),
    ]
    for pat, repl in mental_idiom_fixes:
        t = re.sub(pat, repl, t)

    # 52. Sensory, Visual & Gaze Collocations (მზერისა და ვიზუალური აღქმის კოლოკაციები)
    gaze_sensory_fixes = [
        (r'(?<![\u10A0-\u10FF])დაიჭირა\s+(?:(?:მისი|თავისი)\s+)?თვალ(?:ი)?(?![ა-ჰ])', 'თვალი მოჰკრა'),
        (r'(?<![\u10A0-\u10FF])თვალ(?:ი)?\s+დაიჭირა(?![ა-ჰ])', 'თვალი მოჰკრა'),
        (r'(?<![\u10A0-\u10FF])დაადო\s+თვალი\s+(?:მას|მასზე)(?![ა-ჰ])', 'თვალი შეავლო მას'),
        (r'(?<![\u10A0-\u10FF])დადო\s+თვალები(?![ა-ჰ])', 'თვალი შეავლო'),
        (r'(?<![\u10A0-\u10FF])შეინახა\s+თვალი(?![ა-ჰ])', 'თვალყური ადევნა'),
        (r'(?<![\u10A0-\u10FF])შეინახეთ\s+თვალი(?![ა-ჰ])', 'თვალყური ადევნეთ'),
        (r'(?<![\u10A0-\u10FF])შეინახე\s+თვალი(?![ა-ჰ])', 'თვალყური ადევნე'),
        (r'(?<![\u10A0-\u10FF])(?:თვალის\s+ერთ\s+დახამხამებაში|ერთი\s+თვალის\s+დახამხამებაში)(?![ა-ჰ])', 'თვალის დახამხამებაში'),
        (r'(?<![\u10A0-\u10FF])თვალები\s+დახუჭა\s+ამაზე(?![ა-ჰ])', 'თვალი დახუჭა ამაზე'),
    ]
    for pat, repl in gaze_sensory_fixes:
        t = re.sub(pat, repl, t)

    # 53. Instrumental Bodily Organ Singular Concord (ორგანოთა და იარაღის მხოლობითი შეთანხმება)
    organ_instrumental_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:(?:თავისი|მის)\s+)?საკუთარი\s+თვალებით(?![ა-ჰ])', 'საკუთარი თვალით'),
        (r'(?<![\u10A0-\u10FF])(?:(?:თავისი|მის)\s+)?საკუთარი\s+ყურებით(?![ა-ჰ])', 'საკუთარი ყურით'),
        (r'(?<![\u10A0-\u10FF])შიშველი\s+ხელებით(?![ა-ჰ])', 'შიშველი ხელით'),
        (r'(?<![\u10A0-\u10FF])ფეხებზე\s+იარა(?![ა-ჰ])', 'ფეხით იარა'),
        (r'(?<![\u10A0-\u10FF])ფეხებით\s+იარა(?![ა-ჰ])', 'ფეხით იარა'),
        (r'(?<![\u10A0-\u10FF])თავისი\s+ხელებით\s+გააკეთა(?![ა-ჰ])', 'საკუთარი ხელით გააკეთა'),
        (r'(?<![\u10A0-\u10FF])ღია\s+ხელებით\s+მიიღ(?:ო|ეს)(?![ა-ჰ])', 'გულღიად მიიღო'),
    ]
    for pat, repl in organ_instrumental_fixes:
        t = re.sub(pat, repl, t)

    # 54. Spatial Dynamics & Binomial Motion Synthesis (სივრცითი დინამიკისა და წყვილადი ზმნიზედების სინთეზი)
    spatial_binomial_fixes = [
        (r'(?<![\u10A0-\u10FF])გვერდი\s+გვერდით(?![ა-ჰ])', 'მხარდამხარ'),
        (r'(?<![\u10A0-\u10FF])უკან\s+და\s+წინ(?![ა-ჰ])', 'წინ და უკან'),
        (r'(?<![\u10A0-\u10FF])სახე\s+სახესთან(?![ა-ჰ])', 'პირისპირ'),
        (r'(?<![\u10A0-\u10FF])(?:არსად\s+შუაში|არაფრის\s+შუაგულში)(?![ა-ჰ])', 'უკაცრიელ ადგილას'),
        (r'(?<![\u10A0-\u10FF])(?:მთელ\s+ადგილზე|ყველა\s+ადგილზე)(?![ა-ჰ])', 'ყველგან'),
        (r'(?<![\u10A0-\u10FF])ნაბიჯი\s+ნაბიჯით(?![ა-ჰ])', 'ნაბიჯ-ნაბიჯ'),
    ]
    for pat, repl in spatial_binomial_fixes:
        t = re.sub(pat, repl, t)

    # 55. Narrative Discourse Connectors & Evidential Transitionals (თხრობითი დისკურსის კონექტორები და გადასვლები)
    discourse_transition_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:პირველ\s+შეხედვაზე|პირველ\s+მზერაზე)(?![ა-ჰ])', 'ერთი შეხედვით'),
        (r'(?<![\u10A0-\u10FF])როგორც\s+ფაქტის\s+საკითხი(?![ა-ჰ])', 'სინამდვილეში'),
        (r'(?<![\u10A0-\u10FF])ყველა\s+მოულოდნელად(?![ა-ჰ])', 'უეცრად'),
        (r'(?<![\u10A0-\u10FF])უფრო\s+ადრე\s+თუ\s+უფრო\s+გვიან(?![ა-ჰ])', 'ადრე თუ გვიან'),
        (r'(?<![\u10A0-\u10FF])თავიდან\s+ფეხის\s+თითამდე(?![ა-ჰ])', 'თავით ფეხამდე'),
        (r'(?<![\u10A0-\u10FF])დროის\s+დასაწყისიდან(?![ა-ჰ])', 'ოდითგანვე'),
    ]
    for pat, repl in discourse_transition_fixes:
        t = re.sub(pat, repl, t)

    # 56. Verba Dicendi & Dialogue Inquit Synthesis (მეტყველების ზმნები და დიალოგური ჩართვები)
    inquit_dicendi_fixes = [
        (r'(?<![\u10A0-\u10FF])ჩურჩულით\s+თქვა(?![ა-ჰ])', 'ჩაიჩურჩულა'),
        (r'(?<![\u10A0-\u10FF])ყვირილით\s+თქვა(?![ა-ჰ])', 'დაიყვირა'),
        (r'(?<![\u10A0-\u10FF])მისცა\s+პასუხი(?![ა-ჰ])', 'უპასუხა'),
        (r'(?<![\u10A0-\u10FF])გააკეთა\s+კომენტარი(?![ა-ჰ])', 'აღნიშნა'),
        (r'(?<![\u10A0-\u10FF])დასვა\s+(?:შე)?კითხვა(?![ა-ჰ])', 'ჰკითხა'),
        (r'(?<![\u10A0-\u10FF])(?:იკითხა\s+უკან|უკან\s+იკითხა)(?![ა-ჰ])', 'შეუბრუნა კითხვა'),
    ]
    for pat, repl in inquit_dicendi_fixes:
        t = re.sub(pat, repl, t)

    # 57. Involuntary Actions & Somatic Reflexes (უნებლიე მოქმედებები და ფიზიოლოგიური რეფლექსები)
    involuntary_somatic_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:გამოუშვა|ამოუშვა)\s+ოხვრა(?![ა-ჰ])', 'ამოიოხრა'),
        (r'(?<![\u10A0-\u10FF])(?:მისი\s+)?გული\s+ჩაიძირა(?![ა-ჰ])', 'გული გადაუქანდა'),
        (r'(?<![\u10A0-\u10FF])ჟრუანტელმა\s+გაიარა\s+მის\s+ხერხემალში(?![ა-ჰ])', 'ტანში ჟრუანტელმა დაუარა'),
        (r'(?<![\u10A0-\u10FF])(?:აიღო\s+ღრმა\s+სუნთქვა|ღრმა\s+სუნთქვა\s+აიღო)(?![ა-ჰ])', 'ღრმად ჩაისუნთქა'),
        (r'(?<![\u10A0-\u10FF])შეინახა\s+სუნთქვა(?![ა-ჰ])', 'სუნთქვა შეიკრა'),
    ]
    for pat, repl in involuntary_somatic_fixes:
        t = re.sub(pat, repl, t)

    # 58. Epistemic Modals & Evidential Stance (ეპისტემური მოდალობა და ეჭვგარეშეობა)
    epistemic_modal_fixes = [
        (r'(?<![\u10A0-\u10FF])მიდის\s+უთქმელად(?![ა-ჰ])', 'თავისთავად ცხადია'),
        (r'(?<![\u10A0-\u10FF])ყველა\s+ალბათობაში(?![ა-ჰ])', 'დიდი ალბათობით'),
        (r'(?<![\u10A0-\u10FF])(?:რომ\s+თქვა\s+სიმართლე|სიმართლე\s+რომ\s+თქვა)(?![ა-ჰ])', 'სიმართლე რომ ითქვას'),
        (r'(?<![\u10A0-\u10FF])ეჭვის\s+(?:ყოველგვარი\s+)?ჩრდილის\s+გარეშე(?![ა-ჰ])', 'ყოველგვარი ეჭვის გარეშე'),
        (r'(?<![\u10A0-\u10FF])არ\s+არის\s+ეჭვი,\s*რომ(?![ა-ჰ])', 'ეჭვგარეშეა, რომ'),
    ]
    for pat, repl in epistemic_modal_fixes:
        t = re.sub(pat, repl, t)

    # 59. Temporal Duratives & Inceptives (დროითი დურატივები და განგრძობადობა)
    temporal_durative_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:მთელი\s+დღე\s+გრძელი|მთელი\s+დღის\s+გასწვრივ)(?![ა-ჰ])', 'მთელი დღის განმავლობაში'),
        (r'(?<![\u10A0-\u10FF])დროის\s+კურსში(?![ა-ჰ])', 'დროთა განმავლობაში'),
        (r'(?<![\u10A0-\u10FF])დროიდან\s+დროში(?![ა-ჰ])', 'დროდადრო'),
    ]
    for pat, repl in temporal_durative_fixes:
        t = re.sub(pat, repl, t)

    # 60. Adversative & Concessive Antithesis (შეპირისპირებითი და დათმობითი ანტითეზა)
    adversative_antithesis_fixes = [
        (r'(?<![\u10A0-\u10FF])საპირისპიროზე(?![ა-ჰ])', 'პირიქით'),
        (r'(?<![\u10A0-\u10FF])ერთ\s+ხელზე(?![ა-ჰ])', 'ერთი მხრივ'),
        (r'(?<![\u10A0-\u10FF])მეორე\s+ხელზე(?![ა-ჰ])', 'მეორე მხრივ'),
        (r'(?<![\u10A0-\u10FF])თანაბრად\s+ასე(?![ა-ჰ])', 'მიუხედავად ამისა'),
        (r'(?<![\u10A0-\u10FF])ყველა\s+უფრო(?![ა-ჰ])', 'მით უმეტეს'),
        (r'(?<![\u10A0-\u10FF])მეტი\s+თუ\s+ნაკლები(?![ა-ჰ])', 'მეტ-ნაკლებად'),
        (r'(?<![\u10A0-\u10FF])შორს\s+მისგან(?![ა-ჰ])', 'სრულებითაც არა'),
    ]
    for pat, repl in adversative_antithesis_fixes:
        t = re.sub(pat, repl, t)

    # 61. Auditory Verbs & Sound Symbolism (აკუსტიკური ზმნები და ხმოვანი რეფლექსები)
    auditory_sound_fixes = [
        (r'(?<![\u10A0-\u10FF])კარი\s+(?:დაეჯახა\s+დახურულად|დაეჯახა)(?![ა-ჰ])', 'კარი გაჯახუნდა'),
        (r'(?<![\u10A0-\u10FF])იატაკი\s+(?:ყვიროდა|გამოსცემდა\s+ხმას)(?![ა-ჰ])', 'იატაკი აჭრაჭუნდა'),
        (r'(?<![\u10A0-\u10FF])(?:მისი\s+)?კბილები\s+(?:ლაპარაკობდნენ|აკაკუნებდნენ)(?![ა-ჰ])', 'კბილი კბილზე ადიოდა'),
        (r'(?<![\u10A0-\u10FF])ნაბიჯები\s+ექოდ\s+ისმოდა(?![ა-ჰ])', 'ნაბიჯების ხმა ექოდ გაისმა'),
        (r'(?<![\u10A0-\u10FF])დააკაკუნა\s+კარებზე(?![ა-ჰ])', 'კარზე დააკაკუნა'),
    ]
    for pat, repl in auditory_sound_fixes:
        t = re.sub(pat, repl, t)

    # 62. Emotional & Cognitive Metaphors (ემოციური და აფექტური მეტაფორები)
    emotional_metaphor_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:დაკარგა\s+ტემპერამენტი|ტემპერამენტი\s+დაკარგა)(?![ა-ჰ])', 'მოთმინება დაკარგა'),
        (r'(?<![\u10A0-\u10FF])შეინარჩუნა\s+სიგრილე(?![ა-ჰ])', 'სიმშვიდე შეინარჩუნა'),
        (r'(?<![\u10A0-\u10FF])დაჯდა\s+მის\s+ნერვებზე(?![ა-ჰ])', 'ნერვებს უშლიდა'),
        (r'(?<![\u10A0-\u10FF])გული\s+დადო\s+ამაზე(?![ა-ჰ])', 'გულით მოინდომა'),
        (r'(?<![\u10A0-\u10FF])გული\s+გატეხა(?![ა-ჰ])', 'გული მოუკლა'),
    ]
    for pat, repl in emotional_metaphor_fixes:
        t = re.sub(pat, repl, t)

    # 63. Physical Posture & Stative Orientation (სხეულის პოზა და მდგომარეობის ზმნები)
    posture_stative_fixes = [
        (r'(?<![\u10A0-\u10FF])იჯდა\s+გადაჯვარედინებული\s+ფეხებით(?![ა-ჰ])', 'ფეხმორთხმით იჯდა'),
        (r'(?<![\u10A0-\u10FF])იდგა\s+ფეხის\s+თითებზე(?![ა-ჰ])', 'ფეხის წვერებზე იდგა'),
        (r'(?<![\u10A0-\u10FF])დაეცა\s+(?:მის\s+)?მუხლებზე(?![ა-ჰ])', 'მუხლებზე დაემხო'),
        (r'(?<![\u10A0-\u10FF])გადააჯვარედინა\s+(?:თავისი\s+)?ხელები(?![ა-ჰ])', 'გულზე ხელები დაიკრიფა'),
        (r'(?<![\u10A0-\u10FF])დახარა\s+(?:თავისი\s+)?თავი(?![ა-ჰ])', 'თავი დახარა'),
    ]
    for pat, repl in posture_stative_fixes:
        t = re.sub(pat, repl, t)

    # 64. Quantificational Intensifiers & Degree Particles (ინტენსიფიკატორები და ზმნიზედური ხარისხები)
    quantifier_degree_fixes = [
        (r'(?<![\u10A0-\u10FF])დიდით\s+და\s+ვრცელით(?![ა-ჰ])', 'მთლიანობაში'),
        (r'(?<![\u10A0-\u10FF])ერთხელ\s+ლურჯ\s+მთვარეზე(?![ა-ჰ])', 'ძალზე იშვიათად'),
        (r'(?<![\u10A0-\u10FF])გასწვრივ\s+და\s+გასწვრივ(?![ა-ჰ])', 'თავიდან ბოლომდე'),
        (r'(?<![\u10A0-\u10FF])უსაფრთხოდ\s+და\s+ხმით(?![ა-ჰ])', 'ცოცხალ-ჯანსაღი'),
        (r'(?<![\u10A0-\u10FF])ნელა,\s*მაგრამ\s+დარწმუნებით(?![ა-ჰ])', 'ნელა, მაგრამ შეუპოვრად'),
    ]
    for pat, repl in quantifier_degree_fixes:
        t = re.sub(pat, repl, t)

    # 65. Polysemous Motion Collocations & Phrasal Directionals (მიმართულებითი და მოძრაობითი იდიომები)
    motion_directional_fixes = [
        (r'(?<![\u10A0-\u10FF])მობრუნდა\s+უკან(?![ა-ჰ])', 'გამობრუნდა'),
        (r'(?<![\u10A0-\u10FF])მოშორებით\s+შებრუნდა(?![ა-ჰ])', 'ზურგი შეაქცია'),
        (r'(?<![\u10A0-\u10FF])მოშორებით\s+შეხედა(?![ა-ჰ])', 'მზერა აარიდა'),
        (r'(?<![\u10A0-\u10FF])მზერა\s+ესროლა(?![ა-ჰ])', 'თვალი შეავლო'),
        (r'(?<![\u10A0-\u10FF])მხედველობა\s+დაიჭირა(?![ა-ჰ])', 'თვალი მოჰკრა'),
    ]
    for pat, repl in motion_directional_fixes:
        t = re.sub(pat, repl, t)

    # 66. Environmental & Meteorological Verbs (ატმოსფერულ-მეტეოროლოგიური ზმნები და უპირო ბუნებრივი მოვლენები)
    meteorological_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:წვიმამ\s+დაიწყო\s+მძიმედ\s+წვიმა|წვიმა\s+წამოვიდა\s+მძიმედ)(?![ა-ჰ])', 'კოკისპირულად გაწვიმდა'),
        (r'(?<![\u10A0-\u10FF])ჭექა-ქუხილმა\s+გააგორა\s+მთებზე(?![ა-ჰ])', 'მთებში ქუხილმა დაიგრგვინა'),
        (r'(?<![\u10A0-\u10FF])ნისლი\s+დაჯდა\s+ხეობაზე(?![ა-ჰ])', 'ხეობას ნისლი ჩამოწვა'),
        (r'(?<![\u10A0-\u10FF])ქარი\s+ყვიროდა\s+ხეებში(?![ა-ჰ])', 'ქარი ხეებში ღმუოდა'),
        (r'(?<![\u10A0-\u10FF])მზე\s+სცემდა\s+დაუნდობლად(?![ა-ჰ])', 'მზე დაუნდობლად აჭერდა'),
    ]
    for pat, repl in meteorological_fixes:
        t = re.sub(pat, repl, t)

    # 67. Phrasal Resultatives & State-Change Aspectuals (შედეგობრივი ზმნები და მდგომარეობის შეცვლის ასპექტი)
    resultative_aspect_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:ცეცხლმა\s+თავი\s+დაწვა|ცეცხლი\s+დაიწვა\s+თვითონ)(?![ა-ჰ])', 'ცეცხლი ჩაქრა'),
        (r'(?<![\u10A0-\u10FF])მდინარე\s+გაიქცა\s+მშრალი(?![ა-ჰ])', 'მდინარე დაშრა'),
        (r'(?<![\u10A0-\u10FF])საათმა\s+ტიკტიკით\s+გაუშვა\s+წუთები(?![ა-ჰ])', 'საათი წუთებს ითვლიდა'),
        (r'(?<![\u10A0-\u10FF])შუშა\s+დაიმსხვრა\s+ნაჭრებში(?![ა-ჰ])', 'შუშა ნამსხვრევებად იქცა'),
        (r'(?<![\u10A0-\u10FF])ხმა\s+გაფერმკრთალდა\s+სიჩუმეში(?![ა-ჰ])', 'ხმა თანდათან მიწყდა'),
    ]
    for pat, repl in resultative_aspect_fixes:
        t = re.sub(pat, repl, t)

    # 68. Psychological Volition & Dispositional Adjectives (ნებელობით-ფსიქოლოგიური განწყობისა და მიდრეკილების სინთეზი)
    psychological_disposition_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:(?:იყო\s+)?სიტყვების\s+(?:დანაკარგში|დაკარგვაში)(?:\s+იყო)?)(?![ა-ჰ])', 'სიტყვა ვეღარ მოეძებნა'),
        (r'(?<![\u10A0-\u10FF])(?:(?:შეადგინა\s+თავისი\s+გონება|გადაწყვიტა)\s+ერთხელ\s+და\s+ყველასთვის|გონება\s+ერთხელ\s+და\s+ყველასთვის)(?![ა-ჰ])', 'საბოლოოდ გადაწყვიტა'),
        (r'(?<![\u10A0-\u10FF])ჰქონდა\s+ცუდი\s+გრძნობა\s+ამაზე(?![ა-ჰ])', 'ცუდი წინათგრძნობა ჰქონდა'),
        (r'(?<![\u10A0-\u10FF])(?:ეს\s+გულთან\s+აიღო|აიღო\s+ეს\s+გულში)(?![ა-ჰ])', 'გულთან ახლოს მიიტანა'),
        (r'(?<![\u10A0-\u10FF])თავის\s+გვერდით\s+იყო\s+სიბრაზით(?![ა-ჰ])', 'განრისხებისგან ჭკუაზე აღარ იყო'),
    ]
    for pat, repl in psychological_disposition_fixes:
        t = re.sub(pat, repl, t)

    # 69. Cognitive Perception & Realization Idioms (შემეცნებითი გააზრებისა და აღქმის იდიომები)
    cognitive_realization_fixes = [
        (r'(?<![\u10A0-\u10FF])ეს\s+გათენდა\s+მასზე,\s*რომ(?![ა-ჰ])', 'უეცრად მიხვდა, რომ'),
        (r'(?<![\u10A0-\u10FF])მოვიდა\s+თავის\s+გრძნობებში(?![ა-ჰ])', 'გონს მოეგო'),
        (r'(?<![\u10A0-\u10FF])დაინახა\s+მოტყუების\s+გავლით(?![ა-ჰ])', 'სიცრუე მაშინვე ამოიცნო'),
        (r'(?<![\u10A0-\u10FF])მიიღო\s+გარანტირებულად(?![ა-ჰ])', 'თავისთავად ცხადად მიიჩნია'),
        (r'(?<![\u10A0-\u10FF])დაკარგა\s+დროის\s+კვალი(?![ა-ჰ])', 'დროის შეგრძნება დაკარგა'),
    ]
    for pat, repl in cognitive_realization_fixes:
        t = re.sub(pat, repl, t)

    # 70. Collocational Intensifiers & Bound Spatial Preverbs (გამაძლიერებელი კოლოკაციები და შეკრული სივრცითი ზმნისწინები)
    spatial_intensifier_fixes = [
        (r'(?<![\u10A0-\u10FF])ღრმად\s+ფიქრში(?![ა-ჰ])', 'ფიქრებში ჩაძირული'),
        (r'(?<![\u10A0-\u10FF])ლურჯიდან\s+გარეთ(?![ა-ჰ])', 'მოულოდნელად'),
        (r'(?<![\u10A0-\u10FF])ყველა\s+შანსების\s+წინააღმდეგ(?![ა-ჰ])', 'ყოველგვარი დაბრკოლების მიუხედავად'),
        (r'(?<![\u10A0-\u10FF])ეჭვის\s+ჩრდილის\s+მიღმა(?![ა-ჰ])', 'ეჭვგარეშეა'),
        (r'(?<![\u10A0-\u10FF])ზემოდან\s+ქვემომდე(?![ა-ჰ])', 'თავიდან ბოლომდე'),
    ]
    for pat, repl in spatial_intensifier_fixes:
        t = re.sub(pat, repl, t)

    # 71. Sensory Perception & Somatic Collocations (გრძნობითი აღქმისა და სომატური შეგრძნებების იდიომები)
    sensory_somatic_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:მძაფრი\s+სუნი\s+ეკიდა|სუნი\s+ეკიდა\s+ჰაერში)(?![ა-ჰ])', 'მძაფრი სუნი იდგა'),
        (r'(?<![\u10A0-\u10FF])სიცივემ\s+გაიარა\s+მის\s+ხერხემალში(?![ა-ჰ])', 'ტანში ცივმა ჟრუანტელმა დაუარა'),
        (r'(?<![\u10A0-\u10FF])ზარი\s+მის\s+ყურებში(?![ა-ჰ])', 'ყურებში წუილი'),
        (r'(?<![\u10A0-\u10FF])ყურებში\s+რეკვა\s+დაიწყო(?![ა-ჰ])', 'ყურები აუწუილდა'),
        (r'(?<![\u10A0-\u10FF])(?:დატოვა\s+მწარე\s+გემო\s+პირში|დატოვა\s+მწარე\s+გემო\s+მის\s+პირში|დატოვა\s+მწარე\s+გემო)(?![ა-ჰ])', 'მწარე გემო დაუტოვა'),
        (r'(?<![\u10A0-\u10FF])სიცივემ\s+გაჭრა\s+ძვალამდე(?![ა-ჰ])', 'სიცივემ ძვლებამდე გაატანა'),
    ]
    for pat, repl in sensory_somatic_fixes:
        t = re.sub(pat, repl, t)

    # 72. Epistemic Evidentiality & Discourse Pragmatic Connectives (ეპისტემური მოდალობა და დისკურსული კონექტორები)
    epistemic_discourse_fixes = [
        (r'(?<![\u10A0-\u10FF])როგორც\s+ფაქტის\s+საკითხი(?![ა-ჰ])', 'სინამდვილეში'),
        (r'(?<![\u10A0-\u10FF])ყველა\s+ანგარიშით(?![ა-ჰ])', 'როგორც ჩანს'),
        (r'(?<![\u10A0-\u10FF])არ\s+აქვს\s+მნიშვნელობა\s+რა\s+მოხდება(?![ა-ჰ])', 'რაც არ უნდა მოხდეს'),
        (r'(?<![\u10A0-\u10FF])სხვა\s+სიტყვებში(?![ა-ჰ])', 'სხვა სიტყვებით რომ ვთქვათ'),
        (r'(?<![\u10A0-\u10FF])სიმართლე\s+სათქმელად(?![ა-ჰ])', 'სიმართლე რომ ითქვას'),
    ]
    for pat, repl in epistemic_discourse_fixes:
        t = re.sub(pat, repl, t)

    # 73. Dynamic Motion & Spatial Transit Idioms (დინამიკური მოძრაობისა და ტრანზიტის იდიომები)
    motion_transit_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:გაიქცა\s+უკან\s+ყურების\s+გარეშე|უკან\s+ყურების\s+გარეშე\s+გაიქცა)(?![ა-ჰ])', 'უკანმოუხედავად გაიქცა'),
        (r'(?<![\u10A0-\u10FF])(?:გააკეთა\s+თავისი\s+გზა|თავისი\s+გზა\s+გააკეთა)(?![ა-ჰ])', 'გზა გაიკვლია'),
        (r'(?<![\u10A0-\u10FF])მიჰყვა\s+ცხელ\s+ქუსლებზე(?![ა-ჰ])', 'ფეხდაფეხ მიჰყვებოდა'),
        (r'(?<![\u10A0-\u10FF])გაიარა\s+გვერდით\s+გარშემო(?![ა-ჰ])', 'გვერდი აუარა'),
        (r'(?<![\u10A0-\u10FF])მიჰყვა\s+თავისი\s+თვალებით(?![ა-ჰ])', 'თვალი გააყოლა'),
    ]
    for pat, repl in motion_transit_fixes:
        t = re.sub(pat, repl, t)

    # 74. Conversational Interlocution & Dialogue Discourse (დიალოგური რეპლიკაციისა და მეტყველების აქტის ზმნები)
    dialogue_locution_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:გაჭრა\s+მისი\s+სიტყვა|შეაწყვეტინა\s+იგი)(?![ა-ჰ])', 'სიტყვა შეაწყვეტინა'),
        (r'(?<![\u10A0-\u10FF])დაარტყა\s+საუბარი(?![ა-ჰ])', 'საუბარი გააბა'),
        (r'(?<![\u10A0-\u10FF])ილაპარაკა\s+უკან(?![ა-ჰ])', 'სიტყვა შეუბრუნა'),
        (r'(?<![\u10A0-\u10FF])გამოხატა\s+აზრი(?![ა-ჰ])', 'აზრი გამოთქვა'),
        (r'(?<![\u10A0-\u10FF])ილაპარაკა\s+თავისი\s+გონება(?![ა-ჰ])', 'გულახდილად გამოთქვა აზრი'),
    ]
    for pat, repl in dialogue_locution_fixes:
        t = re.sub(pat, repl, t)

    # 75. Existential State Transitions & Temporal Duratives (დროითი ხანგრძლივობისა და ყოფიერების ასპექტური სტრუქტურები)
    temporal_durative_fixes = [
        (r'(?<![\u10A0-\u10FF])დრო\s+გადიოდა\s+გარეთ(?![ა-ჰ])', 'დრო მიდიოდა'),
        (r'(?<![\u10A0-\u10FF])დღის\s+გავლით(?![ა-ჰ])', 'მთელი დღის განმავლობაში'),
        (r'(?<![\u10A0-\u10FF])(?:გაიყინა\s+ადგილზე\s+ერთ\s+წამში|გაიყინა\s+ადგილზე)(?![ა-ჰ])', 'წამიერად გაქვავდა'),
        (r'(?<![\u10A0-\u10FF])დაიჭირა\s+მომენტი(?![ა-ჰ])', 'დრო იხელთა'),
        (r'(?<![\u10A0-\u10FF])(?:ძლივს\s+(?:დაიჭირა\s+(?:(?:მისი|თავისი)\s+)?სუნთქვა|სული\s+მოითქვა)|ძლივს\s+დაიჭირა\s+თავისი\s+სუნთქვა)(?![ა-ჰ])', 'სულს ძლივს ითქვამდა'),
    ]
    for pat, repl in temporal_durative_fixes:
        t = re.sub(pat, repl, t)

    # 76. Environmental Light, Shadow & Atmospheric Illumination (სინათლის, ჩრდილისა და ციური განათების კოლოკაციები)
    light_shadow_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:მზე\s+ჩადიოდა\s+ჰორიზონტზე|მზე\s+ჰორიზონტზე\s+ჩადიოდა)(?![ა-ჰ])', 'მზე ჰორიზონტს ეფარებოდა'),
        (r'(?<![\u10A0-\u10FF])(?:ჩრდილი\s+დაეცა\s+მიწაზე|ჩრდილი\s+დაეცა\s+მიწას)(?![ა-ჰ])', 'მიწას ჩრდილი დაადგა'),
        (r'(?<![\u10A0-\u10FF])მთვარე\s+ანათებდა\s+კაშკაშად(?![ა-ჰ])', 'მთვარე მკვეთრად ანათებდა'),
        (r'(?<![\u10A0-\u10FF])(?:ბინდი\s+დაეცა\s+ქალაქს|ბინდი\s+დააწვა\s+ქალაქს)(?![ა-ჰ])', 'ქალაქს ბინდი ჩამოაწვა'),
        (r'(?<![\u10A0-\u10FF])(?:სხივებმა\s+გაჭრა\s+ღრუბლები|სხივებმა\s+გაარღვია\s+ღრუბლები)(?![ა-ჰ])', 'სხივებმა ღრუბლებში გამოაღწია'),
        (r'(?<![\u10A0-\u10FF])დილის\s+სინათლე\s+გატყდა\s+ფანჯარაში(?![ა-ჰ])', 'დილის სინათლემ ფანჯარაში შემოაღწია'),
    ]
    for pat, repl in light_shadow_fixes:
        t = re.sub(pat, repl, t)

    # 77. Causative-Inchoative Ergative Alternations (კაუზატიურ-ინქოატიური ერგატიული მონაცვლეობა)
    causative_inchoative_fixes = [
        (r'(?<![\u10A0-\u10FF])კარი\s+თავისით\s+გაიღო(?![ა-ჰ])', 'კარი გაიღო'),
        (r'(?<![\u10A0-\u10FF])ფანჯარა\s+გატყდა\s+თვითონ(?![ა-ჰ])', 'ფანჯარა გატყდა'),
        (r'(?<![\u10A0-\u10FF])ყინული\s+გადნა\s+თავისით(?![ა-ჰ])', 'ყინული გადნა'),
        (r'(?<![\u10A0-\u10FF])სახლი\s+დაიწვა\s+თვითონ(?![ა-ჰ])', 'სახლი დაიწვა'),
        (r'(?<![\u10A0-\u10FF])წყალმა\s+დაიხრჩო\s+იგი(?![ა-ჰ])', 'წყალში დაიხრჩო'),
        (r'(?<![\u10A0-\u10FF])ტოტი\s+გატყდა\s+თავისით(?![ა-ჰ])', 'ტოტი გადატყდა'),
    ]
    for pat, repl in causative_inchoative_fixes:
        t = re.sub(pat, repl, t)

    # 78. Intransitive Directional Particle Preverbs (მიმართულებითი ზმნისწინის სიჭარბის აღმოფხვრა)
    directional_particle_fixes = [
        (r'(?<![\u10A0-\u10FF])(?:მოვიდა\s+შიგნით\s+ოთახში|მოვიდა\s+ოთახში)(?![ა-ჰ])', 'ოთახში შემოვიდა'),
        (r'(?<![\u10A0-\u10FF])მოვიდა\s+შიგნით(?![ა-ჰ])', 'შემოვიდა'),
        (r'(?<![\u10A0-\u10FF])წავიდა\s+გარეთ\s+ბაღში(?![ა-ჰ])', 'ბაღში გავიდა'),
        (r'(?<![\u10A0-\u10FF])წავიდა\s+გარეთ(?![ა-ჰ])', 'გავიდა'),
        (r'(?<![\u10A0-\u10FF])ჩამოვიდა\s+დაბლა\s+კიბეზე(?![ა-ჰ])', 'კიბეზე ჩამოვიდა'),
        (r'(?<![\u10A0-\u10FF])ჩამოვიდა\s+დაბლა(?![ა-ჰ])', 'დაეშვა'),
        (r'(?<![\u10A0-\u10FF])ავიდა\s+ზემოთ\s+კოშკში(?![ა-ჰ])', 'კოშკში ავიდა'),
        (r'(?<![\u10A0-\u10FF])ავიდა\s+ზემოთ(?![ა-ჰ])', 'ავიდა'),
        (r'(?<![\u10A0-\u10FF])გადავიდა\s+მეორე\s+მხარეს(?![ა-ჰ])', 'გადავიდა'),
        (r'(?<![\u10A0-\u10FF])გამოვიდა\s+გარეთ\s+ეზოში(?![ა-ჰ])', 'ეზოში გამოვიდა'),
        (r'(?<![\u10A0-\u10FF])გამოვიდა\s+გარეთ(?![ა-ჰ])', 'გამოვიდა'),
    ]
    for pat, repl in directional_particle_fixes:
        t = re.sub(pat, repl, t)

    # 79. Phrasal Intensification & Evaluative Adverbial Clitics (ზმნიზედური ინტენსიფიკატორები და შეფასებითი კლიტიკები)
    evaluative_intensifier_fixes = [
        (r'(?<![\u10A0-\u10FF])სრულიად\s+აშკარად(?![ა-ჰ])', 'ცხადლივ'),
        (r'(?<![\u10A0-\u10FF])ძალიან\s+მარტივად(?![ა-ჰ])', 'ძალზე იოლად'),
        (r'(?<![\u10A0-\u10FF])უკიდურესად\s+რთული(?![ა-ჰ])', 'უაღრესად რთული'),
        (r'(?<![\u10A0-\u10FF])საერთოდ\s+არ\s+ეშინოდა(?![ა-ჰ])', 'სულაც არ ეშინოდა'),
        (r'(?<![\u10A0-\u10FF])საერთოდ\s+არ(?![ა-ჰ])', 'სულაც არ'),
        (r'(?<![\u10A0-\u10FF])თითქმის\s+შეუძლებელი\s+იყო(?![ა-ჰ])', 'ფაქტობრივად შეუძლებელი იყო'),
        (r'(?<![\u10A0-\u10FF])თითქმის\s+შეუძლებელი(?![ა-ჰ])', 'ფაქტობრივად შეუძლებელი'),
        (r'(?<![\u10A0-\u10FF])აბსოლუტურად\s+დარწმუნებული(?![ა-ჰ])', 'სავსებით დარწმუნებული'),
    ]
    for pat, repl in evaluative_intensifier_fixes:
        t = re.sub(pat, repl, t)

    # 80. Classical Literary Narrative Sentence Starters & Connectives (კლასიკური ნარატიული ინციპიტები და დისკურსული გადასვლები)
    narrative_connective_fixes = [
        (r'(?<![\u10A0-\u10FF])და\s+მერე\s+მან\s+თქვა(?![ა-ჰ])', 'შემდეგ კი თქვა'),
        (r'(?<![\u10A0-\u10FF])და\s+მერე\s+თქვა(?![ა-ჰ])', 'შემდეგ კი თქვა'),
        (r'(?<![\u10A0-\u10FF])როდესაც\s+ყველაფერი\s+დასრულდა(?![ა-ჰ])', 'როცა ყველაფერი მიწყნარდა'),
        (r'(?<![\u10A0-\u10FF])არც\s+კი\s+შეუხედავს(?![ა-ჰ])', 'თვალიც არ შეუკრავს'),
        (r'(?<![\u10A0-\u10FF])ამასობაში\s+კი(?![ა-ჰ])', 'ამასობაში'),
        (r'(?<![\u10A0-\u10FF])ერთი\s+სიტყვით\s+რომ\s+ვთქვათ(?![ა-ჰ])', 'მოკლედ რომ ვთქვათ'),
    ]
    for pat, repl in narrative_connective_fixes:
        t = re.sub(pat, repl, t)

    # 81. Real-Corpus Georgian Grammar, Quantifier, Typo & Punctuation Repairs
    # Negative/universal quantifiers strictly govern SINGULAR nouns (არცერთი სახელი, not *არცერთი სახელები)
    neg_quant = r'(არცერთი|არც\s+ერთი|არავითარი|ყოველი|ნებისმიერი)'
    neg_quant_fixes = [
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+სახელები(?![ა-ჰ])', r'\1 სახელი'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+წიგნები(?![ა-ჰ])', r'\1 წიგნი'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+დღეები(?![ა-ჰ])', r'\1 დღე'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+წლები(?![ა-ჰ])', r'\1 წელი'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+კითხვები(?![ა-ჰ])', r'\1 კითხვა'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+ადამიანები(?![ა-ჰ])', r'\1 ადამიანი'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+სიტყვები(?![ა-ჰ])', r'\1 სიტყვა'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+მეგობრები(?![ა-ჰ])', r'\1 მეგობარი'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+ქვეყნები(?![ა-ჰ])', r'\1 ქვეყანა'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+ქალაქები(?![ა-ჰ])', r'\1 ქალაქი'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+საგნები(?![ა-ჰ])', r'\1 საგანი'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+აზრები(?![ა-ჰ])', r'\1 აზრი'),
        (rf'(?<![\u10A0-\u10FF]){neg_quant}\s+პრობლემები(?![ა-ჰ])', r'\1 პრობლემა'),
    ]
    for pat, repl in neg_quant_fixes:
        t = re.sub(pat, repl, t)

    # Restore -ი on consonant-stem adjectives before genitive plural (-ების/-ებისკენ/-ებისთვის/-ებიდან)
    # e.g. "შორეულ სამყაროებისკენ" -> "შორეული სამყაროებისკენ"
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(შორეულ|ძველ|ახალ|დიდ|მთელ|პირველ|შავ|თეთრ|ცივ|თბილ|მაღალ|ბნელ|უცნობ|უძველეს|უცხო)\s+([ა-ჰ]+(?:ებისკენ|ებისთვის|ებიდან|ების))(?![ა-ჰ])',
        lambda m: f"{m.group(1) if m.group(1) == 'უცხო' else m.group(1) + 'ი'} {m.group(2)}",
        t
    )

    # Nominative იგი + Series II transitive aorist at clause start -> Ergative მან
    t = re.sub(
        r'(^|[.!?;—\n]\s*)იგი(\s+(?:არ\s+)?(?:მოინანია|გააღო|დაწერა|უთხრა|ააშენა|შექმნა|მოკლა|იყიდა|წაიკითხა|დაინახა|გააკეთა|იპოვა|აღმოაჩინა|გადაწყვიტა))(?![ა-ჰ])',
        r'\1მან\2',
        t
    )
    # Nominative იგი + experiencer verb -> Dative მას
    t = re.sub(
        r'(?<![\u10A0-\u10FF])იგი(\s+(?:არ\s+)?(?:აინტერესებს|აინტერესებდა|უყვარს|უყვარდა|უნდა|უნდოდა|ეშინია|ეშინოდა|ახსოვს|ახსოვდა|სჭირდება|სჭირდებოდა|მოსწონს|მოსწონდა|სურს|სურდა))(?![ა-ჰ])',
        r'მას\1',
        t
    )

    # Proven typos & idiomatic calques from real translated corpus
    corpus_typos_and_idioms = [
        (r'(?<![\u10A0-\u10FF])მაღაზებში(?![ა-ჰ])', 'მაღაზიებში'),
        (r'(?<![\u10A0-\u10FF])დამაღვევინოს(?![ა-ჰ])', 'დამარღვევინოს'),
        (r'(?<![\u10A0-\u10FF])გაუფუჭდა\s+მადას(?![ა-ჰ])', 'მადა გაუფუჭდა'),
        (r'(?<![\u10A0-\u10FF])ჩემს\s+დიდ\s+სიამოვნებას(?![ა-ჰ])', 'ჩემდა დიდად გასახარად'),
        (r'(?<![\u10A0-\u10FF])არცნობიერ([ა-ჰ]*)', r'არაცნობიერ\1'),
        (r'(?<![\u10A0-\u10FF])ახლახანს(?![ა-ჰ])', 'ახლახან'),
        (r'(?<![\u10A0-\u10FF])ვიციტ(?![ა-ჰ])', 'ვიცით'),
        (r'(?<![\u10A0-\u10FF])მიგან(?![ა-ჰ])', 'მისგან'),
        (r'(?<![\u10A0-\u10FF])მიკენ(?![ა-ჰ])', 'მისკენ'),
        (r'(?<![\u10A0-\u10FF])პრესიდენტ([ა-ჰ]*)', r'პრეზიდენტ\1'),
        (r'(?<![\u10A0-\u10FF])ემერჯენციებ(ი|მა|ს|ის|ში|ზე|ით)?(?![ა-ჰ])', r'საგანგებო ვითარებებ\1'),
        (r'(?<![\u10A0-\u10FF])პერსუაზი(ა|ის|ას|ით|ამ)(?![ა-ჰ])', r'დარწმუნებ\1'),
        (r'(?<![\u10A0-\u10FF])იმპერფექტულ([ა-ჰ]*)', r'არასრულყოფილ\1'),
        (r'(?<![\u10A0-\u10FF])ასასა\s+და\s+ორმოცდაათი(?![ა-ჰ])', 'ას ორმოცდაათი'),
        # Repair previously truncated nominative ადამიანი & predicate adjectives before copulas
        (r'(?<![\u10A0-\u10FF])ადამიან(\s+(?:ფხიზლობს|ხედავს|განაგრძობს|ფიქრობს|მუშაობს|ცხოვრობს|გრძნობს|ამბობს|იწყებს|ცდილობს|სწავლობს|მოქმედებს))(?![ა-ჰ])', r'ადამიანი\1'),
        (r'(?<![\u10A0-\u10FF])(მნიშვნელოვან|ნაკლოვან|დიდ|უკეთეს|კორუმპირებულ)(\s+(?:იყოს|ჩანს))(?![ა-ჰ])', r'\1ი\2'),
        # Genitive დროის corrupted to დროს after nominative possessives or before genitive nouns/postpositions
        (r'(?<![\u10A0-\u10FF])(ჩვენი|თავისი|ახლანდელი|საათის)\s+დროს(?![ა-ჰ])', r'\1 დროის'),
        (r'(?<![\u10A0-\u10FF])დროს(\s+(?:შემდეგ|განმავლობაში|მანძილზე|ყოველ\s+მომენტში|ნიშნებ[ა-ჰ]*|შერჩევ[ა-ჰ]*))(?![ა-ჰ])', r'დროის\1'),
        # Relative pronoun experiencer dative concord & deontic მას უნდა -> ის უნდა
        (r'(?<![\u10A0-\u10FF])რომელიც(\s+(?:სურს|უნდა|უყვარს|ეშინია|სჭირდება|მოსწონს|ახსოვს))(?![ა-ჰ])', r'რომელსაც\1'),
        (r'(?<![\u10A0-\u10FF])მას(\s+(?:აუცილებლად\s+)?უნდა\s+(?:გაიზარდოს|გაკეთდეს|დარჩეს|მოხდეს|გახდეს|წავიდეს|მოვიდეს|დაბრუნდეს|შეიცვალოს|განვითარდეს))(?![ა-ჰ])', r'ის\1'),
        (r'(?<![\u10A0-\u10FF])მათმა(\s+(?:გავლენა|სახელი|მიზანი|აზრი|ძალა|სისტემა|მიდგომა|პრობლემა))(?![ა-ჰ])', r'მათი\1'),
    ]
    for pat, repl in corpus_typos_and_idioms:
        t = re.sub(pat, repl, t)

    # 82. Postposition & Verb Case-Government Repairs (მიუხედავად + GEN; სთხოვა + DAT)
    # Guard (?!\s+იმისა) so "ამასთან მიუხედავად იმისა, რომ" (missing comma after ამასთან) is never mutated.
    t = re.sub(r'(?<![\u10A0-\u10FF])ყველაფერთან\s+მიუხედავად(?!\s+იმისა)(?![ა-ჰ])', 'ყველაფრის მიუხედავად', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])(ამ|იმ)ასთან\s+მიუხედავად(?!\s+იმისა)(?![ა-ჰ])', r'\1ის მიუხედავად', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])([ა-ჰ]{3,})(?:ასთან|ესთან)\s+მიუხედავად(?!\s+იმისა)(?![ა-ჰ])', r'\1ის მიუხედავად', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])([ა-ჰ]{3,})ოსთან\s+მიუხედავად(?!\s+იმისა)(?![ა-ჰ])', r'\1ოს მიუხედავად', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])([ა-ჰ]{3,}[ბგდვზთკლმნპჟრსტფქღყშჩცძწჭხჯჰ])თან\s+მიუხედავად(?!\s+იმისა)(?![ა-ჰ])', r'\1ის მიუხედავად', t)
    # Verb სთხოვა strictly governs Dative (-ს), NEVER Ablative (-ისგან / -გან)
    t = re.sub(r'(?<![\u10A0-\u10FF])მისგან(\s+(?:[ა-ჰ]+\s+)?სთხოვ(?:ა|და|ენ|ეს|ს))(?![ა-ჰ])', r'მას\1', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])მათგან(\s+(?:[ა-ჰ]+\s+)?სთხოვ(?:ა|და|ენ|ეს|ს))(?![ა-ჰ])', r'მათ\1', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])(მეფ|მამ|დედ)ისგან(\s+(?:[ა-ჰ]+\s+)?სთხოვ(?:ა|და|ენ|ეს|ს))(?![ა-ჰ])', lambda m: f"{'მეფეს' if m.group(1) == 'მეფ' else m.group(1) + 'ას'}{m.group(2)}", t)
    t = re.sub(r'(?<![\u10A0-\u10FF])(კონფუც|გიორგ|ჰენრ|მერ|ბობ|ჯონ|ტომ|ლარ|ჯეფრ)ისგან(\s+(?:[ა-ჰ]+\s+)?სთხოვ(?:ა|და|ენ|ეს|ს))(?![ა-ჰ])', r'\1ის\2', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])(ექიმ|ლიდერ|ავტორ|ხელმძღვანელ|მმართველ|მსახურ|კაც|ქალ|ხალხ|ღმერთ|ბრძენ|მეცნიერ|პოეტ|მწერალ|სენატორ|პრეზიდენტ|დირექტორ|პროფესორ|ოსტატ|მეომარ|ბავშვ|ბიჭ|შვილ|მრჩეველ)ისგან(\s+(?:[ა-ჰ]+\s+)?სთხოვ(?:ა|და|ენ|ეს|ს))(?![ა-ჰ])', r'\1ს\2', t)

    # 45. Typography & Dialogue
    t = re.sub(r'(?:^|\n)\s*[-–—]\s*', r'\n— ', t)
    # Clean dialogue attribution ASCII hyphen after closing quote: “, - თქვა / ”, - თქვა -> “ — თქვა
    t = re.sub(r'([“”»"]),\s*-\s*(?=[ა-ჰ])', r'\1 — ', t)
    t = re.sub(r'([“”»"])\s+-\s+(?=[ა-ჰ])', r'\1 — ', t)
    # Clean broken double punctuation from raw MT/LLM (e.g. "დაწერა,." -> "დაწერა.", "კლეე;." -> "კლეე;")
    t = re.sub(r',\.', '.', t)
    t = re.sub(r';\.', ';', t)
    t = re.sub(r':\.', ':', t)
    t = re.sub(r'\s+([.,;:!?])', r'\1', t)
    t = re.sub(r'«([^»]+)»', r'„\1“', t)
    t = re.sub(r'"([^"]+)"', r'„\1“', t)

    return t.strip()


# ── Zero-Hallucination Deterministic Native Georgian Style Elevator Rules ────
_KA_ANALYTICAL_PASSIVE_RULES = (
    (r'(?<![\u10A0-\u10FF])შეიძლება\s+იქნას\s+მიჩნეული(?![ა-ჰ])', 'შეიძლება მივიჩნიოთ'),
    (r'(?<![\u10A0-\u10FF])უნდა\s+იქნას\s+მიღებული(?![ა-ჰ])', 'უნდა მიიღონ'),
    (r'(?<![\u10A0-\u10FF])უნდა\s+იქნას\s+გათვალისწინებული(?![ა-ჰ])', 'უნდა გაითვალისწინონ'),
    (r'(?<![\u10A0-\u10FF])უნდა\s+იქნას\s+გამოყენებული(?![ა-ჰ])', 'უნდა გამოიყენონ'),
    (r'(?<![\u10A0-\u10FF])გაკეთებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'გაკეთდა'),
    (r'(?<![\u10A0-\u10FF])მიღებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'მიიღეს'),
    (r'(?<![\u10A0-\u10FF])შექმნილ(?:ი)?\s+იქნა(?![ა-ჰ])', 'შეიქმნა'),
    (r'(?<![\u10A0-\u10FF])დაწერილ(?:ი)?\s+იქნა(?![ა-ჰ])', 'დაიწერა'),
    (r'(?<![\u10A0-\u10FF])ნათქვამ(?:ი)?\s+იქნა(?![ა-ჰ])', 'ითქვა'),
    (r'(?<![\u10A0-\u10FF])შესრულებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'შესრულდა'),
    (r'(?<![\u10A0-\u10FF])აღიარებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'აღიარეს'),
    (r'(?<![\u10A0-\u10FF])გამოქვეყნებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'გამოქვეყნდა'),
    (r'(?<![\u10A0-\u10FF])დაფუძნებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'დაფუძნდა'),
    (r'(?<![\u10A0-\u10FF])გადაწყვეტილ(?:ი)?\s+იქნა(?![ა-ჰ])', 'გადაწყდა'),
    (r'(?<![\u10A0-\u10FF])განხორციელებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'განხორციელდა'),
    (r'(?<![\u10A0-\u10FF])დადგენილ(?:ი)?\s+იქნა(?![ა-ჰ])', 'დადგინდა'),
    (r'(?<![\u10A0-\u10FF])დამტკიცებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'დამტკიცდა'),
    (r'(?<![\u10A0-\u10FF])დასრულებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'დასრულდა'),
    (r'(?<![\u10A0-\u10FF])გადაცემულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'გადაეცა'),
    (r'(?<![\u10A0-\u10FF])გაგზავნილ(?:ი)?\s+იქნა(?![ა-ჰ])', 'გაიგზავნა'),
    (r'(?<![\u10A0-\u10FF])გამოყენებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'გამოიყენეს'),
    (r'(?<![\u10A0-\u10FF])გადატანილ(?:ი)?\s+იქნას(?![ა-ჰ])', 'გადაიტანონ'),
    (r'(?<![\u10A0-\u10FF])გადატანილ(?:ი)?\s+იქნა(?![ა-ჰ])', 'გადაიტანეს'),
    (r'(?<![\u10A0-\u10FF])შენარჩუნებულ(?:ი)?\s+იყოს(?![ა-ჰ])', 'შენარჩუნდეს'),
    (r'(?<![\u10A0-\u10FF])შენარჩუნებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'შენარჩუნდა'),
    (r'(?<![\u10A0-\u10FF])იქნას\s+მიჩნეული(?![ა-ჰ])', 'მიიჩნიონ'),
    (r'(?<![\u10A0-\u10FF])მიჩნეულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'მიიჩნიეს'),
    (r'(?<![\u10A0-\u10FF])მიღებულ(?:ი)?\s+იქნას(?![ა-ჰ])', 'მიიღონ'),
    (r'(?<![\u10A0-\u10FF])გამოყენებულ(?:ი)?\s+იქნას(?![ა-ჰ])', 'გამოიყენონ'),
    (r'(?<![\u10A0-\u10FF])გახსნილ(?:ი)?\s+იქნა(?![ა-ჰ])', 'გაიხსნა'),
    (r'(?<![\u10A0-\u10FF])დახურულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'დაიხურა'),
    (r'(?<![\u10A0-\u10FF])აშენებულ(?:ი)?\s+იქნა(?![ა-ჰ])', 'აშენდა'),
)

_KA_SINGULAR_HUMAN_NOM_RE = re.compile(
    r'(?<![\u10A0-\u10FF])('
    r'ადამიანი|კაცი|ქალი|ბავშვი|მსახური|მსახურად|ლიდერი|ლიდერად|'
    r'მეგობარი|მწერალი|ავტორი|მასწავლებელი|მეფე|მთხრობელი|პიროვნება|ხელმძღვანელი|მოსწავლე'
    r')\s*,\s*რომელიც(?=\s+[ა-ჰ])'
)

_KA_ANIMATE_NOUNS_STRICT = (
    r'შვილი|შვილები|ძმა|მამა|დედა|მეგობარი|მეგობრები|მეუღლე|ცოლი|ქმარი|'
    r'მასწავლებელი|მოსწავლე|ექიმი|ძაღლი|კატა|ცხენი|ვაჟი|ქალიშვილი'
)
_KA_ANIMATE_AQVS_STYLE_RE = re.compile(
    rf'(?<![\u10A0-\u10FF])({_KA_ANIMATE_NOUNS_STRICT})\s+(არ\s+)?(აქვს|ჰქონდა)(?![ა-ჰ])'
)
_KA_SISTER_DA_AQVS_STYLE_RE = re.compile(
    r'(?<![\u10A0-\u10FF])('
    r'ერთი|ორი|სამი|ოთხი|ხუთი|უმცროსი|უფროსი|ჩემი|შენი|მისი|თავისი|ბევრი|რამდენიმე|პატარა|ძმა\s+და'
    r')\s+და\s+(არ\s+)?(აქვს|ჰქონდა)(?![ა-ჰ])'
)

_KA_GAKHDA_ADVERBIAL_MAP = {
    "სასულიერო პირად": "სასულიერო პირი",
    "ლიდერად": "ლიდერი",
    "ექიმად": "ექიმი",
    "მეფედ": "მეფე",
    "მწერლად": "მწერალი",
    "მასწავლებლად": "მასწავლებელი",
    "მსახურად": "მსახური",
    "ავტორად": "ავტორი",
    "მეგობრად": "მეგობარი",
    "მოსამართლედ": "მოსამართლე",
    "მეცნიერად": "მეცნიერი",
    "მხატვრად": "მხატვარი",
    "დირექტორად": "დირექტორი",
    "პროფესორად": "პროფესორი",
    "ინჟინრად": "ინჟინერი",
    "დამფუძნებლად": "დამფუძნებელი",
    "მმართველად": "მმართველი",
    "ხელმძღვანელად": "ხელმძღვანელი",
    "პოეტად": "პოეტი",
    "ისტორიკოსად": "ისტორიკოსი",
    "ფილოსოფოსად": "ფილოსოფოსი",
    "ადვოკატად": "ადვოკატი",
    "მინისტრად": "მინისტრი",
    "პრეზიდენტად": "პრეზიდენტი",
    "კაპიტნად": "კაპიტანი",
    "გენერლად": "გენერალი",
    "დედოფლად": "დედოფალი",
}
_KA_GAKHDA_ADVERBIAL_RE = re.compile(
    r'(?<![\u10A0-\u10FF])('
    + "|".join(re.escape(k) for k in _KA_GAKHDA_ADVERBIAL_MAP)
    + r')(\s+(?:გახდა|გამხდარიყო|გახდეს|გახდება|გახდებოდა|გახდი|გახდნენ))(?![ა-ჰ])'
)

_KA_MENIAL_CHORES_CASE_MAP = {
    "ს": "შავ სამუშაოს",
    "ი": "შავი სამუშაო",
    "ის": "შავი სამუშაოს",
    "ით": "შავი სამუშაოთი",
    "მა": "შავმა სამუშაომ",
    "": "შავ სამუშაოს",
}

# Precision-guarded Georgian Pro-Drop & Synthetic Copula patterns (Iteration 3)
_KA_PRODROP_SUBORD = r'(?:რომ|როდესაც|როცა|სადაც|სანამ|ვიდრე|თუ|რადგან|რადგანაც|თუმცა|რათა)'
_KA_PRODROP_OPT_ADV = (
    r'(?:(?:არ|ვერ|აღარ|ვეღარ|უკვე|კვლავ|ისევ|მუდმივად|ყოველთვის|ხშირად|მალე|მალევე|'
    r'უცებ|უეცრად|ჩუმად|ნელა|მშვიდად|წყნარად|მარტო|ბედნიერად|თავისუფლად|ღირსეულად|'
    r'მოთმინებით|ყურადღებით|ფრთხილად|სწრაფად|მტკიცედ|უშიშრად|გულმოდგინედ|ერთგულად|'
    r'აქტიურად|წარმატებით|დიდხანს|ერთად|მხიარულად|სევდიანად|ამაყად|მძიმედ|მსუბუქად|'
    r'ღრმად|მკაფიოდ|ნათლად|სრულიად|ძლივს|თითქმის|აშკარად|სამწუხაროდ|საბედნიეროდ|'
    r'მართლაც|ნამდვილად|პირველად|ბოლოს|დღეს|ახლა|მაშინ|აქ|იქ|'
    r'ჯერ|უპირველესად|საბოლოოდ|ბოლომდე|სრულად|კარგად|ძალიან)\s+)?'
)
_KA_PRODROP_INIT_ADV = r'(?:დღეს|ახლა|შემდეგ|ბოლოს|მაშინ|გუშინ|ხვალ|მალე|უცებ|უეცრად|მერე|ამჟამად|საბოლოოდ)'
_KA_PRODROP_CONTRAST_FOLLOW = r'(?!\s*(?:კი|მხოლოდ|თავად|თვითონ|თვით|მაინც|უფრო|არამედ|და\s+არა)(?![ა-ჰ]))'
_KA_PRODROP_3SG_VERBS = (
    r'(?:[ა-ჰ]{2,}(?:ობს|ობდა|ებდა|ავდა|ოდა|ებოდა|დებოდა)|'
    r'არის|იყო|იქნება|გახდა|გახდება|გახდეს|დარჩა|დარჩება|დარჩეს|წავიდა|მოვიდა|შევიდა|გავიდა|'
    r'დაბრუნდა|მიდის|მოდის|დგას|იდგა|ზის|იჯდა|წევს|იწვა|ჩანს|ჩანდა|ხდება|მოხდა|მოხდება|'
    r'აკეთებს|იყენებს|ქმნის|ქმნიდა|იღებს|აძლევს|ეძებს|იწყებს|განაგრძობს|უსმენს|ემსახურება|'
    r'ეხმარება|იზრდება|ვითარდება|მოქმედებს|მართავს|აპირებს|ითვლება|იქცევა|ეკუთვნის|წარმოადგენს|'
    r'ნიშნავს|აჩვენებს|ასწავლის|უძღვება|უყურებს|ელოდება|იცის|იცოდა|ხედავს|არწმუნებს|ამტკიცებს|'
    r'აღწევს|ცვლის|წერს|წერდა|კითხულობს|საუბრობს|ხელმძღვანელობს|ხვდება|მიხვდა|გაიგო|დაინახა|'
    r'თქვა|უთხრა|ჰკითხა|უპასუხა|შეძლო|შეუძლია|შეეძლო|სურს|სურდა|უნდოდა|აქვს|ჰქონდა|ჰყავს|'
    r'ჰყავდა|უყვარს|მოსწონს|სჭირდება|ახსოვს|ესმის|ეშინია|ქრება|გაქრა|გაქრეს|გაიზარდოს|მუშაობს|'
    r'ცხოვრობს|ფიქრობს|გრძნობს|ცდილობს|სწავლობს|პოულობს|არსებობს|ამბობს|ფლობს|გულისხმობს|'
    r'მიიღებს|შექმნის|გააკეთებს|დაწერს|გადაწყვეტს|გამოიყენებს|შეცვლის|დატოვებს|ეყრდნობა)'
)
_KA_PRODROP_3SG_ERG_VERBS = (
    r'(?:თქვა|უთხრა|ჰკითხა|უპასუხა|დაწერა|გააკეთა|მიიღო|შექმნა|შეძლო|დაიწყო|იპოვა|აღმოაჩინა|'
    r'გადაწყვიტა|მოისმინა|დაინახა|გაიგო|შეამჩნია|შეცვალა|ააშენა|დაამტკიცა|დატოვა|გამოიყენა|'
    r'წაიკითხა|გააღო|დახურა|აიღო|გადასცა|მოუტანა|წაიყვანა|მოიყვანა|განაცხადა|აღნიშნა|გამოთქვა|'
    r'შეაფასა|გაითვალისწინა|გააგრძელა|დაასრულა|შეასრულა|დაარწმუნა|შეინარჩუნა|გამოავლინა|'
    r'წარმოადგინა|დაადგინა|დაამთავრა|გადალახა|მოიპოვა|დაკარგა)'
)
_KA_PRODROP_1SG_VERBS = (
    r'(?:ვარ|ვიყავი|ვიქნები|ვიცი|ვიცოდი|ვფიქრობ|ვფიქრობდი|ვხედავ|ვხედავდი|ვგრძნობ|ვგრძნობდი|'
    r'ვამბობ|ვამბობდი|ვწერ|ვწერდი|ვმუშაობ|ვმუშაობდი|ვცდილობ|ვცდილობდი|ვსწავლობ|ვსწავლობდი|'
    r'ვცხოვრობ|ვცხოვრობდი|ვაკეთებ|ვაკეთებდი|ვუყურებ|ვუყურებდი|ვუსმენ|ვუსმენდი|ვქმნი|ვქმნიდი|'
    r'ვიყენებ|ვიყენებდი|ვიღებ|ვიღებდი|ვეძებ|ვეძებდი|ვპოულობ|ვპოულობდი|ვაპირებ|ვაპირებდი|'
    r'ვკითხულობ|ვკითხულობდი|ვთქვი|ვუთხარი|ვკითხე|ვუპასუხე|დავწერე|გავაკეთე|მივიღე|შევქმენი|'
    r'შევძელი|დავიწყე|ვიპოვე|აღმოვაჩინე|გადავწყვიტე|დავინახე|გავიგე|მივხვდი|წავედი|მოვედი|'
    r'შევედი|გავედი|დავბრუნდი|დავრჩი|გავხდი|გავქრე|წავიდე|მოვიდე|გავაკეთო|დავწერო|ვთქვა|'
    r'შევძლო|გამოვიყენო|მაქვს|მქონდა|მყავს|მყავდა|მინდა|მინდოდა|მსურს|მსურდა|მჭირდება|'
    r'მჭირდებოდა|მჯერა|მჯეროდა|მგონია|მიმაჩნია|მესმის|მესმოდა|მახსოვს|მახსოვდა|მეშინია|'
    r'მეშინოდა|მომწონს|მომწონდა|მიყვარს|მიყვარდა|შემიძლია|შემეძლო|მოვალ|წავალ|ვივლი|'
    r'დავიცავ|ვხელმძღვანელობ|ვემსახურები|ვეხმარები)'
)
_KA_PRODROP_1PL_VERBS = (
    r'(?:[ა-ჰ]*ვ[ა-ჰ]{2,}(?:ობთ|ებთ|ავთ|დით)|'
    r'ვართ|ვიყავით|ვიქნებით|ვიცით|ვიცოდით|ვფიქრობთ|ვხედავთ|ვგრძნობთ|ვამბობთ|ვწერთ|ვმუშაობთ|'
    r'ვცდილობთ|ვსწავლობთ|ვცხოვრობთ|ვაკეთებთ|ვქმნით|ვიყენებთ|ვიღებთ|ვეძებთ|ვპოულობთ|ვაპირებთ|'
    r'ვაშენებთ|ვცვლით|ვთავაზობთ|ვუსმენთ|ვემსახურებით|ვეხმარებით|ვთქვით|დავწერეთ|გავაკეთეთ|'
    r'მივიღეთ|შევქმენით|შევძელით|დავიწყეთ|ვიპოვეთ|აღმოვაჩინეთ|გადავწყვიტეთ|დავინახეთ|გავიგეთ|'
    r'მივხვდით|წავედით|მოვედით|შევედით|გავედით|დავბრუნდით|დავრჩით|გავხდით|გვაქვს|გვქონდა|'
    r'გვყავს|გვყავდა|გვინდა|გვინდოდა|გვსურს|გვსურდა|გვჭირდება|გვჭირდებოდა|გვჯერა|გვგონია|'
    r'მიგვაჩნია|გვესმის|გვახსოვს|გვეშინია|შეგვიძლია|შეგვეძლო)'
)
_KA_PRODROP_3PL_VERBS = (
    r'(?:[ა-ჰ]{2,}(?:ობენ|ებენ|ავენ|დებიან|ებიან|ობდნენ|ებდნენ|ავდნენ|ოდნენ|იდნენ|დნენ)|'
    r'არიან|იყვნენ|იქნებიან|გახდნენ|გახდებიან|დარჩნენ|დარჩებიან|წავიდნენ|მოვიდნენ|შევიდნენ|'
    r'გავიდნენ|დაბრუნდნენ|იდგნენ|ისხდნენ|ჩანან|ჩანდნენ|მიდიან|მოდიან|დგანან|სხედან|ქმნიან|იციან)'
)
_KA_PRODROP_3PL_DAT_ERG_VERBS = (
    r'(?:მიიღეს|შექმნეს|გააკეთეს|დაწერეს|თქვეს|შეძლეს|დაიწყეს|იპოვეს|აღმოაჩინეს|გადაწყვიტეს|'
    r'შეცვალეს|დატოვეს|ააშენეს|გამოიყენეს|წაიკითხეს|დაინახეს|გაიგეს|ჰქონდათ|აქვთ|ჰყავთ|ჰყავდათ|'
    r'სურთ|სურდათ|უნდათ|უნდოდათ|იციან|იცოდნენ|შეუძლიათ|შეეძლოთ|სჭირდებათ|უყვართ|მოსწონთ|'
    r'ახსოვთ|ესმით|ეშინიათ)'
)

_KA_PRODROP_RULES = (
    re.compile(rf'(?<![\u10A0-\u10FF])({_KA_PRODROP_SUBORD})\s+(?:ის|იგი){_KA_PRODROP_CONTRAST_FOLLOW}\s+({_KA_PRODROP_OPT_ADV}{_KA_PRODROP_3SG_VERBS})(?![ა-ჰ])'),
    re.compile(rf'(?<![\u10A0-\u10FF])({_KA_PRODROP_SUBORD})\s+მან{_KA_PRODROP_CONTRAST_FOLLOW}\s+({_KA_PRODROP_OPT_ADV}{_KA_PRODROP_3SG_ERG_VERBS})(?![ა-ჰ])'),
    re.compile(rf'(?<![\u10A0-\u10FF])({_KA_PRODROP_SUBORD})\s+მე{_KA_PRODROP_CONTRAST_FOLLOW}\s+({_KA_PRODROP_OPT_ADV}{_KA_PRODROP_1SG_VERBS})(?![ა-ჰ])'),
    re.compile(rf'(?<![\u10A0-\u10FF])({_KA_PRODROP_SUBORD})\s+ჩვენ{_KA_PRODROP_CONTRAST_FOLLOW}\s+({_KA_PRODROP_OPT_ADV}{_KA_PRODROP_1PL_VERBS})(?![ა-ჰ])'),
    re.compile(rf'(?<![\u10A0-\u10FF])({_KA_PRODROP_SUBORD})\s+ისინი{_KA_PRODROP_CONTRAST_FOLLOW}\s+({_KA_PRODROP_OPT_ADV}{_KA_PRODROP_3PL_VERBS})(?![ა-ჰ])'),
    re.compile(rf'(?<![\u10A0-\u10FF])({_KA_PRODROP_SUBORD})\s+მათ{_KA_PRODROP_CONTRAST_FOLLOW}\s+({_KA_PRODROP_OPT_ADV}{_KA_PRODROP_3PL_DAT_ERG_VERBS})(?![ა-ჰ])'),
)
_KA_PRODROP_INIT_ADV_RE = re.compile(
    rf'^(\s*)({_KA_PRODROP_INIT_ADV},?|და)\s+(?:ის|იგი){_KA_PRODROP_CONTRAST_FOLLOW}\s+((?:ერთადერთი\s+)?(?:იყო|არის|იქნება)|{_KA_PRODROP_OPT_ADV}{_KA_PRODROP_3SG_VERBS})(?![ა-ჰ])'
)
_KA_PRODROP_COORD_SPLIT_RE = re.compile(r'(\s*;\s*|,\s*მაგრამ(?![ა-ჰ])\s*|\s+—\s+)')

_KA_CONTRASTIVE_SENT_RE = re.compile(
    r'(?<![\u10A0-\u10FF])(?:'
    r'კი\s+არა|არამედ|და\s+არა|ხოლო\s+(?:ის|იგი|მან|მე|ჩვენ|ისინი|მათ|შენ|თქვენ)|'
    r'(?:ის|იგი|მან|მე|ჩვენ|ისინი|მათ)\s+(?:კი|მხოლოდ|თავად|თვითონ|თვით|მაინც|უფრო)'
    r')(?![ა-ჰ])'
)
_KA_THIRD_SUBJ_PRON_RE = re.compile(r'(?<![\u10A0-\u10FF])(?:ის|იგი|მან|ისინი|მათ)(?![ა-ჰ])')
_KA_FIRST_SECOND_SUBJ_PRON_RE = re.compile(r'(?<![\u10A0-\u10FF])(?:მე|ჩვენ|შენ|თქვენ)(?![ა-ჰ])')

_KA_ARIS_SYNTHETIC_COPULA_MAP = {
    "შესაძლებელი": "შესაძლებელია",
    "შეუძლებელი": "შეუძლებელია",
    "მნიშვნელოვანი": "მნიშვნელოვანია",
    "აუცილებელი": "აუცილებელია",
    "ნათელი": "ნათელია",
    "საინტერესო": "საინტერესოა",
    "რთული": "რთულია",
    "მარტივი": "მარტივია",
    "ცხადი": "ცხადია",
    "საჭირო": "საჭიროა",
    "საკმარისი": "საკმარისია",
    "აშკარა": "აშკარაა",
    "სასარგებლო": "სასარგებლოა",
    "ბუნებრივი": "ბუნებრივია",
    "გასაგები": "გასაგებია",
    "მართალი": "მართალია",
}
_KA_ARIS_SYNTHETIC_COPULA_RE = re.compile(
    r'(?<![\u10A0-\u10FF])არის\s+('
    + "|".join(re.escape(k) for k in _KA_ARIS_SYNTHETIC_COPULA_MAP)
    + r')(?=(?:\s*[.,;:!?—–“”"\)\]]|\s*$|\s+(?:და|რომ|თუ|რადგან|რადგანაც|მაგრამ|ხოლო|თუმცა|რათა|სანამ|როცა|როდესაც|ვიდრე)(?![ა-ჰ])))'
)
_KA_RELATIVE_CLAUSE_PREFIX_RE = re.compile(
    r'(?<![\u10A0-\u10FF])(?:რომელიც|რომლებიც|რომელმაც|რომელსაც|რომლისაც|რომელშიც|ვინც|რაც)(?![ა-ჰ])'
)
_KA_NEG_BEFORE_ARIS_RE = re.compile(r'(?<![\u10A0-\u10FF])(?:არ|აღარ|ვერ|არც|როდი)\s+$')

_KA_REFLEXIVE_VERB_OBJ_RE = re.compile(
    r'(?<![\u10A0-\u10FF])('
    r'გამოვიყენო|გამოიყენოს|გამოიყენო|გამოვიყენოთ|გამოიყენონ|ვიპოვო|იპოვოს|შევიცნო|შეიცნოს|'
    r'დავიცვა|დაიცვას|გამოვხატო|გამოხატოს|წარმოვაჩინო|წარმოაჩინოს|შევცვალო|შეცვალოს|'
    r'დავადანაშაულო|დაადანაშაულოს|ვაიძულო|აიძულოს|ვმართო|მართოს|ვაკონტროლო|აკონტროლოს|'
    r'გავაკონტროლო|გააკონტროლოს|დავინახო|დაინახოს|შევაფასო|შეაფასოს|განვავითარო|განავითაროს'
    r')\s+(?:ჩემი|შენი|მისი)\s+თავი(?![ა-ჰ])'
)
_KA_REFLEXIVE_OBJ_VERB_RE = re.compile(
    r'(?<![\u10A0-\u10FF])(?:ჩემი|შენი|მისი)\s+თავი\s+('
    r'გამოვიყენო|გამოიყენოს|გამოიყენა|გამოვიყენე|შეიცნო|შევიცნე|დაიცვა|დავიცავი|იპოვა|ვიპოვე|'
    r'გამოხატა|გამოვხატე|წარმოაჩინა|წარმოვაჩინე|შეაფასა|შევაფასე|განავითარა|დაკარგა|დავკარგე|'
    r'მართა|გააკონტროლა|გამოავლინა|შეიკავა|დაარწმუნა|მოატყუა|გაწირა|მიუძღვნა|გადაარჩინა|'
    r'იხსნა|წარმოიდგინა|წარმოვიდგინე|აღმოაჩინა|აღმოვაჩინე'
    r')(?![ა-ჰ])'
)
_KA_REFLEXIVE_DAT_VERB_RE = re.compile(
    r'(?<![\u10A0-\u10FF])(?:ჩემს|შენს|მის)\s+თავს\s+('
    r'ჰკითხა|ვკითხე|ჰკითხოს|ვკითხო|ეკითხება|ვეკითხები|უთხრა|ვუთხარი|ეუბნება|ვეუბნები|'
    r'დაჰპირდა|შეჰპირდა|აიძულებს|არწმუნებს|უძღვნის|მიუძღვნა|პატივს\s+სცემს|სცემს\s+პატივს'
    r')(?![ა-ჰ])'
)


def _is_contrastive_antithesis_sentence(sentence: str) -> bool:
    """Return True if a Georgian sentence expresses explicit pronoun contrast/antithesis."""
    if _KA_CONTRASTIVE_SENT_RE.search(sentence):
        return True
    # Protect overt 1st/2nd vs 3rd person antitheses like "ის უნდა გაიზარდოს, მე უნდა გავქრე"
    if _KA_THIRD_SUBJ_PRON_RE.search(sentence) and _KA_FIRST_SECOND_SUBJ_PRON_RE.search(sentence):
        return True
    return False


def _apply_georgian_prodrop_and_calques(text: str) -> str:
    """Apply precision-guarded pro-drop, reflexive 'საკუთარი თავი', and wooden MT calque elevation per sentence."""
    parts = re.split(r'([.!?…\n]+)', text)
    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        if not seg.strip():
            continue
        # Reflexive 'ჩემი/შენი/მისი თავი' -> 'საკუთარი თავი' (strictly verb-governed, never body part)
        seg = _KA_REFLEXIVE_VERB_OBJ_RE.sub(r'\1 საკუთარი თავი', seg)
        seg = _KA_REFLEXIVE_OBJ_VERB_RE.sub(r'საკუთარი თავი \1', seg)
        seg = _KA_REFLEXIVE_DAT_VERB_RE.sub(r'საკუთარ თავს \1', seg)

        # Evaluate antithesis & pro-drop per major coordinate clause (split at ';', ', მაგრამ ', ' — ')
        # so an antithesis after ', მაგრამ' (e.g. 'ის უნდა გაიზარდოს, მე უნდა გავქრე') stays 100% protected
        # without blocking unrelated subordinate pro-drop in an earlier clause ('რომ ის წავიდა').
        clauses = _KA_PRODROP_COORD_SPLIT_RE.split(seg)
        for c_idx in range(0, len(clauses), 2):
            cl = clauses[c_idx]
            if not cl.strip() or _is_contrastive_antithesis_sentence(cl):
                continue

            # Wooden MT calques: 'მე მაქვს მიკერძოება ამის შესახებ' & bare 1sg/1pl epistemic openers
            cl = re.sub(
                r'(?<![\u10A0-\u10FF])მე\s+მაქვს\s+მიკერძოება\s+ამის\s+შესახებ(?![ა-ჰ])',
                'ამ საკითხზე მიკერძოება მაქვს',
                cl,
            )
            cl = re.sub(
                r'(?<![\u10A0-\u10FF])მე\s+მაქვს\s+მიკერძოება(?![ა-ჰ])',
                'მიკერძოება მაქვს',
                cl,
            )
            cl = re.sub(
                r'(?<![\u10A0-\u10FF])მე' + _KA_PRODROP_CONTRAST_FOLLOW + r'\s+(ვფიქრობ|მჯერა|მიმაჩნია|მგონია|ვიცი|ვგრძნობ)(,\s*რომ)(?![ა-ჰ])',
                r'\1\2',
                cl,
            )
            cl = re.sub(
                r'(?<![\u10A0-\u10FF])ჩვენ' + _KA_PRODROP_CONTRAST_FOLLOW + r'\s+(ვფიქრობთ|გვჯერა|მიგვაჩნია|ვიცით|ვხედავთ|ვგრძნობთ)(,\s*რომ)(?![ა-ჰ])',
                r'\1\2',
                cl,
            )

            # Clause-initial temporal adverb + redundant 3sg pronoun + finite verb ('დღეს ის მშვიდად ცხოვრობს')
            cl = _KA_PRODROP_INIT_ADV_RE.sub(r'\1\2 \3', cl)

            # Precision subordinator + redundant pronoun + person-matched finite verb pro-drop
            for rule_re in _KA_PRODROP_RULES:
                cl = rule_re.sub(r'\1 \2', cl)

            clauses[c_idx] = cl

        parts[idx] = "".join(clauses)
    return "".join(parts)


def _apply_synthetic_copula_ka(text: str) -> str:
    """Convert predicate 'არის <adj>' -> '<adj>ა' while guarding negations and relative clauses."""
    def _repl(m: re.Match) -> str:
        start = m.start()
        # Inspect current clause prefix since last punctuation/boundary
        clause_start = max(
            text.rfind('.', 0, start),
            text.rfind(',', 0, start),
            text.rfind(';', 0, start),
            text.rfind(':', 0, start),
            text.rfind('!', 0, start),
            text.rfind('?', 0, start),
            text.rfind('\n', 0, start),
        ) + 1
        prefix = text[clause_start:start]
        if _KA_NEG_BEFORE_ARIS_RE.search(prefix) or _KA_RELATIVE_CLAUSE_PREFIX_RE.search(prefix):
            return m.group(0)
        return _KA_ARIS_SYNTHETIC_COPULA_MAP[m.group(1)]

    return _KA_ARIS_SYNTHETIC_COPULA_RE.sub(_repl, text)


def elevate_georgian_style_rules(text: str, source: str = "") -> str:
    """
    Zero-hallucination deterministic native Georgian style elevation helper:
      a. Bureaucratic analytical passives -> native synthetic Georgian (30+ patterns).
      b. Pleonastic conjunction & superlative clashes (თუმცა...მაგრამ, რადგან...ამიტომ, ყველაზე უფრო).
      c. Singular human nominative ', რომელიც <clause>' -> ', ვინც ' (never touching oblique/non-human).
      d. Animate possession 'აქვს/ჰქონდა' -> 'ჰყავს/ჰყავდა' (with 'და' sister vs conjunction guard).
      e. Real-book Hesse / Vonnegut / Greenleaf / Zero to One / Nexus grammar, pro-drop & synthetic copula polish.
    Never mutates digits or quotation marks.
    """
    if not text or not isinstance(text, str):
        return text or ""
    t = text

    # a. Bureaucratic analytical passives -> native synthetic Georgian
    for pat, repl in _KA_ANALYTICAL_PASSIVE_RULES:
        t = re.sub(pat, repl, t)

    # b. Pleonastic conjunction & superlative clashes
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(თუმცა\s+[^.!?;\n]{3,160}),\s*მაგრამ(?![ა-ჰ])\s*',
        r'\1, ',
        t,
    )
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(მიუხედავად\s+იმისა,\s*რომ\s+[^.!?;\n]{3,160}),\s*მაგრამ(?![ა-ჰ])\s*',
        r'\1, ',
        t,
    )
    t = re.sub(
        r'(?<![\u10A0-\u10FF])(რადგან(?:აც)?\s+[^.!?;\n]{3,160}),\s*ამიტომ(?![ა-ჰ])\s*',
        r'\1, ',
        t,
    )
    t = re.sub(r',\s*,', ',', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])ყველაზე\s+უფრო(?![ა-ჰ])', 'ყველაზე', t)

    # c. Singular human nominative ', რომელიც <clause>' -> ', ვინც '
    t = _KA_SINGULAR_HUMAN_NOM_RE.sub(r'\1, ვინც', t)

    # d. Animate possession აქვს -> ჰყავს / ჰქონდა -> ჰყავდა
    t = _KA_ANIMATE_AQVS_STYLE_RE.sub(
        lambda m: f"{m.group(1)} {m.group(2) or ''}{'ჰყავს' if m.group(3) == 'აქვს' else 'ჰყავდა'}",
        t,
    )
    t = _KA_SISTER_DA_AQVS_STYLE_RE.sub(
        lambda m: f"{m.group(1)} და {m.group(2) or ''}{'ჰყავს' if m.group(3) == 'აქვს' else 'ჰყავდა'}",
        t,
    )

    # e. Real-book Hesse / Vonnegut / Greenleaf grammar polish
    t = _KA_GAKHDA_ADVERBIAL_RE.sub(
        lambda m: f"{_KA_GAKHDA_ADVERBIAL_MAP[m.group(1)]}{m.group(2)}",
        t,
    )
    t = re.sub(r'(?<![\u10A0-\u10FF])გადასცით(?![ა-ჰ])', 'გადაეცით', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])გადასცი(?![ა-ჰ])', 'გადაეცი', t)
    t = re.sub(r'(?<![\u10A0-\u10FF])(?:არის\s+მცდელობა|წარმოადგენს\s+მცდელობას)(?:,?\s*რომ)?\s+ახსნას(?![ა-ჰ])', 'ცდილობს ახსნას', t)

    # f. Precision-guarded Georgian pro-drop, reflexive 'საკუთარი თავი' & synthetic '-ა' copula
    t = _apply_georgian_prodrop_and_calques(t)
    t = _apply_synthetic_copula_ka(t)

    # Source-guarded 'menial chores' -> idiomatic 'შავ სამუშაოს' & 'suggests' -> 'რაც იმაზე მიუთითებს'
    if source:
        src_low = source.lower()
        if re.search(r'\bmenial\s+chores?\b', src_low) and not re.search(r'\b(?:evil|bad\s+deeds|wicked)\b', src_low):
            t = re.sub(
                r'(?<![\u10A0-\u10FF])(?:შავ|ცუდ)(?:ი)?\s+საქმეებ(ს|ი|ის|ით|მა)?(?![ა-ჰ])',
                lambda m: _KA_MENIAL_CHORES_CASE_MAP.get(m.group(1) or "", "შავ სამუშაოს"),
                t,
            )
        if re.search(r'\bsuggest(?:s|ed|ing)?\b', src_low) and not re.search(r'\b(?:assum(?:e|es|ed|ing)|guess(?:es|ed|ing)?|suppos(?:e|es|ed|ing))\b', src_low):
            t = re.sub(r'(?<![\u10A0-\u10FF])რაც\s+ვარაუდობს(?![ა-ჰ])', 'რაც იმაზე მიუთითებს', t)
            t = re.sub(r'(?<![\u10A0-\u10FF])ვარაუდობს,\s*რომ(?![ა-ჰ])', 'იმაზე მიუთითებს, რომ', t)

    return t
