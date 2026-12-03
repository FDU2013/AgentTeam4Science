"""Project-scoped ScienceManager storage engine."""
from pathlib import Path
import sys

# The installed skills and the source checkout share this sibling layout.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "at-init-team/scripts"))
