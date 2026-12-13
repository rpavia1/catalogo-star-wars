"""English Wookieepedia `Timeline_of_canon_media` parser, 2-level matcher & calibration ops.

CRITICAL RULES:
- ALWAYS fetches the English page `https://starwars.fandom.com/wiki/Timeline_of_canon_media`
  via `https://starwars.fandom.com/api.php` (reusing `app/wookieepedia_enricher.py`).
- `†` means "Exact placement currently unknown" (uncertain chronological placement), NOT audiobook.
- Propagates `rowspan` cells cleanly (especially `Year` and `Released`).
- Uses SQLite `catalog_items` as the catalog source and writes automatic JSON backups via `app/backup.py`.
"""

from __future__ import annotations

import bisect
import json
import math
import re
import urllib.parse
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Callable

from app.backup import create_json_backup
from app.config import AppConfig
from app.database import get_connection, init_db
from app.sanitizer import clean_text
from app.wookieepedia_enricher import (
    WOOKIEEPEDIA_BASE,
    _api_request,
    extract_english_wiki_title,
)

TIMELINE_PAGE_TITLE = "Timeline_of_canon_media"
TIMELINE_MAX_BYTES = 45 * 1024 * 1024  # 45 MB generous cap for full Timeline HTML

VALID_TIMELINE_STATUSES = frozenset({"matched", "probable", "ignored", "missing", "unreviewed"})

# Canonical Wookieepedia badge code -> local catalog `mapped_type`
WOOKIEEPEDIA_TYPE_MAP: dict[str, str] = {
    "F": "Film",
    "N": "Novel",
    "JR": "Junior Novel",
    "YR": "Young Readers",
    "VG": "Videogame",
    "TV": "Television",
    "C": "Comic",
    "SS": "Short Story",
    "RPG": "RPG",
    "A": "Audiobook",
    "P": "Promotional",
    "ADAPT": "Adaptations",
}

# Compatible local `catalog_items.item_type` sets for automatic matching
_COMPATIBLE_CATALOG_TYPES: dict[str, frozenset[str]] = {
    "Film": frozenset({"film"}),
    "Novel": frozenset({"novel", "audiobook"}),
    "Junior Novel": frozenset({"junior novel", "audiobook"}),
    "Audiobook": frozenset({"audiobook", "novel", "junior novel"}),
    "Videogame": frozenset({"videogame", "video game"}),
    "Television": frozenset({"television", "tv"}),
    "Comic": frozenset({"comic"}),
    "Short Story": frozenset({"short story"}),
}

# Excluded Wookieepedia badges that do not belong to the local catalog by default
EXCLUDED_WOOKIEEPEDIA_CODES = frozenset({"YR", "P", "RPG", "ADAPT"})

_CODE_ALIASES: dict[str, str] = {
    "F": "F",
    "FILM": "F",
    "FILMS": "F",
    "MOVIE": "F",
    "N": "N",
    "NOVEL": "N",
    "NOVELS": "N",
    "ADULT NOVEL": "N",
    "BOOK": "N",
    "JR": "JR",
    "JUNIOR": "JR",
    "JUNIOR NOVEL": "JR",
    "JUNIOR READER": "JR",
    "YOUNG ADULT": "N",
    "YA": "N",
    "YR": "YR",
    "YOUNG": "YR",
    "YOUNG READER": "YR",
    "YOUNG READERS": "YR",
    "VG": "VG",
    "VIDEOGAME": "VG",
    "VIDEO GAME": "VG",
    "VIDEO GAMES": "VG",
    "GAME": "VG",
    "TV": "TV",
    "TELEVISION": "TV",
    "TV SERIES": "TV",
    "TV EPISODE": "TV",
    "C": "C",
    "COMIC": "C",
    "COMICS": "C",
    "COMIC BOOK": "C",
    "MANGA": "C",
    "GRAPHIC NOVEL": "C",
    "SS": "SS",
    "SHORT": "SS",
    "SHORT STORY": "SS",
    "SHORT STORIES": "SS",
    "RPG": "RPG",
    "ROLEPLAYING": "RPG",
    "ROLEPLAYING GAME": "RPG",
    "A": "A",
    "AUDIO": "A",
    "AUDIOBOOK": "A",
    "AUDIOBOOKS": "A",
    "AUDIO DRAMA": "A",
    "P": "P",
    "PROMO": "P",
    "PROMOTIONAL": "P",
    "PROMOTIONAL MATERIAL": "P",
    "ADAPT": "ADAPT",
    "ADAPT.": "ADAPT",
    "ADAPTATION": "ADAPT",
    "ADAPTATIONS": "ADAPT",
}

_FOOTNOTE_RE = re.compile(r"\[\s*[a-zA-Z0-9]+\s*\]")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_YEAR_NUM_RE = re.compile(
    r"(?:c\.\s*)?(?:~?\s*)?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(?:[–—-]\s*(?:\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*)?(BBY|ABY)\b",
    re.IGNORECASE,
)
_LEADING_PREFIX_RE = re.compile(
    r"^(?:\[\s*)?(?:INSIDER|SW\.COM|STARWARS\.COM)(?:\s*\])?[\s:–—-]+",
    re.IGNORECASE,
)
_QUOTED_ANTHOLOGY_RE = re.compile(
    r'^["“]([^"”]+)["”]\s*(?:[—–]\s*|\s+-\s+).+$'
)
_SUBBULLET_SPLIT_RE = re.compile(
    r"(?:\s*•\s*|\n+\s*\(?(?:•|\*|Occurs concurrently|Flashback|Includes|Set |Takes place|Originally|Reprints|Collected in|Part of|Released ))",
    re.IGNORECASE,
)
_ISSUE_HASH_RE = re.compile(r"#\s*0*(\d+)")
_LEADING_ZERO_NUM_RE = re.compile(r"\b0+(\d+)\b")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_TRAILING_PART_RE = re.compile(
    r"(?:\s*[-:,]?\s*\(?\s*(?:part|pt\.?)\s*0*(\d+)\s*\)?|\s+0*(\d+))\s*$",
    re.IGNORECASE,
)


class TimelineSyncError(Exception):
    """Domain error for Timeline sync or calibration actions."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_backup(config: AppConfig, reason: str) -> str | None:
    try:
        path = create_json_backup(config, reason=reason)
        return str(path) if path else None
    except OSError:
        return None


def _format_year_display(raw_year: str | None, year_num: float | None) -> str:
    if year_num is not None:
        if year_num < 0:
            val = abs(year_num)
            n = str(int(val)) if val.is_integer() else f"{val:g}"
            return f"{n} BBY"
        if year_num > 0:
            n = str(int(year_num)) if year_num.is_integer() else f"{year_num:g}"
            return f"{n} ABY"
        return "0 BBY/ABY"
    if raw_year and raw_year.strip() not in ("", "."):
        return raw_year.strip()
    return "-"


# ---------------------------------------------------------------------------
# 1. Text Cleaning & Normalization (Timeline + `catalog_items`)
# ---------------------------------------------------------------------------


def parse_timeline_year(raw_text: str | None) -> tuple[str | None, float | None]:
    """Parse Wookieepedia `Year` cell into `(chronological_year_raw, chronological_year_num)`."""
    if not raw_text:
        return None, None
    cleaned = _FOOTNOTE_RE.sub("", raw_text)
    cleaned = clean_text(cleaned)
    if not cleaned or cleaned in (".", "-", "—", "–"):
        return None, None

    # Handle "0 BBY/ABY" or "0 BBY" or "0 ABY"
    m = _YEAR_NUM_RE.search(cleaned)
    if not m:
        return cleaned, None

    num_str = m.group(1).replace(",", "")
    era_tag = m.group(2).upper()
    try:
        val = float(num_str)
    except ValueError:
        return cleaned, None

    if val == 0.0:
        return cleaned, 0.0
    if era_tag == "BBY":
        return cleaned, -val
    return cleaned, val


def parse_timeline_release_date(raw_text: str | None) -> str | None:
    """Extract strict `YYYY-MM-DD` release date from the `Released` column, or None."""
    if not raw_text:
        return None
    cleaned = _FOOTNOTE_RE.sub("", raw_text)
    m = _ISO_DATE_RE.search(cleaned)
    if not m:
        return None
    return m.group(1)


def clean_timeline_title(
    raw_text: str, *, has_dagger_hint: bool = False
) -> tuple[str, str, bool]:
    """Clean a Wookieepedia Timeline `Title` cell.

    Returns `(raw_title, clean_title, uncertain_placement)`:
    - Strips sub-bullets (`• Occurs concurrently with...`) and `[1]` footnotes.
    - Detects `†` (`uncertain_placement = True`) and removes it from `clean_title`.
    - Extracts quoted story title from `"Title" — Anthology/Magazine` formats.
    - Removes `INSIDER` / `SW.COM` prefixes and invisible spaces.
    """
    text = raw_text or ""
    # Strip sub-bullets first so notes don't pollute title
    primary_part = _SUBBULLET_SPLIT_RE.split(text, maxsplit=1)[0]
    primary_part = _FOOTNOTE_RE.sub("", primary_part)
    primary_part = clean_text(primary_part)

    uncertain = bool(has_dagger_hint or ("†" in primary_part))
    raw_title = primary_part

    # Build clean_title
    cleaned = primary_part.replace("†", " ")
    # Remove trailing footnote asterisk(s) used on Wookieepedia
    cleaned = re.sub(r"\s*\*+\s*$", "", cleaned)
    cleaned = clean_text(cleaned)

    # Remove INSIDER / SW.COM prefixes (possibly repeated or followed by colon/space)
    for _ in range(2):
        next_c = _LEADING_PREFIX_RE.sub("", cleaned).strip()
        if next_c == cleaned:
            break
        cleaned = next_c

    # Extract main title ONLY when starting with quotes (`"Story Title" — Anthology/Magazine`, typical of `SS`).
    # For all unquoted titles (comics, novels, TV, etc.), KEEP the full text and convert `—` -> `-`
    # so `<Series> — <Title>` aligns cleanly with `<Series> - <Title>`.
    m_quoted = _QUOTED_ANTHOLOGY_RE.match(cleaned)
    if m_quoted:
        cleaned = clean_text(m_quoted.group(1))
    elif len(cleaned) >= 2 and (
        (cleaned[0] == '"' and cleaned[-1] == '"')
        or (cleaned[0] == "“" and cleaned[-1] == "”")
    ):
        cleaned = clean_text(cleaned[1:-1])
    else:
        cleaned = re.sub(r"\s*—\s*", " - ", cleaned)
        cleaned = clean_text(cleaned)

    # Final cleanup of stray leading/trailing quotes & spaces
    cleaned = cleaned.strip(' "“”')
    cleaned = clean_text(cleaned)
    if not cleaned:
        cleaned = clean_text(raw_title.replace("†", ""))
    return raw_title, cleaned, uncertain


def normalize_title_for_match(text: str | None) -> str:
    """Normalize a title (from Timeline OR `catalog_items`) for resilient comparison.

    - Removes `†`, footnotes `[1]`, invisible spaces, and `INSIDER`/`SW.COM` prefixes.
    - Normalizes `: ` <-> ` - `, dashes `–`/`—`/`-`, `#01` <-> `1`, leading zeros (`01` <-> `1`).
    """
    if not text:
        return ""
    s = str(text)
    s = s.replace("†", " ")
    s = _FOOTNOTE_RE.sub(" ", s)
    s = clean_text(s)
    s = _LEADING_PREFIX_RE.sub("", s)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    # Normalize `: ` and ` - ` / `–` / `—` uniformly
    s = re.sub(r"\s*[:–—-]\s*", " ", s)
    # Normalize comic issue `#01` / `#1` -> `1`
    s = _ISSUE_HASH_RE.sub(r" \1", s)
    # Normalize leading zeros in numbers (01 -> 1, 005 -> 5, 2020 stays 2020)
    s = _LEADING_ZERO_NUM_RE.sub(r"\1", s)
    # Remove apostrophes inside words so `Jedi's` == `Jedis` if needed, or replace non-alnum
    s = s.replace("'", "")
    s = _NON_ALNUM_RE.sub(" ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _strip_star_wars_prefix(norm_title: str) -> str:
    """Strip leading `star wars ` only if the remainder is meaningful (not just a number)."""
    if norm_title.startswith("star wars "):
        rest = norm_title[len("star wars ") :].strip()
        if rest and not rest.isdigit() and len(rest) >= 3:
            return rest
    return norm_title


def _title_tokens(norm_title: str) -> set[str]:
    stop = {"the", "a", "an", "of", "in", "on", "to", "and", "star", "wars"}
    toks = {t for t in norm_title.split() if t and t not in stop}
    return toks or set(norm_title.split())


def _token_jaccard(a: str, b: str) -> float:
    ta = _title_tokens(a)
    tb = _title_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# ---------------------------------------------------------------------------
# 2. HTML Parser for `Timeline_of_canon_media` (with `rowspan` propagation)
# ---------------------------------------------------------------------------


@dataclass
class _ParsedCell:
    is_header: bool = False
    rowspan: int = 1
    colspan: int = 1
    data_sort_value: str | None = None
    classes: list[str] = field(default_factory=list)
    primary_chunks: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    has_dagger: bool = False

    @property
    def text(self) -> str:
        return "".join(self.primary_chunks)


@dataclass
class _ParsedRow:
    classes: list[str] = field(default_factory=list)
    cells: list[_ParsedCell] = field(default_factory=list)


@dataclass
class ParsedTimelineEntry:
    timeline_index: int
    raw_title: str
    clean_title: str
    wookieepedia_code: str
    mapped_type: str
    chronological_year_raw: str | None
    chronological_year_num: float | None
    release_date: str | None
    uncertain_placement: bool
    wookieepedia_url: str | None


class _TimelineTableExtractor(HTMLParser):
    """Extract top-level wikitables from MediaWiki parsed HTML, ignoring nested sub-bullets & footnotes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[_ParsedRow]] = []

        self._table_depth = 0
        self._current_table: list[_ParsedRow] | None = None
        self._current_row: _ParsedRow | None = None
        self._current_cell: _ParsedCell | None = None

        # Depth trackers inside a cell
        self._sup_depth = 0
        self._sublist_depth = 0  # <ul>, <ol>, <dl> inside Title cell (sub-bullets)
        self._skip_tag_depth = 0  # <style>, <script>
        self._in_link = False
        self._cur_link_href: str | None = None
        self._cur_link_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = (attr_map.get("class") or "").split()

        if tag == "table":
            self._table_depth += 1
            if self._table_depth == 1:
                self._current_table = []
            return

        if self._table_depth != 1 or self._current_table is None:
            return

        if tag == "tr":
            self._current_row = _ParsedRow(classes=classes)
            return

        if self._current_row is None:
            return

        if tag in ("td", "th") and self._current_cell is None:
            try:
                rowspan = max(1, int(attr_map.get("rowspan") or 1))
            except ValueError:
                rowspan = 1
            try:
                colspan = max(1, int(attr_map.get("colspan") or 1))
            except ValueError:
                colspan = 1
            self._current_cell = _ParsedCell(
                is_header=(tag == "th"),
                rowspan=rowspan,
                colspan=colspan,
                data_sort_value=attr_map.get("data-sort-value"),
                classes=classes,
            )
            title_attr = attr_map.get("title")
            if title_attr:
                self._current_cell.hints.append(title_attr)
            return

        if self._current_cell is None:
            return

        if tag in ("style", "script"):
            self._skip_tag_depth += 1
            return

        if tag in ("ul", "ol", "dl"):
            self._sublist_depth += 1
            return

        if tag == "sup":
            self._sup_depth += 1
            return

        if self._sublist_depth > 0 or self._skip_tag_depth > 0:
            return

        if tag == "br":
            self._current_cell.primary_chunks.append("\n")
            return

        if tag == "img":
            for k in ("alt", "title", "data-image-name"):
                v = attr_map.get(k)
                if v:
                    self._current_cell.hints.append(v)
            return

        if tag == "span":
            t = attr_map.get("title")
            if t:
                self._current_cell.hints.append(t)
            return

        if tag == "a" and self._sup_depth == 0:
            t = attr_map.get("title")
            if t:
                self._current_cell.hints.append(t)
            href = attr_map.get("href")
            if href and not self._in_link:
                self._in_link = True
                self._cur_link_href = href
                self._cur_link_buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "table":
            if self._table_depth == 1 and self._current_table is not None:
                self.tables.append(self._current_table)
                self._current_table = None
                self._current_row = None
                self._current_cell = None
            self._table_depth = max(0, self._table_depth - 1)
            return

        if self._table_depth != 1 or self._current_table is None:
            return

        if tag == "tr" and self._current_row is not None:
            if self._current_cell is not None:
                self._current_row.cells.append(self._current_cell)
                self._current_cell = None
            self._current_table.append(self._current_row)
            self._current_row = None
            return

        if self._current_cell is None:
            return

        if tag in ("td", "th"):
            if self._in_link and self._cur_link_href:
                self._current_cell.links.append(
                    (self._cur_link_href, clean_text("".join(self._cur_link_buf)))
                )
            self._in_link = False
            self._cur_link_href = None
            self._cur_link_buf = []
            self._sup_depth = 0
            self._sublist_depth = 0
            self._skip_tag_depth = 0
            if self._current_row is not None:
                self._current_row.cells.append(self._current_cell)
            self._current_cell = None
            return

        if tag in ("style", "script") and self._skip_tag_depth > 0:
            self._skip_tag_depth -= 1
            return

        if tag in ("ul", "ol", "dl") and self._sublist_depth > 0:
            self._sublist_depth -= 1
            return

        if tag == "sup" and self._sup_depth > 0:
            self._sup_depth -= 1
            return

        if tag == "a" and self._in_link:
            if self._cur_link_href:
                self._current_cell.links.append(
                    (self._cur_link_href, clean_text("".join(self._cur_link_buf)))
                )
            self._in_link = False
            self._cur_link_href = None
            self._cur_link_buf = []

    def handle_data(self, data: str) -> None:
        if self._current_cell is None or self._skip_tag_depth > 0 or self._sublist_depth > 0:
            return
        # Always detect dagger `†` even if placed inside `<sup>†</sup>`
        if "†" in data:
            self._current_cell.has_dagger = True
        if self._sup_depth > 0:
            return
        self._current_cell.primary_chunks.append(data)
        if self._in_link:
            self._cur_link_buf.append(data)


def _normalize_wookieepedia_code(
    type_cell: _ParsedCell, row_classes: list[str]
) -> tuple[str, str]:
    """Resolve Wookieepedia media type badge into `(wookieepedia_code, mapped_type)`."""
    candidates: list[str] = []

    raw_text = clean_text(_FOOTNOTE_RE.sub("", type_cell.text))
    if raw_text:
        candidates.append(raw_text)
    if type_cell.data_sort_value:
        candidates.append(clean_text(type_cell.data_sort_value))
    for h in type_cell.hints:
        cleaned_h = clean_text(h)
        if cleaned_h:
            candidates.append(cleaned_h)
    for cls in (*type_cell.classes, *row_classes):
        cleaned_c = clean_text(cls.replace("-", " ").replace("_", " "))
        if cleaned_c:
            candidates.append(cleaned_c)

    for cand in candidates:
        upper = cand.upper().strip()
        if upper in _CODE_ALIASES:
            code = _CODE_ALIASES[upper]
            return code, WOOKIEEPEDIA_TYPE_MAP.get(code, code)

    # Substring fallback on hints / classes (e.g., "Young Readers", "Junior Novel", "Short Story")
    for cand in candidates:
        low = cand.lower()
        if "adapt" in low:
            return "ADAPT", "Adaptations"
        if "young reader" in low or low == "yr":
            return "YR", "Young Readers"
        if "junior" in low or "middle grade" in low:
            return "JR", "Junior Novel"
        if "short stor" in low:
            return "SS", "Short Story"
        if "roleplaying" in low or "rpg" in low:
            return "RPG", "RPG"
        if "promo" in low:
            return "P", "Promotional"
        if "video game" in low or "videogame" in low:
            return "VG", "Videogame"
        if "audio" in low:
            return "A", "Audiobook"
        if "comic" in low or "manga" in low:
            return "C", "Comic"
        if "television" in low or "tv" == low:
            return "TV", "Television"
        if "film" in low or "movie" in low:
            return "F", "Film"
        if "novel" in low:
            return "N", "Novel"

    fallback = (raw_text or "OTHER").upper()[:12]
    return fallback, raw_text or fallback


def _extract_primary_wiki_url(title_cell: _ParsedCell, clean_title: str) -> str | None:
    """Pick the best English Wookieepedia `/wiki/...` URL from the Title cell."""
    norm_clean = normalize_title_for_match(clean_title)
    best_url: str | None = None
    best_score = -10.0

    for idx, (href, link_text) in enumerate(title_cell.links):
        if not href:
            continue
        if href.startswith("/wiki/"):
            full_url = f"{WOOKIEEPEDIA_BASE}{href}"
        elif href.startswith("https://starwars.fandom.com/wiki/"):
            full_url = href
        else:
            continue

        wiki_title = extract_english_wiki_title(full_url)
        if not wiki_title:
            continue
        low_wt = wiki_title.lower()
        if low_wt in ("star wars insider", "starwars.com") and len(title_cell.links) > 1:
            continue

        score = 0.0
        if idx == 0:
            score += 5.0
        norm_link = normalize_title_for_match(link_text or wiki_title)
        if norm_clean and norm_link == norm_clean:
            score += 20.0
        elif norm_clean and (norm_clean in norm_link or norm_link in norm_clean):
            score += 10.0

        if score > best_score:
            best_score = score
            best_url = full_url

    return best_url


def _is_timeline_table(rows: list[_ParsedRow]) -> tuple[bool, dict[str, int]]:
    """Detect whether a wikitable is a `Timeline_of_canon_media` table and map column indices."""
    for row in rows[:3]:
        if not row.cells:
            continue
        headers = [clean_text(_FOOTNOTE_RE.sub("", c.text)).lower() for c in row.cells]
        if len(headers) < 4:
            continue
        has_year = any("year" in h or "date" == h for h in headers)
        has_title = any("title" in h for h in headers)
        has_released = any("release" in h for h in headers)
        if has_year and has_title and has_released:
            year_idx = next((i for i, h in enumerate(headers) if "year" in h or h == "date"), 0)
            title_idx = next((i for i, h in enumerate(headers) if "title" in h), 2)
            rel_idx = next((i for i, h in enumerate(headers) if "release" in h), 3)
            used = {year_idx, title_idx, rel_idx}
            type_idx = next((i for i in range(len(headers)) if i not in used), 1)
            return True, {
                "year": year_idx,
                "type": type_idx,
                "title": title_idx,
                "released": rel_idx,
                "ncols": len(headers),
            }
    return False, {}


def parse_timeline_html(html_text: str) -> list[ParsedTimelineEntry]:
    """Parse all canon timeline tables from `Timeline_of_canon_media` HTML with full `rowspan` propagation."""
    extractor = _TimelineTableExtractor()
    extractor.feed(html_text)
    extractor.close()

    entries: list[ParsedTimelineEntry] = []
    timeline_index = 0

    for table_rows in extractor.tables:
        is_tl, col_map = _is_timeline_table(table_rows)
        if not is_tl:
            continue

        ncols = max(4, col_map["ncols"])
        # column_idx -> [remaining_rows, _ParsedCell]
        active_rowspans: dict[int, list[Any]] = {}

        for row in table_rows:
            # Skip full header rows or section banner rows spanning all columns
            if not row.cells:
                continue
            if all(c.is_header for c in row.cells):
                continue
            if len(row.cells) == 1 and row.cells[0].colspan >= ncols:
                continue

            grid_row: list[_ParsedCell | None] = [None] * ncols
            cell_iter = iter(row.cells)

            col = 0
            while col < ncols:
                if col in active_rowspans:
                    rem, span_cell = active_rowspans[col]
                    grid_row[col] = span_cell
                    if rem <= 1:
                        del active_rowspans[col]
                    else:
                        active_rowspans[col][0] = rem - 1
                    col += 1
                    continue

                nxt = next(cell_iter, None)
                if nxt is None:
                    break

                span_w = max(1, min(nxt.colspan, ncols - col))
                for offset in range(span_w):
                    grid_row[col + offset] = nxt
                    if nxt.rowspan > 1:
                        active_rowspans[col + offset] = [nxt.rowspan - 1, nxt]
                col += span_w

            year_cell = grid_row[col_map["year"]] if col_map["year"] < ncols else None
            type_cell = grid_row[col_map["type"]] if col_map["type"] < ncols else None
            title_cell = grid_row[col_map["title"]] if col_map["title"] < ncols else None
            rel_cell = grid_row[col_map["released"]] if col_map["released"] < ncols else None

            if title_cell is None:
                continue

            raw_title, clean_title, uncertain = clean_timeline_title(
                title_cell.text, has_dagger_hint=title_cell.has_dagger
            )
            if not clean_title:
                continue
            # Defensive skip if a repeated header text sneaks in
            if clean_title.lower() == "title" and (year_cell and year_cell.text.strip().lower() == "year"):
                continue

            w_code, mapped_type = _normalize_wookieepedia_code(
                type_cell or _ParsedCell(), row.classes
            )
            year_raw, year_num = parse_timeline_year(year_cell.text if year_cell else None)
            release_date = parse_timeline_release_date(rel_cell.text if rel_cell else None)
            wiki_url = _extract_primary_wiki_url(title_cell, clean_title)

            timeline_index += 1
            entries.append(
                ParsedTimelineEntry(
                    timeline_index=timeline_index,
                    raw_title=raw_title,
                    clean_title=clean_title,
                    wookieepedia_code=w_code,
                    mapped_type=mapped_type,
                    chronological_year_raw=year_raw,
                    chronological_year_num=year_num,
                    release_date=release_date,
                    uncertain_placement=uncertain,
                    wookieepedia_url=wiki_url,
                )
            )

    return entries


# ---------------------------------------------------------------------------
# 3. 2-Level Matching Engine against `catalog_items`
# ---------------------------------------------------------------------------


# Types that may legitimately be split into numbered parts (`01`, `02`, `03`...) in `catalog_items`
# while appearing as a single row on Wookieepedia (e.g. Star Wars Insider stories).
_MULTIPART_MAPPED_TYPES = frozenset({"Short Story", "Novel", "Junior Novel", "Audiobook"})

_MANUAL_MATCH_REASON_PREFIXES = (
    "Confirmado",
    "Vinculado manualmente",
    "Vínculo conservado",
)


def _extract_part_base_and_num(norm_title: str) -> tuple[str, int] | None:
    """If `norm_title` ends in a part number (`... 1`, `... 02`, `... part 1`), return `(base, num)`."""
    if not norm_title:
        return None
    m = _TRAILING_PART_RE.search(norm_title)
    if not m:
        return None
    num_str = m.group(1) or m.group(2)
    if not num_str:
        return None
    try:
        part_num = int(num_str)
    except ValueError:
        return None
    # Ignore 4-digit years like `2021` or huge numbers
    if part_num < 1 or part_num > 30:
        return None
    base = norm_title[: m.start()].strip()
    if not base or len(base) < 3:
        return None
    return base, part_num


def _is_valid_multipart_sequence(
    rows: list[dict[str, Any]],
    *,
    expected_release_date: str | None = None,
) -> list[dict[str, Any]]:
    """Verify `rows` form a genuine numbered multi-part sequence (`01`, `02`, `03`...).

    Returns rows sorted in part/timeline order if valid (>= 2 parts starting at 1, either
    matching `expected_release_date` on part 1/any part OR contiguous in `catalog_items`),
    otherwise returns `[]`.
    """
    if len(rows) < 2:
        return []

    by_part: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        pnum = r.get("_part_num")
        if pnum is not None:
            by_part[int(pnum)].append(r)

    if len(by_part) < 2 or 1 not in by_part:
        return []

    part_nums = sorted(by_part.keys())
    # Must be contiguous starting at 1 (e.g. [1, 2], [1, 2, 3])
    if part_nums != list(range(1, len(part_nums) + 1)):
        return []

    ordered_rows: list[dict[str, Any]] = []
    for pn in part_nums:
        ordered_rows.extend(
            sorted(by_part[pn], key=lambda x: (x.get("timeline_pos") or 0, int(x["id"])))
        )

    date_hit = bool(
        expected_release_date
        and any(r.get("publication_date") == expected_release_date for r in ordered_rows)
    )
    if date_hit:
        return ordered_rows

    # Otherwise require sequence to be contiguous (or near-contiguous) in catalog timeline_pos
    positions = sorted(
        int(r["timeline_pos"])
        for r in ordered_rows
        if r.get("timeline_pos") is not None
    )
    if len(positions) >= 2:
        max_step = max(positions[i + 1] - positions[i] for i in range(len(positions) - 1))
        if max_step <= 4:
            return ordered_rows

    return []


def _catalog_type_matches(mapped_type: str, catalog_item_type: str | None) -> bool:
    allowed = _COMPATIBLE_CATALOG_TYPES.get(mapped_type)
    if not allowed:
        return False
    return (catalog_item_type or "").strip().lower() in allowed


def _order_catalog_ids(
    ids: set[int], catalog_by_id: dict[int, dict[str, Any]]
) -> list[int]:
    """Return catalog IDs sorted consistently by local `timeline_pos` then `id`."""
    return sorted(
        ids,
        key=lambda cid: (
            catalog_by_id.get(cid, {}).get("timeline_pos") or 10**9,
            cid,
        ),
    )


def _group_catalog_work_ids(
    matched_rows: list[dict[str, Any]],
    all_by_order: dict[str, list[dict[str, Any]]],
    mapped_type: str,
    *,
    by_base_multipart: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
    catalog_by_id: dict[int, dict[str, Any]] | None = None,
    expected_release_date: str | None = None,
) -> list[int]:
    """Expand matched catalog rows to their full consolidated work block:
    - Sibling formats sharing the same `order_code` (e.g. Novel + Audiobook sharing `0015`).
    - Sibling numbered parts (`01`, `02`, `03`...) for multi-part stories (e.g. Insider tales).
    """
    ids: set[int] = set()
    for row in matched_rows:
        ids.add(int(row["id"]))
        oc = (row.get("order_code") or "").strip()
        if oc and oc != "XXXX":
            for sib in all_by_order.get(oc, []):
                if _catalog_type_matches(mapped_type, sib.get("item_type")):
                    ids.add(int(sib["id"]))

        if (
            by_base_multipart is not None
            and mapped_type in _MULTIPART_MAPPED_TYPES
            and row.get("_part_base")
        ):
            key = (row["_part_base"], (row.get("item_type") or "").strip().lower())
            seq = _is_valid_multipart_sequence(
                by_base_multipart.get(key, []),
                expected_release_date=expected_release_date or row.get("publication_date"),
            )
            for srow in seq:
                ids.add(int(srow["id"]))
                soc = (srow.get("order_code") or "").strip()
                if soc and soc != "XXXX":
                    for sib in all_by_order.get(soc, []):
                        if _catalog_type_matches(mapped_type, sib.get("item_type")):
                            ids.add(int(sib["id"]))

    if catalog_by_id is not None:
        return _order_catalog_ids(ids, catalog_by_id)
    return sorted(ids)


def _split_work_groups(
    rows: list[dict[str, Any]],
    *,
    mapped_type: str = "",
) -> list[list[dict[str, Any]]]:
    """Group catalog rows representing the same work (same `order_code`, same multi-part base, or same title+date)."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if mapped_type in _MULTIPART_MAPPED_TYPES and r.get("_part_base"):
            key = f"mp:{r['_part_base']}:{(r.get('item_type') or '').strip().lower()}"
        else:
            oc = (r.get("order_code") or "").strip()
            if oc and oc != "XXXX":
                key = f"order:{oc}"
            else:
                key = f"x:{r.get('_norm_title') or normalize_title_for_match(r.get('title'))}:{r.get('publication_date') or ''}"
        groups[key].append(r)
    return list(groups.values())


def _disambiguate_groups(
    groups: list[list[dict[str, Any]]],
    entry: ParsedTimelineEntry,
) -> tuple[list[dict[str, Any]] | None, str]:
    """Attempt to uniquely pick 1 catalog work group among multiple candidates sharing a title."""
    if len(groups) == 1:
        return groups[0], "Coincidencia exacta de título"

    # 1. Exact release date match
    if entry.release_date:
        date_hits = [
            g for g in groups if any(r.get("publication_date") == entry.release_date for r in g)
        ]
        if len(date_hits) == 1:
            return date_hits[0], f"Título exacto + fecha ({entry.release_date})"

    # 2. Exact mapped_type match (e.g. Film vs Novelization)
    exact_type_hits = [
        g
        for g in groups
        if any((r.get("item_type") or "").strip().lower() == entry.mapped_type.lower() for r in g)
    ]
    if len(exact_type_hits) == 1:
        return exact_type_hits[0], f"Título exacto + tipo ({entry.mapped_type})"

    # 3. Chronological year match
    if entry.chronological_year_num is not None:
        year_hits = [
            g
            for g in groups
            if any(
                r.get("chronological_year_num") is not None
                and abs(float(r["chronological_year_num"]) - entry.chronological_year_num) <= 1.0
                for r in g
            )
        ]
        if len(year_hits) == 1:
            return year_hits[0], "Título exacto + año cronológico"

    return None, "Múltiples coincidencias de título"


def _work_group_similarity(
    entry: ParsedTimelineEntry,
    norm_clean: str,
    group_rows: list[dict[str, Any]],
) -> float:
    """Compute title/source token similarity between a Timeline entry and a catalog work group."""
    best = 0.0
    for r in group_rows:
        norm_r = r.get("_norm_title") or ""
        sim = _token_jaccard(norm_clean, norm_r)
        if r.get("_part_base"):
            sim = max(sim, _token_jaccard(norm_clean, r["_part_base"]))
        if r.get("source"):
            norm_src = normalize_title_for_match(r["source"])
            if norm_src:
                sim = max(sim, _token_jaccard(norm_clean, f"{norm_src} {norm_r}"))
        if sim > best:
            best = sim
    return best


def _years_conflict(
    entry: ParsedTimelineEntry, group_rows: list[dict[str, Any]]
) -> bool:
    if entry.chronological_year_num is None:
        return False
    cat_years = [
        float(r["chronological_year_num"])
        for r in group_rows
        if r.get("chronological_year_num") is not None
    ]
    if not cat_years:
        return False
    return all(abs(cy - entry.chronological_year_num) > 5.0 for cy in cat_years)


def match_timeline_entries(
    entries: list[ParsedTimelineEntry],
    catalog_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Run 2-level double-verification matching against `catalog_items`.

    - Pass 1 (`matched`):
      1a/1b/1c: Normalized title (or individual English URL) match, disambiguated by date/type/year,
      linking ALL sibling formats (e.g. Novel + Audiobook).
      1d: Multi-part base title match (`<Base> 01`, `<Base> 02`...) linking ALL parts as one
      consolidated `matched` block when part 1 matches `release_date` or the sequence is contiguous.
    - Pass 2 (Exact `release_date` + `mapped_type` bucketed matcher):
      - Promotes DIRECTLY to `matched` when only 1 catalog work group matches (including
        Novel + Audiobook or multi-part `01`/`02` sequences) OR when title word similarity
        clearly disambiguates competing entries on the same release date.
      - Reserves `probable` exclusively for genuinely ambiguous same-date collisions (multiple
        distinct works on the same date & type that cannot be safely disambiguated) or cross-type hits.
    """
    catalog_by_id: dict[int, dict[str, Any]] = {int(r["id"]): r for r in catalog_rows}
    by_norm_title: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_norm_no_sw: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_pub_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_order: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_base_multipart: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    by_base_multipart_no_sw: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    url_title_sets: dict[str, set[str]] = defaultdict(set)
    for r in catalog_rows:
        norm_t = normalize_title_for_match(r.get("title"))
        norm_no_sw = _strip_star_wars_prefix(norm_t)
        r["_norm_title"] = norm_t
        r["_norm_no_sw"] = norm_no_sw
        by_norm_title[norm_t].append(r)
        if norm_no_sw != norm_t:
            by_norm_no_sw[norm_no_sw].append(r)

        oc = (r.get("order_code") or "").strip()
        if oc and oc != "XXXX":
            by_order[oc].append(r)

        pub = (r.get("publication_date") or "").strip()
        if pub and _ISO_DATE_RE.match(pub):
            by_pub_date[pub].append(r)

        part_info = _extract_part_base_and_num(norm_t)
        if part_info is not None:
            pbase, pnum = part_info
            r["_part_base"] = pbase
            r["_part_num"] = pnum
            type_low = (r.get("item_type") or "").strip().lower()
            by_base_multipart[(pbase, type_low)].append(r)
            pbase_no_sw = _strip_star_wars_prefix(pbase)
            if pbase_no_sw != pbase:
                by_base_multipart_no_sw[(pbase_no_sw, type_low)].append(r)
        else:
            r["_part_base"] = None
            r["_part_num"] = None

        url = (r.get("wookieepedia_url") or "").strip()
        if url:
            url_title_sets[url].add(norm_t)

    by_unique_url: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in catalog_rows:
        url = (r.get("wookieepedia_url") or "").strip()
        if url and len(url_title_sets.get(url, ())) == 1:
            by_unique_url[url].append(r)

    results: list[dict[str, Any]] = []
    claimed_catalog_ids: set[int] = set()

    # --- PASS 1: Exact Normalized Title, Individual URL & Multi-Part Base Sequence ---
    for entry in entries:
        norm_clean = normalize_title_for_match(entry.clean_title)
        norm_no_sw = _strip_star_wars_prefix(norm_clean)
        status = "unreviewed"
        matched_ids: list[int] = []
        candidate_ids: list[int] = []
        match_reason: str | None = None

        if entry.wookieepedia_code not in EXCLUDED_WOOKIEEPEDIA_CODES and entry.mapped_type in _COMPATIBLE_CATALOG_TYPES:
            raw_hits: list[dict[str, Any]] = []

            # 1a. Exact normalized title match
            if norm_clean and norm_clean in by_norm_title:
                raw_hits.extend(by_norm_title[norm_clean])
            # 1b. Safe "Star Wars:" prefix normalized match
            if not raw_hits and norm_no_sw:
                if norm_no_sw in by_norm_title:
                    raw_hits.extend(by_norm_title[norm_no_sw])
                if norm_no_sw in by_norm_no_sw:
                    raw_hits.extend(by_norm_no_sw[norm_no_sw])
            # 1c. Individual (non-series) Wookieepedia URL match
            if not raw_hits and entry.wookieepedia_url and entry.wookieepedia_url in by_unique_url:
                raw_hits.extend(by_unique_url[entry.wookieepedia_url])

            # Filter to compatible types & deduplicate by ID
            seen_ids: set[int] = set()
            compat_hits: list[dict[str, Any]] = []
            for h in raw_hits:
                hid = int(h["id"])
                if hid not in seen_ids and _catalog_type_matches(entry.mapped_type, h.get("item_type")):
                    seen_ids.add(hid)
                    compat_hits.append(h)

            if compat_hits:
                groups = _split_work_groups(compat_hits, mapped_type=entry.mapped_type)
                chosen_group, reason = _disambiguate_groups(groups, entry)
                if chosen_group is not None:
                    matched_ids = _group_catalog_work_ids(
                        chosen_group,
                        by_order,
                        entry.mapped_type,
                        by_base_multipart=by_base_multipart,
                        catalog_by_id=catalog_by_id,
                        expected_release_date=entry.release_date,
                    )
                    claimed_catalog_ids.update(matched_ids)
                    status = "matched"
                    match_reason = reason
                else:
                    candidate_ids = _order_catalog_ids(
                        {int(r["id"]) for g in groups for r in g}, catalog_by_id
                    )[:6]
                    status = "probable"
                    match_reason = f"Título repetido ({len(groups)} opciones en catálogo)"

            # 1d. Multi-part numbered sequence match (`<Base> 01`, `<Base> 02`...) for unnumbered Timeline entry
            if (
                status == "unreviewed"
                and entry.mapped_type in _MULTIPART_MAPPED_TYPES
                and _extract_part_base_and_num(norm_clean) is None
            ):
                allowed_types = _COMPATIBLE_CATALOG_TYPES.get(entry.mapped_type, frozenset())
                mp_candidates: list[dict[str, Any]] = []
                for t_low in allowed_types:
                    mp_candidates.extend(by_base_multipart.get((norm_clean, t_low), []))
                    if norm_no_sw != norm_clean:
                        mp_candidates.extend(by_base_multipart.get((norm_no_sw, t_low), []))
                        mp_candidates.extend(by_base_multipart_no_sw.get((norm_no_sw, t_low), []))

                # Deduplicate & verify valid contiguous/date-confirmed sequence
                mp_unique = list({int(r["id"]): r for r in mp_candidates}.values())
                valid_seq = _is_valid_multipart_sequence(
                    mp_unique, expected_release_date=entry.release_date
                )
                if valid_seq:
                    matched_ids = _group_catalog_work_ids(
                        valid_seq,
                        by_order,
                        entry.mapped_type,
                        by_base_multipart=by_base_multipart,
                        catalog_by_id=catalog_by_id,
                        expected_release_date=entry.release_date,
                    )
                    claimed_catalog_ids.update(matched_ids)
                    status = "matched"
                    match_reason = f"Secuencia multiparte vinculada ({len(matched_ids)} partes)"

        results.append(
            {
                "entry": entry,
                "norm_clean": norm_clean,
                "status": status,
                "matched_item_ids": matched_ids,
                "candidate_item_ids": candidate_ids,
                "match_reason": match_reason,
            }
        )

    # --- PASS 2: Bucketed Exact `release_date` + `mapped_type` (Direct Promotion When Unique) ---
    date_type_buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for item_res in results:
        if item_res["status"] != "unreviewed":
            continue
        entry: ParsedTimelineEntry = item_res["entry"]
        if entry.wookieepedia_code in EXCLUDED_WOOKIEEPEDIA_CODES:
            continue
        if entry.mapped_type not in _COMPATIBLE_CATALOG_TYPES:
            continue
        if not entry.release_date:
            continue
        date_type_buckets[(entry.release_date, entry.mapped_type)].append(item_res)

    for (rel_date, mapped_type), bucket_entries in date_type_buckets.items():
        same_date_rows = by_pub_date.get(rel_date) or []
        unclaimed_same_type = [
            r
            for r in same_date_rows
            if int(r["id"]) not in claimed_catalog_ids
            and _catalog_type_matches(mapped_type, r.get("item_type"))
        ]
        if not unclaimed_same_type:
            continue

        # Partition unclaimed catalog rows into consolidated work groups (Novel+Audio or Part 01+02 = 1 group)
        raw_groups = _split_work_groups(unclaimed_same_type, mapped_type=mapped_type)
        work_groups: list[dict[str, Any]] = []
        seen_group_sigs: set[tuple[int, ...]] = set()
        for grp in raw_groups:
            expanded_ids = _group_catalog_work_ids(
                grp,
                by_order,
                mapped_type,
                by_base_multipart=by_base_multipart,
                catalog_by_id=catalog_by_id,
                expected_release_date=rel_date,
            )
            # Exclude IDs already claimed in Pass 1
            expanded_ids = [cid for cid in expanded_ids if cid not in claimed_catalog_ids]
            if not expanded_ids:
                continue
            sig = tuple(expanded_ids)
            if sig in seen_group_sigs:
                continue
            seen_group_sigs.add(sig)
            work_groups.append(
                {
                    "ids": expanded_ids,
                    "rows": [catalog_by_id[cid] for cid in expanded_ids if cid in catalog_by_id],
                }
            )

        if not work_groups:
            continue

        # Case A: Strictly 1 Timeline entry and 1 consolidated work group -> DIRECT `matched`!
        if len(bucket_entries) == 1 and len(work_groups) == 1:
            target_res = bucket_entries[0]
            wg = work_groups[0]
            target_res["status"] = "matched"
            target_res["matched_item_ids"] = wg["ids"]
            extra = f" ({len(wg['ids'])} partes/formatos)" if len(wg["ids"]) > 1 else ""
            target_res["match_reason"] = f"Fecha exacta única ({rel_date}) + {mapped_type}{extra}"
            claimed_catalog_ids.update(wg["ids"])
            continue

        # Case B: Multiple entries OR multiple work groups on the same date & type.
        # First disambiguate any clear, unique title-word winners -> DIRECT `matched`.
        remaining_entries = list(bucket_entries)
        remaining_groups = list(work_groups)

        while remaining_entries and remaining_groups:
            # Build similarity matrix: entry_idx -> group_idx -> score
            scores: list[list[float]] = []
            for er in remaining_entries:
                row_scores = [
                    _work_group_similarity(er["entry"], er["norm_clean"], g["rows"])
                    for g in remaining_groups
                ]
                scores.append(row_scores)

            promoted_pair: tuple[int, int, float] | None = None
            for ei, er in enumerate(remaining_entries):
                row_scores = scores[ei]
                best_gi = max(range(len(remaining_groups)), key=lambda gi: row_scores[gi])
                best_sc = row_scores[best_gi]
                if best_sc < 0.35:
                    continue
                second_group_sc = max(
                    (row_scores[gi] for gi in range(len(remaining_groups)) if gi != best_gi),
                    default=0.0,
                )
                second_entry_sc = max(
                    (scores[oei][best_gi] for oei in range(len(remaining_entries)) if oei != ei),
                    default=0.0,
                )
                if (best_sc - second_group_sc) >= 0.15 and (best_sc - second_entry_sc) >= 0.15:
                    if promoted_pair is None or best_sc > promoted_pair[2]:
                        promoted_pair = (ei, best_gi, best_sc)

            if promoted_pair is None:
                break

            ei, gi, _ = promoted_pair
            er = remaining_entries.pop(ei)
            wg = remaining_groups.pop(gi)
            er["status"] = "matched"
            er["matched_item_ids"] = wg["ids"]
            extra = f" ({len(wg['ids'])} partes/formatos)" if len(wg["ids"]) > 1 else ""
            er["match_reason"] = f"Fecha exacta ({rel_date}) + {mapped_type} + similitud de título{extra}"
            claimed_catalog_ids.update(wg["ids"])

        # After disambiguating clear winners, if strictly 1 entry & 1 work group remain without year conflict -> `matched`!
        if len(remaining_entries) == 1 and len(remaining_groups) == 1:
            er = remaining_entries[0]
            wg = remaining_groups[0]
            if not _years_conflict(er["entry"], wg["rows"]):
                er["status"] = "matched"
                er["matched_item_ids"] = wg["ids"]
                extra = f" ({len(wg['ids'])} partes/formatos)" if len(wg["ids"]) > 1 else ""
                er["match_reason"] = f"Fecha exacta única restante ({rel_date}) + {mapped_type}{extra}"
                claimed_catalog_ids.update(wg["ids"])
                continue

        # Any truly ambiguous leftovers on the same date & type stay `probable` for 1-click user review
        if remaining_entries and remaining_groups:
            for er in remaining_entries:
                ranked_groups = sorted(
                    remaining_groups,
                    key=lambda g: _work_group_similarity(er["entry"], er["norm_clean"], g["rows"]),
                    reverse=True,
                )
                cand_ids: list[int] = []
                for g in ranked_groups[:3]:
                    for cid in g["ids"]:
                        if cid not in cand_ids:
                            cand_ids.append(cid)
                er["status"] = "probable"
                er["candidate_item_ids"] = cand_ids[:6]
                er["match_reason"] = (
                    f"{len(remaining_groups)} materiales en fecha ({rel_date}) + {mapped_type}"
                )

    # --- PASS 2B: Cross-type exact `release_date` fallback (e.g., JR <-> Novel) stays `probable` ---
    for item_res in results:
        if item_res["status"] != "unreviewed":
            continue
        entry = item_res["entry"]
        if entry.wookieepedia_code in EXCLUDED_WOOKIEEPEDIA_CODES:
            continue
        if entry.mapped_type not in _COMPATIBLE_CATALOG_TYPES or not entry.release_date:
            continue

        same_date_rows = [
            r
            for r in (by_pub_date.get(entry.release_date) or [])
            if int(r["id"]) not in claimed_catalog_ids
        ]
        if not same_date_rows:
            continue

        norm_clean = item_res["norm_clean"]
        cross_type_hits: list[tuple[float, dict[str, Any]]] = []
        for r in same_date_rows:
            sim = _token_jaccard(norm_clean, r["_norm_title"])
            year_match = (
                entry.chronological_year_num is not None
                and r.get("chronological_year_num") is not None
                and abs(float(r["chronological_year_num"]) - entry.chronological_year_num) <= 1.0
            )
            if sim >= 0.35 or year_match:
                cross_type_hits.append((sim + (0.35 if year_match else 0.0), r))

        if cross_type_hits:
            cross_type_hits.sort(key=lambda x: x[0], reverse=True)
            best_row = cross_type_hits[0][1]
            cand_ids = _order_catalog_ids(
                {int(r["id"]) for _, r in cross_type_hits[:3]}, catalog_by_id
            )
            item_res["status"] = "probable"
            item_res["candidate_item_ids"] = cand_ids
            item_res["match_reason"] = (
                f"Fecha exacta ({entry.release_date}) · {entry.mapped_type} ↔ {best_row.get('item_type') or '?'}"
            )

    return results


# ---------------------------------------------------------------------------
# 3B. Consolidated Work-Block Order Comparison (for Paso 2 / 7B Order Audits)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ConsolidatedTimelineBlock:
    """Single chronological block uniting all `catalog_items` linked to one Timeline entry
    (e.g. Novel + Audiobook pair, or multi-part `01` + `02` + `03` Insider story)."""

    entry_id: int
    timeline_index: int
    clean_title: str
    wookieepedia_code: str
    mapped_type: str
    uncertain_placement: bool
    item_ids: tuple[int, ...]
    order_codes: tuple[str, ...]
    min_timeline_pos: int
    max_timeline_pos: int
    is_contiguous: bool
    era: str = ""
    wookieepedia_url: str | None = None
    prev_timeline_index: int | None = None
    prev_uncertain_placement: bool | None = None
    has_accessible: bool = True


def build_consolidated_timeline_blocks(config: AppConfig) -> list[ConsolidatedTimelineBlock]:
    """Build ordered consolidated blocks for all `matched` Timeline entries.

    Multiple `catalog_items` bound to the same `timeline_entries` row (Novel + Audiobook,
    or Parts `01`/`02` of a split story) form ONE consolidated block so internal siblings
    never cause false chronological order conflicts.
    """
    init_db(config.db_path)
    with get_connection(config.db_path) as conn:
        tl_rows = conn.execute(
            """
            SELECT id, timeline_index, clean_title, wookieepedia_code, mapped_type,
                   uncertain_placement, matched_item_ids, wookieepedia_url,
                   prev_timeline_index, prev_uncertain_placement
            FROM timeline_entries
            WHERE status = 'matched'
            ORDER BY timeline_index ASC, id ASC
            """
        ).fetchall()
        cat_rows = conn.execute(
            "SELECT id, order_code, timeline_pos, era, is_accessible FROM catalog_items"
        ).fetchall()

    cat_by_id = {int(r["id"]): dict(r) for r in cat_rows}
    blocks: list[ConsolidatedTimelineBlock] = []

    for tr in tl_rows:
        try:
            raw_ids = [int(x) for x in json.loads(tr["matched_item_ids"] or "[]")]
        except (ValueError, TypeError):
            raw_ids = []
        valid_items = [
            cat_by_id[cid]
            for cid in raw_ids
            if cid in cat_by_id and cat_by_id[cid].get("timeline_pos") is not None
        ]
        if not valid_items:
            continue

        valid_items.sort(key=lambda x: (int(x["timeline_pos"]), int(x["id"])))
        positions = [int(x["timeline_pos"]) for x in valid_items]
        min_pos = positions[0]
        max_pos = positions[-1]
        is_contiguous = (max_pos - min_pos + 1) == len(valid_items)

        order_codes: list[str] = []
        for x in valid_items:
            oc = str(x["order_code"])
            if oc not in order_codes:
                order_codes.append(oc)

        prev_unc_raw = tr["prev_uncertain_placement"]
        blocks.append(
            ConsolidatedTimelineBlock(
                entry_id=int(tr["id"]),
                timeline_index=int(tr["timeline_index"]),
                clean_title=str(tr["clean_title"]),
                wookieepedia_code=str(tr["wookieepedia_code"]),
                mapped_type=str(tr["mapped_type"]),
                uncertain_placement=bool(tr["uncertain_placement"]),
                item_ids=tuple(int(x["id"]) for x in valid_items),
                order_codes=tuple(order_codes),
                min_timeline_pos=min_pos,
                max_timeline_pos=max_pos,
                is_contiguous=is_contiguous,
                era=str(valid_items[0].get("era") or ""),
                wookieepedia_url=tr["wookieepedia_url"],
                prev_timeline_index=tr["prev_timeline_index"],
                prev_uncertain_placement=(
                    None if prev_unc_raw is None else bool(prev_unc_raw)
                ),
                has_accessible=any(bool(x.get("is_accessible")) for x in valid_items),
            )
        )
    return blocks


def _longest_increasing_indices(values: list[int]) -> set[int]:
    """Return the index set of a Longest Non-Decreasing Subsequence in O(N log N).

    Identifies the minimal set of consolidated blocks that must move to align the local
    catalog order with Wookieepedia's `timeline_index` order without cascading false alarms.
    """
    if not values:
        return set()
    tails_val: list[int] = []
    tails_idx: list[int] = []
    prev_idx = [-1] * len(values)

    for i, val in enumerate(values):
        # bisect_right allows equal min_timeline_pos (e.g. shared compilation) to stay in LIS
        pos = bisect.bisect_right(tails_val, val)
        if pos == len(tails_val):
            tails_val.append(val)
            tails_idx.append(i)
        else:
            tails_val[pos] = val
            tails_idx[pos] = i
        if pos > 0:
            prev_idx[i] = tails_idx[pos - 1]

    lis_indices: set[int] = set()
    curr = tails_idx[-1]
    while curr != -1:
        lis_indices.add(curr)
        curr = prev_idx[curr]
    return lis_indices


def compare_timeline_order_blocks(config: AppConfig) -> dict[str, Any]:
    """Compare consolidated `matched` blocks against Wookieepedia's `timeline_index` order via LIS.

    Returns the minimal actionable list of out-of-order consolidated blocks, each with its exact
    suggested destination (`suggested_after_item_id`, `target_before`, `target_after`) and
    provisional `†` relocation flags.
    """
    blocks = build_consolidated_timeline_blocks(config)
    split_blocks: list[dict[str, Any]] = []
    for blk in blocks:
        if len(blk.item_ids) > 1 and not blk.is_contiguous:
            split_blocks.append(
                {
                    "entry_id": blk.entry_id,
                    "timeline_index": blk.timeline_index,
                    "clean_title": blk.clean_title,
                    "item_ids": list(blk.item_ids),
                    "order_codes": list(blk.order_codes),
                    "min_timeline_pos": blk.min_timeline_pos,
                    "max_timeline_pos": blk.max_timeline_pos,
                }
            )

    if len(blocks) <= 1:
        return {
            "total_blocks": len(blocks),
            "out_of_order_count": 0,
            "non_contiguous_blocks_count": len(split_blocks),
            "discrepancies": [],
            "non_contiguous_blocks": split_blocks,
        }

    lis_set = _longest_increasing_indices([b.min_timeline_pos for b in blocks])
    lis_ordered = sorted(lis_set)

    discrepancies: list[dict[str, Any]] = []
    for idx, blk in enumerate(blocks):
        if idx in lis_set:
            continue

        # Find nearest preceding & following anchor blocks in LIS
        anchor_pos = bisect.bisect_left(lis_ordered, idx)
        prev_anchor = blocks[lis_ordered[anchor_pos - 1]] if anchor_pos > 0 else None
        next_anchor = blocks[lis_ordered[anchor_pos]] if anchor_pos < len(lis_ordered) else None

        # Skip if target item is somehow inside the same block
        suggested_after_id = (
            prev_anchor.item_ids[-1]
            if (prev_anchor is not None and prev_anchor.item_ids[-1] not in blk.item_ids)
            else None
        )

        moved_since_last_check = (
            blk.prev_timeline_index is not None
            and blk.prev_timeline_index != blk.timeline_index
        )
        was_dagger_removed = bool(
            blk.prev_uncertain_placement is True and not blk.uncertain_placement
        )
        provisional_relocated = bool(
            was_dagger_removed
            or (blk.prev_uncertain_placement is True and moved_since_last_check)
            or (blk.uncertain_placement and moved_since_last_check)
        )

        discrepancies.append(
            {
                "entry_id": blk.entry_id,
                "timeline_index": blk.timeline_index,
                "prev_timeline_index": blk.prev_timeline_index,
                "clean_title": blk.clean_title,
                "wookieepedia_code": blk.wookieepedia_code,
                "mapped_type": blk.mapped_type,
                "wookieepedia_url": blk.wookieepedia_url,
                "item_ids": list(blk.item_ids),
                "order_codes": list(blk.order_codes),
                "era": blk.era,
                "has_accessible": blk.has_accessible,
                "min_timeline_pos": blk.min_timeline_pos,
                "max_timeline_pos": blk.max_timeline_pos,
                "uncertain_placement": blk.uncertain_placement,
                "prev_uncertain_placement": blk.prev_uncertain_placement,
                "was_dagger_removed": was_dagger_removed,
                "provisional_relocated": provisional_relocated,
                "moved_since_last_check": moved_since_last_check,
                "suggested_after_item_id": suggested_after_id,
                "target_before": (
                    {
                        "id": prev_anchor.item_ids[-1],
                        "order_code": prev_anchor.order_codes[-1],
                        "title": prev_anchor.clean_title,
                        "era": prev_anchor.era,
                    }
                    if prev_anchor
                    else None
                ),
                "target_after": (
                    {
                        "id": next_anchor.item_ids[0],
                        "order_code": next_anchor.order_codes[0],
                        "title": next_anchor.clean_title,
                        "era": next_anchor.era,
                    }
                    if next_anchor
                    else None
                ),
            }
        )

    # Highlight provisional (†) relocations & recently moved entries first
    discrepancies.sort(
        key=lambda d: (
            0 if d["provisional_relocated"] else (1 if d["moved_since_last_check"] else 2),
            d["timeline_index"],
        )
    )

    return {
        "total_blocks": len(blocks),
        "out_of_order_count": len(discrepancies),
        "non_contiguous_blocks_count": len(split_blocks),
        "discrepancies": discrepancies,
        "non_contiguous_blocks": split_blocks,
    }


# ---------------------------------------------------------------------------
# 4. Full Sync Job, Queries & Calibration Actions
# ---------------------------------------------------------------------------


def _entry_identity_key(
    wookieepedia_url: str | None,
    clean_title: str,
    wookieepedia_code: str,
    release_date: str | None,
) -> tuple[str, str, str]:
    primary = (wookieepedia_url or "").strip().lower() or normalize_title_for_match(clean_title)
    return (primary, (wookieepedia_code or "").upper(), (release_date or "").strip())


def sync_timeline_from_wookieepedia(
    config: AppConfig,
    *,
    preserve_reviewed: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Download `Timeline_of_canon_media` (EN), parse all rows, run 2-level matching and save to SQLite."""
    init_db(config.db_path)

    if progress_cb:
        progress_cb(10, 100, "Descargando Timeline_of_canon_media desde starwars.fandom.com (EN)…")

    data = _api_request(
        {
            "action": "parse",
            "page": TIMELINE_PAGE_TITLE,
            "prop": "text",
            "redirects": "1",
        },
        timeout=45.0,
        max_bytes=TIMELINE_MAX_BYTES,
    )
    parsed = data.get("parse")
    if not parsed or not parsed.get("text"):
        raise TimelineSyncError(
            "Wookieepedia (EN) no devolvió el contenido HTML de Timeline_of_canon_media.", 502
        )

    html_text = str(parsed["text"])

    if progress_cb:
        progress_cb(40, 100, "Parseando tabla cronológica (propagando rowspan y limpiando títulos)…")

    entries = parse_timeline_html(html_text)
    if not entries:
        raise TimelineSyncError(
            "No se pudo extraer ninguna fila válida de Timeline_of_canon_media.", 502
        )

    if progress_cb:
        progress_cb(65, 100, f"Cruzando {len(entries)} entradas del Timeline contra catalog.db (doble verificación)…")

    with get_connection(config.db_path) as conn:
        catalog_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM catalog_items ORDER BY timeline_pos ASC, id ASC"
            ).fetchall()
        ]
        existing_catalog_ids = {int(r["id"]) for r in catalog_rows}

        preserved_map: dict[tuple[str, str, str], dict[str, Any]] = {}
        if preserve_reviewed:
            for prev in conn.execute("SELECT * FROM timeline_entries").fetchall():
                prev_d = dict(prev)
                prev_reason = str(prev_d.get("match_reason") or "")
                is_manual_match = prev_d["status"] == "matched" and prev_reason.startswith(
                    _MANUAL_MATCH_REASON_PREFIXES
                )
                if prev_d["status"] in ("ignored", "missing") or is_manual_match:
                    key = _entry_identity_key(
                        prev_d.get("wookieepedia_url"),
                        prev_d.get("clean_title") or "",
                        prev_d.get("wookieepedia_code") or "",
                        prev_d.get("release_date"),
                    )
                    preserved_map[key] = prev_d

    matched_results = match_timeline_entries(entries, catalog_rows)

    if progress_cb:
        progress_cb(85, 100, f"Guardando {len(matched_results)} entradas en catalog.db…")

    now = _now_utc_iso()
    counts: dict[str, int] = defaultdict(int)
    preserved_count = 0

    with get_connection(config.db_path) as conn:
        conn.execute("DELETE FROM timeline_entries")
        for res in matched_results:
            e: ParsedTimelineEntry = res["entry"]
            status = res["status"]
            matched_ids: list[int] = res["matched_item_ids"]
            candidate_ids: list[int] = res["candidate_item_ids"]
            reason = res["match_reason"]

            if preserve_reviewed and preserved_map:
                key = _entry_identity_key(
                    e.wookieepedia_url, e.clean_title, e.wookieepedia_code, e.release_date
                )
                prev = preserved_map.get(key)
                if prev is not None:
                    prev_status = prev["status"]
                    if prev_status in ("ignored", "missing"):
                        status = prev_status
                        matched_ids = []
                        reason = "Conservado de calibración previa"
                        preserved_count += 1
                    elif prev_status == "matched":
                        try:
                            prev_ids = [
                                int(x)
                                for x in json.loads(prev.get("matched_item_ids") or "[]")
                                if int(x) in existing_catalog_ids
                            ]
                        except (ValueError, TypeError):
                            prev_ids = []
                        if prev_ids:
                            status = "matched"
                            matched_ids = sorted(set(prev_ids))
                            reason = prev.get("match_reason") or "Vínculo conservado"
                            preserved_count += 1

            counts[status] += 1
            conn.execute(
                """
                INSERT INTO timeline_entries (
                    timeline_index, raw_title, clean_title, wookieepedia_code,
                    mapped_type, chronological_year_raw, chronological_year_num,
                    release_date, uncertain_placement, wookieepedia_url,
                    status, matched_item_ids, candidate_item_ids, match_reason,
                    first_seen_at, is_new_update, prev_timeline_index,
                    prev_uncertain_placement, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, NULL, ?)
                """,
                (
                    e.timeline_index,
                    e.raw_title,
                    e.clean_title,
                    e.wookieepedia_code,
                    e.mapped_type,
                    e.chronological_year_raw,
                    e.chronological_year_num,
                    e.release_date,
                    int(e.uncertain_placement),
                    e.wookieepedia_url,
                    status,
                    json.dumps(matched_ids),
                    json.dumps(candidate_ids),
                    reason,
                    now,
                    now,
                ),
            )
        conn.execute(
            """
            INSERT INTO timeline_sync_runs (
                run_at, kind, total_entries, new_entries_count,
                order_changes_count, date_confirmations_count, report_json
            ) VALUES (?, 'initial_sync', ?, 0, 0, 0, NULL)
            """,
            (now, len(matched_results)),
        )
        conn.commit()

    backup_path = _safe_backup(config, reason=f"timeline_sync:{len(matched_results)}")

    if progress_cb:
        progress_cb(
            100,
            100,
            f"Calibración descargada: {len(matched_results)} entradas ({counts['matched']} emparejadas, {counts['probable']} probables).",
        )

    return {
        "ok": True,
        "message": (
            f"Timeline descargado ({len(matched_results)} entradas): "
            f"{counts['matched']} emparejadas, {counts['probable']} probables por fecha, "
            f"{counts['unreviewed']} pendientes."
        ),
        "total": len(matched_results),
        "matched": counts["matched"],
        "probable": counts["probable"],
        "unreviewed": counts["unreviewed"],
        "ignored": counts["ignored"],
        "missing": counts["missing"],
        "preserved_reviewed": preserved_count,
        "synced_at": now,
        "backup_path": backup_path,
    }


def _build_timeline_where(
    *,
    q: str | None = None,
    status: str | None = None,
    code: str | None = None,
    has_date: str | None = None,
    uncertain_only: bool = False,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(clean_title LIKE ? OR raw_title LIKE ? OR chronological_year_raw LIKE ? OR release_date LIKE ? OR mapped_type LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    if status and status != "all":
        if status in VALID_TIMELINE_STATUSES:
            clauses.append("status = ?")
            params.append(status)

    if code and code.strip() and code != "all":
        clauses.append("wookieepedia_code = ?")
        params.append(code.strip().upper())

    if has_date == "yes":
        clauses.append("release_date IS NOT NULL AND TRIM(release_date) != ''")
    elif has_date == "no":
        clauses.append("(release_date IS NULL OR TRIM(release_date) = '')")

    if uncertain_only:
        clauses.append("uncertain_placement = 1")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def _compute_days_since(iso_ts: str | None) -> int | None:
    if not iso_ts:
        return None
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt
        return max(0, int(delta.total_seconds() // 86400))
    except ValueError:
        return None


def _get_sync_run_metadata(conn: Any) -> dict[str, Any]:
    last_any = conn.execute(
        "SELECT run_at, kind FROM timeline_sync_runs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    last_check = conn.execute(
        "SELECT run_at, new_entries_count, order_changes_count, date_confirmations_count "
        "FROM timeline_sync_runs WHERE kind = 'check_updates' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    fallback_ts = conn.execute("SELECT MAX(updated_at) FROM timeline_entries").fetchone()[0]

    last_sync_at = last_any["run_at"] if last_any else fallback_ts
    last_check_at = last_check["run_at"] if last_check else None
    return {
        "last_sync_at": last_sync_at,
        "last_sync_kind": last_any["kind"] if last_any else ("initial_sync" if fallback_ts else None),
        "last_check_at": last_check_at,
        "has_checked_updates": last_check is not None,
        "days_since_last_sync": _compute_days_since(last_sync_at),
    }


def _match_existing_timeline_snapshot(
    old_rows: list[dict[str, Any]],
    new_entries: list[ParsedTimelineEntry],
) -> tuple[dict[int, dict[str, Any]], list[int]]:
    """Map incoming `ParsedTimelineEntry` indices -> existing `timeline_entries` rows (1-to-1 greedy).

    Preserves existing entries even if `timeline_index`, `chronological_year`, or `release_date`
    changed on Wookieepedia. Returns `(matched_by_new_idx, genuinely_new_indices)`.
    """
    by_url_code: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    by_title_code_date: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    by_title_code: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    by_url_only: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for row in old_rows:
        code = (row.get("wookieepedia_code") or "").upper()
        url = (row.get("wookieepedia_url") or "").strip().lower()
        norm_t = normalize_title_for_match(row.get("clean_title"))
        rel = (row.get("release_date") or "").strip()
        if url:
            by_url_code[(url, code)].append(row)
            by_url_only[url].append(row)
        if norm_t:
            if rel:
                by_title_code_date[(norm_t, code, rel)].append(row)
            by_title_code[(norm_t, code)].append(row)

    used_old_ids: set[int] = set()
    matched_by_new_idx: dict[int, dict[str, Any]] = {}

    def _claim_first(cands: list[dict[str, Any]], new_idx: int) -> bool:
        for c in cands:
            oid = int(c["id"])
            if oid not in used_old_ids:
                used_old_ids.add(oid)
                matched_by_new_idx[new_idx] = c
                return True
        return False

    # Pass 1: exact (url, code) or (title, code, release_date)
    for i, e in enumerate(new_entries):
        code = e.wookieepedia_code.upper()
        url = (e.wookieepedia_url or "").strip().lower()
        norm_t = normalize_title_for_match(e.clean_title)
        rel = (e.release_date or "").strip()

        if url and _claim_first(by_url_code.get((url, code), []), i):
            continue
        if norm_t and rel and _claim_first(by_title_code_date.get((norm_t, code, rel), []), i):
            continue

    # Pass 2: (title, code) ignoring release_date (catches TBA -> confirmed YYYY-MM-DD!) or url only
    for i, e in enumerate(new_entries):
        if i in matched_by_new_idx:
            continue
        code = e.wookieepedia_code.upper()
        url = (e.wookieepedia_url or "").strip().lower()
        norm_t = normalize_title_for_match(e.clean_title)

        if norm_t and _claim_first(by_title_code.get((norm_t, code), []), i):
            continue
        if url and _claim_first(by_url_only.get(url, []), i):
            continue

    genuinely_new = [i for i in range(len(new_entries)) if i not in matched_by_new_idx]
    return matched_by_new_idx, genuinely_new


def check_wookieepedia_updates(
    config: AppConfig,
    *,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """On-demand incremental check against English `Timeline_of_canon_media` (Fase 6 / Paso 2).

    STRICT GUARANTEES:
    - Preserves ALL existing statuses & links in `timeline_entries` (`ignored`, `missing`,
      `matched`, `unreviewed`, `probable`), updating ONLY `timeline_index`, `chronological_year`,
      `release_date`, `uncertain_placement`, and URL/title text.
    - NEVER modifies any file in `<data_root>\\Canon\\` or any row in `catalog_items`.
    - Separates genuinely NEW Wookieepedia entries (`is_new_update = 1`) from the initial
      calibration queue (`is_new_update = 0`).
    """
    init_db(config.db_path)

    with get_connection(config.db_path) as conn:
        old_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM timeline_entries ORDER BY timeline_index ASC, id ASC"
            ).fetchall()
        ]
        catalog_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM catalog_items ORDER BY timeline_pos ASC, id ASC"
            ).fetchall()
        ]

    if not old_rows:
        raise TimelineSyncError(
            "Aún no existe una calibración inicial en timeline_entries. Pulsa primero «Descargar y calibrar Timeline (EN)».",
            400,
        )

    if progress_cb:
        progress_cb(15, 100, "Descargando Timeline_of_canon_media (EN) para comparar novedades…")

    data = _api_request(
        {
            "action": "parse",
            "page": TIMELINE_PAGE_TITLE,
            "prop": "text",
            "redirects": "1",
        },
        timeout=45.0,
        max_bytes=TIMELINE_MAX_BYTES,
    )
    parsed = data.get("parse")
    if not parsed or not parsed.get("text"):
        raise TimelineSyncError(
            "Wookieepedia (EN) no devolvió el contenido HTML de Timeline_of_canon_media.", 502
        )

    if progress_cb:
        progress_cb(45, 100, "Parseando tabla y comparando contra tu calibración guardada…")

    new_entries = parse_timeline_html(str(parsed["text"]))
    if not new_entries:
        raise TimelineSyncError(
            "No se pudo extraer ninguna fila válida de Timeline_of_canon_media.", 502
        )

    existing_catalog_ids = {int(r["id"]) for r in catalog_rows}
    matched_old_map, genuinely_new_indices = _match_existing_timeline_snapshot(old_rows, new_entries)

    # Track catalog IDs already claimed by preserved `matched` entries
    already_claimed_cat_ids: set[int] = set()
    for old_row in matched_old_map.values():
        if old_row["status"] == "matched":
            try:
                for cid in json.loads(old_row.get("matched_item_ids") or "[]"):
                    if int(cid) in existing_catalog_ids:
                        already_claimed_cat_ids.add(int(cid))
            except (ValueError, TypeError):
                pass

    # Check if any genuinely new Wookieepedia entries ALREADY exist in `catalog_items` (e.g. added via Inbox)
    new_match_by_idx: dict[int, dict[str, Any]] = {}
    if genuinely_new_indices:
        unclaimed_catalog = [
            r for r in catalog_rows if int(r["id"]) not in already_claimed_cat_ids
        ]
        new_entry_objs = [new_entries[i] for i in genuinely_new_indices]
        new_match_results = match_timeline_entries(new_entry_objs, unclaimed_catalog)
        for i, res in zip(genuinely_new_indices, new_match_results):
            new_match_by_idx[i] = res

    if progress_cb:
        progress_cb(75, 100, "Actualizando instantánea del Timeline preservando todos tus estados…")

    now = _now_utc_iso()
    truly_new_count = 0

    with get_connection(config.db_path) as conn:
        conn.execute("DELETE FROM timeline_entries")
        for i, e in enumerate(new_entries):
            old = matched_old_map.get(i)
            if old is not None:
                # Strictly preserve status, matched_item_ids, candidate_item_ids, match_reason
                status = old["status"]
                try:
                    m_ids = [
                        int(x)
                        for x in json.loads(old.get("matched_item_ids") or "[]")
                        if int(x) in existing_catalog_ids
                    ]
                except (ValueError, TypeError):
                    m_ids = []
                try:
                    c_ids = [
                        int(x)
                        for x in json.loads(old.get("candidate_item_ids") or "[]")
                        if int(x) in existing_catalog_ids
                    ]
                except (ValueError, TypeError):
                    c_ids = []
                reason = old.get("match_reason")
                first_seen = old.get("first_seen_at") or old.get("updated_at") or now
                # Keep is_new_update=1 only if it was already marked new and still pending review
                is_new = 1 if (old.get("is_new_update") and status in ("unreviewed", "probable")) else 0
                prev_idx = old.get("timeline_index")
                prev_unc = old.get("uncertain_placement")
            else:
                # Genuinely new entry discovered on Wookieepedia since last snapshot!
                res = new_match_by_idx.get(i)
                if res and res["status"] == "matched":
                    status = "matched"
                    m_ids = res["matched_item_ids"]
                    c_ids = []
                    reason = res["match_reason"]
                    is_new = 0  # Already in user's catalog!
                else:
                    status = res["status"] if res else "unreviewed"
                    m_ids = []
                    c_ids = res["candidate_item_ids"] if res else []
                    reason = res["match_reason"] if res else "Nuevo en Wookieepedia"
                    is_new = 1
                    truly_new_count += 1
                first_seen = now
                prev_idx = None
                prev_unc = None

            conn.execute(
                """
                INSERT INTO timeline_entries (
                    timeline_index, raw_title, clean_title, wookieepedia_code,
                    mapped_type, chronological_year_raw, chronological_year_num,
                    release_date, uncertain_placement, wookieepedia_url,
                    status, matched_item_ids, candidate_item_ids, match_reason,
                    first_seen_at, is_new_update, prev_timeline_index,
                    prev_uncertain_placement, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    e.timeline_index,
                    e.raw_title,
                    e.clean_title,
                    e.wookieepedia_code,
                    e.mapped_type,
                    e.chronological_year_raw,
                    e.chronological_year_num,
                    e.release_date,
                    int(e.uncertain_placement),
                    e.wookieepedia_url,
                    status,
                    json.dumps(m_ids),
                    json.dumps(c_ids),
                    reason,
                    first_seen,
                    is_new,
                    prev_idx,
                    prev_unc,
                    now,
                ),
            )
        conn.commit()

    if progress_cb:
        progress_cb(90, 100, "Analizando novedades, cambios de orden y fechas confirmadas…")

    report = get_timeline_updates_report(config)

    with get_connection(config.db_path) as conn:
        conn.execute(
            """
            INSERT INTO timeline_sync_runs (
                run_at, kind, total_entries, new_entries_count,
                order_changes_count, date_confirmations_count, report_json
            ) VALUES (?, 'check_updates', ?, ?, ?, ?, ?)
            """,
            (
                now,
                len(new_entries),
                len(report["block_a_new_materials"]),
                len(report["block_b_order_changes"]),
                len(report["block_c_confirmed_dates"]),
                json.dumps(
                    {
                        "truly_new_this_run": truly_new_count,
                        "new_materials_count": len(report["block_a_new_materials"]),
                        "order_changes_count": len(report["block_b_order_changes"]),
                        "confirmed_dates_count": len(report["block_c_confirmed_dates"]),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()

    backup_path = _safe_backup(config, reason=f"timeline_check:{truly_new_count}")

    if progress_cb:
        progress_cb(
            100,
            100,
            (
                f"Comprobación completada: {len(report['block_a_new_materials'])} novedades, "
                f"{len(report['block_b_order_changes'])} cambios de orden, "
                f"{len(report['block_c_confirmed_dates'])} fechas confirmadas."
            ),
        )

    return {
        "ok": True,
        "message": (
            f"Comprobación completada: {len(report['block_a_new_materials'])} nuevos materiales, "
            f"{len(report['block_b_order_changes'])} cambios de orden y "
            f"{len(report['block_c_confirmed_dates'])} fechas oficiales confirmadas."
        ),
        "total_entries": len(new_entries),
        "truly_new_this_run": truly_new_count,
        "new_materials_count": len(report["block_a_new_materials"]),
        "order_changes_count": len(report["block_b_order_changes"]),
        "confirmed_dates_count": len(report["block_c_confirmed_dates"]),
        "checked_at": now,
        "backup_path": backup_path,
    }


def get_timeline_updates_report(config: AppConfig) -> dict[str, Any]:
    """Compute live Bloque A (New), Bloque B (Order changes via LIS), and Bloque C (Confirmed dates)."""
    init_db(config.db_path)

    with get_connection(config.db_path) as conn:
        total_entries = conn.execute("SELECT COUNT(*) FROM timeline_entries").fetchone()[0]
        ignored_count = conn.execute(
            "SELECT COUNT(*) FROM timeline_entries WHERE status = 'ignored'"
        ).fetchone()[0]
        meta = _get_sync_run_metadata(conn)

        new_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM timeline_entries
                WHERE is_new_update = 1
                  AND status NOT IN ('ignored', 'matched')
                ORDER BY timeline_index ASC, id ASC
                """
            ).fetchall()
        ]

        matched_with_date_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, timeline_index, clean_title, wookieepedia_code, mapped_type,
                       release_date, wookieepedia_url, matched_item_ids
                FROM timeline_entries
                WHERE status = 'matched'
                  AND release_date IS NOT NULL AND TRIM(release_date) != ''
                ORDER BY timeline_index ASC, id ASC
                """
            ).fetchall()
        ]

        cat_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, order_code, title, item_type, era, publication_date,
                       is_accessible, timeline_pos
                FROM catalog_items
                """
            ).fetchall()
        ]

    cat_by_id = {int(r["id"]): r for r in cat_rows}

    # --- Consolidated blocks for neighbor lookup (Bloque A) & order comparison (Bloque B) ---
    blocks = build_consolidated_timeline_blocks(config)
    block_tl_indices = [b.timeline_index for b in blocks]

    # --- Bloque A: Nuevos materiales detectados ---
    block_a: list[dict[str, Any]] = []
    for nr in new_rows:
        tl_idx = int(nr["timeline_index"])
        pos = bisect.bisect_left(block_tl_indices, tl_idx)
        before_blk = blocks[pos - 1] if pos > 0 else None
        after_blk = blocks[pos] if pos < len(blocks) else None
        block_a.append(
            {
                "id": int(nr["id"]),
                "timeline_index": tl_idx,
                "clean_title": nr["clean_title"],
                "raw_title": nr["raw_title"],
                "wookieepedia_code": nr["wookieepedia_code"],
                "mapped_type": nr["mapped_type"],
                "uncertain_placement": bool(nr["uncertain_placement"]),
                "year_display": _format_year_display(
                    nr.get("chronological_year_raw"), nr.get("chronological_year_num")
                ),
                "release_date": nr.get("release_date"),
                "wookieepedia_url": nr.get("wookieepedia_url"),
                "status": nr["status"],
                "before_catalog": (
                    {
                        "order_code": before_blk.order_codes[-1],
                        "title": before_blk.clean_title,
                        "era": before_blk.era,
                    }
                    if before_blk
                    else None
                ),
                "after_catalog": (
                    {
                        "order_code": after_blk.order_codes[0],
                        "title": after_blk.clean_title,
                        "era": after_blk.era,
                    }
                    if after_blk
                    else None
                ),
            }
        )

    # --- Bloque B: Cambios de orden cronológico (LIS sobre bloques consolidados) ---
    order_cmp = compare_timeline_order_blocks(config)
    block_b = order_cmp["discrepancies"]

    # --- Bloque C: Fechas oficiales recién confirmadas ---
    block_c: list[dict[str, Any]] = []
    seen_cat_date_ids: set[int] = set()
    for mr in matched_with_date_rows:
        wiki_date = (mr.get("release_date") or "").strip()
        if not _ISO_DATE_RE.fullmatch(wiki_date):
            continue
        try:
            m_ids = [int(x) for x in json.loads(mr.get("matched_item_ids") or "[]")]
        except (ValueError, TypeError):
            m_ids = []
        for cid in m_ids:
            if cid in seen_cat_date_ids or cid not in cat_by_id:
                continue
            ci = cat_by_id[cid]
            cur_pub = (ci.get("publication_date") or "").strip()
            if cur_pub and _ISO_DATE_RE.fullmatch(cur_pub):
                continue  # Already has an exact YYYY-MM-DD date in catalog_items
            seen_cat_date_ids.add(cid)
            block_c.append(
                {
                    "entry_id": int(mr["id"]),
                    "catalog_item_id": cid,
                    "order_code": ci["order_code"],
                    "title": ci["title"],
                    "item_type": ci.get("item_type") or "",
                    "era": ci.get("era") or "",
                    "is_accessible": bool(ci.get("is_accessible")),
                    "current_publication_date": cur_pub or None,
                    "wookieepedia_release_date": wiki_date,
                    "wookieepedia_url": mr.get("wookieepedia_url"),
                }
            )

    block_c.sort(key=lambda x: (x["wookieepedia_release_date"], x["order_code"]))

    return {
        "has_baseline": total_entries > 0,
        "total_entries": total_entries,
        "ignored_count": ignored_count,
        **meta,
        "block_a_new_materials": block_a,
        "block_b_order_changes": block_b,
        "block_c_confirmed_dates": block_c,
        "counts": {
            "new_materials": len(block_a),
            "order_changes": len(block_b),
            "confirmed_dates": len(block_c),
        },
    }


def get_timeline_summary(config: AppConfig) -> dict[str, Any]:
    """Return live status counters, code breakdown and last sync timestamp."""
    init_db(config.db_path)
    with get_connection(config.db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM timeline_entries").fetchone()[0]
        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM timeline_entries GROUP BY status"
        ).fetchall()
        by_status = {s: 0 for s in VALID_TIMELINE_STATUSES}
        for r in status_rows:
            by_status[str(r["status"])] = int(r["cnt"])

        code_rows = conn.execute(
            """
            SELECT wookieepedia_code, mapped_type, COUNT(*) AS cnt
            FROM timeline_entries
            GROUP BY wookieepedia_code, mapped_type
            ORDER BY cnt DESC, wookieepedia_code ASC
            """
        ).fetchall()
        codes = [
            {
                "code": r["wookieepedia_code"],
                "mapped_type": r["mapped_type"],
                "count": int(r["cnt"]),
                "excluded_default": r["wookieepedia_code"] in EXCLUDED_WOOKIEEPEDIA_CODES,
            }
            for r in code_rows
        ]

        with_date = conn.execute(
            "SELECT COUNT(*) FROM timeline_entries WHERE release_date IS NOT NULL AND TRIM(release_date) != ''"
        ).fetchone()[0]
        uncertain = conn.execute(
            "SELECT COUNT(*) FROM timeline_entries WHERE uncertain_placement = 1"
        ).fetchone()[0]
        new_pending = conn.execute(
            "SELECT COUNT(*) FROM timeline_entries WHERE is_new_update = 1 AND status NOT IN ('ignored', 'matched')"
        ).fetchone()[0]
        sync_meta = _get_sync_run_metadata(conn)

    return {
        "total": total,
        "counts": by_status,
        "codes": codes,
        "with_date": with_date,
        "without_date": total - with_date,
        "uncertain_count": uncertain,
        "new_updates_pending": new_pending,
        "last_updated": sync_meta["last_sync_at"],
        **sync_meta,
        "source_url": f"{WOOKIEEPEDIA_BASE}/wiki/{TIMELINE_PAGE_TITLE}",
    }


def _hydrate_catalog_items(
    conn: Any, all_item_ids: set[int]
) -> dict[int, dict[str, Any]]:
    if not all_item_ids:
        return {}
    ids_list = sorted(all_item_ids)
    placeholders = ",".join("?" for _ in ids_list)
    rows = conn.execute(
        f"""
        SELECT id, order_code, title, item_type, era, source, publication_date,
               chronological_year, chronological_year_num, is_accessible, read_status
        FROM catalog_items
        WHERE id IN ({placeholders})
        ORDER BY timeline_pos ASC, id ASC
        """,
        ids_list,
    ).fetchall()
    hydrated: dict[int, dict[str, Any]] = {}
    for r in rows:
        hydrated[int(r["id"])] = {
            "id": int(r["id"]),
            "order_code": r["order_code"],
            "title": r["title"],
            "item_type": r["item_type"] or "",
            "era": r["era"] or "",
            "source": None if (not r["source"] or r["source"].strip() == ".") else r["source"].strip(),
            "publication_date": r["publication_date"],
            "year_display": _format_year_display(r["chronological_year"], r["chronological_year_num"]),
            "is_accessible": bool(r["is_accessible"]),
            "read_status": r["read_status"],
        }
    return hydrated


def list_timeline_entries(
    config: AppConfig,
    *,
    q: str | None = None,
    status: str | None = None,
    code: str | None = None,
    has_date: str | None = None,
    uncertain_only: bool = False,
    page: int = 1,
    page_size: int = 100,
) -> dict[str, Any]:
    """Return paginated filtered `timeline_entries` hydrated with linked/proposed `catalog_items`."""
    init_db(config.db_path)
    where_sql, params = _build_timeline_where(
        q=q, status=status, code=code, has_date=has_date, uncertain_only=uncertain_only
    )

    with get_connection(config.db_path) as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM timeline_entries {where_sql}", params
        ).fetchone()[0]
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        effective_page = min(max(1, page), total_pages)
        offset = (effective_page - 1) * page_size

        rows = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT * FROM timeline_entries
                {where_sql}
                ORDER BY timeline_index ASC, id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
        ]

        referenced_ids: set[int] = set()
        parsed_rows: list[tuple[dict[str, Any], list[int], list[int]]] = []
        for r in rows:
            try:
                m_ids = [int(x) for x in json.loads(r.get("matched_item_ids") or "[]")]
            except (ValueError, TypeError):
                m_ids = []
            try:
                c_ids = [int(x) for x in json.loads(r.get("candidate_item_ids") or "[]")]
            except (ValueError, TypeError):
                c_ids = []
            referenced_ids.update(m_ids)
            referenced_ids.update(c_ids)
            parsed_rows.append((r, m_ids, c_ids))

        hydrated_map = _hydrate_catalog_items(conn, referenced_ids)

    items: list[dict[str, Any]] = []
    for r, m_ids, c_ids in parsed_rows:
        items.append(
            {
                "id": int(r["id"]),
                "timeline_index": int(r["timeline_index"]),
                "raw_title": r["raw_title"],
                "clean_title": r["clean_title"],
                "wookieepedia_code": r["wookieepedia_code"],
                "mapped_type": r["mapped_type"],
                "chronological_year_raw": r["chronological_year_raw"],
                "chronological_year_num": r["chronological_year_num"],
                "year_display": _format_year_display(
                    r["chronological_year_raw"], r["chronological_year_num"]
                ),
                "release_date": r["release_date"],
                "uncertain_placement": bool(r["uncertain_placement"]),
                "wookieepedia_url": r["wookieepedia_url"],
                "status": r["status"],
                "matched_item_ids": m_ids,
                "matched_items": [hydrated_map[i] for i in m_ids if i in hydrated_map],
                "candidate_item_ids": c_ids,
                "candidate_items": [hydrated_map[i] for i in c_ids if i in hydrated_map],
                "match_reason": r.get("match_reason"),
                "updated_at": r["updated_at"],
            }
        )

    return {
        "total": total,
        "page": effective_page,
        "page_size": page_size,
        "total_pages": total_pages,
        "items": items,
    }


def update_timeline_entry(
    config: AppConfig,
    entry_id: int,
    *,
    status: str | None = None,
    matched_item_ids: list[int] | None = None,
    confirm_probable: bool = False,
) -> dict[str, Any]:
    """Update a single Timeline entry (confirm probable, manual link, ignore, missing, or unreviewed)."""
    init_db(config.db_path)
    now = _now_utc_iso()

    with get_connection(config.db_path) as conn:
        row = conn.execute(
            "SELECT * FROM timeline_entries WHERE id = ?", (entry_id,)
        ).fetchone()
        if row is None:
            raise TimelineSyncError("Entrada de Timeline no encontrada.", 404)

        entry = dict(row)
        new_status = entry["status"]
        try:
            new_matched_ids = [int(x) for x in json.loads(entry.get("matched_item_ids") or "[]")]
        except (ValueError, TypeError):
            new_matched_ids = []
        try:
            cand_ids = [int(x) for x in json.loads(entry.get("candidate_item_ids") or "[]")]
        except (ValueError, TypeError):
            cand_ids = []
        new_reason = entry.get("match_reason")

        if confirm_probable:
            if not cand_ids:
                raise TimelineSyncError(
                    "Esta entrada no tiene candidatos probables para confirmar; usa «Vincular».", 400
                )
            new_status = "matched"
            new_matched_ids = sorted(set(cand_ids))
            new_reason = "Confirmado por usuario (probable)"
        else:
            if status is not None:
                if status not in VALID_TIMELINE_STATUSES:
                    raise TimelineSyncError(f"Estado de Timeline inválido: {status}", 400)
                new_status = status

            if matched_item_ids is not None:
                clean_ids = sorted({int(i) for i in matched_item_ids})
                if clean_ids:
                    ph = ",".join("?" for _ in clean_ids)
                    existing = {
                        int(r[0])
                        for r in conn.execute(
                            f"SELECT id FROM catalog_items WHERE id IN ({ph})", clean_ids
                        ).fetchall()
                    }
                    clean_ids = [i for i in clean_ids if i in existing]
                new_matched_ids = clean_ids
                if new_matched_ids:
                    new_status = "matched"
                    new_reason = "Vinculado manualmente"
            elif new_status in ("ignored", "missing", "unreviewed"):
                new_matched_ids = []
                if new_status == "ignored":
                    new_reason = "Ignorado manualmente"
                elif new_status == "missing":
                    new_reason = "Marcado como pendiente de conseguir"
                else:
                    new_reason = None

        clear_new_flag = new_status in ("ignored", "missing", "matched")
        conn.execute(
            """
            UPDATE timeline_entries
            SET status = ?,
                matched_item_ids = ?,
                match_reason = ?,
                is_new_update = CASE WHEN ? THEN 0 ELSE is_new_update END,
                updated_at = ?
            WHERE id = ?
            """,
            (new_status, json.dumps(new_matched_ids), new_reason, int(clear_new_flag), now, entry_id),
        )
        conn.commit()

    backup_path = _safe_backup(config, reason=f"timeline_update:{entry_id}:{new_status}")
    return {
        "ok": True,
        "id": entry_id,
        "status": new_status,
        "matched_item_ids": new_matched_ids,
        "match_reason": new_reason,
        "updated_at": now,
        "backup_path": backup_path,
    }


def bulk_update_timeline_entries(
    config: AppConfig,
    *,
    action: str,
    entry_ids: list[int] | None = None,
    apply_to_filter: bool = False,
    q: str | None = None,
    status: str | None = None,
    code: str | None = None,
    has_date: str | None = None,
    uncertain_only: bool = False,
) -> dict[str, Any]:
    """Apply a bulk calibration action (`confirm_probable`, `ignore`, `missing`, `unreviewed`)
    either to explicit `entry_ids` or to ALL entries matching the current filter."""
    if action not in ("confirm_probable", "ignore", "missing", "unreviewed"):
        raise TimelineSyncError(f"Acción en bloque inválida: {action}", 400)

    init_db(config.db_path)
    now = _now_utc_iso()

    with get_connection(config.db_path) as conn:
        if apply_to_filter:
            where_sql, params = _build_timeline_where(
                q=q, status=status, code=code, has_date=has_date, uncertain_only=uncertain_only
            )
            target_rows = [
                dict(r)
                for r in conn.execute(
                    f"SELECT id, status, candidate_item_ids FROM timeline_entries {where_sql}",
                    params,
                ).fetchall()
            ]
        else:
            ids = sorted({int(i) for i in (entry_ids or [])})
            if not ids:
                raise TimelineSyncError("No has seleccionado ninguna entrada del Timeline.", 400)
            ph = ",".join("?" for _ in ids)
            target_rows = [
                dict(r)
                for r in conn.execute(
                    f"SELECT id, status, candidate_item_ids FROM timeline_entries WHERE id IN ({ph})",
                    ids,
                ).fetchall()
            ]

        if not target_rows:
            return {"ok": True, "updated_count": 0, "skipped_count": 0, "backup_path": None}

        updated_count = 0
        skipped_count = 0

        if action == "confirm_probable":
            for r in target_rows:
                try:
                    c_ids = [int(x) for x in json.loads(r.get("candidate_item_ids") or "[]")]
                except (ValueError, TypeError):
                    c_ids = []
                if r["status"] == "probable" and c_ids:
                    conn.execute(
                        """
                        UPDATE timeline_entries
                        SET status = 'matched',
                            matched_item_ids = ?,
                            match_reason = 'Confirmado en bloque (probable)',
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (json.dumps(sorted(set(c_ids))), now, r["id"]),
                    )
                    updated_count += 1
                else:
                    skipped_count += 1
        else:
            target_status = "ignored" if action == "ignore" else action
            reason = (
                "Ignorado en bloque"
                if target_status == "ignored"
                else ("Marcado como falta en bloque" if target_status == "missing" else None)
            )
            target_ids = [int(r["id"]) for r in target_rows]
            # SQLite parameter chunking safety for large filters (e.g. >900 rows)
            for start in range(0, len(target_ids), 500):
                chunk = target_ids[start : start + 500]
                ph = ",".join("?" for _ in chunk)
                conn.execute(
                    f"""
                    UPDATE timeline_entries
                    SET status = ?,
                        matched_item_ids = '[]',
                        match_reason = ?,
                        updated_at = ?
                    WHERE id IN ({ph})
                    """,
                    [target_status, reason, now, *chunk],
                )
                updated_count += len(chunk)

        conn.commit()

    backup_path = (
        _safe_backup(config, reason=f"timeline_bulk:{action}:{updated_count}")
        if updated_count > 0
        else None
    )
    return {
        "ok": True,
        "action": action,
        "updated_count": updated_count,
        "skipped_count": skipped_count,
        "backup_path": backup_path,
    }


def search_catalog_for_timeline_link(
    config: AppConfig,
    *,
    q: str = "",
    release_date: str | None = None,
    mapped_type: str | None = None,
    limit: int = 40,
) -> list[dict[str, Any]]:
    """Search `catalog_items` for manual linking, prioritizing exact date/type matches when `q` is empty."""
    clauses: list[str] = []
    params: list[Any] = []

    q_clean = q.strip()
    if q_clean:
        like = f"%{q_clean}%"
        clauses.append(
            "(title LIKE ? OR order_code LIKE ? OR source LIKE ? OR publication_date LIKE ? OR author LIKE ?)"
        )
        params.extend([like, like, like, like, like])
    elif release_date and release_date.strip():
        clauses.append("publication_date = ?")
        params.append(release_date.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_connection(config.db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT id, order_code, title, item_type, era, source, publication_date,
                   chronological_year, chronological_year_num, is_accessible, read_status
            FROM catalog_items
            {where_sql}
            ORDER BY
                CASE WHEN publication_date = ? THEN 0 ELSE 1 END ASC,
                timeline_pos ASC, id ASC
            LIMIT ?
            """,
            [*params, (release_date or "").strip(), limit],
        ).fetchall()

    return [
        {
            "id": int(r["id"]),
            "order_code": r["order_code"],
            "title": r["title"],
            "item_type": r["item_type"] or "",
            "era": r["era"] or "",
            "source": None if (not r["source"] or r["source"].strip() == ".") else r["source"].strip(),
            "publication_date": r["publication_date"],
            "year_display": _format_year_display(r["chronological_year"], r["chronological_year_num"]),
            "is_accessible": bool(r["is_accessible"]),
            "read_status": r["read_status"],
            "type_compatible": _catalog_type_matches(mapped_type or "", r["item_type"])
            if mapped_type
            else False,
        }
        for r in rows
    ]
