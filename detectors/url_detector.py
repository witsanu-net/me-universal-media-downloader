"""URL and content-type detector."""

from __future__ import annotations

import os
import urllib.parse
from dataclasses import dataclass

DIRECT_MEDIA_EXTENSIONS = {
    ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi",
    ".mp3", ".m4a", ".wav", ".flac", ".ogg",
    ".jpg", ".jpeg", ".png", ".webp", ".gif",
    ".pdf", ".zip",
}

STREAMING_EXTENSIONS = {".m3u8", ".mpd"}


@dataclass(frozen=True)
class DetectionResult:
    url: str
    domain: str
    kind: str  # "direct" | "stream" | "platform"


def detect_url(url: str) -> DetectionResult:
    """Classify a URL by domain and path extension."""
    parsed = urllib.parse.urlparse(url)
    domain = (parsed.hostname or "").lower()
    _, ext = os.path.splitext(parsed.path.lower())

    if ext in STREAMING_EXTENSIONS:
        kind = "stream"
    elif ext in DIRECT_MEDIA_EXTENSIONS:
        kind = "direct"
    else:
        kind = "platform"

    return DetectionResult(url=url, domain=domain, kind=kind)

