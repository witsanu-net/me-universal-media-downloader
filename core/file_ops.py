"""Safe file operations: Windows Recycle Bin deletion and temp file cleanup."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

FO_DELETE = 3
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMATION = 0x0010
FOF_SILENT = 0x0004


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def move_to_recycle_bin(filepath: str) -> bool:
    """Safely move a file to the Windows Recycle Bin."""
    if not filepath or not os.path.exists(filepath):
        return False

    norm_path = os.path.normpath(filepath) + "\0\0"
    op = _SHFILEOPSTRUCTW(
        hwnd=None,
        wFunc=FO_DELETE,
        pFrom=norm_path,
        pTo=None,
        fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT,
        fAnyOperationsAborted=False,
        hNameMappings=None,
        lpszProgressTitle=None,
    )
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return result == 0 and not op.fAnyOperationsAborted


def cleanup_temp_files(output_dir: str, since_timestamp: float) -> None:
    """Remove partial/temp files (.part, .ytdl, .tmp) created after since_timestamp."""
    if not os.path.isdir(output_dir):
        return
    temp_suffixes = (".part", ".ytdl", ".tmp", ".temp")
    try:
        for entry in os.scandir(output_dir):
            if not entry.is_file():
                continue
            name_lower = entry.name.lower()
            if name_lower.endswith(temp_suffixes) or ".part-" in name_lower:
                try:
                    if entry.stat().st_mtime >= since_timestamp - 2.0:
                        os.remove(entry.path)
                except OSError:
                    pass
    except OSError:
        pass

