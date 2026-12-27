"""AI naming instructions text control."""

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
    async_add_entities([AiInstructionsText(manager, entry)])


class AiInstructionsText(FrameSetsEntity, TextEntity):
    """Instructions sent to the AI task when naming a picture."""

    _attr_icon = "mdi:text-box-outline"
    _attr_native_max = 2000

    def __init__(self, manager: FrameSetsManager, entry: ConfigEntry) -> None:
        super().__init__(
            manager, entry, "ai_instructions", "AI naming instructions"
        )

    @property
    def native_value(self) -> str:
        return self._manager.ai_instructions

    async def async_set_value(self, value: str) -> None:
        await self._manager.async_set_ai_instructions(value)
