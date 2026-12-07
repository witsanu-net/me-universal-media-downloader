"""yt-dlp + ffmpeg extractor for media platforms and HLS/DASH streams."""

from __future__ import annotations

import os
import re
import threading
import urllib.parse
import urllib.request
from typing import Optional

import yt_dlp

from core.exceptions import DownloadCancelled, MediaDownloadError
from core.security import sanitize_filename
from detectors.url_detector import DetectionResult
from extractors.base import BaseExtractor, DownloadOptions, ProgressCallback

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

MEDIA_URL_PATTERN = re.compile(
    r"""(?:https?:)?//[^\s"'<>]+?\.(?:m3u8|mpd|mp4|webm|mov|m4v)(?:\?[^\s"'<>]*)?""",
    re.IGNORECASE,
)


class YtDlpExtractor(BaseExtractor):
    """Handles streaming URLs (.m3u8/.mpd) and supported media platforms via yt-dlp."""

    name = "yt-dlp"

    def can_handle(self, detection: DetectionResult) -> bool:
        return detection.kind in {"stream", "platform"}

    def download(
        self,
        detection: DetectionResult,
        output_dir: str,
        on_progress: ProgressCallback,
        cancel_event: threading.Event,
        options: DownloadOptions | None = None,
    ) -> str:
        os.makedirs(output_dir, exist_ok=True)
        opts = options or DownloadOptions()

        def progress_hook(d: dict) -> None:
            if cancel_event.is_set():
                raise DownloadCancelled("Download cancelled by user.")

            status = d.get("status")
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes", 0)
                ratio = (downloaded / total) if total > 0 else 0.0
                ratio = max(0.0, min(1.0, ratio))

                speed = (d.get("_speed_str") or "").strip()
                eta = (d.get("_eta_str") or "").strip()
                parts = [f"Downloading {ratio * 100:.1f}%"]
                if speed:
                    parts.append(speed)
                if eta:
                    parts.append(f"ETA {eta}")
                on_progress(ratio, " • ".join(parts))
            elif status == "finished":
                target_ext = opts.output_format.upper()
                on_progress(1.0, f"Processing {target_ext}...")

        ydl_opts = self._build_ydl_opts(detection.url, output_dir, opts, progress_hook)

        try:
            return self._run_ytdlp(detection.url, ydl_opts, opts.output_format) or output_dir
        except DownloadCancelled:
            raise
        except yt_dlp.utils.UnsupportedError:
            on_progress(0.0, "Detecting embedded media stream...")
            embedded_url = self._detect_embedded_media(detection.url)
            if not embedded_url:
                raise MediaDownloadError("E002", "No downloadable media stream found")
            try:
                return self._run_ytdlp(embedded_url, ydl_opts, opts.output_format) or output_dir
            except DownloadCancelled:
                raise
            except yt_dlp.utils.DownloadError as exc:
                raise self._map_ytdlp_error(exc) from exc
        except yt_dlp.utils.DownloadError as exc:
            raise self._map_ytdlp_error(exc) from exc

    @staticmethod
    def _build_ydl_opts(
        url: str,
        output_dir: str,
        opts: DownloadOptions,
        progress_hook,
    ) -> dict:
        fmt = opts.output_format.lower()
        h_filter = f"[height<={opts.max_height}]" if opts.max_height else ""

        if opts.custom_filename:
            safe_stem = sanitize_filename(os.path.splitext(opts.custom_filename)[0])
            outtmpl = os.path.join(output_dir, f"{safe_stem}.%(ext)s")
        else:
            outtmpl = os.path.join(output_dir, "%(title)s.%(ext)s")

        ydl_opts: dict = {
            "outtmpl": outtmpl,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "hls_prefer_native": True,
            "http_headers": {
                "User-Agent": DEFAULT_USER_AGENT,
                "Referer": url,
            },
            "progress_hooks": [progress_hook],
        }

        if fmt == "mp3":
            ydl_opts["format"] = "bestaudio/best"
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ]
        else:
            if fmt == "mp4":
                ydl_opts["format"] = (
                    f"bestvideo{h_filter}[vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
                    f"best{h_filter}[ext=mp4]/bestvideo{h_filter}+bestaudio/best"
                )
            else:
                ydl_opts["format"] = f"bestvideo{h_filter}+bestaudio/best{h_filter}/best"
            ydl_opts["merge_output_format"] = fmt

        if opts.subtitles and fmt != "mp3":
            ydl_opts["writesubtitles"] = True
            ydl_opts["writeautomaticsub"] = True
            ydl_opts["subtitleslangs"] = ["th", "en"]

        if opts.rate_limit_bytes:
            ydl_opts["ratelimit"] = opts.rate_limit_bytes

        if opts.trim_start or opts.trim_end:
            start_s = YtDlpExtractor._parse_time_to_sec(opts.trim_start) or 0.0
            end_s = YtDlpExtractor._parse_time_to_sec(opts.trim_end) or float("inf")
            if end_s > start_s:
                ydl_opts["download_ranges"] = yt_dlp.utils.download_range_func(
                    None, [(start_s, end_s)]
                )
                ydl_opts["force_keyframes_at_cuts"] = True

        return ydl_opts

    @staticmethod
    def _parse_time_to_sec(time_str: str | None) -> float | None:
        if not time_str:
            return None
        parts = time_str.strip().split(":")
        try:
            if len(parts) == 1:
                return float(parts[0])
            if len(parts) == 2:
                return int(parts[0]) * 60 + float(parts[1])
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        except ValueError:
            return None
        return None

    @staticmethod
    def _run_ytdlp(url: str, ydl_opts: dict, target_ext: str) -> Optional[str]:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                return None
            prepared = ydl.prepare_filename(info)
            base, _ = os.path.splitext(prepared)
            final_path = f"{base}.{target_ext}"
            return final_path if os.path.exists(final_path) else prepared

    @staticmethod
    def _map_ytdlp_error(exc: Exception) -> MediaDownloadError:
        msg = str(exc).lower()
        if "429" in msg or "too many requests" in msg:
            return MediaDownloadError("E006", str(exc))
        if "403" in msg or "forbidden" in msg:
            return MediaDownloadError("E004", str(exc))
        if "401" in msg or "sign in" in msg or "login" in msg:
            return MediaDownloadError("E003", str(exc))
        if "404" in msg or "not found" in msg:
            return MediaDownloadError("E007", str(exc))
        if "timed out" in msg or "timeout" in msg:
            return MediaDownloadError("E005", str(exc))
        if "unsupported url" in msg:
            return MediaDownloadError("E002", str(exc))
        return MediaDownloadError("E008", str(exc))

    @classmethod
    def _detect_embedded_media(cls, page_url: str, depth: int = 0) -> Optional[str]:
        req = urllib.request.Request(
            page_url,
            headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": page_url},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                html = resp.read(2_000_000).decode("utf-8", errors="ignore")
        except Exception:
            return None

        normalized = html.replace("\\/", "/")
        matches = MEDIA_URL_PATTERN.findall(normalized)
        if matches:
            for ext in (".m3u8", ".mpd", ".mp4"):
                for match in matches:
                    if ext in match.lower():
                        return urllib.parse.urljoin(page_url, match)
            return urllib.parse.urljoin(page_url, matches[0])

        if depth == 0:
            iframe_srcs = re.findall(
                r"""<iframe[^>]+src=["']([^"']+)["']""",
                normalized,
                re.IGNORECASE,
            )
            for src in iframe_srcs:
                iframe_url = urllib.parse.urljoin(page_url, src)
                if iframe_url.startswith(("http://", "https://")):
                    found = cls._detect_embedded_media(iframe_url, depth=1)
                    if found:
                        return found
        return None

