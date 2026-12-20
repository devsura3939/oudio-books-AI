# -*- coding: utf-8 -*-
"""
TDD suite for Iteration 2 Backend Native Style Elevator, Source-Triggered Chunk-Lock
Micro-Hints, Deterministic Cross-Chapter BookTranslationMemory Entity Enforcer,
and v11ctx cache bump.
"""
import inspect
import time
import pytest
import httpx

import app.translation_engine as te
from app.text_integrity import elevate_georgian_style_rules, translation_is_valid
from app.chapter_context import (
    audit_chapter_cohesion,
    extract_bilingual_entity_locks,
    unify_georgian_entity_term,
)
from app.translation_engine import (
    BOOK_TRANSLATION_MEMORY,
    BookTranslationMemory,
    build_chunk_targeted_hints,
    elevate_georgian_native_style,
    repair_source_aligned_georgian,
    score_georgian_fluency,
    select_active_pack_prompt_blocks,
    translate_text,
    translate_with_kona,
)


# ---------------------------------------------------------------------------
# 1. Zero-Hallucination Deterministic Native Georgian Style Elevator
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bureaucratic,expected",
    [
        ("სამუშაო გაკეთებულ იქნა დროულად.", "გაკეთდა"),
        ("გადაწყვეტილება მიღებულ იქნა გუშინ.", "მიიღეს"),
        ("ახალი სისტემა შექმნილ იქნა.", "შეიქმნა"),
        ("წიგნი დაწერილ იქნა 1959 წელს.", "დაიწერა"),
        ("ეს სიტყვა ნათქვამ იქნა სიჩუმეში.", "ითქვა"),
        ("დავალება შესრულებულ იქნა ზუსტად.", "შესრულდა"),
        ("მისი ღვაწლი აღიარებულ იქნა.", "აღიარეს"),
        ("სტატია გამოქვეყნებულ იქნა გაზეთში.", "გამოქვეყნდა"),
        ("ორდენი დაფუძნებულ იქნა საუკუნის წინ.", "დაფუძნდა"),
        ("საკითხი გადაწყვეტილ იქნა ერთხმად.", "გადაწყდა"),
        ("რეფორმა განხორციელებულ იქნა მალე.", "განხორციელდა"),
        ("მიზეზი დადგენილ იქნა გამოძიებით.", "დადგინდა"),
        ("წესდება დამტკიცებულ იქნა საბჭოზე.", "დამტკიცდა"),
        ("მშენებლობა დასრულებულ იქნა შემოდგომაზე.", "დასრულდა"),
        ("წერილი გადაცემულ იქნა ადრესატს.", "გადაეცა"),
        ("შეტყობინება გაგზავნილ იქნა დილით.", "გაიგზავნა"),
        ("ეს ხერხი გამოყენებულ იქნა ბრძოლაში.", "გამოიყენეს"),
        ("სხდომა გადატანილ იქნას ხვალისთვის.", "გადაიტანონ"),
        ("წესრიგი შენარჩუნებულ იყოს ყველგან.", "შენარჩუნდეს"),
        ("ეს პრინციპი იქნას მიჩნეული მთავარად.", "მიიჩნიონ"),
    ],
)
def test_elevate_analytical_passives_to_synthetic_georgian(bureaucratic, expected):
    out = elevate_georgian_native_style(bureaucratic)
    assert expected in out
    assert "იქნა" not in out
    assert "იქნას" not in out


def test_elevate_pleonastic_conjunctions_and_superlatives():
    s1 = "თუმცა გზა ძალიან რთული იყო, მაგრამ მოგზაურები მაინც წინ მიიწევდნენ."
    o1 = elevate_georgian_native_style(s1)
    assert "თუმცა გზა ძალიან რთული იყო, მოგზაურები" in o1
    assert "მაგრამ" not in o1

    s2 = "მიუხედავად იმისა, რომ ქარი ძლიერად უბერავდა, მაგრამ გემმა გზა განაგრძო."
    o2 = elevate_georgian_native_style(s2)
    assert "მიუხედავად იმისა, რომ ქარი ძლიერად უბერავდა, გემმა" in o2
    assert "მაგრამ" not in o2

    s3 = "რადგან წვიმდა, ამიტომ ყველანი შინ დავრჩით."
    o3 = elevate_georgian_native_style(s3)
    assert "რადგან წვიმდა, ყველანი შინ დავრჩით." == o3
    assert "ამიტომ" not in o3

    s4 = "ეს არის ყველაზე უფრო მნიშვნელოვანი გაკვეთილი."
    o4 = elevate_georgian_native_style(s4)
    assert "ყველაზე მნიშვნელოვანი" in o4
    assert "ყველაზე უფრო" not in o4


def test_elevate_human_romelits_to_vints_with_strict_guards():
    # Singular human nominative + ', რომელიც <clause>' -> ', ვინც '
    good_src = "The leader who listens first inspires the servant who works quietly."
    draft = "ლიდერი, რომელიც უპირველესად უსმენს, შთააგონებს მსახური, რომელიც მშვიდად შრომობს."
    out = elevate_georgian_native_style(draft, source=good_src)
    assert "ლიდერი, ვინც უპირველესად უსმენს" in out
    assert "მსახური, ვინც მშვიდად შრომობს" in out

    # STRICT GUARDS: NEVER touch oblique cases or non-human nouns!
    guarded = (
        "ადამიანი, რომელსაც მუსიკა უყვარს; კაცი, რომელმაც წერილი დაწერა; "
        "ქალი, რომლის ხმაც ისმოდა; სახლი, რომელშიც ვცხოვრობდი; "
        "წიგნი, რომელიც მაგიდაზე დევს; ადამიანები, რომლებიც მოვიდნენ."
    )
    assert elevate_georgian_native_style(guarded) == guarded


def test_elevate_animate_possession_and_conjunction_da_guard():
    draft = "მას ორი შვილი აქვს, ერთგული ძაღლი ჰქონდა და უმცროსი და აქვს."
    out = elevate_georgian_native_style(draft)
    assert "ორი შვილი ჰყავს" in out
    assert "ერთგული ძაღლი ჰყავდა" in out
    assert "უმცროსი და ჰყავს" in out

    # Negative guard: conjunction 'და' ("and") before 'აქვს' must NEVER become 'ჰყავს'!
    inanimate = "მას დიდი სახლი და აქვს საკმარისი დრო."
    assert elevate_georgian_native_style(inanimate) == inanimate


def test_elevate_hesse_vonnegut_greenleaf_grammar_and_menial_chores():
    draft = (
        "მას სურდა სასულიერო პირად გამხდარიყო, შემდეგ კი ლიდერად გახდა და მწერლად გახდა. "
        "გთხოვთ, წერილი მეგობარს გადასცით — მან ის უკვე გადასცა. "
        "ეს წიგნი არის მცდელობა ახსნას ადამიანის ბუნება."
    )
    out = elevate_georgian_native_style(draft)
    assert "სასულიერო პირი გამხდარიყო" in out
    assert "ლიდერი გახდა" in out
    assert "მწერალი გახდა" in out
    assert "გადაეცით" in out and "გადასცით" not in out
    # Valid 3sg aorist 'გადასცა' stays untouched
    assert "უკვე გადასცა" in out
    assert "ცდილობს ახსნას" in out and "არის მცდელობა ახსნას" not in out

    # menial chores -> idiomatic შავ სამუშაოს (source-guarded!)
    src_menial = "Leo accompanies the party as a servant who does the menial chores."
    ka_menial = "ლეო ჯგუფს მსახურად ახლავს და შავ საქმეებს ასრულებს."
    out_menial = elevate_georgian_native_style(ka_menial, source=src_menial)
    assert "შავ სამუშაოს" in out_menial and "შავ საქმეებს" not in out_menial

    # Without 'menial chores' in source, 'შავ საქმეებს' is untouched (e.g. "dark deeds")
    src_dark = "The villain carried out dark deeds in secret."
    ka_dark = "ბოროტმოქმედი ფარულად შავ საქმეებს ასრულებდა."
    assert elevate_georgian_native_style(ka_dark, source=src_dark) == ka_dark


def test_elevate_preserves_digits_quotes_and_improves_fluency():
    src = 'In 1970, the leader who listens first wrote "The task was done well" and had two loyal dogs.'
    stiff = '1970 წელს ლიდერი, რომელიც პირველად უსმენს, დაწერა „სამუშაო გაკეთებულ იქნა კარგად“ და მას ორი ერთგული ძაღლი ჰქონდა.'
    before_fl = score_georgian_fluency(src, stiff)["score"]
    elevated = elevate_georgian_native_style(stiff, source=src)
    after_fl = score_georgian_fluency(src, elevated)["score"]

    assert "1970" in elevated
    assert elevated.count("„") == stiff.count("„")
    assert elevated.count("“") == stiff.count("“")
    assert translation_is_valid(src, elevated, "ka")
    assert after_fl > before_fl


# ---------------------------------------------------------------------------
# 2. Source-Triggered Micro-Hints & Small-Model Prompt Hallucination Guard
# ---------------------------------------------------------------------------
def test_chunk_targeted_hints_paronyms_and_no_queen_tamar_hallucination():
    ka_chunk = "ნინო დილაუთენია მივიდა ტაძართან. უძველესი კედრის ჩრდილში სული მოითქვა; თურმე მეფეს აუშენებია ეს კოშკი."
    t0 = time.perf_counter()
    hints = build_chunk_targeted_hints(ka_chunk, "ka", "en")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert hints.startswith("[Chunk Locks")
    # Cedar paronym explicitly locked against wall/fortress
    assert "cedar" in hints.lower() and "wall" in hints.lower()
    # Generic king lock emitted, and NEVER injects "Queen Tamar" when თამარ is absent!
    assert "the king" in hints.lower()
    assert "queen tamar" not in hints.lower()
    assert "tamar" not in hints.lower()
    assert "caught his/her breath" in hints.lower()
    assert elapsed_ms < 15.0

    # Other paronyms fire ONLY when present
    assert "captive" in build_chunk_targeted_hints("ტყვე გათავისუფლდა.", "ka", "en").lower()
    assert "chief" in build_chunk_targeted_hints("მთავარი გზა ჩანდა.", "ka", "en").lower()
    # Unrelated neutral chunk emits ZERO hints
    assert build_chunk_targeted_hints("წიგნი მაგიდაზე დევს.", "ka", "en") == ""


def test_select_active_pack_prompt_blocks_blocks_unrelated_monarchs_for_small_model():
    ka_chunk = "თურმე მეფეს უძველესი კედრის ხიდი აუშენებია."
    small_guidance = select_active_pack_prompt_blocks(
        "en",
        domain="historical_diplomatic",
        register="literary",
        max_blocks=4,
        max_chars=900,
        for_small_model=True,
        source_text=ka_chunk,
    )
    assert "Queen Tamar" not in small_guidance
    assert "Rustaveli" not in small_guidance
    assert "David the Builder" not in small_guidance


def test_translate_with_kona_injects_chunk_locks_and_filters_queen_tamar(monkeypatch):
    captured = {}

    class _FakeResp:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": "Under the ancient cedar, it turned out the king had built the tower."
                        }
                    }
                ]
            }

    def _fake_post(url, json=None, timeout=None, **kwargs):
        captured["messages"] = (json or {}).get("messages") or []
        return _FakeResp()

    monkeypatch.setattr(httpx, "post", _fake_post)
    ka_src = "უძველესი კედრის ქვეშ თურმე მეფეს აუშენებია კოშკი."
    out = translate_with_kona(ka_src, "ka", "en", force=True)
    assert out is not None and "cedar" in out.lower()
    sys_content = captured["messages"][0]["content"]
    user_content = captured["messages"][1]["content"]
    assert "Queen Tamar" not in sys_content
    assert "[Chunk Locks" in user_content
    assert "cedar" in user_content.lower()
    assert "Queen Tamar" not in user_content


# ---------------------------------------------------------------------------
# 3. BookTranslationMemory Deterministic Cross-Chapter Entity & Term Enforcer
# ---------------------------------------------------------------------------
def test_extract_bilingual_entity_locks_and_unify_entity_term():
    ch1_src = "Kaelen Thorne watched the Glassweaver shape molten light in the courtyard."
    ch1_ka = "კელენ თორნი ეზოში უყურებდა, როგორ ძერწავდა შუშის მქსოველი გამდნარ სინათლეს."
    locks = extract_bilingual_entity_locks(ch1_src, ch1_ka, src="en", tgt="ka")
    assert locks.get("Kaelen Thorne") == "კელენ თორნი"
    assert locks.get("Glassweaver") == "შუშის მქსოველი"

    # Unify drifting Chapter 2 draft (both phonetic name drift & compound-term drift) preserving exact Georgian cases!
    ch2_src = "The next day, Kaelen Thorne asked the Glassweaver for a lens."
    ch2_drift = "მეორე დღეს კაელენ სორნმა მინის მქსოველს ლინზა სთხოვა."
    u1, d1 = unify_georgian_entity_term(ch2_src, ch2_drift, "Kaelen Thorne", "კელენ თორნი")
    assert d1 is True and "კელენ თორნმა" in u1
    u2, d2 = unify_georgian_entity_term(ch2_src, u1, "Glassweaver", "შუშის მქსოველი")
    assert d2 is True and "შუშის მქსოველს" in u2 and "მინის" not in u2

    # Unify Glassweaver rendered as "შუშის ქსოვა" -> "შუშის მქსოველი"
    ch2_alt = "მეორე დღეს კელენ თორნმა შუშის ქსოვა იხილა."
    u3, d3 = unify_georgian_entity_term(ch2_src, ch2_alt, "Glassweaver", "შუშის მქსოველი")
    assert d3 is True and "შუშის მქსოველი" in u3


def test_book_translation_memory_learns_and_enforces_across_chapters_on_raw_google(monkeypatch):
    book_id = "test-en-ka-4-cross-chapter"
    BOOK_TRANSLATION_MEMORY.clear(book_id)

    ch1_src = "Kaelen Thorne watched the Glassweaver shape molten light in the quiet hall."
    ch2_src = (
        "The next morning, Kaelen Thorne met the Glassweaver beside the northern bridge.\n\n"
        "Kaelen handed the Glassweaver a silver prism before the dawn bell rang."
    )

    # Simulated raw Google MT: Ch1 uses კელენ თორნი + შუშის მქსოველი, Ch2 drifts to კაელენ სორნი + მინის მქსოველი!
    def _fake_google_get(url, timeout=None, **kwargs):
        class _Resp:
            status_code = 200

            def json(self_inner):
                from urllib.parse import unquote
                decoded = unquote(url)
                if "quiet hall" in decoded:
                    ka = "კელენ თორნი მშვიდ დარბაზში უყურებდა, როგორ ძერწავდა შუშის მქსოველი გამდნარ სინათლეს."
                elif "northern bridge" in decoded:
                    ka = "მეორე დილით კაელენ სორნმა ჩრდილოეთ ხიდთან მინის მქსოველი გაიცნო."
                else:
                    ka = "კაელენმა მინის ქსოველს ვერცხლის პრიზმა გადასცა, სანამ განთიადის ზარი დარეკავდა."
                return [[[ka, decoded, None, None, 10]], None, "en"]

        return _Resp()

    monkeypatch.setattr(httpx, "get", _fake_google_get)

    try:
        # Chapter 1 (raw Google MT) -> records canonical entity locks in BOOK_TRANSLATION_MEMORY
        res1 = translate_text(
            ch1_src,
            source_lang="en",
            target_lang="ka",
            request_context={"prefer_engine": "google", "book_id": book_id},
        )
        assert res1["success"] is True
        assert res1["engine"] == "server_neural_google"
        locks = BOOK_TRANSLATION_MEMORY.get_entity_locks(book_id, source_lang="en", target_lang="ka")
        assert locks.get("Kaelen Thorne") == "კელენ თორნი"
        assert locks.get("Glassweaver") == "შუშის მქსოველი"

        # Chunk targeted hints on Ch2 pick up learned locks for present entities
        ch2_hints = build_chunk_targeted_hints(ch2_src, "en", "ka", book_id=book_id)
        assert "Kaelen Thorne => კელენ თორნი" in ch2_hints
        assert "Glassweaver => შუშის მქსოველი" in ch2_hints

        # Chapter 2 (raw Google MT!) -> deterministic cross-chapter enforcer locks 100% of entities!
        res2 = translate_text(
            ch2_src,
            source_lang="en",
            target_lang="ka",
            request_context={"prefer_engine": "google", "book_id": book_id},
        )
        assert res2["success"] is True
        tr2 = res2["translated"]
        assert "კელენ თორნმა" in tr2
        assert "შუშის მქსოველი" in tr2
        assert "კელენმა" in tr2
        assert "შუშის მქსოველს" in tr2
        assert "კაელენ" not in tr2
        assert "სორნ" not in tr2
        assert "მინის" not in tr2
    finally:
        BOOK_TRANSLATION_MEMORY.clear(book_id)


def test_book_translation_memory_qa_gate_and_first_write_wins():
    mem = BookTranslationMemory(max_books=4, max_anchors_per_book=10)
    # Low QA score (<95) must NOT record or learn locks
    assert mem.record("b1", "Kaelen Thorne met the Glassweaver.", "კაელენ სორნი მინის ქსოველს შეხვდა.", qa_score=80) is False
    assert mem.get_entity_locks("b1") == {}

    # High QA score (>=95) locks Ch1 spellings
    assert mem.record("b1", "Kaelen Thorne met the Glassweaver.", "კელენ თორნი შუშის მქსოველს შეხვდა.", qa_score=98) is True
    assert mem.get_entity_locks("b1")["Glassweaver"] == "შუშის მქსოველი"

    # First-write-wins: later drift does NOT overwrite Ch1 lock
    assert mem.record("b1", "Later Kaelen Thorne saw the Glassweaver again.", "მოგვიანებით კაელენ სორნმა მინის მქსოველი ისევ ნახა.", qa_score=96) is True
    assert mem.get_entity_locks("b1")["Glassweaver"] == "შუშის მქსოველი"
    assert mem.get_entity_locks("b1")["Kaelen Thorne"] == "კელენ თორნი"


def test_audit_chapter_cohesion_unifies_compound_terms_and_character_names():
    src_paras = [
        "Kaelen Thorne watched the Glassweaver in the courtyard.",
        "Later, Kaelen Thorne spoke to the Glassweaver by the gate.",
    ]
    tr_paras = [
        "კელენ თორნი ეზოში შუშის მქსოველს უყურებდა.",
        "მოგვიანებით კაელენ სორნმა ჭიშკართან მინის მქსოველს მიმართა.",
    ]
    res = audit_chapter_cohesion(
        src_paras,
        tr_paras,
        book_glossary={"Kaelen Thorne": "კელენ თორნი", "Glassweaver": "შუშის მქსოველი"},
        target_lang="ka",
        auto_unify=True,
    )
    assert res["auto_unified_count"] >= 2
    assert "კელენ თორნმა" in res["unified_paragraphs"][1]
    assert "შუშის მქსოველს" in res["unified_paragraphs"][1]
    assert res["cohesive"] is True


# ---------------------------------------------------------------------------
# 4. Cache Prefix Bumped to v11ctx & Sentence-Level EN Gender Fluency Check
# ---------------------------------------------------------------------------
def test_score_english_fluency_catches_sentence_local_female_pro_drop_mismatch():
    ka = "ნინომ დილით ბებიას წერილი წაიკითხა და გაიღიმა. თურმე მეფეს ეს კოშკი აუშენებია."
    bad_en = "In the morning, Nino read his grandmother's letter and smiled. Apparently the king had built this tower."
    good_en = "In the morning, Nino read her grandmother's letter and smiled. Apparently the king had built this tower."
    bad_res = te.score_english_fluency(ka, bad_en)
    good_res = te.score_english_fluency(ka, good_en)
    assert bad_res["metrics"]["gender_mismatch_count"] == 1
    assert bad_res["score"] < good_res["score"]
    assert good_res["metrics"]["gender_mismatch_count"] == 0


def test_cache_prefix_bumped_to_v11ctx():
    src_code = inspect.getsource(te._translate_text_impl)
    assert "v11ctx:" in src_code
    assert "v10ctx:" not in src_code
