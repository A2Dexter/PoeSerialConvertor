#!/usr/bin/env python3
"""Interactive / one-shot / soak lfine LED smoke test via NE2 + poe_light.

Requires NE2 serial baud **9600 8N1**. poe_light does not set baud;
use ``python3 scripts/set_ne2_baud.py 9600`` if needed.
"""

from __future__ import annotations

from _smoke_common import main

if __name__ == "__main__":
    raise SystemExit(main())
