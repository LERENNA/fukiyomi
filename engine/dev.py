"""Runs the engine for development in an ordinary browser: http://127.0.0.1:8765/#t=dev. Uses build/data, never the real library."""
import os
from pathlib import Path
os.environ.update(MT_TOKEN="dev", MT_PORT="8765")
os.environ.setdefault("MT_DATA", str(Path(__file__).resolve().parents[1] / "build" / "data"))
from mangatl.server import main
main()
