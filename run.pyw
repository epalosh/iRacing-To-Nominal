"""Windowless launcher (run with pythonw.exe for no console)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# IMPORTANT: the __main__ == "__main__" guard is required, not cosmetic. The
# Nominal protobuf write stream serializes batches in a ProcessPoolExecutor; on
# Windows those workers re-import this launcher module to bootstrap. Without the
# guard, each worker would re-run main() and boot a full second copy of the app
# (its own Nominal run + a competing video stream).
if __name__ == "__main__":
    from iracing_nominal.app import main

    raise SystemExit(main())
