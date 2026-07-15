"""Windows microphone device enumeration and selection."""

import pyaudio
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class AudioDevice:
    """Represents a single audio input device."""
    index: int
    name: str
    max_input_channels: int
    default_sample_rate: int
    host_api: str
    is_default: bool = False

    @property
    def display_name(self) -> str:
        label = self.name
        if self.is_default:
            label += " (Default)"
        if len(label) > 58:
            label = label[:55] + "..."
        return label


@dataclass
class DeviceManager:
    """Manages Windows audio input device enumeration."""

    devices: List[AudioDevice] = field(default_factory=list)
    default_index: int = 0
    _pa: Optional[pyaudio.PyAudio] = None

    def scan(self) -> List[AudioDevice]:
        """Enumerate all available input devices."""
        if self._pa is None:
            self._pa = pyaudio.PyAudio()

        self.devices.clear()

        try:
            default_host = self._pa.get_default_host_api_info()
            default_input_idx = default_host.get("defaultInputDevice", None)
        except Exception:
            default_input_idx = None

        for i in range(self._pa.get_device_count()):
            try:
                info = self._pa.get_device_info_by_index(i)
            except Exception:
                continue

            if info.get("maxInputChannels", 0) <= 0:
                continue

            host_api_idx = info.get("hostApi", 0)
            try:
                host_api_info = self._pa.get_host_api_info_by_index(host_api_idx)
                host_name = host_api_info.get("name", "Unknown")
            except Exception:
                host_name = "Unknown"

            device = AudioDevice(
                index=i,
                name=info.get("name", f"Device {i}"),
                max_input_channels=info.get("maxInputChannels", 0),
                default_sample_rate=int(info.get("defaultSampleRate", 44100)),
                host_api=host_name,
                is_default=(i == default_input_idx),
            )
            self.devices.append(device)

        if self.devices:
            defaults = [d for d in self.devices if d.is_default]
            if defaults:
                self.default_index = defaults[0].index
            else:
                self.default_index = self.devices[0].index

        return self.devices

    def get_device(self, index: int) -> Optional[AudioDevice]:
        for d in self.devices:
            if d.index == index:
                return d
        return None

    def refresh(self) -> List[AudioDevice]:
        """Re-scan devices (e.g., after plugging in a new mic)."""
        if self._pa is not None:
            self._pa.terminate()
            self._pa = None
        return self.scan()

    def close(self):
        if self._pa is not None:
            self._pa.terminate()
            self._pa = None

    def get_pyaudio(self) -> pyaudio.PyAudio:
        if self._pa is None:
            self._pa = pyaudio.PyAudio()
        return self._pa
