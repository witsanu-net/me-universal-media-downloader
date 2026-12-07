"""Direct HTTP/HTTPS media file extractor."""

from __future__ import annotations

import os
import threading
import urllib.error
import urllib.parse
import urllib.request

from core.exceptions import DownloadCancelled, MediaDownloadError
from core.security import sanitize_filename
from detectors.url_detector import DetectionResult
from extractors.base import BaseExtractor, DownloadOptions, ProgressCallback

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class DirectExtractor(BaseExtractor):
    """Downloads direct media files (MP4, MP3, images, PDFs, etc.) over HTTP/HTTPS."""

    name = "direct"

    def can_handle(self, detection: DetectionResult) -> bool:
        return detection.kind == "direct"

    def download(
        self,
        detection: DetectionResult,
        output_dir: str,
        on_progress: ProgressCallback,
        cancel_event: threading.Event,
        options: DownloadOptions | None = None,
    ) -> str:
        os.makedirs(output_dir, exist_ok=True)
        parsed = urllib.parse.urlparse(detection.url)
        raw_name = os.path.basename(parsed.path) or "media_file"
        orig_name = sanitize_filename(urllib.parse.unquote(raw_name))
        if options and options.custom_filename:
            _, orig_ext = os.path.splitext(orig_name)
            custom = sanitize_filename(options.custom_filename)
            filename = custom if os.path.splitext(custom)[1] else f"{custom}{orig_ext}"
        else:
            filename = orig_name
        dest_path = os.path.join(output_dir, filename)

        req = urllib.request.Request(
            detection.url,
            headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": detection.url},
        )

        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                chunk_size = 64 * 1024

                with open(dest_path, "wb") as f:
                    while True:
                        if cancel_event.is_set():
                            raise DownloadCancelled("Download cancelled.")
                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            ratio = min(1.0, downloaded / total)
                            on_progress(ratio, f"Downloading {ratio * 100:.1f}%")
                        else:
                            mb = downloaded / (1024 * 1024)
                            on_progress(0.5, f"Downloading {mb:.1f} MB")
        except DownloadCancelled:
            if os.path.exists(dest_path):
                os.remove(dest_path)
            raise
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise MediaDownloadError("E004", f"HTTP {exc.code}") from exc
            if exc.code == 404:
                raise MediaDownloadError("E007", "HTTP 404 Not Found") from exc
            if exc.code == 429:
                raise MediaDownloadError("E006", "HTTP 429 Too Many Requests") from exc
            if exc.code >= 500:
                raise MediaDownloadError("E005", f"HTTP {exc.code}") from exc
            raise MediaDownloadError("E008", f"HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise MediaDownloadError("E005", str(exc)) from exc
        except OSError as exc:
            raise MediaDownloadError("E011", str(exc)) from exc

        return dest_path

