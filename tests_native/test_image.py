"""Keep the entity-row thumbnail in sync with the full frame image."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import patch
from urllib.parse import quote

import pytest
from PIL import Image
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed_exact,
)

from custom_components.immich_frames.api import FrameSnapshot
from custom_components.immich_frames.const import ATTR_ESPCONTROL_SLIDESHOW_TIMING, DOMAIN


@pytest.mark.usefixtures("enable_custom_integrations")
@pytest.mark.parametrize("action", ["automatic", "next"])
async def test_thumbnail_follows_frame_and_previous(hass, hass_client_no_auth, asset, action):
    """A new frame changes the public thumbnail URL and serves matching bytes."""
    snapshots = []
    created_at = datetime(2026, 9, 18, 12, 0, 0, 100000, tzinfo=timezone.utc)
    for index, colour in enumerate(("red", "blue")):
        output = BytesIO()
        Image.new("RGB", (1280, 800), colour).save(output, "JPEG")
        photos = (asset, {**asset, "id": "portrait-b"}) if index == 0 else (
            {**asset, "id": "photo with /?#"},
        )
        snapshots.append(FrameSnapshot(
            output.getvalue(), index + 1, photos, "pair" if index == 0 else "single",
            created_at + timedelta(microseconds=index), 1,
        ))

    entry = MockConfigEntry(domain=DOMAIN, title="Frame", data={
        "url": "http://immich.test/library/", "api_key": "test-key",
    })
    entry.add_to_hass(hass)
    with patch("custom_components.immich_frames.api.ImmichApi.snapshot", side_effect=snapshots):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        client = await hass_client_no_auth()
        coordinator = hass.data[DOMAIN][entry.entry_id]

        async def thumbnail_url(snapshot):
            state = hass.states.get("image.frame_image")
            assert state.state == snapshot.created_at.isoformat()
            assert state.attributes["open_in_immich"] == (
                f"http://immich.test/library/photos/{quote(snapshot.primary['id'], safe='')}"
            )
            if snapshot.secondary:
                assert state.attributes["open_second_photo_in_immich"] == (
                    f"http://immich.test/library/photos/{snapshot.secondary['id']}"
                )
            else:
                assert "open_second_photo_in_immich" not in state.attributes
            assert "test-key" not in str(state.attributes)
            url = state.attributes["entity_picture"]
            response = await client.get(url)
            assert response.status == 200
            assert response.content_type == "image/jpeg"
            assert await response.read() == snapshot.image
            return url

        first_url = await thumbnail_url(snapshots[0])
        if action == "automatic":
            await coordinator.async_refresh()
        else:
            await hass.services.async_call("button", "press", {
                "entity_id": f"button.frame_{action}",
            }, blocking=True)
        second_url = await thumbnail_url(snapshots[1])
        assert second_url != first_url

        # Connection/status changes keep the cached frame and its thumbnail URL.
        coordinator.async_set_updated_data(replace(
            snapshots[1], connected=False, using_cache=True, status="upstream_unavailable",
        ))
        assert await thumbnail_url(snapshots[1]) == second_url

        await hass.services.async_call("button", "press", {
            "entity_id": "button.frame_previous",
        }, blocking=True)
        assert await thumbnail_url(snapshots[0]) == first_url
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_slideshow_timing_follows_the_scheduled_photo_change(hass, freezer, asset):
    start = datetime(2026, 9, 18, 12, tzinfo=timezone.utc)
    freezer.move_to(start)
    entry = MockConfigEntry(domain=DOMAIN, title="Frame", data={
        "url": "http://immich.test", "api_key": "test-key", "interval": 30,
    })
    entry.add_to_hass(hass)

    async def snapshot(settings, generation, recent_ids, *, now, **_):
        output = BytesIO()
        Image.new("RGB", settings.output_size, "red").save(output, "JPEG")
        return FrameSnapshot(output.getvalue(), generation, (asset,), "single", now, 1)

    def timing():
        state = hass.states.get("image.frame_image")
        return state.attributes[ATTR_ESPCONTROL_SLIDESHOW_TIMING]

    def expected(now, interval, slide):
        return f"{int(now.timestamp()) + interval}:{interval}:{slide.isoformat()}"

    async def advance(seconds):
        now = start + timedelta(seconds=seconds)
        freezer.move_to(now)
        async_fire_time_changed_exact(hass, now)
        await hass.async_block_till_done()
        return now

    with patch("custom_components.immich_frames.api.ImmichApi.snapshot", side_effect=snapshot) as fetch:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert timing() == expected(start, 30, start)
        await advance(29)
        assert fetch.await_count == 1
        second = await advance(30)
        assert fetch.await_count == 2
        assert timing() == expected(second, 30, second)

        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": "switch.frame_slideshow"}, blocking=True
        )
        assert timing() == "off"
        resumed_at = await advance(65)
        assert fetch.await_count == 2
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.frame_slideshow"}, blocking=True
        )
        assert timing() == expected(resumed_at, 30, second)
        await hass.services.async_call(
            "number", "set_value", {"entity_id": "number.frame_slideshow_timer", "value": 10},
            blocking=True,
        )
        assert timing() == expected(resumed_at, 10, second)
        next_at = await advance(71)
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.frame_next"}, blocking=True
        )
        assert timing() == expected(next_at, 10, next_at)
        await advance(75)
        assert fetch.await_count == 3
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.frame_previous"}, blocking=True
        )
        assert timing() == expected(start + timedelta(seconds=75), 10, second)
        assert await hass.config_entries.async_unload(entry.entry_id)
        await advance(110)
        assert fetch.await_count == 3
