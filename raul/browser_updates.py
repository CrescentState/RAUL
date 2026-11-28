"""Compatibility launcher for installed browser integrations; implementation: browser/updates.py."""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("browser") / "updates.py"), run_name="__main__")
