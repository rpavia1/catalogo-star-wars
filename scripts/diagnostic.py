"""Read-only diagnostic & initial SQLite import for the Star Wars Canon catalog.

SAFETY GUARANTEES:
- NEVER modifies, creates, deletes, or renames any file inside Google Drive (`data_root`).
- NEVER opens files inside `Canon/` in read mode, computes hashes, or reads media metadata.
- Uses ONLY `os.scandir()`, `Path.exists()`, and `os.access()` on `Canon/`.
- Writes SQLite DB and JSON report strictly to `%LOCALAPPDATA%\\StarWarsCatalog\\`.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# Ensure project root is importable when invoked as `python scripts/diagnostic.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Force UTF-8 console output on Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.config import load_config
from app.database import query_stats, upsert_catalog_records
from app.excel_loader import CatalogRecord, load_excel_catalog
from app.fs_scanner import (
    EraScanResult,
    check_directory_permissions,
    list_unexpected_canon_entries,
    scan_all_eras,
)
from app.sanitizer import clean_text, sanitize_filename_part


def _compare_records_to_disk(
    records: list[CatalogRecord],
    era_scans: dict[str, EraScanResult],
) -> tuple[dict[int, tuple[str, str | None]], dict[str, Any]]:
    """Compare all accessible Excel records (`Order != 'XXXX'`) against files in `Canon/<Era>/`."""
    # Per-era lookups: exact name, cleaned-nbsp name, casefolded name
    era_exact: dict[str, set[str]] = {}
    era_cleaned: dict[str, dict[str, list[str]]] = {}
    era_casefold: dict[str, dict[str, list[str]]] = {}

    # Global lookup across all eras to detect misplaced files in another era folder
    global_exact: dict[str, list[tuple[str, str]]] = defaultdict(list)

    for era, scan in era_scans.items():
        era_exact[era] = set(scan.files)
        cleaned_map: dict[str, list[str]] = defaultdict(list)
        case_map: dict[str, list[str]] = defaultdict(list)
        for fname in scan.files:
            cleaned_map[clean_text(fname)].append(fname)
            case_map[clean_text(fname).casefold()].append(fname)
            global_exact[fname].append((era, fname))
        era_cleaned[era] = cleaned_map
        era_casefold[era] = case_map

    matched_disk_files: dict[str, set[str]] = defaultdict(set)
    match_results: dict[int, tuple[str, str | None]] = {}

    summary_counts: Counter[str] = Counter()
    discrepancies: dict[str, list[dict[str, Any]]] = {
        "missing_files": [],
        "matched_via_nbsp_or_case": [],
        "matched_via_expected_not_col_i": [],
        "matched_wrong_era": [],
        "disk_differs_from_expected": [],
        "duplicate_disk_references": [],
        "invalid_era_in_excel": [],
        "order_accessible_mismatch_col_f": [],
    }

    file_claim_rows: dict[tuple[str, str], list[int]] = defaultdict(list)

    for rec in records:
        # Check consistency between Order == XXXX and Col F == X
        if (rec.order_code == "XXXX") != (rec.unavailable_flag == "X"):
            discrepancies["order_accessible_mismatch_col_f"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "col_f": rec.unavailable_flag,
                    "title": rec.title,
                }
            )

        if not rec.is_accessible:
            match_results[rec.excel_row] = ("not_applicable", None)
            summary_counts["not_applicable"] += 1
            continue

        if rec.era not in era_exact:
            match_results[rec.excel_row] = ("invalid_era", None)
            summary_counts["invalid_era"] += 1
            discrepancies["invalid_era_in_excel"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "era": rec.era,
                    "title": rec.title,
                }
            )
            continue

        files_in_era = era_exact[rec.era]
        cleaned_in_era = era_cleaned[rec.era]
        case_in_era = era_casefold[rec.era]

        status = "missing"
        matched_name: str | None = None

        # 1. Exact literal match against raw Col I (`Nombre actual`)
        if rec.raw_current_filename and rec.raw_current_filename in files_in_era:
            status = "matched_exact"
            matched_name = rec.raw_current_filename
        # 2. Exact match against cleaned Col I (without \xa0)
        elif rec.current_filename and rec.current_filename in files_in_era:
            status = "matched_nbsp_normalized"
            matched_name = rec.current_filename
            discrepancies["matched_via_nbsp_or_case"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "era": rec.era,
                    "reason": "Col I had invisible space (\\xa0) but disk filename is clean",
                    "excel_col_i": rec.raw_current_filename,
                    "disk_filename": matched_name,
                }
            )
        # 3. Cleaned Col I matches disk filename after cleaning disk filename (e.g. disk has \xa0)
        elif rec.current_filename and rec.current_filename in cleaned_in_era:
            status = "matched_nbsp_normalized"
            matched_name = cleaned_in_era[rec.current_filename][0]
            discrepancies["matched_via_nbsp_or_case"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "era": rec.era,
                    "reason": "Disk filename contains invisible space (\\xa0)",
                    "excel_col_i": rec.raw_current_filename,
                    "disk_filename": matched_name,
                }
            )
        # 4. Match against expected sanitized filename (`<Order>.- <SanitizedTitle>.<Ext>`)
        elif rec.expected_filename and rec.expected_filename in files_in_era:
            status = "matched_expected"
            matched_name = rec.expected_filename
            discrepancies["matched_via_expected_not_col_i"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "era": rec.era,
                    "excel_col_i": rec.raw_current_filename,
                    "disk_filename": matched_name,
                }
            )
        # 5. Match against Excel Col L (`Nombre nuevo`)
        elif rec.excel_new_filename and rec.excel_new_filename in files_in_era:
            status = "matched_expected"
            matched_name = rec.excel_new_filename
            discrepancies["matched_via_expected_not_col_i"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "era": rec.era,
                    "excel_col_i": rec.raw_current_filename,
                    "disk_filename": matched_name,
                }
            )
        # 6. Case-insensitive match on Col I or expected filename
        elif rec.current_filename and rec.current_filename.casefold() in case_in_era:
            status = "matched_case_insensitive"
            matched_name = case_in_era[rec.current_filename.casefold()][0]
            discrepancies["matched_via_nbsp_or_case"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "era": rec.era,
                    "reason": "Case difference between Col I and disk",
                    "excel_col_i": rec.raw_current_filename,
                    "disk_filename": matched_name,
                }
            )
        elif rec.expected_filename and rec.expected_filename.casefold() in case_in_era:
            status = "matched_case_insensitive"
            matched_name = case_in_era[rec.expected_filename.casefold()][0]
            discrepancies["matched_via_nbsp_or_case"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "era": rec.era,
                    "reason": "Case difference between expected filename and disk",
                    "excel_col_i": rec.raw_current_filename,
                    "disk_filename": matched_name,
                }
            )
        # 7. Check if exact Col I exists in a DIFFERENT era subfolder
        elif rec.raw_current_filename and rec.raw_current_filename in global_exact:
            other_era, other_name = global_exact[rec.raw_current_filename][0]
            status = "matched_wrong_era"
            matched_name = f"{other_era}/{other_name}"
            matched_disk_files[other_era].add(other_name)
            discrepancies["matched_wrong_era"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "excel_era": rec.era,
                    "actual_era": other_era,
                    "filename": other_name,
                }
            )

        match_results[rec.excel_row] = (status, matched_name)
        summary_counts[status] += 1

        if status.startswith("matched") and status != "matched_wrong_era" and matched_name:
            matched_disk_files[rec.era].add(matched_name)
            file_claim_rows[(rec.era, matched_name)].append(rec.excel_row)
            if rec.expected_filename and matched_name != rec.expected_filename:
                discrepancies["disk_differs_from_expected"].append(
                    {
                        "excel_row": rec.excel_row,
                        "order_code": rec.order_code,
                        "era": rec.era,
                        "title": rec.title,
                        "extension": rec.extension,
                        "disk_filename": matched_name,
                        "expected_filename": rec.expected_filename,
                        "excel_col_l": rec.excel_new_filename,
                    }
                )
        elif status == "missing":
            discrepancies["missing_files"].append(
                {
                    "excel_row": rec.excel_row,
                    "order_code": rec.order_code,
                    "era": rec.era,
                    "item_type": rec.item_type,
                    "title": rec.title,
                    "extension": rec.extension,
                    "excel_col_i": rec.raw_current_filename,
                    "expected_filename": rec.expected_filename,
                }
            )

    for (era, fname), rows in file_claim_rows.items():
        if len(rows) > 1:
            discrepancies["duplicate_disk_references"].append(
                {"era": era, "filename": fname, "excel_rows": rows}
            )

    # Orphan files per era (files on disk not matched by any accessible Excel row)
    orphans_by_era: dict[str, list[str]] = {}
    total_orphans = 0
    for era, scan in era_scans.items():
        claimed = matched_disk_files.get(era, set())
        orphans = [f for f in scan.files if f not in claimed]
        orphans_by_era[era] = orphans
        total_orphans += len(orphans)

    comparison = {
        "match_summary": dict(summary_counts),
        "total_matched": sum(
            v for k, v in summary_counts.items() if k.startswith("matched")
        ),
        "total_missing": summary_counts.get("missing", 0),
        "total_orphans_in_eras": total_orphans,
        "orphans_by_era": orphans_by_era,
        "discrepancies": discrepancies,
    }
    return match_results, comparison


def run_diagnostic() -> dict[str, Any]:
    config = load_config()

    # 1. Permission checks (strictly non-destructive)
    root_perm = check_directory_permissions(config.data_root, check_write=True)
    canon_perm = check_directory_permissions(config.canon_dir, check_write=False)
    era_perms = {
        era: check_directory_permissions(config.canon_dir / era, check_write=False)
        for era in config.eras
    }

    # 2. Load Excel catalog
    records = load_excel_catalog(config.index_path, config.index_sheet)

    # 3. Analyze text cleaning & Windows-forbidden characters
    nbsp_titles = [
        {"excel_row": r.excel_row, "order_code": r.order_code, "raw": r.raw_title, "cleaned": r.title}
        for r in records
        if r.had_invisible_spaces_title
    ]
    nbsp_sources = [
        {"excel_row": r.excel_row, "order_code": r.order_code, "source": r.source}
        for r in records
        if r.had_invisible_spaces_source
    ]
    nbsp_col_i = [
        {
            "excel_row": r.excel_row,
            "order_code": r.order_code,
            "raw_col_i": r.raw_current_filename,
            "cleaned_col_i": r.current_filename,
        }
        for r in records
        if r.had_invisible_spaces_current_filename
    ]

    forbidden_title_rows = [
        {
            "excel_row": r.excel_row,
            "order_code": r.order_code,
            "is_accessible": r.is_accessible,
            "title": r.title,
            "forbidden_chars": r.forbidden_chars_in_title,
            "sanitized_title": sanitize_filename_part(r.title),
            "expected_filename": r.expected_filename,
            "current_filename": r.current_filename,
        }
        for r in records
        if r.forbidden_chars_in_title
    ]

    forbidden_char_freq = Counter(
        ch for r in records for ch in r.forbidden_chars_in_title
    )

    # Check shared order codes (e.g. novel + audiobook)
    order_groups: dict[str, list[CatalogRecord]] = defaultdict(list)
    for r in records:
        if r.is_accessible:
            order_groups[r.order_code].append(r)
    shared_orders = {
        code: [
            {"excel_row": x.excel_row, "type": x.item_type, "title": x.title, "ext": x.extension}
            for x in grp
        ]
        for code, grp in order_groups.items()
        if len(grp) > 1
    }

    # Check extension distribution
    ext_counts = Counter(r.extension or "." for r in records if r.is_accessible)

    # 4. Scan Canon era folders (names & existence ONLY)
    era_scans = scan_all_eras(config)
    unexpected_canon_entries = list_unexpected_canon_entries(config)

    # Check disk filenames that themselves contain \xa0
    disk_nbsp_files: list[dict[str, str]] = []
    for era, scan in era_scans.items():
        for fname in scan.files:
            if "\xa0" in fname:
                disk_nbsp_files.append({"era": era, "filename": fname})

    # 5. Compare Excel vs Disk
    match_results, comparison = _compare_records_to_disk(records, era_scans)

    # 6. Populate local SQLite DB (%LOCALAPPDATA%\StarWarsCatalog\catalog.db)
    import_summary = upsert_catalog_records(
        config.db_path,
        records,
        match_results,
        index_path=config.index_path,
        orphan_count=comparison["total_orphans_in_eras"],
    )
    db_stats = query_stats(config.db_path)

    report = {
        "config": {
            "project_root": str(config.project_root),
            "data_root": str(config.data_root),
            "index_path": str(config.index_path),
            "index_sheet": config.index_sheet,
            "db_path": str(config.db_path),
        },
        "permissions": {
            "data_root": root_perm.__dict__,
            "canon_dir": canon_perm.__dict__,
            "eras": {k: v.__dict__ for k, v in era_perms.items()},
        },
        "disk_inventory": {
            "era_file_counts": {era: len(scan.files) for era, scan in era_scans.items()},
            "era_subdir_counts": {era: len(scan.subdirs) for era, scan in era_scans.items()},
            "total_files_in_eras": sum(len(scan.files) for scan in era_scans.values()),
            "unexpected_canon_root_entries": unexpected_canon_entries,
            "disk_filenames_with_nbsp": disk_nbsp_files,
        },
        "excel_cleaning": {
            "total_records": len(records),
            "accessible_records": sum(1 for r in records if r.is_accessible),
            "inaccessible_records": sum(1 for r in records if not r.is_accessible),
            "read_records": sum(1 for r in records if r.read_status == "read"),
            "wookieepedia_links_col_j": sum(1 for r in records if r.wookieepedia_url),
            "wookieepedia_links_col_n": sum(1 for r in records if r.comment_url),
            "shared_order_groups_count": len(shared_orders),
            "extensions_accessible": dict(ext_counts.most_common()),
            "nbsp_in_titles_count": len(nbsp_titles),
            "nbsp_in_sources_count": len(nbsp_sources),
            "nbsp_in_col_i_count": len(nbsp_col_i),
            "nbsp_titles_samples": nbsp_titles[:15],
            "nbsp_col_i_samples": nbsp_col_i[:15],
            "forbidden_chars_titles_count": len(forbidden_title_rows),
            "forbidden_char_frequencies": dict(forbidden_char_freq.most_common()),
            "forbidden_titles_samples": forbidden_title_rows[:25],
            "forbidden_titles_all": forbidden_title_rows,
        },
        "comparison": comparison,
        "database": {
            "db_path": str(config.db_path),
            "import_summary": import_summary,
            "stats": db_stats,
        },
    }

    report_path = config.db_dir / "diagnostic_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    _print_console_summary(report, report_path)
    return report


def _print_console_summary(report: dict[str, Any], report_path: Path) -> None:
    print("=" * 72)
    print("DIAGNÓSTICO DE SOLO LECTURA — CATÁLOGO STAR WARS CANON")
    print("=" * 72)
    cfg = report["config"]
    print(f"data_root   : {cfg['data_root']}")
    print(f"index_path  : {cfg['index_path']} (hoja: {cfg['index_sheet']})")
    print(f"sqlite_db   : {cfg['db_path']}")
    print(f"json_report : {report_path}")

    print("\n--- 1. PERMISOS ---")
    rp = report["permissions"]["data_root"]
    print(f"  data_root : exists={rp['exists']} read={rp['readable']} write={rp['writable']}")
    for era, ep in report["permissions"]["eras"].items():
        cnt = report["disk_inventory"]["era_file_counts"][era]
        print(f"  {era:<26}: exists={ep['exists']} read={ep['readable']} files={cnt}")

    print("\n--- 2. IMPORTACIÓN Y LIMPIEZA DEL EXCEL ---")
    ec = report["excel_cleaning"]
    print(f"  Total registros importados   : {ec['total_records']}")
    print(f"  Accesibles (Order != XXXX)   : {ec['accessible_records']}")
    print(f"  No accesibles (Order = XXXX) : {ec['inaccessible_records']}")
    print(f"  Marcados como leídos (Col O) : {ec['read_records']}")
    print(f"  Enlaces Wookieepedia (Col J) : {ec['wookieepedia_links_col_j']} (Col N: {ec['wookieepedia_links_col_n']})")
    print(f"  Órdenes compartidos (ej. +AB): {ec['shared_order_groups_count']} grupos")
    print(f"  Espacios invisibles (\\xa0)   : títulos={ec['nbsp_in_titles_count']}, series={ec['nbsp_in_sources_count']}, col_I={ec['nbsp_in_col_i_count']}")
    print(f"  Títulos con chars prohibidos : {ec['forbidden_chars_titles_count']} -> {ec['forbidden_char_frequencies']}")
    print(f"  Extensiones (accesibles)     : {ec['extensions_accessible']}")

    print("\n--- 3. COMPARACIÓN EXCEL VS DISCO (Canon/<Era>/) ---")
    comp = report["comparison"]
    print(f"  Archivos en las 4 eras       : {report['disk_inventory']['total_files_in_eras']}")
    print(f"  Coincidencias totales        : {comp['total_matched']} {comp['match_summary']}")
    print(f"  Faltantes en disco (missing) : {comp['total_missing']}")
    print(f"  Huérfanos en las 4 eras      : {comp['total_orphans_in_eras']}")
    for era, orph in comp["orphans_by_era"].items():
        if orph:
            print(f"    - {era}: {len(orph)} huérfanos")
    extras = report["disk_inventory"]["unexpected_canon_root_entries"]
    print(f"  Archivos sueltos en Canon/   : {len(extras)}")
    disc = comp["discrepancies"]
    print(f"  Disco != Nombre esperado     : {len(disc['disk_differs_from_expected'])}")
    print(f"  Coincidencia por \\xa0/case   : {len(disc['matched_via_nbsp_or_case'])}")
    print(f"  Coincidencia por Col L/Esp.  : {len(disc['matched_via_expected_not_col_i'])}")
    print(f"  En otra subcarpeta de Era    : {len(disc['matched_wrong_era'])}")
    print(f"  Referencias duplicadas disco : {len(disc['duplicate_disk_references'])}")
    print(f"  Archivos en disco con \\xa0   : {len(report['disk_inventory']['disk_filenames_with_nbsp'])}")
    print("=" * 72)


if __name__ == "__main__":
    run_diagnostic()
