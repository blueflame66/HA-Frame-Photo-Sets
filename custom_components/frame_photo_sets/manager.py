"""Home Assistant glue: talk to SamsungTV Smart, apply the plans from sets.py."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .clean import (
    DEFAULT_AI_INSTRUCTIONS,
    PREVIOUS_DEFAULT_AI_INSTRUCTIONS,
    apply_clean,
    backup_original,
    is_frame_sized,
    is_valid_photo_name,
    sanitize_stem,
)
from .const import (
    CONF_ADOPT_EXISTING,
    CONF_DEFAULT_MATTE,
    CONF_MEDIA_PLAYER,
    CONF_ROOT_FOLDER,
    CONF_SLIDESHOW_DURATION,
    CONF_SHOW_SIDEBAR,
    CONF_SLIDESHOW_SHUFFLE,
    CONF_THROTTLE,
    DEFAULT_MATTE_ID,
    DEFAULT_ROOT_FOLDER,
    DEFAULT_SHOW_SIDEBAR,
    DEFAULT_SLIDESHOW_DURATION,
    DEFAULT_THROTTLE,
    DOMAIN,
    MATTE_COLOURS,
    MATTE_TYPES,
    MY_PHOTOS_CATEGORY,
    SAMSUNG_DOMAIN,
)
from .sidebar import (
    MATTE_COLOUR_RGB,
    ROTATION_DURATIONS,
    classify_sibling,
    fallback_sibling_ids,
    parse_matte_list,
    parse_slideshow,
)
from .sets import (
    FrameSetsError,
    apply_tv_mattes,
    carry_entry,
    dhash_file,
    discover_sets,
    join_matte_id,
    load_manifest,
    match_thumbnails,
    plan_load,
    progress_percent,
    record_plan_results,
    rename_photo,
    save_manifest,
    scan_set,
    split_matte_id,
    sync_manifests,
    update_entry_matte,
    update_set_slideshow,
    unwrap_service_response,
    validate_matte,
    validate_set_name,
)

_LOGGER = logging.getLogger(__name__)
_REFRESH_INTERVAL = timedelta(minutes=5)


class FrameSetsManager:
    """Owns set discovery, loading (diff), and matte save-back for one TV."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []
        self._unsub_refresh: Callable[[], None] | None = None

        self.sets: list[str] = []
        self.selected_set: str | None = None
        self.loaded_set: str | None = None
        self.busy = False
        self.status = "idle"
        self.last_result: dict[str, Any] | None = None
        self.last_error: str | None = None
        # Load/save progress for the progress-bar sensor.  Percent is None
        # until the first real load or save runs.
        self.progress_percent: int | None = None
        self.progress_done = 0
        self.progress_total = 0
        self.progress_phase = "idle"
        self.progress_message = "idle"
        # Device-select overrides for the default matte; None = use config.
        self._default_matte_type: str | None = None
        self._default_matte_colour: str | None = None
        self._ai_task_entity: str | None = None
        self._ai_instructions: str | None = None
        # Cached art_get_matte_list answer.
        self._matte_types: list[str] | None = None
        self._matte_colours: list[dict[str, Any]] | None = None

    # -- configuration -----------------------------------------------------
    @property
    def _config(self) -> dict[str, Any]:
        return {**self.entry.data, **self.entry.options}

    @property
    def media_player(self) -> str:
        return self._config.get(CONF_MEDIA_PLAYER, "")

    @property
    def root_folder(self) -> str:
        return self._config.get(CONF_ROOT_FOLDER, DEFAULT_ROOT_FOLDER)

    @property
    def show_sidebar(self) -> bool:
        return bool(self._config.get(CONF_SHOW_SIDEBAR, DEFAULT_SHOW_SIDEBAR))

    @property
    def _configured_default_matte(self) -> tuple[str, str]:
        return split_matte_id(
            self._config.get(CONF_DEFAULT_MATTE, DEFAULT_MATTE_ID)
        )

    @property
    def default_matte_type(self) -> str:
        return self._default_matte_type or self._configured_default_matte[0]

    @property
    def default_matte_colour(self) -> str:
        return self._default_matte_colour or self._configured_default_matte[1]

    @property
    def default_matte_id(self) -> str:
        """Matte for uploaded photos with no frame.json entry of their own.

        A photo's own frame.json matte always wins; then the set's
        frame.json default; this device default is the final fallback.
        """
        return join_matte_id(self.default_matte_type, self.default_matte_colour)

    async def async_set_default_matte_type(self, matte_type: str) -> None:
        if matte_type not in MATTE_TYPES:
            raise HomeAssistantError(f"Unknown matte type: {matte_type}")
        self._default_matte_type = matte_type
        await self._async_persist()
        self._notify()

    async def async_set_default_matte_colour(self, colour: str) -> None:
        if colour not in MATTE_COLOURS:
            raise HomeAssistantError(f"Unknown matte colour: {colour}")
        self._default_matte_colour = colour
        await self._async_persist()
        self._notify()

    @property
    def ai_task_options(self) -> list[str]:
        return sorted(
            state.entity_id
            for state in self.hass.states.async_all("ai_task")
        )

    @property
    def ai_task_entity(self) -> str | None:
        if self._ai_task_entity in self.ai_task_options:
            return self._ai_task_entity
        options = self.ai_task_options
        return options[0] if options else None

    async def async_set_ai_task_entity(self, entity_id: str) -> None:
        if entity_id not in self.ai_task_options:
            raise HomeAssistantError(f"Unknown AI task: {entity_id}")
        self._ai_task_entity = entity_id
        await self._async_persist()
        self._notify()

    @property
    def ai_instructions(self) -> str:
        return self._ai_instructions or DEFAULT_AI_INSTRUCTIONS

    async def async_set_ai_instructions(self, value: str) -> None:
        text = str(value or "").strip()
        if not text:
            raise HomeAssistantError("AI naming instructions may not be empty")
        self._ai_instructions = text
        await self._async_persist()
        self._notify()

    # -- lifecycle ----------------------------------------------------------
    async def async_setup(self) -> None:
        stored = await self._store.async_load() or {}
        self.selected_set = stored.get("selected_set")
        self.loaded_set = stored.get("loaded_set")
        self.last_result = stored.get("last_result")
        if stored.get("default_matte_type") in MATTE_TYPES:
            self._default_matte_type = stored["default_matte_type"]
        if stored.get("default_matte_colour") in MATTE_COLOURS:
            self._default_matte_colour = stored["default_matte_colour"]
        if stored.get("ai_task_entity"):
            self._ai_task_entity = stored["ai_task_entity"]
        if stored.get("ai_instructions") not in (
            None,
            "",
            PREVIOUS_DEFAULT_AI_INSTRUCTIONS,
        ):
            self._ai_instructions = stored["ai_instructions"]
        await self.async_refresh()
        self._unsub_refresh = async_track_time_interval(
            self.hass, self._async_periodic_refresh, _REFRESH_INTERVAL
        )

    async def async_unload(self) -> None:
        if self._unsub_refresh is not None:
            self._unsub_refresh()
            self._unsub_refresh = None

    async def _async_periodic_refresh(self, _now: Any) -> None:
        if not self.busy:
            await self.async_refresh()

    async def _async_persist(self) -> None:
        await self._store.async_save(
            {
                "selected_set": self.selected_set,
                "loaded_set": self.loaded_set,
                "last_result": self.last_result,
                "default_matte_type": self._default_matte_type,
                "default_matte_colour": self._default_matte_colour,
                "ai_task_entity": self._ai_task_entity,
                "ai_instructions": self._ai_instructions,
            }
        )

    # -- entity plumbing ------------------------------------------------------
    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        @callback
        def _remove() -> None:
            self._listeners.remove(listener)

        return _remove

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def _set_status(self, status: str, error: str | None = None) -> None:
        self.status = status
        self.last_error = error
        self._notify()

    def _set_progress(
        self, phase: str, message: str, *, done: int | None = None,
        total: int | None = None,
    ) -> None:
        """Update the progress-bar sensor and the status text together."""
        if done is not None:
            self.progress_done = done
        if total is not None:
            self.progress_total = total
        self.progress_phase = phase
        self.progress_message = message
        self.progress_percent = progress_percent(
            self.progress_done, self.progress_total
        )
        self.status = message
        self._notify()

    def _advance_progress(self, phase: str, message: str) -> None:
        self._set_progress(
            phase, message,
            done=min(self.progress_done + 1, self.progress_total),
        )

    async def async_select_set(self, set_name: str) -> None:
        self.selected_set = validate_set_name(set_name)
        await self._async_persist()
        self._notify()

    async def async_refresh(self) -> list[str]:
        """Rescan the root folder for sets.  No frame.json is touched.

        This is the periodic/setup refresh; the Refresh photo sets button
        and service use async_refresh_and_sync instead.
        """
        sets = await self.hass.async_add_executor_job(
            discover_sets, self.root_folder
        )
        if sets != self.sets:
            self.sets = sets
            self._notify()
        return self.sets

    async def async_refresh_and_sync(self) -> dict[str, Any]:
        """Refresh the set list, then reconcile every frame.json.

        New files (no entry under their filename in their own set's
        frame.json) inherit the entry under that filename from another
        set's frame.json when one exists; entries for files no longer
        in their folder are then pruned.  Filename matching only here;
        photo identity elsewhere remains the contents hash.  See
        sets.sync_manifests for the exact rules.
        """
        async with self._lock:
            self.busy = True
            self._set_progress(
                "refreshing", "refreshing photo sets", done=0, total=1
            )
            try:
                sets = await self.async_refresh()
                self._set_progress(
                    "refreshing",
                    f"checking frame.json in {len(sets)} set(s)",
                )
                outcome = await self.hass.async_add_executor_job(
                    sync_manifests, self.root_folder, sets
                )
                result = {
                    "success": not outcome["failed"],
                    **outcome,
                    "finished_at": dt_util.now().isoformat(),
                }
                self.last_result = result
                await self._async_persist()
                summary = (
                    f"{len(outcome['copied'])} entr"
                    f"{'y' if len(outcome['copied']) == 1 else 'ies'} copied in, "
                    f"{len(outcome['pruned'])} pruned"
                )
                if outcome["failed"]:
                    self._set_progress(
                        "error",
                        f"refresh finished with "
                        f"{len(outcome['failed'])} failure(s): {summary}",
                        done=1,
                    )
                    self._set_status(
                        "error",
                        f"{len(outcome['failed'])} set(s) could not be "
                        "checked; see the Frame Photo Sets status sensor",
                    )
                else:
                    self._set_progress(
                        "done", f"refreshed photo sets: {summary}", done=1
                    )
                    self._set_status("idle")
                return result
            except (FrameSetsError, HomeAssistantError) as err:
                self._set_progress("error", f"refresh failed: {err}")
                self._set_status("error", str(err))
                raise HomeAssistantError(str(err)) from err
            finally:
                self.busy = False
                self._notify()

    # -- Frame Sets sidebar ---------------------------------------------------
    def _samsung_siblings(self) -> dict[str, str]:
        """SamsungTV Smart sibling entities for the configured Frame.

        Resolved through the entity registry (same config entry as the
        media_player), with an entity-id guess as fallback.  Only
        entities that currently exist in the state machine are returned.
        """
        siblings: dict[str, str] = {}
        registry = er.async_get(self.hass)
        media_entry = registry.async_get(self.media_player)
        if media_entry is not None and media_entry.config_entry_id:
            for entry in registry.entities.values():
                if entry.config_entry_id != media_entry.config_entry_id:
                    continue
                if entry.platform != SAMSUNG_DOMAIN:
                    continue
                role = classify_sibling(entry.unique_id, entry.domain)
                if role:
                    siblings[role] = entry.entity_id
        for role, entity_id in fallback_sibling_ids(self.media_player).items():
            siblings.setdefault(role, entity_id)
        return {
            role: entity_id
            for role, entity_id in siblings.items()
            if self.hass.states.get(entity_id) is not None
        }

    async def _async_matte_list(self) -> None:
        """Fetch and cache the TV's matte types and colours."""
        if self._matte_types is not None:
            return
        try:
            result = await self._async_tv_call("art_get_matte_list", {})
            types, colours = parse_matte_list(result)
            if types:
                self._matte_types = types
            if colours:
                self._matte_colours = colours
        except (FrameSetsError, HomeAssistantError) as err:
            _LOGGER.debug("Sidebar: matte list unavailable: %s", err)

    def _find_artwork_in_sets(
        self, content_id: str
    ) -> dict[str, str] | None:
        """Which set/filename a content id belongs to, loaded set first."""
        root = Path(self.root_folder)
        ordered = ([self.loaded_set] if self.loaded_set else []) + [
            name for name in self.sets if name != self.loaded_set
        ]
        for name in ordered:
            try:
                manifest = load_manifest(root / name)
            except FrameSetsError:
                continue
            for filename, entry in manifest.get("photos", {}).items():
                if str(entry.get("content_id") or "") == content_id:
                    return {"set": name, "filename": filename}
        return None

    def _rotation_defaults(self) -> tuple[str, bool]:
        """Rotation duration/shuffle a load of the loaded set would apply."""
        duration = self._config.get(
            CONF_SLIDESHOW_DURATION, DEFAULT_SLIDESHOW_DURATION
        )
        shuffle = self._config.get(CONF_SLIDESHOW_SHUFFLE, True)
        if self.loaded_set:
            try:
                manifest = load_manifest(Path(self.root_folder) / self.loaded_set)
                slideshow = manifest.get("slideshow") or {}
                duration = slideshow.get("duration", duration)
                shuffle = slideshow.get("shuffle", shuffle)
            except FrameSetsError:
                pass
        if str(duration).lower() == "off" or duration not in [
            preset for preset, _ in ROTATION_DURATIONS
        ]:
            duration = DEFAULT_SLIDESHOW_DURATION
        return str(duration), bool(shuffle)

    async def async_sidebar_state(
        self, *, refresh: bool = False
    ) -> dict[str, Any]:
        """Everything the Frame Sets panel shows, in one payload.

        With refresh, the current artwork and matte list are read from
        the TV (SamsungTV Smart services).  Without it, the Frame Art
        sensor's published current artwork and slideshow status are
        used, so the panel can poll without adding TV traffic.
        """
        siblings = self._samsung_siblings()
        sensor = self.hass.states.get(siblings.get("frame_art_sensor", ""))
        media = self.hass.states.get(self.media_player)
        art_mode = None
        if media is not None:
            art_mode = media.attributes.get("art_mode_status")
        if sensor is not None and sensor.state in ("on", "off"):
            art_mode = sensor.state

        current: dict[str, Any] = {}
        error: str | None = None
        if refresh:
            await self._async_matte_list()
            try:
                result = await self._async_tv_call("art_get_current", {})
                current = result.get("current") or {}
            except (FrameSetsError, HomeAssistantError) as err:
                error = str(err)
        if not current and sensor is not None:
            attrs = sensor.attributes
            if attrs.get("current_content_id"):
                current = {
                    "content_id": attrs.get("current_content_id"),
                    "matte_id": attrs.get("current_matte_id"),
                    "category_id": attrs.get("current_category_id"),
                    "content_type": attrs.get("current_content_type"),
                }
        if refresh and not current and error is None:
            error = "The TV did not report a current artwork"

        content_id = str(current.get("content_id") or "") or None
        matte_id = str(current.get("matte_id") or "").lower() or None
        matte_type, matte_colour = split_matte_id(matte_id)
        if matte_id is None:
            matte_type, matte_colour = None, None

        image_url = None
        camera = self.hass.states.get(siblings.get("artwork_camera", ""))
        if camera is not None:
            image_url = camera.attributes.get("entity_picture")
        if not image_url and sensor is not None:
            image_url = sensor.attributes.get("current_thumbnail_url")
        if not image_url and media is not None:
            image_url = media.attributes.get("entity_picture")

        known = None
        if content_id:
            known = await self.hass.async_add_executor_job(
                self._find_artwork_in_sets, content_id
            )

        rotation = parse_slideshow(
            sensor.attributes.get("slideshow_status") if sensor else None,
            sensor.attributes.get("slideshow_type") if sensor else None,
            sensor.attributes.get("slideshow_category_id") if sensor else None,
        )
        default_duration, default_shuffle = await self.hass.async_add_executor_job(
            self._rotation_defaults
        )
        rotation["options"] = [preset for preset, _ in ROTATION_DURATIONS]
        rotation["default_duration"] = default_duration
        rotation["default_shuffle"] = default_shuffle

        matte_colours = self._matte_colours or [
            {"id": colour, "rgb": list(MATTE_COLOUR_RGB.get(colour, ()))}
            for colour in MATTE_COLOURS
        ]
        return {
            "media_player": self.media_player,
            "art_mode": art_mode,
            "loaded_set": self.loaded_set,
            "selected_set": self.selected_set,
            "current": {
                "content_id": content_id,
                "matte_id": matte_id,
                "matte_type": matte_type,
                "matte_colour": matte_colour,
                "portrait_matte_id": current.get("portrait_matte_id"),
                "category_id": current.get("category_id"),
                "content_type": current.get("content_type"),
                "image_url": image_url,
                "set": known["set"] if known else None,
                "filename": known["filename"] if known else None,
            },
            "matte_types": self._matte_types or list(MATTE_TYPES),
            "matte_colours": matte_colours,
            "rotation": rotation,
            "error": error,
        }

    async def _async_sidebar_current(
        self, content_id: str
    ) -> dict[str, Any]:
        """Fresh panel state, refusing if the artwork has moved on."""
        state = await self.async_sidebar_state(refresh=True)
        current = state["current"]
        if not current["content_id"]:
            raise HomeAssistantError(
                "No current artwork on the Frame; is Art Mode on?"
            )
        if current["content_id"] != content_id:
            raise HomeAssistantError(
                "The artwork changed on the Frame (rotation?); "
                "the panel has been refreshed"
            )
        return state

    async def _async_reselect(
        self, content_id: str, category_id: Any
    ) -> None:
        """Re-display an artwork so a matte change shows at once."""
        data: dict[str, Any] = {
            "content_id": content_id,
            "show": True,
            "wake": False,
        }
        if category_id:
            data["category_id"] = category_id
        await self._async_tv_call("art_select_image", data)

    async def async_sidebar_set_matte(
        self, content_id: str, matte_type: str, matte_colour: str
    ) -> dict[str, Any]:
        """Apply a matte type/colour and record it in frame.json at once.

        Prefers SamsungTV Smart's own matte select entities: they apply
        the matte and re-display the artwork (change_matte alone leaves
        the old frame on screen on 2024 Frames).  Falls back to the
        art_change_matte service plus a re-select.  Once the TV has the
        new matte, the photoset's frame.json entry is updated
        immediately, so the next load keeps it.
        """
        matte_type = str(matte_type or "").lower()
        matte_colour = str(matte_colour or "").lower()
        if matte_type not in (self._matte_types or MATTE_TYPES):
            raise HomeAssistantError(f"Unknown matte type: {matte_type}")
        valid_colours = (
            [colour["id"] for colour in self._matte_colours]
            if self._matte_colours
            else MATTE_COLOURS
        )
        if matte_type != "none" and matte_colour not in valid_colours:
            raise HomeAssistantError(f"Unknown matte colour: {matte_colour}")

        state = await self._async_sidebar_current(content_id)
        current = state["current"]

        siblings = self._samsung_siblings()
        type_select = siblings.get("matte_type_select")
        colour_select = siblings.get("matte_colour_select")
        if type_select and (matte_type == "none" or colour_select):
            if current["matte_type"] != matte_type:
                await self.hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": type_select, "option": matte_type},
                    blocking=True,
                )
            if matte_type != "none" and current["matte_colour"] != matte_colour:
                await self.hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": colour_select, "option": matte_colour},
                    blocking=True,
                )
        else:
            matte_id = join_matte_id(matte_type, matte_colour)
            await self._async_tv_call(
                "art_change_matte",
                {"content_id": content_id, "matte_id": matte_id, "wake": True},
            )
            if state["art_mode"] == "on":
                await asyncio.sleep(1)
                await self._async_reselect(content_id, current.get("category_id"))

        state = await self.async_sidebar_state(refresh=True)
        state["json_updated"] = False
        known_set = current.get("set")
        known_filename = current.get("filename")
        if known_set and known_filename:
            new_matte_id = join_matte_id(matte_type, matte_colour)
            portrait = state["current"].get("portrait_matte_id")
            try:
                state["json_updated"] = await self.hass.async_add_executor_job(
                    update_entry_matte,
                    self.root_folder,
                    known_set,
                    known_filename,
                    new_matte_id,
                    portrait,
                )
            except (FrameSetsError, OSError) as err:
                raise HomeAssistantError(
                    f"Matte applied on the TV, but updating frame.json in "
                    f"{known_set} failed: {err}"
                ) from err
            state["json_set"] = known_set
        return state

    async def async_sidebar_rename(
        self, content_id: str, new_filename: str
    ) -> dict[str, Any]:
        """Rename the current artwork's file and its frame.json entry."""
        state = await self._async_sidebar_current(content_id)
        current = state["current"]
        if not current.get("set") or not current.get("filename"):
            raise HomeAssistantError(
                "The current artwork is not in any photoset, "
                "so there is no file to rename"
            )
        result = await self.hass.async_add_executor_job(
            rename_photo,
            self.root_folder,
            current["set"],
            current["filename"],
            new_filename,
        )
        state = await self.async_sidebar_state(refresh=True)
        state["json_updated"] = True
        state["json_set"] = result["set"]
        return state

    async def async_sidebar_set_rotation(
        self, duration: str, shuffle: bool
    ) -> dict[str, Any]:
        """Start rotation of My Photos at a frequency, shuffled or in order.

        Recorded in the loaded set's frame.json, so the next load of
        the set re-applies the same rotation.
        """
        if duration not in [preset for preset, _ in ROTATION_DURATIONS]:
            raise HomeAssistantError(f"Unknown rotation frequency: {duration}")
        await self._async_tv_call(
            "art_set_slideshow",
            {
                "duration": duration,
                "shuffle": bool(shuffle),
                "category_id": 2,
                "wake": True,
            },
        )
        if self.loaded_set:
            await self.hass.async_add_executor_job(
                update_set_slideshow,
                self.root_folder,
                self.loaded_set,
                duration,
                bool(shuffle),
            )
        return await self.async_sidebar_state(refresh=True)

    async def async_sidebar_stop_rotation(self) -> dict[str, Any]:
        """Stop rotation, and record it stopped in the loaded set.

        wake is off: stopping rotation must not pull the TV out of
        whatever it is showing.  If Art Mode is off the TV is left
        alone and rotation is already not running.
        """
        _, shuffle = await self.hass.async_add_executor_job(
            self._rotation_defaults
        )
        await self._async_tv_call(
            "art_set_slideshow",
            {
                "duration": "off",
                "shuffle": shuffle,
                "category_id": 2,
                "wake": False,
            },
        )
        # Recorded even if the TV was left alone (Art Mode off), so the
        # next load of the set does not restart rotation.
        if self.loaded_set:
            await self.hass.async_add_executor_job(
                update_set_slideshow,
                self.root_folder,
                self.loaded_set,
                "off",
                shuffle,
            )
        return await self.async_sidebar_state(refresh=True)

    # -- SamsungTV Smart service calls ---------------------------------------
    async def _async_tv_call(self, service: str, data: dict[str, Any]) -> dict[str, Any]:
        if not self.hass.services.has_service(SAMSUNG_DOMAIN, service):
            raise FrameSetsError(
                f"{SAMSUNG_DOMAIN}.{service} is not available; is the "
                "SamsungTV Smart integration installed and loaded?"
            )
        response = await self.hass.services.async_call(
            SAMSUNG_DOMAIN,
            service,
            {"entity_id": self.media_player, **data},
            blocking=True,
            return_response=True,
        )
        result = unwrap_service_response(response, self.media_player)
        if result.get("error"):
            raise FrameSetsError(f"{service} failed: {result['error']}")
        return result

    async def _async_tv_artwork(self) -> list[dict[str, Any]]:
        result = await self._async_tv_call(
            "art_available", {"category_id": MY_PHOTOS_CATEGORY}
        )
        artwork = result.get("artwork")
        if not isinstance(artwork, list):
            raise FrameSetsError(
                "art_available returned no artwork list; the TV may be "
                "unreachable or not in a state where Art Mode answers"
            )
        return artwork

    # -- filesystem helpers (executor) ----------------------------------------
    def _load_all_manifests(
        self, target_set: str
    ) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        root = Path(self.root_folder)
        manifest = load_manifest(root / target_set)
        others: dict[str, dict[str, Any]] = {}
        for name in discover_sets(root):
            if name == target_set:
                continue
            try:
                others[name] = load_manifest(root / name)
            except FrameSetsError as err:
                _LOGGER.warning("Ignoring unreadable manifest for %s: %s", name, err)
        return manifest, others

    def _thumbnail_hashes(self, content_ids: list[str]) -> dict[str, int | None]:
        """dHash the SamsungTV Smart thumbnails for the given content ids."""
        base = (
            Path(self.hass.config.config_dir)
            / ".storage"
            / SAMSUNG_DOMAIN
            / "frame_art"
        )
        hashes: dict[str, int | None] = {}
        if not base.is_dir():
            return hashes
        for content_id in content_ids:
            for candidate in base.glob(f"*/personal/{content_id}.jpg"):
                hashes[content_id] = dhash_file(candidate)
                break
        return hashes

    async def _async_plan(
        self, set_name: str, tv_artwork: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Scan the set, load manifests, and build the diff plan."""
        photos, manifest, others = await self.hass.async_add_executor_job(
            self._scan_and_load, set_name
        )
        if not photos:
            raise FrameSetsError(
                f"Photo set '{set_name}' contains no images; refusing to "
                "touch the Frame (an empty folder may mean a share is down)"
            )
        validate_matte(self.default_matte_id, "configuration")
        plan = plan_load(
            photos=photos,
            manifest=manifest,
            other_manifests=others,
            tv_artwork=tv_artwork,
            default_matte_id=self.default_matte_id,
        )

        if plan["upload"] and self._config.get(CONF_ADOPT_EXISTING, True):
            claimed = {
                item["content_id"] for item in plan["photos"] if item["content_id"]
            }
            unclaimed_tv = [
                str(item["content_id"])
                for item in tv_artwork
                if item.get("content_id")
                and str(item["content_id"]) not in claimed
            ]
            upload_photos = [
                item for item in plan["photos"] if item["action"] == "upload"
            ]
            if unclaimed_tv and upload_photos:
                matches = await self.hass.async_add_executor_job(
                    self._match_existing, upload_photos, unclaimed_tv
                )
                if matches:
                    plan = plan_load(
                        photos=photos,
                        manifest=manifest,
                        other_manifests=others,
                        tv_artwork=tv_artwork,
                        default_matte_id=self.default_matte_id,
                        thumbnail_matches=matches,
                    )
        return plan, manifest

    def _scan_and_load(
        self, set_name: str
    ) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, dict[str, Any]]]:
        photos = scan_set(self.root_folder, set_name)
        manifest, others = self._load_all_manifests(set_name)
        return photos, manifest, others

    def _match_existing(
        self, upload_photos: list[dict[str, Any]], tv_content_ids: list[str]
    ) -> dict[str, str]:
        photo_hashes = {
            item["filename"]: dhash_file(item["path"]) for item in upload_photos
        }
        thumbnail_hashes = self._thumbnail_hashes(tv_content_ids)
        if not thumbnail_hashes:
            return {}
        return match_thumbnails(photo_hashes, thumbnail_hashes)


    # -- clean photos -----------------------------------------------------------
    async def _async_ai_name(self, src: Path) -> str:
        """Ask the selected AI task to name one picture; return a stem."""
        entity_id = self.ai_task_entity
        if not entity_id:
            raise FrameSetsError(
                "No AI task entity is available; add an AI Task "
                "integration (such as Google AI or OpenAI) first"
            )
        if not self.hass.services.has_service("ai_task", "generate_data"):
            raise FrameSetsError("ai_task.generate_data is not available")
        # Local media source id for a file under /media.
        try:
            relative = src.resolve().relative_to(Path("/media").resolve())
            media_id = f"media-source://media_source/local/{relative.as_posix()}"
        except ValueError as err:
            raise FrameSetsError(
                f"{src} is not under /media, so it cannot be sent to the AI task"
            ) from err
        response = await self.hass.services.async_call(
            "ai_task",
            "generate_data",
            {
                "task_name": f"Name photo {src.name}",
                "instructions": self.ai_instructions,
                "entity_id": entity_id,
                "structure": {
                    "filename": {
                        "selector": {"text": {}},
                        "description": (
                            "Filename without extension: 'Art - <artist> - "
                            "<title>' or 'Photo - <short description>'"
                        ),
                        "required": True,
                    }
                },
                "attachments": [
                    {
                        "media_content_id": media_id,
                        "media_content_type": "image/jpeg",
                    }
                ],
            },
            blocking=True,
            return_response=True,
        )
        data = (response or {}).get("data", response)
        raw = data.get("filename") if isinstance(data, dict) else data
        stem = sanitize_stem(str(raw or ""))
        if not stem:
            raise FrameSetsError(f"AI task returned no usable name for {src.name}")
        if not is_valid_photo_name(stem):
            stem = f"Photo - {stem}"
        return stem

    async def async_clean_set(self, set_name: str | None = None) -> dict[str, Any]:
        """Clean every picture in the selected set, in place.

        Two checks per picture: the filename follows 'Art - <artist> -
        <title>' or 'Photo - <description>' (otherwise the AI task names
        it from the image), and the picture is exactly 3840x2160
        (otherwise it is converted, frame_convert style).  Before either
        treatment the original file is copied to an 'originals'
        subdirectory, which uploads and frame.json never look inside.
        Renames move the frame.json entry to the new name.
        """
        target = validate_set_name(set_name or self.selected_set or "")
        async with self._lock:
            self.busy = True
            self._set_progress(
                "cleaning", f"cleaning photos in {target}", done=0, total=0
            )
            try:
                folder = Path(self.root_folder) / target
                photos = await self.hass.async_add_executor_job(
                    self._list_set_images, folder
                )
                if not photos:
                    raise FrameSetsError(
                        f"No pictures found in {folder}; nothing to clean"
                    )
                manifest = await self.hass.async_add_executor_job(
                    load_manifest, folder
                )
                cleaned: list[dict[str, Any]] = []
                unchanged: list[str] = []
                failed: list[dict[str, str]] = []
                self._set_progress(
                    "cleaning",
                    f"cleaning {len(photos)} picture(s) in {target}",
                    done=0, total=len(photos),
                )
                for index, src in enumerate(photos):
                    self._set_progress(
                        "cleaning",
                        f"checking {src.name} ({index + 1}/{len(photos)})",
                    )
                    try:
                        name_ok = is_valid_photo_name(src.name)
                        ready = await self.hass.async_add_executor_job(
                            is_frame_sized, src
                        )
                        if name_ok and ready:
                            unchanged.append(src.name)
                        else:
                            if name_ok:
                                stem = src.stem
                            else:
                                self._set_progress(
                                    "cleaning",
                                    f"asking AI to name {src.name} "
                                    f"({index + 1}/{len(photos)})",
                                )
                                stem = await self._async_ai_name(src)
                            new_filename = stem + (".jpg" if not ready else src.suffix)
                            await self.hass.async_add_executor_job(
                                backup_original, src, folder / "originals"
                            )
                            final = await self.hass.async_add_executor_job(
                                apply_clean, src, new_filename, not ready
                            )
                            carry_entry(
                                manifest, src.name, final.name,
                                converted=not ready,
                            )
                            cleaned.append(
                                {
                                    "from": src.name,
                                    "to": final.name,
                                    "renamed": final.name != src.name,
                                    "converted": not ready,
                                }
                            )
                    except Exception as err:  # noqa: BLE001 - report per file
                        _LOGGER.warning(
                            "Clean photos: could not clean %s: %s", src.name, err
                        )
                        failed.append({"filename": src.name, "error": str(err)})
                    self._advance_progress(
                        "cleaning", f"cleaned {index + 1}/{len(photos)} in {target}"
                    )
                await self.hass.async_add_executor_job(
                    save_manifest, folder, manifest
                )
                result = {
                    "success": not failed,
                    "set": target,
                    "cleaned": cleaned,
                    "unchanged": unchanged,
                    "failed": failed,
                    "finished_at": dt_util.now().isoformat(),
                }
                self.last_result = result
                await self._async_persist()
                if failed:
                    self._set_progress(
                        "error",
                        f"cleaning {target} finished with {len(failed)} failure(s)",
                    )
                    self._set_status(
                        "error", f"{len(failed)} picture(s) could not be cleaned"
                    )
                else:
                    self._set_progress(
                        "done",
                        f"cleaned {target}: {len(cleaned)} changed, "
                        f"{len(unchanged)} already clean",
                        done=len(photos), total=len(photos),
                    )
                    self._set_status("idle")
                return result
            except (FrameSetsError, HomeAssistantError) as err:
                self._set_progress("error", f"cleaning {target} failed: {err}")
                self._set_status("error", str(err))
                raise HomeAssistantError(str(err)) from err
            finally:
                self.busy = False
                self._notify()

    @staticmethod
    def _list_set_images(folder: Path) -> list[Path]:
        from .sets import IMAGE_EXTENSIONS

        if not folder.is_dir():
            raise FrameSetsError(f"Photo set folder does not exist: {folder}")
        return [
            entry
            for entry in sorted(folder.iterdir(), key=lambda p: p.name.casefold())
            if entry.is_file()
            and not entry.name.startswith(".")
            and entry.suffix.lower() in IMAGE_EXTENSIONS
        ]

    # -- save mattes ------------------------------------------------------------
    async def async_save_mattes(self, set_name: str | None = None) -> dict[str, Any]:
        target = validate_set_name(set_name or self.loaded_set or self.selected_set or "")
        async with self._lock:
            return await self._async_save_mattes_locked(target)

    async def _async_save_mattes_locked(self, set_name: str) -> dict[str, Any]:
        self.busy = True
        self._set_progress(
            "saving", f"saving mattes for {set_name}", done=0, total=1
        )
        try:
            tv_artwork = await self._async_tv_artwork()
            plan, manifest = await self._async_plan(set_name, tv_artwork)
            # Adopt mappings for photos recognised on the TV, then fold the
            # TV's mattes into the manifest.  Directory mattes are NOT
            # applied here; this direction is TV -> folder only.
            record_plan_results(manifest, plan["photos"], {})
            counts = apply_tv_mattes(manifest, tv_artwork)
            await self.hass.async_add_executor_job(
                save_manifest, Path(self.root_folder) / set_name, manifest
            )
            result = {
                "success": True,
                "set": set_name,
                "saved_at": dt_util.now().isoformat(),
                **counts,
            }
            self.last_result = result
            await self._async_persist()
            self._set_progress("done", f"mattes saved for {set_name}", done=1)
            self.status = "idle"
            self._notify()
            return result
        except (FrameSetsError, HomeAssistantError) as err:
            self._set_progress("error", f"saving mattes failed: {err}")
            self._set_status("error", str(err))
            raise HomeAssistantError(str(err)) from err
        finally:
            self.busy = False
            self._notify()


    # -- remove everything ------------------------------------------------------
    async def async_remove_all_photos(self) -> dict[str, Any]:
        """Delete every My Photos picture from the Frame.

        Art Store content is never touched.  Set folders and their
        frame.json manifests are left alone, so loading a set afterwards
        re-uploads its photos with their saved mattes.
        """
        async with self._lock:
            self.busy = True
            self._set_progress(
                "deleting", "removing all photos from the Frame", done=0, total=0
            )
            try:
                artwork = await self._async_tv_artwork()
                content_ids = [
                    str(item["content_id"])
                    for item in artwork
                    if item.get("content_id")
                ]
                removed: list[str] = []
                failed: list[dict[str, str]] = []
                self._set_progress(
                    "deleting",
                    f"removing {len(content_ids)} photo(s) from the Frame",
                    done=0, total=len(content_ids) + 1,
                )
                for index, content_id in enumerate(content_ids):
                    self._set_progress(
                        "deleting",
                        f"deleting {content_id} from the Frame "
                        f"({index + 1}/{len(content_ids)})",
                    )
                    try:
                        await self._async_tv_call(
                            "art_delete", {"content_id": content_id}
                        )
                        removed.append(content_id)
                    except (FrameSetsError, HomeAssistantError) as err:
                        failed.append(
                            {"filename": content_id, "error": str(err)}
                        )
                    self._advance_progress(
                        "deleting",
                        f"removed {index + 1}/{len(content_ids)}",
                    )
                remaining = [
                    str(item["content_id"])
                    for item in await self._async_tv_artwork()
                    if item.get("content_id")
                ]
                self._advance_progress("verifying", "verified the Frame")
                result = {
                    "success": not failed and not remaining,
                    "removed": removed,
                    "failed": failed,
                    "remaining": remaining,
                    "finished_at": dt_util.now().isoformat(),
                }
                self.last_result = result
                if not remaining:
                    self.loaded_set = None
                await self._async_persist()
                if result["success"]:
                    self._set_progress(
                        "done",
                        f"removed all {len(removed)} photo(s) from the Frame",
                        done=len(content_ids) + 1, total=len(content_ids) + 1,
                    )
                    self._set_status("idle")
                else:
                    self._set_progress(
                        "error",
                        f"{len(remaining)} photo(s) still on the Frame",
                    )
                    self._set_status(
                        "error", f"{len(remaining)} photo(s) could not be removed"
                    )
                return result
            except (FrameSetsError, HomeAssistantError) as err:
                self._set_progress("error", f"removing photos failed: {err}")
                self._set_status("error", str(err))
                raise HomeAssistantError(str(err)) from err
            finally:
                self.busy = False
                self._notify()

    # -- load a set ---------------------------------------------------------------
    async def async_load_set(
        self, set_name: str | None = None, *, dry_run: bool = False
    ) -> dict[str, Any]:
        target = validate_set_name(set_name or self.selected_set or "")
        async with self._lock:
            return await self._async_load_set_locked(target, dry_run=dry_run)

    async def _async_load_set_locked(
        self, set_name: str, *, dry_run: bool
    ) -> dict[str, Any]:
        self.busy = True
        if dry_run:
            self._set_status(f"planning {set_name}")
        else:
            self._set_progress(
                "planning", f"loading {set_name}: checking the Frame",
                done=0, total=0,
            )
        try:
            tv_artwork = await self._async_tv_artwork()
            plan, manifest = await self._async_plan(set_name, tv_artwork)

            summary: dict[str, Any] = {
                "success": True,
                "dry_run": dry_run,
                "set": set_name,
                "keep": plan["keep"],
                "upload": plan["upload"],
                "adopted": plan["adopted"],
                "matte_updates": plan["matte_updates"],
                "delete": plan["delete"],
                "failed": [],
            }
            if dry_run:
                self._set_status("idle")
                return summary

            switching = bool(self.loaded_set and self.loaded_set != set_name)
            total_steps = (
                len(plan["upload"])
                + len(plan["matte_updates"])
                + len(plan["delete"])
                + 1  # final verify against the TV
                + (1 if switching else 0)  # saving outgoing mattes
            )
            self._set_progress(
                "loading",
                f"loading {set_name}: {len(plan['keep'])} keep, "
                f"{len(plan['upload'])} upload, {len(plan['delete'])} delete",
                done=0,
                total=total_steps,
            )

            # Switching sets: capture the outgoing set's mattes from the TV
            # before this set's mattes overwrite any shared photos.
            if switching:
                self._set_progress(
                    "saving", f"saving mattes for {self.loaded_set}"
                )
                await self._async_save_outgoing(tv_artwork)
                self._advance_progress(
                    "loading", f"loading {set_name}"
                )

            content_ids: dict[str, str] = {}
            failures: list[dict[str, str]] = []
            throttle = float(self._config.get(CONF_THROTTLE, DEFAULT_THROTTLE))

            uploads = [p for p in plan["photos"] if p["action"] == "upload"]
            for index, item in enumerate(uploads):
                if index and throttle > 0:
                    await asyncio.sleep(throttle)
                self._set_progress(
                    "uploading",
                    f"uploading {item['filename']} ({index + 1}/{len(uploads)})",
                )
                try:
                    result = await self._async_tv_call(
                        "art_upload",
                        {
                            "file_path": item["path"],
                            "matte_id": item["desired_matte_id"]
                            or self.default_matte_id,
                            "file_type": "png"
                            if item["filename"].lower().endswith(".png")
                            else "jpg",
                            "show": False,
                        },
                    )
                    content_id = result.get("content_id")
                    if not content_id:
                        raise FrameSetsError("upload returned no content_id")
                    content_ids[item["filename"]] = str(content_id)
                except (FrameSetsError, HomeAssistantError) as err:
                    failures.append(
                        {"filename": item["filename"], "error": str(err)}
                    )
                self._advance_progress(
                    "uploading",
                    f"uploaded {index + 1}/{len(uploads)}",
                )

            # Persist what we now know before going further, so a retry
            # keeps successful uploads instead of duplicating them.
            record_plan_results(manifest, plan["photos"], content_ids)
            await self.hass.async_add_executor_job(
                save_manifest, Path(self.root_folder) / set_name, manifest
            )

            if failures:
                summary.update(success=False, failed=failures)
                return await self._async_finish(summary, set_name, loaded=False)

            # Apply this set's mattes to the photos that were kept.
            matte_items = [p for p in plan["photos"] if p["matte_update"]]
            for index, item in enumerate(matte_items):
                self._set_progress(
                    "mattes",
                    f"setting matte on {item['filename']} "
                    f"({index + 1}/{len(matte_items)})",
                )
                try:
                    await self._async_tv_call(
                        "art_change_matte",
                        {
                            "content_id": item["content_id"],
                            "matte_id": item["desired_matte_id"],
                            "wake": True,
                        },
                    )
                except (FrameSetsError, HomeAssistantError) as err:
                    failures.append(
                        {"filename": item["filename"], "error": str(err)}
                    )
                self._advance_progress(
                    "mattes", f"mattes set {index + 1}/{len(matte_items)}"
                )
            if failures:
                summary.update(success=False, failed=failures)
                return await self._async_finish(summary, set_name, loaded=False)

            # Everything the set needs is on the TV; now remove the rest of
            # My Photos.  Art Store content is never in this list.
            for index, content_id in enumerate(plan["delete"]):
                self._set_progress(
                    "deleting",
                    f"deleting {content_id} from the Frame "
                    f"({index + 1}/{len(plan['delete'])})",
                )
                try:
                    await self._async_tv_call(
                        "art_delete", {"content_id": content_id}
                    )
                except (FrameSetsError, HomeAssistantError) as err:
                    failures.append({"filename": content_id, "error": str(err)})
                self._advance_progress(
                    "deleting",
                    f"deleted {index + 1}/{len(plan['delete'])}",
                )

            # Verify against the TV itself, and record the mattes it reports
            # (including the portrait variant) back into the manifest.
            self._set_progress("verifying", f"verifying {set_name} on the Frame")
            final_artwork = await self._async_tv_artwork()
            self._advance_progress("verifying", f"verified {set_name}")
            expected_ids = {
                item["content_id"] or content_ids.get(item["filename"])
                for item in plan["photos"]
            }
            actual_ids = {
                str(item["content_id"])
                for item in final_artwork
                if item.get("content_id")
            }
            apply_tv_mattes(manifest, final_artwork)
            await self.hass.async_add_executor_job(
                save_manifest, Path(self.root_folder) / set_name, manifest
            )
            summary["verified"] = actual_ids == expected_ids
            if actual_ids != expected_ids:
                failures.append(
                    {
                        "filename": set_name,
                        "error": (
                            f"TV holds {len(actual_ids)} My Photos, set has "
                            f"{len(expected_ids)}; extra={sorted(actual_ids - expected_ids)} "
                            f"missing={sorted(expected_ids - actual_ids)}"
                        ),
                    }
                )

            if not failures:
                await self._async_start_slideshow(manifest)

            summary.update(success=not failures, failed=failures)
            return await self._async_finish(
                summary, set_name, loaded=not failures
            )
        except (FrameSetsError, HomeAssistantError) as err:
            if not dry_run:
                self._set_progress("error", f"loading {set_name} failed: {err}")
            self._set_status("error", str(err))
            raise HomeAssistantError(str(err)) from err
        finally:
            self.busy = False
            self._notify()

    async def _async_save_outgoing(self, tv_artwork: list[dict[str, Any]]) -> None:
        """Save the loaded set's mattes before switching away from it."""
        outgoing = self.loaded_set
        if not outgoing:
            return
        try:
            plan, manifest = await self._async_plan(outgoing, tv_artwork)
            record_plan_results(manifest, plan["photos"], {})
            apply_tv_mattes(manifest, tv_artwork)
            await self.hass.async_add_executor_job(
                save_manifest, Path(self.root_folder) / outgoing, manifest
            )
        except (FrameSetsError, HomeAssistantError) as err:
            # A vanished outgoing folder must not block the switch, but say so.
            _LOGGER.warning(
                "Could not save mattes for outgoing set %s: %s", outgoing, err
            )

    async def _async_start_slideshow(self, manifest: dict[str, Any]) -> None:
        slideshow = manifest.get("slideshow") or {}
        duration = slideshow.get(
            "duration",
            self._config.get(CONF_SLIDESHOW_DURATION, DEFAULT_SLIDESHOW_DURATION),
        )
        if not duration or str(duration).lower() == "off":
            return
        shuffle = slideshow.get(
            "shuffle", self._config.get(CONF_SLIDESHOW_SHUFFLE, True)
        )
        try:
            await self._async_tv_call(
                "art_set_slideshow",
                {
                    "duration": str(duration),
                    "shuffle": bool(shuffle),
                    "category_id": 2,
                    "wake": True,
                },
            )
        except (FrameSetsError, HomeAssistantError) as err:
            _LOGGER.warning("Slideshow not started: %s", err)

    async def _async_finish(
        self, summary: dict[str, Any], set_name: str, *, loaded: bool
    ) -> dict[str, Any]:
        summary["finished_at"] = dt_util.now().isoformat()
        self.selected_set = set_name
        if loaded:
            self.loaded_set = set_name
        self.last_result = summary
        await self._async_persist()
        await self.async_refresh()
        if summary["success"]:
            self._set_progress(
                "done", f"loaded {set_name}",
                done=self.progress_total, total=self.progress_total,
            )
            self._set_status("idle")
        else:
            self._set_progress(
                "error",
                f"loading {set_name} stopped: "
                f"{len(summary['failed'])} step(s) failed",
            )
            self._set_status(
                "error",
                f"{len(summary['failed'])} step(s) failed loading {set_name}; "
                "see the status sensor",
            )
        return summary
