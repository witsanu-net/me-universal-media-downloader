"""Universal Media Download Engine orchestrating detection, extraction, and retries."""

from __future__ import annotations

import os
import threading
import time
from typing import Callable

from core.exceptions import DownloadCancelled, MediaDownloadError
from core.file_ops import cleanup_temp_files
from core.security import validate_url_security
from detectors.url_detector import detect_url
from engines.retry_manager import retry_download
from extractors.base import BaseExtractor, DownloadOptions
from extractors.direct import DirectExtractor
from extractors.ytdlp_extractor import YtDlpExtractor


class DownloadEngine:
    """Plugin-based Universal Media Downloader engine."""

    def __init__(self, extractors: list[BaseExtractor] | None = None) -> None:
        self.extractors: list[BaseExtractor] = extractors or [
            DirectExtractor(),
            YtDlpExtractor(),
        ]
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Signal the active download to stop."""
        self._cancel_event.set()

    def download(
        self,
        url: str,
        output_dir: str,
        on_progress: Callable[[float, str], None],
        on_complete: Callable[[str], None],
        on_error: Callable[[str], None],
        options: DownloadOptions | None = None,
    ) -> None:
        """Run the full download pipeline in a background thread."""
        self._cancel_event.clear()
        thread = threading.Thread(
            target=self._run_pipeline,
            args=(url, output_dir, on_progress, on_complete, on_error, options),
            daemon=True,
        )
        thread.start()

    def _run_pipeline(
        self,
        url: str,
        output_dir: str,
        on_progress: Callable[[float, str], None],
        on_complete: Callable[[str], None],
        on_error: Callable[[str], None],
        options: DownloadOptions | None = None,
    ) -> None:
        start_time = time.time()
        try:
            on_progress(0.0, "Validating URL & security...")
            safe_url = validate_url_security(url)
            detection = detect_url(safe_url)

            extractor = next(
                (ext for ext in self.extractors if ext.can_handle(detection)),
                None,
            )
            if not extractor:
                raise MediaDownloadError("E002", f"No extractor for {detection.kind}")

            on_progress(0.0, f"Using {extractor.name} extractor...")
            target_dir = self._resolve_output_dir(output_dir, options)
            filepath = retry_download(
                lambda: extractor.download(
                    detection,
                    target_dir,
                    on_progress,
                    self._cancel_event,
                    options=options,
                ),
                max_retries=3,
                cancel_event=self._cancel_event,
                on_retry=lambda attempt, delay, err: on_progress(
                    0.0, f"[{err.code}] Retrying ({attempt}/3) in {delay:.1f}s..."
                ),
            )
            on_complete(filepath)
        except DownloadCancelled:
            cleanup_temp_files(output_dir, start_time)
            on_error("Download cancelled and temp files cleaned.")
        except MediaDownloadError as exc:
            on_error(str(exc))
        except Exception as exc:
            on_error(str(MediaDownloadError("E008", str(exc))))

    def download_batch(
        self,
        urls: list[str],
        output_dir: str,
        on_progress: Callable[[float, str], None],
        on_item_complete: Callable[[str, str], None],
        on_all_complete: Callable[[int, int], None],
        on_error: Callable[[str], None],
        options: DownloadOptions | None = None,
    ) -> None:
        """Download multiple URLs sequentially in a background thread."""
        self._cancel_event.clear()
        thread = threading.Thread(
            target=self._run_batch_pipeline,
            args=(urls, output_dir, on_progress, on_item_complete, on_all_complete, on_error, options),
            daemon=True,
        )
        thread.start()

    def _run_batch_pipeline(
        self,
        urls: list[str],
        output_dir: str,
        on_progress: Callable[[float, str], None],
        on_item_complete: Callable[[str, str], None],
        on_all_complete: Callable[[int, int], None],
        on_error: Callable[[str], None],
        options: DownloadOptions | None = None,
    ) -> None:
        start_time = time.time()
        total = len(urls)
        succeeded = 0
        failed = 0

        try:
            for idx, url in enumerate(urls, start=1):
                if self._cancel_event.is_set():
                    raise DownloadCancelled("Download cancelled.")

                prefix = f"[{idx}/{total}]"
                on_progress((idx - 1) / total, f"{prefix} Validating...")
                try:
                    safe_url = validate_url_security(url)
                    detection = detect_url(safe_url)
                    extractor = next(
                        (ext for ext in self.extractors if ext.can_handle(detection)),
                        None,
                    )
                    if not extractor:
                        raise MediaDownloadError("E002", f"No extractor for {detection.kind}")

                    def item_progress(ratio: float, msg: str) -> None:
                        overall = ((idx - 1) + ratio) / total
                        on_progress(overall, f"{prefix} {msg}")

                    target_dir = self._resolve_output_dir(output_dir, options)
                    filepath = retry_download(
                        lambda: extractor.download(
                            detection,
                            target_dir,
                            item_progress,
                            self._cancel_event,
                            options=options,
                        ),
                        max_retries=3,
                        cancel_event=self._cancel_event,
                    )
                    succeeded += 1
                    on_item_complete(url, filepath)
                except DownloadCancelled:
                    raise
                except Exception:
                    failed += 1

            on_all_complete(succeeded, failed)
        except DownloadCancelled:
            cleanup_temp_files(output_dir, start_time)
            on_error("Batch download cancelled and temp files cleaned.")

    @staticmethod
    def _resolve_output_dir(base_dir: str, options: DownloadOptions | None) -> str:
        if not options or not options.auto_organize:
            return base_dir
        fmt = options.output_format.lower()
        sub = "Music" if fmt == "mp3" else "Videos"
        return os.path.join(base_dir, sub)

