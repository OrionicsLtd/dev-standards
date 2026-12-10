"""Launch the advisories package by path, so it never imports from the repository being scanned."""

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from advisories.cli import main  # noqa: E402 - the path must be set before the import

sys.exit(main(sys.argv[1:], datetime.date.today()))
