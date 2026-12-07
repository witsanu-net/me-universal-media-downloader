"""Facade connecting the Light Mode GUI to the Universal DownloadEngine."""

from __future__ import annotations

from engines.download_engine import DownloadEngine


class VideoDownloader(DownloadEngine):
    """Backward-compatible alias for DownloadEngine used by app.py."""
