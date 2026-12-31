"""Where everything lives. The library is in the user's own folder, not AppData, so it's easy to find and back up."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = Path(os.environ.get("MT_MODELS", ROOT / "models"))
DATA = Path(os.environ.get("MT_DATA", Path.home() / "Manga Translator"))
