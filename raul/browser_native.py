"""Compatibility launcher for installed browser integrations; implementation: browser/native.py."""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("browser") / "native.py"), run_name="__main__")
