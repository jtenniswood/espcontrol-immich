from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.entity import EntityCategory

from .const import CONF_CROSSFADE, CONF_PAIR_ANY_TIME, CONF_SLIDESHOW_PROGRESS_RING, DOMAIN
from .core.settings import SETTING_BY_KEY
from .entity import ImmichFrameEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        SlideshowSwitch(coordinator),
        CrossfadeSwitch(coordinator),
        SlideshowProgressRingSwitch(coordinator),
        PairAnyTimeSwitch(coordinator),
    ])


class SlideshowSwitch(ImmichFrameEntity, SwitchEntity):
    _attr_name = "Slideshow"

    def __init__(self, coordinator) -> None:
        ImmichFrameEntity.__init__(self, coordinator, "slideshow")

    @property
    def is_on(self):
        return not self.coordinator.paused

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.paused = False
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.paused = True
        self.async_write_ha_state()


class CrossfadeSwitch(ImmichFrameEntity, SwitchEntity):
    _attr_translation_key = CONF_CROSSFADE
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, CONF_CROSSFADE)

    @property
    def is_on(self) -> bool:
        return self.coordinator.crossfade

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.async_update_settings({CONF_CROSSFADE: True})

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.async_update_settings({CONF_CROSSFADE: False})


class SlideshowProgressRingSwitch(ImmichFrameEntity, SwitchEntity):
    _attr_translation_key = CONF_SLIDESHOW_PROGRESS_RING
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:progress-clock"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, CONF_SLIDESHOW_PROGRESS_RING)

    @property
    def is_on(self) -> bool:
        return self.coordinator.slideshow_progress_ring

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.async_update_settings({CONF_SLIDESHOW_PROGRESS_RING: True})

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.async_update_settings({CONF_SLIDESHOW_PROGRESS_RING: False})


class PairAnyTimeSwitch(ImmichFrameEntity, SwitchEntity):
    _attr_translation_key = CONF_PAIR_ANY_TIME
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = SETTING_BY_KEY[CONF_PAIR_ANY_TIME].icon

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, CONF_PAIR_ANY_TIME)

    @property
    def is_on(self) -> bool:
        return self.coordinator.entry.data.get(
            CONF_PAIR_ANY_TIME, SETTING_BY_KEY[CONF_PAIR_ANY_TIME].default
        )

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.async_update_settings({CONF_PAIR_ANY_TIME: True})

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.async_update_settings({CONF_PAIR_ANY_TIME: False})
