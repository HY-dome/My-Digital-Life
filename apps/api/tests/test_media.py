import asyncio
from datetime import datetime, timezone
from io import BytesIO

import pytest
from PIL import Image

from app.ai.media import (
    MAX_MEDIA_BYTES,
    MediaValidationError,
    consume_temporary_media,
    discard_temporary_media,
    read_validated_image,
    store_temporary_media,
)


class FakeUpload:
    def __init__(self, content: bytes):
        self.content = BytesIO(content)
        self.closed = False

    async def read(self, size: int) -> bytes:
        return self.content.read(size)

    async def close(self) -> None:
        self.closed = True


def make_image(image_format: str = "PNG") -> bytes:
    output = BytesIO()
    Image.new("RGB", (8, 8), (20, 40, 60)).save(output, format=image_format)
    return output.getvalue()


def test_image_intake_detects_real_mime_and_closes_upload():
    upload = FakeUpload(make_image("JPEG"))
    content, mime = asyncio.run(read_validated_image(upload))
    assert content.startswith(b"\xff\xd8")
    assert mime == "image/jpeg"
    assert upload.closed


def test_image_intake_rejects_spoofed_and_empty_uploads():
    with pytest.raises(MediaValidationError):
        asyncio.run(read_validated_image(FakeUpload(b"not an image")))
    with pytest.raises(MediaValidationError):
        asyncio.run(read_validated_image(FakeUpload(b"")))


def test_image_intake_enforces_streaming_size_limit_and_closes_upload():
    upload = FakeUpload(b"x" * (MAX_MEDIA_BYTES + 1))
    with pytest.raises(MediaValidationError):
        asyncio.run(read_validated_image(upload))
    assert upload.closed


def test_temporary_media_is_owner_scoped_and_one_shot():
    item = store_temporary_media(
        entity_id="life-owner-a",
        content=make_image(),
        mime_type="image/png",
        source="camera-front",
        captured_at=datetime.now(timezone.utc),
    )
    assert consume_temporary_media(
        entity_id="life-owner-b", media_ref=item.media_ref
    ) is None
    recovered = consume_temporary_media(
        entity_id="life-owner-a", media_ref=item.media_ref
    )
    assert recovered is not None
    assert recovered.content == item.content
    assert consume_temporary_media(
        entity_id="life-owner-a", media_ref=item.media_ref
    ) is None


def test_temporary_media_rejects_naive_timestamps_and_unknown_mime():
    with pytest.raises(MediaValidationError):
        store_temporary_media(
            entity_id="life-owner",
            content=b"image",
            mime_type="image/png",
            source="camera",
            captured_at=datetime(2026, 12, 26),
        )
    with pytest.raises(MediaValidationError):
        store_temporary_media(
            entity_id="life-owner",
            content=b"image",
            mime_type="application/octet-stream",
            source="camera",
            captured_at=datetime.now(timezone.utc),
        )



def test_temporary_media_can_be_revoked_by_owner_only():
    item = store_temporary_media(
        entity_id="life-revoke-owner",
        content=make_image(),
        mime_type="image/png",
        source="camera-front",
        captured_at=datetime.now(timezone.utc),
    )
    assert not discard_temporary_media(
        entity_id="another-life", media_ref=item.media_ref
    )
    assert discard_temporary_media(
        entity_id="life-revoke-owner", media_ref=item.media_ref
    )
    assert consume_temporary_media(
        entity_id="life-revoke-owner", media_ref=item.media_ref
    ) is None


def test_image_intake_rejects_tiff_before_pixel_decode():
    output = BytesIO()
    Image.new("I", (1, 1), -2147483648).save(output, format="TIFF")
    upload = FakeUpload(output.getvalue())

    with pytest.raises(MediaValidationError, match="Only JPEG, PNG, and WebP"):
        asyncio.run(read_validated_image(upload))

    assert upload.closed
