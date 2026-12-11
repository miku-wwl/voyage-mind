"""Backward-compatible CLI shim for the dedicated maintenance importer."""

import sys
from importlib import import_module
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

main = import_module("maintenance.import_historical_usage").main


if __name__ == "__main__":
    main()
