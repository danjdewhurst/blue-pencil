import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "blue-pencil"
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(ROOT / "evals"))
