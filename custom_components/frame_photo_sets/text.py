"""Frame Ready Directory text control."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import FrameSetsEntity
from .manager import FrameSetsManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager: FrameSetsManager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([FrameReadyDirectoryText(manager, entry)])


class FrameReadyDirectoryText(FrameSetsEntity, TextEntity):
    """Where converted 3840x2160 pictures are written.

    Excluded from the photo-set scan, so it never appears as a set.
    """

    _attr_icon = "mdi:folder-image"
    _attr_native_max = 255

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(
            manager, entry, "frame_ready_directory", "Frame Ready Directory"
        )

    @property
    def native_value(self) -> str:
        return self._manager.frame_ready_dir

    async def async_set_value(self, value: str) -> None:
        await self._manager.async_set_frame_ready_dir(value)
