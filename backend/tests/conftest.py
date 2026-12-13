"""src/ をimportできるようにする(pyproject.toml を触らずに済ませる)。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))