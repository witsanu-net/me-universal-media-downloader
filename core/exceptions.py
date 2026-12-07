"""Structured error codes and exceptions for Universal Media Downloader."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ErrorInfo:
    code: str
    label: str
    retryable: bool = False


ERROR_CATALOG: dict[str, ErrorInfo] = {
    "E001": ErrorInfo("E001", "Invalid URL", retryable=False),
    "E002": ErrorInfo("E002", "Unsupported URL", retryable=False),
    "E003": ErrorInfo("E003", "Authentication Required", retryable=False),
    "E004": ErrorInfo("E004", "Access Denied", retryable=False),
    "E005": ErrorInfo("E005", "Network Timeout", retryable=True),
    "E006": ErrorInfo("E006", "Rate Limited", retryable=True),
    "E007": ErrorInfo("E007", "Content Not Found", retryable=False),
    "E008": ErrorInfo("E008", "Extractor Failed", retryable=False),
    "E009": ErrorInfo("E009", "Download Interrupted", retryable=True),
    "E010": ErrorInfo("E010", "File Corrupted", retryable=True),
    "E011": ErrorInfo("E011", "Storage Error", retryable=False),
    "E012": ErrorInfo("E012", "Unsupported Format", retryable=False),
}


class MediaDownloadError(Exception):
    """Base exception carrying a structured error code."""

    def __init__(self, code: str, detail: str = "") -> None:
        info = ERROR_CATALOG.get(code, ERROR_CATALOG["E008"])
        self.code = info.code
        self.label = info.label
        self.retryable = info.retryable
        self.detail = detail
        msg = f"[{self.code}] {self.label}"
        if detail:
            msg = f"{msg}: {detail}"
        super().__init__(msg)


class DownloadCancelled(Exception):
    """Raised when the user cancels an active download."""

