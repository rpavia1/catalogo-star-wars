"""Automatic lightweight JSON backups to Google Drive and on-demand Excel export.

IMPORTANT:
- NEVER modifies or overwrites the historical `--- ÍNDICE.xlsx` file.
- Writes lightweight JSON snapshots to `<data_root>\\_backups\\catalog_backup_YYYYMMDD_HHMMSS.json`,
  retaining the latest 15 backups.
- Generates fresh `.xlsx` files strictly in memory for browser download on demand.
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from app.config import AppConfig
from app.database import get_connection

MAX_BACKUPS_TO_KEEP = 15
BACKUP_DIR_NAME = "_backups"
BACKUP_PREFIX = "catalog_backup_"


def _fetch_all_items_ordered(db_path: Path) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM catalog_items ORDER BY timeline_pos ASC, id ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def _fetch_all_timeline_entries(db_path: Path) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='timeline_entries'"
        ).fetchone()
        if not exists:
            return []
        rows = conn.execute(
            "SELECT * FROM timeline_entries ORDER BY timeline_index ASC, id ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def create_json_backup(config: AppConfig, reason: str = "update") -> Path | None:
    """Save a UTF-8 JSON backup under `<data_root>\\_backups\\` and keep only the latest 15."""
    if not config.data_root.exists():
        return None

    backup_dir = config.data_root / BACKUP_DIR_NAME
    backup_dir.mkdir(parents=True, exist_ok=True)

    now_local = datetime.now()
    timestamp = now_local.strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{BACKUP_PREFIX}{timestamp}.json"

    # Avoid collision if two writes occur within the same second
    counter = 1
    while backup_path.exists():
        backup_path = backup_dir / f"{BACKUP_PREFIX}{timestamp}_{counter:02d}.json"
        counter += 1

    items = _fetch_all_items_ordered(config.db_path)
    timeline_entries = _fetch_all_timeline_entries(config.db_path)
    with_drive_id = sum(
        1 for item in items if (item.get("drive_file_id") or "").strip()
    )
    payload = {
        "schema_version": 4,
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "exported_at_local": now_local.isoformat(timespec="seconds"),
        "reason": reason,
        "total_items": len(items),
        "with_drive_file_id": with_drive_id,
        "total_timeline_entries": len(timeline_entries),
        "items": items,
        "timeline_entries": timeline_entries,
    }

    tmp_path = backup_dir / f".tmp_{backup_path.name}"
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    tmp_path.replace(backup_path)

    _prune_old_backups(backup_dir, keep=MAX_BACKUPS_TO_KEEP)
    return backup_path


def _prune_old_backups(backup_dir: Path, *, keep: int = MAX_BACKUPS_TO_KEEP) -> None:
    backups = sorted(
        (p for p in backup_dir.glob(f"{BACKUP_PREFIX}*.json") if p.is_file()),
        key=lambda p: p.name,
        reverse=True,
    )
    for old_file in backups[keep:]:
        try:
            old_file.unlink()
        except OSError:
            pass


def list_backups(config: AppConfig) -> list[dict[str, Any]]:
    backup_dir = config.data_root / BACKUP_DIR_NAME
    if not backup_dir.exists():
        return []
    backups = sorted(
        (p for p in backup_dir.glob(f"{BACKUP_PREFIX}*.json") if p.is_file()),
        key=lambda p: p.name,
        reverse=True,
    )
    return [{"name": p.name, "path": str(p)} for p in backups]


def export_catalog_to_excel_bytes(config: AppConfig) -> tuple[bytes, str]:
    """Build a fresh `.xlsx` workbook in memory from SQLite (never touches `--- ÍNDICE.xlsx`)."""
    items = _fetch_all_items_ordered(config.db_path)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ÍNDICE"

    headers = [
        "Timeline Pos",
        "Chronological Year",
        "Type",
        "Era",
        "Order",
        "Unavailable",
        "Title",
        "Extension",
        "Nombre actual",
        "Source",
        "Wookieepedia URL",
        "Publication date",
        "Read",
        "Author",
        "Comments",
    ]

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")

    for col_idx, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=title)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center")

    for row_idx, item in enumerate(items, start=2):
        ws.cell(row=row_idx, column=1, value=item.get("timeline_pos"))
        year_num = item.get("chronological_year_num")
        year_val = (
            int(year_num)
            if isinstance(year_num, (int, float)) and float(year_num).is_integer()
            else (year_num if year_num is not None else (item.get("chronological_year") or "."))
        )
        ws.cell(row=row_idx, column=2, value=year_val)
        ws.cell(row=row_idx, column=3, value=item.get("item_type") or "")
        ws.cell(row=row_idx, column=4, value=item.get("era") or "")
        order_cell = ws.cell(row=row_idx, column=5, value=item.get("order_code") or "XXXX")
        order_cell.number_format = "@"
        ws.cell(row=row_idx, column=6, value="" if item.get("is_accessible") else "X")
        ws.cell(row=row_idx, column=7, value=item.get("title") or "")
        ws.cell(row=row_idx, column=8, value=item.get("extension") or ".")
        ws.cell(
            row=row_idx,
            column=9,
            value=item.get("raw_current_filename") or item.get("current_filename") or ".",
        )
        source_val = item.get("source") or "."
        source_cell = ws.cell(row=row_idx, column=10, value=source_val)
        wookiee_url = item.get("wookieepedia_url")
        if wookiee_url and source_val != ".":
            source_cell.hyperlink = wookiee_url
            source_cell.style = "Hyperlink"
        ws.cell(row=row_idx, column=11, value=wookiee_url or "")
        ws.cell(row=row_idx, column=12, value=item.get("publication_date") or "")
        ws.cell(row=row_idx, column=13, value="Sí" if item.get("read_status") == "read" else "")
        ws.cell(row=row_idx, column=14, value=item.get("author") or "")
        ws.cell(row=row_idx, column=15, value=item.get("comments") or "")

    # Practical column widths & frozen header
    widths = {
        1: 12,
        2: 18,
        3: 15,
        4: 26,
        5: 10,
        6: 12,
        7: 48,
        8: 11,
        9: 52,
        10: 32,
        11: 42,
        12: 16,
        13: 8,
        14: 24,
        15: 40,
    }
    for col_idx, width in widths.items():
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:O{len(items) + 1}"

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    filename = f"catalogo_star_wars_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return buf.getvalue(), filename
