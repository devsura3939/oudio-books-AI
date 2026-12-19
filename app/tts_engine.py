import asyncio
import re
import os
import shutil
import hashlib
from typing import List, Dict, Callable, Optional, AsyncGenerator, Union
from pathlib import Path
import edge_tts

from app.config import AUDIO_DIR, MAX_CHUNK_CHARS, DEFAULT_VOICE
from app.models import TTSVoice
from app.georgian_phonetics import verbalize_georgian_for_tts, prepare_ka_tts_utterance

KA_SCRIPT_RE = re.compile(r"[\u10A0-\u10FF\u1C90-\u1CBF]")
EN_SCRIPT_RE = re.compile(r"[A-Za-z]")
_FFMPEG_BIN: Optional[str] = shutil.which("ffmpeg")
_IN_FLIGHT_TTS: Dict[str, asyncio.Future] = {}
_TTS_CACHE_WRITES = 0
_TTS_CACHE_MAX_FILES = 4000


def _text_is_majority_georgian(text: str) -> bool:
    if not text:
        return False
    ka = len(KA_SCRIPT_RE.findall(text))
    if ka == 0:
        return False
    en = len(EN_SCRIPT_RE.findall(text))
    return ka > en


def _prune_tts_cache_if_needed(cache_dir: Path, max_files: int = _TTS_CACHE_MAX_FILES) -> None:
    try:
        files = list(cache_dir.glob("*.mp3"))
        if len(files) <= max_files:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        for old in files[: len(files) - int(max_files * 0.8)]:
            try:
                old.unlink()
            except OSError:
                pass
    except Exception:
        pass

PREVIEW_DIR = AUDIO_DIR / "previews"
PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

# Curated high-priority voices in exact order of quality/popularity
PRIORITY_ORDER = [
    "ka-GE-GiorgiNeural",
    "ka-GE-EkaNeural",
    "en-US-ChristopherNeural",
    "en-US-AriaNeural",
    "en-US-GuyNeural",
    "en-US-JennyNeural",
    "en-US-EricNeural",
    "en-US-AvaNeural",
    "en-US-RogerNeural",
    "en-US-MichelleNeural",
    "en-US-SteffanNeural",
    "en-GB-SoniaNeural",
    "en-GB-RyanNeural",
    "en-GB-LibbyNeural",
    "en-GB-ThomasNeural",
    "en-AU-NatashaNeural",
    "en-AU-WilliamNeural",
    "en-CA-LiamNeural",
    "en-IN-PrabhatNeural",
    "en-IN-NeerjaNeural",
    "es-ES-AlvaroNeural",
    "es-ES-ElviraNeural",
    "es-MX-JorgeNeural",
    "fr-FR-HenriNeural",
    "fr-FR-DeniseNeural",
    "de-DE-ConradNeural",
    "de-DE-KatjaNeural",
    "it-IT-DiegoNeural",
    "it-IT-ElsaNeural",
    "pt-BR-AntonioNeural",
    "pt-BR-FranciscaNeural",
    "ru-RU-DmitryNeural",
    "ru-RU-SvetlanaNeural",
    "ja-JP-KeitaNeural",
    "ja-JP-NanamiNeural",
    "zh-CN-YunxiNeural",
    "zh-CN-XiaoxiaoNeural",
    "ar-SA-HamedNeural",
    "hi-IN-MadhurNeural"
]

FEATURED_VOICE_TAGS = {
    "ka-GE-GiorgiNeural": "🌟 Best Georgian Narrator (Natural & Expressive Male)",
    "ka-GE-EkaNeural": "🌟 Best Georgian Narrator (Warm & Lyrical Female)",
    "en-US-ChristopherNeural": "🌟 Best Male Narrator (Authoritative & Deep)",
    "en-US-AriaNeural": "🌟 Best Female Narrator (Expressive & Engaging)",
    "en-US-GuyNeural": "🌟 Friendly & Natural (Conversational Male)",
    "en-US-JennyNeural": "🌟 Clear & Professional (Female)",
    "en-US-EricNeural": "Dynamic & Energetic (Male)",
    "en-US-AvaNeural": "Expressive Novel Reader (Female)",
    "en-US-RogerNeural": "Deep & Mature (Male)",
    "en-US-MichelleNeural": "Warm & Gentle (Female)",
    "en-US-SteffanNeural": "Articulate & Formal (Male)",
    "en-GB-SoniaNeural": "Classic British Accent (Female)",
    "en-GB-RyanNeural": "Classic British Accent (Male)",
    "en-GB-LibbyNeural": "Warm British Storyteller (Female)",
    "en-GB-ThomasNeural": "Classical British Reader (Male)",
    "en-AU-NatashaNeural": "Australian Accent (Female)",
    "en-AU-WilliamNeural": "Australian Accent (Male)",
    "en-CA-LiamNeural": "Canadian Accent (Male)",
    "en-IN-PrabhatNeural": "Indian Accent (Male)",
    "en-IN-NeerjaNeural": "Indian Accent (Female)",
    "es-ES-AlvaroNeural": "Spanish - Spain (Male)",
    "es-ES-ElviraNeural": "Spanish - Spain (Female)",
    "es-MX-JorgeNeural": "Spanish - Mexico (Male)",
    "fr-FR-HenriNeural": "French (Male)",
    "fr-FR-DeniseNeural": "French (Female)",
    "de-DE-ConradNeural": "German (Male)",
    "de-DE-KatjaNeural": "German (Female)",
    "it-IT-DiegoNeural": "Italian (Male)",
    "it-IT-ElsaNeural": "Italian (Female)",
    "pt-BR-AntonioNeural": "Portuguese - Brazil (Male)",
    "pt-BR-FranciscaNeural": "Portuguese - Brazil (Female)",
    "ru-RU-DmitryNeural": "Russian (Male)",
    "ru-RU-SvetlanaNeural": "Russian (Female)",
    "ja-JP-KeitaNeural": "Japanese (Male)",
    "ja-JP-NanamiNeural": "Japanese (Female)",
    "zh-CN-YunxiNeural": "Chinese - Mandarin (Male)",
    "zh-CN-XiaoxiaoNeural": "Chinese - Mandarin (Female)",
    "ar-SA-HamedNeural": "Arabic (Male)",
    "hi-IN-MadhurNeural": "Hindi (Male)",
}

_VOICE_CACHE: List[TTSVoice] = []

async def get_available_voices() -> List[TTSVoice]:
    """Fetch and categorize all available Neural TTS voices with priority ranking."""
    global _VOICE_CACHE
    if _VOICE_CACHE:
        return _VOICE_CACHE
    
    try:
        raw_voices = await edge_tts.list_voices()
        voices: List[TTSVoice] = []
        
        for v in raw_voices:
            short_name = v.get("ShortName", "")
            locale = v.get("Locale", "")
            gender = v.get("Gender", "")
            friendly = v.get("FriendlyName", short_name)
            
            # Add custom tag if featured
            if short_name in FEATURED_VOICE_TAGS:
                tag = FEATURED_VOICE_TAGS[short_name]
                display_name = f"{short_name} - {tag}"
            else:
                display_name = f"{short_name} ({gender}, {locale})"
            
            voices.append(TTSVoice(
                short_name=short_name,
                name=v.get("Name", short_name),
                gender=gender,
                locale=locale,
                language=locale.split("-")[0],
                friendly_name=display_name
            ))
        
        # Sort using PRIORITY_ORDER first
        def voice_sort_key(v: TTSVoice):
            if v.short_name in PRIORITY_ORDER:
                return (0, PRIORITY_ORDER.index(v.short_name), v.short_name)
            is_english = 0 if v.locale.startswith("en-") else 1
            return (1, is_english, v.locale, v.short_name)
        
        voices.sort(key=voice_sort_key)
        _VOICE_CACHE = voices
        return voices
    except Exception as e:
        print(f"Error fetching voices: {e}")
        # Fallback to curated static list
        fallback = []
        for sname in PRIORITY_ORDER:
            tag = FEATURED_VOICE_TAGS.get(sname, sname)
            fallback.append(TTSVoice(
                short_name=sname,
                name=sname,
                gender="Female" if "Female" in tag or "Aria" in sname or "Sonia" in sname else "Male",
                locale=sname.rsplit("-", 1)[0] if "-" in sname else "en-US",
                language=sname.split("-")[0],
                friendly_name=f"{sname} - {tag}"
            ))
        return fallback

def split_text_into_chunks(text: str, max_chunk_len: int = MAX_CHUNK_CHARS) -> List[str]:
    """Split at whitespace when possible, with a hard provider size limit."""
    from app.text_integrity import split_bounded
    return split_bounded(text.strip(), max_chunk_len) if text and text.strip() else []


def trim_speech_silence(
    audio_bytes: bytes,
    leading_pad_ms: int = 25,
    trailing_pad_ms: int = 160,
    is_ka: bool = False,
    is_female: bool = False
) -> bytes:
    """
    Trims excessive leading and trailing dead air silence while applying studio vocal mastering
    (sub-rumble highpass, gender-calibrated warm chest EQ, consonant clarity, harshness de-esser,
    gentle vocal compression, peak-safe loudness lift, clickless micro fade-in, and 44.1 kHz 160 kbps
    CBR MP3 export for crisp intelligibility across all playback speeds 1.0x-2.0x).
    Safely falls back to unmodified bytes if audio is too short or decoding fails.
    """
    if not audio_bytes or len(audio_bytes) < 400:
        return audio_bytes

    lead_s = max(0.01, leading_pad_ms / 1000.0)
    trail_s = max(0.08, trailing_pad_ms / 1000.0)

    # Single-pass FFmpeg studio mastering + leading/trailing silence trim
    if is_ka:
        # ka-GE neural voices have thin low-mids, wide dynamic drops, and a 3.2kHz synthetic edge;
        # gentle chest warmth + consonant articulation (2150Hz/1350Hz) + de-harshing + dynamic
        # compressor produce warm, intimate, crystal-clear Georgian audiobook narration.
        chest_freq = 215 if is_female else 160
        chest_gain = "2.1" if is_female else "2.5"
        eq_and_gain = (
            "highpass=f=75,"
            f"equalizer=f={chest_freq}:t=q:w=1.05:g={chest_gain},"
            "equalizer=f=1350:t=q:w=1.3:g=1.1,"
            "equalizer=f=2150:t=q:w=1.8:g=0.9,"
            "equalizer=f=3250:t=q:w=1.4:g=-2.3,"
            "equalizer=f=5200:t=q:w=1.6:g=-1.2,"
            "highshelf=f=7500:g=1.5,"
            "acompressor=threshold=-22dB:ratio=2.4:attack=6:release=110:makeup=3.2,"
            "volume=2.0dB,"
            "alimiter=limit=0.84:level=false:attack=4:release=55,"
            "afade=t=in:ss=0:d=0.008"
        )
    else:
        eq_and_gain = (
            "highpass=f=70,"
            "equalizer=f=180:t=q:w=1.2:g=0.8,"
            "volume=3.0dB,"
            "alimiter=limit=0.82:level=false:attack=5:release=60"
        )

    af = (
        f"{eq_and_gain},"
        f"silenceremove=start_periods=1:start_duration=0:start_threshold=-46dB:start_silence={lead_s:.3f},"
        "areverse,"
        f"silenceremove=start_periods=1:start_duration=0:start_threshold=-46dB:start_silence={trail_s:.3f},"
        "areverse"
    )

    if _FFMPEG_BIN:
        try:
            import subprocess
            from app.runtime_guard import FFMPEG_BULKHEAD, is_local_llm_busy
            # CPU-Aware Audio Protection: when local Ollama LLM is crunching a recap/OCR AND
            # >=2 FFmpeg jobs are already running on 4 ARM cores, serve raw Edge-TTS MP3
            # immediately so audiobook narration never buffers or stutters.
            if is_local_llm_busy() and FFMPEG_BULKHEAD.active >= 2:
                return audio_bytes
            with FFMPEG_BULKHEAD.acquire(timeout=10.0) as acquired:
                if not acquired:
                    # Under heavy multi-user burst, serve raw MP3 cleanly instead of starving CPU
                    return audio_bytes
                proc = subprocess.run(
                    [
                        _FFMPEG_BIN, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "mp3", "-i", "pipe:0",
                        "-af", af,
                        "-ar", "44100", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "160k",
                        "-f", "mp3", "pipe:1",
                    ],
                    input=audio_bytes,
                    capture_output=True,
                    timeout=15,
                    check=True,
                )
            out_bytes = proc.stdout
            return out_bytes if len(out_bytes) > 200 else audio_bytes
        except FileNotFoundError:
            pass
        except Exception:
            return audio_bytes

    # Fallback: pydub when ffmpeg binary is resolved via pydub configuration
    try:
        import io
        from pydub import AudioSegment, silence

        seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format="mp3")
        if len(seg) < 300:
            return audio_bytes

        ranges = silence.detect_nonsilent(seg, min_silence_len=50, silence_thresh=-46)
        if not ranges:
            return audio_bytes

        start_trim = max(0, ranges[0][0] - leading_pad_ms)
        end_trim = min(len(seg), ranges[-1][1] + trailing_pad_ms)
        if len(seg) - (end_trim - start_trim) < 120:
            return audio_bytes

        trimmed = seg[start_trim:end_trim]
        if trimmed.dBFS != float("-inf"):
            gain = min(-16.5 - trimmed.dBFS, -1.5 - trimmed.max_dBFS)
            if abs(gain) > 0.3:
                trimmed = trimmed.apply_gain(gain)
        buf = io.BytesIO()
        trimmed.export(buf, format="mp3", bitrate="160k")
        out_bytes = buf.getvalue()
        return out_bytes if len(out_bytes) > 200 else audio_bytes
    except Exception:
        return audio_bytes


async def synthesize_text_to_file(
    text: str,
    output_path: Path,
    voice: str = DEFAULT_VOICE,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    volume: str = "+0%",
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> bool:
    """Synthesize text to an MP3 file using Edge-TTS with chunking and progress reporting."""
    chunks = split_text_into_chunks(text)
    if not chunks:
        return False
    
    total_chunks = len(chunks)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    temp_path = output_path.with_suffix(".tmp.mp3")
    wrote_audio = False

    try:
        with open(temp_path, "wb") as outfile:
            for idx, chunk in enumerate(chunks):
                if progress_callback:
                    prog = round((idx / total_chunks) * 100, 1)
                    progress_callback(prog, f"Synthesizing chunk {idx + 1}/{total_chunks}...")
                
                is_ka = bool(KA_SCRIPT_RE.search(chunk)) or voice.startswith("ka-")
                spoken_text = prepare_ka_tts_utterance(verbalize_georgian_for_tts(chunk)) if is_ka else prepare_en_tts_utterance(chunk)
                if not spoken_text.strip():
                    continue

                eff_rate = "-5%" if (is_ka and rate == "+0%") else rate
                eff_pitch = "-2Hz" if (is_ka and pitch == "+0Hz") else pitch
                communicate = edge_tts.Communicate(
                    text=spoken_text,
                    voice=voice,
                    rate=eff_rate,
                    pitch=eff_pitch,
                    volume=volume
                )
                
                chunk_bytes = bytearray()
                async for chunk_data in communicate.stream():
                    if chunk_data["type"] == "audio":
                        chunk_bytes.extend(chunk_data["data"])
                if not chunk_bytes:
                    raise RuntimeError(f"Voice returned no audio for chunk {idx + 1}; chapter was not published")
                
                outfile.write(bytes(chunk_bytes))
                wrote_audio = True
                
                await asyncio.sleep(0.01)

        if not wrote_audio:
            temp_path.unlink(missing_ok=True)
            return False

        if temp_path.exists():
            temp_path.replace(output_path)
            
        if progress_callback:
            progress_callback(100.0, "Audiobook chapter ready!")
            
        return True
    except Exception as e:
        print(f"Synthesis error: {e}")
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise e

async def generate_voice_preview(
    voice: str = DEFAULT_VOICE,
    text: Optional[str] = None,
    rate: str = "+0%",
    pitch: str = "+0Hz"
) -> str:
    """Generate or retrieve a cached audio preview for a specific voice."""
    is_ka = voice.startswith("ka-") or (text is not None and bool(KA_SCRIPT_RE.search(text)))
    if not text or text == "Welcome to your high quality AI audiobook studio. Reading your favorite books with natural voice.":
        if is_ka:
            text = "მოგესალმებით თქვენს მაღალი ხარისხის აუდიოწიგნების სტუდიაში. ჩვენ ვკითხულობთ თქვენს საყვარელ წიგნებს ბუნებრივი და ცოცხალი ხმით."
        else:
            text = "Welcome to your high quality AI audiobook studio. Reading your favorite books with natural voice."

    spoken_text = prepare_ka_tts_utterance(verbalize_georgian_for_tts(text)) if is_ka else text
    eff_rate = "-5%" if (is_ka and rate == "+0%") else rate
    eff_pitch = "-2Hz" if (is_ka and pitch == "+0Hz") else pitch

    is_female = "eka" in voice.lower()
    key = f"v6_{voice}_{eff_rate}_{eff_pitch}_{spoken_text}"
    hash_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    filename = f"preview_{voice}_{hash_key}.mp3"
    filepath = PREVIEW_DIR / filename
    
    if not filepath.exists():
        communicate = edge_tts.Communicate(text=spoken_text, voice=voice, rate=eff_rate, pitch=eff_pitch)
        raw = bytearray()
        async for chunk_data in communicate.stream():
            if chunk_data["type"] == "audio":
                raw.extend(chunk_data["data"])
        if raw:
            mastered = await asyncio.to_thread(trim_speech_silence, bytes(raw), 25, 145, is_ka, is_female)
            filepath.write_bytes(mastered)
        else:
            await communicate.save(str(filepath))
        
    return f"/api/audio/preview/{filename}"


TTS_CACHE_DIR = AUDIO_DIR / "tts_cache"
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

PRESET_TO_EDGE_VOICE: Dict[str, str] = {
    # 🇬🇪 Georgian Presets
    "ka-male": "ka-GE-GiorgiNeural",
    "ka-actor": "ka-GE-GiorgiNeural",
    "ka-classic": "ka-GE-GiorgiNeural",
    "ka-female": "ka-GE-EkaNeural",
    "ka-soft": "ka-GE-EkaNeural",
    "ka-modern": "ka-GE-EkaNeural",
    "ka-ge-giorgi": "ka-GE-GiorgiNeural",
    "ka-ge-eka": "ka-GE-EkaNeural",

    # 🇬🇧 English British Presets
    "en-gb-male": "en-GB-RyanNeural",
    "en-gb-female": "en-GB-SoniaNeural",
    "en-gb-libby": "en-GB-LibbyNeural",
    "en-gb-thomas": "en-GB-ThomasNeural",

    # 🇺🇸 English American Presets
    "en-us-storyteller": "en-US-ChristopherNeural",
    "en-us-aria": "en-US-AriaNeural",
    "en-us-male": "en-US-GuyNeural",
    "en-us-female": "en-US-JennyNeural",
    "en-us-eric": "en-US-EricNeural",
    "en-us-ava": "en-US-AvaNeural",
    "en-neutral": "en-US-AriaNeural",

    # 🌍 Multilingual
    "multi-puck": "en-US-GuyNeural",
    "multi-fenrir": "en-US-ChristopherNeural",
}

PRESET_DEFAULT_PROSODY: Dict[str, tuple[str, str]] = {
    "ka-male": ("-5%", "-2Hz"),
    "ka-actor": ("-2%", "-1Hz"),
    "ka-classic": ("-8%", "-3Hz"),
    "ka-female": ("-4%", "-1Hz"),
    "ka-soft": ("-7%", "-2Hz"),
    "ka-modern": ("-1%", "+0Hz"),
    "ka-ge-giorgi": ("-5%", "-2Hz"),
    "ka-ge-eka": ("-4%", "-1Hz"),
    "en-gb-male": ("-3%", "-1Hz"),
    "en-gb-female": ("-2%", "+0Hz"),
    "en-gb-libby": ("-3%", "-1Hz"),
    "en-gb-thomas": ("-3%", "-2Hz"),
    "en-us-storyteller": ("-4%", "-2Hz"),
    "en-us-aria": ("-2%", "+1Hz"),
    "en-us-male": ("-2%", "+0Hz"),
    "en-us-female": ("-2%", "+0Hz"),
    "en-us-eric": ("-3%", "-3Hz"),
    "en-us-ava": ("-2%", "+0Hz"),
    "en-neutral": ("+0%", "+0Hz"),
}

def _normalize_preset_key(preset: Optional[str]) -> str:
    if not preset or not isinstance(preset, str):
        return ""
    clean = preset.strip().lower()
    if clean.startswith("preset:"):
        clean = clean[7:]
    return clean

def resolve_tts_voice(preset: Optional[str] = None, voice: Optional[str] = None, text: str = "", lang: Optional[str] = None) -> str:
    """Intelligently map presets or custom voice IDs to verified Edge-TTS neural voices."""
    lang_code = str(lang or "").strip().lower()
    clean_preset = _normalize_preset_key(preset)
    wants_ka = lang_code.startswith("ka") or (not lang_code.startswith("en") and _text_is_majority_georgian(text))

    if voice and isinstance(voice, str) and voice.strip():
        # Strip descriptive labels like 'ka-GE-GiorgiNeural - ka-GE (Male)'
        clean = voice.split(" - ")[0].split("(")[0].strip()
        if clean:
            # Guard multilingual presets / English Edge voices accidentally sent for Georgian text
            if wants_ka and clean.lower().startswith("en-"):
                return "ka-GE-GiorgiNeural"
            return clean

    if clean_preset and clean_preset in PRESET_TO_EDGE_VOICE:
        mapped = PRESET_TO_EDGE_VOICE[clean_preset]
        if wants_ka and mapped.lower().startswith("en-"):
            return "ka-GE-GiorgiNeural"
        return mapped

    # Inspect explicit language first; only fall back to majority script when lang is absent/auto
    if lang_code.startswith("en"):
        return "en-GB-RyanNeural"
    if lang_code.startswith("ka"):
        return "ka-GE-GiorgiNeural"
    if _text_is_majority_georgian(text):
        return "ka-GE-GiorgiNeural"
    return "en-GB-RyanNeural"

def format_tts_rate(rate) -> str:
    """Normalize speech rate delta into Edge-TTS percentage format (e.g. '+0%', '-10%')."""
    if rate is None:
        return "+0%"
    if isinstance(rate, (int, float)):
        # Float speed multipliers (e.g. 1.0, 1.25) vs explicit percentage ints
        if isinstance(rate, float) and 0.2 <= rate <= 3.0:
            pct = int(round((float(rate) - 1.0) * 100))
        else:
            pct = int(round(float(rate)))
        pct = max(-50, min(80, pct))
        return f"{pct:+d}%"
    s = str(rate).strip()
    if s.endswith("%"):
        return s if s.startswith(("+", "-")) else f"+{s}"
    try:
        f = float(s)
        if "." in s and 0.2 <= f <= 3.0:
            pct = int(round((f - 1.0) * 100))
        else:
            pct = int(round(f))
        pct = max(-50, min(80, pct))
        return f"{pct:+d}%"
    except Exception:
        return "+0%"

def format_tts_pitch(pitch) -> str:
    """Normalize pitch delta into Edge-TTS Hertz format (e.g. '+0Hz', '-2Hz')."""
    if pitch is None:
        return "+0Hz"
    if isinstance(pitch, (int, float)):
        # Guard legacy Web Speech pitch multiplier default (1.0 == 0Hz offset)
        if isinstance(pitch, float) and abs(pitch - 1.0) < 0.001:
            return "+0Hz"
        hz = max(-20, min(20, int(round(float(pitch)))))
        return f"{hz:+d}Hz"
    s = str(pitch).strip()
    if s.endswith("Hz"):
        return s if s.startswith(("+", "-")) else f"+{s}"
    try:
        f = float(s)
        if "." in s and abs(f - 1.0) < 0.001:
            return "+0Hz"
        hz = max(-20, min(20, int(round(f))))
        return f"{hz:+d}Hz"
    except Exception:
        return "+0Hz"

def prepare_en_tts_utterance(text: str) -> str:
    """
    Acoustic & linguistic utterance shaping for English Edge-TTS narration:
    - Rescues legacy English OCR scars ("there we're" -> "there were", "we'll-known" -> "well-known",
      "as we'll as" -> "as well as", "I9th" -> "19th", "2oth" -> "20th", "2ist" -> "21st",
      "I96os" -> "1960s", "Iife" -> "life", "H ERMANN" -> "HERMANN") so already-imported books
      narrate accurately without mispronouncing contractions or broken ordinals.
    - Strips bracketed academic footnotes ([1], [23]) and stray markdown symbols (*, _, #, |, ~).
    - Smooths glued double dashes ("word--word" / "word—word") and excessive ellipses ("....").
    """
    if not text or not isinstance(text, str):
        return ""
    out = text
    try:
        from app.english_linguistics import rescue_corrupted_english_ocr
        out = rescue_corrupted_english_ocr(out)
    except Exception:
        pass
    out = re.sub(r"\[\s*\d+\s*\]", "", out)
    # Expand common scientific/editorial symbols for crisp English narration
    out = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*C\b", r"\1 degrees Celsius", out)
    out = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*F\b", r"\1 degrees Fahrenheit", out)
    out = re.sub(r"\be\.g\.(?:\s*,)?", "for example,", out, flags=re.IGNORECASE)
    out = re.sub(r"\bi\.e\.(?:\s*,)?", "that is,", out, flags=re.IGNORECASE)
    out = re.sub(r"[*_#~|]", "", out)
    out = re.sub(r"\.{4,}", "...", out)
    out = re.sub(r"(?<=\w)--+(?=\w)", ", ", out)
    out = re.sub(r"(?<=\w)[—–](?=\w)", ", ", out)
    out = re.sub(r",\.", ".", out)
    out = re.sub(r";\.", ";", out)
    out = re.sub(r",\s*,+", ",", out)
    out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out)
    out = re.sub(r"[ \t]+", " ", out).strip()
    return out


async def synthesize_single_speech(
    text: str,
    preset: Optional[str] = None,
    voice: Optional[str] = None,
    rate: Optional[Union[str, float, int]] = None,
    pitch: Optional[Union[str, float, int]] = None,
    lang: Optional[str] = None
) -> bytes:
    """Synthesizes a single sentence or paragraph directly to mastered MP3 audio bytes with LRU disk caching and in-flight coalescing."""
    global _TTS_CACHE_WRITES
    chosen_voice = resolve_tts_voice(preset=preset, voice=voice, text=text, lang=lang)
    lang_code = str(lang or "").strip().lower()
    if chosen_voice.startswith("ka-"):
        is_ka = True
    elif chosen_voice.startswith("en-") or lang_code.startswith("en"):
        is_ka = False
    elif lang_code.startswith("ka"):
        is_ka = True
    else:
        is_ka = _text_is_majority_georgian(text)

    clean_preset = _normalize_preset_key(preset)
    default_rate, default_pitch = PRESET_DEFAULT_PROSODY.get(
        clean_preset,
        ("-5%", "-2Hz") if is_ka else ("+0%", "+0Hz")
    )
    rate_str = format_tts_rate(rate) if rate is not None else default_rate
    pitch_str = format_tts_pitch(pitch) if pitch is not None else default_pitch

    spoken_text = prepare_ka_tts_utterance(verbalize_georgian_for_tts(text)) if is_ka else prepare_en_tts_utterance(text)
    is_female = ("eka" in chosen_voice.lower()) or any(k in clean_preset for k in ("female", "soft", "modern"))

    # Compute cache key (v6_r8 includes KA decimal/currency/percent/°C/ratio/B2B/year-range/mg & EN °C/e.g. verbalization)
    key = f"v6_r8_{chosen_voice}_{rate_str}_{pitch_str}_{spoken_text.strip()}"
    hash_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    cache_path = TTS_CACHE_DIR / f"{hash_key}.mp3"

    if cache_path.exists() and cache_path.stat().st_size > 0:
        return cache_path.read_bytes()

    # Coalesce concurrent requests (e.g. foreground + prefetch) for the exact same utterance
    existing = _IN_FLIGHT_TTS.get(hash_key)
    if existing is not None and not existing.done():
        try:
            return await asyncio.shield(existing)
        except asyncio.CancelledError:
            cur_task = asyncio.current_task()
            if not existing.cancelled() or (cur_task is not None and getattr(cur_task, "cancelling", lambda: 0)() > 0):
                raise
            # Owner task was cancelled while this caller is still active: fall through and synthesize fresh

    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()
    # Prevent "Future exception was never retrieved" warnings when no coalesced waiter exists
    fut.add_done_callback(lambda f: None if f.cancelled() else f.exception())
    _IN_FLIGHT_TTS[hash_key] = fut
    try:
        communicate = edge_tts.Communicate(
            text=spoken_text,
            voice=chosen_voice,
            rate=rate_str,
            pitch=pitch_str
        )

        audio_data = bytearray()
        async for chunk_data in communicate.stream():
            if chunk_data["type"] == "audio":
                audio_data.extend(chunk_data["data"])

        if not audio_data:
            raise RuntimeError(f"Edge-TTS returned no audio for voice '{chosen_voice}'")

        raw_bytes = bytes(audio_data)
        audio_bytes = await asyncio.to_thread(trim_speech_silence, raw_bytes, 25, 145 if is_ka else 160, is_ka, is_female)
        try:
            tmp_cache_path = TTS_CACHE_DIR / f".{hash_key}.{os.getpid()}.{id(fut)}.tmp"
            tmp_cache_path.write_bytes(audio_bytes)
            os.replace(tmp_cache_path, cache_path)
            _TTS_CACHE_WRITES += 1
            if _TTS_CACHE_WRITES % 100 == 0:
                await asyncio.to_thread(_prune_tts_cache_if_needed, TTS_CACHE_DIR)
        except Exception as err:
            print(f"[tts_engine] Disk cache write failed: {err}")

        if not fut.done():
            fut.set_result(audio_bytes)
        return audio_bytes
    except asyncio.CancelledError:
        if not fut.done():
            fut.cancel()
        raise
    except BaseException as exc:
        if not fut.done():
            fut.set_exception(exc)
        raise
    finally:
        if _IN_FLIGHT_TTS.get(hash_key) is fut:
            _IN_FLIGHT_TTS.pop(hash_key, None)


async def synthesize_speech_with_timings(
    text: str,
    preset: Optional[str] = None,
    voice: Optional[str] = None,
    rate: Optional[Union[str, float, int]] = None,
    pitch: Optional[Union[str, float, int]] = None,
    lang: Optional[str] = None,
) -> Dict[str, object]:
    """
    Synthesizes speech via Edge-TTS while capturing native WordBoundary / SentenceBoundary
    timestamps (in milliseconds) alongside the audio bytes so the Reader can perform
    frame-accurate karaoke word highlighting and multi-sentence paragraph audio batching.
    """
    import base64

    chosen_voice = resolve_tts_voice(preset=preset, voice=voice, text=text, lang=lang)
    lang_code = str(lang or "").strip().lower()
    if chosen_voice.startswith("ka-"):
        is_ka = True
    elif chosen_voice.startswith("en-") or lang_code.startswith("en"):
        is_ka = False
    elif lang_code.startswith("ka"):
        is_ka = True
    else:
        is_ka = _text_is_majority_georgian(text)

    clean_preset = _normalize_preset_key(preset)
    default_rate, default_pitch = PRESET_DEFAULT_PROSODY.get(
        clean_preset,
        ("-5%", "-2Hz") if is_ka else ("+0%", "+0Hz"),
    )
    rate_str = format_tts_rate(rate) if rate is not None else default_rate
    pitch_str = format_tts_pitch(pitch) if pitch is not None else default_pitch
    spoken_text = prepare_ka_tts_utterance(verbalize_georgian_for_tts(text)) if is_ka else prepare_en_tts_utterance(text)

    try:
        communicate = edge_tts.Communicate(
            text=spoken_text,
            voice=chosen_voice,
            rate=rate_str,
            pitch=pitch_str,
            boundary="WordBoundary",
        )
    except TypeError:
        communicate = edge_tts.Communicate(
            text=spoken_text,
            voice=chosen_voice,
            rate=rate_str,
            pitch=pitch_str,
        )

    audio_data = bytearray()
    timings: List[Dict[str, object]] = []
    boundary_type = "none"

    async for chunk_data in communicate.stream():
        ctype = chunk_data.get("type")
        if ctype == "audio":
            audio_data.extend(chunk_data["data"])
        elif ctype in ("WordBoundary", "SentenceBoundary"):
            boundary_type = ctype
            timings.append({
                "text": chunk_data.get("text", ""),
                "offset_ms": round(float(chunk_data.get("offset", 0)) / 10000.0, 1),
                "duration_ms": round(float(chunk_data.get("duration", 0)) / 10000.0, 1),
            })

    if not audio_data:
        raise RuntimeError(f"Edge-TTS returned no timed audio for voice '{chosen_voice}'")

    # Keep raw Edge-TTS stream untouched so word timestamps stay 100% aligned to playback time
    raw_bytes = bytes(audio_data)
    return {
        "audio_base64": base64.b64encode(raw_bytes).decode("ascii"),
        "mime_type": "audio/mpeg",
        "voice": chosen_voice,
        "rate": rate_str,
        "pitch": pitch_str,
        "boundary_type": boundary_type,
        "timings": timings,
    }


