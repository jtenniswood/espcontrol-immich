"""Home Assistant platform declarations and shared product settings."""
from homeassistant.const import Platform
from .core.settings import *  # noqa: F403

CONF_CROSSFADE = "crossfade"
ATTR_ESPCONTROL_CROSSFADE = "espcontrol_crossfade"

PLATFORMS = [Platform.IMAGE, Platform.SENSOR, Platform.SWITCH, Platform.BUTTON, Platform.NUMBER, Platform.SELECT]
