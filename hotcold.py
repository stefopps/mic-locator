"""Hot/Cold Geiger-counter search mode for locating microphones."""

import time
import math
from collections import deque
from typing import Callable, Optional


class HotColdEngine:
    """Tracks audio signal strength over time and provides Geiger-counter feedback.

    As the user moves closer to the microphone source, the signal increases
    and the beep rate accelerates — like a metal detector or Geiger counter.
    """

    def __init__(self):
        # Signal history for smoothing
        self.history: deque[float] = deque(maxlen=30)
        self.current_level: float = 0.0
        self.smoothed_level: float = 0.0

        # Peak tracking
        self.peak_held: float = 0.0
        self.peak_hold_time: float = 0.0
        self.peak_hold_duration: float = 2.0  # seconds to hold peak

        # Beep state
        self.beep_enabled: bool = True
        self.last_beep_time: float = 0.0
        self.beep_cooldown: float = 0.05
        self.base_interval: float = 1.0     # beep interval at 0% signal
        self.min_interval: float = 0.05     # beep interval at 100% signal

        # Range zones
        self.zone_names = {
            (0, 10): "COLD — barely there",
            (10, 25): "WARM — getting closer",
            (25, 50): "HOT — signal rising",
            (50, 75): "VERY HOT — almost there",
            (75, 95): "BOILING — you're on it",
            (95, 100): "FOUND IT!",
        }

        # Callbacks
        self.on_beep: Optional[Callable[[float, str], None]] = None
        self.on_zone_change: Optional[Callable[[str, str], None]] = None
        self._last_zone: str = ""

    def feed(self, db_level: float) -> None:
        """Feed a new dB measurement into the engine."""
        # Convert dB (-60 to 0) to 0-100%
        percent = max(0.0, min(100.0, (db_level + 60) / 60 * 100))

        self.history.append(percent)
        self.current_level = percent

        # Exponential moving average smoothing
        alpha = 0.3
        if not self.smoothed_level:
            self.smoothed_level = percent
        else:
            self.smoothed_level = alpha * percent + (1 - alpha) * self.smoothed_level

        # Peak hold
        now = time.time()
        if self.smoothed_level > self.peak_held or (now - self.peak_hold_time) > self.peak_hold_duration:
            self.peak_held = self.smoothed_level
            self.peak_hold_time = now

        # Zone check
        zone = self._get_zone(self.smoothed_level)
        if zone != self._last_zone:
            self._last_zone = zone
            if self.on_zone_change:
                self.on_zone_change(zone, self.zone_names.get(zone, ""))

    def should_beep(self, now: Optional[float] = None) -> bool:
        """Return True if a beep should play now."""
        if not self.beep_enabled:
            return False

        if now is None:
            now = time.time()

        # Beep interval decreases as signal increases (Geiger counter effect)
        t = self.smoothed_level / 100.0
        interval = self.base_interval - t * (self.base_interval - self.min_interval)
        interval = max(self.min_interval, interval)

        if (now - self.last_beep_time) >= interval:
            self.last_beep_time = now
            return True
        return False

    def get_beep_frequency(self) -> float:
        """Return beep tone frequency based on signal strength (higher = faster beeps)."""
        t = self.smoothed_level / 100.0
        return 400.0 + t * 2000.0

    def get_beep_interval(self) -> float:
        t = self.smoothed_level / 100.0
        return self.base_interval - t * (self.base_interval - self.min_interval)

    def get_bar_count(self, total: int = 20) -> int:
        """How many bars to draw for the current level."""
        return int(self.smoothed_level / 100 * total)

    def _get_zone(self, percent: float) -> str:
        for (lo, hi), name in self.zone_names.items():
            if lo <= percent < hi:
                return name
        return "FOUND IT!"

    def reset(self) -> None:
        self.history.clear()
        self.current_level = 0.0
        self.smoothed_level = 0.0
        self.peak_held = 0.0
        self.peak_hold_time = 0.0
        self._last_zone = ""
