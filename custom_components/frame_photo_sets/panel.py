"""Frame Sets sidebar panel: registration and websocket commands.

The panel itself is a dependency-free web component in www/, served as a
static file.  It talks to the manager through three websocket commands:

- frame_photo_sets/sidebar_state   current artwork, matte, rotation, options
- frame_photo_sets/set_matte       apply a matte type/colour (+ frame.json)
- frame_photo_sets/rename_photo    rename the artwork's file (+ frame.json)
- frame_photo_sets/set_rotation    start rotation at a frequency/order
- frame_photo_sets/stop_rotation   stop rotation
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN, PANEL_ICON, PANEL_TITLE, PANEL_URL_PATH
from .manager import FrameSetsManager
from .sets import FrameSetsError

_LOGGER = logging.getLogger(__name__)

# Bump with the integration version so browsers fetch fresh panel JS.
_PANEL_JS_VERSION = "0.7.1"
_STATIC_URL = f"/{DOMAIN}"
_PANEL_REGISTERED = f"{DOMAIN}_panel_registered"
_STATIC_REGISTERED = f"{DOMAIN}_static_registered"
_WS_REGISTERED = f"{DOMAIN}_websocket_registered"


def _manager(hass: HomeAssistant) -> FrameSetsManager:
    managers = hass.data.get(DOMAIN, {})
    if not managers:
        raise HomeAssistantError("Frame Photo Sets is not set up")
    return next(iter(managers.values()))


async def async_register_sidebar(hass: HomeAssistant) -> None:
    """Serve the panel JS and add "Frame Sets" to the sidebar."""
    if not hass.data.get(_STATIC_REGISTERED):
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    _STATIC_URL,
                    str(Path(__file__).parent / "www"),
                    cache_headers=False,
                )
            ]
        )
        hass.data[_STATIC_REGISTERED] = True
    if not hass.data.get(_PANEL_REGISTERED):
        await panel_custom.async_register_panel(
            hass,
            webcomponent_name="frame-sets-panel",
            frontend_url_path=PANEL_URL_PATH,
            sidebar_title=PANEL_TITLE,
            sidebar_icon=PANEL_ICON,
            module_url=f"{_STATIC_URL}/frame-sets-panel.js?v={_PANEL_JS_VERSION}",
            embed_iframe=False,
            require_admin=False,
        )
        hass.data[_PANEL_REGISTERED] = True


def async_unregister_sidebar(hass: HomeAssistant) -> None:
    """Remove "Frame Sets" from the sidebar (static files stay served)."""
    if hass.data.pop(_PANEL_REGISTERED, None):
        from homeassistant.components import frontend

        frontend.async_remove_panel(hass, PANEL_URL_PATH)


def async_register_websocket(hass: HomeAssistant) -> None:
    """Register the panel's websocket commands once."""
    if hass.data.get(_WS_REGISTERED):
        return
    hass.data[_WS_REGISTERED] = True

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/sidebar_state",
            vol.Optional("refresh", default=False): bool,
        }
    )
    @websocket_api.async_response
    async def _sidebar_state(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        try:
            result = await _manager(hass).async_sidebar_state(
                refresh=bool(msg.get("refresh"))
            )
        except (FrameSetsError, HomeAssistantError) as err:
            connection.send_error(msg["id"], "frame_sets_error", str(err))
            return
        connection.send_result(msg["id"], result)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_matte",
            vol.Required("content_id"): str,
            vol.Required("matte_type"): str,
            vol.Required("matte_colour"): str,
        }
    )
    @websocket_api.async_response
    async def _set_matte(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        try:
            result = await _manager(hass).async_sidebar_set_matte(
                msg["content_id"], msg["matte_type"], msg["matte_colour"]
            )
        except (FrameSetsError, HomeAssistantError) as err:
            connection.send_error(msg["id"], "frame_sets_error", str(err))
            return
        connection.send_result(msg["id"], result)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/rename_photo",
            vol.Required("content_id"): str,
            vol.Required("filename"): str,
        }
    )
    @websocket_api.async_response
    async def _rename_photo(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        try:
            result = await _manager(hass).async_sidebar_rename(
                msg["content_id"], msg["filename"]
            )
        except (FrameSetsError, HomeAssistantError) as err:
            connection.send_error(msg["id"], "frame_sets_error", str(err))
            return
        connection.send_result(msg["id"], result)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/set_rotation",
            vol.Required("duration"): str,
            vol.Required("shuffle"): bool,
        }
    )
    @websocket_api.async_response
    async def _set_rotation(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        try:
            result = await _manager(hass).async_sidebar_set_rotation(
                msg["duration"], bool(msg["shuffle"])
            )
        except (FrameSetsError, HomeAssistantError) as err:
            connection.send_error(msg["id"], "frame_sets_error", str(err))
            return
        connection.send_result(msg["id"], result)

    @websocket_api.websocket_command(
        {vol.Required("type"): f"{DOMAIN}/stop_rotation"}
    )
    @websocket_api.async_response
    async def _stop_rotation(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        try:
            result = await _manager(hass).async_sidebar_stop_rotation()
        except (FrameSetsError, HomeAssistantError) as err:
            connection.send_error(msg["id"], "frame_sets_error", str(err))
            return
        connection.send_result(msg["id"], result)

    websocket_api.async_register_command(hass, _sidebar_state)
    websocket_api.async_register_command(hass, _set_matte)
    websocket_api.async_register_command(hass, _rename_photo)
    websocket_api.async_register_command(hass, _set_rotation)
    websocket_api.async_register_command(hass, _stop_rotation)
