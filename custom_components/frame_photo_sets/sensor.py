"""Status and load-progress sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import FrameSetsEntity
from .manager import FrameSetsManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager: FrameSetsManager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [FramePhotoSetStatus(manager, entry), FramePhotoSetProgress(manager, entry)]
    )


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
            "frame_ready_dir": manager.frame_ready_dir,
            "default_matte_id": manager.default_matte_id,
            "default_matte_type": manager.default_matte_type,
            "default_matte_colour": manager.default_matte_colour,
            "progress_percent": manager.progress_percent,
            "progress_phase": manager.progress_phase,
            "progress_message": manager.progress_message,
            "last_error": manager.last_error,
            "last_result": manager.last_result,
        }


class FramePhotoSetProgress(FrameSetsEntity, SensorEntity):
    """Percent complete for the current load/save, for a dashboard bar/gauge.

    Steps are the actual work items from the diff plan: uploads, matte
    updates, deletions, saving the outgoing set's mattes, and the final
    verify.  It sits at 100 after a successful load and stops where it
    failed if a load does not finish.
    """

    _attr_icon = "mdi:progress-check"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(manager, entry, "load_progress", "Load progress")

    @property
    def native_value(self) -> int | None:
        return self._manager.progress_percent

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        manager = self._manager
        return {
            "phase": manager.progress_phase,
            "message": manager.progress_message,
            "steps_done": manager.progress_done,
            "steps_total": manager.progress_total,
            "busy": manager.busy,
            "selected_set": manager.selected_set,
            "loaded_set": manager.loaded_set,
        }
