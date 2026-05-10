"""Launch the Streamlit segment editor for standalone runs."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> int:
    app_path = Path(__file__).resolve().with_name("editor_app.py")
    cmd = ["streamlit", "run", str(app_path), "--", *sys.argv[1:]]
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
