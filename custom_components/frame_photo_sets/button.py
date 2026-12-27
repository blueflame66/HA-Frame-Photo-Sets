"""Buttons: load the selected set, save mattes, refresh the set list."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import FrameSetsEntity
from .manager import FrameSetsManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager: FrameSetsManager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            LoadSetButton(manager, entry),
            SaveMattesButton(manager, entry),
            RefreshSetsButton(manager, entry),
            ConvertSetButton(manager, entry),
            RemoveAllPhotosButton(manager, entry),
        ]
    )


class LoadSetButton(FrameSetsEntity, ButtonEntity):
    _attr_icon = "mdi:image-frame"

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(manager, entry, "load_set", "Load photo set")

    async def async_press(self) -> None:
        result = await self._manager.async_load_set()
        if not result.get("success"):
            raise HomeAssistantError(
                f"Loading {result.get('set')} did not finish cleanly; "
                "see the Frame Photo Sets status sensor"
            )


class SaveMattesButton(FrameSetsEntity, ButtonEntity):
    _attr_icon = "mdi:content-save"

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(manager, entry, "save_mattes", "Save mattes to folder")

    async def async_press(self) -> None:
        await self._manager.async_save_mattes()


class RefreshSetsButton(FrameSetsEntity, ButtonEntity):
    """Rescan the root folder, then reconcile every set's frame.json.

    Entries for new files are copied in from another set's frame.json
    when the same file is represented there; entries for files no longer
    in their folder are pruned.
    """

    _attr_icon = "mdi:refresh"

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(manager, entry, "refresh", "Refresh photo sets")

    async def async_press(self) -> None:
        result = await self._manager.async_refresh_and_sync()
        if not result.get("success"):
            raise HomeAssistantError(
                "Refreshing photo sets had failures; "
                "see the Frame Photo Sets status sensor"
            )


class ConvertSetButton(FrameSetsEntity, ButtonEntity):
    """Clean the selected set: AI naming plus 3840x2160 conversion."""

    _attr_icon = "mdi:image-auto-adjust"

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(
            manager, entry, "convert_set", "Clean Photos in Photoset"
        )

    async def async_press(self) -> None:
        result = await self._manager.async_clean_set()
        if not result.get("success"):
            raise HomeAssistantError(
                f"Cleaning {result.get('set')} had failures; "
                "see the Frame Photo Sets status sensor"
            )


class RemoveAllPhotosButton(FrameSetsEntity, ButtonEntity):
    """Delete every My Photos picture from the Frame (Art Store untouched)."""

    _attr_icon = "mdi:image-remove"

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(
            manager, entry, "remove_all_photos", "Remove all photos from Frame"
        )

    async def async_press(self) -> None:
        result = await self._manager.async_remove_all_photos()
        if not result.get("success"):
            raise HomeAssistantError(
                "Some photos could not be removed; "
                "see the Frame Photo Sets status sensor"
            )
