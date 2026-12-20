# -*- coding: utf-8 -*-
"""
Comprehensive tests for:
1. All 6 Georgian voice personas (distinct prosody, vocal-tract formant sculpting, cache isolation, preview API)
2. Broadcast audiobook studio mastering for Georgian, English & all international languages
3. English Multilingual HD Neural voice lineup & natural utterance phrasing
4. Frame-accurate timed TTS (/api/tts/timed) & /api/voices/preview endpoint with preset support
"""
import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import app.tts_engine as tts
from app.georgian_phonetics import prepare_ka_tts_utterance
from app.main import app


KA_PRESETS = ["ka-male", "ka-actor", "ka-classic", "ka-female", "ka-soft", "ka-modern"]
KA_MALE_PRESETS = ["ka-male", "ka-actor", "ka-classic"]
KA_FEMALE_PRESETS = ["ka-female", "ka-soft", "ka-modern"]


def test_six_georgian_personas_have_distinct_prosody_and_timbre_profiles():
    # Every Georgian preset must exist in both prosody and vocal-tract timbre registries
    for pid in KA_PRESETS:
        assert pid in tts.PRESET_DEFAULT_PROSODY, f"Missing prosody for {pid}"
        assert pid in tts.VOICE_TIMBRE_PROFILES, f"Missing timbre profile for {pid}"

    # All 3 male presets must have clearly distinct rates, pitches, and formants (no imperceptible 1Hz deltas)
    male_prosody = [tts.PRESET_DEFAULT_PROSODY[p] for p in KA_MALE_PRESETS]
    assert len(set(male_prosody)) == 3
    male_pitches = [int(p[1].replace("Hz", "")) for p in male_prosody]
    assert max(male_pitches) - min(male_pitches) >= 6, f"Male pitch spread too narrow: {male_pitches}"
    male_formants = [tts.VOICE_TIMBRE_PROFILES[p]["formant"] for p in KA_MALE_PRESETS]
    assert len(set(male_formants)) == 3
    assert all(0.90 <= f <= 1.10 for f in male_formants)

    # All 3 female presets must have clearly distinct rates, pitches, and formants
    female_prosody = [tts.PRESET_DEFAULT_PROSODY[p] for p in KA_FEMALE_PRESETS]
    assert len(set(female_prosody)) == 3
    female_pitches = [int(p[1].replace("Hz", "")) for p in female_prosody]
    assert max(female_pitches) - min(female_pitches) >= 6, f"Female pitch spread too narrow: {female_pitches}"
    female_formants = [tts.VOICE_TIMBRE_PROFILES[p]["formant"] for p in KA_FEMALE_PRESETS]
    assert len(set(female_formants)) == 3
    assert all(0.90 <= f <= 1.10 for f in female_formants)


def test_build_studio_audio_filter_distinct_for_all_six_georgian_voices():
    filters = {
        pid: tts.build_studio_audio_filter(
            is_ka=True,
            is_female=pid in KA_FEMALE_PRESETS,
            preset=pid,
        )
        for pid in KA_PRESETS
    }
    # All 6 filter chains must be unique
    assert len(set(filters.values())) == 6

    # Native 1.00 voices (ka-male, ka-female) must NOT incur asetrate/atempo overhead
    assert "asetrate=" not in filters["ka-male"]
    assert "asetrate=" not in filters["ka-female"]

    # Sculpted personas must apply natural formant shift + exact tempo compensation
    for sculpted in ("ka-actor", "ka-classic", "ka-soft", "ka-modern"):
        af = filters[sculpted]
        assert "aresample=44100,asetrate=" in af, f"{sculpted} missing formant shift: {af}"
        assert ",atempo=" in af, f"{sculpted} missing tempo compensation: {af}"

    # Verify persona-specific vocal EQ character & clickless micro fades on all 6
    assert "equalizer=f=125:t=q:w=1.0:g=3.8" in filters["ka-classic"]
    assert "equalizer=f=1800:t=q:w=1.35:g=1.8" in filters["ka-actor"]
    assert "equalizer=f=195:t=q:w=1.0:g=3.2" in filters["ka-soft"]
    assert "equalizer=f=4500:t=q:w=1.5:g=-2.5" in filters["ka-soft"]
    assert "equalizer=f=2400:t=q:w=1.5:g=1.8" in filters["ka-modern"]
    for af in filters.values():
        assert "acompressor=" in af
        assert "alimiter=" in af
        assert "afade=t=in:ss=0:d=0.008" in af
        assert "afade=t=in:ss=0:d=0.015" in af


def test_build_studio_audio_filter_upgrades_english_and_international_mastering():
    en_male = tts.build_studio_audio_filter(is_ka=False, is_female=False, preset="en-us-andrew")
    en_female = tts.build_studio_audio_filter(is_ka=False, is_female=True, preset="en-us-ava")

    assert en_male != en_female
    for af in (en_male, en_female):
        assert "highpass=f=70" in af
        assert "equalizer=f=3400:" in af  # harshness de-ess
        assert "equalizer=f=6200:" in af  # sibilance de-ess
        assert "highshelf=f=8500:" in af  # airy brilliance
        assert "acompressor=" in af       # dynamic vocal compression
        assert "alimiter=" in af          # peak-safe broadcast limiter
        assert "afade=t=in:ss=0:d=0.008" in af
        assert "afade=t=in:ss=0:d=0.015" in af
    # Gender-calibrated chest resonance
    assert "equalizer=f=150:" in en_male
    assert "equalizer=f=210:" in en_female


def test_english_multilingual_hd_neural_voices_registered_and_legacy_preserved():
    hd_voices = [
        "en-US-AndrewNeural",
        "en-US-AvaMultilingualNeural",
        "en-US-BrianMultilingualNeural",
        "en-US-EmmaMultilingualNeural",
        "en-AU-WilliamMultilingualNeural",
    ]
    for v in hd_voices:
        assert v in tts.PRIORITY_ORDER, f"HD voice missing from PRIORITY_ORDER: {v}"
        assert v in tts.FEATURED_VOICE_TAGS, f"HD voice missing from FEATURED_VOICE_TAGS: {v}"

    assert tts.resolve_tts_voice(preset="en-us-andrew", lang="en") == "en-US-AndrewNeural"
    assert tts.resolve_tts_voice(preset="multi-puck", lang="en") == "en-US-AndrewNeural"
    assert tts.resolve_tts_voice(preset="en-us-ava", lang="en") == "en-US-AvaMultilingualNeural"
    assert tts.resolve_tts_voice(preset="en-us-brian", lang="en") == "en-US-BrianMultilingualNeural"
    assert tts.resolve_tts_voice(preset="en-us-emma", lang="en") == "en-US-EmmaMultilingualNeural"
    assert tts.resolve_tts_voice(preset="en-au-william", lang="en") == "en-AU-WilliamMultilingualNeural"

    # Legacy defaults must remain backward-compatible
    assert tts.resolve_tts_voice(preset="en-gb-male", lang="en") == "en-GB-RyanNeural"
    assert tts.resolve_tts_voice(preset="", lang="en") == "en-GB-RyanNeural"
    assert tts.resolve_tts_voice(preset="ka-soft", voice="en-US-ChristopherNeural", lang="ka") == "ka-GE-EkaNeural"


def test_multilingual_neural_falls_back_to_base_neural_on_no_audio(tmp_path, monkeypatch):
    """If Microsoft returns NoAudioReceived/empty audio for *MultilingualNeural, transparently retry base *Neural."""
    monkeypatch.setattr(tts, "TTS_CACHE_DIR", tmp_path / "tts_cache")
    monkeypatch.setattr(tts, "PREVIEW_DIR", tmp_path / "previews")
    tts.TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tts.PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    tts._IN_FLIGHT_TTS.clear()

    tried_voices = []

    class FlakyMultilingualCommunicate:
        def __init__(self, text, voice, rate, pitch, boundary=None, volume=None):
            self.voice = voice
            tried_voices.append(voice)

        async def stream(self):
            if self.voice.endswith("MultilingualNeural"):
                raise tts.edge_tts.exceptions.NoAudioReceived("No audio was received.")
            yield {"type": "audio", "data": f"ID3:{self.voice}:".encode("utf-8") + b"\x00" * 500}
            yield {"type": "WordBoundary", "text": "Hello", "offset": 500000, "duration": 2500000}

    monkeypatch.setattr(tts.edge_tts, "Communicate", FlakyMultilingualCommunicate)
    monkeypatch.setattr(tts, "trim_speech_silence", lambda b, *a, **kw: b)

    # 1. synthesize_single_speech fallback: en-US-AndrewMultilingualNeural -> en-US-AndrewNeural
    tried_voices.clear()
    audio = asyncio.run(
        tts.synthesize_single_speech(
            "Testing multilingual fallback.",
            voice="en-US-AndrewMultilingualNeural",
            lang="en",
        )
    )
    assert tried_voices == ["en-US-AndrewMultilingualNeural", "en-US-AndrewNeural"]
    assert b"en-US-AndrewNeural" in audio

    # 2. generate_voice_preview fallback: retries neutral prosody, then base en-US-BrianNeural
    tried_voices.clear()
    preview_url = asyncio.run(
        tts.generate_voice_preview(
            voice="en-US-BrianMultilingualNeural",
            preset="en-us-brian",
        )
    )
    assert preview_url.startswith("/api/audio/preview/")
    assert tried_voices[0] == "en-US-BrianMultilingualNeural"
    assert tried_voices[-1] == "en-US-BrianNeural"

    # 3. synthesize_speech_with_timings fallback: retries neutral prosody, then base en-US-AvaNeural
    tried_voices.clear()
    timed = asyncio.run(
        tts.synthesize_speech_with_timings(
            "Hello world.",
            preset="en-us-ava",
            lang="en",
        )
    )
    assert tried_voices[0] == "en-US-AvaMultilingualNeural"
    assert tried_voices[-1] == "en-US-AvaNeural"
    assert timed["voice"] == "en-US-AvaNeural"
    assert timed["timings"] == [{"text": "Hello", "offset_ms": 50.0, "duration_ms": 250.0}]


def test_synthesize_single_speech_isolates_cache_by_preset_and_passes_preset_to_trim(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "TTS_CACHE_DIR", tmp_path)
    tts._IN_FLIGHT_TTS.clear()

    seen_comm = []
    seen_trim = []

    class FakeCommunicate:
        def __init__(self, text, voice, rate, pitch):
            seen_comm.append((voice, rate, pitch))
            self._payload = f"MP3:{voice}:{rate}:{pitch}:".encode("utf-8") + b"\x00" * 500

        async def stream(self):
            yield {"type": "audio", "data": self._payload}

    def fake_trim(raw, lead=25, trail=160, is_ka=False, is_female=False, preset=None):
        seen_trim.append((is_ka, is_female, preset))
        return raw + f"|MASTERED:{preset}".encode("utf-8")

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeCommunicate)
    monkeypatch.setattr(tts, "trim_speech_silence", fake_trim)

    # Synthesize identical text with identical explicit rate/pitch across all 3 male presets:
    # disk cache MUST NOT collide because preset is part of the cache key!
    outputs = {}
    for pid in KA_MALE_PRESETS:
        outputs[pid] = asyncio.run(
            tts.synthesize_single_speech(
                "გამარჯობა, მსოფლიო.",
                preset=pid,
                rate="-5%",
                pitch="-2Hz",
                lang="ka",
            )
        )

    assert len(seen_comm) == 3, "Each Georgian preset must bypass other presets' cache entries"
    assert [t[2] for t in seen_trim] == KA_MALE_PRESETS
    assert outputs["ka-male"] != outputs["ka-actor"]
    assert outputs["ka-actor"] != outputs["ka-classic"]
    assert outputs["ka-male"] != outputs["ka-classic"]

    # Also check default prosody calls across all 6 Georgian voices
    seen_comm.clear()
    seen_trim.clear()
    for pid in KA_PRESETS:
        asyncio.run(tts.synthesize_single_speech("სატესტო წინადადება.", preset=pid, lang="ka"))

    assert [t[2] for t in seen_trim] == KA_PRESETS
    assert [t[1] for t in seen_trim] == [False, False, False, True, True, True]
    assert len(set(seen_comm)) == 6


def test_voices_preview_endpoint_supports_all_six_georgian_presets(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "PREVIEW_DIR", tmp_path)

    captured_calls = []

    class FakeCommunicate:
        def __init__(self, text, voice, rate, pitch):
            self.voice = voice
            self.rate = rate
            self.pitch = pitch
            captured_calls.append({"voice": voice, "rate": rate, "pitch": pitch, "text": text})

        async def stream(self):
            yield {"type": "audio", "data": b"ID3" + b"\x00" * 500}

    trimmed_presets = []

    def fake_trim(raw, lead=25, trail=160, is_ka=False, is_female=False, preset=None):
        trimmed_presets.append((preset, is_ka, is_female))
        return raw + f"|{preset}".encode("utf-8")

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeCommunicate)
    monkeypatch.setattr(tts, "trim_speech_silence", fake_trim)

    client = TestClient(app)
    urls = {}
    for pid in KA_PRESETS:
        resp = client.post("/api/voices/preview", json={"preset": pid})
        assert resp.status_code == 200, resp.text
        urls[pid] = resp.json()["preview_url"]

    # All 6 Georgian voices must generate 6 distinct preview URLs with distinct prosody & timbre
    assert len(set(urls.values())) == 6
    assert [x[0] for x in trimmed_presets] == KA_PRESETS
    assert [x[2] for x in trimmed_presets] == [False, False, False, True, True, True]

    # Verify voice routing (3 Giorgi + 3 Eka) and distinct rates/pitches
    assert [c["voice"] for c in captured_calls] == [
        "ka-GE-GiorgiNeural", "ka-GE-GiorgiNeural", "ka-GE-GiorgiNeural",
        "ka-GE-EkaNeural", "ka-GE-EkaNeural", "ka-GE-EkaNeural",
    ]
    assert captured_calls[0]["rate"] == "-5%" and captured_calls[0]["pitch"] == "-2Hz"
    assert captured_calls[1]["rate"] == "+3%" and captured_calls[1]["pitch"] == "+3Hz"
    assert captured_calls[2]["rate"] == "-10%" and captured_calls[2]["pitch"] == "-5Hz"
    assert captured_calls[3]["rate"] == "-3%" and captured_calls[3]["pitch"] == "-1Hz"
    assert captured_calls[4]["rate"] == "-9%" and captured_calls[4]["pitch"] == "-4Hz"
    assert captured_calls[5]["rate"] == "+4%" and captured_calls[5]["pitch"] == "+4Hz"


def test_tts_timed_endpoint_uses_distinct_preset_prosody_and_preserves_word_timings(monkeypatch):
    seen = []

    class FakeTimedCommunicate:
        def __init__(self, text, voice, rate, pitch, boundary=None):
            seen.append((voice, rate, pitch, boundary))

        async def stream(self):
            yield {"type": "audio", "data": b"ID3TIMED" + b"\x00" * 120}
            yield {"type": "WordBoundary", "text": "გამარჯობა", "offset": 1000000, "duration": 4500000}

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeTimedCommunicate)

    client = TestClient(app)
    res_classic = client.post("/api/tts/timed", json={"text": "გამარჯობა!", "preset": "ka-classic", "lang": "ka"})
    res_modern = client.post("/api/tts/timed", json={"text": "გამარჯობა!", "preset": "ka-modern", "lang": "ka"})

    assert res_classic.status_code == 200
    assert res_modern.status_code == 200
    c_json = res_classic.json()
    m_json = res_modern.json()
    assert c_json["preset"] == "ka-classic"
    assert c_json["rate"] == "-10%" and c_json["pitch"] == "-5Hz"
    assert m_json["preset"] == "ka-modern"
    assert m_json["rate"] == "+4%" and m_json["pitch"] == "+4Hz"
    assert c_json["timings"] == [{"text": "გამარჯობა", "offset_ms": 100.0, "duration_ms": 450.0}]
    assert base64.b64decode(c_json["audio_base64"]).startswith(b"ID3TIMED")


def test_trim_speech_silence_passes_persona_filter_to_ffmpeg_subprocess(monkeypatch):
    monkeypatch.setattr(tts, "_FFMPEG_BIN", "/usr/bin/ffmpeg")
    captured_cmd = {}

    def fake_run(cmd, input=None, capture_output=True, timeout=15, check=True):
        captured_cmd["cmd"] = cmd
        return SimpleNamespace(stdout=b"ID3MASTERED" + b"\x00" * 300)

    with patch("subprocess.run", side_effect=fake_run):
        out = tts.trim_speech_silence(b"ID3RAW" + b"\x00" * 500, is_ka=True, is_female=False, preset="ka-classic")

    assert out.startswith(b"ID3MASTERED")
    af_idx = captured_cmd["cmd"].index("-af") + 1
    af_str = captured_cmd["cmd"][af_idx]
    assert "asetrate=40352" in af_str
    assert "atempo=1.0929" in af_str
    assert "equalizer=f=125:t=q:w=1.0:g=3.8" in af_str


def test_natural_utterance_shaping_for_english_and_georgian():
    en = tts.prepare_en_tts_utterance("See Fig. 3 vs. Ch. 2 (approx. 50 pp. 12) — e.g., 20°C.... etc.[4]")
    assert "Figure 3" in en
    assert "versus Chapter 2" in en
    assert "approximately 50" in en
    assert "for example," in en
    assert "20 degrees Celsius" in en
    assert "etcetera" in en
    assert "[4]" not in en
    assert "...." not in en

    ka = prepare_ka_tts_utterance("„მზე ამოვიდა…“ — თქვა მან:დროა წავიდეთ[2].")
    assert "..." in ka
    assert "მან: დროა" in ka
    assert "[2]" not in ka
    assert "„" not in ka
