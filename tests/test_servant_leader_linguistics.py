# -*- coding: utf-8 -*-
"""
Comprehensive TDD suite for Deep Georgian & English Linguistics, Chapter Context,
and PDF/OCR upgrades driven by the 4-chapter real-book audit of Robert K. Greenleaf's
*The Servant as Leader* (Pages 1-28), with strict zero-false-positive guards across
medical, tech/finance, historical, literary, and colloquial dialogue domains.
"""
import pytest

from app.chapter_context import (
    POLYSEME_LEXICON,
    build_chapter_context_brief,
    audit_chapter_cohesion,
)
from app.english_linguistics import clean_english_ocr, rescue_corrupted_english_ocr
from app.pdf_processor import clean_page_text, strip_running_headers_footers
from app.text_integrity import polish_georgian_literary_syntax, translation_is_valid
from app.translation_engine import (
    clean_georgian_morphology,
    diagnose_georgian_translation,
    repair_source_aligned_georgian,
    synthesize_georgian_morphology,
)


# ---------------------------------------------------------------------------
# 1. BUG-P0-1: Zero Engine Self-Corruption in polish_georgian_literary_syntax
# ---------------------------------------------------------------------------
def test_polish_preserves_adamiani_copula_predicates_genitive_postpositions_and_nom_ma_nouns():
    valid_samples = [
        "როდესაც ადამიანი ფხიზლობს, მაშინ ადამიანი ხედავს და ადამიანი განაგრძობს შრომას.",
        "ეს შეიძლება მნიშვნელოვანი იყოს, ნაკლოვანი იყოს, დიდი იყოს ან უკეთესი იყოს.",
        "სისტემა კორუმპირებული ჩანს.",
        "საკუთარი ბუნებიდან და სულიერი დინამიკიდან გამომდინარე, საკუთარი თავისთვის და ბუნებრივი მსახურისთვის უკეთესი საზოგადოებისკენ მიისწრაფვის.",
        "ოპტიმალური შესრულებისთვის ეს არის ძალიან მარტივი მიდგომა და მოდუნებული მიდგომა.",
        "ახალი რეფორმა, დიდი სხდომა და სწორი აღქმა მნიშვნელოვანია.",
    ]
    for s in valid_samples:
        polished = polish_georgian_literary_syntax(s)
        assert polished == s, f"Self-corruption detected:\n  IN:  {s}\n  OUT: {polished}"


def test_polish_still_truncates_true_dative_adjectives_and_repairs_legacy_scars():
    assert "უცნობ სივრცეში" in polish_georgian_literary_syntax("უცნობი სივრცეში")
    assert "დიდ ქალაქში" in polish_georgian_literary_syntax("დიდი ქალაქში")
    assert "უცნობ ადამიანს" in polish_georgian_literary_syntax("უცნობი ადამიანს")
    assert "მარტივი მიდგომა" in polish_georgian_literary_syntax("ძალიან მარტივმა მიდგომა")
    assert "ადამიანი ფხიზლობს" in polish_georgian_literary_syntax("როდესაც ადამიან ფხიზლობს")
    assert "მნიშვნელოვანი იყოს" in polish_georgian_literary_syntax("ეს მნიშვნელოვან იყოს")


# ---------------------------------------------------------------------------
# 2. BUG-P0-2 & P0-3: Leadership/Ethics Essay Domain, Polysemes & Clean Roster
# ---------------------------------------------------------------------------
def test_leadership_ethics_essay_domain_polysemes_and_clean_roster():
    essay = (
        "The Servant as Leader\n\n"
        "The Servant as Leader Page 2\n"
        "The central figure of the story is Leo who accompanies the party as the servant.\n"
        "For both the art of withdrawal is useful. One must endure the pressure and seek alleviation of tension.\n"
        "John Woolman is known to the world of scholarship for his journal, a literary classic.\n"
        "Several trustees share a common purpose in the institution. The nurse was in charge of the ward.\n"
        "Not much else counts if the society fails to choose order over chaos.\n"
        "A King once asked Confucius for advice; Robert K. Greenleaf cites Hermann Hesse and Albert Camus.\n"
        "SERVANT AND LEADER\n"
        "The Servant as Leader Page 3\n"
    )
    brief = build_chapter_context_brief(essay, source_lang="en", target_lang="ka", book_title="The Servant as Leader")
    assert brief["domain"] == "leadership_ethics_essay"
    assert brief["register"] == "philosophical_essay"

    pmap = {p["lemma"]: p["ka"] for p in brief["polysemes"]}
    assert pmap["figure"] == "ფიგურა/სილუეტი"
    assert pmap["count"] == "მნიშვნელობა აქვს"
    assert pmap["order"] == "წესრიგი"
    assert pmap["withdrawal"] == "განრიდება/განმარტოება"
    assert pmap["scholarship"] == "მეცნიერება/სამეცნიერო სამყარო"
    assert pmap["journal"] == "დღიური"
    assert pmap["pressure"] == "ზეწოლა/დაძაბულობა"
    assert pmap["tension"] == "დაძაბულობა"
    assert pmap["trustee"] == "მეურვე"
    assert pmap["charge"] == "პასუხისმგებლობა/ხელმძღვანელობა"
    assert pmap["shares"] == "გაზიარება"

    # Character roster must contain real people and ZERO heading/footer/role noise
    char_names = {c["name"] for c in brief["characters"]}
    for bad in ("Servant", "Servant And", "Leader", "Page", "Institution", "Society", "Are", "Create"):
        assert bad not in char_names, f"Roster polluted by {bad}: {char_names}"
    assert "Servant And" not in brief["allcaps_names"]


def test_sculpture_two_figures_never_overwritten_as_metrics():
    # Even if a chapter context mistakenly locked figure => რიცხვი, sculpture/two figures MUST be protected!
    fake_fin_ctx = {"polysemes": [{"lemma": "figure", "ka": "რიცხვი"}]}
    src = "His final confrontation is with a small transparent sculpture two figures joined together."
    ka = "მისი საბოლოო დაპირისპირებაა პატარა გამჭვირვალე სკულპტურასთან, სადაც ორი ფიგურა ერთმანეთს უერთდება."
    repaired = repair_source_aligned_georgian(src, ka, chapter_context=fake_fin_ctx)
    assert "ორი ფიგურა" in repaired
    assert "მაჩვენებელ" not in repaired

    # Legitimate financial revenue figures STILL get repaired when financial signals exist
    src_fin = "The exact quarterly revenue figure rose to $4.2 billion."
    ka_fin = "კვარტალური შემოსავლის ზუსტი ფიგურა 4.2 მილიარდ დოლარამდე გაიზარდა."
    rep_fin = repair_source_aligned_georgian(src_fin, ka_fin, chapter_context=fake_fin_ctx)
    assert "მაჩვენებელი" in rep_fin


# ---------------------------------------------------------------------------
# 3. BUG-P0-4 & P0-5: Zero Diagnostic False Positives + Archaic Script Guard
# ---------------------------------------------------------------------------
def test_zero_false_positives_on_valid_georgian_masdars_and_datova():
    src = "He left the data behind and now has access to the archive."
    ka = "მან მონაცემები დატოვა და ახლა არქივზე წვდომა აქვს."
    diag = diagnose_georgian_translation(src, ka)
    rules = {i["rule"] for i in diag["issues"]}
    assert "ergative_named_intransitive_or_poss" not in rules
    assert "false_friend" not in rules
    assert diag["needs_repair"] is False


def test_archaic_mkhedruli_gibberish_rejected_and_flagged():
    src = "for more information contact the center."
    gibberish = "ოჲგვფვ ჱნადჲგა, დამატებითი ინფორმაციისთვის მიმართეთ ცენტრს."
    assert translation_is_valid(src, gibberish, "ka") is False
    diag = diagnose_georgian_translation(src, gibberish)
    assert "archaic_georgian_gibberish" in {i["rule"] for i in diag["issues"]}
    assert diag["critical_count"] >= 1

    # Literary Georgian paragraph separator ჻ (U+10FB) must NOT be falsely rejected
    valid_para_sep = "დამატებითი ინფორმაციისთვის მიმართეთ ცენტრს჻"
    assert translation_is_valid(src, valid_para_sep, "ka") is True


# ---------------------------------------------------------------------------
# 4. Georgian Case Government, Ergative Concord, Genitive დროის & Wrappers
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "src,bad_ka,expected_rule,expected_fix_substr",
    [
        (
            "He remained partly despite Wythe's influence.",
            "ის ნაწილობრივ დარჩა უაითის გავლენასთან მიუხედავად.",
            "postposition_case_miukhedavad",
            "უაითის გავლენის მიუხედავად",
        ),
        (
            "A King once asked Confucius' advice on thieves.",
            "ერთხელ ბატონი მეფე კონფუცისგან სთხოვა რჩევა.",
            "ablative_with_stkhova",
            "მეფემ კონფუცის სთხოვა",
        ),
        (
            "Confucius answered wisely.",
            "კონფუცი უპასუხა ბრძნულად.",
            "nominative_subject_stkhova",
            "კონფუციმ უპასუხა",
        ),
        (
            "A college president once said so.",
            "კოლეჯის პრესიდენტი ერთხელ თქვა ასე.",
            "nominative_subject_stkhova",
            "პრეზიდენტმა ერთხელ თქვა",
        ),
        (
            "In Here, Not Out There\nA King once asked Confucius.",
            "„აქ, არა იქ“ სათაურით, ერთხელ მეფემ კონფუცის სთხოვა.",
            "hallucinated_heading_wrapper",
            "აქ, არა იქ\n\nერთხელ",
        ),
        (
            "This paper is an attempt to explain.",
            "ეს ნაშრომი არის მცდელობას, ახსნას მიზეზები.",
            "dative_predicate_after_aris",
            "არის მცდელობა,",
        ),
        (
            "He must grow, I must disappear.",
            "მას უნდა გაიზარდოს, მე უნდა გავქრე.",
            "dative_mas_deontic_intrans",
            "ის უნდა გაიზარდოს",
        ),
        (
            "A non-servant who wants to be a servant.",
            "არამსახური, რომელიც სურს მსახურად გახდეს.",
            "nominative_romelits_experiencer",
            "რომელსაც სურს",
        ),
        (
            "Their influence is felt across society.",
            "მათმა გავლენა მთელ საზოგადოებაში იგრძნობა.",
            "ergative_possessive_matma",
            "მათი გავლენა",
        ),
        (
            "The urgent problems of our times.",
            "ჩვენი დროს გადაუდებელი პრობლემები.",
            "genitive_drois_as_dros",
            "ჩვენი დროის",
        ),
        (
            "After a short time he returned.",
            "მოკლე დროს შემდეგ ის დაბრუნდა.",
            "genitive_drois_as_dros",
            "დროის შემდეგ",
        ),
    ],
)
def test_georgian_case_government_and_concord_detected_and_repaired(src, bad_ka, expected_rule, expected_fix_substr):
    diag = diagnose_georgian_translation(src, bad_ka)
    rules = {i["rule"] for i in diag["issues"]}
    assert expected_rule in rules, f"Expected {expected_rule} for {bad_ka}, got {rules}"
    repaired = repair_source_aligned_georgian(src, bad_ka)
    assert expected_fix_substr in repaired, f"Expected {expected_fix_substr!r} in {repaired!r}"


def test_miukhedavad_guard_protects_amastan_miukhedavad_imisa():
    src = "Moreover, despite the fact that he agreed, nothing changed."
    ka = "ამასთან მიუხედავად იმისა, რომ დათანხმდა, არაფერი შეცვლილა."
    diag = diagnose_georgian_translation(src, ka)
    assert "postposition_case_miukhedavad" not in {i["rule"] for i in diag["issues"]}
    assert repair_source_aligned_georgian(src, ka) == ka


def test_legitimate_titled_source_does_not_strip_sataurit():
    src = 'He wrote an essay titled "In Here, Not Out There".'
    ka = "„აქ, არა იქ“ სათაურით, მან ესე დაწერა."
    diag = diagnose_georgian_translation(src, ka)
    assert "hallucinated_heading_wrapper" not in {i["rule"] for i in diag["issues"]}


# ---------------------------------------------------------------------------
# 5. Catastrophic Lexical Collapses, Essay False Friends & Proper Names
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "src,bad_ka,expected_substr,forbidden_substr",
    [
        ("The point of mentioning George Wythe is clear.", "გეორგ უაითის მითითების მიზანი ცხადია.", "ჯორჯ უაითის", "გეორგ"),
        ("Camus leaves us with a final testament.", "კამუსმა ბოლო ანდერძი დაგვიტოვა.", "კამიუმ", "კამუსმა"),
        ("George Wythe lived in Williamsburg near Monticello.", "გეორგ უაითი ვილამსფორში ცხოვრობდა, მონტიცელოსთან ახლოს.", "უილიამსბურგში", "ვილამსფორ"),
        ("Ken Kesey wrote the novel.", "კენ ქესემ რომანი დაწერა.", "კენ კიზიმ", "ქესემ"),
        ("Several trustees sustain a common purpose.", "რამდენიმე დამნაშავე საერთო მიზანს ინარჩუნებს.", "მეურვე", "დამნაშავ"),
        ("The art of withdrawal is useful for leaders.", "გადასვენების ხელოვნება ლიდერებისთვის სასარგებლოა.", "განრიდების", "გადასვენებ"),
        ("Helping the potential servant-leader emerge.", "პოტენციურ სერვანტ-დამთავრებელს დაეხმარონ.", "მსახურ-ლიდერს", "სერვანტ"),
        ("Some coercive power is overt and brutal.", "ზოგი ბაძის ძალა ღიაა და ბრწყინვალია.", "იძულებითი", "ბაძის"),
        ("Some coercive power is overt and brutal.", "ზოგი ბაძის ძალა ღიაა და ბრწყინვალია.", "სასტიკია", "ბრწყინვალ"),
        ("Joy is inward, it is generated inside.", "სიამაყე შიდაა, ის შიგნით იბადება.", "სიხარული", "სიამაყე"),
        ("If you were not covetous, they would not steal.", "თუ არ იყავით ლოცვითი, ისინი არ მოიპარავდნენ.", "ხარბი", "ლოცვითი"),
        ("He is known to the world of scholarship for his journal.", "ის ცნობილია სტიპენდიის სამყაროში თავისი ჟურნალით.", "სამეცნიერო სამყაროში", "სტიპენდი"),
        ("He is known to the world of scholarship for his journal.", "ის ცნობილია სტიპენდიის სამყაროში თავისი ჟურნალით.", "თავისი დღიურით", "ჟურნალით"),
        ("A set of choices that give one the best performance.", "არჩევნების სისტემა საუკეთესო შედეგს იძლევა.", "არჩევანის", "არჩევნების"),
        ("He had to endure the pressure.", "მას წნევა უნდა აეტანა.", "ზეწოლა", "წნევა"),
        ("Alleviation of tension helps communities.", "ძაბვის შერბილება თემებს ეხმარება.", "დაძაბულობის", "ძაბვის"),
        ("Through the bias of conventional morality.", "ჩვეულებრივი მორალის ბიოსის მიხედვით.", "მიკერძოების", "ბიოსის"),
        ("Persuasion — sometimes one man at a time.", "დარწმუნება — ზოგჯერ ერთი კაცი ერთდროულად.", "თითო ადამიანი ჯერზე", "ერთდროულად"),
        ("A face-to-face group builds trust.", "სახის-სახის ჯგუფი ნდობას აშენებს.", "პირისპირ", "სახის-სახის"),
        ("In his early and middle twenties he began writing.", "ოცდაათი წლის დასაწყისსა და შუა წლებში წერა დაიწყო.", "ოციანი წლების", "ოცდაათი წლის"),
    ],
)
def test_servant_leader_lexical_and_name_repairs(src, bad_ka, expected_substr, forbidden_substr):
    diag = diagnose_georgian_translation(src, bad_ka)
    assert diag["needs_repair"] is True, f"Expected needs_repair=True for {src} / {bad_ka}"
    repaired = repair_source_aligned_georgian(src, bad_ka)
    assert expected_substr in repaired, f"Expected {expected_substr!r} in {repaired!r}"
    assert forbidden_substr not in repaired, f"Did not expect {forbidden_substr!r} in {repaired!r}"


def test_source_guards_prevent_false_positives_in_other_domains():
    # German Georg -> გეორგ MUST NOT be turned into ჯორჯ
    src_de = "Georg Wilhelm Friedrich Hegel lectured in Berlin."
    ka_de = "გეორგ ვილჰელმ ფრიდრიხ ჰეგელი ბერლინში ლექციებს კითხულობდა."
    assert repair_source_aligned_georgian(src_de, ka_de) == ka_de

    # Medical blood pressure -> წნევა MUST NOT be turned into ზეწოლა
    src_med = "The patient's blood pressure stabilized at 120/80."
    ka_med = "პაციენტის არტერიული წნევა 120/80-ზე დასტაბილურდა."
    assert repair_source_aligned_georgian(src_med, ka_med) == ka_med

    # Elections -> არჩევნები MUST NOT be turned into არჩევანი
    src_pol = "Voters faced difficult choices during the national elections."
    ka_pol = "ამომრჩევლებს ეროვნული არჩევნების დროს რთული არჩევანი ჰქონდათ."
    assert repair_source_aligned_georgian(src_pol, ka_pol) == ka_pol

    # Pride + joy -> სიამაყე MUST NOT be overwritten
    src_pj = "He spoke with pride and joy."
    ka_pj = "მან სიამაყითა და სიხარულით ისაუბრა."
    assert repair_source_aligned_georgian(src_pj, ka_pj) == ka_pj

    # Tuition scholarship -> სტიპენდია MUST NOT be overwritten
    src_sch = "She won a full tuition scholarship to the university."
    ka_sch = "მან უნივერსიტეტში სრული სტიპენდია მოიპოვა."
    assert repair_source_aligned_georgian(src_sch, ka_sch) == ka_sch

    # Electrical high-tension wire -> ძაბვა MUST NOT be overwritten
    src_el = "Warning: high-tension electrical voltage wire ahead."
    ka_el = "გაფრთხილება: წინ მაღალი ძაბვის ელექტროსადენია."
    assert repair_source_aligned_georgian(src_el, ka_el) == ka_el


def test_guillemets_and_recurring_typos_normalized():
    raw = "ჩვენ ვიციტ, რომ არცნობიერი იმპერფექტული პერსუაზია და ემერჯენციები ახლახანს გამოჩნდა «ტექსტში»."
    repaired = repair_source_aligned_georgian("Test sentence.", raw)
    assert "ვიცით" in repaired
    assert "არაცნობიერი" in repaired
    assert "არასრულყოფილი" in repaired
    assert "დარწმუნება" in repaired
    assert "საგანგებო ვითარებები" in repaired
    assert "ახლახან " in repaired
    assert "„ტექსტში“" in repaired
    assert "«" not in repaired and "»" not in repaired


# ---------------------------------------------------------------------------
# 6. PDF Processor & English OCR Scars (BUG-P1-1)
# ---------------------------------------------------------------------------
def test_pdf_strip_running_headers_footers_normalizes_varying_page_numbers():
    pages = [
        f"Opening line of page {i}.\nMiddle body prose continues naturally.\nThe Servant as Leader Page {i}"
        for i in range(2, 9)
    ]
    cleaned = strip_running_headers_footers(pages)
    for idx, page in enumerate(cleaned, start=2):
        assert f"The Servant as Leader Page {idx}" not in page
        assert f"Opening line of page {idx}." in page


def test_pdf_clean_page_text_preserves_compounds_and_english_ocr_rescues_scars():
    raw_pdf = "True servant-\nleaders act with high-\nlevel care in day-\nto-day life."
    cleaned_page = clean_page_text(raw_pdf)
    assert "servant-leaders" in cleaned_page
    assert "high-level" in cleaned_page
    assert "day-to-day" in cleaned_page

    ocr_dirty = (
        "The Servant as Leader Page 7\n"
        "True servant-Ieaders develop high-Ievel in- sights and peoplebuilding habits.\n"
        "It is plausiblyargued that servantfirst institutions endure in the hereand-now.\n"
        "The Servant as Leader Page 8\n"
    )
    cleaned_ocr = clean_english_ocr(ocr_dirty)
    assert "Page 7" not in cleaned_ocr
    assert "Page 8" not in cleaned_ocr
    assert "servant-leaders" in cleaned_ocr
    assert "high-level" in cleaned_ocr
    assert "insights" in cleaned_ocr
    assert "people-building" in cleaned_ocr
    assert "plausibly argued" in cleaned_ocr
    assert "servant-first" in cleaned_ocr
    assert "here-and-now" in cleaned_ocr

    # Valid English prose mentioning a page number must NOT be stripped!
    valid_en = "See Page 7 for the full quote from Hermann Hesse."
    assert "See Page 7" in clean_english_ocr(valid_en)


# ---------------------------------------------------------------------------
# 7. Phase 2 Live-Verification Hotfixes (Modal უნდა, Title-Case EN Leak, Glossary Filter, withdrawal->განრიდება)
# ---------------------------------------------------------------------------
def test_modal_unda_optative_never_flagged_or_corrupted_to_dative():
    """EX10 regression: 'ის უნდა გაიზარდოს' (modal must + optative) requires Nominative 'ის', NEVER Dative 'მას'."""
    valid_modal_sentences = [
        ("He must grow, I must disappear.", "ის უნდა გაიზარდოს, მე უნდა გავქრე."),
        ("He must certainly grow.", "ის აუცილებლად უნდა გაიზარდოს."),
        ("He must be a servant first.", "ის უნდა იყოს ჯერ მსახური."),
        ("He must remain vigilant.", "ის უნდა დარჩეს ფხიზელი."),
        ("He must work honestly.", "ის უნდა მუშაობდეს პატიოსნად."),
        ("He must become stronger.", "ის უნდა უფრო ძლიერი გახდეს."),
        ("He must not surrender.", "ის უნდა არ დანებდეს."),
        ("He must grow.", "იგი უნდა გაიზარდოს."),
    ]
    for src, ka in valid_modal_sentences:
        diag = diagnose_georgian_translation(src, ka)
        rules = {iss["rule"] for iss in diag["issues"]}
        assert "nominative_experiencer" not in rules, f"False positive on modal უნდა: {ka} -> {diag}"
        assert "nominative_igi_aorist_or_exp" not in rules, f"False positive on modal იგი უნდა: {ka} -> {diag}"
        polished = polish_georgian_literary_syntax(ka)
        assert not polished.startswith("მას "), f"Polish corrupted modal 'ის უნდა' to 'მას უნდა': {ka} -> {polished}"

    # Genuine desire experiencer ('ის უნდა წიგნი' / 'ის უნდოდა წასვლა') MUST still be flagged!
    bad_desire = diagnose_georgian_translation("He wants a book.", "ის უნდა წიგნი.")
    assert "nominative_experiencer" in {iss["rule"] for iss in bad_desire["issues"]}
    bad_past_desire = diagnose_georgian_translation("He wanted peace.", "ის უნდოდა სიმშვიდე.")
    assert "nominative_experiencer" in {iss["rule"] for iss in bad_past_desire["issues"]}


def test_title_case_english_heading_leak_flagged_inside_georgian_prose():
    """EX09 regression: Title-Case untranslated English heading like '\"In Here, Not Out There\"' MUST be flagged."""
    leaked_ka = '„In Here, Not Out There“ — ეს სათაური მიუთითებს, რომ ნამდვილი ცვლილება ადამიანის შიგნით იწყება.'
    diag = diagnose_georgian_translation(
        '"In Here, Not Out There" — this heading points out that real change starts inside a person.',
        leaked_ka,
    )
    rules = {iss["rule"] for iss in diag["issues"]}
    assert "english_phrase_leak" in rules, f"Expected english_phrase_leak for Title-Case heading leak: {diag}"
    assert diag["needs_repair"] is True

    # Genuine glossary-approved Latin terms or 2-word proper names without stopwords must NOT false-positive
    clean_ka = "რობერტ გრინლიფი და ჟურნალი New York Times აღნიშნავენ, რომ ლიდერობა პასუხისმგებლობაა."
    diag_clean = diagnose_georgian_translation(
        "Robert Greenleaf and the New York Times note that leadership is responsibility.",
        clean_ka,
    )
    assert "english_phrase_leak" not in {iss["rule"] for iss in diag_clean["issues"]}


def test_glossary_placeholder_filter_and_withdrawal_gayvana_repair():
    from app.translation_engine import _sanitize_glossary_mappings

    raw_llm_glossary = {
        "EnglishTerm": "GeorgianSpelling",
        "source_term": "georgian_translation",
        "Robert Greenleaf": "რობერტ გრინლიფი",
        "George Wythe": "ჯორჯ უაითი",
    }
    cleaned = _sanitize_glossary_mappings(raw_llm_glossary)
    assert "EnglishTerm" not in cleaned
    assert "source_term" not in cleaned
    assert cleaned == {
        "Robert Greenleaf": "რობერტ გრინლიფი",
        "George Wythe": "ჯორჯ უაითი",
    }

    # Chapter-context withdrawal => განრიდება/განმარტოება repairs გაყვანა/გამოყვანა -> განრიდება
    essay_ctx = {
        "domain": "leadership_ethics_essay",
        "polysemes": [{"lemma": "withdrawal", "ka": "განრიდება/განმარტოება"}],
    }
    repaired = repair_source_aligned_georgian(
        "The ability to withdraw and reorient oneself is vital; periodic withdrawal renews clarity.",
        "გაყვანისა და საკუთარი თავის ხელახალი ორიენტაციის უნარი სასიცოცხლოა; პერიოდული გამოყვანა აზროვნებას წმენდს.",
        chapter_context=essay_ctx,
    )
    assert "განრიდების" in repaired, f"Expected გაყვანის -> განრიდების in: {repaired}"
    assert "განრიდება" in repaired, f"Expected გამოყვანა -> განრიდება in: {repaired}"

    # Negative guard: banking / military withdrawal must NOT be rewritten to განრიდება
    bank_ka = "ბანკიდან თანხის გაყვანა დასრულდა."
    assert (
        repair_source_aligned_georgian(
            "The bank cash withdrawal was completed.",
            bank_ka,
            chapter_context=essay_ctx,
        )
        == bank_ka
    )
