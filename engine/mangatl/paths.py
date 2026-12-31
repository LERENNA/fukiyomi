"""Where everything lives. The library is in the user's own folder, not AppData, so it's easy to find and back up."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _data() -> Path:
    if os.environ.get("MT_DATA"):
        return Path(os.environ["MT_DATA"])
    first = Path.home() / "Manga Translator"         # the app's first name: people who started then keep their library
    return first if first.exists() else Path.home() / "Fukiyomi"


def _models() -> Path:
    """Downloaded models live next to the library, so updating the app doesn't throw them away."""
    if os.environ.get("MT_MODELS"):
        return Path(os.environ["MT_MODELS"])
    for p in (ROOT / "models", DATA / "models", DATA / "App" / "models"):
        if (p / "layout").exists():
            return p
    return DATA / "models"


DATA = _data()
MODELS = _models()
