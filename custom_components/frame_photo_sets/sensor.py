"""Status sensor: loaded set, progress, and the last result in full."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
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
    async_add_entities([FramePhotoSetStatus(manager, entry)])


class FramePhotoSetStatus(FrameSetsEntity, SensorEntity):
    _attr_icon = "mdi:image-frame"

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(manager, entry, "status", "Loaded photo set")

    @property
    def native_value(self) -> str | None:
        return self._manager.loaded_set

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        manager = self._manager
        return {
            "status": manager.status,
            "busy": manager.busy,
            "selected_set": manager.selected_set,
            "available_sets": manager.sets,
            "root_folder": manager.root_folder,
            "media_player": manager.media_player,
            "last_error": manager.last_error,
            "last_result": manager.last_result,
        }
