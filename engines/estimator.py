"""Smart URL extraction and download time estimation."""

from __future__ import annotations

import re
import urllib.request
from typing import Iterable

import yt_dlp

from detectors.url_detector import detect_url

URL_EXTRACT_RE = re.compile(r"https?://(?:(?!https?://)[^\s\"'<>])+", re.IGNORECASE)


def extract_urls_from_text(text: str) -> list[str]:
    """Extract and deduplicate http/https URLs from arbitrary text."""
    seen: set[str] = set()
    result: list[str] = []
    for match in URL_EXTRACT_RE.findall(text):
        cleaned = match.rstrip(".,;)")
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def estimate_download_seconds(
    urls: Iterable[str],
    assumed_bytes_per_sec: float = 2.5 * 1024 * 1024,  # ~2.5 MB/s (20 Mbps)
) -> tuple[int, float]:
    """Estimate total bytes and download duration in seconds for a list of URLs."""
    total_bytes = 0
    for url in urls:
        detection = detect_url(url)
        if detection.kind == "direct":
            total_bytes += _head_content_length(url)
        else:
            total_bytes += _ytdlp_filesize(url)

    est_seconds = (total_bytes / assumed_bytes_per_sec) if total_bytes > 0 else 0.0
    return total_bytes, est_seconds


def _head_content_length(url: str) -> int:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return int(resp.headers.get("Content-Length") or 0)
    except Exception:
        return 0


def _ytdlp_filesize(url: str) -> int:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": 5,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                return 0
            return int(info.get("filesize") or info.get("filesize_approx") or 0)
    except Exception:
        return 0

