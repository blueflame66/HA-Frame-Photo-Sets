"""Tests for the pure planning logic (no Home Assistant needed)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "custom_components" / "frame_photo_sets"),
)

import clean
import convert
import sets


def photo(filename: str, sha: str, size: int = 100) -> dict:
    return {
        "filename": filename,
        "path": f"/media/Frame/Set/{filename}",
        "size": size,
        "sha256": sha,
    }


def tv(content_id: str, matte: str = "shadowbox_polar") -> dict:
    return {
        "content_id": content_id,
        "category_id": "MY-C0002",
        "matte_id": matte,
        "portrait_matte_id": matte,
    }


def test_keep_upload_delete_and_matte_update() -> None:
    manifest = {
        "version": 1,
        "photos": {
            "keep.jpg": {
                "sha256": "aaa",
                "size": 100,
                "content_id": "MY_F0001",
                "matte_id": "modernthin_sand",
            },
            "gone-from-tv.jpg": {
                "sha256": "bbb",
                "size": 100,
                "content_id": "MY_F9999",
                "matte_id": "shadowbox_navy",
            },
        },
    }
    plan = sets.plan_load(
        photos=[photo("keep.jpg", "aaa"), photo("gone-from-tv.jpg", "bbb"),
                photo("new.jpg", "ccc")],
        manifest=manifest,
        tv_artwork=[tv("MY_F0001", "flexible_lavender"), tv("MY_F0002")],
        default_matte_id="modernthin_polar",
    )
    assert plan["keep"] == ["keep.jpg"]
    assert plan["upload"] == ["gone-from-tv.jpg", "new.jpg"]
    assert plan["delete"] == ["MY_F0002"]
    assert plan["matte_updates"] == ["keep.jpg"]
    by_name = {p["filename"]: p for p in plan["photos"]}
    assert by_name["keep.jpg"]["desired_matte_id"] == "modernthin_sand"
    assert by_name["gone-from-tv.jpg"]["desired_matte_id"] == "shadowbox_navy"
    assert by_name["new.jpg"]["desired_matte_id"] == "modernthin_polar"


def test_changed_file_is_reuploaded_not_kept() -> None:
    manifest = {
        "photos": {
            "a.jpg": {"sha256": "old", "content_id": "MY_F0001",
                      "matte_id": "shadowbox_sage"}
        }
    }
    plan = sets.plan_load(
        photos=[photo("a.jpg", "new")],
        manifest=manifest,
        tv_artwork=[tv("MY_F0001")],
        default_matte_id="modernthin_polar",
    )
    assert plan["upload"] == ["a.jpg"]
    assert plan["delete"] == ["MY_F0001"]  # old copy removed after upload
    assert plan["photos"][0]["desired_matte_id"] == "shadowbox_sage"


def test_photo_shared_with_another_set_is_kept() -> None:
    other = {
        "Other": {
            "photos": {
                "shared.jpg": {"sha256": "aaa", "content_id": "MY_F0007",
                               "matte_id": "shadowbox_black"}
            }
        }
    }
    plan = sets.plan_load(
        photos=[photo("shared.jpg", "aaa")],
        manifest={"photos": {}},
        other_manifests=other,
        tv_artwork=[tv("MY_F0007", "shadowbox_black")],
        default_matte_id="modernthin_polar",
    )
    assert plan["keep"] == ["shared.jpg"]
    assert plan["delete"] == []
    # No matte saved in this set: keep the TV's matte, do not force default.
    assert plan["photos"][0]["desired_matte_id"] is None
    assert plan["matte_updates"] == []


def test_duplicate_files_do_not_share_one_tv_copy() -> None:
    manifest = {
        "photos": {
            "a.jpg": {"sha256": "aaa", "content_id": "MY_F0001",
                      "matte_id": "shadowbox_sage"},
            "b.jpg": {"sha256": "aaa", "content_id": "MY_F0001",
                      "matte_id": "modernthin_navy"},
        }
    }
    plan = sets.plan_load(
        photos=[photo("a.jpg", "aaa"), photo("b.jpg", "aaa")],
        manifest=manifest,
        tv_artwork=[tv("MY_F0001", "shadowbox_sage")],
        default_matte_id="modernthin_polar",
    )
    assert plan["keep"] == ["a.jpg"]
    assert plan["upload"] == ["b.jpg"]


def test_thumbnail_adoption_requires_unique_strict_match() -> None:
    matches = sets.match_thumbnails(
        {"a.jpg": 0b0, "b.jpg": 0xFFFF_FFFF_FFFF_FFFF, "c.jpg": None},
        {"MY_F0001": 0b101, "MY_F0002": 0b110, "MY_F0003": 0xFFFF_FFFF_FFFF_FFF0},
    )
    # a.jpg is 2 bits from both MY_F0001 and MY_F0002: ambiguous, no match.
    # b.jpg is 4 bits from MY_F0003: strict enough, unique.
    assert matches == {"b.jpg": "MY_F0003"}


def test_apply_tv_mattes_round_trip() -> None:
    manifest = {
        "photos": {
            "a.jpg": {"content_id": "MY_F0001", "matte_id": "modernthin_polar"},
            "b.jpg": {"content_id": "MY_F0002", "matte_id": "shadowbox_sage"},
            "c.jpg": {"content_id": "MY_F0003"},
        }
    }
    counts = sets.apply_tv_mattes(
        manifest, [tv("MY_F0001", "shadowbox_antique"), tv("MY_F0002", "shadowbox_sage")]
    )
    assert counts == {"matched": 2, "changed": 2, "missing": 1}
    assert manifest["photos"]["a.jpg"]["matte_id"] == "shadowbox_antique"
    assert manifest["photos"]["a.jpg"]["portrait_matte_id"] == "shadowbox_antique"


def test_manifest_save_load_and_corrupt_manifest(tmp_path: Path) -> None:
    folder = tmp_path / "Christmas 2026"
    folder.mkdir()
    manifest = {"version": 1, "photos": {"a.jpg": {"matte_id": "shadowbox_sage"}}}
    sets.save_manifest(folder, manifest)
    assert sets.load_manifest(folder)["photos"]["a.jpg"]["matte_id"] == "shadowbox_sage"
    assert json.loads((folder / "frame.json").read_text())["version"] == 1

    (folder / "frame.json").write_text("{not json")
    with pytest.raises(sets.FrameSetsError):
        sets.load_manifest(folder)


def test_scan_and_discover(tmp_path: Path) -> None:
    root = tmp_path / "Frame"
    (root / "Set A").mkdir(parents=True)
    (root / "Set B").mkdir()
    (root / ".hidden").mkdir()
    (root / "@eaDir").mkdir()  # Synology metadata folder, never a set
    (root / "loose.jpg").write_bytes(b"x")
    (root / "Set A" / "one.jpg").write_bytes(b"one")
    (root / "Set A" / "two.HEIC").write_bytes(b"two")
    (root / "Set A" / "notes.txt").write_text("ignore me")
    (root / "Set A" / "frame.json").write_text("{}")

    assert sets.discover_sets(root) == ["Set A", "Set B"]
    photos = sets.scan_set(root, "Set A")
    assert [p["filename"] for p in photos] == ["one.jpg", "two.HEIC"]
    assert all(len(p["sha256"]) == 64 for p in photos)

    with pytest.raises(sets.FrameSetsError):
        sets.scan_set(root, "../Set A")


def test_invalid_matte_rejected() -> None:
    with pytest.raises(sets.FrameSetsError):
        sets.validate_matte("modern thin polar!", "test")
    assert sets.validate_matte(" ModernThin_Polar ", "test") == "modernthin_polar"
    assert sets.validate_matte("none", "test") == "none"


def test_split_and_join_matte_id() -> None:
    assert sets.split_matte_id("modernthin_polar") == ("modernthin", "polar")
    assert sets.split_matte_id("shadowbox_burgandy") == ("shadowbox", "burgandy")
    assert sets.split_matte_id("none") == ("none", "polar")
    assert sets.split_matte_id(None) == ("modernthin", "polar")
    assert sets.join_matte_id("modern", "sand") == "modern_sand"
    assert sets.join_matte_id("none", "sand") == "none"


def test_progress_percent() -> None:
    assert sets.progress_percent(0, 0) == 0
    assert sets.progress_percent(0, 10) == 0
    assert sets.progress_percent(1, 3) == 33
    assert sets.progress_percent(2, 3) == 67
    assert sets.progress_percent(10, 10) == 100
    assert sets.progress_percent(11, 10) == 100


def test_unwrap_service_response() -> None:
    assert sets.unwrap_service_response(
        {"media_player.frame": {"artwork": []}}, "media_player.frame"
    ) == {"artwork": []}
    assert sets.unwrap_service_response({"artwork": []}, "media_player.frame") == {
        "artwork": []
    }
    assert sets.unwrap_service_response(None, "media_player.frame") == {}


def test_discover_sets_lists_every_set_folder(tmp_path: Path) -> None:
    # No folder is special any more: a leftover FrameReady folder would
    # simply appear as another set.
    for name in ("Christmas", "Glenns Test", "FrameReady", "@eaDir"):
        (tmp_path / name).mkdir()
    assert sets.discover_sets(tmp_path) == [
        "Christmas", "FrameReady", "Glenns Test",
    ]


def test_convert_image_landscape_and_portrait(tmp_path: Path) -> None:
    from PIL import Image

    land = tmp_path / "land.jpg"
    Image.new("RGB", (4032, 3024), (200, 100, 50)).save(land)
    out = tmp_path / "out" / "land.jpg"
    assert convert.convert_image(land, out) == "crop"
    assert Image.open(out).size == (3840, 2160)

    port = tmp_path / "port.jpg"
    Image.new("RGB", (3024, 4032), (50, 100, 200)).save(port)
    out2 = tmp_path / "out" / "port.jpg"
    assert convert.convert_image(port, out2) == "fill"
    assert Image.open(out2).size == (3840, 2160)


def test_valid_photo_names() -> None:
    assert clean.is_valid_photo_name("Art - Thomas Moran - Hopi Village.jpg")
    assert clean.is_valid_photo_name("Photo - Sunset over the harbour.jpeg")
    assert not clean.is_valid_photo_name("IMG_2303.jpeg")
    assert not clean.is_valid_photo_name("Art - Only Artist.jpg")
    assert not clean.is_valid_photo_name("winter art (3).jpeg")
    # Artist initials must not be mistaken for a file extension.
    assert clean.is_valid_photo_name(
        "Art - C.M. Russell - In the Enemy's Country"
    )
    assert clean.is_valid_photo_name(
        "Art - C.M. Russell - In the Enemy's Country.jpeg"
    )


def test_sanitize_stem() -> None:
    assert clean.sanitize_stem('"Art - A/B - Title.jpg"') == "Art - A-B - Title"
    assert clean.sanitize_stem("  Photo -  Cat: asleep  ") == "Photo - Cat- asleep"


def test_clean_apply_and_backup(tmp_path: Path) -> None:
    from PIL import Image

    src = tmp_path / "IMG_1.jpg"
    Image.new("RGB", (1200, 900), (10, 20, 30)).save(src)
    assert not clean.is_frame_sized(src)
    backup = clean.backup_original(src, tmp_path / "originals")
    assert backup.exists() and backup.parent.name == "originals"
    final = clean.apply_clean(src, "Photo - Test.jpg", convert=True)
    assert final.name == "Photo - Test.jpg"
    assert clean.is_frame_sized(final)
    assert not src.exists()
    # Collision gets a numbered name, never a clobber.
    other = tmp_path / "IMG_2.jpg"
    Image.new("RGB", (3840, 2160), (1, 2, 3)).save(other)
    moved = clean.apply_clean(other, "Photo - Test.jpg", convert=False)
    assert moved.name == "Photo - Test (2).jpg"


def _photo(name, sha):
    return {"filename": name, "path": name, "size": 1, "sha256": sha}


def _manifest():
    return {"photos": {"a.jpg": {
        "sha256": "old", "size": 1, "content_id": "MY_F1", "matte_id": "none"}}}


TV = [{"content_id": "MY_F1", "matte_id": "modern_polar"}]


def test_save_mattes_does_not_hide_an_edit():
    manifest = _manifest()
    photos = [_photo("a.jpg", "new")]
    plan = sets.plan_load(photos=photos, manifest=manifest, tv_artwork=TV)
    sets.record_plan_results(manifest, plan["photos"], {})
    sets.apply_tv_mattes(manifest, TV)
    assert manifest["photos"]["a.jpg"]["matte_id"] == "modern_polar"
    plan = sets.plan_load(photos=photos, manifest=manifest, tv_artwork=TV)
    assert plan["upload"] == ["a.jpg"]
    assert plan["delete"] == ["MY_F1"]


def test_edited_photo_is_not_adopted_back():
    plan = sets.plan_load(
        photos=[_photo("a.jpg", "new")], manifest=_manifest(), tv_artwork=TV,
        thumbnail_matches={"a.jpg": "MY_F1"})
    assert plan["upload"] == ["a.jpg"]


@pytest.mark.parametrize("start", [_manifest(), {"photos": {}}])
def test_converted_photo_uploads_then_clears_flag(start):
    sets.carry_entry(start, "a.jpg", "b.jpg", converted=True)
    photos = [_photo("b.jpg", "new")]
    plan = sets.plan_load(
        photos=photos, manifest=start, tv_artwork=TV,
        thumbnail_matches={"b.jpg": "MY_F1"})
    assert plan["upload"] == ["b.jpg"]
    sets.record_plan_results(start, plan["photos"], {"b.jpg": "MY_F2"})
    entry = start["photos"]["b.jpg"]
    assert entry["sha256"] == "new" and "no_adopt" not in entry


def test_untracked_tv_photo_is_still_adopted():
    plan = sets.plan_load(
        photos=[_photo("a.jpg", "new")], manifest={"photos": {}}, tv_artwork=TV,
        thumbnail_matches={"a.jpg": "MY_F1"})
    assert plan["adopted"] == ["a.jpg"]


def test_default_ai_instructions() -> None:
    assert clean.DEFAULT_AI_INSTRUCTIONS == (
        "Look at this image and reply with only a filename, no extension "
        "and no other text. If you can find it as a painting or a poster "
        "reply with: 'Art - <artist> - <title>'. If it is a photo, then "
        "reply with: Photo - <short description of photo>. Otherwise "
        "reply with original filename (without extension). Keep it under "
        "80 characters."
    )
    assert clean.PREVIOUS_DEFAULT_AI_INSTRUCTIONS != clean.DEFAULT_AI_INSTRUCTIONS


def _write_set(root: Path, name: str, files: dict[str, bytes],
               entries: dict | None = None) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    for filename, content in files.items():
        (folder / filename).write_bytes(content)
    if entries is not None:
        sets.save_manifest(folder, {"version": 1, "photos": entries})
    return folder


def _entry_for(content: bytes, **extra) -> dict:
    import hashlib

    return {"sha256": hashlib.sha256(content).hexdigest(),
            "size": len(content), **extra}


def test_sync_copies_entry_for_moved_file_then_prunes_old_set(
        tmp_path: Path) -> None:
    # The file was moved from Old to New: New has no frame.json yet, and
    # Old's entry must be copied across before Old's is pruned.
    entry = _entry_for(b"picture", content_id="MY_F1",
                       matte_id="shadowbox_sage")
    _write_set(tmp_path, "Old", {}, {"a.jpg": entry, "stale.jpg": {}})
    _write_set(tmp_path, "New", {"a.jpg": b"picture"})

    result = sets.sync_manifests(tmp_path)

    assert result["copied"] == [{
        "set": "New", "filename": "a.jpg",
        "from_set": "Old", "from_filename": "a.jpg",
    }]
    assert result["pruned"] == [
        {"set": "Old", "filename": "a.jpg"},
        {"set": "Old", "filename": "stale.jpg"},
    ]
    assert result["failed"] == []
    assert sets.load_manifest(tmp_path / "New")["photos"] == {"a.jpg": entry}
    assert sets.load_manifest(tmp_path / "Old")["photos"] == {}


def test_sync_matches_filename_only_not_contents(
        tmp_path: Path) -> None:
    entry = _entry_for(b"same contents", matte_id="modernthin_navy")
    _write_set(tmp_path, "Source", {"original.jpg": b"same contents"},
               {"original.jpg": entry})
    # A renamed copy of the same contents inherits nothing (filename
    # matching only here); a different picture under the same filename
    # inherits the entry verbatim, recorded hash and all, so the next
    # load sees the contents changed and re-uploads it.
    _write_set(tmp_path, "Target",
               {"renamed.jpg": b"same contents",
                "original.jpg": b"different picture"},
               {})

    result = sets.sync_manifests(tmp_path)

    assert [c["filename"] for c in result["copied"]] == ["original.jpg"]
    photos = sets.load_manifest(tmp_path / "Target")["photos"]
    assert photos == {"original.jpg": entry}
    # The source set is untouched: its file is still there.
    assert sets.load_manifest(tmp_path / "Source")["photos"] == {
        "original.jpg": entry
    }


def test_sync_first_sorted_source_set_wins(tmp_path: Path) -> None:
    _write_set(tmp_path, "Aaa", {"a.jpg": b"pic"},
               {"a.jpg": _entry_for(b"pic", matte_id="modernthin_navy")})
    _write_set(tmp_path, "Zzz", {"a.jpg": b"other"},
               {"a.jpg": _entry_for(b"other", matte_id="shadowbox_sage")})
    _write_set(tmp_path, "New", {"a.jpg": b"pic"}, {})

    result = sets.sync_manifests(tmp_path)

    assert result["copied"][0]["from_set"] == "Aaa"
    entry = sets.load_manifest(tmp_path / "New")["photos"]["a.jpg"]
    assert entry["matte_id"] == "modernthin_navy"


def test_sync_leaves_unchanged_manifests_alone(tmp_path: Path) -> None:
    entry = _entry_for(b"pic", matte_id="none")
    folder = _write_set(tmp_path, "Set", {"a.jpg": b"pic"}, {"a.jpg": entry})
    before = (folder / "frame.json").read_bytes()
    # A set with a new file nobody else represents gets no frame.json
    # created for it, and the new file simply stays unrepresented.
    _write_set(tmp_path, "Fresh", {"new.jpg": b"brand new"})

    result = sets.sync_manifests(tmp_path)

    assert result["copied"] == [] and result["pruned"] == []
    assert result["failed"] == []
    assert (folder / "frame.json").read_bytes() == before
    assert not (tmp_path / "Fresh" / "frame.json").exists()


def test_sync_reports_corrupt_manifest_and_syncs_the_rest(
        tmp_path: Path) -> None:
    broken = _write_set(tmp_path, "Broken", {"a.jpg": b"pic"})
    (broken / "frame.json").write_text("{not json")
    _write_set(tmp_path, "Fine", {}, {"gone.jpg": {}})

    result = sets.sync_manifests(tmp_path)

    assert [f["set"] for f in result["failed"]] == ["Broken"]
    assert result["pruned"] == [{"set": "Fine", "filename": "gone.jpg"}]
    # The corrupt manifest is never overwritten.
    assert (broken / "frame.json").read_text() == "{not json"


import sidebar


def test_parse_matte_list_live_shape() -> None:
    types, colours = sidebar.parse_matte_list({
        "matte_types": [{"matte_type": "none"}, {"matte_type": "flexible"}],
        "matte_colors": [
            {"color": "navy", "R": 39, "G": 53, "B": 74},
            {"color": "polar"},
        ],
    })
    assert types == ["none", "flexible"]
    assert colours == [
        {"id": "navy", "rgb": [39, 53, 74]},
        {"id": "polar", "rgb": [232, 230, 231]},  # fallback RGB
    ]


def test_classify_samsung_siblings() -> None:
    assert sidebar.classify_sibling("abc_matte_type", "select") == \
        "matte_type_select"
    assert sidebar.classify_sibling("abc_matte_color", "select") == \
        "matte_colour_select"
    assert sidebar.classify_sibling("abc_frame_art", "sensor") == \
        "frame_art_sensor"
    assert sidebar.classify_sibling("abc_art_current", "camera") == \
        "artwork_camera"
    assert sidebar.classify_sibling("abc_matte_type", "sensor") is None
    assert sidebar.fallback_sibling_ids(
        "media_player.living_room_frame_tv"
    )["matte_colour_select"] == \
        "select.living_room_frame_tv_matte_color"


def test_parse_slideshow_sensor_attributes() -> None:
    active = sidebar.parse_slideshow("3", "shuffleslideshow", "MY-C0002")
    assert active == {
        "active": True,
        "duration": "3min",
        "duration_minutes": 3,
        "shuffle": True,
        "category_id": "MY-C0002",
    }
    hourly = sidebar.parse_slideshow("60", "slideshow", "MY-C0002")
    assert hourly["duration"] == "1h"
    assert hourly["shuffle"] is False
    off = sidebar.parse_slideshow("off", None, None)
    assert off["active"] is False
    assert off["duration"] is None
    assert sidebar.parse_slideshow(None)["active"] is False


def test_rename_photo_moves_file_and_entry(tmp_path: Path) -> None:
    entry = _entry_for(b"pic", matte_id="flexible_navy")
    _write_set(tmp_path, "West",
               {"Photo - Art - C.M. Russell - X.jpg": b"pic"},
               {"Photo - Art - C.M. Russell - X.jpg": entry})

    result = sets.rename_photo(
        tmp_path, "West",
        "Photo - Art - C.M. Russell - X.jpg",
        "Art - C.M. Russell - X.jpg",
    )

    assert result["renamed"] is True
    assert (tmp_path / "West" / "Art - C.M. Russell - X.jpg").is_file()
    assert not (tmp_path / "West" / "Photo - Art - C.M. Russell - X.jpg").exists()
    photos = sets.load_manifest(tmp_path / "West")["photos"]
    assert photos == {"Art - C.M. Russell - X.jpg": entry}


def test_rename_photo_refuses_collisions_and_extension_change(
        tmp_path: Path) -> None:
    _write_set(tmp_path, "West",
               {"a.jpg": b"one", "b.jpg": b"two"},
               {"a.jpg": _entry_for(b"one")})
    with pytest.raises(sets.FrameSetsError):
        sets.rename_photo(tmp_path, "West", "a.jpg", "b.jpg")
    with pytest.raises(sets.FrameSetsError):
        sets.rename_photo(tmp_path, "West", "a.jpg", "a.png")
    with pytest.raises(sets.FrameSetsError):
        sets.rename_photo(tmp_path, "West", "a.jpg", "../a.jpg")
    assert (tmp_path / "West" / "a.jpg").is_file()


def test_update_entry_matte_and_set_slideshow(tmp_path: Path) -> None:
    _write_set(tmp_path, "West", {"a.jpg": b"pic"},
               {"a.jpg": _entry_for(b"pic", matte_id="flexible_navy")})

    assert sets.update_entry_matte(
        tmp_path, "West", "a.jpg", "modernthin_polar", "shadowbox_polar"
    ) is True
    entry = sets.load_manifest(tmp_path / "West")["photos"]["a.jpg"]
    assert entry["matte_id"] == "modernthin_polar"
    assert entry["portrait_matte_id"] == "shadowbox_polar"
    # No entry, no half-record created.
    assert sets.update_entry_matte(
        tmp_path, "West", "missing.jpg", "modernthin_polar"
    ) is False

    sets.update_set_slideshow(tmp_path, "West", "15min", False)
    manifest = sets.load_manifest(tmp_path / "West")
    assert manifest["slideshow"] == {"duration": "15min", "shuffle": False}
    sets.update_set_slideshow(tmp_path, "West", "off", False)
    assert sets.load_manifest(tmp_path / "West")["slideshow"]["duration"] == "off"
