"""Clean-photos helpers: filename convention, sizing check, safe renames."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

try:
    from .convert import FRAME_HEIGHT, FRAME_WIDTH, convert_image
except ImportError:  # standalone (tests import modules directly)
    from convert import FRAME_HEIGHT, FRAME_WIDTH, convert_image

# "Art - <artist> - <title>" or "Photo - <short description>"
VALID_NAME = re.compile(
    r"^(Art - .+ - .+|Photo - .+)$", re.IGNORECASE
)

DEFAULT_AI_INSTRUCTIONS = (
    "Look at this image and reply with only a filename, no extension and "
    "no other text. If you can find it as a painting or a poster reply "
    "with: 'Art - <artist> - <title>'. If it is a photo, then reply "
    "with: Photo - <short description of photo>. Otherwise reply with "
    "original filename (without extension). Keep it under 80 characters."
)

# The pre-0.6.4 default.  A stored copy of exactly this text is dropped on
# setup so the new default takes effect; genuinely customised instructions
# are kept.
PREVIOUS_DEFAULT_AI_INSTRUCTIONS = (
    "Look at this image and reply with only a filename, no extension and "
    "no other text: 'Art - <artist> - <title>' for artwork (artist "
    "'Unknown' if unsure), or 'Photo - <short description>' for a "
    "photograph. Keep it under 80 characters."
)


def is_valid_photo_name(filename: str) -> bool:
    """True when the name follows the convention.

    Only a known image extension is stripped: Path.stem would also chop
    names like "Art - C.M. Russell - ..." at the artist's initials.
    """
    stem = re.sub(
        r"\.(jpg|jpeg|png|heic|heif|webp)$", "", filename.strip(),
        flags=re.IGNORECASE,
    )
    return bool(VALID_NAME.match(stem.strip()))


def sanitize_stem(raw: str) -> str:
    """Turn an AI reply into a safe filename stem."""
    stem = str(raw or "").strip().strip('"').strip("'")
    stem = re.sub(
        r"\.(jpg|jpeg|png|heic|heif|webp)$", "", stem, flags=re.IGNORECASE
    )
    stem = re.sub(r"[/\\:*?\"<>|\x00-\x1f]", "-", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .-")
    return stem[:120].strip()


def is_frame_sized(path: str | Path) -> bool:
    """True when the picture is already exactly 3840x2160."""
    try:
        from PIL import Image, ImageOps

        with Image.open(path) as im:
            size = ImageOps.exif_transpose(im).size
        return size == (FRAME_WIDTH, FRAME_HEIGHT)
    except Exception:  # noqa: BLE001 - unreadable (e.g. HEIC) = not ready
        return False


def unique_path(folder: Path, filename: str, keep: Path | None = None) -> Path:
    """A path in folder for filename that does not clobber another file."""
    candidate = folder / filename
    if keep is not None and candidate == keep:
        return candidate
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for number in range(2, 1000):
        candidate = folder / f"{stem} ({number}){suffix}"
        if keep is not None and candidate == keep:
            return candidate
        if not candidate.exists():
            return candidate
    raise ValueError(f"Too many files named {filename}")


def backup_original(src: Path, originals: Path) -> Path:
    """Copy src into originals/ before any treatment; never overwrite."""
    originals.mkdir(parents=True, exist_ok=True)
    dst = unique_path(originals, src.name)
    shutil.copy2(src, dst)
    return dst


def apply_clean(src: Path, new_filename: str, convert: bool) -> Path:
    """Rename and/or convert src in place; return the final path."""
    folder = src.parent
    final = unique_path(folder, new_filename, keep=src)
    if convert:
        tmp = folder / f".cleaning-{src.stem}.jpg"
        convert_image(src, tmp)
        if final != src:
            src.unlink()
        tmp.replace(final)
    elif final != src:
        src.rename(final)
    return final
