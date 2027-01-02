"""Pure filesystem and planning logic for Frame Photo Sets.

Nothing in this module imports Home Assistant, so the diff/matte logic can be
unit-tested on its own.  The manager module is the Home Assistant glue.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

MANIFEST_NAME = "frame.json"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp"}
_MATTE_RE = re.compile(r"^(none|[a-z]+(_[a-z]+)?)$")


class FrameSetsError(Exception):
    """A user-facing error: bad folder, bad manifest, TV refused, ..."""


def normalize_matte(matte_id: Any) -> str | None:
    """Return a normalised matte id, or None if unset."""
    if matte_id is None:
        return None
    value = str(matte_id).strip().lower()
    return value or None


def validate_matte(matte_id: Any, where: str) -> str | None:
    """Validate matte id shape (the TV validates the actual type/colour)."""
    value = normalize_matte(matte_id)
    if value is not None and not _MATTE_RE.match(value):
        raise FrameSetsError(
            f"Invalid matte_id {matte_id!r} in {where}; expected 'none' or "
            "'type_colour' such as 'modernthin_polar'"
        )
    return value


def split_matte_id(matte_id: Any) -> tuple[str, str]:
    """Split 'modernthin_polar' into (type, colour); 'none' keeps a colour."""
    value = normalize_matte(matte_id) or "modernthin_polar"
    if value == "none":
        return "none", "polar"
    if "_" in value:
        matte_type, colour = value.split("_", 1)
        return matte_type, colour
    return value, "polar"


def join_matte_id(matte_type: str, colour: str) -> str:
    """Combine a matte type and colour into a matte_id."""
    if matte_type == "none":
        return "none"
    return f"{matte_type}_{colour}"


def validate_set_name(name: Any) -> str:
    """A set name is exactly one directory name under the root folder."""
    value = str(name or "").strip()
    if not value or value in {".", ".."} or "/" in value or "\\" in value:
        raise FrameSetsError(f"Invalid photo set name: {name!r}")
    if value.startswith("."):
        raise FrameSetsError(f"Photo set name may not start with '.': {name!r}")
    return value


# NAS/system folders that live beside the sets but are never photo sets
# (@eaDir is Synology's thumbnail/metadata folder).
IGNORED_SET_NAMES = {"@eadir", "#recycle", "@tmp", "lost+found"}


def discover_sets(root: str | Path) -> list[str]:
    """Return sorted names of set subdirectories under ``root``."""
    root_path = Path(root)
    if not root_path.is_dir():
        return []
    names = [
        entry.name
        for entry in root_path.iterdir()
        if entry.is_dir()
        and not entry.name.startswith(".")
        and entry.name.casefold() not in IGNORED_SET_NAMES
    ]
    return sorted(names, key=str.casefold)


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def scan_set(root: str | Path, set_name: str) -> list[dict[str, Any]]:
    """List and hash the images directly inside one set directory."""
    name = validate_set_name(set_name)
    folder = Path(root) / name
    if not folder.is_dir():
        raise FrameSetsError(f"Photo set folder does not exist: {folder}")
    photos: list[dict[str, Any]] = []
    for entry in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
        if entry.name.startswith(".") or not entry.is_file():
            continue
        if entry.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        photos.append(
            {
                "filename": entry.name,
                "path": str(entry),
                "size": entry.stat().st_size,
                "sha256": sha256_file(entry),
            }
        )
    return photos


def empty_manifest() -> dict[str, Any]:
    return {"version": 1, "photos": {}}


def load_manifest(folder: str | Path) -> dict[str, Any]:
    """Load frame.json from a set folder; a missing file means empty.

    A corrupt manifest is an error, never silently treated as empty: it holds
    the user's matte choices, and overwriting it would lose them.
    """
    path = Path(folder) / MANIFEST_NAME
    if not path.is_file():
        return empty_manifest()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise FrameSetsError(f"Cannot read {path}: {err}") from err
    if not isinstance(data, dict) or not isinstance(data.get("photos", {}), dict):
        raise FrameSetsError(f"{path} is not a valid frame.json manifest")
    data.setdefault("version", 1)
    data.setdefault("photos", {})
    for filename, entry in data["photos"].items():
        if not isinstance(entry, dict):
            raise FrameSetsError(f"{path}: entry for {filename!r} is not an object")
        if "matte_id" in entry:
            entry["matte_id"] = validate_matte(entry["matte_id"], str(path))
    if "default_matte_id" in data:
        data["default_matte_id"] = validate_matte(data["default_matte_id"], str(path))
    return data


def save_manifest(folder: str | Path, manifest: dict[str, Any]) -> None:
    """Write frame.json atomically (temp file in same folder, then rename)."""
    folder_path = Path(folder)
    folder_path.mkdir(parents=True, exist_ok=True)
    target = folder_path / MANIFEST_NAME
    fd, tmp_name = tempfile.mkstemp(
        dir=folder_path, prefix=".frame-", suffix=".json.tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

def validate_new_filename(old_filename: str, new_filename: Any) -> str:
    """Validate a rename target for a photo in a set folder.

    The extension must stay the same: renaming Photo.jpg to Photo.png
    would leave the file contents lying about their format.  The stem
    may be anything else reasonable, including names outside the
    Art/Photo convention (fixing such a name by hand is a main use).
    """
    value = str(new_filename or "").strip()
    if not value or value in {".", ".."}:
        raise FrameSetsError("File name may not be empty")
    if "/" in value or "\\" in value or "\x00" in value:
        raise FrameSetsError(f"Invalid file name: {value!r}")
    if value.startswith("."):
        raise FrameSetsError(f"File name may not start with '.': {value!r}")
    old_suffix = Path(old_filename).suffix.lower()
    if Path(value).suffix.lower() != old_suffix:
        raise FrameSetsError(
            f"File name must keep the {old_suffix} extension: {value!r}"
        )
    if not Path(value).stem.strip():
        raise FrameSetsError(f"Invalid file name: {value!r}")
    if len(value) > 255:
        raise FrameSetsError("File name is too long (255 characters max)")
    return value


def rename_photo(
    root: str | Path, set_name: str, old_filename: str, new_filename: Any
) -> dict[str, str]:
    """Rename a photo file in a set and move its frame.json entry.

    Refuses to overwrite an existing file or entry.  If writing the
    manifest fails after the rename, the file is renamed back.
    """
    name = validate_set_name(set_name)
    folder = Path(root) / name
    new_name = validate_new_filename(old_filename, new_filename)
    if new_name == old_filename:
        return {"set": name, "filename": old_filename, "renamed": False}
    source = folder / old_filename
    target = folder / new_name
    if not source.is_file():
        raise FrameSetsError(f"Photo file does not exist: {source}")
    if target.exists():
        raise FrameSetsError(f"A file named {new_name!r} already exists in {name}")
    manifest = load_manifest(folder)
    entries = manifest.setdefault("photos", {})
    if new_name in entries:
        raise FrameSetsError(
            f"frame.json in {name} already has an entry for {new_name!r}"
        )
    try:
        source.rename(target)
    except OSError as err:
        raise FrameSetsError(f"Cannot rename {source}: {err}") from err
    if old_filename in entries:
        entries[new_name] = entries.pop(old_filename)
        try:
            save_manifest(folder, manifest)
        except OSError as err:
            try:
                target.rename(source)
            except OSError:
                pass
            raise FrameSetsError(
                f"Renamed the file but could not update frame.json in "
                f"{name}: {err}"
            ) from err
    return {"set": name, "filename": new_name, "renamed": True}


def update_entry_matte(
    root: str | Path,
    set_name: str,
    filename: str,
    matte_id: str,
    portrait_matte_id: str | None = None,
) -> bool:
    """Write a photo's matte into its set's frame.json entry.

    Returns False when the photo has no entry to update (nothing is
    created: an entry without a content id/hash would be half a record).
    """
    name = validate_set_name(set_name)
    folder = Path(root) / name
    manifest = load_manifest(folder)
    entry = manifest.get("photos", {}).get(filename)
    if entry is None:
        return False
    entry["matte_id"] = validate_matte(matte_id, f"{name}/frame.json")
    if portrait_matte_id:
        entry["portrait_matte_id"] = validate_matte(
            portrait_matte_id, f"{name}/frame.json"
        )
    save_manifest(folder, manifest)
    return True


def update_set_slideshow(
    root: str | Path, set_name: str, duration: str, shuffle: bool
) -> None:
    """Record a set's rotation settings in its frame.json.

    Load re-applies these, so rotation set from the sidebar survives
    the next load of the set.  Duration "off" records a stopped
    rotation the same way.
    """
    name = validate_set_name(set_name)
    folder = Path(root) / name
    manifest = load_manifest(folder)
    manifest["slideshow"] = {"duration": str(duration), "shuffle": bool(shuffle)}
    save_manifest(folder, manifest)


def list_image_names(folder: str | Path) -> list[str]:
    """Sorted image filenames directly inside a set folder (no hashing)."""
    folder_path = Path(folder)
    if not folder_path.is_dir():
        raise FrameSetsError(f"Photo set folder does not exist: {folder_path}")
    return sorted(
        (
            entry.name
            for entry in folder_path.iterdir()
            if entry.is_file()
            and not entry.name.startswith(".")
            and entry.suffix.lower() in IMAGE_EXTENSIONS
        ),
        key=str.casefold,
    )


def sync_manifests(
    root: str | Path, set_names: list[str] | None = None
) -> dict[str, Any]:
    """Reconcile every set's frame.json with the files on disk.

    Two passes over all sets, in this order:

    Both passes match on filename only.  (Everywhere else in this
    integration a photo's identity is its contents hash; that is
    unchanged.)

    1. Copy in: a file with no entry under its filename in its own
       set's frame.json is looked up by filename in every other set's
       frame.json.  A match's entry (matte, content id, hash, size) is
       copied verbatim, even if the file's contents have changed since
       that entry was recorded -- the recorded hash then differs from
       the file's, so the next load re-uploads it and deletes the old
       TV copy, keeping the matte.  When several other sets hold an
       entry under that filename, the first set in sorted order wins.
    2. Prune: entries naming files that are no longer in their set
       folder are removed.

    Copying before pruning means moving a file between sets carries its
    entry to the new set before the old set's entry is pruned.  Only
    manifests that changed are rewritten.  A set whose frame.json cannot
    be read is reported in ``failed`` and left untouched; the other
    sets still sync.
    """
    root_path = Path(root)
    names = discover_sets(root_path) if set_names is None else list(set_names)
    copied: list[dict[str, str]] = []
    pruned: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []

    manifests: dict[str, dict[str, Any]] = {}
    image_names: dict[str, list[str]] = {}
    for name in names:
        folder = root_path / name
        try:
            manifests[name] = load_manifest(folder)
            image_names[name] = list_image_names(folder)
        except FrameSetsError as err:
            failed.append({"set": name, "error": str(err)})

    # Snapshot of every readable entry, by filename, taken before any
    # copying or pruning so a source entry is still there to copy from
    # even when its own file has been moved away.  Sets are visited in
    # sorted order, so each filename's list is in that order too.
    by_filename: dict[str, list[dict[str, Any]]] = {}
    for name in names:
        manifest = manifests.get(name)
        if manifest is None:
            continue
        for filename, entry in manifest.get("photos", {}).items():
            by_filename.setdefault(filename, []).append(
                {"set": name, "filename": filename, "entry": entry}
            )

    changed: set[str] = set()

    # Pass 1: copy representations in for new files.
    for name in names:
        manifest = manifests.get(name)
        if manifest is None:
            continue
        entries = manifest.setdefault("photos", {})
        for filename in image_names[name]:
            if filename in entries:
                continue
            candidates = [
                candidate
                for candidate in by_filename.get(filename, [])
                if candidate["set"] != name
            ]
            if not candidates:
                continue
            source = candidates[0]
            entries[filename] = copy.deepcopy(source["entry"])
            changed.add(name)
            copied.append(
                {
                    "set": name,
                    "filename": filename,
                    "from_set": source["set"],
                    "from_filename": source["filename"],
                }
            )

    # Pass 2: prune entries for files no longer in their folder.
    for name in names:
        manifest = manifests.get(name)
        if manifest is None:
            continue
        entries = manifest.setdefault("photos", {})
        present = set(image_names[name])
        for filename in sorted(entries, key=str.casefold):
            if filename not in present:
                del entries[filename]
                changed.add(name)
                pruned.append({"set": name, "filename": filename})

    for name in names:
        if name not in changed:
            continue
        try:
            save_manifest(root_path / name, manifests[name])
        except OSError as err:
            failed.append({"set": name, "error": str(err)})

    return {
        "sets": names,
        "copied": copied,
        "pruned": pruned,
        "failed": failed,
    }


def dhash_file(path: str | Path) -> int | None:
    """64-bit difference hash of an image, or None if it cannot be read.

    Used only to recognise a photo that is already on the TV but has no
    manifest mapping yet (uploaded before this integration existed).  The
    same strict threshold as the SamsungTV Smart dedup check is applied by
    the caller; uncertainty always means "not a match".
    """
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None
    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            small = image.convert("L").resize((9, 8))
            pixels = list(small.getdata())
    except Exception:  # noqa: BLE001 - unreadable image is simply no match
        return None
    value = 0
    for row in range(8):
        base = row * 9
        for col in range(8):
            value = (value << 1) | (1 if pixels[base + col] > pixels[base + col + 1] else 0)
    return value


def hamming(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def match_thumbnails(
    photo_hashes: dict[str, int | None],
    thumbnail_hashes: dict[str, int | None],
    *,
    max_distance: int = 4,
) -> dict[str, str]:
    """Map filename -> content_id for unique, strict thumbnail matches.

    A match must be within ``max_distance`` bits and strictly better than
    every other candidate; ambiguous or weak matches are left unmatched so
    the photo is uploaded instead of wrongly kept.
    """
    matches: dict[str, str] = {}
    claimed: set[str] = set()
    for filename in sorted(photo_hashes, key=str.casefold):
        photo_hash = photo_hashes[filename]
        if photo_hash is None:
            continue
        scored = sorted(
            (
                (hamming(photo_hash, thumb_hash), content_id)
                for content_id, thumb_hash in thumbnail_hashes.items()
                if thumb_hash is not None and content_id not in claimed
            ),
            key=lambda item: item[0],
        )
        if not scored or scored[0][0] > max_distance:
            continue
        if len(scored) > 1 and scored[1][0] == scored[0][0]:
            continue  # ambiguous: two TV photos look equally alike
        matches[filename] = scored[0][1]
        claimed.add(scored[0][1])
    return matches


def _entry_matches_photo(entry: dict[str, Any], photo: dict[str, Any]) -> bool:
    entry_sha = entry.get("sha256")
    if entry_sha:
        return entry_sha == photo["sha256"]
    entry_size = entry.get("size")
    return entry_size is None or entry_size == photo["size"]


def plan_load(
    *,
    photos: list[dict[str, Any]],
    manifest: dict[str, Any],
    other_manifests: dict[str, dict[str, Any]] | None = None,
    tv_artwork: list[dict[str, Any]],
    default_matte_id: str | None = None,
    thumbnail_matches: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Work out keep / upload / delete / matte-update for loading a set.

    Identity, in order: this set's manifest entry for the filename, any
    set's manifest entry with the same file hash (so a photo shared between
    sets is kept, not re-uploaded), then a strict thumbnail match for
    photos put on the TV before this integration existed.  A content_id
    can be claimed by only one file, so duplicate files each get their own
    copy on the TV.
    """
    other_manifests = other_manifests or {}
    thumbnail_matches = thumbnail_matches or {}
    tv_by_id = {
        str(item["content_id"]): item
        for item in tv_artwork
        if item.get("content_id")
    }
    own_entries: dict[str, Any] = manifest.get("photos", {})

    cross_by_sha: dict[str, list[dict[str, Any]]] = {}
    for set_name, other in other_manifests.items():
        for filename, entry in other.get("photos", {}).items():
            if entry.get("sha256") and entry.get("content_id"):
                cross_by_sha.setdefault(entry["sha256"], []).append(
                    {"set": set_name, "filename": filename, "entry": entry}
                )

    manifest_default = normalize_matte(manifest.get("default_matte_id"))
    fallback_default = validate_matte(default_matte_id, "configuration")

    # Thumbnail adoption is only for photos no manifest knows about.  An id
    # already recorded belongs to the file hash it was recorded with, so it
    # must never be adopted for different content (e.g. an edited photo).
    tracked = {
        str(entry["content_id"])
        for source in (manifest, *other_manifests.values())
        for entry in source.get("photos", {}).values()
        if entry.get("content_id")
    }

    claimed: set[str] = set()
    planned: list[dict[str, Any]] = []

    for photo in photos:
        filename = photo["filename"]
        own_entry = own_entries.get(filename, {})

        candidates: list[tuple[str, str]] = []  # (content_id, match source)
        if own_entry.get("content_id") and _entry_matches_photo(own_entry, photo):
            candidates.append((str(own_entry["content_id"]), "manifest"))
        for cross in cross_by_sha.get(photo["sha256"], []):
            candidates.append((str(cross["entry"]["content_id"]), "other_set"))
        if (
            filename in thumbnail_matches
            and thumbnail_matches[filename] not in tracked
            and not own_entry.get("no_adopt")
        ):
            candidates.append((thumbnail_matches[filename], "thumbnail"))

        content_id: str | None = None
        match_source: str | None = None
        for candidate_id, source in candidates:
            if candidate_id in tv_by_id and candidate_id not in claimed:
                content_id, match_source = candidate_id, source
                break

        tv_item = tv_by_id.get(content_id) if content_id else None
        current_matte = normalize_matte(tv_item.get("matte_id")) if tv_item else None

        desired_matte = normalize_matte(own_entry.get("matte_id")) or manifest_default
        if desired_matte is None and content_id is None:
            # A genuinely new upload needs a matte; a kept photo with no
            # saved matte keeps whatever matte it already has on the TV.
            desired_matte = fallback_default

        if content_id is not None:
            claimed.add(content_id)

        planned.append(
            {
                "filename": filename,
                "path": photo["path"],
                "size": photo["size"],
                "sha256": photo["sha256"],
                "action": "keep" if content_id else "upload",
                "content_id": content_id,
                "match_source": match_source,
                "current_matte_id": current_matte,
                "desired_matte_id": desired_matte,
                "matte_update": bool(
                    content_id
                    and desired_matte
                    and desired_matte != current_matte
                ),
            }
        )

    delete = [
        content_id
        for content_id in tv_by_id
        if content_id not in claimed and content_id.startswith("MY")
    ]

    return {
        "photos": planned,
        "keep": [p["filename"] for p in planned if p["action"] == "keep"],
        "upload": [p["filename"] for p in planned if p["action"] == "upload"],
        "adopted": [
            p["filename"] for p in planned if p["match_source"] == "thumbnail"
        ],
        "matte_updates": [p["filename"] for p in planned if p["matte_update"]],
        "delete": sorted(delete),
    }


def apply_tv_mattes(
    manifest: dict[str, Any], tv_artwork: list[dict[str, Any]]
) -> dict[str, Any]:
    """Fold the TV's current mattes into a manifest (in place).

    Returns counts: entries matched on the TV, entries whose matte changed,
    and entries with a content_id that is no longer on the TV.
    """
    tv_by_id = {
        str(item["content_id"]): item
        for item in tv_artwork
        if item.get("content_id")
    }
    matched = changed = missing = 0
    for entry in manifest.get("photos", {}).values():
        content_id = entry.get("content_id")
        if not content_id:
            continue
        tv_item = tv_by_id.get(str(content_id))
        if tv_item is None:
            missing += 1
            continue
        matched += 1
        entry_changed = False
        for key in ("matte_id", "portrait_matte_id"):
            value = normalize_matte(tv_item.get(key))
            if value is not None and entry.get(key) != value:
                entry[key] = value
                entry_changed = True
        if entry_changed:
            changed += 1
    return {"matched": matched, "changed": changed, "missing": missing}


def record_plan_results(
    manifest: dict[str, Any],
    planned: list[dict[str, Any]],
    content_ids: dict[str, str],
) -> dict[str, Any]:
    """Update manifest entries from a load plan and its upload results.

    Entries for files no longer in the folder are kept here; the Refresh
    photo sets button prunes them (see sync_manifests).
    """
    entries = manifest.setdefault("photos", {})
    for item in planned:
        entry = entries.setdefault(item["filename"], {})
        content_id = content_ids.get(item["filename"]) or item.get("content_id")
        if content_id:
            entry["content_id"] = content_id
            entry.pop("no_adopt", None)
        # A changed file that has not been uploaded keeps the old hash with
        # the old content_id, so the next load still sees that it changed.
        if content_id or not entry.get("content_id"):
            entry["sha256"] = item["sha256"]
            entry["size"] = item["size"]
        if item.get("desired_matte_id"):
            entry["matte_id"] = item["desired_matte_id"]
    return manifest


def carry_entry(
    manifest: dict[str, Any], old_name: str, new_name: str, *, converted: bool
) -> None:
    """Move a manifest entry after Clean renames or converts a photo.

    A converted file keeps the old hash and content_id, so the next load
    uploads the new version and Save mattes can still read the old copy's
    matte.  It is also barred from thumbnail adoption, which would match
    the pre-conversion picture on the TV.
    """
    entries = manifest.setdefault("photos", {})
    entry = entries.pop(old_name, None)
    if converted:
        entry = {**(entry or {}), "no_adopt": True}
    if entry is not None:
        entries[new_name] = entry


def progress_percent(done: int, total: int) -> int:
    """Whole-number percent complete, clamped to 0-100."""
    if total <= 0:
        return 0
    return max(0, min(100, round(done * 100 / total)))


def unwrap_service_response(response: Any, entity_id: str) -> dict[str, Any]:
    """Normalise an entity-service response to the result dict.

    Home Assistant keys entity service responses by entity_id; older or
    direct calls may return the result itself.
    """
    if isinstance(response, dict):
        nested = response.get(entity_id)
        if isinstance(nested, dict):
            return nested
        return response
    return {}
