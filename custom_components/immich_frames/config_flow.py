from __future__ import annotations

from collections import Counter
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .api import ImmichApi, ImmichApiError, selected_album_ids
from .const import (
    CONF_ALBUM_ID,
    CONF_ALBUM_IDS,
    CONF_API_KEY,
    CONF_CROSSFADE,
    CONF_CROSSFADE_SPEED,
    CONF_FALLBACK,
    CONF_FRAME_NAME,
    CONF_INTERVAL,
    CONF_MEMORY_WINDOW,
    CONF_ORIGINAL_ASPECT_RATIO,
    CONF_PAIR_ANY_TIME,
    CONF_PHOTO_FIT,
    CONF_SMART_QUERY,
    CONF_SCREEN_SHAPE,
    CONF_SLIDESHOW_PROGRESS_RING,
    CONF_SOURCE,
    CONF_URL,
    DEFAULT_INTERVAL,
    DEFAULT_SCREEN_SHAPE,
    DOMAIN,
    PHOTO_SELECTION_DEFAULTS,
    photo_fit,
    screen_shape,
)

from .core.settings import SOURCE_LABELS, SOURCE_FIELDS, FrameSettings


class FrameSettingsFlow:
    """Shared photo source and frame name forms for setup and later edits."""

    async def async_step_source(
        self,
        user_input: dict[str, Any] | None = None,
        *,
        errors: dict[str, str] | None = None,
    ):
        if user_input:
            source = {label: key for key, label in SOURCE_LABELS.items()}.get(
                user_input[CONF_SOURCE], user_input[CONF_SOURCE]
            )
            self._data[CONF_SOURCE] = source
            if source == "album":
                return await self.async_step_album()
            if source == "memories":
                self._data.setdefault(CONF_MEMORY_WINDOW, 2)
                self._data.setdefault(CONF_FALLBACK, False)
                return await self._async_finish_source()
            if source == "smart":
                return await self.async_step_smart()
            return await self._async_finish_source()
        return self.async_show_form(
            step_id="source",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SOURCE,
                        default=SOURCE_LABELS.get(
                            self._data.get(CONF_SOURCE), "All photos"
                        ),
                    ): vol.In(list(SOURCE_LABELS.values())),
                }
            ),
            errors=errors or {},
        )

    async def async_step_album(self, user_input: dict[str, Any] | None = None):
        api = ImmichApi(self._data[CONF_URL], self._data[CONF_API_KEY])
        try:
            albums = await api.albums()
        except ImmichApiError as exc:
            error = (
                "album_access_denied"
                if exc.status in (401, 403)
                else "albums_unavailable"
            )
            return await self.async_step_source(errors={"base": error})
        except OSError:
            return await self.async_step_source(errors={"base": "albums_unavailable"})
        finally:
            await api.close()
        if not albums:
            return await self.async_step_source(errors={"base": "no_albums"})
        names = {
            album["id"]: album["albumName"].strip() or "Untitled album"
            for album in albums
        }
        counts = Counter(name.casefold() for name in names.values())
        options = [
            {
                "value": album_id,
                "label": f"{name} ({album_id})"
                if counts[name.casefold()] > 1
                else name,
            }
            for album_id, name in sorted(
                names.items(), key=lambda item: (item[1].casefold(), item[0])
            )
        ]
        errors: dict[str, str] = {}
        if user_input:
            album_ids = selected_album_ids(user_input)
            if not album_ids:
                errors["base"] = "album_required"
            elif any(album_id not in names for album_id in album_ids):
                errors["base"] = "album_unavailable"
            else:
                self._data[CONF_ALBUM_IDS] = album_ids
                self._data.pop(CONF_ALBUM_ID, None)
                return await self._async_finish_source()
        saved_albums = [
            album_id
            for album_id in selected_album_ids(
                user_input if user_input is not None else self._data
            )
            if album_id in names
        ]
        album_field = vol.Optional(CONF_ALBUM_IDS, default=saved_albums)
        return self.async_show_form(
            step_id="album",
            data_schema=vol.Schema(
                {
                    album_field: selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                            custom_value=False,
                            multiple=True,
                        )
                    ),
                }
            ),
            errors=errors,
            last_step=self._settings_entry is not None,
        )

    async def async_step_smart(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input:
            self._data.update(user_input)
            if not str(user_input.get(CONF_SMART_QUERY, "")).strip():
                errors["base"] = "smart_query_required"
            else:
                return await self._async_finish_source()
        return self.async_show_form(
            step_id="smart",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SMART_QUERY, default=self._data.get(CONF_SMART_QUERY, "")
                    ): str,
                }
            ),
            errors=errors,
            last_step=self._settings_entry is not None,
        )

    async def _async_finish_source(self):
        if self._settings_entry is not None:
            return await self._async_finish_settings()
        return await self.async_step_display()

    async def async_step_display(
        self,
        user_input: dict[str, Any] | None = None,
        *,
        errors: dict[str, str] | None = None,
    ):
        errors = errors or {}
        if user_input:
            self._data.update(user_input)
            errors = self._name_errors()
            if not errors:
                return await self._async_finish_settings()
        names = {
            entry.title
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if str(entry.data.get(CONF_URL, "")).rstrip("/")
            == self._data[CONF_URL].rstrip("/")
        }
        name = "Immich Frame"
        suffix = 2
        while name in names:
            name = f"Immich Frame {suffix}"
            suffix += 1
        fields = {
            vol.Required(
                CONF_FRAME_NAME, default=self._data.get(CONF_FRAME_NAME, name)
            ): str
        }
        return self.async_show_form(
            step_id="display",
            data_schema=vol.Schema(fields),
            errors=errors,
            last_step=True,
        )

    def _name_errors(self) -> dict[str, str]:
        name = self._data[CONF_FRAME_NAME].strip()
        if not name:
            return {CONF_FRAME_NAME: "name_required"}
        unique_id = f"{self._data[CONF_URL]}|{name}"
        if any(
            other.unique_id == unique_id and other is not self._settings_entry
            for other in self.hass.config_entries.async_entries(DOMAIN)
        ):
            return {CONF_FRAME_NAME: "name_in_use"}
        return {}

    async def _async_finish_settings(self):
        entry = self._settings_entry
        if entry is None:
            # New frames still need a valid, available name.
            if errors := self._name_errors():
                return await self.async_step_display(errors=errors)
        # Keep the latest device-page preferences, including edits made while this form was open.
        settings = dict(self._data)
        if entry is not None:
            for field in (
                *PHOTO_SELECTION_DEFAULTS,
                CONF_PAIR_ANY_TIME,
                CONF_CROSSFADE,
                CONF_CROSSFADE_SPEED,
                CONF_SLIDESHOW_PROGRESS_RING,
                CONF_INTERVAL,
                CONF_SCREEN_SHAPE,
                CONF_PHOTO_FIT,
                CONF_ORIGINAL_ASPECT_RATIO,
            ):
                settings.pop(field, None)
                if field in entry.data:
                    settings[field] = entry.data[field]
        data = {
            **PHOTO_SELECTION_DEFAULTS,
            CONF_INTERVAL: DEFAULT_INTERVAL,
            CONF_SCREEN_SHAPE: DEFAULT_SCREEN_SHAPE,
            **settings,
        }
        data[CONF_SCREEN_SHAPE] = screen_shape(data.get(CONF_SCREEN_SHAPE))
        data[CONF_PHOTO_FIT] = photo_fit(data)
        if entry is None:
            name = data[CONF_FRAME_NAME] = data[CONF_FRAME_NAME].strip()
            unique_id = f"{data[CONF_URL]}|{name}"
        else:
            data[CONF_FRAME_NAME] = entry.data.get(CONF_FRAME_NAME, entry.title)
            name, unique_id = entry.title, entry.unique_id
        # Save only the active source's filters.
        for source, fields in SOURCE_FIELDS.items():
            if source != data.get(CONF_SOURCE):
                for field in fields:
                    data.pop(field, None)
        data.pop(CONF_ALBUM_ID, None)
        data.pop("filter", None)
        data.pop(CONF_ORIGINAL_ASPECT_RATIO, None)
        FrameSettings.from_options(data)
        return await self._async_save_settings(data, name, unique_id)


class ImmichFramesConfigFlow(
    FrameSettingsFlow, config_entries.ConfigFlow, domain=DOMAIN
):
    VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return ImmichFramesOptionsFlow()

    @property
    def _settings_entry(self):
        if self.source == config_entries.SOURCE_RECONFIGURE:
            return self._get_reconfigure_entry()
        return None

    async def _async_save_settings(self, data, name, unique_id):
        if (entry := self._settings_entry) is not None:
            if coordinator := self.hass.data.get(DOMAIN, {}).get(entry.entry_id):
                coordinator.session.invalidate()
            return self.async_update_reload_and_abort(
                entry, title=name, unique_id=unique_id, data=data
            )
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=name, data=data)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            errors = await self._async_check_connection({**entry.data, **user_input})
            if not errors:
                coordinator = self.hass.data.get(DOMAIN, {}).get(entry.entry_id)
                if coordinator:
                    coordinator.session.invalidate()
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_KEY: self._data[CONF_API_KEY]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_API_KEY): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None):
        """Edit a copy; the running frame changes only when the user saves."""
        entry = self._get_reconfigure_entry()
        self._data = dict(entry.data)
        self._data.setdefault(CONF_FRAME_NAME, entry.title)
        return await self.async_step_source()

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        if user_input is None and self._saved_connections():
            return await self.async_step_connection()
        return await self._async_connection_form("user", user_input)

    def _saved_connections(self) -> dict[str, config_entries.ConfigEntry]:
        """Offer each server/key combination once, using entry IDs as form values."""
        connections = {}
        seen = set()
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            url = entry.data.get(CONF_URL)
            api_key = entry.data.get(CONF_API_KEY)
            if (
                not isinstance(url, str)
                or not isinstance(api_key, str)
                or not url.strip()
                or not api_key.strip()
            ):
                continue
            identity = (url.strip().rstrip("/"), api_key)
            if identity not in seen:
                connections[entry.entry_id] = entry
                seen.add(identity)
        return connections

    async def async_step_connection(self, user_input: dict[str, Any] | None = None):
        connections = self._saved_connections()
        errors: dict[str, str] = {}
        if user_input is not None:
            selected = user_input["connection_id"]
            if selected == "new":
                return await self.async_step_new_connection()
            entry = connections.get(selected)
            if entry is None:
                errors["base"] = "connection_unavailable"
            else:
                errors = await self._async_check_connection(entry.data)
                if not errors:
                    return await self.async_step_source()
        # Credentials stay on the server; the form only contains entry IDs and labels.
        options = {
            entry_id: f"{entry.data[CONF_URL]} ({entry.title})"
            for entry_id, entry in connections.items()
        }
        options["new"] = "Connect to another Immich server"
        return self.async_show_form(
            step_id="connection",
            data_schema=vol.Schema(
                {
                    vol.Required("connection_id", default=next(iter(options))): vol.In(
                        options
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_new_connection(self, user_input: dict[str, Any] | None = None):
        return await self._async_connection_form("new_connection", user_input)

    async def _async_check_connection(self, data) -> dict[str, str]:
        """Verify credentials and copy only connection details into the new frame."""
        errors: dict[str, str] = {}
        try:
            url = str(data[CONF_URL]).strip()
            if (
                urlparse(url).scheme not in ("http", "https")
                or not urlparse(url).netloc
            ):
                raise ValueError("invalid_url")
            api_key = str(data[CONF_API_KEY])
            api = ImmichApi(url, api_key)
            try:
                await api.validate_connection()
            finally:
                await api.close()
        except ValueError:
            errors["base"] = "invalid_url"
        except ImmichApiError as exc:
            errors["base"] = (
                "invalid_auth" if exc.status in (401, 403) else "cannot_connect"
            )
        except OSError:
            errors["base"] = "cannot_connect"
        else:
            self._data = {CONF_URL: url, CONF_API_KEY: api_key}
        return errors

    async def _async_connection_form(self, step_id, user_input):
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._async_check_connection(user_input)
            if not errors:
                return await self.async_step_source()
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_URL): str,
                    vol.Required(CONF_API_KEY): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                }
            ),
            errors=errors,
        )


class ImmichFramesOptionsFlow(FrameSettingsFlow, config_entries.OptionsFlow):
    """Edit an existing frame through Home Assistant's Configure button."""

    @property
    def _settings_entry(self):
        return self.config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        self._data = dict(self.config_entry.data)
        self._data.setdefault(CONF_FRAME_NAME, self.config_entry.title)
        return await self.async_step_source()

    async def _async_save_settings(self, data, name, unique_id):
        # Runtime controls and existing installations store settings in entry.data.
        # Keep that single source of truth; only apply the draft on Save frame.
        entry = self.config_entry
        if self.hass.config_entries.async_update_entry(
            entry, title=name, unique_id=unique_id, data=data
        ):
            if coordinator := self.hass.data.get(DOMAIN, {}).get(entry.entry_id):
                coordinator.session.invalidate()
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_create_entry(title="", data=dict(entry.options))
