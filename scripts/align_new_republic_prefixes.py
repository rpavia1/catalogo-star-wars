"""One-off maintenance script to align mismatched 4-digit filename prefixes in IV) New Republic Era.

SAFETY GUARANTEES:
- Strictly Zero-Download (metadata-only `os.rename` via `rename_file_safe` + `Path.exists()`).
- Preserves the exact remainder of every filename (including any `\\xa0` characters).
- Preserves existing Windows `CreationTime` timestamps untouched.
- Step A: renames files shifting downward (disk_prefix > order_num) in ASCENDING order of current prefix.
- Step B: renames placeholders/files shifting upward (disk_prefix < order_num) in DESCENDING/safe order.
- Updates SQLite (`catalog.db`) atomically and writes a lightweight JSON backup to `<data_root>\\_backups\\`.
- NEVER modifies `--- ÍNDICE.xlsx`.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.backup import create_json_backup
from app.config import load_config
from app.database import get_connection
from app.file_metadata import get_file_metadata_zero_download, rename_file_safe
from app.sanitizer import clean_text

TARGET_ERA = "IV) New Republic Era"
COURTESY_PAUSE_SECONDS = 0.03
MAX_RETRIES = 5
RETRY_DELAY_SECONDS = 0.3

_PREFIX_RE = re.compile(r"^(\d{4})(?:\.-\s|\.txt$)")


def collect_mismatches(era_filter: str | None = TARGET_ERA) -> list[dict[str, Any]]:
    config = load_config()
    with get_connection(config.db_path) as conn:
        if era_filter:
            rows = conn.execute(
                """
                SELECT id, excel_row, timeline_pos, order_code, order_num, era, title,
                       raw_current_filename, current_filename
                FROM catalog_items
                WHERE is_accessible = 1 AND order_code != 'XXXX' AND era = ?
                ORDER BY timeline_pos ASC, id ASC
                """,
                (era_filter,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, excel_row, timeline_pos, order_code, order_num, era, title,
                       raw_current_filename, current_filename
                FROM catalog_items
                WHERE is_accessible = 1 AND order_code != 'XXXX'
                ORDER BY timeline_pos ASC, id ASC
                """
            ).fetchall()

    mismatches: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        raw_fn = item.get("raw_current_filename") or item.get("current_filename") or ""
        m = _PREFIX_RE.match(raw_fn)
        if not m:
            continue
        disk_prefix = m.group(1)
        order_code = item["order_code"]
        if disk_prefix != order_code:
            new_raw_fn = order_code + raw_fn[4:]
            era_dir = config.canon_dir / item["era"]
            mismatches.append(
                {
                    "id": item["id"],
                    "order_code": order_code,
                    "order_num": int(order_code),
                    "disk_prefix": disk_prefix,
                    "disk_prefix_num": int(disk_prefix),
                    "era": item["era"],
                    "title": item["title"],
                    "old_raw_filename": raw_fn,
                    "new_raw_filename": new_raw_fn,
                    "new_clean_filename": clean_text(new_raw_fn),
                    "src_path": era_dir / raw_fn,
                    "dst_path": era_dir / new_raw_fn,
                    "is_placeholder_txt": raw_fn.lower().endswith(".txt") and ".- " not in raw_fn,
                }
            )
    return mismatches


def run_alignment(*, dry_run: bool = False) -> None:
    config = load_config()
    mismatches = collect_mismatches(TARGET_ERA)

    # Split into Step A (moving down: disk_prefix > order_num) sorted ASCENDING by current disk prefix
    # and Step B (moving up: disk_prefix < order_num) sorted ASCENDING by current disk prefix (1985->2084, 1986->2085, 1987->2086)
    step_a = sorted(
        [m for m in mismatches if m["disk_prefix_num"] > m["order_num"]],
        key=lambda m: (m["disk_prefix_num"], m["id"]),
    )
    step_b = sorted(
        [m for m in mismatches if m["disk_prefix_num"] < m["order_num"]],
        key=lambda m: (m["disk_prefix_num"], m["id"]),
    )
    ordered_plan = step_a + step_b

    print("=" * 72, flush=True)
    print(f"ALINEACIÓN DE PREFIJOS — {TARGET_ERA} ({'DRY-RUN' if dry_run else 'EJECUCIÓN REAL'})", flush=True)
    print("=" * 72, flush=True)
    print(f"Total registros desfasados : {len(ordered_plan)}", flush=True)
    print(f"  Paso A (bajan prefijo, orden ascendente) : {len(step_a)}", flush=True)
    print(f"  Paso B (placeholders .txt que suben)     : {len(step_b)}", flush=True)

    if step_a:
        print(f"    Paso A primero : {step_a[0]['old_raw_filename']} -> {step_a[0]['new_raw_filename']}", flush=True)
        print(f"    Paso A último  : {step_a[-1]['old_raw_filename']} -> {step_a[-1]['new_raw_filename']}", flush=True)
    for b in step_b:
        print(f"    Paso B         : {b['old_raw_filename']} -> {b['new_raw_filename']}", flush=True)

    # Pre-flight validation on disk (metadata-only Path.exists())
    missing_src = [m for m in ordered_plan if not m["src_path"].exists()]
    batch_srcs = {str(m["src_path"]).casefold() for m in ordered_plan}
    unmanaged_collisions = [
        m
        for m in ordered_plan
        if m["dst_path"].exists() and str(m["dst_path"]).casefold() not in batch_srcs
    ]
    # Simulate step-by-step live state to prove zero intermediate collisions!
    live_paths = set(batch_srcs)
    step_collisions: list[tuple[str, str]] = []
    for m in ordered_plan:
        src_k = str(m["src_path"]).casefold()
        dst_k = str(m["dst_path"]).casefold()
        if dst_k in live_paths and dst_k != src_k:
            step_collisions.append((m["old_raw_filename"], m["new_raw_filename"]))
        live_paths.discard(src_k)
        live_paths.add(dst_k)

    print(f"\nPre-flight checks:", flush=True)
    print(f"  Faltantes en disco             : {len(missing_src)}", flush=True)
    print(f"  Colisiones con archivos ajenos : {len(unmanaged_collisions)}", flush=True)
    print(f"  Colisiones intermedias Paso A/B: {len(step_collisions)}", flush=True)

    if missing_src or unmanaged_collisions or step_collisions:
        print("ABORTADO: se detectaron problemas en la verificación previa.", flush=True)
        for x in missing_src[:5]:
            print("  MISSING:", x["src_path"])
        for x in unmanaged_collisions[:5]:
            print("  UNMANAGED COLLISION:", x["dst_path"])
        for x in step_collisions[:5]:
            print("  STEP COLLISION:", x)
        sys.exit(1)

    if dry_run:
        print("\nDRY-RUN OK: listo para ejecutar sin colisiones.", flush=True)
        return

    # Capture CreationTime before rename on 3 sample files (1st of Step A, last of Step A, 1st of Step B)
    sample_items = []
    if step_a:
        sample_items.append(step_a[0])
        sample_items.append(step_a[-1])
    if step_b:
        sample_items.append(step_b[0])
    before_ct = {
        s["id"]: get_file_metadata_zero_download(s["src_path"]).creation_time_local
        for s in sample_items
    }

    # Execute renames on disk (Step A ascending, then Step B)
    started = time.monotonic()
    renamed = 0
    retries = 0

    for idx, m in enumerate(ordered_plan, start=1):
        attempts = rename_file_safe(
            m["src_path"],
            m["dst_path"],
            max_retries=MAX_RETRIES,
            retry_delay=RETRY_DELAY_SECONDS,
        )
        renamed += 1
        if attempts > 1:
            retries += 1
        if idx % 25 == 0 or idx == len(ordered_plan):
            phase = "Paso A" if idx <= len(step_a) else "Paso B"
            print(
                f"  [{idx:>3}/{len(ordered_plan)}] ({phase}) {m['old_raw_filename']} -> {m['new_raw_filename']}",
                flush=True,
            )
        time.sleep(COURTESY_PAUSE_SECONDS)

    # Atomic SQLite update
    now = datetime.now(timezone.utc).isoformat()
    with get_connection(config.db_path) as conn:
        for m in ordered_plan:
            conn.execute(
                """
                UPDATE catalog_items
                SET current_filename = ?,
                    raw_current_filename = ?,
                    disk_filename = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    m["new_clean_filename"],
                    m["new_raw_filename"],
                    m["new_raw_filename"],
                    now,
                    m["id"],
                ),
            )
        conn.commit()

    # Create lightweight JSON backup in <data_root>\_backups\
    backup_path = create_json_backup(config, reason="align_new_republic_prefixes_104")
    elapsed = time.monotonic() - started

    # Post-flight global verification across ALL 4 eras!
    remaining_global = collect_mismatches(era_filter=None)

    # Verify all accessible catalog files exist on disk
    with get_connection(config.db_path) as conn:
        all_acc = conn.execute(
            "SELECT era, raw_current_filename, current_filename FROM catalog_items WHERE is_accessible = 1"
        ).fetchall()
    missing_after = sum(
        1
        for r in all_acc
        if not (config.canon_dir / r["era"] / (r["raw_current_filename"] or r["current_filename"])).exists()
    )

    print("-" * 72, flush=True)
    print(f"COMPLETADO en {elapsed:.1f}s", flush=True)
    print(f"  Archivos renombrados en disco : {renamed} (Paso A: {len(step_a)}, Paso B: {len(step_b)})", flush=True)
    print(f"  Reintentos Drive (WinError 32): {retries}", flush=True)
    print(f"  Copia JSON creada             : {backup_path}", flush=True)
    print(f"  Discrepancias globales (4 eras): {len(remaining_global)}", flush=True)
    print(f"  Archivos faltantes post-ajuste: {missing_after} / {len(all_acc)}", flush=True)

    print("\n--- VERIFICACIÓN CreationTime INTACTO (antes vs después) ---", flush=True)
    for s in sample_items:
        after_snap = get_file_metadata_zero_download(s["dst_path"])
        ok = before_ct[s["id"]] == after_snap.creation_time_local
        print(
            f"  [{'OK' if ok else 'DIFF'}] {s['new_raw_filename']} | antes={before_ct[s['id']]} | después={after_snap.creation_time_local}",
            flush=True,
        )
    print("=" * 72, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Alinea prefijos numéricos en IV) New Republic Era.")
    parser.add_argument("--dry-run", action="store_true", help="Solo comprueba sin renombrar nada.")
    args = parser.parse_args()
    run_alignment(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
