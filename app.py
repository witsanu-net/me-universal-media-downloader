"""Modern Smart Light Mode GUI for Universal Media Downloader."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.file_ops import move_to_recycle_bin
from core.security import sanitize_filename
from detectors.url_detector import detect_url
from downloader import VideoDownloader
from engines.estimator import estimate_download_seconds, extract_urls_from_text
from extractors.base import DownloadOptions

# Light Mode Color Palette
BG_APP = "#F8FAFC"
BG_CARD = "#FFFFFF"
BORDER_CARD = "#E2E8F0"
TEXT_PRIMARY = "#0F172A"
TEXT_SECONDARY = "#64748B"
ACCENT_BLUE = "#2563EB"
ACCENT_BLUE_HOVER = "#1D4ED8"
BADGE_BG = "#EFF6FF"
BADGE_TEXT = "#1D4ED8"
DANGER_RED = "#DC2626"
DANGER_RED_HOVER = "#B91C1C"
SUCCESS_GREEN = "#16A34A"
INPUT_BG = "#F1F5F9"

FORMAT_MAP = {
    "MP4 (Video)": "mp4",
    "MKV (Video)": "mkv",
    "WEBM (Video)": "webm",
    "MP3 (Audio Only)": "mp3",
}

RESOLUTION_MAP = {
    "Best Available": None,
    "4K (2160p)": 2160,
    "2K (1440p)": 1440,
    "Full HD (1080p)": 1080,
    "HD (720p)": 720,
    "SD (480p)": 480,
    "Low (360p)": 360,
}

WARN_THRESHOLD_MAP = {
    "15 min": 15 * 60,
    "30 min": 30 * 60,
    "60 min": 60 * 60,
    "Off": 0,
}

RATE_LIMIT_MAP = {
    "Unlimited": None,
    "10 MB/s": 10 * 1024 * 1024,
    "5 MB/s": 5 * 1024 * 1024,
    "2 MB/s": 2 * 1024 * 1024,
    "1 MB/s": 1 * 1024 * 1024,
}


class VideoDownloaderApp(ctk.CTk):
    """Main application window."""

    def __init__(self) -> None:
        super().__init__()

        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")

        self.title("Universal Media Downloader")
        self.geometry("740x780")
        self.minsize(660, 680)
        self.configure(fg_color=BG_APP)
        self._set_window_icon()

        self.downloader = VideoDownloader()
        self.is_downloading = False
        self.last_output_path: str | None = None
        self.active_mode = "Single URL"
        self.pending_urls: list[str] = []
        self.download_queue: list[tuple[list[str], str, DownloadOptions]] = []
        self.last_clipboard: str = ""
        self.history_file = Path(__file__).with_name("history.json")
        self.history: list[dict] = self._load_history()
        self.current_page = 1
        self.page_size = 5
        self.editing_path: str | None = None

        self._build_ui()
        self._render_history()
        self._start_extension_bridge()

    def _set_window_icon(self) -> None:
        base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        ico_path = os.path.join(base_dir, "assets", "logo.ico")
        if os.path.exists(ico_path):
            try:
                self.iconbitmap(ico_path)
            except Exception:
                pass

    def _start_extension_bridge(self) -> None:
        """Start a local HTTP server on 127.0.0.1:8765 for the Chrome Extension."""
        app_ref = self

        class BridgeHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path == "/health":
                    self.send_response(200)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(b"OK")
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()

            def do_POST(self) -> None:
                if self.path != "/enqueue":
                    self.send_response(404)
                    self.end_headers()
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                try:
                    data = json.loads(body.decode("utf-8"))
                    urls = data.get("urls")
                    url = (data.get("url") or "").strip()
                    title = (data.get("title") or "").strip()
                    fmt = data.get("format")
                    max_h = data.get("max_height")
                    if isinstance(urls, list) and urls:
                        clean_urls = [str(u).strip() for u in urls if str(u).strip()]
                        app_ref.after(0, app_ref._enqueue_batch_from_extension, clean_urls, fmt, max_h)
                        self.send_response(200)
                    elif url:
                        app_ref.after(0, app_ref._enqueue_from_extension, url, fmt, max_h, title)
                        self.send_response(200)
                    else:
                        self.send_response(400)
                except Exception:
                    self.send_response(400)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()

            def log_message(self, format, *args) -> None:
                pass  # Suppress console HTTP logs

        try:
            server = ThreadingHTTPServer(("127.0.0.1", 8765), BridgeHandler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
        except OSError:
            pass  # Port already in use

    def _apply_extension_options(self, fmt: str | None, max_h: int | None) -> None:
        target_fmt = (fmt or "mp4").lower()
        for label, code in FORMAT_MAP.items():
            if code == target_fmt:
                self.format_menu.set(label)
                self._on_format_change(label)
                break

        if target_fmt != "mp3":
            if max_h is None:
                self.resolution_menu.set("Best Available")
            else:
                for label, h in RESOLUTION_MAP.items():
                    if h == max_h:
                        self.resolution_menu.set(label)
                        break

    def _enqueue_from_extension(
        self, url: str, fmt: str | None = None, max_h: int | None = None, title: str = ""
    ) -> None:
        self._apply_extension_options(fmt, max_h)
        self.mode_switch.set("Single URL")
        self._on_mode_change("Single URL")
        self.url_entry.delete(0, "end")
        self.url_entry.insert(0, url)
        self.filename_entry.delete(0, "end")
        if title:
            self.filename_entry.insert(0, sanitize_filename(title))
        self._on_url_change()
        if not self.is_downloading:
            self._start_download()

    def _enqueue_batch_from_extension(
        self, urls: list[str], fmt: str | None = None, max_h: int | None = None
    ) -> None:
        self._apply_extension_options(fmt, max_h)
        self.mode_switch.set("Batch (Multi-URL)")
        self._on_mode_change("Batch (Multi-URL)")
        self.batch_textbox.delete("1.0", "end")
        self.batch_textbox.insert("1.0", "\n".join(urls))
        self._on_batch_change()
        if not self.is_downloading:
            self._start_download()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        card = ctk.CTkFrame(
            self,
            fg_color=BG_CARD,
            corner_radius=16,
            border_width=1,
            border_color=BORDER_CARD,
        )
        card.grid(row=0, column=0, padx=24, pady=24, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)

        # Header + Smart Detection Badge
        header_row = ctk.CTkFrame(card, fg_color="transparent")
        header_row.grid(row=0, column=0, padx=24, pady=(24, 2), sticky="ew")
        header_row.grid_columnconfigure(0, weight=1)

        title_label = ctk.CTkLabel(
            header_row,
            text="Universal Media Downloader",
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        title_label.grid(row=0, column=0, sticky="w")

        self.detect_badge = ctk.CTkLabel(
            header_row,
            text="Ready",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color=INPUT_BG,
            text_color=TEXT_SECONDARY,
            corner_radius=8,
            padx=10,
            pady=4,
        )
        self.detect_badge.grid(row=0, column=1, sticky="e")

        subtitle_label = ctk.CTkLabel(
            card,
            text="Smart modular downloader for authorized videos, streams, and direct media",
            font=ctk.CTkFont(family="Segoe UI", size=13),
            text_color=TEXT_SECONDARY,
        )
        subtitle_label.grid(row=1, column=0, padx=24, pady=(0, 18), sticky="w")

        # URL Input Section + Mode Switcher
        url_header = ctk.CTkFrame(card, fg_color="transparent")
        url_header.grid(row=2, column=0, padx=24, pady=(0, 6), sticky="ew")
        url_header.grid_columnconfigure(0, weight=1)

        url_label = ctk.CTkLabel(
            url_header,
            text="Media URL",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        url_label.grid(row=0, column=0, sticky="w")

        self.mode_switch = ctk.CTkSegmentedButton(
            url_header,
            values=["Single URL", "Batch (Multi-URL)"],
            command=self._on_mode_change,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            selected_color="#DBEAFE",
            selected_hover_color="#BFDBFE",
            unselected_color=INPUT_BG,
            unselected_hover_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
        )
        self.mode_switch.set("Single URL")
        self.mode_switch.grid(row=0, column=1, sticky="e")

        self.url_container = ctk.CTkFrame(card, fg_color="transparent")
        self.url_container.grid(row=3, column=0, padx=24, pady=(0, 14), sticky="ew")
        self.url_container.grid_columnconfigure(0, weight=1)

        # Single URL Row
        self.single_row = ctk.CTkFrame(self.url_container, fg_color="transparent")
        self.single_row.grid(row=0, column=0, sticky="ew")
        self.single_row.grid_columnconfigure(0, weight=1)

        self.url_entry = ctk.CTkEntry(
            self.single_row,
            placeholder_text="https://example.com/video or .m3u8 / .mpd / .mp4 link",
            height=40,
            corner_radius=10,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        self.url_entry.grid(row=0, column=0, padx=(0, 8), sticky="ew")
        self.url_entry.bind("<KeyRelease>", self._on_url_change)
        self.url_entry.bind("<<Paste>>", lambda _e: self.after(10, self._on_url_change))
        self.url_entry.bind("<Control-KeyPress>", self._on_ctrl_key_single)

        self.paste_btn = ctk.CTkButton(
            self.single_row,
            text="Paste",
            width=80,
            height=40,
            corner_radius=10,
            fg_color=INPUT_BG,
            hover_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._paste_url,
        )
        self.paste_btn.grid(row=0, column=1)

        # Batch Textbox (hidden by default)
        self.batch_textbox = ctk.CTkTextbox(
            self.url_container,
            height=90,
            corner_radius=10,
            fg_color=INPUT_BG,
            border_width=1,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.batch_textbox.bind("<KeyRelease>", self._on_batch_change)
        self.batch_textbox.bind("<<Paste>>", lambda _e: self.after(10, self._on_batch_change))
        self.batch_textbox.bind("<Control-KeyPress>", self._on_ctrl_key_batch)

        # Custom Filename (Optional)
        self.filename_entry = ctk.CTkEntry(
            self.url_container,
            placeholder_text="Custom filename (optional — leave blank for original title)",
            height=34,
            corner_radius=8,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.filename_entry.grid(row=1, column=0, pady=(8, 0), sticky="ew")

        # Format & Resolution Options Row
        opts_row = ctk.CTkFrame(card, fg_color="transparent")
        opts_row.grid(row=4, column=0, padx=24, pady=(0, 16), sticky="ew")
        opts_row.grid_columnconfigure(0, weight=1)
        opts_row.grid_columnconfigure(1, weight=1)

        fmt_label = ctk.CTkLabel(
            opts_row,
            text="Output Format",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        fmt_label.grid(row=0, column=0, padx=(0, 8), pady=(0, 6), sticky="w")

        res_label = ctk.CTkLabel(
            opts_row,
            text="Max Resolution",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        res_label.grid(row=0, column=1, padx=(8, 0), pady=(0, 6), sticky="w")

        self.format_menu = ctk.CTkComboBox(
            opts_row,
            values=list(FORMAT_MAP.keys()),
            state="readonly",
            height=38,
            corner_radius=8,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            button_color=BORDER_CARD,
            button_hover_color="#CBD5E1",
            text_color=TEXT_PRIMARY,
            dropdown_fg_color=BG_CARD,
            dropdown_text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13),
            command=self._on_format_change,
        )
        self.format_menu.set("MP4 (Video)")
        self.format_menu.grid(row=1, column=0, padx=(0, 8), sticky="ew")

        self.resolution_menu = ctk.CTkComboBox(
            opts_row,
            values=list(RESOLUTION_MAP.keys()),
            state="readonly",
            height=38,
            corner_radius=8,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            button_color=BORDER_CARD,
            button_hover_color="#CBD5E1",
            text_color=TEXT_PRIMARY,
            dropdown_fg_color=BG_CARD,
            dropdown_text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        self.resolution_menu.set("Best Available")
        self.resolution_menu.grid(row=1, column=1, padx=(8, 0), sticky="ew")

        # Subtitles + Large Download Warning Threshold Row
        extra_row = ctk.CTkFrame(card, fg_color="transparent")
        extra_row.grid(row=5, column=0, padx=24, pady=(0, 14), sticky="ew")
        extra_row.grid_columnconfigure(0, weight=1)

        self.subtitles_var = ctk.BooleanVar(value=False)
        self.subtitles_cb = ctk.CTkCheckBox(
            extra_row,
            text="Download Subtitles (TH / EN if available)",
            variable=self.subtitles_var,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            corner_radius=6,
        )
        self.subtitles_cb.grid(row=0, column=0, sticky="w")

        self.auto_org_var = ctk.BooleanVar(value=True)
        self.auto_org_cb = ctk.CTkCheckBox(
            extra_row,
            text="Auto-Organize (Music / Videos)",
            variable=self.auto_org_var,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            corner_radius=6,
        )
        self.auto_org_cb.grid(row=0, column=1, padx=(12, 12), sticky="w")

        warn_frame = ctk.CTkFrame(extra_row, fg_color="transparent")
        warn_frame.grid(row=0, column=2, sticky="e")

        warn_lbl = ctk.CTkLabel(
            warn_frame,
            text="Warn if >",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
        )
        warn_lbl.grid(row=0, column=0, padx=(0, 6))

        self.warn_menu = ctk.CTkComboBox(
            warn_frame,
            values=list(WARN_THRESHOLD_MAP.keys()),
            state="readonly",
            width=95,
            height=28,
            corner_radius=6,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            button_color=BORDER_CARD,
            button_hover_color="#CBD5E1",
            text_color=TEXT_PRIMARY,
            dropdown_fg_color=BG_CARD,
            dropdown_text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=12),
        )
        self.warn_menu.set("15 min")
        self.warn_menu.grid(row=0, column=1)

        # Row 5b: Trim, Speed Limit & Clipboard Watcher
        smart_row = ctk.CTkFrame(extra_row, fg_color="transparent")
        smart_row.grid(row=1, column=0, columnspan=3, pady=(10, 0), sticky="ew")
        smart_row.grid_columnconfigure(4, weight=1)

        trim_lbl = ctk.CTkLabel(
            smart_row,
            text="Trim:",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
        )
        trim_lbl.grid(row=0, column=0, padx=(0, 6))

        self.trim_start_entry = ctk.CTkEntry(
            smart_row,
            placeholder_text="00:00:00",
            width=76,
            height=28,
            corner_radius=6,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=11),
        )
        self.trim_start_entry.grid(row=0, column=1, padx=(0, 4))

        self.trim_end_entry = ctk.CTkEntry(
            smart_row,
            placeholder_text="End",
            width=76,
            height=28,
            corner_radius=6,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=11),
        )
        self.trim_end_entry.grid(row=0, column=2, padx=(0, 12))

        rate_lbl = ctk.CTkLabel(
            smart_row,
            text="Speed:",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
        )
        rate_lbl.grid(row=0, column=3, padx=(0, 6))

        self.rate_menu = ctk.CTkComboBox(
            smart_row,
            values=list(RATE_LIMIT_MAP.keys()),
            state="readonly",
            width=105,
            height=28,
            corner_radius=6,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            button_color=BORDER_CARD,
            button_hover_color="#CBD5E1",
            text_color=TEXT_PRIMARY,
            dropdown_fg_color=BG_CARD,
            dropdown_text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=11),
        )
        self.rate_menu.set("Unlimited")
        self.rate_menu.grid(row=0, column=4, sticky="w")

        self.clip_watch_var = ctk.BooleanVar(value=False)
        self.clip_watch_switch = ctk.CTkSwitch(
            smart_row,
            text="Clipboard Watcher",
            variable=self.clip_watch_var,
            command=self._toggle_clipboard_watcher,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=TEXT_PRIMARY,
            progress_color=ACCENT_BLUE,
        )
        self.clip_watch_switch.grid(row=0, column=5, sticky="e")

        # Output Folder Section
        folder_label = ctk.CTkLabel(
            card,
            text="Save To",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        folder_label.grid(row=6, column=0, padx=24, pady=(0, 6), sticky="w")

        folder_row = ctk.CTkFrame(card, fg_color="transparent")
        folder_row.grid(row=7, column=0, padx=24, pady=(0, 18), sticky="ew")
        folder_row.grid_columnconfigure(0, weight=1)

        default_downloads = str(Path.home() / "Downloads")
        self.folder_entry = ctk.CTkEntry(
            folder_row,
            height=40,
            corner_radius=10,
            fg_color=INPUT_BG,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13),
        )
        self.folder_entry.insert(0, default_downloads)
        self.folder_entry.grid(row=0, column=0, padx=(0, 8), sticky="ew")

        self.browse_btn = ctk.CTkButton(
            folder_row,
            text="Browse",
            width=80,
            height=40,
            corner_radius=10,
            fg_color=INPUT_BG,
            hover_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._browse_folder,
        )
        self.browse_btn.grid(row=0, column=1)

        # Action Buttons
        action_row = ctk.CTkFrame(card, fg_color="transparent")
        action_row.grid(row=8, column=0, padx=24, pady=(0, 16), sticky="ew")
        action_row.grid_columnconfigure(0, weight=1)

        self.download_btn = ctk.CTkButton(
            action_row,
            text="Download",
            height=44,
            corner_radius=10,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self._start_download,
        )
        self.download_btn.grid(row=0, column=0, sticky="ew")

        self.cancel_btn = ctk.CTkButton(
            action_row,
            text="Cancel",
            width=100,
            height=44,
            corner_radius=10,
            fg_color=DANGER_RED,
            hover_color=DANGER_RED_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self._cancel_download,
        )

        # Progress Section
        self.progress_bar = ctk.CTkProgressBar(
            card,
            height=10,
            corner_radius=5,
            fg_color=INPUT_BG,
            progress_color=ACCENT_BLUE,
        )
        self.progress_bar.set(0)
        self.progress_bar.grid(row=9, column=0, padx=24, pady=(0, 8), sticky="ew")

        status_row = ctk.CTkFrame(card, fg_color="transparent")
        status_row.grid(row=10, column=0, padx=24, pady=(0, 20), sticky="ew")
        status_row.grid_columnconfigure(0, weight=1)

        self.status_label = ctk.CTkLabel(
            status_row,
            text="Ready",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="ew")

        self.open_folder_btn = ctk.CTkButton(
            status_row,
            text="Open Folder",
            width=100,
            height=28,
            corner_radius=8,
            fg_color=INPUT_BG,
            hover_color=BORDER_CARD,
            text_color=ACCENT_BLUE,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._open_output_folder,
        )

        # Recent Downloads Section
        history_header = ctk.CTkFrame(card, fg_color="transparent")
        history_header.grid(row=11, column=0, padx=24, pady=(0, 6), sticky="ew")
        history_header.grid_columnconfigure(0, weight=1)

        history_title = ctk.CTkLabel(
            history_header,
            text="Recent Downloads",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        history_title.grid(row=0, column=0, sticky="w")

        nav_frame = ctk.CTkFrame(history_header, fg_color="transparent")
        nav_frame.grid(row=0, column=1, sticky="e")

        self.prev_btn = ctk.CTkButton(
            nav_frame,
            text="< Prev",
            width=64,
            height=26,
            corner_radius=6,
            fg_color=INPUT_BG,
            hover_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            command=self._prev_page,
        )
        self.prev_btn.grid(row=0, column=0, padx=(0, 6))

        self.page_label = ctk.CTkLabel(
            nav_frame,
            text="Page 1 / 1",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
        )
        self.page_label.grid(row=0, column=1, padx=(0, 6))

        self.next_btn = ctk.CTkButton(
            nav_frame,
            text="Next >",
            width=64,
            height=26,
            corner_radius=6,
            fg_color=INPUT_BG,
            hover_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            command=self._next_page,
        )
        self.next_btn.grid(row=0, column=2)

        self.history_scroll = ctk.CTkScrollableFrame(
            card,
            height=150,
            corner_radius=10,
            fg_color=INPUT_BG,
            border_width=1,
            border_color=BORDER_CARD,
        )
        self.history_scroll.grid(row=12, column=0, padx=24, pady=(0, 20), sticky="nsew")
        self.history_scroll.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(12, weight=1)

    def _on_mode_change(self, mode: str) -> None:
        self.active_mode = mode
        if mode == "Single URL":
            self.batch_textbox.grid_forget()
            self.single_row.grid(row=0, column=0, sticky="ew")
            self._on_url_change()
        else:
            self.single_row.grid_forget()
            self.batch_textbox.grid(row=0, column=0, sticky="ew")
            self._on_batch_change()

    def _on_batch_change(self, _event=None) -> None:
        text = self.batch_textbox.get("1.0", "end").strip()
        urls = extract_urls_from_text(text)
        if not urls:
            self.detect_badge.configure(text="Batch: 0 URLs", fg_color=INPUT_BG, text_color=TEXT_SECONDARY)
        else:
            self.detect_badge.configure(
                text=f"Batch: {len(urls)} URL(s)",
                fg_color=BADGE_BG,
                text_color=BADGE_TEXT,
            )

    def _on_url_change(self, _event=None) -> None:
        if self.active_mode != "Single URL":
            return
        url = self.url_entry.get().strip()
        if not url:
            self.detect_badge.configure(text="Ready", fg_color=INPUT_BG, text_color=TEXT_SECONDARY)
            return
        detection = detect_url(url)
        labels = {
            "direct": "Direct Media",
            "stream": "Streaming (HLS/DASH)",
            "platform": "Platform / Web",
        }
        self.detect_badge.configure(
            text=labels.get(detection.kind, "Media"),
            fg_color=BADGE_BG,
            text_color=BADGE_TEXT,
        )

    def _on_format_change(self, choice: str) -> None:
        is_audio = FORMAT_MAP.get(choice) == "mp3"
        self.resolution_menu.configure(state="disabled" if is_audio else "normal")
        self.subtitles_cb.configure(state="disabled" if is_audio else "normal")

    def _on_ctrl_key_single(self, event) -> None:
        if getattr(event, "keycode", None) == 86:  # 'V' key regardless of keyboard layout
            self.after(10, self._paste_url)

    def _on_ctrl_key_batch(self, event) -> None:
        if getattr(event, "keycode", None) == 86:
            self.after(10, self._on_batch_change)

    def _paste_url(self) -> None:
        try:
            text = self.clipboard_get().strip()
            if text:
                self.url_entry.delete(0, "end")
                self.url_entry.insert(0, text)
                self._on_url_change()
        except Exception:
            pass

    def _browse_folder(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.folder_entry.get() or None)
        if selected:
            self.folder_entry.delete(0, "end")
            self.folder_entry.insert(0, selected)

    def _set_downloading_state(self, active: bool) -> None:
        self.is_downloading = active
        state = "disabled" if active else "normal"
        self.url_entry.configure(state=state)
        self.paste_btn.configure(state=state)
        self.batch_textbox.configure(state=state)
        self.mode_switch.configure(state=state)
        self.warn_menu.configure(state=state)
        self.format_menu.configure(state=state)
        self.folder_entry.configure(state=state)
        self.browse_btn.configure(state=state)
        self.download_btn.configure(state=state)

        if active:
            self.resolution_menu.configure(state="disabled")
            self.subtitles_cb.configure(state="disabled")
            self.open_folder_btn.grid_forget()
            self.cancel_btn.grid(row=0, column=1, padx=(8, 0))
        else:
            self._on_format_change(self.format_menu.get())
            self.cancel_btn.grid_forget()

    def _is_duplicate_url(self, url: str, target_ext: str) -> bool:
        target_ext = target_ext.lower().lstrip(".")
        for item in self.history:
            path = item.get("path", "")
            item_ext = os.path.splitext(path)[1].lower().lstrip(".")
            if item.get("url") == url and item_ext == target_ext and os.path.exists(path):
                return True
        return False

    def _start_download(self) -> None:
        output_dir = self.folder_entry.get().strip() or str(Path.home() / "Downloads")

        if self.active_mode == "Single URL":
            raw = self.url_entry.get().strip()
            urls = [raw] if raw else []
        else:
            raw = self.batch_textbox.get("1.0", "end").strip()
            urls = extract_urls_from_text(raw)

        if not urls:
            self._update_status("[E001] Please enter at least one valid media URL.", DANGER_RED)
            return

        fmt = FORMAT_MAP.get(self.format_menu.get(), "mp4")
        unique_urls = [u for u in urls if not self._is_duplicate_url(u, fmt)]
        skipped = len(urls) - len(unique_urls)
        if not unique_urls:
            self._update_status("Skipped: URL(s) already downloaded.", TEXT_SECONDARY)
            return

        max_height = RESOLUTION_MAP.get(self.resolution_menu.get())
        custom_name = (
            self.filename_entry.get().strip()
            if self.active_mode == "Single URL"
            else ""
        )
        options = DownloadOptions(
            output_format=fmt,
            max_height=max_height,
            subtitles=bool(self.subtitles_var.get()),
            custom_filename=custom_name or None,
            auto_organize=bool(self.auto_org_var.get()),
            rate_limit_bytes=RATE_LIMIT_MAP.get(self.rate_menu.get()),
            trim_start=self.trim_start_entry.get().strip() or None,
            trim_end=self.trim_end_entry.get().strip() or None,
        )

        if self.is_downloading:
            self.download_queue.append((unique_urls, output_dir, options))
            self._update_status(
                f"Added to queue ({len(self.download_queue)} waiting)...",
                TEXT_SECONDARY,
            )
            return

        self.progress_bar.set(0)
        self._set_downloading_state(True)
        if skipped > 0:
            self._update_status(f"Skipped {skipped} duplicate(s). Analyzing size...", TEXT_SECONDARY)
        else:
            self._update_status("Analyzing download size & time...", TEXT_SECONDARY)

        threshold_sec = WARN_THRESHOLD_MAP.get(self.warn_menu.get(), 900)
        threading.Thread(
            target=self._preflight_and_start,
            args=(unique_urls, output_dir, options, threshold_sec),
            daemon=True,
        ).start()

    def _preflight_and_start(
        self,
        urls: list[str],
        output_dir: str,
        options: DownloadOptions,
        threshold_sec: int,
    ) -> None:
        total_bytes, est_sec = estimate_download_seconds(urls)
        self.after(0, self._confirm_and_launch, urls, output_dir, options, total_bytes, est_sec, threshold_sec)

    def _confirm_and_launch(
        self,
        urls: list[str],
        output_dir: str,
        options: DownloadOptions,
        total_bytes: int,
        est_sec: float,
        threshold_sec: int,
    ) -> None:
        if threshold_sec > 0 and est_sec > threshold_sec:
            est_min = est_sec / 60.0
            size_gb = total_bytes / (1024**3)
            proceed = messagebox.askyesno(
                "Large Download Warning",
                f"Estimated size: {size_gb:.2f} GB\n"
                f"Estimated time: ~{est_min:.0f} minutes\n\n"
                "Do you want to continue downloading?",
            )
            if not proceed:
                self._set_downloading_state(False)
                self._update_status("Download cancelled by user.", TEXT_SECONDARY)
                return

        self.pending_urls = urls
        if len(urls) == 1:
            self.downloader.download(
                url=urls[0],
                output_dir=output_dir,
                on_progress=lambda r, msg: self.after(0, self._on_progress, r, msg),
                on_complete=lambda path: self.after(0, self._on_complete, path, urls[0]),
                on_error=lambda err: self.after(0, self._on_error, err),
                options=options,
            )
        else:
            self.downloader.download_batch(
                urls=urls,
                output_dir=output_dir,
                on_progress=lambda r, msg: self.after(0, self._on_progress, r, msg),
                on_item_complete=lambda u, path: self.after(0, self._add_history_item, path, u),
                on_all_complete=lambda ok, fail: self.after(0, self._on_batch_complete, ok, fail),
                on_error=lambda err: self.after(0, self._on_error, err),
                options=options,
            )

    def _cancel_download(self) -> None:
        if self.is_downloading:
            self.downloader.cancel()
            self._update_status("Cancelling...", TEXT_SECONDARY)

    def _on_progress(self, ratio: float, message: str) -> None:
        self.progress_bar.set(ratio)
        self._update_status(message, TEXT_SECONDARY)

    def _on_complete(self, filepath: str, url: str = "") -> None:
        self.progress_bar.set(1.0)
        self._set_downloading_state(False)
        self.last_output_path = filepath
        filename = os.path.basename(filepath)
        self._update_status(f"Completed: {filename}", SUCCESS_GREEN)
        self.open_folder_btn.grid(row=0, column=1, padx=(8, 0))
        self._add_history_item(filepath, url)
        self._process_next_in_queue()

    def _on_batch_complete(self, ok: int, fail: int) -> None:
        self.progress_bar.set(1.0)
        self._set_downloading_state(False)
        self._update_status(f"Batch complete: {ok} succeeded, {fail} failed.", SUCCESS_GREEN)
        self.open_folder_btn.grid(row=0, column=1, padx=(8, 0))
        self._process_next_in_queue()

    def _process_next_in_queue(self) -> None:
        if not self.download_queue or self.is_downloading:
            return
        urls, output_dir, options = self.download_queue.pop(0)
        self._set_downloading_state(True)
        self.progress_bar.set(0)
        self._update_status(f"Starting queued item ({len(self.download_queue)} left)...", TEXT_SECONDARY)
        self._confirm_and_launch(urls, output_dir, options, 0, 0.0, 0)

    def _toggle_clipboard_watcher(self) -> None:
        if self.clip_watch_var.get():
            try:
                self.last_clipboard = self.clipboard_get().strip()
            except Exception:
                self.last_clipboard = ""
            self._poll_clipboard()

    def _poll_clipboard(self) -> None:
        if not self.clip_watch_var.get():
            return
        try:
            current = self.clipboard_get().strip()
            if current and current != self.last_clipboard:
                self.last_clipboard = current
                if current.startswith(("http://", "https://")) and self.active_mode == "Single URL":
                    self.url_entry.delete(0, "end")
                    self.url_entry.insert(0, current)
                    self._on_url_change()
                    self._update_status("Clipboard URL detected!", ACCENT_BLUE)
        except Exception:
            pass
        self.after(1500, self._poll_clipboard)

    def _load_history(self) -> list[dict]:
        if self.history_file.exists():
            try:
                data = json.loads(self.history_file.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
            except Exception:
                pass
        return []

    def _save_history(self) -> None:
        try:
            self.history_file.write_text(
                json.dumps(self.history, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _add_history_item(self, filepath: str, url: str = "") -> None:
        if not filepath or not os.path.isfile(filepath):
            return
        size_mb = os.path.getsize(filepath) / (1024 * 1024)
        entry = {
            "url": url,
            "path": filepath,
            "name": os.path.basename(filepath),
            "size": f"{size_mb:.1f} MB",
            "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        self.history = [h for h in self.history if h.get("path") != filepath]
        self.history.insert(0, entry)
        self.current_page = 1
        self._save_history()
        self._render_history()

    def _prev_page(self) -> None:
        if self.current_page > 1:
            self.current_page -= 1
            self._render_history()

    def _next_page(self) -> None:
        total_pages = max(1, (len(self.history) + self.page_size - 1) // self.page_size)
        if self.current_page < total_pages:
            self.current_page += 1
            self._render_history()

    def _render_history(self) -> None:
        for child in self.history_scroll.winfo_children():
            child.destroy()

        total_items = len(self.history)
        total_pages = max(1, (total_items + self.page_size - 1) // self.page_size)
        self.current_page = min(self.current_page, total_pages)
        self.page_label.configure(text=f"Page {self.current_page} / {total_pages}")
        self.prev_btn.configure(state="normal" if self.current_page > 1 else "disabled")
        self.next_btn.configure(state="normal" if self.current_page < total_pages else "disabled")

        if not self.history:
            empty_lbl = ctk.CTkLabel(
                self.history_scroll,
                text="No downloads yet.",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=TEXT_SECONDARY,
            )
            empty_lbl.grid(row=0, column=0, pady=24)
            return

        start = (self.current_page - 1) * self.page_size
        page_items = self.history[start : start + self.page_size]

        for idx, item in enumerate(page_items):
            row = ctk.CTkFrame(
                self.history_scroll,
                fg_color=BG_CARD,
                corner_radius=8,
                border_width=1,
                border_color=BORDER_CARD,
            )
            row.grid(row=idx, column=0, padx=4, pady=4, sticky="ew")
            row.grid_columnconfigure(0, weight=1)

            path = item.get("path", "")
            if path and path == self.editing_path:
                stem, ext = os.path.splitext(item.get("name", ""))
                edit_entry = ctk.CTkEntry(
                    row,
                    height=30,
                    corner_radius=6,
                    fg_color=INPUT_BG,
                    border_color=ACCENT_BLUE,
                    text_color=TEXT_PRIMARY,
                    font=ctk.CTkFont(family="Segoe UI", size=12),
                )
                edit_entry.insert(0, stem)
                edit_entry.grid(row=0, column=0, padx=(10, 6), pady=8, sticky="ew")
                edit_entry.focus_set()
                edit_entry.bind(
                    "<Return>",
                    lambda _e, p=path, ent=edit_entry: self._commit_inline_rename(p, ent.get()),
                )
                edit_entry.bind("<Escape>", lambda _e: self._cancel_inline_rename())

                save_btn = ctk.CTkButton(
                    row,
                    text="Save",
                    width=54,
                    height=28,
                    corner_radius=6,
                    fg_color=ACCENT_BLUE,
                    hover_color=ACCENT_BLUE_HOVER,
                    text_color="#FFFFFF",
                    font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                    command=lambda p=path, ent=edit_entry: self._commit_inline_rename(p, ent.get()),
                )
                save_btn.grid(row=0, column=1, padx=(0, 4), pady=8)

                cancel_edit_btn = ctk.CTkButton(
                    row,
                    text="Cancel",
                    width=58,
                    height=28,
                    corner_radius=6,
                    fg_color=INPUT_BG,
                    hover_color=BORDER_CARD,
                    text_color=TEXT_PRIMARY,
                    font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                    command=self._cancel_inline_rename,
                )
                cancel_edit_btn.grid(row=0, column=2, padx=(0, 8), pady=8)
                continue

            info_text = f"{item.get('name', 'Unknown')}\n{item.get('size', '')} • {item.get('time', '')}"
            lbl = ctk.CTkLabel(
                row,
                text=info_text,
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=TEXT_PRIMARY,
                anchor="w",
                justify="left",
            )
            lbl.grid(row=0, column=0, padx=10, pady=8, sticky="ew")

            play_btn = ctk.CTkButton(
                row,
                text="Play",
                width=52,
                height=28,
                corner_radius=6,
                fg_color=ACCENT_BLUE,
                hover_color=ACCENT_BLUE_HOVER,
                text_color="#FFFFFF",
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                command=lambda p=path: self._play_video(p),
            )
            play_btn.grid(row=0, column=1, padx=(4, 4), pady=8)

            rename_btn = ctk.CTkButton(
                row,
                text="Rename",
                width=60,
                height=28,
                corner_radius=6,
                fg_color=INPUT_BG,
                hover_color=BORDER_CARD,
                text_color=TEXT_PRIMARY,
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                command=lambda p=path: self._start_inline_rename(p),
            )
            rename_btn.grid(row=0, column=2, padx=(0, 4), pady=8)

            trash_btn = ctk.CTkButton(
                row,
                text="Delete",
                width=56,
                height=28,
                corner_radius=6,
                fg_color=DANGER_RED,
                hover_color=DANGER_RED_HOVER,
                text_color="#FFFFFF",
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                command=lambda p=path: self._delete_video(p),
            )
            trash_btn.grid(row=0, column=3, padx=(0, 8), pady=8)

    def _start_inline_rename(self, filepath: str) -> None:
        if not filepath or not os.path.exists(filepath):
            self._update_status("[E007] File not found on disk.", DANGER_RED)
            return
        self.editing_path = filepath
        self._render_history()

    def _cancel_inline_rename(self) -> None:
        self.editing_path = None
        self._render_history()

    def _commit_inline_rename(self, filepath: str, new_stem: str) -> None:
        self.editing_path = None
        if not filepath or not os.path.exists(filepath):
            self._update_status("[E007] File not found on disk.", DANGER_RED)
            self._render_history()
            return
        cleaned = new_stem.strip()
        if not cleaned:
            self._render_history()
            return
        _, ext = os.path.splitext(os.path.basename(filepath))
        safe_stem = sanitize_filename(cleaned)
        new_path = os.path.join(os.path.dirname(filepath), f"{safe_stem}{ext}")
        if new_path == filepath:
            self._render_history()
            return
        try:
            os.rename(filepath, new_path)
            for item in self.history:
                if item.get("path") == filepath:
                    item["path"] = new_path
                    item["name"] = os.path.basename(new_path)
            self._save_history()
            self._render_history()
            self._update_status(f"Renamed to: {os.path.basename(new_path)}", SUCCESS_GREEN)
        except OSError as exc:
            self._render_history()
            self._update_status(f"[E011] Rename failed: {exc}", DANGER_RED)

    def _play_video(self, filepath: str) -> None:
        if filepath and os.path.exists(filepath):
            os.startfile(filepath)
        else:
            self._update_status("[E007] File not found on disk.", DANGER_RED)

    def _delete_video(self, filepath: str) -> None:
        moved = move_to_recycle_bin(filepath)
        self.history = [h for h in self.history if h.get("path") != filepath]
        self._save_history()
        self._render_history()
        if moved:
            self._update_status("Moved file to Recycle Bin.", TEXT_SECONDARY)
        else:
            self._update_status("Removed from history.", TEXT_SECONDARY)

    def _on_error(self, error_msg: str) -> None:
        self._set_downloading_state(False)
        self._update_status(error_msg, DANGER_RED)

    def _update_status(self, text: str, color: str) -> None:
        self.status_label.configure(text=text, text_color=color)

    def _open_output_folder(self) -> None:
        target = self.last_output_path or self.folder_entry.get().strip()
        if target and os.path.isfile(target):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(target)])
        elif target and os.path.isdir(target):
            os.startfile(target)


if __name__ == "__main__":
    app = VideoDownloaderApp()
    app.mainloop()
