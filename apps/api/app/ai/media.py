"""Bounded, short-lived media intake for explicit digital-human perception consent.

Media bytes stay in process memory only, are never written to database or long-term
memory, and expire automatically. This store is intentionally process-local; deploy
with a single API worker until a shared ephemeral store is configured.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from io import BytesIO
from threading import RLock
from time import monotonic
from uuid import uuid4
import wave

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

MAX_MEDIA_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_AUDIO_DURATION_SECONDS = 10
AUDIO_SAMPLE_RATE = 16_000
MEDIA_TTL_SECONDS = 60
MAX_ACTIVE_MEDIA_PER_LIFE = 8
_ALLOWED_FORMATS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


@dataclass(frozen=True)
class TemporaryMedia:
    media_ref: str
    entity_id: str
    content: bytes
    mime_type: str
    size_bytes: int
    source: str
    captured_at: datetime
    expires_at: datetime


_lock = RLock()
_items: dict[str, tuple[TemporaryMedia, float]] = {}


class MediaValidationError(ValueError):
    """Safe media intake validation failure."""


def _purge_expired(now: float) -> None:
    for key, (_, expires) in list(_items.items()):
        if expires <= now:
            _items.pop(key, None)


async def read_validated_image(upload: UploadFile) -> tuple[bytes, str]:
    """Read at most 8 MiB, then decode/verify actual image bytes with Pillow."""
    data = bytearray()
    try:
        while True:
            chunk = await upload.read(64 * 1024)
            if not chunk:
                break
            if len(data) + len(chunk) > MAX_MEDIA_BYTES:
                raise MediaValidationError("Image exceeds the 8 MiB upload limit")
            data.extend(chunk)
    finally:
        await upload.close()

    if not data:
        raise MediaValidationError("Image upload is empty")

    try:
        with Image.open(BytesIO(data)) as image:
            image_format = image.format
            width, height = image.size
            if image_format not in _ALLOWED_FORMATS:
                raise MediaValidationError("Only JPEG, PNG, and WebP images are accepted")
            if width < 1 or height < 1 or width * height > MAX_IMAGE_PIXELS:
                raise MediaValidationError("Image dimensions exceed the safety limit")
            image.verify()
        # Verify full decoding, not just the header.
        with Image.open(BytesIO(data)) as image:
            image.load()
    except MediaValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise MediaValidationError("Uploaded file is not a valid supported image") from exc

    return bytes(data), _ALLOWED_FORMATS[image_format]


async def read_validated_audio(upload: UploadFile) -> tuple[bytes, str]:
    """Accept only fully decodable mono 16 kHz signed 16-bit PCM WAV up to 10 seconds."""
    data = bytearray()
    try:
        while True:
            chunk = await upload.read(64 * 1024)
            if not chunk:
                break
            if len(data) + len(chunk) > MAX_MEDIA_BYTES:
                raise MediaValidationError("Audio exceeds the 8 MiB upload limit")
            data.extend(chunk)
    finally:
        await upload.close()

    if not data:
        raise MediaValidationError("Audio upload is empty")
    try:
        with wave.open(BytesIO(data), "rb") as audio:
            if audio.getcomptype() != "NONE":
                raise MediaValidationError("Only uncompressed PCM WAV audio is accepted")
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2 or audio.getframerate() != AUDIO_SAMPLE_RATE:
                raise MediaValidationError("Audio must be mono, 16 kHz, 16-bit PCM WAV")
            frame_count = audio.getnframes()
            if frame_count < 1 or frame_count > AUDIO_SAMPLE_RATE * MAX_AUDIO_DURATION_SECONDS:
                raise MediaValidationError("Audio duration must be between 0 and 10 seconds")
            decoded = audio.readframes(frame_count)
            if len(decoded) != frame_count * 2:
                raise MediaValidationError("Audio frame data is truncated or invalid")
            if audio.readframes(1):
                raise MediaValidationError("Audio contains unexpected trailing frames")
    except MediaValidationError:
        raise
    except (wave.Error, EOFError, OSError, ValueError) as exc:
        raise MediaValidationError("Uploaded file is not a valid PCM WAV audio file") from exc
    return bytes(data), "audio/wav"


def validated_audio_duration_ms(content: bytes) -> int:
    with wave.open(BytesIO(content), "rb") as audio:
        return round(audio.getnframes() * 1000 / audio.getframerate())


def store_temporary_media(
    *,
    entity_id: str,
    content: bytes,
    mime_type: str,
    source: str,
    captured_at: datetime,
) -> TemporaryMedia:
    if not content or len(content) > MAX_MEDIA_BYTES:
        raise MediaValidationError("Media size is outside the accepted range")
    if mime_type not in {*_ALLOWED_FORMATS.values(), "audio/wav"}:
        raise MediaValidationError("Unsupported media type")
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        raise MediaValidationError("Capture timestamp must include a timezone")

    now = monotonic()
    with _lock:
        _purge_expired(now)
        active = [item for item, _ in _items.values() if item.entity_id == entity_id]
        if len(active) >= MAX_ACTIVE_MEDIA_PER_LIFE:
            raise MediaValidationError("Too many temporary media assets; wait for expiry")
        media_ref = f"media:{uuid4().hex}"
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=MEDIA_TTL_SECONDS)
        item = TemporaryMedia(
            media_ref=media_ref,
            entity_id=entity_id,
            content=content,
            mime_type=mime_type,
            size_bytes=len(content),
            source=source,
            captured_at=captured_at,
            expires_at=expires_at,
        )
        _items[media_ref] = (item, now + MEDIA_TTL_SECONDS)
        return item


def consume_temporary_media(*, entity_id: str, media_ref: str) -> TemporaryMedia | None:
    """One-shot retrieval; wrong-owner requests do not consume another owner's asset."""
    now = monotonic()
    with _lock:
        _purge_expired(now)
        entry = _items.get(media_ref)
        if entry is None or entry[0].entity_id != entity_id:
            return None
        _items.pop(media_ref, None)
        return entry[0]



def discard_temporary_media(*, entity_id: str, media_ref: str) -> bool:
    """Delete one unconsumed temporary asset for its owning life entity."""
    with _lock:
        entry = _items.get(media_ref)
        if entry is None or entry[0].entity_id != entity_id:
            return False
        _items.pop(media_ref, None)
        return True
