"""Helpers for keeping extracted PDF/OCR text safe at UTF-8 boundaries."""

from __future__ import annotations

import re
from typing import Any


_UNPAIRED_SURROGATE = re.compile(r"[\ud800-\udfff]")


def sanitize_unicode(value: Any) -> Any:
    """Replace invalid UTF-16 surrogate code points recursively.

    Some malformed PDF font maps produce lone surrogate characters.  Python
    strings can temporarily contain them, but UTF-8 files and HTTP responses
    cannot encode them.  Replacing only those invalid code points preserves all
    other extracted text and prevents one PDF from stopping a batch audit.
    """
    if isinstance(value, str):
        return _UNPAIRED_SURROGATE.sub("\ufffd", value)
    if isinstance(value, dict):
        return {sanitize_unicode(key): sanitize_unicode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [sanitize_unicode(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_unicode(item) for item in value)
    return value
