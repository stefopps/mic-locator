"""Real-time audio capture engine with FFT, level metering, and transient detection.

Supports both mono (1-channel) and stereo (2-channel) capture.
In stereo mode, also computes spatial localization data via SpatialTracker.
"""

import threading
import time
from collections import deque
from typing import Callable, Optional

import numpy as np
import pyaudio

from spectrum import SpectrumAnalyzer
from spatial import SpatialTracker

# Audio data packet emitted to the GUI callback
AudioFrame = dict


class AudioEngine:
    """Captures microphone audio in a background thread and emits processed frames."""

    def __init__(
        self,
        sample_rate: int = 44100,
        chunk_size: int = 1024,
        channels: int = 1,
        callback: Optional[Callable[[AudioFrame], None]] = None,
    ):
        self.sample_rate = sample_rate
        self.chunk_size = chunk_size
        self.channels = channels

        self._pa: Optional[pyaudio.PyAudio] = None
        self._stream: Optional[pyaudio.Stream] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._callback = callback

        # Audio buffer for waveform display (last ~2 seconds)
        buffer_frames = int(2 * sample_rate / chunk_size) * chunk_size
        self.waveform_buffer: deque[float] = deque(maxlen=buffer_frames)
        self._buffer_lock = threading.Lock()

        # Stereo buffers
        self.waveform_left: deque[float] = deque(maxlen=buffer_frames)
        self.waveform_right: deque[float] = deque(maxlen=buffer_frames)

        # Level metering
        self.rms: float = 0.0
        self.peak: float = 0.0
        self.db: float = -60.0
        self.db_peak: float = -60.0

        # Stereo levels
        self.left_rms: float = 0.0
        self.right_rms: float = 0.0
        self.left_db: float = -60.0
        self.right_db: float = -60.0

        # FFT
        self.spectrum_analyzer = SpectrumAnalyzer(sample_rate, chunk_size)
        self.spectrum_data: np.ndarray = np.zeros(chunk_size // 2 + 1)
        self.band_levels: list[float] = [0.0] * 7
        self.peak_freq: float = 0.0

        # Spatial tracker (stereo only)
        self.spatial: Optional[SpatialTracker] = None
        self.spatial_data: dict = {}
        if channels >= 2:
            self.spatial = SpatialTracker(sample_rate)

        # AGC
        self.agc_enabled: bool = False
        self.agc_target_db: float = -12.0
        self.agc_gain: float = 1.0

        # Transient detection (clap / snap)
        self.clap_detection: bool = False
        self.snap_detection: bool = False
        self._last_transient: float = 0.0
        self._transient_cooldown: float = 0.3

        # Running stats
        self.frames_processed: int = 0
        self.dropped_frames: int = 0

    # ---- Public API --------------------------------------------------

    def start(self, device_index: Optional[int] = None) -> bool:
        """Open the microphone stream and start the capture thread."""
        if self._running:
            return True

        try:
            self._pa = pyaudio.PyAudio()
            self._stream = self._pa.open(
                format=pyaudio.paFloat32,
                channels=self.channels,
                rate=self.sample_rate,
                input=True,
                input_device_index=device_index,
                frames_per_buffer=self.chunk_size,
                stream_callback=self._stream_callback,
            )
        except Exception as e:
            self._last_error = str(e)
            if self._pa:
                self._pa.terminate()
                self._pa = None
            return False

        self._running = True
        self._thread = threading.Thread(target=self._process_loop, daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        """Stop capture and clean up."""
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        if self._stream:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._pa:
            self._pa.terminate()
            self._pa = None

    def set_callback(self, callback: Optional[Callable[[AudioFrame], None]]) -> None:
        self._callback = callback

    def set_stereo(self, enabled: bool) -> bool:
        """Toggle stereo mode. Returns True if supported."""
        if enabled and self.channels < 2:
            return False
        if not enabled:
            self.spatial = None
        elif self.spatial is None:
            self.spatial = SpatialTracker(self.sample_rate)
        return True

    # ---- Internals ---------------------------------------------------

    def _stream_callback(
        self, in_data, frame_count, time_info, status_flags
    ):
        """PyAudio callback — runs in the PortAudio thread."""
        if status_flags:
            self.dropped_frames += 1

        raw = np.frombuffer(in_data, dtype=np.float32).copy()

        if self.channels >= 2 and len(raw) >= self.chunk_size * 2:
            # Deinterleave stereo
            left = raw[0::2]
            right = raw[1::2]

            with self._buffer_lock:
                self.waveform_left.extend(left.tolist())
                self.waveform_right.extend(right.tolist())
                # Combined (mid) for waveform display
                mid = (left + right) * 0.5
                self.waveform_buffer.extend(mid.tolist())

            mono = mid
            left_rms = float(np.sqrt(np.mean(left ** 2)))
            right_rms = float(np.sqrt(np.mean(right ** 2)))
            self.left_rms = left_rms
            self.right_rms = right_rms
            self.left_db = 20 * np.log10(max(left_rms, 1e-10))
            self.right_db = 20 * np.log10(max(right_rms, 1e-10))

            # Spatial localization
            if self.spatial:
                self.spatial_data = self.spatial.process(left, right)
        else:
            mono = raw

            with self._buffer_lock:
                self.waveform_buffer.extend(mono.tolist())

            left_rms = None
            right_rms = None
            self.spatial_data = {}

        # RMS and peak from combined signal
        rms = float(np.sqrt(np.mean(mono ** 2)))
        peak = float(np.max(np.abs(mono)))

        # Apply AGC
        if self.agc_enabled and rms > 1e-10:
            target_linear = 10 ** (self.agc_target_db / 20)
            self.agc_gain = np.clip(target_linear / (rms + 1e-10), 0.1, 10.0)
            rms *= self.agc_gain
            peak *= self.agc_gain

        # dB conversion
        db = 20 * np.log10(max(rms, 1e-10))
        db_peak = 20 * np.log10(max(peak, 1e-10))

        # FFT on combined signal
        spectrum = self.spectrum_analyzer.compute(mono)
        band_levels = self.spectrum_analyzer.get_band_levels(spectrum)
        peak_freq, _ = self.spectrum_analyzer.get_peak_frequency(spectrum)

        # Transient detection
        transient_detected = ""
        now = time.time()
        if self.clap_detection or self.snap_detection:
            if peak > 0.5 and (now - self._last_transient) > self._transient_cooldown:
                crest = peak / (rms + 1e-10)
                if crest > 8.0:
                    if peak > 0.85:
                        transient_detected = "snap" if self.snap_detection else "clap"
                    elif self.clap_detection:
                        transient_detected = "clap"
                if transient_detected:
                    self._last_transient = now

        # Store latest
        self.rms = rms
        self.peak = peak
        self.db = db
        self.db_peak = db_peak
        self.spectrum_data = spectrum
        self.band_levels = band_levels
        self.peak_freq = peak_freq

        frame = {
            "rms": rms,
            "peak": peak,
            "db": db,
            "db_peak": db_peak,
            "spectrum": spectrum,
            "band_levels": band_levels,
            "peak_freq": peak_freq,
            "transient": transient_detected,
            "agc_gain": self.agc_gain,
            "frames_processed": self.frames_processed,
            "left_db": self.left_db,
            "right_db": self.right_db,
            "spatial": self.spatial_data,
        }
        self._last_frame = frame

        self.frames_processed += 1
        return (in_data, pyaudio.paContinue)

    def _process_loop(self) -> None:
        """Background thread: forwards latest frame to the GUI callback."""
        while self._running:
            frame = getattr(self, "_last_frame", None)
            if frame and self._callback:
                try:
                    self._callback(frame)
                except Exception:
                    pass
            time.sleep(0.02)  # ~50 Hz GUI update rate

    def get_waveform_snapshot(self, max_samples: int = 1024) -> list[float]:
        """Return a downsampled copy of the waveform buffer for display."""
        with self._buffer_lock:
            buf = list(self.waveform_buffer)
        if len(buf) <= max_samples:
            return buf
        step = len(buf) / max_samples
        return [buf[int(i * step)] for i in range(max_samples)]

    def get_stereo_waveforms(self, max_samples: int = 1024) -> tuple[list[float], list[float]]:
        """Return downsampled left/right waveforms."""
        with self._buffer_lock:
            left_buf = list(self.waveform_left)
            right_buf = list(self.waveform_right)
        if len(left_buf) <= max_samples:
            return left_buf, right_buf
        step = len(left_buf) / max_samples
        left = [left_buf[int(i * step)] for i in range(max_samples)]
        right = [right_buf[int(i * step)] for i in range(max_samples)]
        return left, right

    def get_level_percent(self) -> float:
        """Return current RMS level as 0.0-1.0 for the hot/cold meter."""
        return np.clip((self.db + 60) / 60, 0.0, 1.0)
