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
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ADOPT_EXISTING,
    CONF_DEFAULT_MATTE,
    CONF_MEDIA_PLAYER,
    CONF_ROOT_FOLDER,
    CONF_SLIDESHOW_DURATION,
    CONF_SLIDESHOW_SHUFFLE,
    CONF_THROTTLE,
    DEFAULT_MATTE_ID,
    DEFAULT_ROOT_FOLDER,
    DEFAULT_SLIDESHOW_DURATION,
    DEFAULT_THROTTLE,
    DOMAIN,
    MY_PHOTOS_CATEGORY,
    SAMSUNG_DOMAIN,
)
from .sets import (
    FrameSetsError,
    apply_tv_mattes,
    dhash_file,
    discover_sets,
    load_manifest,
    match_thumbnails,
    plan_load,
    record_plan_results,
    save_manifest,
    scan_set,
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
    def default_matte_id(self) -> str:
        return self._config.get(CONF_DEFAULT_MATTE, DEFAULT_MATTE_ID)

    # -- lifecycle ----------------------------------------------------------
    async def async_setup(self) -> None:
        stored = await self._store.async_load() or {}
        self.selected_set = stored.get("selected_set")
        self.loaded_set = stored.get("loaded_set")
        self.last_result = stored.get("last_result")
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

    async def async_select_set(self, set_name: str) -> None:
        self.selected_set = validate_set_name(set_name)
        await self._async_persist()
        self._notify()

    async def async_refresh(self) -> list[str]:
        sets = await self.hass.async_add_executor_job(
            discover_sets, self.root_folder
        )
        if sets != self.sets:
            self.sets = sets
            self._notify()
        return self.sets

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

    # -- save mattes ------------------------------------------------------------
    async def async_save_mattes(self, set_name: str | None = None) -> dict[str, Any]:
        target = validate_set_name(set_name or self.loaded_set or self.selected_set or "")
        async with self._lock:
            return await self._async_save_mattes_locked(target)

    async def _async_save_mattes_locked(self, set_name: str) -> dict[str, Any]:
        self.busy = True
        self._set_status(f"saving mattes for {set_name}")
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
            self._set_status("idle")
            return result
        except (FrameSetsError, HomeAssistantError) as err:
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
        self._set_status(f"{'planning' if dry_run else 'loading'} {set_name}")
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

            # Switching sets: capture the outgoing set's mattes from the TV
            # before this set's mattes overwrite any shared photos.
            if self.loaded_set and self.loaded_set != set_name:
                await self._async_save_outgoing(tv_artwork)

            content_ids: dict[str, str] = {}
            failures: list[dict[str, str]] = []
            throttle = float(self._config.get(CONF_THROTTLE, DEFAULT_THROTTLE))

            uploads = [p for p in plan["photos"] if p["action"] == "upload"]
            for index, item in enumerate(uploads):
                if index and throttle > 0:
                    await asyncio.sleep(throttle)
                self._set_status(
                    f"uploading {item['filename']} ({index + 1}/{len(uploads)})"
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
            for item in plan["photos"]:
                if not item["matte_update"]:
                    continue
                self._set_status(f"setting matte on {item['filename']}")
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
            if failures:
                summary.update(success=False, failed=failures)
                return await self._async_finish(summary, set_name, loaded=False)

            # Everything the set needs is on the TV; now remove the rest of
            # My Photos.  Art Store content is never in this list.
            for content_id in plan["delete"]:
                self._set_status(f"deleting {content_id} from the Frame")
                try:
                    await self._async_tv_call(
                        "art_delete", {"content_id": content_id}
                    )
                except (FrameSetsError, HomeAssistantError) as err:
                    failures.append({"filename": content_id, "error": str(err)})

            # Verify against the TV itself, and record the mattes it reports
            # (including the portrait variant) back into the manifest.
            final_artwork = await self._async_tv_artwork()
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
        self._set_status(
            "idle" if summary["success"] else "error",
            None
            if summary["success"]
            else f"{len(summary['failed'])} step(s) failed loading {set_name}; "
            "see the status sensor",
        )
        return summary
