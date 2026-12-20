"""Check host-wide memory limits and exact rendering of detailed photos."""

import asyncio
from io import BytesIO
from random import Random
from threading import Event
from weakref import ref

import pytest
from PIL import Image, ImageOps

from custom_components.immich_frames.core.client import ImmichApi, PhotoLimits
from custom_components.immich_frames.core.rendering import (
    background_colour,
    render_tile,
)
from immich_frames.app import FrameApp


@pytest.mark.parametrize("mode, format", [("RGB", "JPEG"), ("RGBA", "PNG")])
@pytest.mark.parametrize("orientation", range(1, 9))
@pytest.mark.parametrize("fit", ["crop", "show_full"])
def test_pixels_match_full_rgb_transform(mode, format, orientation, fit):
    # Fine colour variation, non-integral scale and odd dimensions exercise
    # Lanczos rounding, mirrored EXIF transforms and the padding sample grid.
    source = Image.frombytes(
        mode, (371, 283), Random(42).randbytes(371 * 283 * len(mode))
    )
    exif = Image.Exif()
    exif[274] = orientation
    raw = BytesIO()
    source.save(raw, format, exif=exif)
    size = (103, 78)
    with Image.open(BytesIO(raw.getvalue())) as original:
        upright = ImageOps.exif_transpose(original).convert("RGB")
    if fit == "crop":
        expected = ImageOps.fit(upright, size, Image.Resampling.LANCZOS)
    else:
        fitted = ImageOps.contain(upright, size, Image.Resampling.LANCZOS)
        expected = Image.new("RGB", size, background_colour(upright))
        expected.paste(
            fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2)
        )
    result = render_tile(raw.getvalue(), size, fit)
    assert result.size == size
    assert result.tobytes() == expected.tobytes()


async def test_connections_share_two_download_slots_through_decode(
    tmp_path, monkeypatch
):
    app = FrameApp({}, tmp_path)
    for key in ("left", "right"):
        app.storage.save_connection(key, key, "http://test", key)
    left, right = (app._client_for(key) for key in ("left", "right"))
    downloads = []
    first_started = asyncio.Event()
    release = Event()
    loop = asyncio.get_running_loop()

    async def download(self, asset_id, size):
        downloads.append(asset_id)
        return asset_id.encode()

    def prepare(data):
        loop.call_soon_threadsafe(first_started.set)
        assert release.wait(timeout=5)
        return data

    monkeypatch.setattr(ImmichApi, "thumbnail", download)
    tasks = [
        asyncio.create_task(client.photo_image(str(i), prepare=prepare))
        for i, client in enumerate((left, left, right, right))
    ]
    try:
        await asyncio.wait_for(first_started.wait(), timeout=3)
        assert downloads == ["0", "1"]
    finally:
        release.set()
        results = await asyncio.gather(*tasks)
        await app.shutdown(None)
        app.storage.db.close()
    assert results == [b"0", b"1", b"2", b"3"]


async def test_cancelled_decode_keeps_slot_until_worker_finishes():
    limits = PhotoLimits()
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = Event()

    def blocking_decode(data):
        loop.call_soon_threadsafe(started.set)
        assert release.wait(timeout=5)
        raise OSError("corrupt image")

    task = asyncio.create_task(limits.process(blocking_decode, b"first"))
    try:
        await asyncio.wait_for(started.wait(), timeout=3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert limits._decoder.locked()
    finally:
        release.set()
    assert await asyncio.wait_for(limits.process(len, b"second"), timeout=3) == 6


async def test_preview_fallback_releases_failed_decode_payload(monkeypatch):
    class Payload(bytearray):
        pass

    api = ImmichApi("http://test", "test")
    original = None

    async def download(asset_id, size="preview"):
        nonlocal original
        if size == "fullsize":
            data = Payload(b"damaged")
            original = ref(data)
            return data
        return b"preview"

    def decode(data):
        if data == b"damaged":
            raise OSError("invalid JPEG")
        return data

    monkeypatch.setattr(api, "thumbnail", download)
    assert await api.photo_image("1", prepare=decode) == b"preview"
    # The failed worker must not hold the payload until a cyclic GC pass.
    assert original() is None
