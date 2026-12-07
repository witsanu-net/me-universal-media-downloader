"""Base interface and options for modular media extractors."""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from detectors.url_detector import DetectionResult

ProgressCallback = Callable[[float, str], None]


@dataclass(frozen=True)
class DownloadOptions:
    """User-selected download format and quality options."""

    output_format: str = "mp4"  # "mp4" | "mkv" | "webm" | "mp3"
    max_height: int | None = None  # None = Best, or 2160, 1440, 1080, 720, 480, 360
    subtitles: bool = False
    custom_filename: str | None = None
    auto_organize: bool = False
    rate_limit_bytes: int | None = None  # e.g. 5 * 1024 * 1024 for 5 MB/s
    trim_start: str | None = None  # e.g. "00:00:30"
    trim_end: str | None = None  # e.g. "00:01:45"


class BaseExtractor(ABC):
    """Plugin-based extractor interface."""

    name: str = "base"

    @abstractmethod
    def can_handle(self, detection: DetectionResult) -> bool:
        """Return True if this extractor can handle the detected URL."""

    @abstractmethod
    def download(
        self,
        detection: DetectionResult,
        output_dir: str,
        on_progress: ProgressCallback,
        cancel_event: threading.Event,
        options: DownloadOptions | None = None,
    ) -> str:
        """Download media and return the resulting local file path."""
