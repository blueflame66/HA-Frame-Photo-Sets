"""Config flow for Frame Photo Sets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_ADOPT_EXISTING,
    CONF_DEFAULT_MATTE,
    CONF_MEDIA_PLAYER,
    CONF_ROOT_FOLDER,
    CONF_SHOW_SIDEBAR,
    CONF_SLIDESHOW_DURATION,
    CONF_SLIDESHOW_SHUFFLE,
    CONF_THROTTLE,
    DEFAULT_MATTE_ID,
    DEFAULT_ROOT_FOLDER,
    DEFAULT_SHOW_SIDEBAR,
    DEFAULT_SLIDESHOW_DURATION,
    DEFAULT_THROTTLE,
    DOMAIN,
    SLIDESHOW_DURATIONS,
)
from .sets import FrameSetsError, validate_matte


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_MEDIA_PLAYER, default=defaults.get(CONF_MEDIA_PLAYER, "")
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="media_player")
            ),
            vol.Required(
                CONF_ROOT_FOLDER,
                default=defaults.get(CONF_ROOT_FOLDER, DEFAULT_ROOT_FOLDER),
            ): selector.TextSelector(),
            vol.Required(
                CONF_DEFAULT_MATTE,
                default=defaults.get(CONF_DEFAULT_MATTE, DEFAULT_MATTE_ID),
            ): selector.TextSelector(),
            vol.Required(
                CONF_SLIDESHOW_DURATION,
                default=defaults.get(
                    CONF_SLIDESHOW_DURATION, DEFAULT_SLIDESHOW_DURATION
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=SLIDESHOW_DURATIONS, mode=selector.SelectSelectorMode.DROPDOWN
                )
            ),
            vol.Required(
                CONF_SLIDESHOW_SHUFFLE,
                default=defaults.get(CONF_SLIDESHOW_SHUFFLE, True),
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_THROTTLE, default=defaults.get(CONF_THROTTLE, DEFAULT_THROTTLE)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=30, step=0.5, unit_of_measurement="s"
                )
            ),
            vol.Required(
                CONF_ADOPT_EXISTING,
                default=defaults.get(CONF_ADOPT_EXISTING, True),
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_SHOW_SIDEBAR,
                default=defaults.get(CONF_SHOW_SIDEBAR, DEFAULT_SHOW_SIDEBAR),
            ): selector.BooleanSelector(),
        }
    )


async def _async_validate(hass: Any, user_input: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    if hass.states.get(user_input[CONF_MEDIA_PLAYER]) is None:
        errors[CONF_MEDIA_PLAYER] = "entity_not_found"
    root = user_input[CONF_ROOT_FOLDER].strip()
    user_input[CONF_ROOT_FOLDER] = root
    is_dir = await hass.async_add_executor_job(lambda: Path(root).is_dir())
    if not is_dir:
        errors[CONF_ROOT_FOLDER] = "root_not_found"
    try:
        user_input[CONF_DEFAULT_MATTE] = validate_matte(
            user_input[CONF_DEFAULT_MATTE], "configuration"
        )
    except FrameSetsError:
        errors[CONF_DEFAULT_MATTE] = "invalid_matte"
    return errors


class FramePhotoSetsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up Frame Photo Sets (one Frame TV)."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await _async_validate(self.hass, user_input)
            if not errors:
                await self.async_set_unique_id(user_input[CONF_MEDIA_PLAYER])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Frame Photo Sets", data=user_input
                )
        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input or {}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return FramePhotoSetsOptionsFlow(config_entry)


class FramePhotoSetsOptionsFlow(OptionsFlow):
    """Change root folder, default matte, slideshow, and pacing."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await _async_validate(self.hass, user_input)
            if not errors:
                return self.async_create_entry(title="", data=user_input)
        defaults = {**self._config_entry.data, **self._config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(user_input or defaults),
            errors=errors,
        )
