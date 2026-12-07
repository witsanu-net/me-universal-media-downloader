"""Security utilities: URL validation, SSRF protection, and path sanitization."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import urllib.parse

from core.exceptions import MediaDownloadError

ALLOWED_SCHEMES = {"http", "https"}
SAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def validate_url_security(url: str) -> str:
    """Validate URL format and block localhost / private / reserved IP addresses (SSRF)."""
    cleaned = url.strip()
    if not cleaned:
        raise MediaDownloadError("E001", "URL is empty")

    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES or not parsed.netloc:
        raise MediaDownloadError("E001", "Only valid http/https URLs are supported")

    hostname = parsed.hostname
    if not hostname:
        raise MediaDownloadError("E001", "Missing hostname")

    if hostname.lower() in {"localhost", "localhost.localdomain"}:
        raise MediaDownloadError("E004", "Access to localhost is blocked")

    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        raise MediaDownloadError("E005", f"Could not resolve host: {hostname}")

    for info in addr_infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
        ):
            raise MediaDownloadError("E004", f"Blocked private/reserved IP: {ip_str}")

    return cleaned


def sanitize_filename(name: str, default: str = "download") -> str:
    """Prevent path traversal and strip invalid Windows filename characters."""
    base = os.path.basename(name.strip())
    cleaned = SAFE_FILENAME_RE.sub("_", base).strip(". ")
    return cleaned or default

