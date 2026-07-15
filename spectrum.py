"""FFT spectrum analysis and frequency-band decomposition."""

import numpy as np
from collections import deque
from typing import Tuple, List


class SpectrumAnalyzer:
    """Real-time FFT spectrum analysis for audio chunks."""

    def __init__(self, sample_rate: int = 44100, chunk_size: int = 1024):
        self.sample_rate = sample_rate
        self.chunk_size = chunk_size
        self.fft_size = chunk_size

        # Pre-compute frequency bins (only positive frequencies)
        self.freq_bins = np.fft.rfftfreq(self.fft_size, 1.0 / sample_rate)

        # Smoothing history
        self.smooth_factor = 0.65
        self.prev_magnitudes: np.ndarray | None = None

        # Human-hearing frequency bands (Hz)
        self.band_edges = [20, 60, 250, 500, 2000, 4000, 6000, 20000]
        self.band_labels = ["Sub", "Bass", "LowMid", "Mid", "Presence", "Brilliance", "Air"]

    def compute(self, audio_chunk: np.ndarray) -> np.ndarray:
        """Compute FFT magnitude spectrum from a float32 audio chunk [-1.0, 1.0]."""
        # Apply Hann window to reduce spectral leakage
        window = np.hanning(len(audio_chunk))
        windowed = audio_chunk * window

        # FFT
        fft = np.fft.rfft(windowed)
        magnitude = np.abs(fft)

        # Convert to dB scale (avoid log(0))
        magnitude_db = 20 * np.log10(np.maximum(magnitude, 1e-10))

        # Normalize to 0-1 range for display (map -80dB to 0dB -> 0.0 to 1.0)
        normalized = np.clip((magnitude_db + 80) / 80, 0.0, 1.0)

        # Temporal smoothing
        if self.prev_magnitudes is not None and len(self.prev_magnitudes) == len(normalized):
            normalized = (
                self.smooth_factor * self.prev_magnitudes
                + (1 - self.smooth_factor) * normalized
            )
        self.prev_magnitudes = normalized.copy()

        return normalized

    def get_freq_bins(self) -> np.ndarray:
        return self.freq_bins

    def get_band_levels(self, spectrum: np.ndarray) -> List[float]:
        """Decompose spectrum into human-hearing frequency bands."""
        levels = []
        for i in range(len(self.band_edges) - 1):
            low = self.band_edges[i]
            high = self.band_edges[i + 1]
            mask = (self.freq_bins >= low) & (self.freq_bins < high)
            if mask.any():
                band_val = float(np.mean(spectrum[mask]))
            else:
                band_val = 0.0
            levels.append(band_val)
        return levels

    def get_peak_frequency(self, spectrum: np.ndarray) -> Tuple[float, float]:
        """Return (frequency_hz, magnitude) of the dominant frequency."""
        if len(spectrum) == 0:
            return 0.0, 0.0
        idx = int(np.argmax(spectrum))
        freq = float(self.freq_bins[idx]) if idx < len(self.freq_bins) else 0.0
        mag = float(spectrum[idx])
        return freq, mag
