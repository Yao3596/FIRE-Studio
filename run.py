"""Run the src-layout package without installing it."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fire100_inspector.cli import main


raise SystemExit(main())
