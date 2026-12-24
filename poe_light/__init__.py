"""NE2 PoE LAN-to-serial client for the lfine light controller."""

from .light import Light
from .transport import LightError

__all__ = ["Light", "LightError"]
