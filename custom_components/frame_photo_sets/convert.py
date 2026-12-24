"""FrameReady conversion: the frame_convert routine, inside the integration.

Landscape photos are scaled and cropped to exactly 3840x2160 (crop biased
upward so horizons/heads survive).  Portrait/square photos are kept whole,
centred on a blurred, darkened fill made from the photo itself.  Either
way the file is exactly 3840x2160, so every Frame matte style unlocks.
"""

from __future__ import annotations

from pathlib import Path

FRAME_WIDTH = 3840
FRAME_HEIGHT = 2160


def convert_image(src: str | Path, dst: str | Path) -> str:
    """Convert one photo to 3840x2160 JPEG at ``dst``; return the mode used."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    with Image.open(src) as opened:
        im = ImageOps.exif_transpose(opened).convert("RGB")
    width, height = im.size
    if width / height >= 1.2:  # landscape: cover-crop
        scale = max(FRAME_WIDTH / width, FRAME_HEIGHT / height)
        im = im.resize(
            (round(width * scale), round(height * scale)), Image.LANCZOS
        )
        x = (im.width - FRAME_WIDTH) // 2
        y = int((im.height - FRAME_HEIGHT) * 0.35)
        out = im.crop((x, y, x + FRAME_WIDTH, y + FRAME_HEIGHT))
        mode = "crop"
    else:  # portrait/square: blurred fill, whole photo kept
        scale = max(FRAME_WIDTH / width, FRAME_HEIGHT / height)
        bg = im.resize(
            (round(width * scale), round(height * scale)), Image.LANCZOS
        )
        x, y = (bg.width - FRAME_WIDTH) // 2, (bg.height - FRAME_HEIGHT) // 2
        bg = bg.crop((x, y, x + FRAME_WIDTH, y + FRAME_HEIGHT))
        bg = bg.filter(ImageFilter.GaussianBlur(60))
        bg = ImageEnhance.Brightness(bg).enhance(0.75)
        fg = im.copy()
        fg.thumbnail((FRAME_WIDTH, FRAME_HEIGHT), Image.LANCZOS)
        bg.paste(fg, ((FRAME_WIDTH - fg.width) // 2, (FRAME_HEIGHT - fg.height) // 2))
        out, mode = bg, "fill"
    if out.size != (FRAME_WIDTH, FRAME_HEIGHT):
        raise ValueError(f"converted size {out.size} is not 3840x2160")
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    out.save(dst, "JPEG", quality=90)
    return mode
