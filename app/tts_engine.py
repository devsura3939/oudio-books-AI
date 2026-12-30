import asyncio
import re
import os
import shutil
import hashlib
import time
import uuid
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
_TTS_CACHE_MAX_FILES = int(os.environ.get("ENGBOT_TTS_CACHE_MAX_FILES", "4000"))
_TTS_CACHE_MAX_BYTES = int(os.environ.get("ENGBOT_TTS_CACHE_MAX_BYTES", str(400 * 1024 * 1024)))
_PREVIEW_CACHE_MAX_FILES = 500
_PREVIEW_CACHE_MAX_BYTES = 60 * 1024 * 1024


def _text_is_majority_georgian(text: str) -> bool:
    if not text:
        return False
    ka = len(KA_SCRIPT_RE.findall(text))
    if ka == 0:
        return False
    en = len(EN_SCRIPT_RE.findall(text))
    return ka > en


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    """
    Atomically write bytes to `dest` via a worker-unique temp file in the same directory
    and `os.replace`, preventing concurrent Uvicorn workers from ever reading partial MP3s.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.parent / f".{dest.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, dest)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _prune_tts_cache_if_needed(
    cache_dir: Path,
    max_files: int = _TTS_CACHE_MAX_FILES,
    max_bytes: int = _TTS_CACHE_MAX_BYTES,
) -> int:
    """
    Disk-safe byte-budgeted and count-budgeted LRU pruner for TTS MP3 caches.
    Also sweeps stale orphaned `.tmp` files (>5 min old) left behind by crashed workers.
    Returns the number of evicted `.mp3` files.
    """
    evicted = 0
    try:
        now = time.time()
        # Sweep stale orphaned temp files safely across workers
        for tmp_file in cache_dir.glob("*.tmp"):
            try:
                if now - tmp_file.stat().st_mtime > 300.0:
                    tmp_file.unlink(missing_ok=True)
            except OSError:
                pass

        entries: List[tuple[float, int, Path]] = []
        total_bytes = 0
        for p in cache_dir.glob("*.mp3"):
            try:
                st = p.stat()
                entries.append((st.st_mtime, st.st_size, p))
                total_bytes += st.st_size
            except OSError:
                continue

        if len(entries) <= max_files and total_bytes <= max_bytes:
            return 0

        entries.sort(key=lambda item: item[0])
        target_files = max(0, int(max_files * 0.8))
        target_bytes = max(0, int(max_bytes * 0.8))
        remaining_files = len(entries)
        remaining_bytes = total_bytes

        for _mtime, size, old_path in entries:
            if remaining_files <= target_files and remaining_bytes <= target_bytes:
                break
            try:
                old_path.unlink()
                evicted += 1
                remaining_files -= 1
                remaining_bytes -= size
            except OSError:
                pass
    except Exception:
        pass
    return evicted

PREVIEW_DIR = AUDIO_DIR / "previews"
PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

# Curated high-priority voices in exact order of quality/popularity
PRIORITY_ORDER = [
    "ka-GE-GiorgiNeural",
    "ka-GE-EkaNeural",
    "en-US-AndrewNeural",
    "en-US-AvaMultilingualNeural",
    "en-US-BrianMultilingualNeural",
    "en-US-EmmaMultilingualNeural",
    "en-AU-WilliamMultilingualNeural",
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
    "en-US-AndrewNeural": "🌟 Ultra-Human HD Narrator (Warm & Expressive Male)",
    "en-US-AvaMultilingualNeural": "🌟 Ultra-Human HD Multilingual (Warm & Natural Female)",
    "en-US-BrianMultilingualNeural": "🌟 Ultra-Human HD Multilingual (Deep & Smooth Male)",
    "en-US-EmmaMultilingualNeural": "🌟 Ultra-Human HD Multilingual (Bright & Articulate Female)",
    "en-AU-WilliamMultilingualNeural": "🌟 Ultra-Human HD Multilingual (Australian Storyteller Male)",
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

# Persona-calibrated vocal-tract formant scaling & broadcast EQ profiles.
# Formant scaling uses aresample=44100,asetrate=44100*F,aresample=44100,atempo=1/F
# with subtle, natural ratios (0.915..1.075) so each of the 6 Georgian narrators
# has a genuinely distinct, human-sounding vocal tract & timbre without artifacts.
VOICE_TIMBRE_PROFILES: Dict[str, Dict[str, object]] = {
    # 🇬🇪 6 Distinct Georgian Personas (studio booth low-mid warmth 180-260Hz + surgical 6.2-7.8kHz de-essing)
    "ka-male": {
        "formant": 1.00,
        "highpass": 75,
        "eq": (
            "equalizer=f=165:t=q:w=1.05:g=2.4,"
            "equalizer=f=215:t=q:w=1.25:g=0.9,"
            "equalizer=f=1350:t=q:w=1.3:g=1.1,"
            "equalizer=f=2150:t=q:w=1.7:g=1.0,"
            "equalizer=f=3250:t=q:w=1.4:g=-2.2,"
            "equalizer=f=5200:t=q:w=1.6:g=-1.2,"
            "equalizer=f=6800:t=q:w=2.4:g=-2.0,"
            "highshelf=f=9000:g=1.2"
        ),
        "compressor": "acompressor=threshold=-22dB:ratio=2.4:attack=6:release=110:makeup=3.1",
        "volume_db": "1.9dB",
        "limiter": "alimiter=limit=0.84:level=false:attack=4:release=55",
    },
    "ka-actor": {
        "formant": 1.075,
        "highpass": 80,
        "eq": (
            "equalizer=f=190:t=q:w=1.15:g=1.3,"
            "equalizer=f=1800:t=q:w=1.35:g=1.8,"
            "equalizer=f=2500:t=q:w=1.7:g=1.1,"
            "equalizer=f=3400:t=q:w=1.5:g=-1.6,"
            "equalizer=f=5400:t=q:w=1.6:g=-1.0,"
            "equalizer=f=7200:t=q:w=2.5:g=-2.1,"
            "highshelf=f=9200:g=1.6"
        ),
        "compressor": "acompressor=threshold=-21dB:ratio=2.5:attack=5:release=100:makeup=3.0",
        "volume_db": "1.8dB",
        "limiter": "alimiter=limit=0.84:level=false:attack=4:release=50",
    },
    "ka-classic": {
        "formant": 0.915,
        "highpass": 65,
        "eq": (
            "equalizer=f=125:t=q:w=1.0:g=3.8,"
            "equalizer=f=240:t=q:w=1.2:g=1.3,"
            "equalizer=f=1450:t=q:w=1.4:g=1.0,"
            "equalizer=f=3200:t=q:w=1.4:g=-2.6,"
            "equalizer=f=5000:t=q:w=1.6:g=-1.6,"
            "equalizer=f=6400:t=q:w=2.4:g=-1.9,"
            "highshelf=f=8500:g=-0.6"
        ),
        "compressor": "acompressor=threshold=-22dB:ratio=2.3:attack=7:release=120:makeup=3.1",
        "volume_db": "2.0dB",
        "limiter": "alimiter=limit=0.84:level=false:attack=4:release=60",
    },
    "ka-female": {
        "formant": 1.00,
        "highpass": 80,
        "eq": (
            "equalizer=f=215:t=q:w=1.05:g=2.1,"
            "equalizer=f=1450:t=q:w=1.3:g=1.1,"
            "equalizer=f=2200:t=q:w=1.8:g=0.9,"
            "equalizer=f=3300:t=q:w=1.4:g=-2.2,"
            "equalizer=f=5400:t=q:w=1.6:g=-1.4,"
            "equalizer=f=7100:t=q:w=2.4:g=-2.2,"
            "highshelf=f=9200:g=1.2"
        ),
        "compressor": "acompressor=threshold=-22dB:ratio=2.4:attack=6:release=110:makeup=3.0",
        "volume_db": "1.9dB",
        "limiter": "alimiter=limit=0.84:level=false:attack=4:release=55",
    },
    "ka-soft": {
        "formant": 0.925,
        "highpass": 72,
        "eq": (
            "equalizer=f=195:t=q:w=1.0:g=3.2,"
            "equalizer=f=1200:t=q:w=1.4:g=0.8,"
            "equalizer=f=3200:t=q:w=1.4:g=-2.4,"
            "equalizer=f=4500:t=q:w=1.5:g=-2.5,"
            "equalizer=f=6600:t=q:w=2.3:g=-2.0,"
            "highshelf=f=8600:g=-0.6"
        ),
        "compressor": "acompressor=threshold=-23dB:ratio=2.1:attack=8:release=130:makeup=2.8",
        "volume_db": "1.8dB",
        "limiter": "alimiter=limit=0.83:level=false:attack=5:release=60",
    },
    "ka-modern": {
        "formant": 1.075,
        "highpass": 85,
        "eq": (
            "equalizer=f=230:t=q:w=1.15:g=1.1,"
            "equalizer=f=1600:t=q:w=1.35:g=1.0,"
            "equalizer=f=2400:t=q:w=1.5:g=1.8,"
            "equalizer=f=3500:t=q:w=1.5:g=-1.5,"
            "equalizer=f=5800:t=q:w=1.7:g=-1.0,"
            "equalizer=f=7600:t=q:w=2.5:g=-2.2,"
            "highshelf=f=9400:g=1.8"
        ),
        "compressor": "acompressor=threshold=-21dB:ratio=2.4:attack=5:release=100:makeup=3.0",
        "volume_db": "1.8dB",
        "limiter": "alimiter=limit=0.84:level=false:attack=4:release=50",
    },
}
VOICE_TIMBRE_PROFILES["ka-ge-giorgi"] = VOICE_TIMBRE_PROFILES["ka-male"]
VOICE_TIMBRE_PROFILES["ka-ge-eka"] = VOICE_TIMBRE_PROFILES["ka-female"]

_FEMALE_VOICE_HINTS = (
    "eka", "ava", "emma", "aria", "jenny", "sonia", "libby", "michelle",
    "natasha", "neerja", "elvira", "denise", "katja", "elsa", "francisca",
    "svetlana", "nanami", "xiaoxiao", "female", "soft", "modern",
)


def _is_female_voice(voice: Optional[str] = None, preset: Optional[str] = None) -> bool:
    combined = f"{voice or ''} {preset or ''}".lower()
    return any(tok in combined for tok in _FEMALE_VOICE_HINTS)


def _multilingual_fallback_voice(voice: str) -> Optional[str]:
    """Map '*MultilingualNeural' voices to their base '*Neural' fallback (e.g. AndrewMultilingualNeural -> AndrewNeural)."""
    if isinstance(voice, str) and voice.endswith("MultilingualNeural"):
        return voice[:-len("MultilingualNeural")] + "Neural"
    return None


def _voice_attempts(voice: str, rate: str, pitch: str) -> List[tuple[str, str, str]]:
    """Keep ordinary and timestamped playback on the same retry policy."""
    attempts: List[tuple[str, str, str]] = [(voice, rate, pitch)]
    if rate != "+0%" or pitch != "+0Hz":
        attempts.append((voice, "+0%", "+0Hz"))
    fallback = _multilingual_fallback_voice(voice)
    if fallback and fallback != voice:
        attempts.append((fallback, rate, pitch))
        if rate != "+0%" or pitch != "+0Hz":
            attempts.append((fallback, "+0%", "+0Hz"))
    # Ultimate safety net when Microsoft intermittently returns NoAudioReceived for a voice (e.g. AndrewNeural)
    safe_net = (
        ("ka-GE-EkaNeural" if _is_female_voice(voice) else "ka-GE-GiorgiNeural")
        if str(voice or "").lower().startswith("ka-")
        else ("en-US-AvaMultilingualNeural" if _is_female_voice(voice) else "en-US-BrianMultilingualNeural")
    )
    if safe_net != voice and safe_net != fallback and str(voice or "").lower().startswith(("en-", "ka-")):
        attempts.append((safe_net, "+0%", "+0Hz"))

    if voice in PRIORITY_ORDER and not voice.startswith("en-"):
        locale = voice.rsplit("-", 1)[0] + "-"
        alternate = next((v for v in PRIORITY_ORDER if v.startswith(locale) and v != voice), None)
        if alternate and not any(attempt[0] == alternate for attempt in attempts):
            attempts.append((alternate, "+0%", "+0Hz"))
            # A short outage can affect both voices. Allow a final spaced attempt.
            if voice.startswith("ru-"):
                attempts.append((voice, "+0%", "+0Hz"))
    return attempts


async def _stream_edge_tts_audio(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    volume: Optional[str] = None,
) -> tuple[bytes, str]:
    """
    Stream audio bytes from Edge-TTS with automatic transparent fallback from
    '*MultilingualNeural' to base '*Neural' when Microsoft returns NoAudioReceived or empty audio.
    """
    attempts = _voice_attempts(voice, rate, pitch)
    last_exc: Optional[BaseException] = None
    for idx, (candidate, eff_rate, eff_pitch) in enumerate(attempts):
        if idx >= 2 and idx == len(attempts) - 1 and voice.startswith("ru-"):
            await asyncio.sleep(1.5)
        try:
            kwargs = {"text": text, "voice": candidate, "rate": eff_rate, "pitch": eff_pitch}
            if volume is not None:
                kwargs["volume"] = volume
            communicate = edge_tts.Communicate(**kwargs)
            buf = bytearray()
            async for chunk_data in communicate.stream():
                if chunk_data.get("type") == "audio":
                    buf.extend(chunk_data["data"])
            if buf:
                return bytes(buf), candidate
            last_exc = RuntimeError(f"Edge-TTS returned no audio for voice '{candidate}'")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            last_exc = exc
        if idx + 1 < len(attempts):
            nxt = attempts[idx + 1]
            print(f"[tts_engine] '{candidate}' ({eff_rate},{eff_pitch}) produced no audio ({last_exc}); retrying '{nxt[0]}' ({nxt[1]},{nxt[2]})")

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Edge-TTS returned no audio for voice '{voice}'")


async def _stream_edge_tts_timed(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
) -> tuple[bytes, List[Dict[str, object]], str, str]:
    """
    Stream timed audio + WordBoundary/SentenceBoundary timestamps from Edge-TTS with
    automatic transparent fallback from '*MultilingualNeural' to base '*Neural'.
    """
    attempts = _voice_attempts(voice, rate, pitch)
    last_exc: Optional[BaseException] = None
    for idx, (candidate, eff_rate, eff_pitch) in enumerate(attempts):
        if idx >= 2 and idx == len(attempts) - 1 and voice.startswith("ru-"):
            await asyncio.sleep(1.5)
        try:
            try:
                communicate = edge_tts.Communicate(
                    text=text,
                    voice=candidate,
                    rate=eff_rate,
                    pitch=eff_pitch,
                    boundary="WordBoundary",
                )
            except TypeError:
                communicate = edge_tts.Communicate(
                    text=text,
                    voice=candidate,
                    rate=eff_rate,
                    pitch=eff_pitch,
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
            if audio_data:
                return bytes(audio_data), timings, boundary_type, candidate
            last_exc = RuntimeError(f"Edge-TTS returned no timed audio for voice '{candidate}'")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            last_exc = exc
        if idx + 1 < len(attempts):
            nxt = attempts[idx + 1]
            print(f"[tts_engine] timed '{candidate}' ({eff_rate},{eff_pitch}) produced no audio ({last_exc}); retrying '{nxt[0]}' ({nxt[1]},{nxt[2]})")

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Edge-TTS returned no timed audio for voice '{voice}'")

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
                gender="Female" if ("Female" in tag or _is_female_voice(sname)) else "Male",
                locale=sname.rsplit("-", 1)[0] if "-" in sname else "en-US",
                language=sname.split("-")[0],
                friendly_name=f"{sname} - {tag}"
            ))
        return fallback

def split_text_into_chunks(text: str, max_chunk_len: int = MAX_CHUNK_CHARS) -> List[str]:
    """Split at whitespace when possible, with a hard provider size limit."""
    from app.text_integrity import split_bounded
    return split_bounded(text.strip(), max_chunk_len) if text and text.strip() else []


def build_studio_audio_filter(
    is_ka: bool = False,
    is_female: bool = False,
    preset: Optional[str] = None,
    leading_pad_ms: int = 25,
    trailing_pad_ms: int = 160,
) -> str:
    """
    Constructs the single-pass FFmpeg broadcast audiobook studio mastering filter graph:
    - Persona-calibrated vocal-tract formant sculpting (when preset has formant != 1.0)
    - Sub-rumble highpass, gender/persona-calibrated warm chest resonance, speech presence/articulation,
      smooth sibilance de-essing, gentle dynamic vocal compression, airy brilliance, peak-safe limiter
    - Leading/trailing dead-air silence trim with clickless 8ms fade-in and 15ms fade-out
    """
    lead_s = max(0.01, leading_pad_ms / 1000.0)
    trail_s = max(0.08, trailing_pad_ms / 1000.0)
    clean_preset = _normalize_preset_key(preset)
    profile = VOICE_TIMBRE_PROFILES.get(clean_preset)

    stages: List[str] = []

    if profile is not None:
        formant = float(profile.get("formant", 1.0))
        if abs(formant - 1.0) >= 0.002:
            scaled_rate = int(round(44100 * formant))
            tempo_comp = round(1.0 / formant, 4)
            stages.append(f"aresample=44100,asetrate={scaled_rate},aresample=44100,atempo={tempo_comp:.4f}")
        stages.append(
            f"highpass=f={profile['highpass']},"
            f"{profile['eq']},"
            f"{profile['compressor']},"
            f"volume={profile['volume_db']},"
            f"{profile['limiter']}"
        )
    elif is_ka:
        # Default Georgian broadcast mastering when no specific preset profile is supplied
        fallback_profile = VOICE_TIMBRE_PROFILES["ka-female" if is_female else "ka-male"]
        stages.append(
            f"highpass=f={fallback_profile['highpass']},"
            f"{fallback_profile['eq']},"
            f"{fallback_profile['compressor']},"
            f"volume={fallback_profile['volume_db']},"
            f"{fallback_profile['limiter']}"
        )
    else:
        # Broadcast audiobook studio mastering for English & all international neural voices:
        # sub-rumble highpass, gender-calibrated warm chest & low-mid body warmth (180-260Hz),
        # speech presence/articulation, dual-band surgical sibilance de-essing (6.2kHz + 6.9-7.4kHz),
        # airy brilliance, gentle broadcast vocal compression, and peak-safe limiter (<= -1.5dBFS).
        chest_freq = 210 if is_female else 150
        chest_gain = "1.4" if is_female else "1.8"
        body_freq = 245 if is_female else 220
        body_gain = "0.7" if is_female else "0.9"
        presence_freq = 2100 if is_female else 1850
        presence_gain = "1.0" if is_female else "1.1"
        deess_hi_freq = 7400 if is_female else 6900
        deess_hi_gain = "-1.9" if is_female else "-1.7"
        stages.append(
            "highpass=f=70,"
            f"equalizer=f={chest_freq}:t=q:w=1.1:g={chest_gain},"
            f"equalizer=f={body_freq}:t=q:w=1.3:g={body_gain},"
            f"equalizer=f={presence_freq}:t=q:w=1.4:g={presence_gain},"
            "equalizer=f=3400:t=q:w=1.5:g=-1.2,"
            "equalizer=f=6200:t=q:w=1.8:g=-1.6,"
            f"equalizer=f={deess_hi_freq}:t=q:w=2.5:g={deess_hi_gain},"
            "highshelf=f=8500:g=1.3,"
            "acompressor=threshold=-21dB:ratio=2.2:attack=7:release=115:makeup=2.4,"
            "volume=1.5dB,"
            "alimiter=limit=0.84:level=false:attack=5:release=55"
        )

    # Silence trim + PTS reset + ultra-clean anti-click micro-fades (12ms head + 18ms smooth tail)
    # Cascaded with 8ms/15ms linear ramps for zero-slope onset/release and seamless sentence stitching.
    stages.append(
        f"silenceremove=start_periods=1:start_duration=0:start_threshold=-46dB:start_silence={lead_s:.3f},"
        "asetpts=PTS-STARTPTS,"
        "afade=t=in:ss=0:d=0.008,"
        "afade=t=in:st=0:d=0.012:curve=qsin,"
        "areverse,"
        f"silenceremove=start_periods=1:start_duration=0:start_threshold=-46dB:start_silence={trail_s:.3f},"
        "asetpts=PTS-STARTPTS,"
        "afade=t=in:ss=0:d=0.015,"
        "afade=t=in:st=0:d=0.018:curve=qsin,"
        "areverse"
    )
    return ",".join(stages)


def _calibrated_trailing_pad_ms(text: str, is_ka: bool = False) -> int:
    """Natural breath-calibrated trailing pad based on terminal punctuation."""
    stripped = (text or "").rstrip(" \"'”’»“)]}")
    if stripped.endswith(("...", "…")):
        return 190 if is_ka else 205
    if stripped.endswith(("?", "!")):
        return 165 if is_ka else 180
    return 145 if is_ka else 160


def trim_speech_silence(
    audio_bytes: bytes,
    leading_pad_ms: int = 25,
    trailing_pad_ms: int = 160,
    is_ka: bool = False,
    is_female: bool = False,
    preset: Optional[str] = None,
) -> bytes:
    """
    Trims excessive leading and trailing dead air silence while applying studio vocal mastering
    (persona vocal-tract formant sculpting, sub-rumble highpass, gender-calibrated warm chest EQ,
    consonant clarity, harshness & sibilance de-esser, gentle vocal compression, peak-safe loudness
    lift, clickless micro fade-in/out, and 44.1 kHz 160 kbps CBR MP3 export for crisp intelligibility
    across all playback speeds 1.0x-2.0x).
    Safely falls back to unmodified bytes if audio is too short or decoding fails.
    """
    if not audio_bytes or len(audio_bytes) < 400:
        return audio_bytes

    af = build_studio_audio_filter(
        is_ka=is_ka,
        is_female=is_female,
        preset=preset,
        leading_pad_ms=leading_pad_ms,
        trailing_pad_ms=trailing_pad_ms,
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
    
    temp_path = output_path.with_name(f".{output_path.stem}.{uuid.uuid4().hex}.tmp.mp3")
    wrote_audio = False

    try:
        with open(temp_path, "wb") as outfile:
            for idx, chunk in enumerate(chunks):
                if progress_callback:
                    prog = round((idx / total_chunks) * 100, 1)
                    progress_callback(prog, f"Synthesizing chunk {idx + 1}/{total_chunks}...")
                
                is_ka = bool(KA_SCRIPT_RE.search(chunk)) or voice.startswith("ka-")
                inferred_lang = "ka" if is_ka else ("en" if voice.lower().startswith("en-") else None)
                spoken_text = prepare_universal_tts_text(chunk, lang=inferred_lang)
                if not spoken_text.strip():
                    continue

                eff_rate = "-5%" if (is_ka and rate == "+0%") else rate
                eff_pitch = "-2Hz" if (is_ka and pitch == "+0Hz") else pitch
                if rate == "+0%" and pitch == "+0Hz":
                    eff_rate, eff_pitch = compute_natural_prosody_adjustments(
                        chunk,
                        base_rate=eff_rate,
                        base_pitch=eff_pitch,
                        voice=voice,
                        is_ka=is_ka,
                    )
                chunk_bytes, _ = await _stream_edge_tts_audio(
                    text=spoken_text,
                    voice=voice,
                    rate=eff_rate,
                    pitch=eff_pitch,
                    volume=volume,
                )
                outfile.write(chunk_bytes)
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
    voice: Optional[str] = None,
    text: Optional[str] = None,
    rate: Optional[str] = None,
    pitch: Optional[str] = None,
    preset: Optional[str] = None,
) -> str:
    """Generate or retrieve a cached, studio-mastered audio preview for a specific voice or preset."""
    clean_preset = _normalize_preset_key(preset)
    effective_voice_arg = voice or (None if clean_preset else DEFAULT_VOICE)
    resolved_voice = resolve_tts_voice(
        preset=clean_preset or None,
        voice=effective_voice_arg,
        text=text or "",
        lang="ka" if clean_preset.startswith("ka-") else None,
    )
    is_ka = (
        resolved_voice.startswith("ka-")
        or clean_preset.startswith("ka-")
        or (text is not None and bool(KA_SCRIPT_RE.search(text)))
    )
    if not text or text in (
        "Welcome to your high quality AI audiobook studio. Reading your favorite books with natural voice.",
        "Welcome to your high quality AI audiobook studio.",
    ):
        if is_ka:
            text = "მოგესალმებით თქვენს მაღალი ხარისხის აუდიოწიგნების სტუდიაში. ჩვენ ვკითხულობთ თქვენს საყვარელ წიგნებს ბუნებრივი და ცოცხალი ხმით."
        else:
            text = "Welcome to your high quality AI audiobook studio. Reading your favorite books with natural voice."

    spoken_text = prepare_universal_tts_text(
        text,
        lang="ka" if is_ka else ("en" if resolved_voice.lower().startswith("en-") else None),
    )

    default_rate, default_pitch = PRESET_DEFAULT_PROSODY.get(
        clean_preset,
        ("-5%", "-2Hz") if is_ka else ("+0%", "+0Hz"),
    )
    if rate is None or (clean_preset in PRESET_DEFAULT_PROSODY and str(rate).strip() in ("", "+0%", "0%")):
        eff_rate = default_rate
    elif is_ka and str(rate).strip() in ("", "+0%", "0%"):
        eff_rate = default_rate
    else:
        eff_rate = format_tts_rate(rate)

    if pitch is None or (clean_preset in PRESET_DEFAULT_PROSODY and str(pitch).strip() in ("", "+0Hz", "0Hz")):
        eff_pitch = default_pitch
    elif is_ka and str(pitch).strip() in ("", "+0Hz", "0Hz"):
        eff_pitch = default_pitch
    else:
        eff_pitch = format_tts_pitch(pitch)

    key = f"v6_r10_{clean_preset or 'default'}_{resolved_voice}_{eff_rate}_{eff_pitch}_{spoken_text}"
    hash_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:14]
    preset_tag = f"_{clean_preset}" if clean_preset else ""
    filename = f"preview_{resolved_voice}{preset_tag}_{hash_key}.mp3"
    filepath = PREVIEW_DIR / filename

    if not filepath.exists():
        raw_bytes, _actual_voice = await _stream_edge_tts_audio(
            text=spoken_text,
            voice=resolved_voice,
            rate=eff_rate,
            pitch=eff_pitch,
        )
        is_female = _is_female_voice(_actual_voice)
        trail_ms = _calibrated_trailing_pad_ms(spoken_text, is_ka=is_ka)
        mastered = await asyncio.to_thread(
            trim_speech_silence,
            raw_bytes,
            25,
            trail_ms,
            is_ka,
            is_female,
            clean_preset or None,
        )
        _atomic_write_bytes(filepath, mastered)
        await asyncio.to_thread(
            _prune_tts_cache_if_needed,
            PREVIEW_DIR,
            _PREVIEW_CACHE_MAX_FILES,
            _PREVIEW_CACHE_MAX_BYTES,
        )

    return f"/api/audio/preview/{filename}"


TTS_CACHE_DIR = AUDIO_DIR / "tts_cache"
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

PRESET_TO_EDGE_VOICE: Dict[str, str] = {
    # 🇬🇪 Georgian Presets (6 Distinct Personas via Prosody + Vocal-Tract Formant Sculpting)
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

    # 🇺🇸 English American & Ultra-Human Multilingual HD Neural Presets
    "en-us-andrew": "en-US-AndrewNeural",
    "en-us-brian": "en-US-BrianMultilingualNeural",
    "en-us-emma": "en-US-EmmaMultilingualNeural",
    "en-us-ava": "en-US-AvaMultilingualNeural",
    "en-us-ava-hd": "en-US-AvaMultilingualNeural",
    "en-au-william": "en-AU-WilliamMultilingualNeural",
    "en-us-storyteller": "en-US-ChristopherNeural",
    "en-us-aria": "en-US-AriaNeural",
    "en-us-male": "en-US-GuyNeural",
    "en-us-female": "en-US-JennyNeural",
    "en-us-eric": "en-US-EricNeural",
    "en-neutral": "en-US-AriaNeural",

    # 🌍 Multilingual HD
    "multi-puck": "en-US-AndrewNeural",
    "multi-fenrir": "en-US-BrianMultilingualNeural",
}

PRESET_DEFAULT_PROSODY: Dict[str, tuple[str, str]] = {
    # 🇬🇪 6 Distinct Georgian Personas
    "ka-male": ("-5%", "-2Hz"),
    "ka-actor": ("+3%", "+3Hz"),
    "ka-classic": ("-10%", "-5Hz"),
    "ka-female": ("-3%", "-1Hz"),
    "ka-soft": ("-9%", "-4Hz"),
    "ka-modern": ("+4%", "+4Hz"),
    "ka-ge-giorgi": ("-5%", "-2Hz"),
    "ka-ge-eka": ("-3%", "-1Hz"),
    # 🇬🇧 English British
    "en-gb-male": ("-3%", "-1Hz"),
    "en-gb-female": ("-2%", "+0Hz"),
    "en-gb-libby": ("-3%", "-1Hz"),
    "en-gb-thomas": ("-3%", "-2Hz"),
    # 🇺🇸/🇦🇺 English HD Multilingual & Classic American
    "en-us-andrew": ("+0%", "+0Hz"),
    "en-us-brian": ("-3%", "-2Hz"),
    "en-us-emma": ("-2%", "+0Hz"),
    "en-us-ava": ("-2%", "+0Hz"),
    "en-us-ava-hd": ("-2%", "+0Hz"),
    "en-au-william": ("-2%", "-1Hz"),
    "en-us-storyteller": ("-4%", "-2Hz"),
    "en-us-aria": ("-2%", "+1Hz"),
    "en-us-male": ("-2%", "+0Hz"),
    "en-us-female": ("-2%", "+0Hz"),
    "en-us-eric": ("-3%", "-3Hz"),
    "en-neutral": ("+0%", "+0Hz"),
    # 🌍 Multilingual HD
    "multi-puck": ("+0%", "+0Hz"),
    "multi-fenrir": ("-3%", "-2Hz"),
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
                if clean_preset in PRESET_TO_EDGE_VOICE and PRESET_TO_EDGE_VOICE[clean_preset].startswith("ka-"):
                    return PRESET_TO_EDGE_VOICE[clean_preset]
                return "ka-GE-GiorgiNeural"
            return clean

    if clean_preset and clean_preset in PRESET_TO_EDGE_VOICE:
        mapped = PRESET_TO_EDGE_VOICE[clean_preset]
        if wants_ka and mapped.lower().startswith("en-"):
            return "ka-GE-GiorgiNeural"
        return mapped

    # Inspect explicit language first; only fall back to majority script when lang is absent/auto
    if lang_code.split("-")[0] == "ru":
        return "ru-RU-SvetlanaNeural"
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

_EN_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
_EN_ORDINALS = {
    1: "First", 2: "Second", 3: "Third", 4: "Fourth", 5: "Fifth",
    6: "Sixth", 7: "Seventh", 8: "Eighth", 9: "Ninth", 10: "Tenth",
    11: "Eleventh", 12: "Twelfth", 13: "Thirteenth", 14: "Fourteenth", 15: "Fifteenth",
    16: "Sixteenth", 17: "Seventeenth", 18: "Eighteenth", 19: "Nineteenth", 20: "Twentieth",
    21: "Twenty-First", 22: "Twenty-Second", 23: "Twenty-Third", 24: "Twenty-Fourth",
    25: "Twenty-Fifth", 26: "Twenty-Sixth", 27: "Twenty-Seventh", 28: "Twenty-Eighth",
    29: "Twenty-Ninth", 30: "Thirtieth",
}
_EN_SCALE_WORDS = {
    "t": "trillion", "tn": "trillion",
    "b": "billion", "bn": "billion",
    "m": "million", "mn": "million",
    "k": "thousand",
}
_EN_CURRENCY_WORDS = {"$": "dollars", "€": "euros", "£": "pounds", "₾": "lari"}
_QUOTED_DIALOGUE_RE = re.compile(
    r'(?:"[^"\n]{2,}"|“[^”\n]{2,}”|„[^“”\n]{2,}[“”]|«[^»\n]{2,}»)'
)


def _parse_roman_numeral(token: str) -> Optional[int]:
    """Parse strict uppercase Roman numerals 1..99 without matching random letters."""
    if not token or not re.fullmatch(r"[IVXLC]+", token):
        return None
    total = 0
    prev = 0
    for ch in reversed(token):
        val = _EN_ROMAN_VALUES.get(ch)
        if val is None:
            return None
        if val < prev:
            total -= val
        else:
            total += val
            prev = val
    if not (1 <= total <= 99):
        return None
    # Verify canonical Roman spelling to avoid corrupting abbreviations like "IIX" or "LC"
    tens = ["", "X", "XX", "XXX", "XL", "L", "LX", "LXX", "LXXX", "XC"][total // 10]
    ones = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"][total % 10]
    return total if (tens + ones) == token else None


def _parse_signed_int(val: str, suffix: str) -> int:
    try:
        return int(str(val or "0").strip().replace(suffix, ""))
    except Exception:
        return 0


def detect_discourse_intent(text: str) -> str:
    """
    Classify raw utterance discourse intent for human audiobook micro-prosody:
    'question' | 'exclamation' | 'reflective' | 'dialogue' | 'neutral'.
    Inspect raw text BEFORE quote stripping so Georgian/English dialogue keeps warmth.
    """
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return "neutral"
    stripped = clean.rstrip(" \"'”’»“)]}")
    if stripped.endswith("?"):
        return "question"
    if stripped.endswith("!"):
        return "exclamation"
    if stripped.endswith(("...", "…")):
        return "reflective"
    if clean.startswith(('"', "“", "„", "«", "—", "–")) or _QUOTED_DIALOGUE_RE.search(clean):
        return "dialogue"
    if len(clean) > 140:
        return "reflective"
    return "neutral"


def compute_natural_prosody_adjustments(
    text: str,
    base_rate: str = "+0%",
    base_pitch: str = "+0Hz",
    voice: Optional[str] = None,
    is_ka: bool = False,
) -> tuple[str, str]:
    """
    Gently vary Edge-TTS speech rate & pitch by discourse intent within safe neural
    envelopes so narration sounds expressive and human without robotic exaggeration.
    Protects `en-US-AndrewNeural` by keeping pitch delta at +0Hz (neutral-prosody safe).
    """
    intent = detect_discourse_intent(text)
    base_r = _parse_signed_int(format_tts_rate(base_rate), "%")
    base_p = _parse_signed_int(format_tts_pitch(base_pitch), "Hz")

    if intent == "dialogue":
        rate_delta = 1 if is_ka else 2
        pitch_delta = 1
    elif intent == "reflective":
        rate_delta = -3
        pitch_delta = -1
    elif intent == "question":
        rate_delta = 0 if is_ka else 1
        pitch_delta = 1 if is_ka else 2
    elif intent == "exclamation":
        rate_delta = 2
        pitch_delta = 1 if is_ka else 2
    else:
        return f"{base_r:+d}%", f"{base_p:+d}Hz"

    # Protect en-US-AndrewNeural (and Andrew* voices) from non-zero pitch shifts
    voice_l = str(voice or "").lower()
    if "andrew" in voice_l:
        pitch_delta = 0

    min_rate, max_rate = min(-25, base_r), max(25, base_r)
    min_pitch, max_pitch = min(-10, base_p), max(10, base_p)
    eff_rate = max(min_rate, min(max_rate, base_r + rate_delta))
    eff_pitch = max(min_pitch, min(max_pitch, base_p + pitch_delta))
    return f"{eff_rate:+d}%", f"{eff_pitch:+d}Hz"


def _normalize_universal_pauses(text: str) -> str:
    """
    Language-agnostic punctuation & clause breathing normalization so Edge-TTS voices
    in any language pause organically on dashes, colons, semicolons, parentheticals & ellipses.
    """
    if not text or not isinstance(text, str):
        return ""
    out = re.sub(r"\[\s*\d+\s*\]", "", text)
    # Soften short parenthetical asides into natural appositive phrasing
    out = re.sub(r"\s*\(([^()]{2,80})\)", r", \1,", out)
    out = re.sub(r"[*_#~|]", "", out)
    out = re.sub(r"…+", "...", out)
    out = re.sub(r"\.{4,}", "...", out)
    out = re.sub(r"\.\.\.(?=\w)", "... ", out)
    # Em-dash / en-dash / double hyphen clause breathing pauses
    out = re.sub(r"\s+[—–]\s+", ", ", out)
    out = re.sub(r"(?<=\w)--+(?=\w)", ", ", out)
    out = re.sub(r"\s+--+\s+", ", ", out)
    out = re.sub(r"(?<=\w)[—–](?=\w)", ", ", out)
    # Clean spacing after colons/semicolons followed by a letter (preserves times like 14:30 & URLs like https://)
    out = re.sub(r"(?<=[^\W_])([:;])(?=[^\W\d_])", r"\1 ", out)
    out = re.sub(r",\.", ".", out)
    out = re.sub(r";\.", ";", out)
    out = re.sub(r",\s*,+", ",", out)
    out = re.sub(r"([.!?])\s*,+", r"\1", out)
    out = re.sub(r",\s*([.!?])", r"\1", out)
    out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out)
    out = re.sub(r"[ \t]+", " ", out).strip()
    return out


def prepare_en_tts_utterance(text: str) -> str:
    """
    Acoustic & linguistic utterance shaping for English Edge-TTS narration:
    - Rescues legacy English OCR scars ("there we're" -> "there were", "we'll-known" -> "well-known",
      "as we'll as" -> "as well as", "I9th" -> "19th", "2oth" -> "20th", "2ist" -> "21st",
      "I96os" -> "1960s", "Iife" -> "life", "H ERMANN" -> "HERMANN").
    - Expands editorial/scientific abbreviations, scaled currencies ($1.5B -> 1.5 billion dollars),
      percentages, temperatures, and Roman numerals after Chapter/Part/King/Queen.
    - Normalizes em-dashes, colons, semicolons, parenthetical asides & ellipses for natural breathing.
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

    # Scaled currencies: "$1.5B" -> "1.5 billion dollars", "€2.4M" -> "2.4 million euros", "£500K" -> "500 thousand pounds"
    def _replace_scaled_currency(m):
        sym, amount, scale = m.group(1), m.group(2), m.group(3).lower()
        return f"{amount} {_EN_SCALE_WORDS[scale]} {_EN_CURRENCY_WORDS[sym]}"

    out = re.sub(
        r"([$€£₾])\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(T|tn|B|bn|M|mn|K)\b",
        _replace_scaled_currency,
        out,
        flags=re.IGNORECASE,
    )
    # Georgian Lari symbol in English prose ("₾50" / "50 ₾" -> "50 lari")
    out = re.sub(r"₾\s*(\d+(?:,\d{3})*(?:\.\d+)?)\b", r"\1 lari", out)
    out = re.sub(r"\b(\d+(?:,\d{3})*(?:\.\d+)?)\s*₾", r"\1 lari", out)

    # Temperatures & percentages
    out = re.sub(r"(-?\d+(?:\.\d+)?)\s*°\s*C\b", r"\1 degrees Celsius", out)
    out = re.sub(r"(-?\d+(?:\.\d+)?)\s*°\s*F\b", r"\1 degrees Fahrenheit", out)
    out = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1 percent", out)

    # Common editorial & academic abbreviations
    out = re.sub(r"\be\.g\.(?:\s*,)?", "for example,", out, flags=re.IGNORECASE)
    out = re.sub(r"\bi\.e\.(?:\s*,)?", "that is,", out, flags=re.IGNORECASE)
    out = re.sub(r"\bvs\.(?!\w)", "versus", out, flags=re.IGNORECASE)
    out = re.sub(r"\bapprox\.\s+", "approximately ", out, flags=re.IGNORECASE)
    out = re.sub(r"\betc\.(?!\w)", "etcetera", out, flags=re.IGNORECASE)
    out = re.sub(r"\bFig\.\s*(\d+)", r"Figure \1", out)
    out = re.sub(r"\bCh\.\s*(\d+|[IVXLC]+)\b", r"Chapter \1", out)
    out = re.sub(r"\bVol\.\s*(\d+|[IVXLC]+)\b", r"Volume \1", out)
    out = re.sub(r"\bNo\.\s*(\d+)\b", r"Number \1", out)
    out = re.sub(r"\bpp\.\s*(\d+)\s*[-–—]\s*(\d+)", r"pages \1 to \2", out)
    out = re.sub(r"\bpp\.\s*(\d+)", r"pages \1", out)
    out = re.sub(r"\bp\.\s*(\d+)", r"page \1", out)

    # Roman numerals in headings: "Chapter IV" -> "Chapter 4", "Part III" -> "Part 3"
    def _replace_en_heading_roman(m):
        label, rom = m.group(1), m.group(2)
        val = _parse_roman_numeral(rom)
        return f"{label} {val}" if val is not None else m.group(0)

    out = re.sub(
        r"\b(Chapter|Part|Book|Volume|Act|Scene|Section)\s+([IVXLC]+)\b",
        _replace_en_heading_roman,
        out,
    )

    # Roman numerals after royal/papal titles: "King Henry VIII" -> "King Henry the Eighth",
    # "Queen Elizabeth II" -> "Queen Elizabeth the Second", "King IV" -> "King the Fourth"
    def _replace_en_monarch_roman(m):
        title, name, rom = m.group(1), m.group(2), m.group(3)
        if not name and rom == "I":
            return m.group(0)
        val = _parse_roman_numeral(rom)
        if val is None or val not in _EN_ORDINALS:
            return m.group(0)
        ordinal = _EN_ORDINALS[val]
        return f"{title} {name} the {ordinal}" if name else f"{title} the {ordinal}"

    out = re.sub(
        r"\b(King|Queen|Emperor|Empress|Pope|Tsar|Czar|Prince|Duke)\s+(?:([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+)?([IVX]+)\b",
        _replace_en_monarch_roman,
        out,
    )

    return _normalize_universal_pauses(out)


def prepare_universal_tts_text(text: str, lang: Optional[str] = None) -> str:
    """
    Unified linguistic & breathing preprocessor for Georgian, English, and all
    international Edge-TTS languages.
    """
    if not text or not isinstance(text, str):
        return ""
    lang_code = str(lang or "").strip().lower()
    if lang_code.startswith("ka") or (not lang_code and _text_is_majority_georgian(text)):
        return prepare_ka_tts_utterance(verbalize_georgian_for_tts(text))
    if not lang_code or lang_code.startswith("en"):
        return prepare_en_tts_utterance(text)
    return _normalize_universal_pauses(text)


def _speech_cache_path(clean_preset, chosen_voice, rate_str, pitch_str, spoken_text) -> Path:
    key = f"v6_r10_{clean_preset or 'default'}_{chosen_voice}_{rate_str}_{pitch_str}_{spoken_text.strip()}"
    hash_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return TTS_CACHE_DIR / f"{hash_key}.mp3"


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
    if rate is None and pitch is None:
        rate_str, pitch_str = compute_natural_prosody_adjustments(
            text,
            base_rate=rate_str,
            base_pitch=pitch_str,
            voice=chosen_voice,
            is_ka=is_ka,
        )

    eff_lang = "ka" if is_ka else (lang_code or ("en" if chosen_voice.lower().startswith("en-") else ""))
    spoken_text = prepare_universal_tts_text(text, lang=eff_lang)

    # Compute cache key (v6_r10 includes expressive discourse prosody + surgical de-ess & anti-click studio mastering)
    cache_path = _speech_cache_path(clean_preset, chosen_voice, rate_str, pitch_str, spoken_text)
    hash_key = cache_path.stem

    if cache_path.exists():
        try:
            st = cache_path.stat()
            if st.st_size > 0:
                if time.time() - st.st_mtime > 60.0:
                    os.utime(cache_path, None)
                return cache_path.read_bytes()
        except OSError:
            pass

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
        raw_bytes, _actual_voice = await _stream_edge_tts_audio(
            text=spoken_text,
            voice=chosen_voice,
            rate=rate_str,
            pitch=pitch_str,
        )
        is_female = _is_female_voice(_actual_voice)
        trail_ms = _calibrated_trailing_pad_ms(spoken_text, is_ka=is_ka)
        audio_bytes = await asyncio.to_thread(
            trim_speech_silence,
            raw_bytes,
            25,
            trail_ms,
            is_ka,
            is_female,
            clean_preset or None,
        )
        try:
            if _actual_voice == chosen_voice:
                await asyncio.to_thread(_atomic_write_bytes, cache_path, audio_bytes)
                _TTS_CACHE_WRITES += 1
                if _TTS_CACHE_WRITES % 50 == 1:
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
    eff_lang = "ka" if is_ka else (lang_code or ("en" if chosen_voice.lower().startswith("en-") else ""))
    spoken_text = prepare_universal_tts_text(text, lang=eff_lang)

    try:
        raw_bytes, timings, boundary_type, actual_voice = await _stream_edge_tts_timed(
            text=spoken_text,
            voice=chosen_voice,
            rate=rate_str,
            pitch=pitch_str,
        )
    except Exception:
        # The provider can lose timing service after ordinary playback succeeds.
        # Only use the same text, voice and prosody. Never invent word offsets.
        cached = _speech_cache_path(clean_preset, chosen_voice, rate_str, pitch_str, spoken_text)
        try:
            raw_bytes = await asyncio.to_thread(cached.read_bytes)
        except OSError:
            raw_bytes = b""
        if not raw_bytes:
            raise
        timings, boundary_type, actual_voice = [], "none", chosen_voice

    # Keep raw Edge-TTS stream untouched so word timestamps stay 100% aligned to playback time
    return {
        "audio_base64": base64.b64encode(raw_bytes).decode("ascii"),
        "mime_type": "audio/mpeg",
        "voice": actual_voice,
        "preset": clean_preset or None,
        "rate": rate_str,
        "pitch": pitch_str,
        "boundary_type": boundary_type,
        "timings": timings,
    }


