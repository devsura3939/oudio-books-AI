# -*- coding: utf-8 -*-
"""
Iteration 3 Comprehensive TDD Suite:
1. Natural Georgian Pro-Drop, Reflexive 'საკუთარი თავი', Synthetic Copula 'არის + adj -> -ა',
   and Expanded 'გახდა + -ად' Elevation (EN_KA_2 >= 92, EN_KA_3 >= 93, strict contrast/negation guards)
2. Modern Nonfiction Domains ('technology_ai_business', 'history_information_networks') for
   Zero to One & Nexus, Domain Glossaries, Source-Triggered Chunk Locks & Anti-Calque Repairs
3. Cross-Worker Redis BookTranslationMemory Sync (`engbot:btm:{book_id}`, 24h TTL, first-write-wins, fail-open)
4. Deep KA -> EN Literary & Conversational Idioms (85+ table) & New Paronym Locks (ხელი/ხევი, წიგნი/ციხე, ბარი/ბაღი, გული/გუნდი)
5. Python <-> JS Parity Verification (`static/georgian-linguistics.js` & `static/english-linguistics.js`)
6. Autonomous Rule Packs: `active_pack_ka` v47 (1,250+ items, 1,150+ cases, 100.0%, 0 QA FPs, <=60 prompt blocks)
   & `active_pack_en` v13 (260+ items, 235+ cases, 100.0%, 0 QA FPs, <=60 prompt blocks, ZERO monarch leaks)
"""
import json
import subprocess
from pathlib import Path

import pytest

import app.translation_engine as te
from app.chapter_context import (
    NONFICTION_DOMAIN_GLOSSARY,
    build_chapter_context_brief,
)
from app.english_linguistics import (
    KA_PARONYM_LOCKS,
    KA_TO_EN_IDIOMS,
    clean_ka_to_en_translation,
    diagnose_english_translation,
    score_english_fluency,
)
from app.text_integrity import elevate_georgian_style_rules, translation_is_valid
from app.training_engine import (
    PACK_LIMITS,
    apply_pack,
    evaluate_pack,
    load_active_pack,
    load_benchmark_cases,
    validate_item,
)
from app.translation_engine import (
    BookTranslationMemory,
    build_chunk_targeted_hints,
    elevate_georgian_native_style,
    repair_source_aligned_georgian,
    score_georgian_fluency,
)

REPO_DIR = Path(__file__).resolve().parent.parent
NODE_BIN = Path(r"C:\Users\Anania Light Laptop\Downloads\Blue Ocean\.tools\node\node.exe")


# ---------------------------------------------------------------------------
# 1. Natural Georgian Pro-Drop, Reflexive, Synthetic Copula & Fluency Lift
# ---------------------------------------------------------------------------
def test_georgian_prodrop_lifts_en_ka_2_and_en_ka_3_fluency_with_contrast_guards():
    # EN_KA_2 realistic Greenleaf / Servant-Leader raw MT passage (pronoun density ~6.5%, flu <= 86)
    en_ka_2_src = (
        'In 1970, I have a bias about this which suggests how to use myself in service. '
        'When he works quietly and when he listens first, people see that he leads through humility. '
        'Because they trust his quiet example, the group grows stronger while he does the menial chores.'
    )
    en_ka_2_raw = (
        '1970 წელს მე მაქვს მიკერძოება ამის შესახებ, რაც ვარაუდობს, როგორ გამოვიყენო ჩემი თავი მსახურებაში. '
        'როდესაც ის მუშაობს ჩუმად და როდესაც ის უსმენს პირველად, ხალხი ხედავს, რომ ის უძღვება თავმდაბლობით. '
        'რადგან ისინი ენდობიან მშვიდ მაგალითს, ჯგუფი ძლიერდება, სანამ ის ასრულებს შავ საქმეებს.'
    )
    fl_before_2 = score_georgian_fluency(en_ka_2_src, en_ka_2_raw)
    assert fl_before_2["metrics"]["pronoun_density"] > 5.0
    assert fl_before_2["score"] <= 88

    en_ka_2_elev = elevate_georgian_native_style(en_ka_2_raw, source=en_ka_2_src)
    fl_after_2 = score_georgian_fluency(en_ka_2_src, en_ka_2_elev)

    assert "ამ საკითხზე მიკერძოება მაქვს" in en_ka_2_elev
    assert "როგორ გამოვიყენო საკუთარი თავი" in en_ka_2_elev
    assert "რაც იმაზე მიუთითებს" in en_ka_2_elev
    assert "შავ სამუშაოს" in en_ka_2_elev
    assert "როდესაც მუშაობს" in en_ka_2_elev
    assert "რომ უძღვება" in en_ka_2_elev
    assert "1970" in en_ka_2_elev
    assert translation_is_valid(en_ka_2_src, en_ka_2_elev, "ka")
    assert fl_after_2["metrics"]["pronoun_density"] <= 3.2
    assert fl_after_2["score"] >= 92, f"Expected EN_KA_2 flu >= 92, got {fl_after_2}"

    # EN_KA_3 realistic literary prose passage (pronoun density ~6%, flu <= 89)
    en_ka_3_src = (
        'After long years, the traveler became a judge in the valley where he lives now. '
        'People knew that he thinks deeply and that they live peacefully when he speaks at the council. '
        'It is important that we work together before the winter storms arrive.'
    )
    en_ka_3_raw = (
        'გრძელი წლების შემდეგ მოგზაური მოსამართლედ გახდა ხეობაში, სადაც ის ცხოვრობს ახლა. '
        'ხალხმა იცოდა, რომ ის ფიქრობს ღრმად და რომ ისინი ცხოვრობენ მშვიდად, როდესაც ის საუბრობს საბჭოზე. '
        'ეს არის მნიშვნელოვანი, რომ ჩვენ ვმუშაობთ ერთად, სანამ ზამთრის ქარიშხალი მოვა.'
    )
    fl_before_3 = score_georgian_fluency(en_ka_3_src, en_ka_3_raw)
    assert fl_before_3["metrics"]["pronoun_density"] > 5.0
    assert fl_before_3["score"] <= 89

    en_ka_3_elev = elevate_georgian_native_style(en_ka_3_raw, source=en_ka_3_src)
    fl_after_3 = score_georgian_fluency(en_ka_3_src, en_ka_3_elev)

    assert "მოსამართლე გახდა" in en_ka_3_elev
    assert "სადაც ცხოვრობს" in en_ka_3_elev
    assert "რომ ფიქრობს" in en_ka_3_elev
    assert "რომ ცხოვრობენ" in en_ka_3_elev
    assert "ეს მნიშვნელოვანია," in en_ka_3_elev
    assert "რომ ვმუშაობთ" in en_ka_3_elev
    assert fl_after_3["metrics"]["pronoun_density"] <= 3.2
    assert fl_after_3["score"] >= 93, f"Expected EN_KA_3 flu >= 93, got {fl_after_3}"


def test_georgian_prodrop_strict_contrast_antithesis_and_object_guards():
    protected_cases = [
        # Contrastive antithesis (1st vs 3rd person): NEVER touch!
        "ის უნდა გაიზარდოს, მე უნდა გავქრე.",
        "თუ ის გაიზრდება, მე უნდა გავქრე.",
        # Contrastive particles immediately following pronoun: NEVER touch!
        "ყველამ იცის, რომ ის კი არ წავიდა, არამედ დარჩა.",
        "მჯერა, რომ ის თავად მიიღებს გადაწყვეტილებას.",
        "მჯერა, რომ ის თვითონ შეძლებს ამის გაკეთებას.",
        "ჩანს, რომ ის მხოლოდ უსმენს და არ საუბრობს.",
        "ვიცით, რომ ის მაინც მოვა საღამოს.",
        # Demonstrative 'ის' before noun (NOT verb): NEVER drop!
        "ვიცი, რომ ის წიგნებს კითხულობს.",
        # Dative object 'მათ' ("to them") before 3sg verb: NEVER drop!
        "ლიდერი ზრუნავს, რომ მათ დაეხმაროს.",
        # Literal body part 'ჩემი თავი': NEVER turn into 'საკუთარი თავი'!
        "დილიდან ჩემი თავი ძალიან მტკივა.",
    ]
    for sentence in protected_cases:
        out = elevate_georgian_style_rules(sentence)
        assert out == sentence, f"Guard violated! Input={sentence!r} -> Output={out!r}"


def test_synthetic_copula_aris_adj_and_negation_relative_guards():
    # Positive synthetic copula conversions
    for adj, synth in (
        ("შესაძლებელი", "შესაძლებელია"),
        ("მნიშვნელოვანი", "მნიშვნელოვანია"),
        ("აუცილებელი", "აუცილებელია"),
        ("ნათელი", "ნათელია"),
        ("საინტერესო", "საინტერესოა"),
        ("რთული", "რთულია"),
        ("მარტივი", "მარტივია"),
        ("ცხადი", "ცხადია"),
    ):
        assert elevate_georgian_native_style(f"ეს არის {adj}.") == f"ეს {synth}."
        assert elevate_georgian_native_style(f"ეს არის {adj}, რომ ყველამ იცოდეს.") == f"ეს {synth}, რომ ყველამ იცოდეს."

    # Strict guards: negation, relative clauses, attributive adjectives before nouns!
    guarded = [
        "ეს არ არის შესაძლებელი.",
        "ეს აღარ არის მნიშვნელოვანი.",
        "ეს ვერ არის ნათელი.",
        "ეს არც არის აუცილებელი.",
        "საკითხი, რომელიც არის მნიშვნელოვანი, დღეს განვიხილოთ.",
        "თემა, რომელიც ჩვენთვის არის საინტერესო, ვრცლად აიხსნა.",
        "ის, რაც არის ცხადი, დამატებით მტკიცებას არ საჭიროებს.",
        "ეს არის მნიშვნელოვანი ნაბიჯი.",
    ]
    for sent in guarded:
        assert elevate_georgian_native_style(sent) == sent, f"Copula guard violated on {sent!r}"


def test_expanded_gakhda_adverbial_roles():
    draft = (
        "მეფედ გახდა, მასწავლებლად გახდა, მოსამართლედ გახდა, "
        "მეცნიერად გახდა, მხატვრად გახდა, ექიმად გახდა და დირექტორად გახდა."
    )
    out = elevate_georgian_native_style(draft)
    for expected in (
        "მეფე გახდა",
        "მასწავლებელი გახდა",
        "მოსამართლე გახდა",
        "მეცნიერი გახდა",
        "მხატვარი გახდა",
        "ექიმი გახდა",
        "დირექტორი გახდა",
    ):
        assert expected in out, f"Missing {expected!r} in {out!r}"


# ---------------------------------------------------------------------------
# 2. Zero to One & Nexus Nonfiction Domains, Glossary, Chunk Locks & Repairs
# ---------------------------------------------------------------------------
def test_nonfiction_domains_zero_to_one_and_nexus_detection_and_glossary():
    zto_text = (
        "In Silicon Valley, startups built on proprietary technology follow the power law of venture capital. "
        "Founders seek a creative monopoly with strong network effects, alignment, and positive feedback loops "
        "rather than destructive competition."
    )
    zto_brief = build_chapter_context_brief(zto_text, source_lang="en", target_lang="ka", book_title="Zero to One")
    assert zto_brief["domain"] == "technology_ai_business"
    assert zto_brief["register"] == "analytical_tech_nonfiction"
    zto_terms = dict(zto_brief["domain_glossary_hits"])
    assert zto_terms["power law"] == "ხარისხობრივი კანონი"
    assert zto_terms["venture capital"] == "ვენჩურული კაპიტალი"
    assert zto_terms["feedback loop"] == "უკუკავშირის მარყუჟი"
    assert "Domain Terms:" in zto_brief["brief_text"]
    assert "NONFICTION_DOMAIN_GLOSSARY" and "power law" in NONFICTION_DOMAIN_GLOSSARY["technology_ai_business"]

    nexus_text = (
        "From clay tablets and the printing press to modern algorithms, every information network relies on "
        "bureaucracy, mythology, and fictional entities. Without a strong self-correcting mechanism, "
        "mass propaganda and witch hunts can hijack democracy and totalitarian networks alike."
    )
    nexus_brief = build_chapter_context_brief(nexus_text, source_lang="en", target_lang="ka", book_title="Nexus")
    assert nexus_brief["domain"] == "history_information_networks"
    assert nexus_brief["register"] == "analytical_historical_nonfiction"
    nx_terms = dict(nexus_brief["domain_glossary_hits"])
    assert nx_terms["printing press"] == "საბეჭდი დაზგა"
    assert nx_terms["self-correcting mechanism"] == "თვითკორექტირებადი მექანიზმი"
    assert nx_terms["witch hunt"] == "კუდიანებზე ნადირობა"
    assert nx_terms["information network"] == "საინფორმაციო ქსელი"
    assert nx_terms["fictional entity"] == "ფიქციური სუბიექტი"

    # Chunk targeted hints for nonfiction EN->KA terms
    hints = build_chunk_targeted_hints(
        "The printing press and venture capital follow a power law with a self-correcting feedback loop.",
        "en",
        "ka",
    )
    assert "ხარისხობრივი კანონი" in hints
    assert "უკუკავშირის მარყუჟი" in hints
    assert "ვენჩურული კაპიტალი" in hints
    assert "საბეჭდი დაზგა" in hints
    assert "თვითკორექტირებადი" in hints

    # Deterministic nonfiction calque repairs
    repaired = repair_source_aligned_georgian(
        "Venture capital obeys the power law, economies of scale, and a self-correcting feedback loop; "
        "earlier the printing press fueled a witch hunt.",
        "სარისკო დედაქალაქი ემორჩილება ძალაუფლების კანონს, მასშტაბის ეკონომიკას და თვითგამასწორებელ "
        "გამოხმაურების მარყუჟს; ადრე ბეჭდვითი პრესა ჯადოქრებზე ნადირობას აღვივებდა.",
    )
    assert "ვენჩურული კაპიტალი" in repaired
    assert "ხარისხობრივი კანონს" in repaired
    assert "მასშტაბის ეფექტი" in repaired
    assert "თვითკორექტირებად" in repaired
    assert "უკუკავშირის მარყუჟს" in repaired
    assert "საბეჭდი დაზგა" in repaired
    assert "კუდიანებზე ნადირობას" in repaired


# ---------------------------------------------------------------------------
# 3. Cross-Worker Redis BookTranslationMemory Sync (Mocked Redis)
# ---------------------------------------------------------------------------
class _FakeRedis:
    def __init__(self):
        self.store = {}
        self.ttls = {}

    def get(self, key):
        return self.store.get(key)

    def setex(self, key, ttl, value):
        self.store[key] = value
        self.ttls[key] = ttl
        return True

    def delete(self, key):
        self.store.pop(key, None)
        self.ttls.pop(key, None)
        return 1


class _BrokenRedis:
    def get(self, key):
        raise RuntimeError("redis connection lost")

    def setex(self, key, ttl, value):
        raise RuntimeError("redis connection lost")

    def delete(self, key):
        raise RuntimeError("redis connection lost")


def test_book_translation_memory_redis_cross_worker_sync_and_fail_open(monkeypatch):
    fake_redis = _FakeRedis()
    monkeypatch.setattr(te, "get_redis_client", lambda: fake_redis)

    # Worker #1 records Chapter 1 anchor & entity locks
    worker1_btm = BookTranslationMemory(max_books=8, max_anchors_per_book=10)
    ok = worker1_btm.record_chapter_anchor(
        "book-multi-worker-42",
        "Kaelen Thorne watched the Glassweaver shape molten light in the quiet hall.",
        "კელენ თორნი მშვიდ დარბაზში უყურებდა, როგორ ძერწავდა შუშის მქსოველი გამდნარ სინათლეს.",
        source_lang="en",
        target_lang="ka",
        qa_score=99,
    )
    assert ok is True
    assert "engbot:btm:book-multi-worker-42" in fake_redis.store
    assert fake_redis.ttls["engbot:btm:book-multi-worker-42"] == 86400

    # Worker #3 starts with completely empty RAM and reads through from Redis!
    worker3_btm = BookTranslationMemory(max_books=8, max_anchors_per_book=10)
    locks_w3 = worker3_btm.get_entity_locks("book-multi-worker-42", source_lang="en", target_lang="ka")
    assert locks_w3.get("Kaelen Thorne") == "კელენ თორნი"
    assert locks_w3.get("Glassweaver") == "შუშის მქსოველი"

    anchors_w3 = worker3_btm.get_anchors("book-multi-worker-42", source_lang="en", target_lang="ka")
    assert len(anchors_w3) == 1
    assert "კელენ თორნი" in anchors_w3[0]["tgt"]

    hits_w3 = worker3_btm.retrieve(
        "book-multi-worker-42",
        "Later Kaelen Thorne asked the Glassweaver for help.",
        source_lang="en",
        target_lang="ka",
    )
    assert len(hits_w3) == 1

    # First-write-wins across workers: Worker #2 recording drifting spelling must NOT overwrite Worker #1 locks!
    worker2_btm = BookTranslationMemory(max_books=8, max_anchors_per_book=10)
    worker2_btm.record_chapter_anchor(
        "book-multi-worker-42",
        "In chapter two, Kaelen Thorne met the Glassweaver by the bridge.",
        "მეორე თავში კაელენ სორნმა ხიდთან მინის მქსოველი გაიცნო.",
        source_lang="en",
        target_lang="ka",
        qa_score=97,
    )
    worker4_btm = BookTranslationMemory(max_books=8, max_anchors_per_book=10)
    locks_w4 = worker4_btm.get_entity_locks("book-multi-worker-42", source_lang="en", target_lang="ka")
    assert locks_w4.get("Kaelen Thorne") == "კელენ თორნი"
    assert locks_w4.get("Glassweaver") == "შუშის მქსოველი"
    assert len(worker4_btm.get_anchors("book-multi-worker-42")) == 2

    # Fail-open resilience: broken Redis must NEVER crash local memory operations
    monkeypatch.setattr(te, "get_redis_client", lambda: _BrokenRedis())
    resilient_btm = BookTranslationMemory(max_books=8, max_anchors_per_book=10)
    assert resilient_btm.record_chapter_anchor(
        "book-failopen",
        "Kaelen Thorne watched the Glassweaver in the courtyard.",
        "კელენ თორნი ეზოში შუშის მქსოველს უყურებდა.",
        qa_score=98,
    ) is True
    assert resilient_btm.get_entity_locks("book-failopen").get("Glassweaver") == "შუშის მქსოველი"
    assert len(resilient_btm.get_anchors("book-failopen")) == 1
    resilient_btm.clear("book-failopen")
    assert resilient_btm.get_anchors("book-failopen") == []


# ---------------------------------------------------------------------------
# 4. Deep KA -> EN Idioms, Paronyms & Python <-> JS Parity
# ---------------------------------------------------------------------------
def test_ka_to_en_expanded_idioms_paronyms_and_chunk_locks():
    assert len(KA_TO_EN_IDIOMS) >= 85
    for lemma in ("ხელი", "ხევი", "წიგნი", "ციხე", "ბარი", "ბაღი", "გული", "გუნდი"):
        assert lemma in KA_PARONYM_LOCKS, f"Missing Iteration 3 paronym lock: {lemma}"
        assert KA_PARONYM_LOCKS[lemma].get("forms") and KA_PARONYM_LOCKS[lemma].get("hint")

    idiom_cases = [
        ("ამ ამბის შემდეგ გული დასწყდა.", "After this news, his heart broke off.", "felt disappointed"),
        ("მან სიმართლეს თვალი გაუსწორა.", "He straightened his eye to the truth.", "faced squarely"),
        ("გიორგიმ ფეხი აითრია წასვლაზე.", "Giorgi pulled up his foot on leaving.", "dragged his feet"),
        ("მან ამ საქმეს კბილი დაადგა.", "He put his tooth on that estate.", "set his sights on"),
        ("ამის გაგონებაზე გულზე მოეშვა.", "Hearing this, it loosened on her heart.", "felt a wave of relief"),
        ("ელჩი ხელცარიელი დაბრუნდა.", "The envoy returned hand-empty.", "empty-handed"),
        ("მცველმა უკან არ დაიხია.", "The guard did not step back behind.", "did not back down"),
        ("ბოლოს ამ საქმეს თავი მოაბა.", "Finally she tied a head to the task.", "managed to finish"),
        ("მოსამართლემ შუბლი შეიკრა.", "The judge tied his forehead.", "furrowed his brow"),
        ("გამარჯვების შემდეგ ცაზე ფრინავდა.", "After the victory she was flying on the sky.", "was over the moon"),
        ("მეზობელმა ხელი გაუმართა მგზავრს.", "The neighbor straightened a hand for the traveler.", "lent a helping hand to"),
        ("ქალმა ბრბოში ძმას თვალი მოჰკრა.", "The woman struck an eye on her brother.", "caught sight of"),
        ("დარბაზში უცნაურ ამბავს ყური მოჰკრა.", "In the hall he struck an ear on the news.", "overheard"),
        ("წერილის კითხვისას გული შეეკუმშა.", "Reading the letter, her heart shrank.", "her heart sank"),
        ("მისმა ხმამ ჩაუწყდა.", "His voice snapped off.", "His voice broke"),
        ("ხელმძღვანელმა ამას ყურადღება არ მიაქცია.", "The leader did not turn attention to this.", "paid no attention to"),
    ]
    for ka_src, bad_en, expected_en in idiom_cases:
        # Handle slight Georgian phrasing variation for voice broke
        src_clean = "საუბრისას ხმა ჩაუწყდა." if "ჩაუწყდა" in ka_src else ka_src
        diag = diagnose_english_translation(src_clean, bad_en)
        assert any(i["rule"] == "ka_to_en_idiom_calque" for i in diag["issues"]), f"Missed calque on {src_clean!r} / {bad_en!r}"
        fixed = clean_ka_to_en_translation(src_clean, bad_en)
        assert expected_en.lower() in fixed.lower(), f"Expected {expected_en!r} in {fixed!r}"

    # Paronym detections & repairs: ხევი, ციხე, ბაღი
    fixed_khev = clean_ka_to_en_translation("მდინარე ღრმა ხევში მიედინებოდა.", "The river flowed through the deep hand.")
    assert "deep gorge" in fixed_khev.lower()
    fixed_tsikh = clean_ka_to_en_translation("უძველესი ციხე კლდეზე იდგა.", "The ancient book stood on the cliff.")
    assert "ancient fortress" in fixed_tsikh.lower()
    fixed_bag = clean_ka_to_en_translation("აყვავებულ ბაღში ვსეირნობდით.", "We strolled in the blooming bar.")
    assert "blooming garden" in fixed_bag.lower()

    # Chunk locks fire on new KA->EN idioms and distinctive paronyms while keeping neutral chunk empty
    hints_ka = build_chunk_targeted_hints("გიორგიმ შუბლი შეიკრა, მაგრამ უკან არ დაიხია და სიმართლეს თვალი გაუსწორა.", "ka", "en")
    assert "furrowed one's brow" in hints_ka
    assert "did not back down" in hints_ka
    assert "faced squarely" in hints_ka
    assert "gorge/ravine" in build_chunk_targeted_hints("მდინარე ხევში მიედინება.", "ka", "en")
    assert "fortress/prison" in build_chunk_targeted_hints("ციხე მთაზე დგას.", "ka", "en")
    assert build_chunk_targeted_hints("წიგნი მაგიდაზე დევს.", "ka", "en") == ""


def test_python_and_js_linguistics_iter3_parity():
    assert NODE_BIN.exists(), f"Node binary not found at {NODE_BIN}"
    script = r"""
    const assert = require('node:assert/strict');
    const ka = require('./static/georgian-linguistics.js');
    const en = require('./static/english-linguistics.js');

    // 1. JS Georgian pro-drop, synthetic copula, reflexive & guards
    const elevated = ka.elevateGeorgianNativeStyle(
        'მე მაქვს მიკერძოება ამის შესახებ, რაც ვარაუდობს, როგორ გამოვიყენო ჩემი თავი. ' +
        'როდესაც ის მუშაობს, მოსამართლედ გახდა. ეს არის მნიშვნელოვანი. ეს არ არის შესაძლებელი.',
        'I have a bias about this which suggests how to use myself.'
    );
    assert.ok(elevated.includes('ამ საკითხზე მიკერძოება მაქვს'));
    assert.ok(elevated.includes('საკუთარი თავი'));
    assert.ok(elevated.includes('რაც იმაზე მიუთითებს'));
    assert.ok(elevated.includes('როდესაც მუშაობს'));
    assert.ok(elevated.includes('მოსამართლე გახდა'));
    assert.ok(elevated.includes('ეს მნიშვნელოვანია.'));
    assert.ok(elevated.includes('ეს არ არის შესაძლებელი.'));

    // Contrastive antithesis guard
    const anti = 'ის უნდა გაიზარდოს, მე უნდა გავქრე.';
    assert.equal(ka.elevateGeorgianNativeStyle(anti), anti);

    // Nonfiction calque repairs in JS
    const nf = ka.repairSourceAlignedGeorgian(
        'Venture capital follows the power law and a self-correcting feedback loop; the printing press fueled a witch hunt.',
        'სარისკო დედაქალაქი ემორჩილება ძალაუფლების კანონს და თვითგამასწორებელ გამოხმაურების მარყუჟს; ბეჭდვითი პრესა ჯადოქრებზე ნადირობას აღვივებდა.'
    );
    assert.ok(nf.includes('ვენჩურული კაპიტალი'));
    assert.ok(nf.includes('ხარისხობრივი კანონს'));
    assert.ok(nf.includes('უკუკავშირის მარყუჟს'));
    assert.ok(nf.includes('საბეჭდი დაზგა'));
    assert.ok(nf.includes('კუდიანებზე ნადირობას'));

    // 2. JS KA->EN expanded idioms & paronyms
    assert.ok(en.KA_TO_EN_IDIOMS.length >= 85);
    for (const k of ['ხელი', 'ხევი', 'წიგნი', 'ციხე', 'ბარი', 'ბაღი', 'გული', 'გუნდი']) {
        assert.ok(en.KA_PARONYM_LOCKS[k], 'Missing JS paronym ' + k);
    }
    const fixedEn = en.cleanKaToEnTranslation(
        'მოსამართლემ შუბლი შეიკრა, უკან არ დაიხია და სიმართლეს თვალი გაუსწორა; ელჩი ხელცარიელი დაბრუნდა.',
        'The judge tied his forehead, did not step back behind and straightened his eye to the truth; the envoy returned hand-empty.'
    );
    assert.ok(fixedEn.includes('furrowed his brow'));
    assert.ok(fixedEn.includes('did not back down'));
    assert.ok(fixedEn.includes('faced squarely'));
    assert.ok(fixedEn.includes('empty-handed'));
    console.log('JS_PARITY_OK');
    """
    proc = subprocess.run(
        [str(NODE_BIN), "-e", script],
        cwd=str(REPO_DIR),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"JS parity failed: stdout={proc.stdout}\nstderr={proc.stderr}"
    assert "JS_PARITY_OK" in proc.stdout


# ---------------------------------------------------------------------------
# 5. Autonomous Rule Packs: KA v47 & EN v13 Evaluation & Safety Invariants
# ---------------------------------------------------------------------------
def test_active_pack_ka_v47_100_percent_and_limits():
    pack = load_active_pack("ka")
    cases = load_benchmark_cases("ka")

    assert pack["version"] == 47
    assert len(pack["items"]) >= 1250, f"Expected >= 1,250 KA items, got {len(pack['items'])}"
    assert len(cases) >= 1150, f"Expected >= 1,150 KA cases, got {len(cases)}"

    pb_count = sum(1 for it in pack["items"] if it.get("type") == "prompt_block")
    assert pb_count <= PACK_LIMITS["max_prompt_blocks"] == 60

    iter3_items = [it for it in pack["items"] if str(it.get("id", "")).startswith("ka-iter3-")]
    assert len(iter3_items) >= 85
    for it in iter3_items:
        ok, err = validate_item(it, "ka")
        assert ok, f"KA iter3 item {it['id']} failed validation: {err}"

    res = evaluate_pack(pack, cases)
    assert res["score"] == 100.0, f"KA v47 score {res['score']} != 100.0 | failures={res['failures'][:5]}"
    assert res["passed"] == res["total"] == len(cases)
    assert res["qa_false_positives"] == 0

    # Spot-check v47 transformations
    assert apply_pack("ვიცი, რომ ის მუშაობს.", pack["items"], "translate") == "ვიცი, რომ მუშაობს."
    assert apply_pack("ეს არის მნიშვნელოვანი.", pack["items"], "translate") == "ეს მნიშვნელოვანია."
    assert apply_pack("ეს არ არის მნიშვნელოვანი.", pack["items"], "translate") == "ეს არ არის მნიშვნელოვანი."
    assert apply_pack("power law", pack["items"], "translate") == "ხარისხობრივი კანონი"
    assert apply_pack("printing press", pack["items"], "translate") == "საბეჭდი დაზგა"


def test_active_pack_en_v13_100_percent_limits_and_zero_monarch_leaks():
    pack = load_active_pack("en")
    cases = load_benchmark_cases("en")

    assert pack["version"] == 13
    assert len(pack["items"]) >= 260, f"Expected >= 260 EN items, got {len(pack['items'])}"
    assert len(cases) >= 235, f"Expected >= 235 EN cases, got {len(cases)}"

    pb_count = sum(1 for it in pack["items"] if it.get("type") == "prompt_block")
    assert pb_count <= PACK_LIMITS["max_prompt_blocks"] == 60

    iter3_items = [it for it in pack["items"] if str(it.get("id", "")).startswith("en-iter3-")]
    assert len(iter3_items) >= 55
    for it in pack["items"]:
        ok, err = validate_item(it, "en")
        assert ok, f"EN v13 item {it.get('id')} failed validation: {err}"
        if it.get("type") == "prompt_block":
            txt = str(it.get("text") or it.get("replacement") or "")
            for bad in ("Queen Tamar", "King Tamar", "David the Builder", "King David", "King Vakhtang", "King Erekle"):
                assert bad not in txt, f"EN prompt_block {it.get('id')} leaks unrelated monarch {bad!r}!"
            if str(it.get("id", "")).startswith("en-iter3-"):
                for bad_author in ("Rustaveli", "Vazha-Pshavela"):
                    assert bad_author not in txt, f"EN iter3 prompt_block {it.get('id')} leaks {bad_author!r}!"

    res = evaluate_pack(pack, cases)
    assert res["score"] == 100.0, f"EN v13 score {res['score']} != 100.0 | failures={res['failures'][:5]}"
    assert res["passed"] == res["total"] == len(cases)
    assert res["qa_false_positives"] == 0

    # Spot-check v13 transformations
    assert apply_pack("The judge tied his forehead.", pack["items"], "translate") == "The judge furrowed his brow."
    assert apply_pack("The envoy returned hand-empty.", pack["items"], "translate") == "The envoy returned empty-handed."
    assert apply_pack("ხელცარიელი", pack["items"], "translate") == "empty-handed"
