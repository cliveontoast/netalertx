import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("collectors/raspberrypi", "receiver", "update_checker", "tools"):
    sys.path.insert(0, str(ROOT / sub))
