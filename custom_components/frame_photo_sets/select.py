"""Photo set selector: one option per subdirectory of the root folder."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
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
    async_add_entities([FramePhotoSetSelect(manager, entry)])


class FramePhotoSetSelect(FrameSetsEntity, SelectEntity):
    """Choose which set the Load button / load_set service will use."""

    _attr_icon = "mdi:image-multiple"

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(manager, entry, "photo_set", "Photo set")

    @property
    def options(self) -> list[str]:
        return self._manager.sets

    @property
    def current_option(self) -> str | None:
        selected = self._manager.selected_set
        return selected if selected in self._manager.sets else None

    async def async_select_option(self, option: str) -> None:
        await self._manager.async_select_set(option)
