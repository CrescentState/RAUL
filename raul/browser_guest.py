"""Compatibility launcher for installed browser integrations; implementation: browser/guest.py."""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("browser") / "guest.py"), run_name="__main__")
