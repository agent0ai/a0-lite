"""The tests import A0 Lite the way it imports itself: from inside its folder."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "a0lite"))
