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


def parse_filter_list(result: dict[str, Any]) -> list[str]:
    """Normalise an art_get_photo_filter_list response to filter ids.

    The TV's own list is authoritative (Glenn's Frame reports None,
    Aqua, ArtDeco, Ink, Wash, Pastel, Feuve) — it does not match the
    generic options in SamsungTV Smart's service selector, so never
    substitute those.  Ids keep the TV's spelling/case for sending back.
    """
    filters: list[str] = []
    for item in result.get("filters") or []:
        value = item.get("filter_id") if isinstance(item, dict) else item
        if value and str(value) not in filters:
            filters.append(str(value))
    return filters


def reported_filter(payload: dict[str, Any]) -> str | None:
    """The photo filter a TV payload reports, if it reports one at all.

    get_current_artwork and art_available carry no filter field on
    Glenn's Frame (verified Jan 2, 2027), so this is normally None and
    the sidebar falls back to the last filter it set itself.  Other
    firmwares may include one of these keys.
    """
    for key in ("filter_id", "photo_filter", "filter"):
        value = payload.get(key)
        if value:
            return str(value)
    return None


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
