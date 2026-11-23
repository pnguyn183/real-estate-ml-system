"""Shared visual constants and stylesheet loading for the Streamlit shell."""
from homenest.paths import PROJECT_ROOT


PROPERTY_ASSETS = PROJECT_ROOT / "assets" / "properties"


PROPERTY_PHOTOS = (
    PROPERTY_ASSETS / "modern-home.jpg",
    PROPERTY_ASSETS / "interior-living.jpg",
    PROPERTY_ASSETS / "garden-home.jpg",
)


HERO_PHOTO = PROPERTY_PHOTOS[0]


LOGIN_PHOTO = PROPERTY_ASSETS / "hero-residence.jpg"


PROPERTY_TYPES = ["Căn hộ", "Nhà phố", "Đất nền", "Biệt thự", "Khác"]


ASSETS_DIR = PROJECT_ROOT / "assets"


def icon(name):
    return f":material/{name}:"


def stylesheet(*names):
    """Inline one or more files from assets/ as a single <style> block."""
    return "<style>" + "\n".join(
        (ASSETS_DIR / name).read_text(encoding="utf-8") for name in names) + "</style>"
