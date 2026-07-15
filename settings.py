"""Persistent settings management via JSON."""

import json
import os
from pathlib import Path
from typing import Any


SETTINGS_FILE = Path(__file__).parent / "mic_locator_settings.json"

DEFAULTS = {
    "device_index": -1,
    "sample_rate": 44100,
    "chunk_size": 1024,
    "hotcold_threshold": -30,
    "hotcold_beep_enabled": True,
    "hotcold_interval_ms": 50,
    "agc_enabled": False,
    "agc_target_db": -12,
    "clap_detection": False,
    "snap_detection": False,
    "recording_format": "wav",
    "window_geometry": "1000x700",
    "theme": "dark",
}


def load() -> dict[str, Any]:
    """Load settings from disk, merging with defaults."""
    settings = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            settings.update(saved)
        except (json.JSONDecodeError, OSError):
            pass
    return settings


def save(settings: dict[str, Any]) -> None:
    """Persist settings to disk."""
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, default=str)
    except OSError:
        pass


def update(key: str, value: Any) -> None:
    """Convenience: update a single key and save."""
    s = load()
    s[key] = value
    save(s)
