"""Home Assistant platform declarations and shared product settings."""
from homeassistant.const import Platform
from .core.settings import *  # noqa: F403

CONF_CROSSFADE = "crossfade"
ATTR_ESPCONTROL_CROSSFADE = "espcontrol_crossfade"
CONF_CROSSFADE_SPEED = "crossfade_speed"
ATTR_ESPCONTROL_CROSSFADE_SPEED = "espcontrol_crossfade_speed"
ATTR_ESPCONTROL_SLIDESHOW_TIMING = "espcontrol_slideshow_timing"
CONF_SLIDESHOW_PROGRESS_RING = "slideshow_progress_ring"
ATTR_ESPCONTROL_SLIDESHOW_PROGRESS_RING = "espcontrol_slideshow_progress_ring"
CROSSFADE_SPEEDS = ("slow", "medium", "fast")
DEFAULT_CROSSFADE_SPEED = "medium"

PLATFORMS = [Platform.IMAGE, Platform.SENSOR, Platform.SWITCH, Platform.BUTTON, Platform.NUMBER, Platform.SELECT]
