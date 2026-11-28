import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for pkg in ("pas-common", "pas-worker", "control-plane"):
    path = str(ROOT / pkg)
    if path not in sys.path:
        sys.path.insert(0, path)
