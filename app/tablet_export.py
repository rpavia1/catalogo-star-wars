"""Reusable exporter for the read-only tablet PWA (`docs/`).

Generates from local SQLite (`catalog.db`):
- `docs/catalog_data.json` (compact, strictly read-only catalog payload)
- `docs/read_status.json` (`{ "<id>": { "read": bool, "updated_at": "ISO-8601" } }`)
- `docs/covers/*` (incremental copy from `<data_root>\\Portadas`, never touches `Canon\\`)

Designed to be called both standalone (`export_tablet_preview.py`) and from the PC UI
1-click GitHub Pages publisher (Paso 11).
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.config import AppConfig, load_config
from app.database import get_connection, init_db
from app.wookieepedia_enricher import resolve_cover_file

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

ProgressCallback = Callable[[int, int, str], None]


def _format_chronological_year(
    raw_year: str | None, year_num: float | None
) -> str:
    if year_num is not None:
        if year_num < 0:
            val = abs(year_num)
            num_str = str(int(val)) if val.is_integer() else f"{val:g}"
            return f"{num_str} BBY"
        if year_num > 0:
            num_str = str(int(year_num)) if year_num.is_integer() else f"{year_num:g}"
            return f"{num_str} ABY"
        return "0 BBY/ABY"
    if raw_year is None or raw_year.strip() in ("", "."):
        return "-"
    return raw_year.strip()


def _normalize_source(source: str | None) -> str | None:
    if source is None:
        return None
    cleaned = source.strip()
    if not cleaned or cleaned == ".":
        return None
    return cleaned


def _parse_iso_timestamp(iso_str: str | None) -> float:
    if not iso_str or not isinstance(iso_str, str):
        return 0.0
    text = iso_str.strip()
    if not text:
        return 0.0
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".tmp_{path.name}")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(path)


def _load_existing_read_status(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for k, v in raw.items():
        if isinstance(v, dict) and isinstance(v.get("read"), bool):
            out[str(k)] = {
                "read": v["read"],
                "updated_at": str(v.get("updated_at") or ""),
            }
    return out


def export_tablet_bundle(
    config: AppConfig,
    docs_dir: Path | None = None,
    *,
    sync_covers: bool = True,
    clean_orphan_covers: bool = True,
    merge_existing_read_status: bool = True,
    progress_cb: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Export `catalog_data.json`, `read_status.json`, and `covers/` into `docs/`."""
    init_db(config.db_path)

    target_docs = (docs_dir or (config.project_root / "docs")).resolve()
    covers_out_dir = target_docs / "covers"
    target_docs.mkdir(parents=True, exist_ok=True)
    covers_out_dir.mkdir(parents=True, exist_ok=True)

    if progress_cb:
        progress_cb(0, 4, "Leyendo catálogo desde SQLite (catalog.db)…")

    with get_connection(config.db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, timeline_pos, order_code, is_accessible, title, item_type,
                   era, chronological_year, chronological_year_num, source, author,
                   wookieepedia_url, extension, publication_date, drive_file_id,
                   cover_path, read_status, read_status_updated_at,
                   created_at, updated_at
            FROM catalog_items
            ORDER BY timeline_pos ASC, id ASC
            """
        ).fetchall()

    read_status_path = target_docs / "read_status.json"
    existing_read_map = (
        _load_existing_read_status(read_status_path)
        if merge_existing_read_status
        else {}
    )

    if progress_cb:
        progress_cb(1, 4, f"Preparando {len(rows)} registros y portadas para la tablet…")

    items_out: list[dict[str, Any]] = []
    read_status_out: dict[str, dict[str, Any]] = dict(existing_read_map)
    referenced_covers: set[str] = set()

    accessible_count = 0
    with_drive_id_count = 0
    covers_copied = 0
    covers_skipped = 0
    covers_missing = 0
    eras_seen: set[str] = set()

    for row in rows:
        item_id = int(row["id"])
        id_key = str(item_id)
        is_accessible = bool(row["is_accessible"])
        if is_accessible:
            accessible_count += 1

        drive_file_id = (row["drive_file_id"] or "").strip() or None
        if is_accessible and drive_file_id:
            with_drive_id_count += 1

        era = (row["era"] or "").strip()
        if era:
            eras_seen.add(era)

        pub_date = (row["publication_date"] or "").strip() or None
        is_exact_date = bool(pub_date and _ISO_DATE_RE.match(pub_date))
        ext = (row["extension"] or "").strip()
        if ext == ".":
            ext = ""

        # Cover image incremental sync (from `<data_root>\Portadas` -> `docs\covers\`)
        cover_filename: str | None = None
        raw_cover_path = (row["cover_path"] or "").strip()
        if raw_cover_path:
            src_cover = resolve_cover_file(config, raw_cover_path)
            if sync_covers and src_cover is not None and src_cover.exists() and src_cover.is_file():
                cover_filename = src_cover.name
                dst_cover = covers_out_dir / cover_filename
                referenced_covers.add(cover_filename)
                src_stat = src_cover.stat()
                needs_copy = True
                if dst_cover.exists():
                    dst_stat = dst_cover.stat()
                    if (
                        dst_stat.st_size == src_stat.st_size
                        and dst_stat.st_mtime >= src_stat.st_mtime - 1.0
                    ):
                        needs_copy = False
                if needs_copy:
                    shutil.copy2(src_cover, dst_cover)
                    covers_copied += 1
                else:
                    covers_skipped += 1
            else:
                fallback_name = Path(raw_cover_path.replace("\\", "/")).name
                if fallback_name and (covers_out_dir / fallback_name).is_file():
                    cover_filename = fallback_name
                    referenced_covers.add(fallback_name)
                    covers_skipped += 1
                else:
                    covers_missing += 1

        # Read status reconciliation (latest updated_at wins)
        db_is_read = (row["read_status"] or "unread") == "read"
        db_read_ts_iso = (row["read_status_updated_at"] or "").strip()
        if not db_read_ts_iso and db_is_read:
            db_read_ts_iso = (row["updated_at"] or row["created_at"] or "").strip()

        effective_is_read = db_is_read
        effective_read_ts_iso = db_read_ts_iso or None

        if db_is_read or db_read_ts_iso:
            existing_entry = read_status_out.get(id_key)
            db_ts = _parse_iso_timestamp(db_read_ts_iso)
            ex_ts = _parse_iso_timestamp(existing_entry["updated_at"]) if existing_entry else -1.0
            if existing_entry is None or db_ts >= ex_ts:
                read_status_out[id_key] = {
                    "read": db_is_read,
                    "updated_at": db_read_ts_iso,
                }
            else:
                effective_is_read = existing_entry["read"]
                effective_read_ts_iso = existing_entry["updated_at"] or None
        elif id_key in read_status_out:
            existing_entry = read_status_out[id_key]
            effective_is_read = existing_entry["read"]
            effective_read_ts_iso = existing_entry["updated_at"] or None

        items_out.append(
            {
                "id": item_id,
                "timeline_pos": row["timeline_pos"],
                "order_code": row["order_code"] or "XXXX",
                "is_accessible": is_accessible,
                "title": row["title"] or "",
                "item_type": (row["item_type"] or "").strip(),
                "era": era,
                "year_display": _format_chronological_year(
                    row["chronological_year"], row["chronological_year_num"]
                ),
                "chronological_year_num": row["chronological_year_num"],
                "source": _normalize_source(row["source"]),
                "author": (row["author"] or "").strip() or None,
                "wookieepedia_url": (row["wookieepedia_url"] or "").strip() or None,
                "extension": ext or None,
                "publication_date": pub_date,
                "is_exact_date": is_exact_date,
                "drive_file_id": drive_file_id,
                "cover": cover_filename,
                "read_status": "read" if effective_is_read else "unread",
                "read_status_updated_at": effective_read_ts_iso,
            }
        )

    # Prune unreferenced covers in docs/covers/
    covers_removed = 0
    if clean_orphan_covers and sync_covers:
        for existing_file in covers_out_dir.iterdir():
            if existing_file.is_file() and existing_file.name not in referenced_covers:
                try:
                    existing_file.unlink()
                    covers_removed += 1
                except OSError:
                    pass

    if progress_cb:
        progress_cb(3, 4, "Escribiendo docs/catalog_data.json y docs/read_status.json…")

    ordered_eras = [e for e in config.eras if e in eras_seen]
    for extra in sorted(eras_seen):
        if extra not in ordered_eras:
            ordered_eras.append(extra)

    catalog_payload = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_items": len(items_out),
        "accessible_items": accessible_count,
        "with_drive_file_id": with_drive_id_count,
        "eras": ordered_eras,
        "items": items_out,
    }

    sorted_read_status = {
        k: read_status_out[k]
        for k in sorted(
            read_status_out.keys(),
            key=lambda x: (int(x) if x.isdigit() else 10**9, x),
        )
    }

    catalog_path = target_docs / "catalog_data.json"
    catalog_text = json.dumps(catalog_payload, ensure_ascii=False, separators=(",", ":"))
    read_status_text = json.dumps(sorted_read_status, ensure_ascii=False, indent=2) + "\n"

    _write_text_atomic(catalog_path, catalog_text)
    _write_text_atomic(read_status_path, read_status_text)

    if progress_cb:
        progress_cb(
            4,
            4,
            f"Exportación completada: {len(items_out)} registros, {len(referenced_covers)} portadas.",
        )

    return {
        "ok": True,
        "docs_dir": str(target_docs),
        "catalog_path": str(catalog_path),
        "read_status_path": str(read_status_path),
        "total_items": len(items_out),
        "accessible_items": accessible_count,
        "with_drive_file_id": with_drive_id_count,
        "read_entries": len(sorted_read_status),
        "read_true_count": sum(1 for v in sorted_read_status.values() if v.get("read")),
        "covers_total": len(referenced_covers),
        "covers_copied": covers_copied,
        "covers_skipped": covers_skipped,
        "covers_missing": covers_missing,
        "covers_removed": covers_removed,
        "catalog_json_bytes": catalog_path.stat().st_size,
        "read_status_json_bytes": read_status_path.stat().st_size,
    }


def main() -> int:
    config = load_config()
    result = export_tablet_bundle(config)
    print(f"[OK] Exportación para tablet generada en: {result['docs_dir']}")
    print(
        f"     Materiales: {result['total_items']} totales | "
        f"{result['accessible_items']} accesibles | "
        f"{result['with_drive_file_id']} con drive_file_id"
    )
    print(
        f"     read_status.json: {result['read_entries']} entradas "
        f"({result['read_true_count']} leídos)"
    )
    print(
        f"     Portadas en docs/covers/: {result['covers_total']} activas "
        f"(copiadas: {result['covers_copied']}, sin cambios: {result['covers_skipped']}, "
        f"faltantes: {result['covers_missing']}, limpiadas: {result['covers_removed']})"
    )
    print(
        f"     Tamaños: catalog_data.json = {result['catalog_json_bytes'] / 1024:.1f} KB · "
        f"read_status.json = {result['read_status_json_bytes'] / 1024:.1f} KB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
