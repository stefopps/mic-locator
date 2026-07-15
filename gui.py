"""Mic Locator GUI — dark-themed multi-tab interface with real-time audio visualization."""

import math
import os
import threading
import time
import winsound
from pathlib import Path
from tkinter import Canvas

import customtkinter as ctk

from audio import AudioEngine
from devices import DeviceManager
from hotcold import HotColdEngine
from recorder import Recorder
from settings import load as load_settings, save as save_settings


# ---- Color palette (dark theme) ----
BG = "#0d1117"
CARD = "#161b22"
BORDER = "#30363d"
ACCENT = "#58a6ff"
ACCENT_HOVER = "#79c0ff"
GREEN = "#3fb950"
YELLOW = "#d29922"
ORANGE = "#db6d28"
RED = "#f85149"
WHITE = "#c9d1d9"
MUTED = "#8b949e"
FONT = ("Segoe UI", 11)
FONT_SM = ("Segoe UI", 9)
FONT_LG = ("Segoe UI", 14, "bold")
FONT_XL = ("Segoe UI", 28, "bold")
FONT_MONO = ("Consolas", 10)


def set_ctk_colors():
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")


class WaveformCanvas(Canvas):
    """Custom canvas that draws a scrolling waveform."""

    def __init__(self, parent, **kwargs):
        super().__init__(
            parent,
            bg=CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            **kwargs,
        )
        self.samples: list[float] = []

    def update_waveform(self, samples: list[float]):
        self.samples = samples
        self._redraw()

    def _redraw(self):
        self.delete("wave")
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 10 or h < 10 or not self.samples:
            return

        mid = h / 2
        n = len(self.samples)
        if n < 2:
            return

        points = []
        for i, val in enumerate(self.samples):
            x = i / (n - 1) * w
            y = mid - val * mid * 0.9
            points.extend([x, y])

        if len(points) >= 4:
            self.create_line(points, fill=ACCENT, width=1, tags="wave", smooth=True)

        # Zero line
        self.create_line(0, mid, w, mid, fill=MUTED, dash=(4, 4), tags="wave")


class SpectrumCanvas(Canvas):
    """Custom canvas that draws a frequency spectrum."""

    def __init__(self, parent, **kwargs):
        super().__init__(
            parent,
            bg=CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            **kwargs,
        )
        self.spectrum: list[float] = []

    def update_spectrum(self, spectrum):
        self.spectrum = list(spectrum) if hasattr(spectrum, '__iter__') else []
        self._redraw()

    def _redraw(self):
        self.delete("spec")
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 10 or h < 10 or not self.spectrum:
            return

        n = len(self.spectrum)
        bar_w = max(1, w / n)
        for i, val in enumerate(self.spectrum):
            if val < 0.01:
                continue
            x0 = i * bar_w
            x1 = x0 + bar_w - 1
            bar_h = val * (h - 2)
            y0 = h - bar_h
            y1 = h

            # Color gradient by frequency position
            t = i / n
            if t < 0.2:
                color = "#3fb950"
            elif t < 0.5:
                color = "#58a6ff"
            elif t < 0.8:
                color = "#d29922"
            else:
                color = "#f85149"

            self.create_rectangle(x0, y0, x1, y1, fill=color, outline="", tags="spec")


class SpatialRadarCanvas(Canvas):
    """Custom canvas that draws a spatial localization radar/compass."""

    def __init__(self, parent, **kwargs):
        super().__init__(
            parent,
            bg=CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            **kwargs,
        )
        self.bearing_deg: float = 0.0
        self.confidence: float = 0.0
        self.left_db: float = -60.0
        self.right_db: float = -60.0
        self.quadrant: str = "center"
        self.distance: str = ""

    def update_spatial(self, spatial_data: dict, left_db: float, right_db: float):
        if spatial_data:
            self.bearing_deg = spatial_data.get("bearing_deg", 0.0)
            self.confidence = spatial_data.get("confidence", 0.0)
            self.quadrant = spatial_data.get("quadrant", "center")
            self.distance = spatial_data.get("distance", "")
        self.left_db = left_db
        self.right_db = right_db
        self._redraw()

    def _redraw(self):
        self.delete("radar")
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 20 or h < 20:
            return

        cx, cy = w / 2, h / 2
        radius = min(cx, cy) - 30

        # Background circles
        for r_frac in [0.33, 0.66, 1.0]:
            r = radius * r_frac
            self.create_oval(cx - r, cy - r, cx + r, cy + r,
                             outline="#21262d", width=1, tags="radar")

        # Cross hairs
        self.create_line(30, cy, w - 30, cy, fill="#21262d", width=1, tags="radar")
        self.create_line(cx, 30, cx, h - 30, fill="#21262d", width=1, tags="radar")

        # Direction labels
        self.create_text(cx, 20, text="FRONT", fill=MUTED, font=("Segoe UI", 7), tags="radar")
        self.create_text(cx, h - 20, text="BACK", fill=MUTED, font=("Segoe UI", 7), tags="radar")
        self.create_text(20, cy, text="L", fill=GREEN, font=("Segoe UI", 9, "bold"), tags="radar")
        self.create_text(w - 20, cy, text="R", fill=ACCENT, font=("Segoe UI", 9, "bold"), tags="radar")

        # Bearing needle
        angle_rad = math.radians(-self.bearing_deg + 90)
        confidence = max(0.1, self.confidence)

        tip_x = cx + radius * confidence * math.cos(angle_rad)
        tip_y = cy - radius * confidence * math.sin(angle_rad)

        base_r = 15
        base_x1 = cx + base_r * math.sin(angle_rad)
        base_y1 = cy + base_r * math.cos(angle_rad)
        base_x2 = cx - base_r * math.sin(angle_rad)
        base_y2 = cy - base_r * math.cos(angle_rad)

        # Needle color based on confidence
        if confidence > 0.7:
            needle_color = GREEN
            needle_width = 3
        elif confidence > 0.3:
            needle_color = YELLOW
            needle_width = 2
        else:
            needle_color = MUTED
            needle_width = 1

        self.create_polygon(
            tip_x, tip_y, base_x1, base_y1, base_x2, base_y2,
            fill=needle_color, outline=needle_color, tags="radar",
        )

        # Center dot
        self.create_oval(cx - 4, cy - 4, cx + 4, cy + 4,
                         fill=needle_color, outline="", tags="radar")

        # L/R level indicators (sidebars)
        bar_w = 8
        bar_h = 120
        bar_y0 = cy - bar_h / 2

        # Left level
        left_pct = max(0.0, min(1.0, (self.left_db + 60) / 60))
        left_h = bar_h * left_pct
        self.create_rectangle(10, cy + bar_h / 2 - left_h, 10 + bar_w, cy + bar_h / 2,
                              fill=GREEN if left_pct > 0.3 else MUTED, outline="", tags="radar")
        self.create_rectangle(10, bar_y0, 10 + bar_w, cy + bar_h / 2,
                              outline="#21262d", width=1, tags="radar")

        # Right level
        right_pct = max(0.0, min(1.0, (self.right_db + 60) / 60))
        right_h = bar_h * right_pct
        self.create_rectangle(w - 10 - bar_w, cy + bar_h / 2 - right_h, w - 10, cy + bar_h / 2,
                              fill=ACCENT if right_pct > 0.3 else MUTED, outline="", tags="radar")
        self.create_rectangle(w - 10 - bar_w, bar_y0, w - 10, cy + bar_h / 2,
                              outline="#21262d", width=1, tags="radar")


class MicLocatorApp:
    """Main application window."""

    def __init__(self):
        set_ctk_colors()
        self.settings = load_settings()

        self.root = ctk.CTk()
        self.root.title("Mic Locator")
        self.root.geometry(self.settings.get("window_geometry", "1060x720"))
        self.root.minsize(800, 560)
        self.root.configure(fg_color=BG)

        # ---- Audio engine ----
        self.engine = AudioEngine(
            sample_rate=self.settings.get("sample_rate", 44100),
            chunk_size=self.settings.get("chunk_size", 1024),
            channels=2,  # stereo for spatial tracking
            callback=self._on_audio_data,
        )

        # ---- Device manager ----
        self.devices = DeviceManager()
        self.devices.scan()

        # ---- Hot/Cold engine ----
        self.hotcold = HotColdEngine()
        self.hotcold.beep_enabled = self.settings.get("hotcold_beep_enabled", True)

        # ---- Recorder ----
        self.recorder = Recorder()
        self.recorder.open()

        # ---- State ----
        self._active = True
        self._hotcold_active = False
        self._paused = False
        self._last_beep = 0.0
        self._transient_flash = ""

        # ---- Build UI ----
        self._build_device_bar()
        self._build_tabs()
        self._build_status_bar()

        # ---- Start ----
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._auto_start)
        self.root.after(50, self._update_loop)

    # ==================================================================
    #  UI CONSTRUCTION
    # ==================================================================

    def _build_device_bar(self):
        """Top bar: device selector + controls."""
        bar = ctk.CTkFrame(self.root, fg_color=CARD, corner_radius=6)
        bar.pack(fill="x", padx=8, pady=(8, 0))

        ctk.CTkLabel(bar, text="Mic:", font=FONT_SM, text_color=MUTED).pack(side="left", padx=(10, 4))

        self.device_var = ctk.StringVar()
        device_names = [d.display_name for d in self.devices.devices]
        if not device_names:
            device_names = ["No microphones found"]

        self.device_menu = ctk.CTkOptionMenu(
            bar,
            values=device_names,
            variable=self.device_var,
            font=FONT_SM,
            fg_color=CARD,
            button_color=ACCENT,
            dropdown_fg_color=CARD,
            command=self._on_device_change,
        )
        self.device_menu.pack(side="left", padx=4, pady=6)

        # Set default device
        default = next((d for d in self.devices.devices if d.is_default), None)
        if default:
            self.device_var.set(default.display_name)
        elif device_names:
            self.device_var.set(device_names[0])

        # Refresh button
        self.refresh_btn = ctk.CTkButton(
            bar, text="Refresh", font=FONT_SM, width=70, height=28,
            fg_color=CARD, border_color=BORDER, border_width=1,
            hover_color="#21262d", command=self._refresh_devices,
        )
        self.refresh_btn.pack(side="left", padx=6)

        # AGC toggle
        self.agc_var = ctk.BooleanVar(value=self.settings.get("agc_enabled", False))
        self.agc_check = ctk.CTkCheckBox(
            bar, text="AGC", font=FONT_SM, variable=self.agc_var,
            command=self._toggle_agc, width=50,
        )
        self.agc_check.pack(side="left", padx=8)

        # Clap detection
        self.clap_var = ctk.BooleanVar(value=self.settings.get("clap_detection", False))
        self.clap_check = ctk.CTkCheckBox(
            bar, text="Clap", font=FONT_SM, variable=self.clap_var,
            command=self._toggle_clap, width=50,
        )
        self.clap_check.pack(side="left", padx=4)

        # Snap detection
        self.snap_var = ctk.BooleanVar(value=self.settings.get("snap_detection", False))
        self.snap_check = ctk.CTkCheckBox(
            bar, text="Snap", font=FONT_SM, variable=self.snap_var,
            command=self._toggle_snap, width=50,
        )
        self.snap_check.pack(side="left", padx=4)

        # Pause button
        self.pause_btn = ctk.CTkButton(
            bar, text="Pause", font=FONT_SM, width=60, height=28,
            fg_color=CARD, border_color=BORDER, border_width=1,
            hover_color="#21262d", command=self._toggle_pause,
        )
        self.pause_btn.pack(side="right", padx=(0, 10))

    def _build_tabs(self):
        """Main tabbed interface."""
        self.tabview = ctk.CTkTabview(
            self.root,
            fg_color=CARD,
            segmented_button_fg_color=BG,
            segmented_button_selected_color=ACCENT,
            segmented_button_unselected_color=BG,
        )
        self.tabview.pack(fill="both", expand=True, padx=8, pady=8)

        self.tab_monitor = self.tabview.add("  Monitor  ")
        self.tab_hotcold = self.tabview.add("  Hot/Cold  ")
        self.tab_spatial = self.tabview.add("  Spatial  ")
        self.tab_record = self.tabview.add("  Record  ")

        self._build_monitor_tab()
        self._build_hotcold_tab()
        self._build_spatial_tab()
        self._build_record_tab()

    def _build_monitor_tab(self):
        """Monitor tab: waveform + spectrum + level meter."""
        parent = self.tab_monitor

        # Top row: waveform (takes 60%)
        top_frame = ctk.CTkFrame(parent, fg_color="transparent")
        top_frame.pack(fill="both", expand=True, padx=4, pady=(4, 2))

        # Waveform
        wave_frame = ctk.CTkFrame(top_frame, fg_color=CARD, corner_radius=6)
        wave_frame.pack(side="left", fill="both", expand=True, padx=(0, 2))

        ctk.CTkLabel(wave_frame, text="Waveform", font=FONT_SM, text_color=MUTED).pack(anchor="w", padx=8, pady=(4, 0))
        self.waveform = WaveformCanvas(wave_frame, height=180)
        self.waveform.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        # Level meter panel
        meter_frame = ctk.CTkFrame(top_frame, fg_color=CARD, corner_radius=6, width=160)
        meter_frame.pack(side="right", fill="y", padx=(2, 0))
        meter_frame.pack_propagate(False)

        ctk.CTkLabel(meter_frame, text="Peak dB", font=FONT_SM, text_color=MUTED).pack(pady=(8, 0))

        self.db_label = ctk.CTkLabel(meter_frame, text="-60.0", font=FONT_XL, text_color=GREEN)
        self.db_label.pack()

        ctk.CTkLabel(meter_frame, text="dBFS", font=FONT_SM, text_color=MUTED).pack()

        # Small level bar
        self.level_bar = ctk.CTkProgressBar(meter_frame, width=120, height=14, fg_color=BG, progress_color=GREEN)
        self.level_bar.pack(pady=(12, 4))
        self.level_bar.set(0)

        self.rms_label = ctk.CTkLabel(meter_frame, text="RMS: 0.000", font=FONT_MONO, text_color=MUTED)
        self.rms_label.pack()

        self.peak_label = ctk.CTkLabel(meter_frame, text="Peak: 0.000", font=FONT_MONO, text_color=MUTED)
        self.peak_label.pack()

        self.freq_label = ctk.CTkLabel(meter_frame, text="Freq: — Hz", font=FONT_MONO, text_color=MUTED)
        self.freq_label.pack(pady=(4, 0))

        # Detected transient
        self.transient_label = ctk.CTkLabel(meter_frame, text="", font=FONT_SM, text_color=YELLOW)
        self.transient_label.pack(pady=(4, 0))

        # AGC gain
        self.agc_label = ctk.CTkLabel(meter_frame, text="", font=FONT_MONO, text_color=MUTED)
        self.agc_label.pack(pady=(2, 8))

        # Bottom: spectrum
        spec_frame = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=6)
        spec_frame.pack(fill="both", expand=True, padx=4, pady=(2, 4))

        ctk.CTkLabel(spec_frame, text="Spectrum (20 Hz – 20 kHz)", font=FONT_SM, text_color=MUTED).pack(anchor="w", padx=8, pady=(4, 0))

        # Band labels
        bands_frame = ctk.CTkFrame(spec_frame, fg_color="transparent")
        bands_frame.pack(fill="x", padx=8, pady=(2, 0))
        for label, color in [
            ("Sub", GREEN), ("Bass", ACCENT), ("LowMid", ACCENT),
            ("Mid", WHITE), ("Presence", YELLOW), ("Brilliance", ORANGE), ("Air", RED),
        ]:
            ctk.CTkLabel(bands_frame, text=label, font=("Segoe UI", 7), text_color=color).pack(side="left", expand=True)

        self.spectrum = SpectrumCanvas(spec_frame, height=160)
        self.spectrum.pack(fill="both", expand=True, padx=6, pady=(0, 6))

    def _build_hotcold_tab(self):
        """Hot/Cold Geiger counter tab."""
        parent = self.tab_hotcold

        # Center container
        center = ctk.CTkFrame(parent, fg_color="transparent")
        center.pack(expand=True, fill="both", padx=40, pady=20)

        # Title
        ctk.CTkLabel(center, text="GEIGER COUNTER", font=FONT_LG, text_color=ACCENT).pack(pady=(0, 4))
        ctk.CTkLabel(center, text="Move closer to your microphone source", font=FONT_SM, text_color=MUTED).pack()

        # Zone label
        self.hc_zone_label = ctk.CTkLabel(center, text="COLD", font=FONT_XL, text_color=MUTED)
        self.hc_zone_label.pack(pady=(20, 4))

        self.hc_zone_detail = ctk.CTkLabel(center, text="Waiting for signal...", font=FONT, text_color=MUTED)
        self.hc_zone_detail.pack()

        # Signal bar
        self.hc_bar = ctk.CTkProgressBar(center, width=500, height=24, fg_color=BG, progress_color=GREEN)
        self.hc_bar.pack(pady=(20, 8))
        self.hc_bar.set(0)

        # Percentage
        self.hc_percent = ctk.CTkLabel(center, text="0%", font=("Segoe UI", 48, "bold"), text_color=GREEN)
        self.hc_percent.pack()

        # Bar count text
        self.hc_bars_text = ctk.CTkLabel(center, text="", font=FONT_MONO, text_color=ACCENT)
        self.hc_bars_text.pack(pady=(4, 0))

        # Status
        self.hc_status = ctk.CTkLabel(center, text="", font=FONT_SM, text_color=MUTED)
        self.hc_status.pack(pady=(8, 0))

        # Beep control
        ctrl_frame = ctk.CTkFrame(center, fg_color="transparent")
        ctrl_frame.pack(pady=(20, 0))

        self.hc_beep_var = ctk.BooleanVar(value=self.hotcold.beep_enabled)
        ctk.CTkCheckBox(
            ctrl_frame, text="Beep", font=FONT_SM, variable=self.hc_beep_var,
            command=self._toggle_hc_beep,
        ).pack(side="left", padx=10)

        self.hc_start_btn = ctk.CTkButton(
            ctrl_frame, text="Start Search", font=FONT, width=140, height=32,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=self._toggle_hotcold,
        )
        self.hc_start_btn.pack(side="left", padx=10)

    def _build_spatial_tab(self):
        """Spatial Radar tab: shows direction of sound source from stereo mic."""
        parent = self.tab_spatial

        # Top controls
        ctrl = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=6)
        ctrl.pack(fill="x", padx=8, pady=(8, 2))

        self.stereo_var = ctk.BooleanVar(value=self.engine.channels >= 2)
        self.stereo_btn = ctk.CTkButton(
            ctrl, text="Enable Stereo", font=FONT, width=120, height=30,
            fg_color=ACCENT if self.engine.channels >= 2 else MUTED,
            hover_color=ACCENT_HOVER,
            command=self._toggle_stereo,
        )
        self.stereo_btn.pack(side="left", padx=10, pady=6)

        self.stereo_status = ctk.CTkLabel(
            ctrl,
            text="Stereo mic detected" if self.engine.channels >= 2 else "⚠ Mono mic — stereo unavailable",
            font=FONT_SM,
            text_color=GREEN if self.engine.channels >= 2 else YELLOW,
        )
        self.stereo_status.pack(side="left", padx=10)

        ctk.CTkButton(
            ctrl, text="Reset", font=FONT_SM, width=60, height=28,
            fg_color=CARD, border_color=BORDER, border_width=1,
            hover_color="#21262d",
            command=lambda: self.engine.spatial.reset() if self.engine.spatial else None,
        ).pack(side="right", padx=10)

        # Main area: radar + info panel
        main = ctk.CTkFrame(parent, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=8, pady=(2, 8))

        # Left side: radar canvas
        radar_frame = ctk.CTkFrame(main, fg_color=CARD, corner_radius=6)
        radar_frame.pack(side="left", fill="both", expand=True, padx=(0, 4))

        ctk.CTkLabel(radar_frame, text="Spatial Radar", font=FONT_SM, text_color=MUTED).pack(
            anchor="w", padx=8, pady=(4, 0))
        self.radar = SpatialRadarCanvas(radar_frame, height=340)
        self.radar.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        # Right side: info panel
        info = ctk.CTkFrame(main, fg_color=CARD, corner_radius=6, width=220)
        info.pack(side="right", fill="y", padx=(4, 0))
        info.pack_propagate(False)

        ctk.CTkLabel(info, text="Direction", font=FONT, text_color=WHITE).pack(pady=(10, 4))

        self.sp_bearing_label = ctk.CTkLabel(
            info, text="0.0°", font=("Segoe UI", 36, "bold"), text_color=ACCENT,
        )
        self.sp_bearing_label.pack()

        self.sp_quadrant_label = ctk.CTkLabel(info, text="center", font=FONT, text_color=MUTED)
        self.sp_quadrant_label.pack()

        ctk.CTkLabel(info, text="").pack()  # spacer

        # Confidence
        ctk.CTkLabel(info, text="Confidence", font=FONT_SM, text_color=MUTED).pack()
        self.sp_confidence = ctk.CTkProgressBar(info, width=160, height=10, fg_color=BG, progress_color=GREEN)
        self.sp_confidence.pack(pady=(2, 4))
        self.sp_confidence.set(0)

        self.sp_conf_label = ctk.CTkLabel(info, text="0%", font=FONT_MONO, text_color=MUTED)
        self.sp_conf_label.pack()

        ctk.CTkLabel(info, text="").pack()  # spacer

        # ILD
        ctk.CTkLabel(info, text="Level Diff (L/R)", font=FONT_SM, text_color=MUTED).pack()

        lr_frame = ctk.CTkFrame(info, fg_color="transparent")
        lr_frame.pack(fill="x", padx=10, pady=(2, 0))

        ctk.CTkLabel(lr_frame, text="L:", font=FONT_MONO, text_color=GREEN).pack(side="left")
        self.sp_left_label = ctk.CTkLabel(lr_frame, text="-60 dB", font=FONT_MONO, text_color=GREEN)
        self.sp_left_label.pack(side="left", padx=(0, 8))

        ctk.CTkLabel(lr_frame, text="R:", font=FONT_MONO, text_color=ACCENT).pack(side="left")
        self.sp_right_label = ctk.CTkLabel(lr_frame, text="-60 dB", font=FONT_MONO, text_color=ACCENT)
        self.sp_right_label.pack(side="left")

        self.sp_ild_label = ctk.CTkLabel(info, text="ILD: 0.0 dB", font=FONT_MONO, text_color=MUTED)
        self.sp_ild_label.pack(pady=(4, 0))

        ctk.CTkLabel(info, text="").pack()  # spacer

        # ITD
        ctk.CTkLabel(info, text="Time Difference", font=FONT_SM, text_color=MUTED).pack()
        self.sp_itd_label = ctk.CTkLabel(info, text="0 samples", font=FONT_MONO, text_color=MUTED)
        self.sp_itd_label.pack()

        ctk.CTkLabel(info, text="").pack()  # spacer

        # Distance
        self.sp_distance_label = ctk.CTkLabel(
            info, text="", font=FONT_SM, text_color=WHITE,
        )
        self.sp_distance_label.pack(pady=(0, 10))

    def _build_record_tab(self):
        """Record tab: recording controls and playback list."""
        parent = self.tab_record

        # Controls
        ctrl = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=6)
        ctrl.pack(fill="x", padx=8, pady=(8, 4))

        ctk.CTkLabel(ctrl, text="Recorder", font=FONT, text_color=WHITE).pack(side="left", padx=10, pady=8)

        self.rec_btn = ctk.CTkButton(
            ctrl, text="● Record", font=FONT, width=100, height=32,
            fg_color=RED, hover_color="#d73a49", command=self._toggle_recording,
        )
        self.rec_btn.pack(side="left", padx=6)

        self.rec_status = ctk.CTkLabel(ctrl, text="Idle", font=FONT_SM, text_color=MUTED)
        self.rec_status.pack(side="left", padx=10)

        self.rec_timer_label = ctk.CTkLabel(ctrl, text="", font=FONT_MONO, text_color=GREEN)
        self.rec_timer_label.pack(side="left", padx=4)

        # Open recordings folder
        ctk.CTkButton(
            ctrl, text="Open Folder", font=FONT_SM, width=90, height=28,
            fg_color=CARD, border_color=BORDER, border_width=1,
            hover_color="#21262d", command=self._open_recordings_folder,
        ).pack(side="right", padx=10)

        # Recordings list
        list_frame = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=6)
        list_frame.pack(fill="both", expand=True, padx=8, pady=(4, 8))

        ctk.CTkLabel(list_frame, text="Recordings", font=FONT_SM, text_color=MUTED).pack(anchor="w", padx=8, pady=(4, 2))

        self.rec_list_frame = ctk.CTkScrollableFrame(list_frame, fg_color=BG, corner_radius=4)
        self.rec_list_frame.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        self._refresh_recording_list()

    def _build_status_bar(self):
        """Bottom status bar."""
        bar = ctk.CTkFrame(self.root, fg_color=CARD, corner_radius=6, height=28)
        bar.pack(fill="x", padx=8, pady=(0, 8))
        bar.pack_propagate(False)

        self.status_label = ctk.CTkLabel(bar, text="Ready", font=FONT_SM, text_color=MUTED)
        self.status_label.pack(side="left", padx=10)

        self.fps_label = ctk.CTkLabel(bar, text="", font=FONT_MONO, text_color=MUTED)
        self.fps_label.pack(side="right", padx=10)

    # ==================================================================
    #  UPDATE LOOP
    # ==================================================================

    _frame_count = 0
    _fps_timer = 0.0

    def _update_loop(self):
        if not self._active:
            return

        now = time.time()

        # FPS counter
        self._frame_count += 1
        if now - self._fps_timer > 1.0:
            fps = self._frame_count / (now - self._fps_timer)
            self.fps_label.configure(text=f"FPS: {fps:.0f}")
            self._frame_count = 0
            self._fps_timer = now

        if not self._paused:
            # Waveform
            samples = self.engine.get_waveform_snapshot(1024)
            self.waveform.update_waveform(samples)

            # Spectrum
            self.spectrum.update_spectrum(self.engine.spectrum_data)

            # Level meter
            db = self.engine.db
            self.db_label.configure(text=f"{db:.1f}")
            self.rms_label.configure(text=f"RMS: {self.engine.rms:.3f}")
            self.peak_label.configure(text=f"Peak: {self.engine.peak:.3f}")

            if self.engine.peak_freq > 0:
                self.freq_label.configure(text=f"Freq: {self.engine.peak_freq:.0f} Hz")
            else:
                self.freq_label.configure(text="Freq: — Hz")

            # Level bar color
            pct = self.engine.get_level_percent()
            self.level_bar.set(pct)
            if pct < 0.5:
                self.level_bar.configure(progress_color=GREEN)
            elif pct < 0.8:
                self.level_bar.configure(progress_color=YELLOW)
            else:
                self.level_bar.configure(progress_color=RED)

            # dB label color
            if db > -3:
                self.db_label.configure(text_color=RED)
            elif db > -12:
                self.db_label.configure(text_color=YELLOW)
            else:
                self.db_label.configure(text_color=GREEN)

            # AGC
            if self.engine.agc_enabled:
                self.agc_label.configure(text=f"AGC gain: {self.engine.agc_gain:.2f}x")
            else:
                self.agc_label.configure(text="")

            # Hot/Cold engine
            if self._hotcold_active:
                self.hotcold.feed(db)

                level = self.hotcold.smoothed_level
                self.hc_bar.set(level / 100)
                self.hc_percent.configure(text=f"{level:.0f}%")

                # Zone-based coloring
                if level < 25:
                    color = MUTED
                    bar_color = GREEN
                elif level < 50:
                    color = YELLOW
                    bar_color = YELLOW
                elif level < 75:
                    color = ORANGE
                    bar_color = ORANGE
                elif level < 95:
                    color = RED
                    bar_color = RED
                else:
                    color = GREEN
                    bar_color = GREEN

                self.hc_percent.configure(text_color=color)
                self.hc_bar.configure(progress_color=bar_color)
                self.hc_zone_label.configure(text=self.hotcold._get_zone(level), text_color=color)

                # Bar display
                n_bars = self.hotcold.get_bar_count(40)
                self.hc_bars_text.configure(text="█" * n_bars + "░" * (40 - n_bars))

                # Beeping
                if self.hotcold.beep_enabled and self.hotcold.should_beep(now):
                    freq = int(self.hotcold.get_beep_frequency())
                    winsound.Beep(freq, 40)

                # Status
                self.hc_status.configure(
                    text=f"Peak held: {self.hotcold.peak_held:.0f}%  |  "
                         f"Beep: {self.hotcold.get_beep_interval():.3f}s  |  "
                         f"Tone: {self.hotcold.get_beep_frequency():.0f}Hz"
                )

        # Spatial radar update
        if self.engine.spatial and hasattr(self, "radar"):
            sp = self.engine.spatial_data
            left_db = self.engine.left_db
            right_db = self.engine.right_db
            self.radar.update_spatial(sp, left_db, right_db)

            if sp:
                bearing = sp.get("bearing_deg", 0.0)
                conf = sp.get("confidence", 0.0)
                quadrant = sp.get("quadrant", "center")
                ild = sp.get("ild_db", 0.0)
                itd = sp.get("itd_samples", 0.0)
                distance = sp.get("distance", "")

                self.sp_bearing_label.configure(text=f"{bearing:.1f}°")
                self.sp_quadrant_label.configure(text=quadrant)
                self.sp_confidence.set(conf)
                self.sp_conf_label.configure(text=f"{conf*100:.0f}%")
                self.sp_ild_label.configure(text=f"ILD: {ild:+.1f} dB")
                self.sp_itd_label.configure(text=f"ITD: {itd:+.1f} samples")
                self.sp_left_label.configure(text=f"{left_db:.1f} dB")
                self.sp_right_label.configure(text=f"{right_db:.1f} dB")

                if distance == "near":
                    self.sp_distance_label.configure(text="● CLOSE", text_color=GREEN)
                elif distance == "mid":
                    self.sp_distance_label.configure(text="◐ MID-RANGE", text_color=YELLOW)
                elif distance == "far":
                    self.sp_distance_label.configure(text="○ FAR", text_color=MUTED)
                else:
                    self.sp_distance_label.configure(text="")

                # Color bearing label by confidence
                if conf > 0.7:
                    self.sp_bearing_label.configure(text_color=GREEN)
                elif conf > 0.3:
                    self.sp_bearing_label.configure(text_color=YELLOW)
                else:
                    self.sp_bearing_label.configure(text_color=ACCENT)

        # Recording timer
        if self.recorder.is_recording and hasattr(self, "_rec_start_time"):
            elapsed = time.time() - self._rec_start_time
            mins = int(elapsed // 60)
            secs = int(elapsed % 60)
            self.rec_timer_label.configure(text=f"{mins:02d}:{secs:02d}")

        self.root.after(33, self._update_loop)  # ~30 FPS

    # ==================================================================
    #  AUDIO CALLBACK (from audio thread)
    # ==================================================================

    def _on_audio_data(self, frame):
        """Called from audio engine thread with each processed frame."""
        # Transient detection flash
        transient = frame.get("transient", "")
        if transient:
            self.root.after(0, self._flash_transient, transient)

        # Feed ring buffer for recorder
        # (handled in audio engine callback, no extra work here)

    def _flash_transient(self, kind: str):
        self.transient_label.configure(text=f"  {kind.upper()}!", text_color=YELLOW)
        self.root.after(400, lambda: self.transient_label.configure(text=""))

    # ==================================================================
    #  CONTROLS
    # ==================================================================

    def _auto_start(self):
        """Auto-start the audio engine on launch."""
        idx = self._get_selected_device_index()
        success = self.engine.start(idx)
        if success:
            device = self.devices.get_device(idx) if idx is not None else None
            name = device.name if device else "Default"
            self.status_label.configure(text=f"Live — {name}")
        else:
            self.status_label.configure(
                text=f"Error: {getattr(self.engine, '_last_error', 'Failed to open mic')}"
            )

    def _refresh_devices(self):
        self.devices.refresh()
        names = [d.display_name for d in self.devices.devices]
        if not names:
            names = ["No microphones found"]
        self.device_menu.configure(values=names)
        if names:
            self.device_var.set(names[0])
        self.status_label.configure(text="Devices refreshed")

    def _on_device_change(self, choice: str):
        self.engine.stop()
        self.root.after(200, self._auto_start)
        self.status_label.configure(text=f"Switching to {choice}...")

    def _get_selected_device_index(self) -> int | None:
        selected = self.device_var.get()
        for d in self.devices.devices:
            if d.display_name == selected:
                return d.index
        return None

    def _toggle_pause(self):
        self._paused = not self._paused
        if self._paused:
            self.pause_btn.configure(text="Resume", fg_color=ACCENT)
            self.status_label.configure(text="Paused")
        else:
            self.pause_btn.configure(text="Pause", fg_color=CARD)
            self.status_label.configure(text="Live")

    def _toggle_agc(self):
        self.engine.agc_enabled = self.agc_var.get()
        save_settings({"agc_enabled": self.agc_var.get()})

    def _toggle_clap(self):
        self.engine.clap_detection = self.clap_var.get()
        save_settings({"clap_detection": self.clap_var.get()})

    def _toggle_snap(self):
        self.engine.snap_detection = self.snap_var.get()
        save_settings({"snap_detection": self.snap_var.get()})

    def _toggle_hotcold(self):
        self._hotcold_active = not self._hotcold_active
        if self._hotcold_active:
            self.hotcold.reset()
            self.hc_start_btn.configure(text="Stop Search", fg_color=RED, hover_color="#d73a49")
            self.hc_zone_detail.configure(text="Searching...")
            self.status_label.configure(text="Hot/Cold search active")
        else:
            self.hc_start_btn.configure(text="Start Search", fg_color=ACCENT, hover_color=ACCENT_HOVER)
            self.hc_zone_detail.configure(text="Search stopped")
            self.hc_percent.configure(text="0%", text_color=GREEN)
            self.hc_bar.set(0)
            self.hc_bars_text.configure(text="")
            self.hc_zone_label.configure(text="COLD", text_color=MUTED)
            self.hc_status.configure(text="")
            self.status_label.configure(text="Ready")

    def _toggle_hc_beep(self):
        self.hotcold.beep_enabled = self.hc_beep_var.get()
        save_settings({"hotcold_beep_enabled": self.hc_beep_var.get()})

    def _toggle_stereo(self):
        """Toggle stereo mode on/off."""
        enabled = self.stereo_var.get()
        ok = self.engine.set_stereo(enabled)
        if not ok and enabled:
            self.stereo_var.set(False)
            self.stereo_status.configure(text="⚠ Mono mic — stereo unavailable", text_color=YELLOW)
        elif enabled:
            self.stereo_btn.configure(text="Disable Stereo", fg_color=RED)
            self.stereo_status.configure(text="Stereo active", text_color=GREEN)
            self.status_label.configure(text="Stereo spatial tracking active")
        else:
            self.stereo_btn.configure(text="Enable Stereo", fg_color=ACCENT)
            self.stereo_status.configure(text="Stereo disabled", text_color=MUTED)
            self.status_label.configure(text="Stereo disabled")

    def _toggle_recording(self):
        if self.recorder.is_recording:
            path = self.recorder.stop_recording()
            self.rec_btn.configure(text="● Record", fg_color=RED, hover_color="#d73a49")
            self.rec_status.configure(text="Idle", text_color=MUTED)
            self.rec_timer_label.configure(text="")
            self.status_label.configure(text=f"Saved: {os.path.basename(path) if path else 'Recording stopped'}")
            self._refresh_recording_list()
        else:
            path = self.recorder.start_recording()
            if path:
                self._rec_start_time = time.time()
                self.rec_btn.configure(text="■ Stop", fg_color="#d73a49", hover_color=RED)
                self.rec_status.configure(text="RECORDING", text_color=RED)
                self.status_label.configure(text=f"Recording to {os.path.basename(path)}")
            else:
                self.status_label.configure(text="Failed to start recording")

    def _refresh_recording_list(self):
        for w in self.rec_list_frame.winfo_children():
            w.destroy()

        # Load existing recordings from disk
        from recorder import RECORDINGS_DIR
        if RECORDINGS_DIR.exists():
            for f in sorted(RECORDINGS_DIR.glob("*.wav"), reverse=True):
                self._add_recording_row(f)

    def _add_recording_row(self, filepath: Path):
        row = ctk.CTkFrame(self.rec_list_frame, fg_color="transparent")
        row.pack(fill="x", padx=2, pady=1)

        size_mb = filepath.stat().st_size / (1024 * 1024)
        ctk.CTkLabel(row, text=filepath.name, font=FONT_MONO, text_color=WHITE).pack(side="left", padx=6)

        ctk.CTkLabel(row, text=f"{size_mb:.1f} MB", font=FONT_SM, text_color=MUTED).pack(side="left", padx=4)

        ctk.CTkButton(
            row, text="Play", font=FONT_SM, width=50, height=24,
            fg_color=GREEN, hover_color="#2ea043",
            command=lambda p=str(filepath): self.recorder.play_file(p),
        ).pack(side="right", padx=2)

    def _open_recordings_folder(self):
        from recorder import RECORDINGS_DIR
        RECORDINGS_DIR.mkdir(exist_ok=True)
        os.startfile(str(RECORDINGS_DIR))

    def _on_close(self):
        self._active = False
        save_settings({"window_geometry": self.root.geometry()})
        self.hotcold.beep_enabled = False
        self.recorder.stop_recording()
        self.recorder.stop_playback()
        self.engine.stop()
        self.recorder.close()
        self.devices.close()
        self.root.destroy()

    # ==================================================================
    #  LAUNCH
    # ==================================================================

    def run(self):
        self.root.mainloop()
