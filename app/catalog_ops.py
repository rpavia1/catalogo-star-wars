"""Catalog write operations (SQLite as single source of truth + Zero-Download Drive ops).

All write operations:
- NEVER modify `--- ÍNDICE.xlsx`.
- Persist exclusively to `%LOCALAPPDATA%\\StarWarsCatalog\\catalog.db`.
- Save a lightweight JSON backup to `<data_root>\\_backups\\` (retaining last 15).
- Use strictly metadata-only Win32 operations (`os.rename`, `ctypes SetFileTime`) with
  automatic retries and `0.03s` courtesy pauses on batches (zero file downloads).
"""

from __future__ import annotations

import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.backup import create_json_backup
from app.config import AppConfig
from app.database import get_connection
from app.file_metadata import (
    parse_publication_date,
    rename_file_safe,
    set_creation_time_zero_download,
)
from app.sanitizer import (
    build_expected_filename,
    clean_text,
    find_forbidden_windows_chars,
)

COURTESY_PAUSE_SECONDS = 0.03
MAX_RETRIES = 5
RETRY_DELAY_SECONDS = 0.3

_LEADING_ORDER_RE = re.compile(r"^\d{4}(?!\d)")
_VALID_SUFFIX_RE = re.compile(r"^[a-zA-Z0-9]{1,5}$")


class CatalogOpError(Exception):
    """Domain error with an associated HTTP status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _effective_extension(db_ext: str | None, old_filename: str | None) -> str | None:
    if db_ext and db_ext.strip() and db_ext.strip() != ".":
        return db_ext.strip().lstrip(".")
    if old_filename:
        suffix = Path(old_filename).suffix.lstrip(".")
        if suffix and _VALID_SUFFIX_RE.match(suffix):
            return suffix
    return None


def _ensure_within_canon(config: AppConfig, target: Path) -> Path:
    canon_root = config.canon_dir.resolve()
    resolved = target.resolve()
    try:
        resolved.relative_to(canon_root)
    except ValueError as exc:
        raise CatalogOpError("Ruta de archivo fuera de la carpeta Canon permitida.", 400) from exc
    return resolved


def _safe_backup(config: AppConfig, reason: str) -> str | None:
    try:
        path = create_json_backup(config, reason=reason)
        return str(path) if path else None
    except OSError:
        return None


# ---------------------------------------------------------------------------
# 1. Edit Title (renames file on disk + updates SQLite + JSON backup)
# ---------------------------------------------------------------------------


def edit_item_title(config: AppConfig, item_id: int, raw_new_title: str) -> dict[str, Any]:
    new_title = clean_text(raw_new_title)
    if not new_title:
        raise CatalogOpError("El título no puede estar vacío.", 400)

    with get_connection(config.db_path) as conn:
        row = conn.execute("SELECT * FROM catalog_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise CatalogOpError("Registro no encontrado en el catálogo.", 404)

    item = dict(row)
    old_title = item["title"]
    order_code = item["order_code"]
    is_accessible = bool(item["is_accessible"])
    old_filename = item.get("raw_current_filename") or item.get("current_filename")
    forbidden_chars = find_forbidden_windows_chars(new_title)

    new_filename = old_filename
    renamed_on_disk = False
    old_disk_path_str: str | None = None
    new_disk_path_str: str | None = None

    if is_accessible:
        if not old_filename or not item.get("era"):
            raise CatalogOpError(
                "El registro accesible no tiene Era o nombre de archivo registrado.", 400
            )
        ext = _effective_extension(item.get("extension"), old_filename)
        new_filename = build_expected_filename(order_code, new_title, ext)

        old_path = _ensure_within_canon(config, config.canon_dir / item["era"] / old_filename)
        new_path = _ensure_within_canon(config, config.canon_dir / item["era"] / new_filename)
        old_disk_path_str = str(old_path)
        new_disk_path_str = str(new_path)

        if not old_path.exists():
            raise CatalogOpError(
                f"No se encontró el archivo actual en disco para renombrarlo: {old_path}", 404
            )

        if old_filename != new_filename:
            is_case_only = old_filename.casefold() == new_filename.casefold()
            if not is_case_only and new_path.exists():
                raise CatalogOpError(
                    f"Ya existe otro archivo con el nombre destino en {item['era']}: {new_filename}",
                    409,
                )
            try:
                rename_file_safe(
                    old_path,
                    new_path,
                    max_retries=MAX_RETRIES,
                    retry_delay=RETRY_DELAY_SECONDS,
                )
                renamed_on_disk = True
            except OSError as exc:
                raise CatalogOpError(
                    f"No se pudo renombrar el archivo en Google Drive: {exc}", 500
                ) from exc

    expected_fn = (
        build_expected_filename(order_code, new_title, item.get("extension"))
        if is_accessible
        else None
    )
    now = _now_utc_iso()

    with get_connection(config.db_path) as conn:
        conn.execute(
            """
            UPDATE catalog_items
            SET title = ?,
                current_filename = ?,
                raw_current_filename = ?,
                expected_filename = ?,
                disk_filename = ?,
                has_forbidden_chars = ?,
                forbidden_chars = ?,
                had_invisible_spaces = 0,
                updated_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                new_filename if is_accessible else None,
                new_filename if is_accessible else None,
                expected_fn,
                new_filename if is_accessible else None,
                int(bool(forbidden_chars)),
                "".join(forbidden_chars) if forbidden_chars else None,
                now,
                item_id,
            ),
        )
        conn.commit()

    backup_path = _safe_backup(config, reason=f"edit_title:{item_id}")

    return {
        "ok": True,
        "id": item_id,
        "old_title": old_title,
        "new_title": new_title,
        "old_filename": old_filename,
        "new_filename": new_filename,
        "renamed_on_disk": renamed_on_disk,
        "old_path": old_disk_path_str,
        "new_path": new_disk_path_str,
        "backup_path": backup_path,
    }


# ---------------------------------------------------------------------------
# 2. Bulk Series Edit (Name + Wookieepedia URL; SQLite only + JSON backup)
# ---------------------------------------------------------------------------


def bulk_rename_series(
    config: AppConfig,
    old_source_raw: str,
    new_source_raw: str,
    wookieepedia_url_raw: str | None = None,
    *,
    update_url: bool = False,
) -> dict[str, Any]:
    old_source = clean_text(old_source_raw)
    new_source = clean_text(new_source_raw)

    if not old_source or old_source == ".":
        raise CatalogOpError("Debes seleccionar una serie existente válida.", 400)
    if not new_source or new_source == ".":
        raise CatalogOpError("El nombre de la serie no puede estar vacío ni ser '.'.", 400)

    cleaned_url: str | None = None
    if update_url:
        raw_url = clean_text(wookieepedia_url_raw) if wookieepedia_url_raw is not None else ""
        if raw_url:
            if not (raw_url.startswith("http://") or raw_url.startswith("https://")):
                raise CatalogOpError(
                    "El enlace de Wookieepedia debe empezar por http:// o https://.", 400
                )
            cleaned_url = raw_url
        else:
            cleaned_url = None
    elif old_source == new_source:
        raise CatalogOpError("El nuevo nombre es idéntico al actual.", 400)

    now = _now_utc_iso()
    with get_connection(config.db_path) as conn:
        existing_count = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE source = ?",
            (old_source,),
        ).fetchone()[0]
        if existing_count == 0:
            raise CatalogOpError(f"No hay registros asociados a la serie «{old_source}».", 404)

        target_existing = 0
        if old_source != new_source:
            target_existing = conn.execute(
                "SELECT COUNT(*) FROM catalog_items WHERE source = ?",
                (new_source,),
            ).fetchone()[0]

        if update_url:
            conn.execute(
                """
                UPDATE catalog_items
                SET source = ?, wookieepedia_url = ?, updated_at = ?
                WHERE source = ?
                """,
                (new_source, cleaned_url, now, old_source),
            )
        else:
            conn.execute(
                "UPDATE catalog_items SET source = ?, updated_at = ? WHERE source = ?",
                (new_source, now, old_source),
            )
        conn.commit()

    backup_path = _safe_backup(config, reason=f"edit_series:{old_source}->{new_source}")

    return {
        "ok": True,
        "old_source": old_source,
        "new_source": new_source,
        "wookieepedia_url": cleaned_url if update_url else None,
        "url_updated": update_url,
        "updated_count": existing_count,
        "merged_with_existing": target_existing > 0,
        "previous_target_count": target_existing,
        "backup_path": backup_path,
    }


# ---------------------------------------------------------------------------
# 2b. Edit Chronological Year (BBY / ABY / Unknown; SQLite only + JSON backup)
# ---------------------------------------------------------------------------


def edit_item_chronological_year(
    config: AppConfig,
    item_id: int,
    mode: str,
    year_value: int | None = None,
) -> dict[str, Any]:
    mode_norm = (mode or "").strip().upper()
    if mode_norm not in ("BBY", "ABY", "UNKNOWN"):
        raise CatalogOpError("Modo de año cronológico inválido (usa BBY, ABY o UNKNOWN).", 400)

    with get_connection(config.db_path) as conn:
        row = conn.execute("SELECT * FROM catalog_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise CatalogOpError("Registro no encontrado en el catálogo.", 404)

    item = dict(row)

    if mode_norm == "UNKNOWN":
        new_year_str: str | None = "."
        new_year_num: float | None = None
        year_display = "-"
    else:
        if year_value is None:
            raise CatalogOpError("Debes indicar un año entero mayor o igual que 0.", 400)
        if year_value < 0:
            raise CatalogOpError(
                "Introduce el número sin signo negativo y selecciona BBY o ABY.", 400
            )
        if year_value == 0:
            signed_val = 0
            year_display = "0 BBY/ABY"
        elif mode_norm == "BBY":
            signed_val = -year_value
            year_display = f"{year_value} BBY"
        else:
            signed_val = year_value
            year_display = f"{year_value} ABY"
        new_year_str = str(signed_val)
        new_year_num = float(signed_val)

    now = _now_utc_iso()
    with get_connection(config.db_path) as conn:
        conn.execute(
            """
            UPDATE catalog_items
            SET chronological_year = ?,
                chronological_year_num = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (new_year_str, new_year_num, now, item_id),
        )
        conn.commit()

    backup_path = _safe_backup(config, reason=f"edit_year:{item_id}")

    return {
        "ok": True,
        "id": item_id,
        "old_chronological_year": item.get("chronological_year"),
        "chronological_year": new_year_str,
        "chronological_year_num": new_year_num,
        "year_display": year_display,
        "backup_path": backup_path,
    }


# ---------------------------------------------------------------------------
# 3. Edit Publication Date & Reapply All Dates (Zero-Download ctypes SetFileTime)
# ---------------------------------------------------------------------------


def edit_item_publication_date(
    config: AppConfig, item_id: int, raw_pub_date: str | None
) -> dict[str, Any]:
    cleaned = clean_text(raw_pub_date) if raw_pub_date is not None else ""
    new_pub_date: str | None = cleaned if cleaned and cleaned != "." else None

    with get_connection(config.db_path) as conn:
        row = conn.execute("SELECT * FROM catalog_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise CatalogOpError("Registro no encontrado en el catálogo.", 404)

    item = dict(row)
    parsed_date = parse_publication_date(new_pub_date)
    creation_time_applied = False
    applied_creation_time: str | None = None
    disk_warning: str | None = None

    if parsed_date is not None and item["is_accessible"]:
        filename = item.get("raw_current_filename") or item.get("current_filename")
        if filename and item.get("era"):
            file_path = _ensure_within_canon(config, config.canon_dir / item["era"] / filename)
            if not file_path.exists():
                raise CatalogOpError(
                    f"No se encontró el archivo en disco para actualizar CreationTime: {file_path}",
                    404,
                )
            try:
                set_creation_time_zero_download(
                    file_path,
                    parsed_date,
                    max_retries=MAX_RETRIES,
                    retry_delay=RETRY_DELAY_SECONDS,
                )
                creation_time_applied = True
                applied_creation_time = f"{parsed_date.isoformat()} 00:00:00"
            except OSError as exc:
                raise CatalogOpError(
                    f"No se pudo actualizar CreationTime en Windows: {exc}", 500
                ) from exc
        else:
            disk_warning = "Registro sin nombre de archivo o Era asignada; solo se actualizó SQLite."

    now = _now_utc_iso()
    with get_connection(config.db_path) as conn:
        conn.execute(
            "UPDATE catalog_items SET publication_date = ?, updated_at = ? WHERE id = ?",
            (new_pub_date, now, item_id),
        )
        conn.commit()

    backup_path = _safe_backup(config, reason=f"edit_pub_date:{item_id}")

    return {
        "ok": True,
        "id": item_id,
        "old_publication_date": item.get("publication_date"),
        "publication_date": new_pub_date,
        "is_exact_date": parsed_date is not None,
        "creation_time_applied": creation_time_applied,
        "applied_creation_time": applied_creation_time,
        "warning": disk_warning,
        "backup_path": backup_path,
    }


def execute_reapply_all_dates(
    config: AppConfig,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Reapply `CreationTime` (<Publication date> 00:00:00) from SQLite to all Canon files."""
    with get_connection(config.db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, order_code, era, title, is_accessible,
                       raw_current_filename, current_filename, publication_date
                FROM catalog_items
                ORDER BY timeline_pos ASC, id ASC
                """
            ).fetchall()
        ]

    eligible: list[tuple[dict[str, Any], Path, Any]] = []
    skipped_inaccessible = 0
    skipped_no_date = 0
    missing_on_disk: list[dict[str, Any]] = []

    for row in rows:
        if not row["is_accessible"]:
            skipped_inaccessible += 1
            continue
        pub_date = parse_publication_date(row.get("publication_date"))
        if pub_date is None:
            skipped_no_date += 1
            continue
        filename = row.get("raw_current_filename") or row.get("current_filename")
        if not filename or not row.get("era"):
            missing_on_disk.append({"id": row["id"], "title": row["title"], "reason": "Sin ruta"})
            continue
        file_path = config.canon_dir / row["era"] / filename
        if not file_path.exists():
            missing_on_disk.append(
                {"id": row["id"], "order_code": row["order_code"], "path": str(file_path)}
            )
            continue
        eligible.append((row, file_path, pub_date))

    total = len(eligible)
    updated = 0
    retries_needed = 0
    errors: list[dict[str, Any]] = []

    if progress_cb:
        progress_cb(0, total, f"Iniciando actualización de {total} archivos…")

    for idx, (row, file_path, pub_date) in enumerate(eligible, start=1):
        try:
            attempts = set_creation_time_zero_download(
                file_path,
                pub_date,
                max_retries=MAX_RETRIES,
                retry_delay=RETRY_DELAY_SECONDS,
            )
            updated += 1
            if attempts > 1:
                retries_needed += 1
        except Exception as exc:
            errors.append(
                {
                    "id": row["id"],
                    "order_code": row["order_code"],
                    "path": str(file_path),
                    "error": str(exc),
                }
            )

        if progress_cb and (idx % 25 == 0 or idx == total):
            progress_cb(
                idx,
                total,
                f"Procesados {idx} de {total} archivos (actualizados: {updated}, errores: {len(errors)})",
            )
        time.sleep(COURTESY_PAUSE_SECONDS)

    return {
        "ok": len(errors) == 0,
        "total_eligible": total,
        "updated": updated,
        "retries_needed": retries_needed,
        "skipped_inaccessible": skipped_inaccessible,
        "skipped_no_date": skipped_no_date,
        "missing_on_disk": len(missing_on_disk),
        "errors_count": len(errors),
        "errors": errors[:25],
    }


# ---------------------------------------------------------------------------
# 4. Cascade Reorder (Dry-run Preview + Reverse-Order Safe Execution)
# ---------------------------------------------------------------------------


def _compute_reordered_filename(
    item: dict[str, Any], new_order_code: str
) -> str:
    old_fn = item.get("raw_current_filename") or item.get("current_filename") or ""
    if old_fn and _LEADING_ORDER_RE.match(old_fn):
        return new_order_code + old_fn[4:]
    ext = _effective_extension(item.get("extension"), old_fn)
    return build_expected_filename(new_order_code, item["title"], ext)


def plan_cascade_reorder(
    config: AppConfig,
    item_id: int,
    after_item_id: int | None,
    share_order_with_target: bool = False,
) -> dict[str, Any]:
    """Compute a complete dry-run plan for moving `item_id` behind `after_item_id` (or to start)."""
    if after_item_id is not None and item_id == after_item_id:
        raise CatalogOpError("No puedes mover un material detrás de sí mismo.", 400)

    with get_connection(config.db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM catalog_items ORDER BY timeline_pos ASC, id ASC"
            ).fetchall()
        ]

    by_id = {r["id"]: r for r in rows}
    if item_id not in by_id:
        raise CatalogOpError("El material a mover no existe en el catálogo.", 404)

    moved_item = by_id[item_id]
    target_item: dict[str, Any] | None = None

    if after_item_id is not None:
        if after_item_id not in by_id:
            raise CatalogOpError("El material de destino («Mover detrás de») no existe.", 404)
        target_item = by_id[after_item_id]
        if share_order_with_target:
            if not moved_item["is_accessible"]:
                raise CatalogOpError(
                    "Un material no accesible (XXXX) no puede compartir un número de orden.", 400
                )
            if not target_item["is_accessible"]:
                raise CatalogOpError(
                    "No se puede compartir número de orden con un material no accesible (XXXX).",
                    400,
                )
    else:
        if share_order_with_target:
            raise CatalogOpError(
                "No se puede compartir número de orden al mover al principio del catálogo.", 400
            )

    # Determine new Era for moved item
    if target_item is not None and target_item.get("era"):
        new_moved_era = target_item["era"]
    elif after_item_id is None and rows and rows[0].get("era"):
        new_moved_era = rows[0]["era"]
    else:
        new_moved_era = moved_item["era"]

    # Construct new chronological sequence
    remaining = [r for r in rows if r["id"] != item_id]
    if after_item_id is None:
        insert_idx = 0
    else:
        target_idx = next(i for i, r in enumerate(remaining) if r["id"] == after_item_id)
        insert_idx = target_idx + 1

    new_seq = remaining[:insert_idx] + [moved_item] + remaining[insert_idx:]

    # Recalculate sequential 4-digit orders across entire timeline
    current_order = 0
    prev_acc: dict[str, Any] | None = None

    db_updates: list[dict[str, Any]] = []
    disk_renames: list[dict[str, Any]] = []

    moved_new_order_code = moved_item["order_code"]
    moved_new_timeline_pos = insert_idx + 1

    for pos_idx, item in enumerate(new_seq, start=1):
        is_moved = item["id"] == item_id
        old_era = item["era"]
        new_era = new_moved_era if is_moved else old_era
        old_order_code = item["order_code"]
        old_order_num = item["order_num"]
        old_timeline_pos = item["timeline_pos"]
        old_fn = item.get("raw_current_filename") or item.get("current_filename")

        if not item["is_accessible"]:
            new_order_code = "XXXX"
            new_order_num: int | None = None
        else:
            if prev_acc is None:
                current_order = 1
            elif is_moved and after_item_id is not None and prev_acc["id"] == after_item_id:
                # Directly behind the chosen target: respect explicit checkbox
                if not share_order_with_target:
                    current_order += 1
            elif item["title"].strip().casefold() == prev_acc["title"].strip().casefold():
                # Consecutive identical titles ALWAYS share the same order number
                pass
            else:
                current_order += 1

            new_order_num = current_order
            new_order_code = str(new_order_num).zfill(4)
            prev_acc = item

        if is_moved:
            moved_new_order_code = new_order_code
            moved_new_timeline_pos = pos_idx

        order_changed = old_order_code != new_order_code
        era_changed = old_era != new_era
        pos_changed = old_timeline_pos != pos_idx

        new_fn = old_fn
        if item["is_accessible"] and (order_changed or era_changed):
            new_fn = _compute_reordered_filename(item, new_order_code)
            src_path = _ensure_within_canon(config, config.canon_dir / old_era / (old_fn or ""))
            dst_path = _ensure_within_canon(config, config.canon_dir / new_era / new_fn)
            if str(src_path) != str(dst_path):
                disk_renames.append(
                    {
                        "id": item["id"],
                        "title": item["title"],
                        "old_order_code": old_order_code,
                        "new_order_code": new_order_code,
                        "old_order_num": old_order_num or 0,
                        "new_order_num": new_order_num or 0,
                        "old_era": old_era,
                        "new_era": new_era,
                        "old_filename": old_fn,
                        "new_filename": new_fn,
                        "src_path": str(src_path),
                        "dst_path": str(dst_path),
                    }
                )

        if pos_changed or order_changed or era_changed:
            expected_fn = (
                build_expected_filename(new_order_code, item["title"], item.get("extension"))
                if item["is_accessible"]
                else None
            )
            db_updates.append(
                {
                    "id": item["id"],
                    "timeline_pos": pos_idx,
                    "era": new_era,
                    "order_code": new_order_code,
                    "order_num": new_order_num,
                    "filename": new_fn if item["is_accessible"] else None,
                    "expected_filename": expected_fn,
                }
            )

    # Sort disk renames STRICTLY in REVERSE order (highest order number down to lowest)
    disk_renames.sort(
        key=lambda r: (max(r["new_order_num"], r["old_order_num"]), r["old_order_num"], r["id"]),
        reverse=True,
    )

    # Pre-flight validation on disk (metadata-only Path.exists(), zero file reads)
    missing_sources: list[str] = []
    orphan_collisions: list[str] = []
    batch_src_norm = {r["src_path"].casefold() for r in disk_renames}

    for r in disk_renames:
        src = Path(r["src_path"])
        dst = Path(r["dst_path"])
        if not src.exists():
            missing_sources.append(r["src_path"])
        if dst.exists() and r["dst_path"].casefold() not in batch_src_norm:
            orphan_collisions.append(r["dst_path"])

    return {
        "item": {
            "id": moved_item["id"],
            "title": moved_item["title"],
            "old_order_code": moved_item["order_code"],
            "new_order_code": moved_new_order_code,
            "old_era": moved_item["era"],
            "new_era": new_moved_era,
            "old_timeline_pos": moved_item["timeline_pos"],
            "new_timeline_pos": moved_new_timeline_pos,
            "era_changed": moved_item["era"] != new_moved_era,
        },
        "target": (
            {
                "id": target_item["id"],
                "order_code": target_item["order_code"],
                "title": target_item["title"],
                "era": target_item["era"],
            }
            if target_item
            else None
        ),
        "share_order_with_target": share_order_with_target,
        "db_updates_count": len(db_updates),
        "disk_renames_count": len(disk_renames),
        "has_changes": bool(db_updates or disk_renames),
        "can_execute": len(missing_sources) == 0 and len(orphan_collisions) == 0,
        "missing_sources": missing_sources[:20],
        "orphan_collisions": orphan_collisions[:20],
        "preview_first": disk_renames[:5],
        "preview_last": disk_renames[-5:] if len(disk_renames) > 5 else [],
        "_db_updates": db_updates,
        "_disk_renames": disk_renames,
    }


def execute_cascade_reorder(
    config: AppConfig,
    item_id: int,
    after_item_id: int | None,
    share_order_with_target: bool = False,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Execute cascade reorder: reverse-order collision-safe disk renames + atomic SQLite update + backup."""
    plan = plan_cascade_reorder(
        config,
        item_id=item_id,
        after_item_id=after_item_id,
        share_order_with_target=share_order_with_target,
    )

    if not plan["has_changes"]:
        return {
            "ok": True,
            "message": "El material ya está en esa posición; no fue necesario ningún cambio.",
            "renamed_files": 0,
            "db_updates": 0,
            "item": plan["item"],
            "backup_path": None,
        }

    if plan["missing_sources"]:
        raise CatalogOpError(
            f"Faltan {len(plan['missing_sources'])} archivo(s) en disco antes de renombrar "
            f"(ej. {plan['missing_sources'][0]}). Operación cancelada sin cambios.",
            409,
        )

    if plan["orphan_collisions"]:
        raise CatalogOpError(
            f"Colisión con archivo existente no gestionado en disco "
            f"(ej. {plan['orphan_collisions'][0]}). Operación cancelada sin cambios.",
            409,
        )

    disk_renames: list[dict[str, Any]] = plan["_disk_renames"]
    db_updates: list[dict[str, Any]] = plan["_db_updates"]
    total = len(disk_renames)

    if progress_cb:
        progress_cb(0, total, f"Preparando renombrado en orden inverso de {total} archivo(s)…")

    # Track current live path of every item in the batch so collision evasion updates smoothly
    live_src_by_id: dict[int, Path] = {r["id"]: Path(r["src_path"]) for r in disk_renames}
    live_id_by_path: dict[str, int] = {r["src_path"].casefold(): r["id"] for r in disk_renames}

    renamed_count = 0
    retries_needed = 0
    temp_moves = 0

    for idx, entry in enumerate(disk_renames, start=1):
        entry_id = entry["id"]
        cur_src = live_src_by_id[entry_id]
        dst = Path(entry["dst_path"])

        if str(cur_src) != str(dst):
            is_case_only = (
                cur_src.parent.resolve() == dst.parent.resolve()
                and cur_src.name.casefold() == dst.name.casefold()
            )
            # If another batch file currently occupies `dst`, park it safely at a temp path
            if not is_case_only and dst.exists():
                occupant_id = live_id_by_path.get(str(dst).casefold())
                if occupant_id is None:
                    raise CatalogOpError(
                        f"Colisión inesperada en disco con {dst}.", 409
                    )
                tmp_path = dst.parent / f".__sw_reorder_{uuid.uuid4().hex[:8]}_{dst.name}"
                attempts = rename_file_safe(
                    dst,
                    tmp_path,
                    max_retries=MAX_RETRIES,
                    retry_delay=RETRY_DELAY_SECONDS,
                )
                if attempts > 1:
                    retries_needed += 1
                temp_moves += 1
                del live_id_by_path[str(dst).casefold()]
                live_src_by_id[occupant_id] = tmp_path
                live_id_by_path[str(tmp_path).casefold()] = occupant_id

            attempts = rename_file_safe(
                cur_src,
                dst,
                max_retries=MAX_RETRIES,
                retry_delay=RETRY_DELAY_SECONDS,
            )
            if attempts > 1:
                retries_needed += 1
            live_id_by_path.pop(str(cur_src).casefold(), None)
            live_src_by_id[entry_id] = dst
            live_id_by_path[str(dst).casefold()] = entry_id
            renamed_count += 1

        if progress_cb and (idx % 10 == 0 or idx == total or total <= 20):
            progress_cb(
                idx,
                total,
                f"Renombrando en orden inverso: {idx} / {total} ({entry['old_order_code']} → {entry['new_order_code']})",
            )

        if total > 1:
            time.sleep(COURTESY_PAUSE_SECONDS)

    # Atomic SQLite update
    now = _now_utc_iso()
    with get_connection(config.db_path) as conn:
        for upd in db_updates:
            conn.execute(
                """
                UPDATE catalog_items
                SET timeline_pos = ?,
                    era = ?,
                    order_code = ?,
                    order_num = ?,
                    current_filename = COALESCE(?, current_filename),
                    raw_current_filename = COALESCE(?, raw_current_filename),
                    disk_filename = COALESCE(?, disk_filename),
                    expected_filename = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    upd["timeline_pos"],
                    upd["era"],
                    upd["order_code"],
                    upd["order_num"],
                    upd["filename"],
                    upd["filename"],
                    upd["filename"],
                    upd["expected_filename"],
                    now,
                    upd["id"],
                ),
            )
        conn.commit()

    backup_path = _safe_backup(
        config,
        reason=f"reorder:{item_id}->{plan['item']['new_order_code']}",
    )

    return {
        "ok": True,
        "message": (
            f"Reordenación completada: {renamed_count} archivo(s) renombrados en orden inverso "
            f"y {len(db_updates)} registro(s) actualizados."
        ),
        "renamed_files": renamed_count,
        "temp_evasion_moves": temp_moves,
        "retries_needed": retries_needed,
        "db_updates": len(db_updates),
        "item": plan["item"],
        "backup_path": backup_path,
    }


# ---------------------------------------------------------------------------
# 5. Inbox Ingest (`Canon\Entrada` -> Cascade Rename + Move + CreationTime + SQLite)
# ---------------------------------------------------------------------------


def _resolve_entrada_file(config: AppConfig, filename: str) -> Path:
    if not filename or Path(filename).name != filename:
        raise CatalogOpError("Nombre de archivo de entrada inválido.", 400)
    entrada_root = config.entrada_dir.resolve()
    file_path = (config.entrada_dir / filename).resolve()
    try:
        file_path.relative_to(entrada_root)
    except ValueError as exc:
        raise CatalogOpError("El archivo debe estar dentro de Canon\\Entrada.", 400) from exc
    if not file_path.exists() or not file_path.is_file():
        raise CatalogOpError(f"No se encontró el archivo en Canon\\Entrada: {filename}", 404)
    return file_path


def _parse_year_input(mode: str, year_value: int | None) -> tuple[str, float | None, str]:
    mode_norm = (mode or "").strip().upper()
    if mode_norm not in ("BBY", "ABY", "UNKNOWN"):
        raise CatalogOpError("Modo de año cronológico inválido (usa BBY, ABY o UNKNOWN).", 400)
    if mode_norm == "UNKNOWN":
        return ".", None, "-"
    if year_value is None or year_value < 0:
        raise CatalogOpError("Indica un año entero mayor o igual que 0 (sin signo negativo).", 400)
    if year_value == 0:
        return "0", 0.0, "0 BBY/ABY"
    if mode_norm == "BBY":
        return str(-year_value), float(-year_value), f"{year_value} BBY"
    return str(year_value), float(year_value), f"{year_value} ABY"


def plan_inbox_ingest(
    config: AppConfig,
    *,
    source_filename: str,
    title: str,
    item_type: str,
    era: str,
    source: str | None = None,
    wookieepedia_url: str | None = None,
    publication_date: str | None = None,
    year_mode: str = "UNKNOWN",
    year_value: int | None = None,
    after_item_id: int | None = None,
    share_order_with_target: bool = False,
) -> dict[str, Any]:
    """Dry-run plan for ingesting a new file from `Canon\\Entrada` into the catalog."""
    inbox_path = _resolve_entrada_file(config, source_filename)

    cleaned_title = clean_text(title)
    if not cleaned_title:
        raise CatalogOpError("El título definitivo no puede estar vacío.", 400)

    cleaned_type = clean_text(item_type)
    if not cleaned_type:
        raise CatalogOpError("Debes seleccionar un tipo de material.", 400)

    cleaned_era = clean_text(era)
    if cleaned_era not in config.eras:
        raise CatalogOpError(
            f"Era inválida «{cleaned_era}». Debe ser una de las 4 carpetas configuradas.", 400
        )
    era_dir = config.canon_dir / cleaned_era
    if not era_dir.exists() or not era_dir.is_dir():
        raise CatalogOpError(f"No existe la carpeta de Era en disco: {era_dir}", 404)

    cleaned_source_raw = clean_text(source) if source is not None else ""
    cleaned_source = (
        cleaned_source_raw if cleaned_source_raw and cleaned_source_raw != "." else None
    )

    cleaned_url_raw = clean_text(wookieepedia_url) if wookieepedia_url is not None else ""
    cleaned_url: str | None = None
    if cleaned_url_raw:
        if not (cleaned_url_raw.startswith("http://") or cleaned_url_raw.startswith("https://")):
            raise CatalogOpError(
                "El enlace de Wookieepedia debe empezar por http:// o https://.", 400
            )
        cleaned_url = cleaned_url_raw

    cleaned_pub_raw = clean_text(publication_date) if publication_date is not None else ""
    cleaned_pub = cleaned_pub_raw if cleaned_pub_raw and cleaned_pub_raw != "." else None
    parsed_pub_date = parse_publication_date(cleaned_pub)

    year_str, year_num, year_display = _parse_year_input(year_mode, year_value)

    ext = inbox_path.suffix.lstrip(".").lower() or None

    with get_connection(config.db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM catalog_items ORDER BY timeline_pos ASC, id ASC"
            ).fetchall()
        ]

    by_id = {r["id"]: r for r in rows}
    target_item: dict[str, Any] | None = None
    if after_item_id is not None:
        if after_item_id not in by_id:
            raise CatalogOpError(
                "El material de destino («Insertar después de») no existe en SQLite.", 404
            )
        target_item = by_id[after_item_id]
        if share_order_with_target and not target_item["is_accessible"]:
            raise CatalogOpError(
                "No se puede compartir número de orden con un material no accesible (XXXX).", 400
            )
        insert_idx = next(i for i, r in enumerate(rows) if r["id"] == after_item_id) + 1
    else:
        if share_order_with_target:
            raise CatalogOpError(
                "No se puede compartir número de orden al insertar al principio del catálogo.", 400
            )
        insert_idx = 0

    NEW_SENTINEL_ID = -1
    virtual_new = {
        "id": NEW_SENTINEL_ID,
        "is_accessible": 1,
        "title": cleaned_title,
        "era": cleaned_era,
        "item_type": cleaned_type,
        "extension": ext,
        "order_code": "",
        "order_num": None,
        "timeline_pos": insert_idx + 1,
        "raw_current_filename": source_filename,
    }

    new_seq = rows[:insert_idx] + [virtual_new] + rows[insert_idx:]

    current_order = 0
    prev_acc: dict[str, Any] | None = None

    db_updates: list[dict[str, Any]] = []
    disk_renames: list[dict[str, Any]] = []
    assigned_order_code = "0001"
    assigned_order_num = 1
    assigned_timeline_pos = insert_idx + 1
    after_neighbor: dict[str, Any] | None = None

    for pos_idx, item in enumerate(new_seq, start=1):
        is_new = item["id"] == NEW_SENTINEL_ID
        if not item["is_accessible"]:
            new_order_code = "XXXX"
            new_order_num: int | None = None
        else:
            if prev_acc is None:
                current_order = 1
            elif is_new and after_item_id is not None and prev_acc["id"] == after_item_id:
                if not share_order_with_target:
                    current_order += 1
            elif item["title"].strip().casefold() == prev_acc["title"].strip().casefold():
                # Preserve consecutive identical-title pairs (e.g. novel + audiobook)
                pass
            else:
                current_order += 1

            new_order_num = current_order
            new_order_code = str(new_order_num).zfill(4)
            prev_acc = item

        if is_new:
            assigned_order_code = new_order_code
            assigned_order_num = new_order_num or 1
            assigned_timeline_pos = pos_idx
            continue

        if pos_idx == assigned_timeline_pos + 1:
            after_neighbor = {
                "id": item["id"],
                "old_order_code": item["order_code"],
                "new_order_code": new_order_code,
                "title": item["title"],
                "era": item["era"],
                "is_accessible": bool(item["is_accessible"]),
            }

        old_order_code = item["order_code"]
        old_order_num = item["order_num"]
        old_timeline_pos = item["timeline_pos"]
        old_era = item["era"]
        old_fn = item.get("raw_current_filename") or item.get("current_filename")

        order_changed = old_order_code != new_order_code
        pos_changed = old_timeline_pos != pos_idx

        new_fn = old_fn
        if item["is_accessible"] and order_changed:
            new_fn = _compute_reordered_filename(item, new_order_code)
            src_path = _ensure_within_canon(config, config.canon_dir / old_era / (old_fn or ""))
            dst_path = _ensure_within_canon(config, config.canon_dir / old_era / new_fn)
            if str(src_path) != str(dst_path):
                disk_renames.append(
                    {
                        "id": item["id"],
                        "title": item["title"],
                        "old_order_code": old_order_code,
                        "new_order_code": new_order_code,
                        "old_order_num": old_order_num or 0,
                        "new_order_num": new_order_num or 0,
                        "old_era": old_era,
                        "new_era": old_era,
                        "old_filename": old_fn,
                        "new_filename": new_fn,
                        "src_path": str(src_path),
                        "dst_path": str(dst_path),
                    }
                )

        if pos_changed or order_changed:
            expected_fn = (
                build_expected_filename(new_order_code, item["title"], item.get("extension"))
                if item["is_accessible"]
                else None
            )
            db_updates.append(
                {
                    "id": item["id"],
                    "timeline_pos": pos_idx,
                    "order_code": new_order_code,
                    "order_num": new_order_num,
                    "filename": new_fn if item["is_accessible"] else None,
                    "expected_filename": expected_fn,
                }
            )

    # Sort cascade renames STRICTLY in REVERSE order (highest order number down to lowest)
    disk_renames.sort(
        key=lambda r: (max(r["new_order_num"], r["old_order_num"]), r["old_order_num"], r["id"]),
        reverse=True,
    )

    new_filename = build_expected_filename(assigned_order_code, cleaned_title, ext)
    new_dst_path = _ensure_within_canon(config, era_dir / new_filename)

    # Pre-flight validation (metadata-only Path.exists(), zero file reads)
    missing_sources: list[str] = []
    orphan_collisions: list[str] = []
    batch_src_norm = {r["src_path"].casefold() for r in disk_renames}

    for r in disk_renames:
        src = Path(r["src_path"])
        dst = Path(r["dst_path"])
        if not src.exists():
            missing_sources.append(r["src_path"])
        if dst.exists() and r["dst_path"].casefold() not in batch_src_norm:
            orphan_collisions.append(r["dst_path"])

    # Also ensure destination of the new file does not collide with an unmanaged file
    if new_dst_path.exists() and str(new_dst_path).casefold() not in batch_src_norm:
        orphan_collisions.append(str(new_dst_path))

    return {
        "source_filename": source_filename,
        "inbox_path": str(inbox_path),
        "extension": ext,
        "new_item": {
            "title": cleaned_title,
            "item_type": cleaned_type,
            "era": cleaned_era,
            "source": cleaned_source,
            "wookieepedia_url": cleaned_url,
            "publication_date": cleaned_pub,
            "creation_time_will_apply": parsed_pub_date is not None,
            "applied_creation_time": (
                f"{parsed_pub_date.isoformat()} 00:00:00" if parsed_pub_date else None
            ),
            "chronological_year": year_str,
            "chronological_year_num": year_num,
            "year_display": year_display,
            "order_code": assigned_order_code,
            "order_num": assigned_order_num,
            "timeline_pos": assigned_timeline_pos,
            "new_filename": new_filename,
            "destination_path": str(new_dst_path),
        },
        "before_item": (
            {
                "id": target_item["id"],
                "order_code": target_item["order_code"],
                "title": target_item["title"],
                "era": target_item["era"],
                "is_accessible": bool(target_item["is_accessible"]),
            }
            if target_item
            else None
        ),
        "after_item": after_neighbor,
        "share_order_with_target": share_order_with_target,
        "disk_renames_count": len(disk_renames),
        "db_updates_count": len(db_updates),
        "can_execute": len(missing_sources) == 0 and len(orphan_collisions) == 0,
        "missing_sources": missing_sources[:20],
        "orphan_collisions": orphan_collisions[:20],
        "preview_first": disk_renames[:5],
        "preview_last": disk_renames[-5:] if len(disk_renames) > 5 else [],
        "_db_updates": db_updates,
        "_disk_renames": disk_renames,
        "_parsed_pub_date": parsed_pub_date,
    }


def execute_inbox_ingest(
    config: AppConfig,
    *,
    source_filename: str,
    title: str,
    item_type: str,
    era: str,
    source: str | None = None,
    wookieepedia_url: str | None = None,
    publication_date: str | None = None,
    year_mode: str = "UNKNOWN",
    year_value: int | None = None,
    after_item_id: int | None = None,
    share_order_with_target: bool = False,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Ingest a file from `Canon\\Entrada`: reverse cascade rename -> move -> CreationTime -> SQLite -> backup."""
    plan = plan_inbox_ingest(
        config,
        source_filename=source_filename,
        title=title,
        item_type=item_type,
        era=era,
        source=source,
        wookieepedia_url=wookieepedia_url,
        publication_date=publication_date,
        year_mode=year_mode,
        year_value=year_value,
        after_item_id=after_item_id,
        share_order_with_target=share_order_with_target,
    )

    if plan["missing_sources"]:
        raise CatalogOpError(
            f"Faltan {len(plan['missing_sources'])} archivo(s) en disco antes de renombrar "
            f"(ej. {plan['missing_sources'][0]}). Operación cancelada sin cambios.",
            409,
        )

    if plan["orphan_collisions"]:
        raise CatalogOpError(
            f"Colisión con archivo existente en disco "
            f"(ej. {plan['orphan_collisions'][0]}). Operación cancelada sin cambios.",
            409,
        )

    disk_renames: list[dict[str, Any]] = plan["_disk_renames"]
    db_updates: list[dict[str, Any]] = plan["_db_updates"]
    parsed_pub_date = plan["_parsed_pub_date"]
    new_item = plan["new_item"]

    # Total progress steps = existing cascade renames + 1 (moving & cataloging new file)
    total_steps = len(disk_renames) + 1
    if progress_cb:
        progress_cb(
            0,
            total_steps,
            f"Renombrando en orden inverso {len(disk_renames)} archivo(s) afectado(s)…",
        )

    live_src_by_id: dict[int, Path] = {r["id"]: Path(r["src_path"]) for r in disk_renames}
    live_id_by_path: dict[str, int] = {r["src_path"].casefold(): r["id"] for r in disk_renames}

    renamed_count = 0
    retries_needed = 0

    for idx, entry in enumerate(disk_renames, start=1):
        entry_id = entry["id"]
        cur_src = live_src_by_id[entry_id]
        dst = Path(entry["dst_path"])

        if str(cur_src) != str(dst):
            is_case_only = (
                cur_src.parent.resolve() == dst.parent.resolve()
                and cur_src.name.casefold() == dst.name.casefold()
            )
            if not is_case_only and dst.exists():
                occupant_id = live_id_by_path.get(str(dst).casefold())
                if occupant_id is None:
                    raise CatalogOpError(f"Colisión inesperada en disco con {dst}.", 409)
                tmp_path = dst.parent / f".__sw_ingest_{uuid.uuid4().hex[:8]}_{dst.name}"
                attempts = rename_file_safe(
                    dst, tmp_path, max_retries=MAX_RETRIES, retry_delay=RETRY_DELAY_SECONDS
                )
                if attempts > 1:
                    retries_needed += 1
                del live_id_by_path[str(dst).casefold()]
                live_src_by_id[occupant_id] = tmp_path
                live_id_by_path[str(tmp_path).casefold()] = occupant_id

            attempts = rename_file_safe(
                cur_src, dst, max_retries=MAX_RETRIES, retry_delay=RETRY_DELAY_SECONDS
            )
            if attempts > 1:
                retries_needed += 1
            live_id_by_path.pop(str(cur_src).casefold(), None)
            live_src_by_id[entry_id] = dst
            live_id_by_path[str(dst).casefold()] = entry_id
            renamed_count += 1

        if progress_cb and (idx % 10 == 0 or idx == len(disk_renames) or len(disk_renames) <= 20):
            progress_cb(
                idx,
                total_steps,
                f"Renombrando en orden inverso: {idx} / {len(disk_renames)} ({entry['old_order_code']} → {entry['new_order_code']})",
            )

        if len(disk_renames) > 0:
            time.sleep(COURTESY_PAUSE_SECONDS)

    # Move & rename new file from Canon\Entrada into Canon\<Era>\<new_filename>
    inbox_path = Path(plan["inbox_path"])
    new_dst_path = Path(new_item["destination_path"])

    if progress_cb:
        progress_cb(
            len(disk_renames),
            total_steps,
            f"Moviendo nuevo archivo a {new_item['era']} como {new_item['new_filename']}…",
        )

    attempts = rename_file_safe(
        inbox_path,
        new_dst_path,
        max_retries=MAX_RETRIES,
        retry_delay=RETRY_DELAY_SECONDS,
    )
    if attempts > 1:
        retries_needed += 1

    # Apply CreationTime (00:00:00) via ctypes Zero-Download if exact YYYY-MM-DD date provided
    creation_time_applied = False
    if parsed_pub_date is not None:
        attempts_ct = set_creation_time_zero_download(
            new_dst_path,
            parsed_pub_date,
            max_retries=MAX_RETRIES,
            retry_delay=RETRY_DELAY_SECONDS,
        )
        if attempts_ct > 1:
            retries_needed += 1
        creation_time_applied = True

    # Atomic SQLite transaction: shift existing rows + INSERT new item
    now = _now_utc_iso()
    forbidden_chars = find_forbidden_windows_chars(new_item["title"])

    with get_connection(config.db_path) as conn:
        for upd in db_updates:
            conn.execute(
                """
                UPDATE catalog_items
                SET timeline_pos = ?,
                    order_code = ?,
                    order_num = ?,
                    current_filename = COALESCE(?, current_filename),
                    raw_current_filename = COALESCE(?, raw_current_filename),
                    disk_filename = COALESCE(?, disk_filename),
                    expected_filename = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    upd["timeline_pos"],
                    upd["order_code"],
                    upd["order_num"],
                    upd["filename"],
                    upd["filename"],
                    upd["filename"],
                    upd["expected_filename"],
                    now,
                    upd["id"],
                ),
            )

        next_excel_row = conn.execute(
            "SELECT COALESCE(MAX(excel_row), 1) + 1 FROM catalog_items"
        ).fetchone()[0]

        cur = conn.execute(
            """
            INSERT INTO catalog_items (
                excel_row, chronological_year, chronological_year_num,
                item_type, era, order_code, order_num, helper_order_e,
                unavailable_flag, is_accessible, title, extension,
                current_filename, raw_current_filename, excel_new_filename,
                expected_filename, source, publication_date, comments,
                author, cover_path, wookieepedia_url, comment_url, read_status,
                disk_match_status, disk_filename, has_forbidden_chars,
                forbidden_chars, had_invisible_spaces, timeline_pos,
                created_at, updated_at
            )
            VALUES (
                ?, ?, ?,
                ?, ?, ?, ?, NULL,
                NULL, 1, ?, ?,
                ?, ?, NULL,
                ?, ?, ?, NULL,
                NULL, NULL, ?, NULL, 'unread',
                'matched_exact', ?, ?,
                ?, 0, ?,
                ?, ?
            )
            """,
            (
                next_excel_row,
                new_item["chronological_year"],
                new_item["chronological_year_num"],
                new_item["item_type"],
                new_item["era"],
                new_item["order_code"],
                new_item["order_num"],
                new_item["title"],
                plan["extension"],
                new_item["new_filename"],
                new_item["new_filename"],
                new_item["new_filename"],
                new_item["source"],
                new_item["publication_date"],
                new_item["wookieepedia_url"],
                new_item["new_filename"],
                int(bool(forbidden_chars)),
                "".join(forbidden_chars) if forbidden_chars else None,
                new_item["timeline_pos"],
                now,
                now,
            ),
        )
        new_item_id = cur.lastrowid
        conn.commit()

    backup_path = _safe_backup(
        config,
        reason=f"ingest:{new_item['order_code']}",
    )

    if progress_cb:
        progress_cb(
            total_steps,
            total_steps,
            f"Material añadido como [{new_item['order_code']}] {new_item['title']}.",
        )

    return {
        "ok": True,
        "id": new_item_id,
        "message": (
            f"Añadido [{new_item['order_code']}] «{new_item['title']}» en {new_item['era']} "
            f"({renamed_count} archivo(s) renombrados en cascada)."
        ),
        "new_item": {**new_item, "id": new_item_id},
        "renamed_files": renamed_count,
        "db_updates": len(db_updates),
        "retries_needed": retries_needed,
        "creation_time_applied": creation_time_applied,
        "backup_path": backup_path,
    }


# ---------------------------------------------------------------------------
# 6. Quick Read/Watched Status Toggle (`read_status`)
# ---------------------------------------------------------------------------


def edit_item_read_status(
    config: AppConfig, item_id: int, read_status: str
) -> dict[str, Any]:
    """Toggle `read_status` ('read' | 'unread') in SQLite + lightweight JSON backup."""
    norm = (read_status or "").strip().lower()
    if norm not in ("read", "unread"):
        raise CatalogOpError("Estado inválido. Usa 'read' o 'unread'.", 400)

    with get_connection(config.db_path) as conn:
        row = conn.execute(
            "SELECT id, title, read_status FROM catalog_items WHERE id = ?", (item_id,)
        ).fetchone()
        if row is None:
            raise CatalogOpError("Registro no encontrado en el catálogo.", 404)

        now = _now_utc_iso()
        conn.execute(
            "UPDATE catalog_items SET read_status = ?, read_status_updated_at = ?, updated_at = ? WHERE id = ?",
            (norm, now, now, item_id),
        )
        conn.commit()

    backup_path = _safe_backup(config, reason=f"read_status:{item_id}:{norm}")
    return {
        "ok": True,
        "id": item_id,
        "title": row["title"],
        "old_read_status": row["read_status"],
        "read_status": norm,
        "read_status_updated_at": now,
        "updated_at": now,
        "backup_path": backup_path,
    }


# ---------------------------------------------------------------------------
# 7. Maintenance: Scan & Cleanup Empty Placeholder `.txt` Files (Zero-Download)
# ---------------------------------------------------------------------------


def _unlink_with_retries(
    path: Path, *, max_retries: int = MAX_RETRIES, retry_delay: float = RETRY_DELAY_SECONDS
) -> int:
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            os.unlink(str(path))
            return attempt
        except (PermissionError, OSError) as exc:
            last_exc = exc
            if attempt < max_retries:
                time.sleep(retry_delay)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def scan_empty_txt_files(config: AppConfig) -> dict[str, Any]:
    """Scan `<data_root>\\Canon\\` for 0-byte `.txt` markers using `os.scandir` + `stat` only.

    CRITICAL: Never opens `.txt` files for reading (Zero-Download). Only 0-byte `.txt` files
    are eligible for cleanup; non-empty `.txt` files are reported separately and never touched.
    """
    canon_exists = config.canon_dir.exists() and config.canon_dir.is_dir()

    # Load all `.txt` candidate rows from SQLite for cross-referencing
    with get_connection(config.db_path) as conn:
        txt_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, order_code, order_num, era, title, item_type, extension,
                       is_accessible, raw_current_filename, current_filename,
                       disk_filename, expected_filename
                FROM catalog_items
                WHERE LOWER(COALESCE(extension, '')) = 'txt'
                   OR LOWER(COALESCE(raw_current_filename, '')) LIKE '%.txt'
                   OR LOWER(COALESCE(current_filename, '')) LIKE '%.txt'
                   OR LOWER(COALESCE(disk_filename, '')) LIKE '%.txt'
                ORDER BY timeline_pos ASC, id ASC
                """
            ).fetchall()
        ]

    # Map (era_norm, filename_norm) -> list of matching DB rows
    db_by_era_file: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in txt_rows:
        era_key = (row.get("era") or "").casefold()
        names = {
            (row.get(col) or "").strip().casefold()
            for col in ("raw_current_filename", "current_filename", "disk_filename", "expected_filename")
            if row.get(col)
        }
        for fname_key in names:
            if fname_key.endswith(".txt"):
                db_by_era_file.setdefault((era_key, fname_key), []).append(row)

    empty_files: list[dict[str, Any]] = []
    non_empty_skipped: list[dict[str, Any]] = []
    matched_db_ids: set[int] = set()
    non_empty_db_ids: set[int] = set()

    if canon_exists:
        scan_dirs: list[tuple[str, Path]] = [("", config.canon_dir)]
        for era in config.eras:
            era_path = config.canon_dir / era
            if era_path.exists() and era_path.is_dir():
                scan_dirs.append((era, era_path))

        for era_label, folder in scan_dirs:
            try:
                with os.scandir(folder) as it:
                    for entry in it:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        if not entry.name.lower().endswith(".txt"):
                            continue
                        try:
                            size_bytes = entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            continue

                        rel_path = f"{era_label}/{entry.name}" if era_label else entry.name
                        db_matches = db_by_era_file.get(
                            (era_label.casefold(), entry.name.casefold()), []
                        )

                        if size_bytes == 0:
                            compact_matches: list[dict[str, Any]] = []
                            seen_ids: set[int] = set()
                            for m in db_matches:
                                if m["id"] in seen_ids:
                                    continue
                                seen_ids.add(m["id"])
                                matched_db_ids.add(m["id"])
                                compact_matches.append(
                                    {
                                        "id": m["id"],
                                        "order_code": m["order_code"],
                                        "order_num": m["order_num"],
                                        "title": m["title"],
                                        "era": m["era"],
                                        "is_accessible": bool(m["is_accessible"]),
                                    }
                                )
                            empty_files.append(
                                {
                                    "rel_path": rel_path,
                                    "era": era_label,
                                    "filename": entry.name,
                                    "size_bytes": 0,
                                    "matched_db_items": compact_matches,
                                }
                            )
                        else:
                            for m in db_matches:
                                non_empty_db_ids.add(m["id"])
                            non_empty_skipped.append(
                                {
                                    "rel_path": rel_path,
                                    "era": era_label,
                                    "filename": entry.name,
                                    "size_bytes": size_bytes,
                                }
                            )
            except OSError:
                continue

    empty_files.sort(key=lambda x: (x["era"].casefold(), x["filename"].casefold()))
    non_empty_skipped.sort(key=lambda x: (x["era"].casefold(), x["filename"].casefold()))

    # DB rows pointing to `.txt` that do not match an existing empty (or non-empty) file on disk
    db_only_placeholders: list[dict[str, Any]] = []
    for row in txt_rows:
        if row["id"] in matched_db_ids or row["id"] in non_empty_db_ids:
            continue
        db_only_placeholders.append(
            {
                "id": row["id"],
                "order_code": row["order_code"],
                "order_num": row["order_num"],
                "title": row["title"],
                "era": row["era"],
                "filename": row.get("raw_current_filename") or row.get("current_filename") or "",
                "is_accessible": bool(row["is_accessible"]),
            }
        )

    return {
        "canon_exists": canon_exists,
        "canon_dir": str(config.canon_dir),
        "empty_files": empty_files,
        "db_only_placeholders": db_only_placeholders,
        "non_empty_skipped": non_empty_skipped,
        "summary": {
            "empty_files_count": len(empty_files),
            "matched_db_count": len(matched_db_ids),
            "db_only_count": len(db_only_placeholders),
            "non_empty_skipped_count": len(non_empty_skipped),
        },
    }


def execute_empty_txt_cleanup(
    config: AppConfig,
    rel_paths: list[str],
    remove_db_item_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Delete explicitly confirmed 0-byte `.txt` files from `Canon\\` and optionally clean DB rows."""
    unique_paths = list(dict.fromkeys(p.strip().replace("\\", "/") for p in rel_paths if p and p.strip()))
    unique_db_ids = list(dict.fromkeys(int(i) for i in (remove_db_item_ids or [])))

    if not unique_paths and not unique_db_ids:
        raise CatalogOpError("No se ha seleccionado ningún archivo ni registro para limpiar.", 400)

    canon_root = config.canon_dir.resolve()
    entrada_root = config.entrada_dir.resolve()

    deleted_files: list[str] = []
    skipped_files: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []

    for rel in unique_paths:
        target = (config.canon_dir / rel).resolve()
        try:
            target.relative_to(canon_root)
        except ValueError:
            skipped_files.append({"rel_path": rel, "reason": "Ruta fuera de Canon"})
            continue

        # Never touch Canon\Entrada
        try:
            target.relative_to(entrada_root)
            skipped_files.append({"rel_path": rel, "reason": "Dentro de Canon\\Entrada (protegida)"})
            continue
        except ValueError:
            pass

        if target.suffix.lower() != ".txt":
            skipped_files.append({"rel_path": rel, "reason": "No es un archivo .txt"})
            continue

        if not target.exists() or not target.is_file():
            skipped_files.append({"rel_path": rel, "reason": "Ya no existe en disco"})
            continue

        try:
            size_bytes = target.stat().st_size
        except OSError as exc:
            errors.append({"rel_path": rel, "error": str(exc)})
            continue

        if size_bytes != 0:
            skipped_files.append(
                {"rel_path": rel, "reason": f"Archivo no vacío ({size_bytes} bytes); protegido"}
            )
            continue

        try:
            _unlink_with_retries(target)
            deleted_files.append(rel)
            if len(unique_paths) > 1:
                time.sleep(COURTESY_PAUSE_SECONDS)
        except OSError as exc:
            errors.append({"rel_path": rel, "error": str(exc)})

    deleted_db_ids: list[int] = []
    if unique_db_ids:
        with get_connection(config.db_path) as conn:
            placeholders = ",".join("?" for _ in unique_db_ids)
            rows = conn.execute(
                f"""
                SELECT id, extension, raw_current_filename, current_filename, disk_filename
                FROM catalog_items
                WHERE id IN ({placeholders})
                """,
                unique_db_ids,
            ).fetchall()

            verified_ids: list[int] = []
            for r in rows:
                ext = (r["extension"] or "").strip().lower()
                any_txt_name = any(
                    (r[c] or "").strip().lower().endswith(".txt")
                    for c in ("raw_current_filename", "current_filename", "disk_filename")
                )
                if ext == "txt" or any_txt_name:
                    verified_ids.append(int(r["id"]))

            if verified_ids:
                del_ph = ",".join("?" for _ in verified_ids)
                conn.execute(f"DELETE FROM catalog_items WHERE id IN ({del_ph})", verified_ids)
                conn.commit()
                deleted_db_ids = verified_ids

    backup_path: str | None = None
    if deleted_db_ids:
        backup_path = _safe_backup(config, reason=f"cleanup_txt_db:{len(deleted_db_ids)}")

    return {
        "ok": len(errors) == 0,
        "deleted_files_count": len(deleted_files),
        "deleted_files": deleted_files,
        "deleted_db_count": len(deleted_db_ids),
        "deleted_db_ids": deleted_db_ids,
        "skipped_files": skipped_files,
        "errors": errors,
        "backup_path": backup_path,
    }


# ---------------------------------------------------------------------------
# 8. Consolidated Block Cascade Reorder (for Timeline Paso 2 Assisted Reorder)
# ---------------------------------------------------------------------------


def plan_block_cascade_reorder(
    config: AppConfig,
    item_ids: list[int],
    after_item_id: int | None,
) -> dict[str, Any]:
    """Compute a dry-run cascade reorder plan moving 1 or more linked catalog items as a single block
    (e.g. a single work, Novel + Audiobook pair, or multi-part `01` + `02` Insider story)."""
    unique_ids = list(dict.fromkeys(int(i) for i in item_ids))
    if not unique_ids:
        raise CatalogOpError("No se ha indicado ningún registro para reordenar.", 400)
    if after_item_id is not None and int(after_item_id) in unique_ids:
        raise CatalogOpError("No puedes mover un bloque detrás de uno de sus propios elementos.", 400)

    with get_connection(config.db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM catalog_items ORDER BY timeline_pos ASC, id ASC"
            ).fetchall()
        ]

    by_id = {int(r["id"]): r for r in rows}
    missing_ids = [i for i in unique_ids if i not in by_id]
    if missing_ids:
        raise CatalogOpError(f"Registro(s) no encontrados en el catálogo: {missing_ids}", 404)

    target_item: dict[str, Any] | None = None
    if after_item_id is not None:
        if int(after_item_id) not in by_id:
            raise CatalogOpError("El material de destino («Mover detrás de») no existe.", 404)
        target_item = by_id[int(after_item_id)]

    # Preserve relative order of moved items according to current catalog timeline_pos
    moved_set = set(unique_ids)
    moved_items = [r for r in rows if int(r["id"]) in moved_set]
    remaining = [r for r in rows if int(r["id"]) not in moved_set]

    if target_item is not None and target_item.get("era"):
        new_moved_era = target_item["era"]
    elif after_item_id is None and remaining and remaining[0].get("era"):
        new_moved_era = remaining[0]["era"]
    else:
        new_moved_era = moved_items[0]["era"]

    if after_item_id is None:
        insert_idx = 0
    else:
        target_idx = next(i for i, r in enumerate(remaining) if int(r["id"]) == int(after_item_id))
        insert_idx = target_idx + 1

    new_seq = remaining[:insert_idx] + moved_items + remaining[insert_idx:]

    current_order = 0
    prev_acc: dict[str, Any] | None = None
    db_updates: list[dict[str, Any]] = []
    disk_renames: list[dict[str, Any]] = []
    moved_summary: list[dict[str, Any]] = []

    for pos_idx, item in enumerate(new_seq, start=1):
        iid = int(item["id"])
        is_moved = iid in moved_set
        old_era = item["era"]
        new_era = new_moved_era if is_moved else old_era
        old_order_code = item["order_code"]
        old_order_num = item["order_num"]
        old_timeline_pos = item["timeline_pos"]
        old_fn = item.get("raw_current_filename") or item.get("current_filename")

        if not item["is_accessible"]:
            new_order_code = "XXXX"
            new_order_num: int | None = None
        else:
            if prev_acc is None:
                current_order = 1
            elif item["title"].strip().casefold() == prev_acc["title"].strip().casefold():
                # Consecutive identical titles (e.g. Novel + Audiobook) share order number
                pass
            else:
                current_order += 1
            new_order_num = current_order
            new_order_code = str(new_order_num).zfill(4)
            prev_acc = item

        if is_moved:
            moved_summary.append(
                {
                    "id": iid,
                    "title": item["title"],
                    "item_type": item.get("item_type") or "",
                    "old_order_code": old_order_code,
                    "new_order_code": new_order_code,
                    "old_era": old_era,
                    "new_era": new_era,
                    "era_changed": old_era != new_era,
                }
            )

        order_changed = old_order_code != new_order_code
        era_changed = old_era != new_era
        pos_changed = old_timeline_pos != pos_idx

        new_fn = old_fn
        if item["is_accessible"] and (order_changed or era_changed):
            new_fn = _compute_reordered_filename(item, new_order_code)
            src_path = _ensure_within_canon(config, config.canon_dir / old_era / (old_fn or ""))
            dst_path = _ensure_within_canon(config, config.canon_dir / new_era / new_fn)
            if str(src_path) != str(dst_path):
                disk_renames.append(
                    {
                        "id": iid,
                        "title": item["title"],
                        "old_order_code": old_order_code,
                        "new_order_code": new_order_code,
                        "old_order_num": old_order_num or 0,
                        "new_order_num": new_order_num or 0,
                        "old_era": old_era,
                        "new_era": new_era,
                        "old_filename": old_fn,
                        "new_filename": new_fn,
                        "src_path": str(src_path),
                        "dst_path": str(dst_path),
                    }
                )

        if pos_changed or order_changed or era_changed:
            expected_fn = (
                build_expected_filename(new_order_code, item["title"], item.get("extension"))
                if item["is_accessible"]
                else None
            )
            db_updates.append(
                {
                    "id": iid,
                    "timeline_pos": pos_idx,
                    "era": new_era,
                    "order_code": new_order_code,
                    "order_num": new_order_num,
                    "filename": new_fn if item["is_accessible"] else None,
                    "expected_filename": expected_fn,
                }
            )

    # Sort disk renames STRICTLY in REVERSE order (highest order number down to lowest)
    disk_renames.sort(
        key=lambda r: (max(r["new_order_num"], r["old_order_num"]), r["old_order_num"], r["id"]),
        reverse=True,
    )

    missing_sources: list[str] = []
    orphan_collisions: list[str] = []
    batch_src_norm = {r["src_path"].casefold() for r in disk_renames}

    for r in disk_renames:
        src = Path(r["src_path"])
        dst = Path(r["dst_path"])
        if not src.exists():
            missing_sources.append(r["src_path"])
        if dst.exists() and r["dst_path"].casefold() not in batch_src_norm:
            orphan_collisions.append(r["dst_path"])

    return {
        "moved_items": moved_summary,
        "target": (
            {
                "id": int(target_item["id"]),
                "order_code": target_item["order_code"],
                "title": target_item["title"],
                "era": target_item["era"],
            }
            if target_item
            else None
        ),
        "era_changed": any(m["era_changed"] for m in moved_summary),
        "db_updates_count": len(db_updates),
        "disk_renames_count": len(disk_renames),
        "has_changes": bool(db_updates or disk_renames),
        "can_execute": len(missing_sources) == 0 and len(orphan_collisions) == 0,
        "missing_sources": missing_sources[:20],
        "orphan_collisions": orphan_collisions[:20],
        "preview_first": disk_renames[:6],
        "preview_last": disk_renames[-6:] if len(disk_renames) > 6 else [],
        "_db_updates": db_updates,
        "_disk_renames": disk_renames,
    }


def execute_block_cascade_reorder(
    config: AppConfig,
    item_ids: list[int],
    after_item_id: int | None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Execute consolidated block cascade reorder (reverse order, retries, 0.03s pause, SQLite + JSON backup)."""
    plan = plan_block_cascade_reorder(config, item_ids=item_ids, after_item_id=after_item_id)

    if not plan["has_changes"]:
        return {
            "ok": True,
            "message": "El bloque ya está en esa posición; no fue necesario ningún cambio.",
            "renamed_files": 0,
            "db_updates": 0,
            "moved_items": plan["moved_items"],
            "backup_path": None,
        }

    if plan["missing_sources"]:
        raise CatalogOpError(
            f"Faltan {len(plan['missing_sources'])} archivo(s) en disco antes de renombrar "
            f"(ej. {plan['missing_sources'][0]}). Operación cancelada sin cambios.",
            409,
        )
    if plan["orphan_collisions"]:
        raise CatalogOpError(
            f"Colisión con archivo existente no gestionado en disco "
            f"(ej. {plan['orphan_collisions'][0]}). Operación cancelada sin cambios.",
            409,
        )

    disk_renames: list[dict[str, Any]] = plan["_disk_renames"]
    db_updates: list[dict[str, Any]] = plan["_db_updates"]
    total = len(disk_renames)

    if progress_cb:
        progress_cb(0, total, f"Iniciando reordenación en orden inverso de {total} archivo(s)…")

    live_src_by_id: dict[int, Path] = {r["id"]: Path(r["src_path"]) for r in disk_renames}
    live_id_by_path: dict[str, int] = {r["src_path"].casefold(): r["id"] for r in disk_renames}

    renamed_count = 0
    retries_needed = 0
    temp_moves = 0

    for idx, entry in enumerate(disk_renames, start=1):
        entry_id = entry["id"]
        cur_src = live_src_by_id[entry_id]
        dst = Path(entry["dst_path"])

        if str(cur_src) != str(dst):
            is_case_only = (
                cur_src.parent.resolve() == dst.parent.resolve()
                and cur_src.name.casefold() == dst.name.casefold()
            )
            if not is_case_only and dst.exists():
                occupant_id = live_id_by_path.get(str(dst).casefold())
                if occupant_id is None:
                    raise CatalogOpError(f"Colisión inesperada en disco con {dst}.", 409)
                tmp_path = dst.parent / f".__sw_block_{uuid.uuid4().hex[:8]}_{dst.name}"
                attempts = rename_file_safe(
                    dst, tmp_path, max_retries=MAX_RETRIES, retry_delay=RETRY_DELAY_SECONDS
                )
                if attempts > 1:
                    retries_needed += 1
                temp_moves += 1
                del live_id_by_path[str(dst).casefold()]
                live_src_by_id[occupant_id] = tmp_path
                live_id_by_path[str(tmp_path).casefold()] = occupant_id

            attempts = rename_file_safe(
                cur_src, dst, max_retries=MAX_RETRIES, retry_delay=RETRY_DELAY_SECONDS
            )
            if attempts > 1:
                retries_needed += 1
            live_id_by_path.pop(str(cur_src).casefold(), None)
            live_src_by_id[entry_id] = dst
            live_id_by_path[str(dst).casefold()] = entry_id
            renamed_count += 1

        if progress_cb and (idx % 10 == 0 or idx == total or total <= 20):
            progress_cb(
                idx,
                total,
                f"Renombrando en orden inverso: {idx} / {total} ({entry['old_order_code']} → {entry['new_order_code']})",
            )
        if total > 1:
            time.sleep(COURTESY_PAUSE_SECONDS)

    now = _now_utc_iso()
    with get_connection(config.db_path) as conn:
        for upd in db_updates:
            conn.execute(
                """
                UPDATE catalog_items
                SET timeline_pos = ?,
                    era = ?,
                    order_code = ?,
                    order_num = ?,
                    current_filename = COALESCE(?, current_filename),
                    raw_current_filename = COALESCE(?, raw_current_filename),
                    disk_filename = COALESCE(?, disk_filename),
                    expected_filename = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    upd["timeline_pos"],
                    upd["era"],
                    upd["order_code"],
                    upd["order_num"],
                    upd["filename"],
                    upd["filename"],
                    upd["filename"],
                    upd["expected_filename"],
                    now,
                    upd["id"],
                ),
            )
        conn.commit()

    first_m = plan["moved_items"][0]
    backup_path = _safe_backup(
        config,
        reason=f"timeline_block_reorder:{first_m['id']}->{first_m['new_order_code']}",
    )

    return {
        "ok": True,
        "message": (
            f"Reordenación aplicada: {renamed_count} archivo(s) renombrados en orden inverso "
            f"y {len(db_updates)} registro(s) actualizados."
        ),
        "renamed_files": renamed_count,
        "temp_evasion_moves": temp_moves,
        "retries_needed": retries_needed,
        "db_updates": len(db_updates),
        "moved_items": plan["moved_items"],
        "item": first_m,
        "backup_path": backup_path,
    }
