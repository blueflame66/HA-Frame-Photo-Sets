"""Selectors: photo set, plus default matte type and colour for uploads."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MATTE_COLOURS, MATTE_TYPES
from .entity import FrameSetsEntity
from .manager import FrameSetsManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager: FrameSetsManager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            FramePhotoSetSelect(manager, entry),
            FrameDefaultMatteTypeSelect(manager, entry),
            FrameDefaultMatteColourSelect(manager, entry),
            FrameAiTaskSelect(manager, entry),
        ]
    )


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


class FrameDefaultMatteTypeSelect(FrameSetsEntity, SelectEntity):
    """Default matte type for uploaded photos with no frame.json matte.

    A photo's own frame.json matte always wins over this default.
    """

    _attr_icon = "mdi:frame"
    _attr_options = MATTE_TYPES

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(manager, entry, "default_matte_type", "Default matte type")

    @property
    def current_option(self) -> str:
        return self._manager.default_matte_type

    async def async_select_option(self, option: str) -> None:
        await self._manager.async_set_default_matte_type(option)


class FrameDefaultMatteColourSelect(FrameSetsEntity, SelectEntity):
    """Default matte colour for uploaded photos with no frame.json matte."""

    _attr_icon = "mdi:palette"
    _attr_options = MATTE_COLOURS

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(
            manager, entry, "default_matte_colour", "Default matte colour"
        )

    @property
    def current_option(self) -> str:
        return self._manager.default_matte_colour

    async def async_select_option(self, option: str) -> None:
        await self._manager.async_set_default_matte_colour(option)


class FrameAiTaskSelect(FrameSetsEntity, SelectEntity):
    """AI task used to name pictures whose filename breaks the convention."""

    _attr_icon = "mdi:robot-outline"

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(manager, entry, "ai_task", "AI task for photo naming")

    @property
    def options(self) -> list[str]:
        return self._manager.ai_task_options

    @property
    def current_option(self) -> str | None:
        return self._manager.ai_task_entity

    async def async_select_option(self, option: str) -> None:
        await self._manager.async_set_ai_task_entity(option)
