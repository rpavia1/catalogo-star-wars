"""Restore Windows `CreationTime` from `Publication date` across Google Drive Stream files.

SAFETY GUARANTEES:
- Zero-Download: uses `app.file_metadata.set_creation_time_zero_download` (ctypes
  `CreateFileW(FILE_WRITE_ATTRIBUTES)` + `SetFileTime`). Never uses PowerShell or read mode.
- Automatic retries (up to 5 attempts, 0.3s delay) for Google Drive sync locks (`WinError 32` /
  `PermissionError`), plus a 0.03s courtesy pause between files.
- Prints progress every 100 files and verifies 5 sample files via `GetFileAttributesExW`.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.config import load_config
from app.database import get_connection
from app.file_metadata import (
    get_file_metadata_zero_download,
    parse_publication_date,
    set_creation_time_zero_download,
)

COURTESY_PAUSE_SECONDS = 0.03
MAX_RETRIES = 5
RETRY_DELAY_SECONDS = 0.3


def run_restore(*, limit: int | None = None) -> dict[str, Any]:
    config = load_config()
    started_at = time.monotonic()

    with get_connection(config.db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT
                    excel_row,
                    order_code,
                    era,
                    item_type,
                    title,
                    is_accessible,
                    raw_current_filename,
                    publication_date
                FROM catalog_items
                ORDER BY excel_row ASC
                """
            ).fetchall()
        ]

    total_rows = len(rows)
    updated_entries: list[dict[str, Any]] = []
    skipped_inaccessible: list[dict[str, Any]] = []
    skipped_no_date: list[dict[str, Any]] = []
    skipped_missing_on_disk: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    no_date_reason_counts: Counter[str] = Counter()
    retries_needed = 0
    processed_eligible = 0

    print("=" * 72, flush=True)
    print("RESTAURACIÓN MASIVA DE CreationTime (ZERO-DOWNLOAD / ctypes)", flush=True)
    print("=" * 72, flush=True)
    print(f"data_root : {config.data_root}", flush=True)
    print(f"sqlite_db : {config.db_path}", flush=True)
    print(f"registros : {total_rows} en catalog_items", flush=True)
    if limit is not None:
        print(f"MODO TEST : limitado a los primeros {limit} archivos elegibles", flush=True)
    print("-" * 72, flush=True)

    for row in rows:
        if not row["is_accessible"] or not row["raw_current_filename"]:
            skipped_inaccessible.append(
                {
                    "excel_row": row["excel_row"],
                    "order_code": row["order_code"],
                    "title": row["title"],
                    "publication_date": row["publication_date"],
                }
            )
            continue

        pub_date_raw = row["publication_date"]
        pub_date = parse_publication_date(pub_date_raw)
        if pub_date is None:
            label = pub_date_raw if pub_date_raw else "<vacía>"
            no_date_reason_counts[label] += 1
            skipped_no_date.append(
                {
                    "excel_row": row["excel_row"],
                    "order_code": row["order_code"],
                    "era": row["era"],
                    "title": row["title"],
                    "filename": row["raw_current_filename"],
                    "publication_date": pub_date_raw,
                }
            )
            continue

        file_path = config.canon_dir / row["era"] / row["raw_current_filename"]
        if not file_path.exists():
            skipped_missing_on_disk.append(
                {
                    "excel_row": row["excel_row"],
                    "order_code": row["order_code"],
                    "era": row["era"],
                    "path": str(file_path),
                    "publication_date": pub_date_raw,
                }
            )
            continue

        if limit is not None and processed_eligible >= limit:
            break

        processed_eligible += 1
        try:
            attempts = set_creation_time_zero_download(
                file_path,
                pub_date,
                max_retries=MAX_RETRIES,
                retry_delay=RETRY_DELAY_SECONDS,
            )
            if attempts > 1:
                retries_needed += 1
            updated_entries.append(
                {
                    "excel_row": row["excel_row"],
                    "order_code": row["order_code"],
                    "era": row["era"],
                    "item_type": row["item_type"],
                    "title": row["title"],
                    "path": str(file_path),
                    "expected_date": pub_date.isoformat(),
                    "attempts": attempts,
                }
            )
        except Exception as exc:
            errors.append(
                {
                    "excel_row": row["excel_row"],
                    "order_code": row["order_code"],
                    "era": row["era"],
                    "path": str(file_path),
                    "expected_date": pub_date.isoformat(),
                    "error_type": type(exc).__name__,
                    "winerror": getattr(exc, "winerror", None),
                    "error": str(exc),
                }
            )

        if processed_eligible % 100 == 0:
            elapsed = time.monotonic() - started_at
            print(
                f"[{processed_eligible:>4}] actualizados={len(updated_entries)} "
                f"reintentos={retries_needed} errores={len(errors)} ({elapsed:.1f}s)",
                flush=True,
            )

        time.sleep(COURTESY_PAUSE_SECONDS)

    elapsed_total = time.monotonic() - started_at

    # Pick 5 spread-out sample files across eras/dates to verify on disk (Zero-Download)
    sample_verifications: list[dict[str, Any]] = []
    if updated_entries:
        n = len(updated_entries)
        if n <= 5:
            indices = list(range(n))
        else:
            indices = sorted({0, n // 4, n // 2, (3 * n) // 4, n - 1})
        for idx in indices:
            entry = updated_entries[idx]
            snap = get_file_metadata_zero_download(Path(entry["path"]))
            sample_verifications.append(
                {
                    "order_code": entry["order_code"],
                    "era": entry["era"],
                    "title": entry["title"],
                    "path": entry["path"],
                    "expected_creation_time": f"{entry['expected_date']} 00:00:00",
                    "actual_creation_time_local": snap.creation_time_local,
                    "actual_creation_time_utc": snap.creation_time_utc,
                    "matches_expected": snap.creation_time_local == f"{entry['expected_date']} 00:00:00",
                    "attributes_hex": snap.attributes_hex,
                    "attribute_flags": snap.attribute_flags,
                    "size_bytes": snap.size_bytes,
                }
            )

    inaccessible_no_date = [
        x for x in skipped_inaccessible if parse_publication_date(x["publication_date"]) is None
    ]

    report = {
        "elapsed_seconds": round(elapsed_total, 2),
        "limit": limit,
        "total_db_rows": total_rows,
        "updated_count": len(updated_entries),
        "retries_needed_count": retries_needed,
        "errors_count": len(errors),
        "skipped_accessible_no_date_count": len(skipped_no_date),
        "skipped_accessible_no_date_breakdown": dict(no_date_reason_counts),
        "skipped_inaccessible_count": len(skipped_inaccessible),
        "skipped_inaccessible_no_date_count": len(inaccessible_no_date),
        "skipped_missing_on_disk_count": len(skipped_missing_on_disk),
        "skipped_accessible_no_date": skipped_no_date,
        "skipped_inaccessible_no_date": inaccessible_no_date,
        "skipped_missing_on_disk": skipped_missing_on_disk,
        "errors": errors,
        "sample_verifications": sample_verifications,
    }

    report_path = config.db_dir / "creation_time_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    print("-" * 72, flush=True)
    print(f"COMPLETADO en {elapsed_total:.1f}s", flush=True)
    print(f"  Archivos actualizados             : {len(updated_entries)}", flush=True)
    print(f"  Archivos que requirieron reintento: {retries_needed}", flush=True)
    print(f"  Accesibles sin fecha válida       : {len(skipped_no_date)} {dict(no_date_reason_counts)}", flush=True)
    print(f"  No accesibles (Order=XXXX)        : {len(skipped_inaccessible)} (sin fecha/TBA: {len(inaccessible_no_date)})", flush=True)
    print(f"  Faltantes en disco                : {len(skipped_missing_on_disk)}", flush=True)
    print(f"  Errores                           : {len(errors)}", flush=True)
    print(f"  Reporte JSON                      : {report_path}", flush=True)
    print("\n--- VERIFICACIÓN DE MUESTRA EN DISCO (GetFileAttributesExW / Zero-Download) ---", flush=True)
    for sv in sample_verifications:
        status = "OK" if sv["matches_expected"] else "MISMATCH"
        print(
            f"  [{status}] {sv['order_code']} | {sv['era']} | esperado={sv['expected_creation_time']} "
            f"| real={sv['actual_creation_time_local']} | attrs={sv['attributes_hex']} {sv['attribute_flags']}",
            flush=True,
        )
        print(f"         {sv['path']}", flush=True)
    if errors:
        print("\n--- ERRORES ---", flush=True)
        for err in errors[:20]:
            print(f"  row={err['excel_row']} {err['path']} -> {err['error_type']} ({err['winerror']}): {err['error']}", flush=True)
    print("=" * 72, flush=True)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Restaura CreationTime en Google Drive (Stream files) sin descargar archivos."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limita la ejecución a los primeros N archivos elegibles (útil para prueba).",
    )
    args = parser.parse_args()
    run_restore(limit=args.limit)


if __name__ == "__main__":
    main()
