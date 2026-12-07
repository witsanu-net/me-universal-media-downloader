"""Retry manager with exponential backoff + jitter for transient errors."""

from __future__ import annotations

import random
import threading
import time
from typing import Callable, TypeVar

from core.exceptions import DownloadCancelled, MediaDownloadError

T = TypeVar("T")


def retry_download(
    download_func: Callable[[], T],
    max_retries: int = 3,
    cancel_event: threading.Event | None = None,
    on_retry: Callable[[int, float, MediaDownloadError], None] | None = None,
) -> T:
    """Retry only transient/retryable MediaDownloadError exceptions."""
    for attempt in range(max_retries):
        if cancel_event and cancel_event.is_set():
            raise DownloadCancelled("Download cancelled.")
        try:
            return download_func()
        except DownloadCancelled:
            raise
        except MediaDownloadError as exc:
            if not exc.retryable or attempt == max_retries - 1:
                raise
            delay = min(2**attempt, 30) + random.uniform(0, 1)
            if on_retry:
                on_retry(attempt + 1, delay, exc)
            time.sleep(delay)
    raise MediaDownloadError("E008", "Retry loop exhausted")

