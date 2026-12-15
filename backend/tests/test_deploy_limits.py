"""Limity treści żądań w Caddy muszą przepuszczać to, co backend przyjmuje."""

import re
from pathlib import Path

from app.api.reporters import MAX_BODY_BYTES
from app.config import Settings

CADDYFILE = Path(__file__).resolve().parents[2] / "deploy" / "Caddyfile"
UNITS = {"KB": 10**3, "MB": 10**6, "GB": 10**9, "KiB": 2**10, "MiB": 2**20, "GiB": 2**30}


def _limits() -> dict[str, int]:
    text = CADDYFILE.read_text()
    found = re.findall(r"request_body @(\w+) \{\s*max_size (\d+)(\w+)", text)
    return {matcher: int(value) * UNITS[unit] for matcher, value, unit in found}


def test_reporter_limit_fits_largest_profile():
    assert _limits()["reporters"] >= MAX_BODY_BYTES


def test_other_limit_fits_upload_chunk():
    chunk = Settings.model_fields["upload_chunk_bytes"].default
    assert _limits()["other"] >= chunk


def _headers() -> dict[str, str]:
    text = CADDYFILE.read_text()
    block = re.search(r"header \{(.*?)\n\t\}", text, re.S)
    assert block, "Brak bloku header w Caddyfile"
    found = re.findall(r'^\s*(-?[\w-]+)\s*(?:"([^"]*)")?\s*$', block.group(1), re.M)
    return {name: value for name, value in found}


def test_caddy_sets_security_headers():
    headers = _headers()

    assert headers["Strict-Transport-Security"].startswith("max-age=")
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert "camera=()" in headers["Permissions-Policy"]
    csp = headers["Content-Security-Policy"]
    for directive in (
        "default-src 'self'",
        "script-src 'self'",
        "object-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
    ):
        assert directive in csp
    assert "unsafe-eval" not in csp and "-Server" in headers
