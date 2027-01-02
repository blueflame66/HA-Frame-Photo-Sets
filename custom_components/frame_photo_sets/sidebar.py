"""Pure helpers for the Frame Sets sidebar panel.

Nothing here imports Home Assistant, so the parsing of SamsungTV Smart
service responses can be unit-tested on its own.  panel.py is the Home
Assistant glue (panel registration and websocket commands) and the
manager owns the actual service calls.
"""

from __future__ import annotations

from typing import Any

# Matte colour RGB values as reported by art_get_matte_list on Glenn's
# 2024 Frame (Jan 2, 2027).  Only a fallback for rendering the matte
# preview before/without a live matte list; the live list wins.
MATTE_COLOUR_RGB: dict[str, tuple[int, int, int]] = {
    "black": (34, 34, 33),
    "neutral": (137, 136, 134),
    "antique": (224, 219, 210),
    "warm": (231, 231, 223),
    "polar": (232, 230, 231),
    "sand": (164, 145, 113),
    "seafoam": (90, 104, 101),
    "sage": (170, 176, 141),
    "burgandy": (98, 39, 46),
    "navy": (39, 53, 74),
    "apricot": (239, 188, 96),
    "byzantine": (136, 86, 137),
    "lavender": (182, 171, 177),
    "redorange": (219, 103, 66),
    "skyblue": (105, 192, 211),
    "turquoise": (46, 150, 141),
}


def parse_matte_list(
    result: dict[str, Any],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Normalise an art_get_matte_list response.

    Returns (matte types, colours as {id, rgb:[r,g,b]}).  Entries arrive
    as {"matte_type": ...} / {"color": ..., "R": .., "G": .., "B": ..};
    plain strings are accepted too, in case another firmware answers
    differently.
    """
    types: list[str] = []
    for item in result.get("matte_types") or []:
        value = item.get("matte_type") if isinstance(item, dict) else item
        if value and str(value).lower() not in types:
            types.append(str(value).lower())

    colours: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in result.get("matte_colors") or result.get("matte_colours") or []:
        if isinstance(item, dict):
            colour_id = item.get("color") or item.get("colour") or item.get("id")
            rgb = [item.get("R"), item.get("G"), item.get("B")]
            if not all(isinstance(channel, int) for channel in rgb):
                rgb = list(MATTE_COLOUR_RGB.get(str(colour_id).lower(), ()))
        else:
            colour_id = item
            rgb = list(MATTE_COLOUR_RGB.get(str(colour_id).lower(), ()))
        if colour_id and str(colour_id).lower() not in seen:
            seen.add(str(colour_id).lower())
            colours.append(
                {"id": str(colour_id).lower(), "rgb": rgb if len(rgb) == 3 else None}
            )
    return types, colours


# Rotation (slideshow) durations the Frame accepts, as service preset
# ids, with the interval in minutes the TV reports back.  The TV only
# accepts these presets; other values are silently ignored by it
# (verified in SamsungTV Smart's art_set_slideshow read-back).
ROTATION_DURATIONS: list[tuple[str, int]] = [
    ("3min", 3),
    ("15min", 15),
    ("1h", 60),
    ("12h", 720),
    ("1d", 1440),
    ("7d", 10080),
]


def parse_slideshow(
    status: Any, slideshow_type: Any = None, category_id: Any = None
) -> dict[str, Any]:
    """Normalise the Frame Art sensor's slideshow attributes.

    ``slideshow_status`` is the interval in minutes as a string, or
    "off"; ``slideshow_type`` is "shuffleslideshow" for shuffle and
    "slideshow" for in-order.  Both are absent when rotation is off.
    """
    text = str(status or "").strip().lower()
    minutes: int | None = None
    if text and text != "off":
        try:
            minutes = int(float(text))
        except ValueError:
            minutes = None
    active = bool(minutes and minutes > 0)
    duration = None
    if active:
        duration = next(
            (preset for preset, mins in ROTATION_DURATIONS if mins == minutes),
            f"{minutes}min",
        )
    return {
        "active": active,
        "duration": duration,
        "duration_minutes": minutes if active else None,
        "shuffle": str(slideshow_type or "").lower() == "shuffleslideshow",
        "category_id": str(category_id) if category_id else None,
    }


def classify_sibling(unique_id: str, domain: str) -> str | None:
    """Which sidebar role a SamsungTV Smart sibling entity plays.

    Siblings are the other entities on the same config entry as the
    Frame's media_player: the matte type/colour selects, the Frame Art
    sensor, and the current-artwork camera.
    """
    uid = str(unique_id or "")
    if domain == "select" and uid.endswith("_matte_type"):
        return "matte_type_select"
    if domain == "select" and uid.endswith("_matte_color"):
        return "matte_colour_select"
    if domain == "sensor" and uid.endswith("_frame_art"):
        return "frame_art_sensor"
    if domain == "camera" and uid.endswith("_art_current"):
        return "artwork_camera"
    return None


def fallback_sibling_ids(media_player: str) -> dict[str, str]:
    """Guessed sibling entity ids from the media_player's object id.

    Only used when the entity registry cannot resolve the real ones
    (for example SamsungTV Smart not loaded yet at setup time).
    """
    object_id = media_player.split(".", 1)[-1]
    return {
        "matte_type_select": f"select.{object_id}_matte_type",
        "matte_colour_select": f"select.{object_id}_matte_color",
        "frame_art_sensor": f"sensor.{object_id}_frame_art",
        "artwork_camera": f"camera.{object_id}_current_artwork",
    }
