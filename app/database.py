"""Local SQLite database setup and repository helpers.

Stored outside Google Drive at `%LOCALAPPDATA%\\StarWarsCatalog\\catalog.db`
to avoid cloud sync lock conflicts.
"""

from __future__ import annotations

from contextlib import contextmanager
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.excel_loader import CatalogRecord

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS catalog_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    excel_row INTEGER UNIQUE NOT NULL,
    chronological_year TEXT,
    chronological_year_num REAL,
    item_type TEXT NOT NULL,
    era TEXT NOT NULL,
    order_code TEXT NOT NULL,
    order_num INTEGER,
    helper_order_e INTEGER,
    unavailable_flag TEXT,
    is_accessible INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    extension TEXT,
    current_filename TEXT,
    raw_current_filename TEXT,
    excel_new_filename TEXT,
    expected_filename TEXT,
    source TEXT,
    publication_date TEXT,
    comments TEXT,
    -- Block 2 optional / enriched fields
    author TEXT,
    cover_path TEXT,
    wookieepedia_url TEXT,
    comment_url TEXT,
    read_status TEXT NOT NULL DEFAULT 'unread',
    read_status_updated_at TEXT,
    drive_file_id TEXT,
    -- Diagnostic / filesystem match state (names-only, zero file reads)
    disk_match_status TEXT NOT NULL DEFAULT 'unchecked',
    disk_filename TEXT,
    has_forbidden_chars INTEGER NOT NULL DEFAULT 0,
    forbidden_chars TEXT,
    had_invisible_spaces INTEGER NOT NULL DEFAULT 0,
    timeline_pos INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_catalog_era ON catalog_items (era);
CREATE INDEX IF NOT EXISTS idx_catalog_type ON catalog_items (item_type);
CREATE INDEX IF NOT EXISTS idx_catalog_order ON catalog_items (order_code);
CREATE INDEX IF NOT EXISTS idx_catalog_order_num ON catalog_items (order_num);
CREATE INDEX IF NOT EXISTS idx_catalog_year_num ON catalog_items (chronological_year_num);
CREATE INDEX IF NOT EXISTS idx_catalog_read_status ON catalog_items (read_status);
CREATE INDEX IF NOT EXISTS idx_catalog_disk_status ON catalog_items (disk_match_status);

CREATE TABLE IF NOT EXISTS import_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TEXT NOT NULL,
    index_path TEXT NOT NULL,
    total_rows INTEGER NOT NULL,
    accessible_rows INTEGER NOT NULL,
    inaccessible_rows INTEGER NOT NULL,
    matched_files INTEGER NOT NULL,
    missing_files INTEGER NOT NULL,
    orphan_files INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS timeline_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timeline_index INTEGER UNIQUE NOT NULL,
    raw_title TEXT NOT NULL,
    clean_title TEXT NOT NULL,
    wookieepedia_code TEXT NOT NULL,
    mapped_type TEXT NOT NULL,
    chronological_year_raw TEXT,
    chronological_year_num REAL,
    release_date TEXT,
    uncertain_placement INTEGER NOT NULL DEFAULT 0,
    wookieepedia_url TEXT,
    status TEXT NOT NULL DEFAULT 'unreviewed',
    matched_item_ids TEXT NOT NULL DEFAULT '[]',
    candidate_item_ids TEXT NOT NULL DEFAULT '[]',
    match_reason TEXT,
    first_seen_at TEXT,
    is_new_update INTEGER NOT NULL DEFAULT 0,
    prev_timeline_index INTEGER,
    prev_uncertain_placement INTEGER,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_timeline_status ON timeline_entries (status);
CREATE INDEX IF NOT EXISTS idx_timeline_code ON timeline_entries (wookieepedia_code);
CREATE INDEX IF NOT EXISTS idx_timeline_release ON timeline_entries (release_date);
CREATE INDEX IF NOT EXISTS idx_timeline_uncertain ON timeline_entries (uncertain_placement);

CREATE TABLE IF NOT EXISTS timeline_sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    total_entries INTEGER NOT NULL,
    new_entries_count INTEGER NOT NULL DEFAULT 0,
    order_changes_count INTEGER NOT NULL DEFAULT 0,
    date_confirmations_count INTEGER NOT NULL DEFAULT 0,
    report_json TEXT
);
"""


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_migrations(conn: sqlite3.Connection) -> None:
    """Idempotent schema migrations preserving all existing records and Block 2 columns."""
    cols = {
        row[1]
        for row in conn.execute("PRAGMA table_info(catalog_items)").fetchall()
    }
    if "timeline_pos" not in cols:
        conn.execute("ALTER TABLE catalog_items ADD COLUMN timeline_pos INTEGER")

    # Backfill timeline_pos sequentially for any rows that do not have one yet
    missing_count = conn.execute(
        "SELECT COUNT(*) FROM catalog_items WHERE timeline_pos IS NULL"
    ).fetchone()[0]
    if missing_count > 0:
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(timeline_pos), 0) FROM catalog_items WHERE timeline_pos IS NOT NULL"
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT id FROM catalog_items WHERE timeline_pos IS NULL ORDER BY excel_row ASC, id ASC"
        ).fetchall()
        for offset, row in enumerate(rows, start=1):
            conn.execute(
                "UPDATE catalog_items SET timeline_pos = ? WHERE id = ?",
                (max_pos + offset, row[0]),
            )

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_catalog_timeline_pos ON catalog_items (timeline_pos)"
    )

    if "drive_file_id" not in cols:
        conn.execute("ALTER TABLE catalog_items ADD COLUMN drive_file_id TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_catalog_drive_file_id ON catalog_items (drive_file_id)"
    )

    if "read_status_updated_at" not in cols:
        conn.execute("ALTER TABLE catalog_items ADD COLUMN read_status_updated_at TEXT")
        conn.execute(
            """
            UPDATE catalog_items
            SET read_status_updated_at = COALESCE(updated_at, created_at)
            WHERE read_status = 'read' AND read_status_updated_at IS NULL
            """
        )

    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_catalog_read_status_updated_at
        AFTER UPDATE OF read_status ON catalog_items
        WHEN OLD.read_status IS NOT NEW.read_status
             AND (NEW.read_status_updated_at IS OLD.read_status_updated_at OR NEW.read_status_updated_at IS NULL)
        BEGIN
            UPDATE catalog_items
            SET read_status_updated_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
            WHERE id = NEW.id;
        END;
        """
    )

    # Ensure timeline_entries extra columns exist for any older pre-created table
    tl_cols = {
        row[1]
        for row in conn.execute("PRAGMA table_info(timeline_entries)").fetchall()
    }
    if tl_cols:
        if "candidate_item_ids" not in tl_cols:
            conn.execute(
                "ALTER TABLE timeline_entries ADD COLUMN candidate_item_ids TEXT NOT NULL DEFAULT '[]'"
            )
        if "match_reason" not in tl_cols:
            conn.execute("ALTER TABLE timeline_entries ADD COLUMN match_reason TEXT")
        if "first_seen_at" not in tl_cols:
            conn.execute("ALTER TABLE timeline_entries ADD COLUMN first_seen_at TEXT")
        if "is_new_update" not in tl_cols:
            conn.execute(
                "ALTER TABLE timeline_entries ADD COLUMN is_new_update INTEGER NOT NULL DEFAULT 0"
            )
        if "prev_timeline_index" not in tl_cols:
            conn.execute("ALTER TABLE timeline_entries ADD COLUMN prev_timeline_index INTEGER")
        if "prev_uncertain_placement" not in tl_cols:
            conn.execute(
                "ALTER TABLE timeline_entries ADD COLUMN prev_uncertain_placement INTEGER"
            )


def init_db(db_path: Path) -> None:
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        _ensure_migrations(conn)
        conn.commit()


def upsert_catalog_records(
    db_path: Path,
    records: list[CatalogRecord],
    match_results: dict[int, tuple[str, str | None]],
    *,
    index_path: Path,
    orphan_count: int,
) -> dict[str, int]:
    """Replace/upsert catalog items from Excel while preserving Block 2 user fields (author, cover_path)."""
    init_db(db_path)
    now = datetime.now(timezone.utc).isoformat()

    accessible_rows = 0
    inaccessible_rows = 0
    matched_files = 0
    missing_files = 0

    with get_connection(db_path) as conn:
        seen_rows: list[int] = []
        for rec in records:
            seen_rows.append(rec.excel_row)
            if rec.is_accessible:
                accessible_rows += 1
            else:
                inaccessible_rows += 1

            disk_status, disk_filename = match_results.get(
                rec.excel_row, ("not_applicable" if not rec.is_accessible else "missing", None)
            )
            if disk_status.startswith("matched"):
                matched_files += 1
            elif rec.is_accessible and disk_status == "missing":
                missing_files += 1

            had_invisible = int(
                rec.had_invisible_spaces_title
                or rec.had_invisible_spaces_source
                or rec.had_invisible_spaces_current_filename
            )
            forbidden_str = "".join(rec.forbidden_chars_in_title) if rec.forbidden_chars_in_title else None

            conn.execute(
                """
                INSERT INTO catalog_items (
                    excel_row, chronological_year, chronological_year_num,
                    item_type, era, order_code, order_num, helper_order_e,
                    unavailable_flag, is_accessible, title, extension,
                    current_filename, raw_current_filename, excel_new_filename,
                    expected_filename, source, publication_date, comments,
                    author, cover_path, wookieepedia_url, comment_url, read_status,
                    read_status_updated_at,
                    disk_match_status, disk_filename, has_forbidden_chars,
                    forbidden_chars, had_invisible_spaces, created_at, updated_at
                )
                VALUES (
                    ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    NULL, NULL, ?, ?, ?,
                    ?,
                    ?, ?, ?,
                    ?, ?, ?, ?
                )
                ON CONFLICT(excel_row) DO UPDATE SET
                    chronological_year = excluded.chronological_year,
                    chronological_year_num = excluded.chronological_year_num,
                    item_type = excluded.item_type,
                    era = excluded.era,
                    order_code = excluded.order_code,
                    order_num = excluded.order_num,
                    helper_order_e = excluded.helper_order_e,
                    unavailable_flag = excluded.unavailable_flag,
                    is_accessible = excluded.is_accessible,
                    title = excluded.title,
                    extension = excluded.extension,
                    current_filename = excluded.current_filename,
                    raw_current_filename = excluded.raw_current_filename,
                    excel_new_filename = excluded.excel_new_filename,
                    expected_filename = excluded.expected_filename,
                    source = excluded.source,
                    publication_date = excluded.publication_date,
                    comments = excluded.comments,
                    wookieepedia_url = excluded.wookieepedia_url,
                    comment_url = excluded.comment_url,
                    read_status = excluded.read_status,
                    read_status_updated_at = CASE
                        WHEN catalog_items.read_status IS NOT excluded.read_status THEN excluded.updated_at
                        ELSE catalog_items.read_status_updated_at
                    END,
                    disk_match_status = excluded.disk_match_status,
                    disk_filename = excluded.disk_filename,
                    has_forbidden_chars = excluded.has_forbidden_chars,
                    forbidden_chars = excluded.forbidden_chars,
                    had_invisible_spaces = excluded.had_invisible_spaces,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.excel_row,
                    rec.chronological_year,
                    rec.chronological_year_num,
                    rec.item_type,
                    rec.era,
                    rec.order_code,
                    rec.order_num,
                    rec.helper_order_e,
                    rec.unavailable_flag,
                    int(rec.is_accessible),
                    rec.title,
                    rec.extension,
                    rec.current_filename,
                    rec.raw_current_filename,
                    rec.excel_new_filename,
                    rec.expected_filename,
                    rec.source,
                    rec.publication_date,
                    rec.comments,
                    rec.wookieepedia_url,
                    rec.comment_url,
                    rec.read_status,
                    now if rec.read_status == "read" else None,
                    disk_status,
                    disk_filename,
                    int(bool(rec.forbidden_chars_in_title)),
                    forbidden_str,
                    had_invisible,
                    now,
                    now,
                ),
            )

        # Remove stale rows if Excel shrank in a future re-import
        if seen_rows:
            placeholders = ",".join("?" for _ in seen_rows)
            conn.execute(
                f"DELETE FROM catalog_items WHERE excel_row NOT IN ({placeholders})",
                seen_rows,
            )

        conn.execute(
            """
            INSERT INTO import_runs (
                run_at, index_path, total_rows, accessible_rows,
                inaccessible_rows, matched_files, missing_files, orphan_files
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now,
                str(index_path),
                len(records),
                accessible_rows,
                inaccessible_rows,
                matched_files,
                missing_files,
                orphan_count,
            ),
        )
        conn.commit()

    return {
        "total_rows": len(records),
        "accessible_rows": accessible_rows,
        "inaccessible_rows": inaccessible_rows,
        "matched_files": matched_files,
        "missing_files": missing_files,
        "orphan_files": orphan_count,
    }


def query_stats(db_path: Path) -> dict[str, Any]:
    with get_connection(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM catalog_items").fetchone()[0]
        accessible = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE is_accessible = 1"
        ).fetchone()[0]
        read_count = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE read_status = 'read'"
        ).fetchone()[0]
        wookiee_count = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE wookieepedia_url IS NOT NULL"
        ).fetchone()[0]
        cover_count = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE cover_path IS NOT NULL AND TRIM(cover_path) != ''"
        ).fetchone()[0]
        author_count = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE author IS NOT NULL AND TRIM(author) != ''"
        ).fetchone()[0]
        drive_id_count = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE drive_file_id IS NOT NULL AND TRIM(drive_file_id) != ''"
        ).fetchone()[0]
        by_era = [
            dict(row)
            for row in conn.execute(
                "SELECT era, COUNT(*) AS count FROM catalog_items GROUP BY era ORDER BY era"
            ).fetchall()
        ]
        by_type = [
            dict(row)
            for row in conn.execute(
                "SELECT item_type, COUNT(*) AS count FROM catalog_items GROUP BY item_type ORDER BY count DESC"
            ).fetchall()
        ]
        by_disk_status = [
            dict(row)
            for row in conn.execute(
                "SELECT disk_match_status, COUNT(*) AS count FROM catalog_items GROUP BY disk_match_status ORDER BY count DESC"
            ).fetchall()
        ]
    return {
        "total": total,
        "accessible": accessible,
        "inaccessible": total - accessible,
        "read": read_count,
        "with_wookieepedia_url": wookiee_count,
        "with_cover": cover_count,
        "with_author": author_count,
        "with_drive_file_id": drive_id_count,
        "by_era": by_era,
        "by_type": by_type,
        "by_disk_status": by_disk_status,
    }
