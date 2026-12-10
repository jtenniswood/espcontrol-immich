import json
from io import BytesIO

import pytest
from PIL import Image
import os
from pathlib import Path

from immich_frames.app import FrameApp
from immich_frames.models import FrameConfig, Photo, Slide


async def test_cached_slide_is_restored(tmp_path: Path) -> None:
    app = FrameApp(
        {"immich_url": "http://immich.test", "immich_api_key": "secret"}, tmp_path
    )
    frame = FrameConfig("frame", "Living room")
    output = BytesIO()
    Image.new("RGB", (1280, 800)).save(output, "JPEG")
    slide = Slide(
        "frame",
        4,
        (Photo("asset", 100, 100, None, None, "photo.jpg"),),
        output.getvalue(),
        "single",
    )
    (app.cache_dir / "frame.jpg").write_bytes(slide.jpeg)
    (app.cache_dir / "frame.json").write_text(json.dumps(slide.state()))
    await app._session_for(frame).restore()
    assert "frame" not in app.slides  # Legacy records cannot prove source/account.


def test_cache_limit_evicts_old_files(tmp_path: Path) -> None:
    app = FrameApp(
        {
            "immich_url": "http://immich.test",
            "immich_api_key": "secret",
            "cache_limit_mb": 16,
        },
        tmp_path,
    )
    app.cache_limit_bytes = 8
    old = app.cache_dir / "old.jpg"
    new = app.cache_dir / "new.jpg"
    old.write_bytes(b"old-data")
    new.write_bytes(b"new-data")
    os.utime(old, (1, 1))
    size = app.enforce_cache_limit()
    assert size <= 8
    assert not old.exists()


@pytest.mark.parametrize("size", [(1920, 1080), (800, 1280), (1600, 1000)])
async def test_old_cache_dimensions_are_rejected(tmp_path, size):
    app = FrameApp({}, tmp_path)
    frame = FrameConfig("frame", "Living room")
    Image.new("RGB", size).save(app.cache_dir / "frame.jpg", "JPEG")
    (app.cache_dir / "frame.json").write_text("{}")
    await app._session_for(frame).restore()
    assert "frame" not in app.slides


def test_cache_eviction_leaves_inflight_atomic_write_alone(tmp_path):
    app = FrameApp({}, tmp_path)
    app.cache_limit_bytes = 1
    temporary = app.cache_dir / ".frame.json.inflight"
    temporary.write_bytes(b"pending")
    app.enforce_cache_limit()
    assert temporary.read_bytes() == b"pending"


def test_temporary_writes_do_not_evict_a_completed_slide(tmp_path):
    app = FrameApp({}, tmp_path)
    app.cache_limit_bytes = 5
    saved = app.cache_dir / "saved.json"
    saved.write_bytes(b"12345")
    (app.cache_dir / ".saving").write_bytes(b"temporary")
    assert app.enforce_cache_limit() == 5
    assert saved.exists()


def test_imported_frame_cache_names_are_local_and_distinct(tmp_path):
    app = FrameApp({}, tmp_path)
    ids = ["hall", "hall/main", ".private", "~reserved", "long" * 80]
    paths = [app._store(FrameConfig(key, "Hall")).path for key in ids]
    assert paths[0].name == "hall.json"
    assert all(p.parent == app.cache_dir and not p.name.startswith(".") for p in paths)
    assert len(set(paths)) == len(ids)
