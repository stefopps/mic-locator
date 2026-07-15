"""Stereo sound source localization — direction of arrival estimation.

Uses Interaural Level Difference (ILD) and Interaural Time Difference (ITD)
to estimate the bearing angle of a sound source from a stereo microphone.

Architecture:
  ILD  → rough left/right quadrant (amplitude comparison)
  ITD  → precise angle via cross-correlation
  Combined → weighted bearing estimate with confidence score
"""

import math
from collections import deque
from typing import Tuple, Optional

import numpy as np


class SpatialTracker:
    """Tracks the direction of a sound source in real-time using stereo audio."""

    def __init__(self, sample_rate: int = 44100):
        self.sample_rate = sample_rate
        self.speed_of_sound = 343.0  # m/s at 20°C

        # Assumed microphone spacing (meters) — typical laptop stereo mics ~10-25cm
        self.mic_spacing = 0.15  # 15cm default

        # Current estimates
        self.bearing_deg: float = 0.0      # -90 (hard left) to +90 (hard right)
        self.confidence: float = 0.0       # 0.0 (no signal) to 1.0 (locked)
        self.ild_db: float = 0.0           # positive = louder on right
        self.itd_samples: float = 0.0      # positive = right channel leads

        # Smoothing
        self.bearing_history: deque[float] = deque(maxlen=10)
        self.history_len: int = 10

        # Energy tracking
        self.left_rms: float = 0.0
        self.right_rms: float = 0.0
        self.combined_db: float = -60.0

        # Visualization
        self.quadrant: str = "center"  # left, center-left, center, center-right, right
        self.distance_estimate: str = ""  # "near", "mid", "far" based on amplitude

    def process(self, left_channel: np.ndarray, right_channel: np.ndarray) -> dict:
        """Process a stereo audio frame and return spatial metadata.

        Args:
            left_channel: float32 samples [-1.0, 1.0]
            right_channel: float32 samples [-1.0, 1.0]

        Returns:
            dict with bearing_deg, confidence, ild_db, itd_samples, quadrant, etc.
        """
        if len(left_channel) == 0 or len(right_channel) == 0:
            return self._empty_result()

        # ---- Energy levels ----
        left_rms = float(np.sqrt(np.mean(left_channel ** 2)))
        right_rms = float(np.sqrt(np.mean(right_channel ** 2)))

        self.left_rms = left_rms
        self.right_rms = right_rms

        combined_rms = max(left_rms, right_rms)

        # Overall level
        self.combined_db = 20 * np.log10(max(combined_rms, 1e-10))

        # Skip processing if signal is too quiet
        if combined_rms < 0.0005:  # below ~-66 dB
            return self._empty_result()

        # ---- ILD: amplitude difference ----
        ild = 20 * np.log10(max(right_rms, 1e-10) / max(left_rms, 1e-10))
        self.ild_db = ild

        # ---- ITD: time difference via cross-correlation ----
        itd = self._compute_itd(left_channel, right_channel)
        self.itd_samples = itd

        # ---- Bearing estimation ----
        bearing, confidence = self._estimate_bearing(ild, itd)

        # Smooth bearing
        self.bearing_history.append(bearing)
        if len(self.bearing_history) >= 3:
            bearing = float(np.median(list(self.bearing_history)[-5:]))

        self.bearing_deg = bearing
        self.confidence = confidence

        # Quadrant determination
        self.quadrant = self._get_quadrant(bearing)

        # Distance estimate from amplitude
        if self.combined_db > -20:
            self.distance_estimate = "near"
        elif self.combined_db > -40:
            self.distance_estimate = "mid"
        else:
            self.distance_estimate = "far"

        return {
            "bearing_deg": self.bearing_deg,
            "confidence": self.confidence,
            "ild_db": self.ild_db,
            "itd_samples": self.itd_samples,
            "quadrant": self.quadrant,
            "distance": self.distance_estimate,
            "left_rms": self.left_rms,
            "right_rms": self.right_rms,
            "combined_db": self.combined_db,
        }

    def _compute_itd(self, left: np.ndarray, right: np.ndarray) -> float:
        """Compute interaural time difference via cross-correlation.

        Returns delay in samples: positive = right channel leads.
        """
        max_delay = int(self.mic_spacing / self.speed_of_sound * self.sample_rate)
        max_delay = min(max_delay, len(left) // 4)  # sanity cap

        # Use generalized cross-correlation with phase transform (GCC-PHAT)
        # for better robustness against noise
        n = len(left)
        L = np.fft.rfft(left)
        R = np.fft.rfft(right)

        # GCC-PHAT: normalize magnitudes
        cross = L * np.conj(R)
        mag = np.abs(cross)
        mag[mag < 1e-10] = 1e-10
        cross_phat = cross / mag

        # Inverse FFT to get correlation
        corr = np.fft.irfft(cross_phat)

        # Only search within the physically possible delay range
        if max_delay > 0:
            center = 0
            lo = max(0, center - max_delay)
            hi = min(len(corr), center + max_delay + 1)
            search = corr[lo:hi]
            peak_idx = int(np.argmax(np.abs(search)))
            # Convert back to sample offset (positive = right leads)
            itd = peak_idx - (max_delay if lo > 0 else 0)
        else:
            itd = 0.0

        return float(itd)

    def _estimate_bearing(self, ild_db: float, itd_samples: float) -> Tuple[float, float]:
        """Combine ILD and ITD into a bearing angle with confidence.

        Returns (bearing_degrees, confidence 0-1).
        """
        # ITD → angle estimate
        # Maximum ITD occurs when sound arrives from directly left or right
        max_itd_s = self.mic_spacing / self.speed_of_sound
        max_itd_samples = max_itd_s * self.sample_rate

        if max_itd_samples > 0:
            # Clamp ITD to physically possible range
            itd_clamped = np.clip(itd_samples, -max_itd_samples, max_itd_samples)
            itd_angle = math.asin(itd_clamped / max_itd_samples) * 180.0 / math.pi
        else:
            itd_angle = 0.0

        # ILD → angle estimate (simplified: amplitude roughly maps to azimuth)
        # Max ILD for a source at 90° is ~15-20 dB for head shadow
        ild_clamped = np.clip(ild_db, -20, 20)
        ild_angle = ild_clamped / 20.0 * 90.0

        # Weighted combination (ITD more reliable at low freq, ILD at high freq)
        # For broadband speech, weight ITD higher
        bearing = 0.65 * itd_angle + 0.35 * ild_angle

        # Confidence based on signal level and agreement between ILD/ITD
        level_conf = min(1.0, (self.combined_db + 60) / 50)  # -60 to -10 dB range

        # Agreement between ILD and ITD estimates
        angle_diff = abs(itd_angle - ild_angle)
        agreement = max(0.0, 1.0 - angle_diff / 60.0)  # 60° diff = 0 agreement

        confidence = 0.4 * level_conf + 0.6 * agreement

        return bearing, confidence

    def _get_quadrant(self, bearing: float) -> str:
        if bearing < -40:
            return "hard-left"
        elif bearing < -15:
            return "left"
        elif bearing < -4:
            return "slight-left"
        elif bearing <= 4:
            return "center"
        elif bearing <= 15:
            return "slight-right"
        elif bearing <= 40:
            return "right"
        else:
            return "hard-right"

    def _empty_result(self) -> dict:
        return {
            "bearing_deg": 0.0,
            "confidence": 0.0,
            "ild_db": 0.0,
            "itd_samples": 0.0,
            "quadrant": "silence",
            "distance": "none",
            "left_rms": 0.0,
            "right_rms": 0.0,
            "combined_db": -60.0,
        }

    def reset(self):
        self.bearing_history.clear()
        self.bearing_deg = 0.0
        self.confidence = 0.0
        self.ild_db = 0.0
        self.itd_samples = 0.0
        self.quadrant = "center"
        self.distance_estimate = ""
