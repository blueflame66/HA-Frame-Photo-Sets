"""Frame Photo Sets: selectable photo sets for a Samsung Frame TV."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .manager import FrameSetsManager
from .panel import (
    async_register_sidebar,
    async_register_websocket,
    async_unregister_sidebar,
)
from .sets import FrameSetsError

PLATFORMS = [Platform.SELECT, Platform.BUTTON, Platform.SENSOR, Platform.TEXT]

SERVICE_LOAD_SET = "load_set"
SERVICE_SAVE_MATTES = "save_mattes"
SERVICE_REFRESH = "refresh"
SERVICE_CONVERT_SET = "clean_set"
SERVICE_REMOVE_ALL_PHOTOS = "remove_all_photos"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    manager = FrameSetsManager(hass, entry)
    await manager.async_setup()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = manager
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_register_services(hass)
    async_register_websocket(hass)
    if manager.show_sidebar:
        await async_register_sidebar(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    manager: FrameSetsManager = hass.data[DOMAIN][entry.entry_id]
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        async_unregister_sidebar(hass)
        await manager.async_unload()
        hass.data[DOMAIN].pop(entry.entry_id)
        if not hass.data[DOMAIN]:
            for service in (
                    SERVICE_LOAD_SET,
                    SERVICE_SAVE_MATTES,
                    SERVICE_REFRESH,
                    SERVICE_CONVERT_SET,
                    SERVICE_REMOVE_ALL_PHOTOS,
                ):
                hass.services.async_remove(DOMAIN, service)
    return unloaded


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _manager(hass: HomeAssistant) -> FrameSetsManager:
    managers = hass.data.get(DOMAIN, {})
    if not managers:
        raise HomeAssistantError("Frame Photo Sets is not set up")
    return next(iter(managers.values()))


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_LOAD_SET):
        return

    async def _load_set(call: ServiceCall) -> dict:
        try:
            return await _manager(hass).async_load_set(
                call.data.get("set"), dry_run=call.data.get("dry_run", False)
            )
        except FrameSetsError as err:
            raise HomeAssistantError(str(err)) from err

    async def _save_mattes(call: ServiceCall) -> dict:
        try:
            return await _manager(hass).async_save_mattes(call.data.get("set"))
        except FrameSetsError as err:
            raise HomeAssistantError(str(err)) from err

    async def _clean_set(call: ServiceCall) -> dict:
        try:
            return await _manager(hass).async_clean_set(call.data.get("set"))
        except FrameSetsError as err:
            raise HomeAssistantError(str(err)) from err

    async def _remove_all_photos(call: ServiceCall) -> dict:
        try:
            return await _manager(hass).async_remove_all_photos()
        except FrameSetsError as err:
            raise HomeAssistantError(str(err)) from err

    async def _refresh(call: ServiceCall) -> dict:
        return await _manager(hass).async_refresh_and_sync()

    hass.services.async_register(
        DOMAIN,
        SERVICE_LOAD_SET,
        _load_set,
        schema=vol.Schema(
            {
                vol.Optional("set"): cv.string,
                vol.Optional("dry_run", default=False): cv.boolean,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SAVE_MATTES,
        _save_mattes,
        schema=vol.Schema({vol.Optional("set"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CONVERT_SET,
        _clean_set,
        schema=vol.Schema({vol.Optional("set"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_ALL_PHOTOS,
        _remove_all_photos,
        schema=vol.Schema({}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        _refresh,
        schema=vol.Schema({}),
        supports_response=SupportsResponse.OPTIONAL,
    )
