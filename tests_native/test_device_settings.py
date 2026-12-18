"""Device settings drive real selection/rendering and survive reloads."""
from io import BytesIO
from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.translation import async_translate_state
from PIL import Image
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.immich_frames.api import ImmichApiError
from custom_components.immich_frames.const import DOMAIN

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


def frame(hass, **settings):
    entry = MockConfigEntry(domain=DOMAIN, title="Frame", data={
        "url": "http://immich.test", "api_key": "key", "source": "all", **settings,
    })
    entry.add_to_hass(hass)
    return entry


async def set_value(hass, entry, domain, key, value):
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{key}")
    if domain == "switch":
        service, data = ("turn_on" if value else "turn_off"), {}
    else:
        service = "select_option" if domain == "select" else "set_value"
        data = {"option" if domain == "select" else "value": value}
    await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True)
    await hass.async_block_till_done()
    return entity_id


async def test_device_settings_change_photos_fit_and_pairing_then_restore(hass, asset, jpeg):
    entry = frame(hass)
    # Two portraits three days apart, plus one landscape and one square.
    assets = [asset, {**asset, "id": "b", "localDateTime": "2026-09-20T12:00:00Z"},
              {**asset, "id": "wide", "width": 200, "height": 100},
              {**asset, "id": "square", "width": 100, "height": 100}]

    async def request(_api, method, path, **kwargs):
        return assets if path == "/api/search/random" else jpeg

    with patch("custom_components.immich_frames.api.ImmichApi._request", request):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        expected = {
            ("select", "photo_fit"): "Photo fit", ("select", "mode"): "Portrait images",
            ("select", "orientation"): "Photo orientation", ("number", "pair_window_days"): "Portrait image window",
            ("switch", "pair_any_time"): "Pair portraits at any time",
        }
        assert registry.async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_pairs_only") is None
        entity_ids = {item.entity_id for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
        for (domain, key), name in expected.items():
            entity = registry.async_get(registry.async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{key}"))
            assert entity.entity_category == EntityCategory.CONFIG
            assert entity.original_name == name
        mode_id = registry.async_get_entity_id("select", DOMAIN, f"{entry.entry_id}_mode")
        assert hass.states.get(mode_id).attributes["options"] == ["single", "pairs", "pairs_only"]
        assert async_translate_state(hass, "single", "select", DOMAIN, "mode", None) == "Single portrait photos only"
        assert async_translate_state(hass, "pairs_only", "select", DOMAIN, "mode", None) == "Paired portrait photos only"
        assert async_translate_state(hass, "pairs", "select", DOMAIN, "mode", None) == "Single and Paired portrait photos"
        assert async_translate_state(hass, "crop", "select", DOMAIN, "photo_fit", None) == "Crop to fit"
        assert async_translate_state(hass, "any", "select", DOMAIN, "orientation", None) == "Mixed (landscapes and portraits)"

        # The JPEG visibly changes between full-image padding and edge-to-edge crop.
        data = hass.data[DOMAIN][entry.entry_id].data
        assert Image.open(BytesIO(data.image)).getpixel((0, 400))[2] < 150
        await set_value(hass, entry, "select", "photo_fit", "crop")
        assert Image.open(BytesIO(hass.data[DOMAIN][entry.entry_id].data.image)).getpixel((0, 400))[2] > 240
        await set_value(hass, entry, "select", "mode", "pairs")
        assert hass.data[DOMAIN][entry.entry_id].data.layout == "single"
        any_time = registry.async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_pair_any_time")
        assert hass.states.get(any_time).state == "off"
        await set_value(hass, entry, "switch", "pair_any_time", True)
        assert hass.states.get(any_time).state == "on"
        assert hass.data[DOMAIN][entry.entry_id].data.layout == "side_by_side"
        await set_value(hass, entry, "switch", "pair_any_time", False)
        assert hass.states.get(any_time).state == "off"
        assert hass.data[DOMAIN][entry.entry_id].data.layout == "single"
        await set_value(hass, entry, "number", "pair_window_days", 3)
        assert hass.data[DOMAIN][entry.entry_id].data.layout == "side_by_side"
        # Landscape photos still appear on their own in pair mode.
        for orientation, expected_id in [("landscape", "wide"), ("portrait", asset["id"])]:
            await set_value(hass, entry, "select", "orientation", orientation)
            assert hass.data[DOMAIN][entry.entry_id].data.primary["id"] == expected_id
        assert hass.data[DOMAIN][entry.entry_id].data.layout == "side_by_side"
        await set_value(hass, entry, "number", "interval", 75)
        assert entry.data["interval"] == 75
        assert entry.data["pair_window_days"] == 3
        assert entry.data["mode"] == "pairs"
        assert entry.data["photo_fit"] == "crop"
        assert entry.data["orientation"] == "portrait"
        assert {item.entity_id for item in er.async_entries_for_config_entry(registry, entry.entry_id)} == entity_ids
        await set_value(hass, entry, "switch", "pair_any_time", True)

        # Editing a source must keep every preference chosen on the device page.
        before = dict(entry.data)
        manager = hass.config_entries.options
        result = await manager.async_init(entry.entry_id)
        result = await manager.async_configure(result["flow_id"], {"source": "All photos"})
        await hass.async_block_till_done()
        assert result["type"] == "create_entry"
        assert all(entry.data[key] == value for key, value in before.items())
        assert await hass.config_entries.async_unload(entry.entry_id)
    with patch("custom_components.immich_frames.api.ImmichApi._request", side_effect=ImmichApiError("Offline")):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.data[DOMAIN][entry.entry_id].data.using_cache
        assert hass.states.get(any_time).state == "on"
        assert hass.data[DOMAIN][entry.entry_id].data.layout == "side_by_side"
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("domain,key,value", [
    ("select", "mode", "pairs"), ("select", "mode", "pairs_only"), ("select", "orientation", "landscape"),
    ("select", "photo_fit", "crop"), ("select", "time_range", "1_month"),
    ("number", "pair_window_days", 7),
])
async def test_changed_settings_do_not_restore_incompatible_cached_photos(hass, asset, jpeg, domain, key, value):
    entry = frame(hass)

    async def request(_api, method, path, **kwargs):
        return [asset] if path == "/api/search/random" else jpeg

    with patch("custom_components.immich_frames.api.ImmichApi._request", request):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    with patch("custom_components.immich_frames.api.ImmichApi._request", side_effect=ImmichApiError("Offline")):
        await set_value(hass, entry, domain, key, value)
        assert entry.data[key] == value
        assert entry.entry_id not in hass.data[DOMAIN]


@pytest.mark.parametrize("mode,fit", [("single", "show_full"), ("pairs", "crop")])
async def test_legacy_mode_change_preserves_fit_and_invalid_window_is_rejected(hass, asset, jpeg, mode, fit):
    entry = frame(hass, mode=mode)

    async def request(_api, method, path, **kwargs):
        return [asset] if path == "/api/search/random" else jpeg

    with patch("custom_components.immich_frames.api.ImmichApi._request", request):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await set_value(hass, entry, "select", "mode", "pairs" if mode == "single" else "single")
        assert entry.data["photo_fit"] == fit
        for invalid in [-1, 8]:
            with pytest.raises(HomeAssistantError):
                await set_value(hass, entry, "number", "pair_window_days", invalid)
        assert "pair_window_days" not in entry.data
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_pairs_only_device_setting_skips_single_cache_and_survives_reload(hass, asset, jpeg):
    entry = frame(hass, mode="pairs", orientation="portrait")
    assets = [{**asset, "id": "unmatched", "localDateTime": None}, asset, {**asset, "id": "b"}]

    async def request(_api, method, path, **kwargs):
        return assets if path == "/api/search/random" else jpeg

    with patch("custom_components.immich_frames.api.ImmichApi._request", request):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.data[DOMAIN][entry.entry_id].data.layout == "single"
        entity_id = await set_value(hass, entry, "select", "mode", "pairs_only")
        assert entry.data["mode"] == "pairs_only"
        assert hass.states.get(entity_id).state == "pairs_only"
        snapshot = hass.data[DOMAIN][entry.entry_id].data
        assert [photo["id"] for photo in snapshot.photos] == ["portrait-a", "b"]
        assert snapshot.layout == "side_by_side"
        assert await hass.config_entries.async_unload(entry.entry_id)
    with patch("custom_components.immich_frames.api.ImmichApi._request", side_effect=ImmichApiError("Offline")):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        snapshot = hass.data[DOMAIN][entry.entry_id].data
        assert snapshot.using_cache
        assert snapshot.layout == "side_by_side"
        assert hass.states.get(entity_id).state == "pairs_only"
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_espcontrol_display_preferences_are_per_frame_and_preserve_playback(hass, asset, jpeg):
    entry = frame(hass)
    second = MockConfigEntry(domain=DOMAIN, title="Kitchen", data=dict(entry.data))

    async def request(_api, method, path, **kwargs):
        return [asset] if path == "/api/search/random" else jpeg

    registry = er.async_get(hass)

    def entity_id(config_entry, domain, key):
        return registry.async_get_entity_id(domain, DOMAIN, f"{config_entry.entry_id}_{key}")

    with patch("custom_components.immich_frames.api.ImmichApi._request", request):
        assert await hass.config_entries.async_setup(entry.entry_id)
        second.add_to_hass(hass)
        assert await hass.config_entries.async_setup(second.entry_id)
        await hass.async_block_till_done()
        switch = entity_id(entry, "switch", "crossfade")
        speed = entity_id(entry, "select", "crossfade_speed")
        progress = entity_id(entry, "switch", "slideshow_progress_ring")
        other_progress = entity_id(second, "switch", "slideshow_progress_ring")
        image = entity_id(entry, "image", "image")
        other_image = entity_id(second, "image", "image")
        assert registry.async_get(switch).entity_category == EntityCategory.CONFIG
        assert hass.states.get(switch).state == "on"
        assert registry.async_get(progress).entity_category == EntityCategory.CONFIG
        assert hass.states.get(progress).state == "off"
        assert hass.states.get(other_progress).state == "off"
        assert registry.async_get(speed).entity_category == EntityCategory.CONFIG
        assert hass.states.get(speed).attributes["options"] == ["slow", "medium", "fast"]
        assert hass.states.get(speed).state == "medium"
        before = hass.states.get(image)
        assert before.attributes["espcontrol_crossfade_speed"] == "medium"
        assert before.attributes["espcontrol_crossfade"] is True
        assert before.attributes["espcontrol_slideshow_progress_ring"] is False
        await hass.services.async_call("switch", "turn_on", {"entity_id": progress}, blocking=True)
        active = hass.states.get(image)
        assert active.attributes["espcontrol_slideshow_progress_ring"] is True
        assert active.attributes["espcontrol_slideshow_timing"] == before.attributes["espcontrol_slideshow_timing"]
        coordinator = hass.data[DOMAIN][entry.entry_id]
        coordinator.paused = True
        snapshot = coordinator.data

        # Toggling a preference while Configure is open must survive saving that form.
        manager = hass.config_entries.options
        form = await manager.async_init(entry.entry_id)
        for service, expected, selected in (
            ("turn_off", False, "fast"), ("turn_on", True, "medium"), ("turn_off", False, "slow"),
        ):
            await hass.services.async_call("select", "select_option", {
                "entity_id": speed, "option": selected,
            }, blocking=True)
            await hass.services.async_call("switch", service, {"entity_id": switch}, blocking=True)
            await hass.services.async_call("switch", service, {"entity_id": progress}, blocking=True)
            await hass.async_block_till_done()
            state = hass.states.get(image)
            assert hass.states.get(speed).state == selected
            assert entry.data["crossfade_speed"] == selected
            assert state.attributes["espcontrol_crossfade_speed"] == selected
            assert hass.states.get(other_image).attributes["espcontrol_crossfade_speed"] == "medium"
            assert entry.data["crossfade"] is expected
            assert entry.data["slideshow_progress_ring"] is expected
            assert state.attributes["espcontrol_slideshow_progress_ring"] is expected
            assert state.attributes["espcontrol_slideshow_timing"] == "off"
            assert hass.states.get(other_image).attributes["espcontrol_slideshow_progress_ring"] is False
            assert state.attributes["espcontrol_crossfade"] is expected
            assert state.state == before.state
            assert state.attributes["entity_picture"] == before.attributes["entity_picture"]
            assert hass.states.get(other_image).attributes["espcontrol_crossfade"] is True
            assert coordinator is hass.data[DOMAIN][entry.entry_id]
            assert coordinator.paused and coordinator.data is snapshot
        await hass.services.async_call("switch", "turn_on", {"entity_id": progress}, blocking=True)
        await manager.async_configure(form["flow_id"], {"source": "All photos"})
        await hass.async_block_till_done()
        assert entry.data["crossfade"] is False
        assert entry.data["slideshow_progress_ring"] is True
        assert await hass.config_entries.async_unload(entry.entry_id)

    with patch("custom_components.immich_frames.api.ImmichApi._request", side_effect=ImmichApiError("Offline")):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.data[DOMAIN][entry.entry_id].data.using_cache
        assert hass.states.get(switch).state == "off"
        assert hass.states.get(speed).state == "slow"
        assert hass.states.get(progress).state == "on"
        assert hass.states.get(image).attributes["espcontrol_slideshow_progress_ring"] is True
        assert hass.states.get(image).attributes["espcontrol_slideshow_timing"] == "off"
        assert hass.states.get(image).attributes["espcontrol_crossfade_speed"] == "slow"
        assert hass.states.get(image).attributes["espcontrol_crossfade"] is False
        for config_entry in (entry, second):
            assert await hass.config_entries.async_unload(config_entry.entry_id)
