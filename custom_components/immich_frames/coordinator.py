from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util.dt import utcnow

from .api import FrameSnapshot, ImmichApi, ImmichApiError
from .core.cache import SnapshotStore, connection_identity
from .core.client import PhotoLimits
from .core.session import FrameSession
from .core.settings import FrameSettings, SETTING_BY_KEY
from .const import (
    CONF_CROSSFADE,
    CONF_CROSSFADE_SPEED,
    CONF_PHOTO_FIT,
    CONF_SLIDESHOW_PROGRESS_RING,
    DEFAULT_CROSSFADE_SPEED,
    DOMAIN,
    photo_fit,
)

LOGGER = logging.getLogger(__name__)


class FrameCoordinator(DataUpdateCoordinator[FrameSnapshot]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.api = ImmichApi(
            entry.data["url"],
            entry.data["api_key"],
            photo_limits=hass.data.setdefault(f"{DOMAIN}_photo_limits", PhotoLimits()),
        )
        self.cache_path = Path(
            hass.config.path(".storage", f"immich_frames_{entry.entry_id}")
        )
        settings = FrameSettings.from_options(dict(entry.data))

        async def produce(settings, generation, recent_ids, **clock):
            return await self.api.snapshot(settings, generation, recent_ids, **clock)

        self.session = FrameSession(
            settings,
            connection_identity(self.api.base_url, self.api.api_key),
            SnapshotStore(self.cache_path.with_suffix(".json")),
            produce,
        )
        self._slideshow_active = False
        self._cancel_advance: Callable[[], None] | None = None
        self._advance_at: datetime | None = None
        super().__init__(
            hass,
            logger=LOGGER,
            name=f"EspControl Immich Companion {entry.title}",
            config_entry=entry,
        )

    @property
    def options(self):
        """Read-only compatibility view for host entities and diagnostics."""
        return {**self.entry.data, **self.session.settings.options()}

    @property
    def crossfade(self) -> bool:
        return self.entry.data.get(CONF_CROSSFADE, True)

    @property
    def crossfade_speed(self) -> str:
        return self.entry.data.get(CONF_CROSSFADE_SPEED, DEFAULT_CROSSFADE_SPEED)

    @property
    def slideshow_progress_ring(self) -> bool:
        return self.entry.data.get(CONF_SLIDESHOW_PROGRESS_RING, False)

    @property
    def history(self):
        return self.session.history

    @property
    def paused(self):
        return self.session.paused

    @paused.setter
    def paused(self, value):
        if value == self.paused:
            return
        self.session.pause() if value else self.session.resume()
        self._schedule_advance()
        self.async_update_listeners()

    @property
    def slideshow_timing(self) -> tuple[int, int] | None:
        """Return the scheduled advance and the interval, both in seconds."""
        if self._advance_at is None or self.data is None or self.data.using_cache:
            return None
        return int(self._advance_at.timestamp()), self.session.settings.interval

    @callback
    def async_start_slideshow(self) -> None:
        self._slideshow_active = True
        self._schedule_advance()
        self.async_update_listeners()

    @callback
    def _cancel_scheduled_advance(self) -> None:
        if self._cancel_advance is not None:
            self._cancel_advance()
            self._cancel_advance = None

    @callback
    def _stop_advance(self) -> None:
        self._cancel_scheduled_advance()
        self._advance_at = None

    @callback
    def _schedule_advance(self) -> None:
        self._stop_advance()
        if (not self._slideshow_active or self.paused or self.hass.is_stopping
                or self.entry.pref_disable_polling):
            return
        # Use the same deadline for the Home Assistant job and the panel ring.
        self._advance_at = utcnow() + timedelta(seconds=self.session.settings.interval)
        self._cancel_advance = async_track_point_in_utc_time(
            self.hass, self._async_advance, self._advance_at
        )

    async def _async_advance(self, scheduled_at: datetime) -> None:
        if (self._cancel_advance is not None and self._advance_at == scheduled_at
                and not self.paused and not self.hass.is_stopping
                and not self.entry.pref_disable_polling):
            self._cancel_advance = None
            await self.async_refresh()

    @property
    def store(self):
        return self.session.store

    @property
    def connection_identity(self):
        return self.session.connection

    async def _async_setup(self) -> None:
        self.data = await self.session.restore()

    async def _async_update_data(self) -> FrameSnapshot:
        # Keep the published deadline while a late photo is being prepared.
        self._cancel_scheduled_advance()
        try:
            result = await self.session.refresh()
        except ImmichApiError as exc:
            if exc.status in (401, 403):
                raise ConfigEntryAuthFailed(str(exc)) from exc
            raise UpdateFailed(str(exc)) from exc
        finally:
            self._schedule_advance()
        if self.session.last_error and self.session.last_error.status in (401, 403):
            # Keep the compatible cached picture visible while HA prompts for a key.
            self.entry.async_start_reauth(self.hass)
        if result is None:
            # A settings save invalidated this coordinator while it was awaiting I/O.
            raise UpdateFailed("Frame settings changed; waiting for reload")
        return result

    @callback
    def async_update_settings(self, changes: dict[str, Any]) -> None:
        if all(self.entry.data.get(key) == value for key, value in changes.items()):
            return
        if changes.keys() <= {CONF_CROSSFADE, CONF_CROSSFADE_SPEED, CONF_SLIDESHOW_PROGRESS_RING}:
            self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, **changes})
            # The panel reads these attributes without fetching a new photo.
            self.async_update_listeners()
            return
        data = {
            **self.entry.data,
            CONF_PHOTO_FIT: photo_fit(self.entry.data),
            **changes,
        }
        settings = FrameSettings.from_options(data)
        timer_only = all(
            key in SETTING_BY_KEY and SETTING_BY_KEY[key].effect == "timer"
            for key in changes
        )
        self.session.configure(settings, self.connection_identity)
        if self.hass.config_entries.async_update_entry(self.entry, data=data):
            if timer_only:
                self._schedule_advance()
                self.async_update_listeners()
            else:
                self._stop_advance()
                self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

    async def async_next(self) -> None:
        self.session.resume()
        # A manual advance replaces the pending automatic one.
        self._cancel_scheduled_advance()
        await self.async_refresh()

    async def async_previous(self) -> None:
        if (result := self.session.previous()) is not None:
            self._schedule_advance()
            self.async_set_updated_data(result)

    async def async_clear_cache(self) -> None:
        await self.session.clear_cache()

    async def async_close(self) -> None:
        self._slideshow_active = False
        self._stop_advance()
        await self.session.close()
        await self.api.close()
