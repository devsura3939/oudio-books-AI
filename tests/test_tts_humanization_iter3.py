# -*- coding: utf-8 -*-
"""
Iteration 3 TDD Suite: Ultra-Natural Human TTS, Expressive Discourse Prosody,
Studio Audio Mastering, Deep Georgian & English Verbalization, Disk-Safe Byte-Budgeted
LRU Caching, Atomic Multi-Worker Writes, and 3-Tier Edge-TTS Fallback Invariance.
"""
import asyncio
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import app.tts_engine as tts
from app.georgian_phonetics import (
    prepare_ka_tts_utterance,
    verbalize_georgian_for_tts,
)

KA_PRESETS = ["ka-male", "ka-actor", "ka-classic", "ka-female", "ka-soft", "ka-modern"]


# ── 1. Expressive Discourse Micro-Prosody ─────────────────────────────────────


def test_discourse_intent_and_expressive_prosody_adjustments():
    # Direct quoted dialogue (English & Georgian & Guillemets) -> slight lively warmth (+1%..+2%)
    assert tts.detect_discourse_intent('"Come inside," she said warmly.') == "dialogue"
    assert tts.detect_discourse_intent("„შემოდი,“ თქვა გიორგიმ.") == "dialogue"
    assert tts.detect_discourse_intent("«Bonjour, mon ami.»") == "dialogue"

    en_dlg_r, en_dlg_p = tts.compute_natural_prosody_adjustments(
        '"Come inside," she said warmly.',
        base_rate="-2%",
        base_pitch="+0Hz",
        voice="en-US-AvaMultilingualNeural",
        is_ka=False,
    )
    assert en_dlg_r == "+0%" and en_dlg_p == "+1Hz"

    ka_dlg_r, ka_dlg_p = tts.compute_natural_prosody_adjustments(
        "„შემოდი,“ თქვა გიორგიმ.",
        base_rate="-5%",
        base_pitch="-2Hz",
        voice="ka-GE-GiorgiNeural",
        is_ka=True,
    )
    assert ka_dlg_r == "-4%" and ka_dlg_p == "-1Hz"

    # Reflective / philosophical long sentence (>140 chars) or ellipsis ending -> unhurried (-3% rate)
    long_sentence = (
        "Throughout the long quiet winter evenings by the fireplace, he reflected upon the subtle "
        "architecture of memory and how distant childhood mornings echo gently through every decade."
    )
    assert len(long_sentence) > 140
    assert tts.detect_discourse_intent(long_sentence) == "reflective"
    assert tts.detect_discourse_intent("He stared out into the mist...") == "reflective"
    assert tts.detect_discourse_intent("მან შორს გაიხედა…") == "reflective"

    ref_r, ref_p = tts.compute_natural_prosody_adjustments(
        long_sentence,
        base_rate="-2%",
        base_pitch="+0Hz",
        voice="en-US-BrianMultilingualNeural",
        is_ka=False,
    )
    assert ref_r == "-5%" and ref_p == "-1Hz"

    # Questions & Exclamations -> subtle natural lift without robotic exaggeration
    assert tts.detect_discourse_intent("Are you coming tonight?") == "question"
    assert tts.detect_discourse_intent("„სად მიდიხარ?“") == "question"
    assert tts.detect_discourse_intent("Watch out!") == "exclamation"

    q_r, q_p = tts.compute_natural_prosody_adjustments(
        "Are you coming tonight?",
        base_rate="-2%",
        base_pitch="+0Hz",
        voice="en-US-AvaMultilingualNeural",
        is_ka=False,
    )
    assert q_r == "-1%" and q_p == "+2Hz"

    ka_q_r, ka_q_p = tts.compute_natural_prosody_adjustments(
        "„სად მიდიხარ?“",
        base_rate="-5%",
        base_pitch="-2Hz",
        voice="ka-GE-GiorgiNeural",
        is_ka=True,
    )
    assert ka_q_r == "-5%" and ka_q_p == "-1Hz"

    ex_r, ex_p = tts.compute_natural_prosody_adjustments(
        "Watch out!",
        base_rate="-2%",
        base_pitch="+0Hz",
        voice="en-US-AvaMultilingualNeural",
        is_ka=False,
    )
    assert ex_r == "+0%" and ex_p == "+2Hz"

    # Neutral statement -> untouched base prosody
    assert tts.detect_discourse_intent("The rain stopped before dawn.") == "neutral"
    neu_r, neu_p = tts.compute_natural_prosody_adjustments(
        "The rain stopped before dawn.",
        base_rate="-3%",
        base_pitch="-1Hz",
        voice="en-GB-RyanNeural",
        is_ka=False,
    )
    assert neu_r == "-3%" and neu_p == "-1Hz"


def test_andrew_neural_protects_neutral_pitch_and_safe_envelopes():
    # en-US-AndrewNeural must NEVER receive a pitch delta (protects Edge-TTS stability)
    for sample in (
        '"Hello there," he smiled.',
        "Are you certain about this?",
        "What a remarkable sunrise!",
        "The valley fell utterly silent...",
    ):
        r, p = tts.compute_natural_prosody_adjustments(
            sample,
            base_rate="+0%",
            base_pitch="+0Hz",
            voice="en-US-AndrewNeural",
            is_ka=False,
        )
        assert p == "+0Hz", f"AndrewNeural pitch shifted for {sample!r}: {p}"
        rate_val = int(r.replace("%", ""))
        assert -5 <= rate_val <= 5

    # Safe envelope clamping: extreme base near boundary doesn't push past safe ceiling
    clamped_r, clamped_p = tts.compute_natural_prosody_adjustments(
        "Run fast!",
        base_rate="+24%",
        base_pitch="+9Hz",
        voice="en-US-AvaMultilingualNeural",
        is_ka=False,
    )
    assert clamped_r == "+25%"
    assert clamped_p == "+10Hz"


def test_synthesize_single_speech_applies_dialogue_prosody_before_ka_quote_stripping(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "TTS_CACHE_DIR", tmp_path)
    tts._IN_FLIGHT_TTS.clear()

    seen = []

    class FakeComm:
        def __init__(self, text, voice, rate, pitch):
            seen.append((text, voice, rate, pitch))

        async def stream(self):
            yield {"type": "audio", "data": b"ID3DLG" + b"\x00" * 500}

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeComm)
    monkeypatch.setattr(tts, "trim_speech_silence", lambda b, *a, **kw: b)

    # Georgian dialogue: quotes stripped for ka-GE acoustic smoothness, yet prosody shifted (+1%, +1Hz)
    asyncio.run(tts.synthesize_single_speech("„შემოდი,“ თქვა გიორგიმ.", preset="ka-male", lang="ka"))
    assert len(seen) == 1
    spoken, voice, rate, pitch = seen[0]
    assert "„" not in spoken and "“" not in spoken
    assert voice == "ka-GE-GiorgiNeural"
    assert rate == "-4%" and pitch == "-1Hz"

    # Explicit user rate/pitch override must NOT be double-adjusted
    seen.clear()
    asyncio.run(
        tts.synthesize_single_speech(
            "„შემოდი,“ თქვა გიორგიმ.",
            preset="ka-male",
            rate="-8%",
            pitch="-3Hz",
            lang="ka",
        )
    )
    assert seen[0][2] == "-8%" and seen[0][3] == "-3Hz"


# ── 2. English & Universal Narration Normalization ────────────────────────────


def test_english_narration_token_expansion_and_breathing():
    sample = (
        "In Ch. IV (see p. 12 and pp. 14-18), e.g. $1.5B vs. €2.4M, "
        "growth hit 42.5% at 21.5°C — i.e. King Henry VIII and Queen Elizabeth II "
        "in Part III, etc.;note:details...then silence."
    )
    out = tts.prepare_en_tts_utterance(sample)

    assert "Chapter 4" in out
    assert "page 12" in out
    assert "pages 14 to 18" in out
    assert "for example," in out
    assert "1.5 billion dollars" in out
    assert "versus" in out
    assert "2.4 million euros" in out
    assert "42.5 percent" in out
    assert "21.5 degrees Celsius" in out
    assert "that is," in out
    assert "King Henry the Eighth" in out
    assert "Queen Elizabeth the Second" in out
    assert "Part 3" in out
    assert "etcetera" in out
    assert "; note: details" in out
    assert "... then silence." in out
    assert "—" not in out
    assert "(" not in out and ")" not in out


def test_english_narration_does_not_corrupt_regular_prose():
    prose = "I went to the park at 14:30. King Arthur and Queen Victoria met. He said No. She paid $12.50 in Part in town."
    out = tts.prepare_en_tts_utterance(prose)
    assert out == prose

    # Scaled GBP & Lari
    assert "500 thousand pounds" in tts.prepare_en_tts_utterance("It cost £500K.")
    assert "50 lari" in tts.prepare_en_tts_utterance("The book costs 50 ₾.")
    assert "4.5 million lari" in tts.prepare_en_tts_utterance("Revenue reached ₾4.5M.")


def test_universal_tts_text_preserves_non_english_languages_while_smoothing_pauses():
    fr = "Il regarda la mer (sans un mot) — puis murmura:voici la fin[3]…et sourit."
    out = tts.prepare_universal_tts_text(fr, lang="fr")
    assert "[3]" not in out
    assert "—" not in out
    assert ", sans un mot," in out
    assert "murmura: voici" in out
    assert "... et sourit." in out


# ── 3. Deep Georgian Phonetic Verbalization & Breathing ───────────────────────


def test_georgian_abbreviations_centuries_currencies_and_pauses():
    # Core Georgian abbreviations
    assert "მაგალითად" in verbalize_georgian_for_tts("მაგ. ეს წიგნი")
    assert "ესე იგი" in verbalize_georgian_for_tts("ე.ი. ყველაფერი ნათელია")
    assert "ესე იგი" in verbalize_georgian_for_tts("ე. ი. ყველაფერი ნათელია")
    assert "და ასე შემდეგ" in verbalize_georgian_for_tts("წიგნები და ა.შ.")
    assert "ძველი წელთაღრიცხვით" in verbalize_georgian_for_tts("ძვ. წ. 400 წელს")
    assert "ძველი წელთაღრიცხვით" in verbalize_georgian_for_tts("ძვ. წ. აღ. მეხუთე საუკუნე")
    assert "ახალი წელთაღრიცხვით" in verbalize_georgian_for_tts("ახ. წ. 337 წელს")
    assert "გვერდი" in verbalize_georgian_for_tts("იხ. გვ. 14")
    assert "წლებში" in verbalize_georgian_for_tts("იმ წწ.")
    assert "ოთხმოცდაათიან წლებში" in verbalize_georgian_for_tts("1990-იან წწ.")

    # "ს." -> "საუკუნე" after Roman, Arabic, and Georgian ordinals, WITHOUT mangling initials!
    assert "მეცხრამეტე საუკუნე" in verbalize_georgian_for_tts("XIX ს.")
    assert "მეოცე საუკუნეში" in verbalize_georgian_for_tts("XX ს-ში")
    assert "მეცხრამეტე საუკუნე" in verbalize_georgian_for_tts("მე-19 ს.")
    assert "მეხუთე საუკუნე" in verbalize_georgian_for_tts("5 ს.")
    assert "მეცხრამეტე და მეოცე საუკუნეები" in verbalize_georgian_for_tts("XIX-XX სს.")
    initial_out = verbalize_georgian_for_tts("ს. ორბელიანი წერდა")
    assert "საუკუნე" not in initial_out
    assert "ს ორბელიანი" in initial_out

    # Currencies (prefix, suffix, decimal, thousands, Georgian case suffixes) & percent
    assert "ორმოცდაათი ლარი" in verbalize_georgian_for_tts("₾50")
    assert "ორმოცდაათი ლარი" in verbalize_georgian_for_tts("50 ₾")
    assert "ორმოცდაათი მთელი ხუთი ლარი" in verbalize_georgian_for_tts("50.5 ₾")
    assert "ასი დოლარი" in verbalize_georgian_for_tts("100$")
    assert "ათასი დოლარი" in verbalize_georgian_for_tts("$1,000")
    assert "ათი ათასი ლარი" in verbalize_georgian_for_tts("10 000 ₾")
    assert "ოცდახუთი ევრო" in verbalize_georgian_for_tts("25€")
    assert "ორმოცდაათ ლარად" in verbalize_georgian_for_tts("50 ₾-ად")
    assert "ოცდაჩვიდმეტი მთელი ხუთი პროცენტი" in verbalize_georgian_for_tts("37.5%")
    assert "ათას ცხრაას ოცდაცხრამეტიდან ათას ცხრაას ორმოცდახუთ წლამდე" in verbalize_georgian_for_tts("1939-1945 წწ.")

    # Compound hyphen pause & punctuation breathing in prepare_ka_tts_utterance
    ka_shaped = prepare_ka_tts_utterance(
        "„მზე“ამოვიდა--სოციალურ-ეკონომიკური წინსვლა…და იმედი,რომელიც გვჭირდება."
    )
    assert "მზე ამოვიდა" in ka_shaped
    assert "სოციალურ ეკონომიკური" in ka_shaped
    assert "... და" in ka_shaped
    assert "იმედი, რომელიც" in ka_shaped
    assert "--" not in ka_shaped

    # Short Georgian compounds & spelled acronyms stay intact
    assert "ერთ-ნახევარი" in prepare_ka_tts_utterance("ერთ-ნახევარი საათი.")
    assert "დედ-მამა" in prepare_ka_tts_utterance("დედ-მამა მოვიდა.")
    assert "ა-შე-შე" in prepare_ka_tts_utterance("ა-შე-შე.")


# ── 4. Studio-Grade Warm Human Audio Mastering Chain ──────────────────────────


def test_all_six_georgian_and_universal_filters_have_deess_warmth_anticlick_and_safe_ceiling():
    ka_filters = {
        pid: tts.build_studio_audio_filter(
            is_ka=True,
            is_female=pid in ("ka-female", "ka-soft", "ka-modern"),
            preset=pid,
        )
        for pid in KA_PRESETS
    }
    assert len(set(ka_filters.values())) == 6

    en_male = tts.build_studio_audio_filter(is_ka=False, is_female=False, preset="en-us-andrew")
    en_female = tts.build_studio_audio_filter(is_ka=False, is_female=True, preset="en-us-ava")

    all_filters = {**ka_filters, "en-male": en_male, "en-female": en_female}
    eq_re = re.compile(r"equalizer=f=(\d+):t=q:w=([\d.]+):g=(-?[\d.]+)")
    lim_re = re.compile(r"alimiter=limit=([\d.]+)")

    for name, af in all_filters.items():
        # Single-pass fast FFmpeg chain: NO slow 2-pass loudnorm
        assert "loudnorm" not in af, f"{name} must not use slow loudnorm"

        # Ultra-clean anti-click micro-fades + PTS reset (both legacy 8/15ms and smooth 12/18ms qsin)
        assert "asetpts=PTS-STARTPTS" in af, f"{name} missing PTS reset before afade"
        assert "afade=t=in:st=0:d=0.012" in af, f"{name} missing 12ms anti-click head fade"
        assert "afade=t=in:st=0:d=0.018" in af, f"{name} missing 18ms smooth tail fade"
        assert "afade=t=in:ss=0:d=0.008" in af
        assert "afade=t=in:ss=0:d=0.015" in af

        eq_bands = [(int(f), float(w), float(g)) for f, w, g in eq_re.findall(af)]

        # Subtle low-mid chest/body warmth in 180-260 Hz (positive gain)
        warmth_bands = [b for b in eq_bands if 180 <= b[0] <= 260 and b[2] > 0]
        assert warmth_bands, f"{name} missing 180-260Hz low-mid chest/body warmth EQ: {af}"

        # Surgical vocal de-essing / harsh-sibilance taming in 6.2-7.8 kHz (negative gain)
        deess_bands = [b for b in eq_bands if 6200 <= b[0] <= 7800 and b[2] < 0]
        assert deess_bands, f"{name} missing 6.2-7.8kHz surgical sibilance de-esser: {af}"

        # Broadcast loudness consistency + peak-safe ceiling (<= 0.85 linear ~ <= -1.4 dBFS -> < -1.0 dB)
        assert "acompressor=" in af
        m_lim = lim_re.search(af)
        assert m_lim is not None, f"{name} missing alimiter"
        assert float(m_lim.group(1)) <= 0.85, f"{name} limiter ceiling too hot: {m_lim.group(1)}"


def test_trim_speech_silence_bypasses_gracefully_when_llm_busy_and_ffmpeg_loaded(monkeypatch):
    import app.runtime_guard as rg

    monkeypatch.setattr(tts, "_FFMPEG_BIN", "/usr/bin/ffmpeg")
    monkeypatch.setattr(rg, "is_local_llm_busy", lambda: True)
    monkeypatch.setattr(rg.FFMPEG_BULKHEAD, "active", 2)

    raw = b"ID3RAW" + b"\x00" * 600
    with patch("subprocess.run", side_effect=AssertionError("ffmpeg should be bypassed when LLM busy")):
        out = tts.trim_speech_silence(raw, is_ka=True, preset="ka-male")
    assert out == raw


# ── 5. Scalable Disk-Safe Byte-Budgeted LRU Caching & Atomic Writes ───────────


def test_byte_budgeted_lru_cache_pruning_and_stale_tmp_cleanup(tmp_path):
    assert tts._TTS_CACHE_MAX_BYTES == 400 * 1024 * 1024
    assert tts._TTS_CACHE_MAX_FILES == 4000

    # Create 5 MP3s of 1000 bytes each (5000 bytes total) with ascending mtimes
    base_t = time.time() - 1000
    files = []
    for idx in range(5):
        p = tmp_path / f"chunk_{idx}.mp3"
        p.write_bytes(b"A" * 1000)
        os.utime(p, (base_t + idx * 10, base_t + idx * 10))
        files.append(p)

    # Also add one stale orphaned .tmp (>5 min old) and one fresh in-flight .tmp
    stale_tmp = tmp_path / ".orphan.123.tmp"
    stale_tmp.write_bytes(b"half-written")
    os.utime(stale_tmp, (base_t, base_t))

    fresh_tmp = tmp_path / ".inflight.456.tmp"
    fresh_tmp.write_bytes(b"writing-now")

    # Byte budget = 3000 bytes (target 80% = 2400 bytes -> must evict 3 oldest files!)
    evicted = tts._prune_tts_cache_if_needed(tmp_path, max_files=100, max_bytes=3000)
    assert evicted == 3
    remaining = sorted(p.name for p in tmp_path.glob("*.mp3"))
    assert remaining == ["chunk_3.mp3", "chunk_4.mp3"]
    assert sum(p.stat().st_size for p in tmp_path.glob("*.mp3")) <= 2400

    # Orphaned stale .tmp cleaned, fresh in-flight .tmp preserved
    assert not stale_tmp.exists()
    assert fresh_tmp.exists()


def test_atomic_write_bytes_replaces_cleanly_and_never_corrupts_on_failure(tmp_path, monkeypatch):
    dest = tmp_path / "cached.mp3"
    tts._atomic_write_bytes(dest, b"GOOD_MP3_V1")
    assert dest.read_bytes() == b"GOOD_MP3_V1"
    assert list(tmp_path.glob("*.tmp")) == []

    # Simulate failure during os.replace -> existing file stays intact & no temp leak
    def boom_replace(src, dst):
        raise OSError("disk busy")

    monkeypatch.setattr(os, "replace", boom_replace)
    with pytest.raises(OSError, match="disk busy"):
        tts._atomic_write_bytes(dest, b"CORRUPTED_V2")

    assert dest.read_bytes() == b"GOOD_MP3_V1"
    assert list(tmp_path.glob("*.tmp")) == []


def test_cache_key_preserves_v6_prefix_with_r10_bump():
    import inspect

    assert "_speech_cache_path(" in inspect.getsource(tts.synthesize_single_speech)
    src_single = inspect.getsource(tts._speech_cache_path)
    src_preview = inspect.getsource(tts.generate_voice_preview)
    assert "v6_r10_" in src_single and "v6_" in src_single
    assert "v6_r10_" in src_preview and "v6_" in src_preview


# ── 6. 3-Tier Edge-TTS Fallback Invariance ────────────────────────────────────


def test_three_tier_edge_tts_fallback_invariance_including_andrew_neutral_safety_net(monkeypatch):
    attempts_seen = []

    class TieredFlakyCommunicate:
        def __init__(self, text, voice, rate, pitch, boundary=None, volume=None):
            self.voice = voice
            self.rate = rate
            self.pitch = pitch
            attempts_seen.append((voice, rate, pitch))

        async def stream(self):
            # Fail every attempt until Tier 3 safety net (BrianMultilingualNeural +0%/+0Hz)
            if self.voice != "en-US-BrianMultilingualNeural":
                raise tts.edge_tts.exceptions.NoAudioReceived("transient edge failure")
            yield {"type": "audio", "data": b"ID3SAFETYNET" + b"\x00" * 200}
            yield {"type": "WordBoundary", "text": "Hello", "offset": 100000, "duration": 2000000}

    monkeypatch.setattr(tts.edge_tts, "Communicate", TieredFlakyCommunicate)

    # Full 3-tier cascade for *MultilingualNeural with non-neutral prosody:
    # Tier 1a: (AndrewMultilingualNeural, +2%, +0Hz)
    # Tier 1b: (AndrewMultilingualNeural, +0%, +0Hz)
    # Tier 2a: (AndrewNeural, +2%, +0Hz)
    # Tier 2b: (AndrewNeural, +0%, +0Hz)
    # Tier 3:  (BrianMultilingualNeural, +0%, +0Hz)
    audio, actual_voice = asyncio.run(
        tts._stream_edge_tts_audio("Hello world.", "en-US-AndrewMultilingualNeural", "+2%", "+0Hz")
    )
    assert actual_voice == "en-US-BrianMultilingualNeural"
    assert audio.startswith(b"ID3SAFETYNET")
    assert attempts_seen == [
        ("en-US-AndrewMultilingualNeural", "+2%", "+0Hz"),
        ("en-US-AndrewMultilingualNeural", "+0%", "+0Hz"),
        ("en-US-AndrewNeural", "+2%", "+0Hz"),
        ("en-US-AndrewNeural", "+0%", "+0Hz"),
        ("en-US-BrianMultilingualNeural", "+0%", "+0Hz"),
    ]

    # Verify en-US-AndrewNeural neutral-prosody Tier 1b rescue succeeds directly when neutral works
    attempts_seen.clear()

    class AndrewNeutralOnlyCommunicate:
        def __init__(self, text, voice, rate, pitch, boundary=None, volume=None):
            self.voice = voice
            self.rate = rate
            self.pitch = pitch
            attempts_seen.append((voice, rate, pitch))

        async def stream(self):
            if self.rate != "+0%" or self.pitch != "+0Hz":
                raise tts.edge_tts.exceptions.NoAudioReceived("rejects non-neutral")
            yield {"type": "audio", "data": b"ID3ANDREW_NEUTRAL" + b"\x00" * 200}

    monkeypatch.setattr(tts.edge_tts, "Communicate", AndrewNeutralOnlyCommunicate)
    audio2, actual2 = asyncio.run(
        tts._stream_edge_tts_audio("Hello world.", "en-US-AndrewNeural", "-3%", "+0Hz")
    )
    assert actual2 == "en-US-AndrewNeural"
    assert audio2.startswith(b"ID3ANDREW_NEUTRAL")
    assert attempts_seen == [
        ("en-US-AndrewNeural", "-3%", "+0Hz"),
        ("en-US-AndrewNeural", "+0%", "+0Hz"),
    ]

    # Verify timed stream also preserves 3-tier fallback + female safety net (AvaMultilingualNeural)
    attempts_seen.clear()

    class FemaleSafetyNetCommunicate:
        def __init__(self, text, voice, rate, pitch, boundary=None):
            self.voice = voice
            attempts_seen.append((voice, rate, pitch))

        async def stream(self):
            if self.voice != "en-US-AvaMultilingualNeural":
                raise tts.edge_tts.exceptions.NoAudioReceived("down")
            yield {"type": "audio", "data": b"ID3AVA" + b"\x00" * 200}
            yield {"type": "WordBoundary", "text": "Hi", "offset": 50000, "duration": 1000000}

    monkeypatch.setattr(tts.edge_tts, "Communicate", FemaleSafetyNetCommunicate)
    raw_t, timings, btype, actual_t = asyncio.run(
        tts._stream_edge_tts_timed("Hi.", "en-US-EmmaMultilingualNeural", "-2%", "+1Hz")
    )
    assert actual_t == "en-US-AvaMultilingualNeural"
    assert btype == "WordBoundary"
    assert timings == [{"text": "Hi", "offset_ms": 5.0, "duration_ms": 100.0}]
    assert attempts_seen[-1] == ("en-US-AvaMultilingualNeural", "+0%", "+0Hz")


# ── 7. Frontend narration.js Parity & Count-Budgeted LRU Test ─────────────────


def test_count_budgeted_lru_pruner_and_preview_atomic_write(tmp_path, monkeypatch):
    # Count budget: 10 files with max_files=6 -> target 80% = 4 -> must evict 6 oldest
    base_t = time.time() - 500
    for idx in range(10):
        p = tmp_path / f"f_{idx:02d}.mp3"
        p.write_bytes(b"X" * 100)
        os.utime(p, (base_t + idx * 5, base_t + idx * 5))

    evicted = tts._prune_tts_cache_if_needed(tmp_path, max_files=6, max_bytes=10 * 1024 * 1024)
    assert evicted == 6
    remaining = sorted(p.name for p in tmp_path.glob("*.mp3"))
    assert remaining == ["f_06.mp3", "f_07.mp3", "f_08.mp3", "f_09.mp3"]

    # generate_voice_preview uses _atomic_write_bytes and leaves zero .tmp files
    preview_dir = tmp_path / "previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(tts, "PREVIEW_DIR", preview_dir)

    class FakePreviewComm:
        def __init__(self, text, voice, rate, pitch):
            pass

        async def stream(self):
            yield {"type": "audio", "data": b"ID3PREV" + b"\x00" * 500}

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakePreviewComm)
    monkeypatch.setattr(tts, "trim_speech_silence", lambda b, *a, **kw: b)

    url = asyncio.run(tts.generate_voice_preview(preset="ka-soft"))
    assert url.startswith("/api/audio/preview/")
    assert list(preview_dir.glob("*.tmp")) == []
    assert len(list(preview_dir.glob("*.mp3"))) == 1


def test_static_narration_js_parity_with_python_prosody_and_shaping():
    import json
    import shutil
    import subprocess

    node_bin = shutil.which("node")
    if not node_bin:
        candidate = Path(r"C:\Users\Anania Light Laptop\Downloads\Blue Ocean\.tools\node\node.exe")
        if candidate.exists():
            node_bin = str(candidate)
    if not node_bin:
        pytest.skip("Node binary unavailable")

    repo_root = Path(__file__).resolve().parent.parent
    script = r"""
const n = require('./static/narration.js');
const longSent = 'Throughout the long quiet winter evenings by the fireplace, he reflected upon the subtle architecture of memory and how distant childhood mornings echo gently through every decade.';
console.log(JSON.stringify({
    dlgIntent: n.discourseIntent('"Come inside," she said.'),
    kaDlgIntent: n.discourseIntent('„შემოდი,“ თქვა მან.'),
    refIntent: n.discourseIntent(longSent),
    qIntent: n.discourseIntent('Are you sure?'),
    andrewAdj: n.prosodyAdjustment('What a sunrise!', { lang: 'en', voice: 'en-US-AndrewNeural' }),
    avaDlgAdj: n.prosodyAdjustment('"Come inside," she said.', { lang: 'en', voice: 'en-US-AvaMultilingualNeural' }),
    kaAdj: n.prosodyAdjustment('„შემოდი,“ თქვა მან.', { lang: 'ka', voice: 'ka-GE-GiorgiNeural' }),
    enShaped: n.shapeUtterance('Ch. IV, e.g. $1.5B, 42.5%, King Henry VIII — p. 12;note:ok...then', 'en'),
    kaShaped: n.shapeUtterance('მაგ. მეცხრამეტე ს. წწ. „მზე“ამოვიდა--სოციალურ-ეკონომიკური…და და ა.შ.', 'ka'),
    frShaped: n.shapeUtterance('Il dit (doucement) — enfin:voilà[2]…oui.', 'fr'),
}));
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    data = json.loads(proc.stdout)
    assert data["dlgIntent"] == "dialogue"
    assert data["kaDlgIntent"] == "dialogue"
    assert data["refIntent"] == "reflective"
    assert data["qIntent"] == "question"
    assert data["andrewAdj"] == {"intent": "exclamation", "rateDelta": 2, "pitchDelta": 0}
    assert data["avaDlgAdj"] == {"intent": "dialogue", "rateDelta": 2, "pitchDelta": 1}
    assert data["kaAdj"] == {"intent": "dialogue", "rateDelta": 1, "pitchDelta": 1}

    assert "Chapter 4" in data["enShaped"]
    assert "for example," in data["enShaped"]
    assert "1.5 billion dollars" in data["enShaped"]
    assert "42.5 percent" in data["enShaped"]
    assert "King Henry the Eighth" in data["enShaped"]
    assert "page 12" in data["enShaped"]
    assert "; note: ok... then" in data["enShaped"]

    assert "მაგალითად" in data["kaShaped"]
    assert "მეცხრამეტე საუკუნე" in data["kaShaped"]
    assert "წლებში" in data["kaShaped"]
    assert "მზე ამოვიდა" in data["kaShaped"]
    assert "სოციალურ ეკონომიკური" in data["kaShaped"]
    assert "... და" in data["kaShaped"]
    assert "და ასე შემდეგ" in data["kaShaped"]

    assert "[2]" not in data["frShaped"]
    assert ", doucement," in data["frShaped"]
    assert "enfin: voilà... oui." in data["frShaped"]



@pytest.mark.parametrize("timed", [True, False])
def test_russian_narration_retries_same_locale(monkeypatch, timed):
    voices = []

    class Provider:
        def __init__(self, voice, **kwargs):
            self.voice = voice
            voices.append(voice)

        async def stream(self):
            if self.voice == "ru-RU-SvetlanaNeural":
                yield {"type": "audio", "data": b"ID3audio"}
                yield {"type": "WordBoundary", "text": "Зима", "offset": 0, "duration": 10000}

    monkeypatch.setattr(tts.edge_tts, "Communicate", Provider)
    stream = tts._stream_edge_tts_timed if timed else tts._stream_edge_tts_audio
    result = asyncio.run(stream("Зима", "ru-RU-DmitryNeural", "+0%", "+0Hz"))
    assert voices == ["ru-RU-DmitryNeural", "ru-RU-SvetlanaNeural"]
    assert result[0] == b"ID3audio" and result[-1] == "ru-RU-SvetlanaNeural"
    if timed:
        assert result[1][0]["text"] == "Зима"
    assert tts.resolve_tts_voice(lang="ru-RU") == "ru-RU-SvetlanaNeural"


def test_transient_no_audio_delays_final_attempt(monkeypatch):
    calls = []

    async def delay(seconds):
        calls.append(seconds)

    class Intermittent:
        def __init__(self, voice, **kwargs):
            calls.append(voice)

        async def stream(self):
            if len(calls) == 4:
                yield {"type": "audio", "data": b"recovered"}

    monkeypatch.setattr(tts.asyncio, "sleep", delay)
    monkeypatch.setattr(tts.edge_tts, "Communicate", Intermittent)
    result = asyncio.run(tts._stream_edge_tts_audio("Зима", "ru-RU-SvetlanaNeural", "+0%", "+0Hz"))
    assert calls == ["ru-RU-SvetlanaNeural", "ru-RU-DmitryNeural", 1.5, "ru-RU-SvetlanaNeural"]
    assert result[0] == b"recovered"


def test_timing_outage_uses_exact_cached_audio_without_inventing_offsets(monkeypatch, tmp_path):
    import base64

    async def no_timings(**kwargs):
        raise RuntimeError("timing outage")

    monkeypatch.setattr(tts, "TTS_CACHE_DIR", tmp_path)
    monkeypatch.setattr(tts, "_stream_edge_tts_timed", no_timings)
    voice = "ru-RU-SvetlanaNeural"
    opts = dict(lang="ru", voice=voice, rate="+0%", pitch="+0Hz")
    text = "Наступила тихая зима."
    path = tts._speech_cache_path(None, voice, "+0%", "+0Hz", tts.prepare_universal_tts_text(text, "ru"))
    path.write_bytes(b"ID3matching")
    result = asyncio.run(tts.synthesize_speech_with_timings(text, **opts))
    assert base64.b64decode(result["audio_base64"]) == b"ID3matching"
    assert result["timings"] == [] and result["boundary_type"] == "none"
    with pytest.raises(RuntimeError, match="timing outage"):
        asyncio.run(tts.synthesize_speech_with_timings("Другая книга.", **opts))
