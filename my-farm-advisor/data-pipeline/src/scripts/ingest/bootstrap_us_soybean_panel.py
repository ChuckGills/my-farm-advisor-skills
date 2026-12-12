#!/usr/bin/env python3
"""Backwards-compatible entry point for the soybean-belt panel.

The sampler is now crop-agnostic; this wrapper keeps the documented soybean
command working unchanged. Use ``--crop corn`` on
``scripts/ingest/bootstrap_us_crop_panel.py`` for the corn panel.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bootstrap_us_crop_panel import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(default_crop="soybean"))
