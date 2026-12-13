"""Text cleaning and Windows-safe filename sanitization utilities.

Rules:
- Display metadata (`title`, `source`, etc.) is cleaned of invisible spaces (`\\xa0`,
  zero-width chars) and excess whitespace, while preserving human punctuation (`:`, `?`, etc.).
- Filename sanitization is applied ONLY when constructing or comparing on-disk filenames,
  converting Windows-forbidden characters (`< > : " / \\ | ? *`) safely (`:` -> ` -`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

WINDOWS_FORBIDDEN_CHARS = '<>:"/\\|?*'
_FORBIDDEN_RE = re.compile(r'[<>:"/\\|?*]')
_INVISIBLE_SPACE_RE = re.compile(r"[\xa0\u2000-\u200b\u202f\u205f\u3000\ufeff]")
_MULTI_SPACE_RE = re.compile(r"\s+")

# Windows reserved device names (case-insensitive)
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


@dataclass(frozen=True)
class CleanResult:
    cleaned: str
    had_invisible_spaces: bool
    had_outer_or_extra_whitespace: bool


def clean_text_detailed(value: object) -> CleanResult:
    """Clean invisible spaces (`\\xa0`, etc.) and normalize whitespace."""
    if value is None:
        return CleanResult("", False, False)
    raw = str(value)
    had_invisible = bool(_INVISIBLE_SPACE_RE.search(raw))
    step1 = _INVISIBLE_SPACE_RE.sub(" ", raw)
    step2 = _MULTI_SPACE_RE.sub(" ", step1).strip()
    had_extra_ws = step2 != step1
    return CleanResult(step2, had_invisible, had_extra_ws)


def clean_text(value: object) -> str:
    """Return cleaned display text with invisible spaces and extra whitespace removed."""
    return clean_text_detailed(value).cleaned


def find_forbidden_windows_chars(text: str) -> list[str]:
    """Return ordered unique Windows-forbidden characters found in `text`."""
    if not text:
        return []
    seen: list[str] = []
    for ch in _FORBIDDEN_RE.findall(text):
        if ch not in seen:
            seen.append(ch)
    return seen


def sanitize_filename_part(text: str) -> str:
    """Sanitize a title or filename stem for Windows filesystems ONLY.

    Transformations:
    - Cleans invisible spaces (`\\xa0`, etc.)
    - Replaces `:` with ` -` (collapsing adjacent spaces so `A: B` -> `A - B`)
    - Replaces `/` and `\\` with `-`
    - Replaces `"` with `'`
    - Removes `?`, `*`, `<`, `>`, `|`
    - Collapses repeated spaces and strips trailing dots/spaces (disallowed on Windows)
    """
    cleaned = clean_text(text)
    if not cleaned:
        return ""

    # Colon -> " -" (normalize spacing cleanly around hyphen)
    sanitized = re.sub(r"\s*:\s*", " - ", cleaned)
    # Slashes -> "-"
    sanitized = re.sub(r"\s*[/\\]\s*", "-", sanitized)
    # Double quotes -> single quote
    sanitized = sanitized.replace('"', "'")
    # Remaining forbidden chars: ? * < > |
    sanitized = re.sub(r"[?*<>|]", "", sanitized)
    # Collapse spaces and strip trailing dots/spaces (Windows limitation)
    sanitized = _MULTI_SPACE_RE.sub(" ", sanitized).strip()
    sanitized = sanitized.rstrip(" .")

    if sanitized.upper() in _WINDOWS_RESERVED_NAMES:
        sanitized = f"{sanitized}_"

    return sanitized


def build_expected_filename(order_code: str, title: str, extension: str | None) -> str:
    """Build `<Order>.- <SanitizedTitle>.<Extension>` safely."""
    safe_title = sanitize_filename_part(title)
    ext = clean_text(extension).lstrip(".") if extension else ""
    if ext and ext != ".":
        return f"{order_code}.- {safe_title}.{ext}"
    return f"{order_code}.- {safe_title}"
