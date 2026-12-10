"""Prove the optional adapter delivers a versioned image through its HTTP API."""

import asyncio
from io import BytesIO
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from custom_components.immich_frames.core.client import ImmichApi
from immich_frames.app import FrameApp
from immich_frames.models import FrameConfig, Photo


async def test_http_image_matches_state_and_source_edits_reject_old_images(tmp_path):
    raw = BytesIO()
    Image.new("RGB", (100, 200), "blue").save(raw, "JPEG")
    app = FrameApp({}, tmp_path)
    app.storage.save_connection("default", "Home", "http://immich.test", "secret")
    upstream = ImmichApi("http://immich.test", "secret")
    upstream.search = AsyncMock(
        return_value=[
            Photo.from_api(
                {
                    "id": key,
                    "width": 100,
                    "height": 200,
                    "localDateTime": "2026-09-22T12:00:00Z",
                }
            ).record()
            for key in ("a", "b")
        ]
    )
    upstream.thumbnail = AsyncMock(return_value=raw.getvalue())
    app.clients["default"] = upstream
    frame = FrameConfig("hall", "Hall", mode="pairs")
    app.storage.save_frame(frame)
    async with TestClient(TestServer(app.application())) as client:
        for _ in range(200):
            response = await client.get("/api/frames/hall/state")
            if response.status == 200:
                break
            await asyncio.sleep(0.01)
        assert response.status == 200
        state = await response.json()
        overview = await (await client.get("/api/frames?view=dashboard")).json()
        assert overview == [
            {
                "frame_id": "hall",
                "name": "Hall",
                "preview": {
                    "image_url": state["image_url"],
                    "created_at": state["created_at"],
                    "paused": False,
                    "using_cache": False,
                    "taken_at": state["primary"]["taken_at"],
                    "people": state["primary"]["people"],
                },
            }
        ]
        assert "preview" not in (await (await client.get("/api/frames")).json())[0]
        assert state["asset_ids"] == ["a", "b"]
        response = await client.get("/" + state["image_url"])
        assert response.status == 200
        assert await response.read() == app.sessions["hall"].current.image
        assert "secret" not in str(state)
        response = await client.post("/api/frames/hall/commands/pause")
        assert (await response.json())["paused"]
        cache_file = app._store(frame).path
        app.cache_limit_bytes = 1
        response = await client.post("/api/frames/hall/refresh")
        assert response.status == 200 and cache_file.exists()
        response = await client.post("/api/frames/hall/commands/next")
        assert not (await response.json())["paused"]
        assert not cache_file.exists()
        response = await client.put("/api/frames/hall", json={"screen_shape": "square"})
        assert response.status == 200
        response = await client.get("/" + state["image_url"])
        assert response.status == 409
        response = await client.delete("/api/frames/hall")
        assert response.status == 204
        assert (await client.get("/api/frames/hall/image")).status == 404


async def test_replacing_connection_checks_version_once_and_immediately_refreshes(
    tmp_path, monkeypatch
):
    raw = BytesIO()
    Image.new("RGB", (100, 200), "blue").save(raw, "JPEG")
    versions = []

    async def request(api, method, path, **kwargs):
        if path == "/api/server/version":
            versions.append(api.api_key)
            return {"major": 3, "minor": 2, "patch": 0}
        if path == "/api/search/metadata":
            return {
                "assets": {"items": [{"id": api.api_key, "width": 100, "height": 200}]}
            }
        return raw.getvalue()

    monkeypatch.setattr(ImmichApi, "_request", request)
    app = FrameApp(
        {"immich_url": "http://immich.test", "immich_api_key": "first"}, tmp_path
    )
    app.storage.save_frame(FrameConfig("hall", "Hall"))
    async with TestClient(TestServer(app.application())) as client:

        async def wait_for_photo(expected):
            async with asyncio.timeout(3):
                while True:
                    current = app.sessions["hall"].current
                    if current and current.primary["id"] == expected:
                        return
                    await asyncio.sleep(0.01)

        await wait_for_photo("first")
        response = await client.post(
            "/api/connections",
            json={
                "id": "default",
                "name": "Replacement",
                "url": "http://immich.test",
                "api_key": "second",
            },
        )
        assert response.status == 201
        assert (await response.json())["version"] == "3.2.0"
        assert versions == ["second"]
        await wait_for_photo("second")
