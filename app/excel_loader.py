"""Safe Excel reader for the Star Wars Canon index workbook (`ÍNDICE` sheet)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

from app.sanitizer import (
    build_expected_filename,
    clean_text,
    clean_text_detailed,
    find_forbidden_windows_chars,
)

_READ_TRUTHY_VALUES = frozenset({"þ", "x", "yes", "sí", "si", "true", "1", "read", "leído", "leido", "✓", "✔"})


@dataclass
class CatalogRecord:
    excel_row: int
    chronological_year: str | None
    chronological_year_num: float | None
    item_type: str
    era: str
    order_code: str
    order_num: int | None
    helper_order_e: int | None
    unavailable_flag: str | None
    is_accessible: bool
    title: str
    raw_title: str
    extension: str | None
    current_filename: str | None
    raw_current_filename: str | None
    source: str | None
    wookieepedia_url: str | None
    excel_link_k: str | None
    excel_new_filename: str | None
    expected_filename: str | None
    publication_date: str | None
    comments: str | None
    comment_url: str | None
    read_status: str
    raw_read_value: str | None
    # Diagnostic flags
    had_invisible_spaces_title: bool = False
    had_invisible_spaces_source: bool = False
    had_invisible_spaces_current_filename: bool = False
    forbidden_chars_in_title: list[str] = field(default_factory=list)


def _normalize_order(raw_order: Any) -> tuple[str, int | None]:
    """Normalize Order (Col D) to 4-digit zero-padded string or 'XXXX'."""
    if raw_order is None:
        return "XXXX", None
    if isinstance(raw_order, (int, float)):
        num = int(raw_order)
        return str(num).zfill(4), num
    text = clean_text(raw_order).upper()
    if not text or text == "." or text == "XXXX":
        return "XXXX", None
    if text.isdigit():
        num = int(text)
        return text.zfill(4), num
    # Preserve unusual non-numeric codes (e.g. 0005x) cleanly
    return text, None


def _parse_year(raw_year: Any) -> tuple[str | None, float | None]:
    if raw_year is None:
        return None, None
    if isinstance(raw_year, (int, float)):
        num = float(raw_year)
        text = str(int(raw_year)) if num.is_integer() else str(raw_year)
        return text, num
    text = clean_text(raw_year)
    if not text or text == ".":
        return "." if text == "." else None, None
    try:
        num = float(text.replace(",", "."))
        return text, num
    except ValueError:
        return text, None


def _parse_publication_date(raw_val: Any) -> str | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, datetime):
        return raw_val.date().isoformat()
    if isinstance(raw_val, date):
        return raw_val.isoformat()
    text = clean_text(raw_val)
    return text or None


def _parse_read_status(raw_val: Any) -> tuple[str, str | None]:
    if raw_val is None:
        return "unread", None
    raw_str = str(raw_val).strip()
    if not raw_str or raw_str == ".":
        return "unread", raw_str or None
    if raw_str.lower() in _READ_TRUTHY_VALUES or raw_str == "þ":
        return "read", raw_str
    return "unread", raw_str


def _clean_optional_dot(value: Any) -> str | None:
    cleaned = clean_text(value)
    if not cleaned or cleaned == ".":
        return None
    return cleaned


def load_excel_catalog(index_path: Path, sheet_name: str = "ÍNDICE") -> list[CatalogRecord]:
    """Load all non-empty rows from the `ÍNDICE` worksheet (read-only)."""
    if not index_path.exists():
        raise FileNotFoundError(f"Excel index file not found: {index_path}")

    wb = openpyxl.load_workbook(index_path, data_only=True)
    try:
        if sheet_name not in wb.sheetnames:
            raise KeyError(
                f"Worksheet '{sheet_name}' not found in {index_path.name}. "
                f"Available sheets: {wb.sheetnames}"
            )
        ws = wb[sheet_name]

        records: list[CatalogRecord] = []
        for row_idx in range(2, ws.max_row + 1):
            row_values = [ws.cell(row_idx, col_idx).value for col_idx in range(1, 16)]
            if all(v is None for v in row_values):
                continue

            raw_a, raw_b, raw_c, raw_d, raw_e, raw_f, raw_g, raw_h, raw_i, raw_j, raw_k, raw_l, raw_m, raw_n, raw_o = row_values

            # Skip rows without a title and without an order/type (defensive)
            if raw_g is None and raw_d is None and raw_b is None:
                continue

            year_str, year_num = _parse_year(raw_a)
            item_type = clean_text(raw_b)
            era = clean_text(raw_c)
            order_code, order_num = _normalize_order(raw_d)

            helper_order_e: int | None = None
            if isinstance(raw_e, (int, float)):
                helper_order_e = int(raw_e)
            elif isinstance(raw_e, str) and raw_e.strip().isdigit():
                helper_order_e = int(raw_e.strip())

            unavailable_flag = clean_text(raw_f).upper() or None
            is_accessible = order_code != "XXXX" and unavailable_flag != "X"

            raw_title = "" if raw_g is None else str(raw_g)
            title_res = clean_text_detailed(raw_g)
            title = title_res.cleaned

            extension = _clean_optional_dot(raw_h)
            if extension:
                extension = extension.lstrip(".")

            raw_current_fn = None if raw_i is None else str(raw_i)
            curr_res = clean_text_detailed(raw_i)
            current_filename = None if (not curr_res.cleaned or curr_res.cleaned == ".") else curr_res.cleaned

            source_res = clean_text_detailed(raw_j)
            source = None if (not source_res.cleaned or source_res.cleaned == ".") else source_res.cleaned

            cell_j = ws.cell(row_idx, 10)
            wookieepedia_url = (
                clean_text(cell_j.hyperlink.target)
                if cell_j.hyperlink and cell_j.hyperlink.target
                else None
            )

            excel_link_k = _clean_optional_dot(raw_k)
            excel_new_filename = _clean_optional_dot(raw_l)

            expected_filename = (
                build_expected_filename(order_code, title, extension)
                if is_accessible and title
                else None
            )

            publication_date = _parse_publication_date(raw_m)
            comments = _clean_optional_dot(raw_n)

            cell_n = ws.cell(row_idx, 14)
            comment_url = (
                clean_text(cell_n.hyperlink.target)
                if cell_n.hyperlink and cell_n.hyperlink.target
                else None
            )

            read_status, raw_read_value = _parse_read_status(raw_o)
            forbidden_chars = find_forbidden_windows_chars(title)

            records.append(
                CatalogRecord(
                    excel_row=row_idx,
                    chronological_year=year_str,
                    chronological_year_num=year_num,
                    item_type=item_type,
                    era=era,
                    order_code=order_code,
                    order_num=order_num,
                    helper_order_e=helper_order_e,
                    unavailable_flag=unavailable_flag,
                    is_accessible=is_accessible,
                    title=title,
                    raw_title=raw_title,
                    extension=extension,
                    current_filename=current_filename,
                    raw_current_filename=raw_current_fn if raw_current_fn not in (None, ".") else None,
                    source=source,
                    wookieepedia_url=wookieepedia_url,
                    excel_link_k=excel_link_k,
                    excel_new_filename=excel_new_filename,
                    expected_filename=expected_filename,
                    publication_date=publication_date,
                    comments=comments,
                    comment_url=comment_url,
                    read_status=read_status,
                    raw_read_value=raw_read_value,
                    had_invisible_spaces_title=title_res.had_invisible_spaces,
                    had_invisible_spaces_source=source_res.had_invisible_spaces,
                    had_invisible_spaces_current_filename=curr_res.had_invisible_spaces,
                    forbidden_chars_in_title=forbidden_chars,
                )
            )
        return records
    finally:
        wb.close()
