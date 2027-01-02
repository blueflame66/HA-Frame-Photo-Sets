"""Constants for Frame Photo Sets."""

DOMAIN = "frame_photo_sets"

CONF_MEDIA_PLAYER = "media_player"
CONF_ROOT_FOLDER = "root_folder"
CONF_DEFAULT_MATTE = "default_matte_id"
CONF_SLIDESHOW_DURATION = "slideshow_duration"
CONF_SLIDESHOW_SHUFFLE = "slideshow_shuffle"
CONF_THROTTLE = "throttle"
CONF_ADOPT_EXISTING = "adopt_existing"
CONF_SHOW_SIDEBAR = "show_sidebar"

DEFAULT_ROOT_FOLDER = "/media/Frame"
DEFAULT_MATTE_ID = "modernthin_polar"
DEFAULT_SLIDESHOW_DURATION = "3min"
DEFAULT_THROTTLE = 2.0
DEFAULT_SHOW_SIDEBAR = True

# Sidebar panel ("Frame Sets" in the Home Assistant sidebar).
PANEL_URL_PATH = "frame-sets"
PANEL_TITLE = "Frame Sets"
PANEL_ICON = "mdi:image-frame"

SLIDESHOW_DURATIONS = ["off", "3min", "15min", "1h", "12h", "1d", "7d"]

# Matte types/colours the Frame supports (verified via art_get_matte_list
# on Glenn's 2024 Frame, Dec 23 2026).  There is no "automatic" colour.
MATTE_TYPES = [
    "none", "modernthin", "modern", "modernwide", "flexible",
    "shadowbox", "panoramic", "triptych", "mix", "squares",
]
MATTE_COLOURS = [
    "black", "neutral", "antique", "warm", "polar", "sand", "seafoam",
    "sage", "burgandy", "navy", "apricot", "byzantine", "lavender",
    "redorange", "skyblue", "turquoise",
]

SAMSUNG_DOMAIN = "samsungtv_smart"
MY_PHOTOS_CATEGORY = "MY-C0002"
