import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for p in [
    ROOT,
    ROOT / "digital_twin" / "libs",
    ROOT / "digital_twin" / "literature_300l" / "scripts",
    ROOT / "peptide",
    ROOT / "peptide" / "libs",
    ROOT / "virtual_cell",
    ROOT / "assistant" / "modules",
]:
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
