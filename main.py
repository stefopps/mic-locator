"""Mic Locator — Find your microphone with a real-time audio Geiger counter.

A desktop application with:
    - Live waveform and spectrum visualization
    - Hot/Cold Geiger-counter search mode
    - Spatial radar (stereo mic direction finding)
    - Audio recording and playback
    - Clap and snap detection
    - Automatic gain control
    - Dark-themed GUI

Usage:
    python main.py

Build Windows executable:
    pyinstaller --onefile --windowed --name "MicLocator" main.py
"""

import sys
import os

# Ensure local imports work
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gui import MicLocatorApp


def main():
    app = MicLocatorApp()
    app.run()


if __name__ == "__main__":
    main()
