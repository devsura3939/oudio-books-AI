"""One bounded segment per request. Storage, resumption and assembly live on the device."""
import asyncio
import subprocess

from fastapi import HTTPException, Response
from pydantic import BaseModel, Field

from . import tts_engine

INTERNATIONAL = {
    "ru": "ru-RU-SvetlanaNeural", "fr": "fr-FR-HenriNeural", "es": "es-ES-AlvaroNeural",
    "de": "de-DE-ConradNeural", "it": "it-IT-DiegoNeural", "uk": "uk-UA-OstapNeural",
    "tr": "tr-TR-AhmetNeural", "pt": "pt-BR-AntonioNeural", "pl": "pl-PL-MarekNeural",
    "zh": "zh-CN-YunxiNeural", "ja": "ja-JP-KeitaNeural", "ar": "ar-SA-HamedNeural",
}
_slots = asyncio.Semaphore(2)


class Segment(BaseModel):
    owner: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=1800)
    lang: str = Field(pattern=r"^[a-z]{2}$")
    preset: str = Field(max_length=64)


def normalize_mp3(audio: bytes) -> bytes:
    # Constant frames, no per-segment ID3 or seek table. Joined parts remain seekable.
    result = subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-f", "mp3", "-i", "pipe:0",
        "-map_metadata", "-1", "-ac", "1", "-ar", "24000", "-c:a", "libmp3lame",
        "-b:a", "64k", "-reservoir", "0", "-write_xing", "0", "-id3v2_version", "0",
        "-f", "mp3", "pipe:1",
    ], input=audio, capture_output=True, timeout=30, check=True)
    data = result.stdout
    if len(data) < 384 or len(data) % 192 or data[0] != 255:
        raise ValueError("Invalid MPEG-2 frames")
    return data


def resolve_voice(lang, preset):
    voice = tts_engine.PRESET_TO_EDGE_VOICE.get(preset) if lang in ("en", "ka") else INTERNATIONAL.get(lang)
    if not voice or not voice.startswith(lang + "-"):
        raise HTTPException(422, "Check the selected language, voice and chapter text.")
    return voice


async def render(raw: bytes, uid: str) -> Response:
    try:
        part = Segment.model_validate_json(raw)
    except ValueError as exc:
        raise HTTPException(422, "Invalid audio segment.") from exc
    if uid != part.owner:
        raise HTTPException(403, "The active account changed.")
    if not part.text.strip():
        raise HTTPException(422, "Missing chapter text.")
    voice = resolve_voice(part.lang, part.preset)
    if _slots.locked():
        raise HTTPException(429, "Two downloads are already running. Retry shortly.")
    try:
        async with _slots:
            audio = await asyncio.wait_for(tts_engine.synthesize_single_speech(
                text=part.text, voice=voice, lang=part.lang,
                preset=part.preset if part.lang in ("en", "ka") else None,
            ), timeout=70)
            data = await asyncio.to_thread(normalize_mp3, audio)
    except FileNotFoundError as exc:
        raise HTTPException(503, "Audio encoder unavailable on the server.") from exc
    except (subprocess.SubprocessError, ValueError) as exc:
        raise HTTPException(502, "Audio encoding failed. Retry this segment.") from exc
    except Exception as exc:
        raise HTTPException(503, "Narrator unavailable. Retry the download shortly.") from exc
    return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "private, no-store"})
