"""Like dev.py, but as a brand-new PC sees it: no library and no models. http://127.0.0.1:8766/#t=dev"""
import os
from pathlib import Path
new = Path(__file__).resolve().parents[1] / "build" / "newpc"
os.environ.update(MT_TOKEN="dev", MT_PORT="8766", MT_DATA=str(new), MT_MODELS=str(new / "models"))
from mangatl.server import main
main()
