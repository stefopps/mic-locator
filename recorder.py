"""Audio recording to WAV and playback engine."""

import os
import wave
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pyaudio


RECORDINGS_DIR = Path(__file__).parent / "recordings"


class Recorder:
    """Records raw PCM audio to WAV files and plays them back."""

    def __init__(self, sample_rate: int = 44100, channels: int = 1):
        self.sample_rate = sample_rate
        self.channels = channels

        self._pa: Optional[pyaudio.PyAudio] = None
        self._stream: Optional[pyaudio.Stream] = None
        self._recording = False
        self._playing = False

        # Ring buffer for continuous pre-record
        self.pre_buffer_duration: float = 5.0  # seconds
        pre_frames = int(self.pre_buffer_duration * sample_rate)
        self._ring_buffer: deque[float] = deque(maxlen=pre_frames)
        self._record_frames: list[bytes] = []
        self._record_file: Optional[wave.Wave_write] = None

        # Event callbacks
        self.on_state_change: Optional[Callable[[str], None]] = None

        # Recording metadata
        self.current_recording_path: Optional[str] = None
        self.recordings: list[dict] = []

    def open(self) -> None:
        self._pa = pyaudio.PyAudio()

    def close(self) -> None:
        self.stop_recording()
        self.stop_playback()
        if self._pa:
            self._pa.terminate()
            self._pa = None

    def feed_ring_buffer(self, samples: np.ndarray) -> None:
        """Feed audio samples into the pre-record ring buffer."""
        if self._recording:
            # Also write to active recording
            raw = (samples * 32767).astype(np.int16).tobytes()
            self._record_frames.append(raw)
        else:
            self._ring_buffer.extend(samples.tolist())

    def start_recording(self) -> Optional[str]:
        """Begin recording. Creates a timestamped WAV file."""
        if self._recording:
            return self.current_recording_path

        RECORDINGS_DIR.mkdir(exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"mic_locator_{timestamp}.wav"
        self.current_recording_path = str(RECORDINGS_DIR / filename)

        # Flush ring buffer into the recording
        ring_samples = list(self._ring_buffer)
        ring_raw = (np.array(ring_samples, dtype=np.float32) * 32767).astype(np.int16).tobytes()
        self._record_frames = [ring_raw]

        try:
            self._record_file = wave.open(self.current_recording_path, "wb")
            self._record_file.setnchannels(self.channels)
            self._record_file.setsampwidth(2)  # 16-bit
            self._record_file.setframerate(self.sample_rate)
        except Exception as e:
            self.current_recording_path = None
            return None

        self._recording = True
        if self.on_state_change:
            self.on_state_change("recording")
        return self.current_recording_path

    def stop_recording(self) -> Optional[str]:
        """Stop recording and finalize the WAV file."""
        if not self._recording:
            return None

        self._recording = False

        # Write all buffered frames
        if self._record_file:
            for frame in self._record_frames:
                self._record_file.writeframes(frame)
            self._record_file.close()
            self._record_file = None
        self._record_frames.clear()

        # Register recording
        path = self.current_recording_path
        if path and os.path.exists(path):
            size_kb = os.path.getsize(path) / 1024
            self.recordings.append({
                "path": path,
                "name": os.path.basename(path),
                "size_kb": round(size_kb, 1),
                "date": datetime.now().isoformat(),
            })

        if self.on_state_change:
            self.on_state_change("idle")
        return path

    def play_file(self, filepath: str) -> bool:
        """Play a WAV file through the default output device."""
        if self._playing:
            self.stop_playback()

        if not os.path.exists(filepath):
            return False

        try:
            wf = wave.open(filepath, "rb")
        except Exception:
            return False

        def _play_thread():
            try:
                stream = self._pa.open(
                    format=self._pa.get_format_from_width(wf.getsampwidth()),
                    channels=wf.getnchannels(),
                    rate=wf.getframerate(),
                    output=True,
                )
                chunk = 1024
                data = wf.readframes(chunk)
                while data and self._playing:
                    stream.write(data)
                    data = wf.readframes(chunk)
                stream.stop_stream()
                stream.close()
            except Exception:
                pass
            finally:
                wf.close()
                self._playing = False
                if self.on_state_change:
                    self.on_state_change("idle")

        self._playing = True
        if self.on_state_change:
            self.on_state_change("playing")
        threading.Thread(target=_play_thread, daemon=True).start()
        return True

    def stop_playback(self) -> None:
        self._playing = False

    @property
    def is_recording(self) -> bool:
        return self._recording

    @property
    def is_playing(self) -> bool:
        return self._playing
