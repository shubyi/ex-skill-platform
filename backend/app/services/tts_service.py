"""TTS orchestration: pick the configured tts provider and synthesize.

For voice cloning we attach the character's reference audio (base64) under
the request `extra` payload so MiMo's voice-clone model can use it. If the
provider's API rejects that field, we fall back to the preset voice.

Outputs are cached on disk as
    {chat_upload_dir}/tts/{message_id}.{format}
so repeated playback (or refresh) doesn't burn TTS budget.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from pathlib import Path
from typing import Optional

from app.core.config import get_settings
from app.services.llm_providers import get_registry
from app.services.runtime_settings import effective_settings


logger = logging.getLogger(__name__)


def cached_tts_path(message_id: str, fmt: str = "mp3") -> Path:
    settings = get_settings()
    folder = Path(settings.chat_upload_dir) / "tts"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{message_id}.{fmt}"


async def synthesize_for_message(
    db,
    *,
    message_id: str,
    text: str,
    voice_ref_path: Optional[str],
    voice_ref_meta: Optional[dict],
    response_format: str = "mp3",
) -> tuple[Path, str]:
    """Synthesize and cache TTS output. Returns (file_path, mime)."""
    cached = cached_tts_path(message_id, response_format)
    mime = f"audio/{response_format if response_format != 'mp3' else 'mpeg'}"
    if cached.is_file() and cached.stat().st_size > 0:
        return cached, mime

    settings = await effective_settings(db)
    provider_name = settings.tts_provider or "mimo"
    model = settings.tts_model or "mimo-v2.5-tts-voiceclone"
    voice = settings.mimo_tts_default_voice or "default"

    provider = get_registry().get(provider_name)
    if provider is None or not provider.configured:
        raise RuntimeError(f"TTS provider {provider_name} not configured (check API key)")
    if not provider.supports("tts"):
        raise RuntimeError(f"provider {provider_name} does not advertise tts capability")

    # MiMo 's voice-clone model expects the raw audio sample (mp3 or wav)
    # base64-encoded directly in audio.voice. For the preset model we send a
    # voice id (e.g. mimo_default / 冰糖 / 茉莉).
    reference_b64: str | None = None
    if voice_ref_path:
        ref = Path(voice_ref_path)
        if ref.is_file():
            try:
                # Voice-clone only accepts mp3/wav. If user uploaded another
                # format we still try; provider may reject and we fall back.
                ref_bytes = ref.read_bytes()
                reference_b64 = base64.b64encode(ref_bytes).decode("ascii")
            except OSError:
                pass

    is_clone_model = "voiceclone" in model
    try:
        audio_bytes = await provider.tts(
            text=text,
            model=model,
            voice=voice,
            response_format=response_format,
            reference_audio_b64=reference_b64 if is_clone_model else None,
        )
    except Exception as exc:
        # Voice clone failed (possibly bad ref / unsupported format). Fall back
        # to the preset TTS model with default voice so the user still hears
        # something.
        if is_clone_model:
            logger.warning("voice-clone TTS failed (%s); falling back to mimo-v2.5-tts/default", exc)
            audio_bytes = await provider.tts(
                text=text,
                model="mimo-v2.5-tts",
                voice="mimo_default",
                response_format=response_format,
            )
        else:
            raise

    cached.write_bytes(audio_bytes)
    return cached, mime
