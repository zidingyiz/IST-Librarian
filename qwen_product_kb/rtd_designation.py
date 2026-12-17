"""Shared recognition for formally encoded RTD material/resistance names."""

from __future__ import annotations

import re


RTD_MATERIAL_SYMBOLS = {
    "pt": "Platinum",
    "ni": "Nickel",
}

RTD_DESIGNATION_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<symbol>pt|ni)\s*[-_]?\s*"
    r"(?P<resistance>\d+(?:\.\d+)?)(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def is_standard_rtd_designation(value: object) -> bool:
    """Return true only when the complete token is a supported RTD designation."""
    return bool(RTD_DESIGNATION_RE.fullmatch(str(value or "").strip()))
