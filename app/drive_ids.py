"""Zero-Download Google Drive File ID synchronizer (`drive.readonly` scope).

Connects to Google Drive API v3 via desktop OAuth 2.0 (`credentials.json` -> `token_drive.json`),
locates `Star Wars -> Canon` and its 4 configured Era subfolders, lists all files in a single
paginated pass (`pageSize=1000`, `fields="nextPageToken, files(id, name, parents)"`) without
downloading a single byte of file content, and matches `(era, current_filename)` in SQLite
(handling `\\xa0`, invisible spaces, and Unicode NFC/NFD variants).
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.backup import create_json_backup
from app.config import AppConfig, load_config
from app.database import get_connection, init_db

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"

CREDENTIALS_FILENAME = "credentials.json"
TOKEN_FILENAME = "token_drive.json"

_INVISIBLE_SPACE_RE = re.compile(r"[\xa0\u2000-\u200b\u202f\u205f\u3000\ufeff]")
_MULTI_SPACE_RE = re.compile(r"\s+")

ProgressCallback = Callable[[int, int, str], None]


class DriveSyncError(Exception):
    """Raised when Google Drive OAuth or folder/file discovery fails."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_credentials_path(config: AppConfig) -> Path:
    return config.project_root / CREDENTIALS_FILENAME


def get_token_path(config: AppConfig) -> Path:
    return config.project_root / TOKEN_FILENAME


def normalize_unicode_nfc(text: str | None) -> str:
    """Normalize a string to Unicode NFC without altering visible characters."""
    if not text:
        return ""
    return unicodedata.normalize("NFC", text)


def normalize_filename_clean(text: str | None) -> str:
    """Normalize Unicode (NFC) and convert `\\xa0` / invisible spaces to regular spaces."""
    if not text:
        return ""
    nfc = unicodedata.normalize("NFC", text)
    step1 = _INVISIBLE_SPACE_RE.sub(" ", nfc)
    return _MULTI_SPACE_RE.sub(" ", step1).strip()


def normalize_key_casefold(text: str | None) -> str:
    """Case-insensitive normalized key supporting `\\xa0` and NFC/NFD variants."""
    return normalize_filename_clean(text).casefold()


def _escape_drive_query_literal(value: str) -> str:
    """Escape single quotes and backslashes for Google Drive API `q` string literals."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _write_token_atomic(token_path: Path, token_json: str) -> None:
    tmp_path = token_path.with_suffix(".json.tmp")
    tmp_path.write_text(token_json, encoding="utf-8")
    tmp_path.replace(token_path)


def get_drive_credentials(
    config: AppConfig,
    *,
    interactive: bool = True,
    progress_cb: ProgressCallback | None = None,
):
    """Load, refresh, or interactively authorize desktop OAuth 2.0 credentials (`drive.readonly`)."""
    try:
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise DriveSyncError(
            "Faltan dependencias de Google Drive API (`google-api-python-client` y `google-auth-oauthlib`). "
            "Instálalas en `.venv` antes de sincronizar.",
            status_code=500,
        ) from exc

    credentials_path = get_credentials_path(config)
    token_path = get_token_path(config)

    creds = None
    if token_path.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        except Exception:
            creds = None

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        if progress_cb:
            progress_cb(0, 4, "Renovando token de acceso de Google Drive…")
        try:
            creds.refresh(Request())
            _write_token_atomic(token_path, creds.to_json())
            return creds
        except RefreshError:
            creds = None

    if not credentials_path.exists():
        raise DriveSyncError(
            f"No se encontró `{CREDENTIALS_FILENAME}` en la raíz del proyecto ({credentials_path}). "
            "Descarga las credenciales OAuth de «Aplicación de escritorio» desde Google Cloud Console "
            f"y guárdalas como `{CREDENTIALS_FILENAME}`.",
            status_code=400,
        )

    if not interactive:
        raise DriveSyncError(
            f"Aún no existe `{TOKEN_FILENAME}`. Autoriza primero el acceso en el navegador.",
            status_code=401,
        )

    if progress_cb:
        progress_cb(
            0,
            4,
            "Abriendo el navegador para autorizar Google Drive (solo lectura)…",
        )

    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
        creds = flow.run_local_server(
            port=0,
            access_type="offline",
            prompt="consent",
            open_browser=True,
            success_message=(
                "Autorización completada. Ya puedes cerrar esta pestaña y volver al Catálogo Star Wars."
            ),
        )
    except Exception as exc:
        raise DriveSyncError(
            f"No se pudo completar la autorización OAuth en el navegador: {exc}",
            status_code=400,
        ) from exc

    _write_token_atomic(token_path, creds.to_json())
    return creds


def build_drive_service(
    config: AppConfig,
    *,
    interactive: bool = True,
    progress_cb: ProgressCallback | None = None,
):
    """Build an authenticated Google Drive API v3 client (`drive.readonly`)."""
    try:
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise DriveSyncError(
            "Falta `google-api-python-client` en el entorno virtual.",
            status_code=500,
        ) from exc

    creds = get_drive_credentials(config, interactive=interactive, progress_cb=progress_cb)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _list_child_folders(service: Any, parent_id: str) -> list[dict[str, Any]]:
    """List immediate subfolders of a Google Drive folder ID (paginated)."""
    folders: list[dict[str, Any]] = []
    page_token: str | None = None
    query = (
        f"'{_escape_drive_query_literal(parent_id)}' in parents "
        f"and mimeType = '{FOLDER_MIME_TYPE}' and trashed = false"
    )
    while True:
        response = (
            service.files()
            .list(
                q=query,
                spaces="drive",
                pageSize=1000,
                fields="nextPageToken, files(id, name, parents)",
                pageToken=page_token,
            )
            .execute()
        )
        folders.extend(response.get("files", []))
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return folders


def _find_folders_by_name(
    service: Any,
    folder_name: str,
    *,
    parent_id: str | None = None,
) -> list[dict[str, Any]]:
    """Search non-trashed folders matching `folder_name`, optionally restricted to `parent_id`."""
    escaped = _escape_drive_query_literal(folder_name)
    clauses = [
        f"name = '{escaped}'",
        f"mimeType = '{FOLDER_MIME_TYPE}'",
        "trashed = false",
    ]
    if parent_id:
        clauses.append(f"'{_escape_drive_query_literal(parent_id)}' in parents")
    query = " and ".join(clauses)

    folders: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        response = (
            service.files()
            .list(
                q=query,
                spaces="drive",
                pageSize=100,
                fields="nextPageToken, files(id, name, parents)",
                pageToken=page_token,
            )
            .execute()
        )
        folders.extend(response.get("files", []))
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return folders


def locate_canon_and_era_folders(
    service: Any,
    config: AppConfig,
) -> tuple[dict[str, str], dict[str, dict[str, str]], list[str]]:
    """Locate `Star Wars -> Canon` and the configured Era subfolders in Google Drive.

    Returns:
        - `canon_info`: `{"root_id": ..., "root_name": ..., "canon_id": ..., "canon_name": ...}`
        - `era_folders`: `{era_name: {"id": folder_id, "name": drive_folder_name}}`
        - `missing_eras`: list of configured era names not found under `Canon`
    """
    root_folder_name = config.data_root.name or "Star Wars"
    canon_folder_name = config.canon_dir.name or "Canon"
    canon_key = normalize_key_casefold(canon_folder_name)

    # 1) Prefer `<root_folder_name>` directly in My Drive root, then fallback to anywhere in Drive.
    root_candidates = _find_folders_by_name(service, root_folder_name, parent_id="root")
    if not root_candidates:
        root_candidates = _find_folders_by_name(service, root_folder_name, parent_id=None)

    if not root_candidates:
        raise DriveSyncError(
            f"No se encontró la carpeta «{root_folder_name}» en tu Google Drive.",
            status_code=404,
        )

    expected_era_keys = {normalize_key_casefold(era): era for era in config.eras}

    best_match: tuple[int, dict[str, str], dict[str, dict[str, str]]] | None = None

    for root_folder in root_candidates:
        children = _list_child_folders(service, root_folder["id"])
        for child in children:
            if normalize_key_casefold(child.get("name")) != canon_key:
                continue

            era_children = _list_child_folders(service, child["id"])
            matched_eras: dict[str, dict[str, str]] = {}
            for sub in era_children:
                sub_key = normalize_key_casefold(sub.get("name"))
                canonical_era = expected_era_keys.get(sub_key)
                if canonical_era and canonical_era not in matched_eras:
                    matched_eras[canonical_era] = {
                        "id": sub["id"],
                        "name": sub["name"],
                    }

            score = len(matched_eras)
            info = {
                "root_id": root_folder["id"],
                "root_name": root_folder["name"],
                "canon_id": child["id"],
                "canon_name": child["name"],
            }
            if best_match is None or score > best_match[0]:
                best_match = (score, info, matched_eras)

    if best_match is None:
        raise DriveSyncError(
            f"Se encontró «{root_folder_name}» en Google Drive, pero no contiene la subcarpeta «{canon_folder_name}».",
            status_code=404,
        )

    _, canon_info, era_folders = best_match
    missing_eras = [era for era in config.eras if era not in era_folders]
    if not era_folders:
        raise DriveSyncError(
            f"La carpeta «{canon_info['root_name']} / {canon_info['canon_name']}» no contiene ninguna "
            f"de las subcarpetas de Era configuradas ({', '.join(config.eras)}).",
            status_code=404,
        )

    return canon_info, era_folders, missing_eras


def list_files_in_era_folders(
    service: Any,
    era_folders: dict[str, dict[str, str]],
    *,
    progress_cb: ProgressCallback | None = None,
) -> list[dict[str, Any]]:
    """List all non-folder files across all Era folders in a single paginated Drive API pass."""
    folder_id_to_era = {meta["id"]: era for era, meta in era_folders.items()}
    parent_clauses = [
        f"'{_escape_drive_query_literal(fid)}' in parents" for fid in folder_id_to_era
    ]
    query = (
        f"({' or '.join(parent_clauses)}) "
        f"and mimeType != '{FOLDER_MIME_TYPE}' and trashed = false"
    )

    files: list[dict[str, Any]] = []
    page_token: str | None = None
    page_num = 0

    while True:
        page_num += 1
        response = (
            service.files()
            .list(
                q=query,
                spaces="drive",
                pageSize=1000,
                fields="nextPageToken, files(id, name, parents)",
                pageToken=page_token,
            )
            .execute()
        )
        batch = response.get("files", [])
        for entry in batch:
            parents = entry.get("parents") or []
            matched_era = None
            for pid in parents:
                if pid in folder_id_to_era:
                    matched_era = folder_id_to_era[pid]
                    break
            if matched_era is None:
                continue
            files.append(
                {
                    "id": entry["id"],
                    "name": entry.get("name") or "",
                    "era": matched_era,
                }
            )

        if progress_cb:
            progress_cb(
                2,
                4,
                f"Listando archivos en Google Drive (página {page_num} · {len(files)} archivos encontrados)…",
            )

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    return files


def build_drive_file_index(
    drive_files: list[dict[str, Any]],
) -> dict[str, dict[tuple[str, str], str]]:
    """Build 3-tier lookup maps (`exact_nfc`, `clean_nfc`, `casefold_clean`) keyed by `(era, name)`."""
    exact_nfc: dict[tuple[str, str], str] = {}
    clean_nfc: dict[tuple[str, str], str] = {}
    casefold_clean: dict[tuple[str, str], str] = {}

    for entry in drive_files:
        file_id = entry["id"]
        name = entry["name"]
        era_key = normalize_key_casefold(entry["era"])

        k_exact = (era_key, normalize_unicode_nfc(name))
        k_clean = (era_key, normalize_filename_clean(name))
        k_fold = (era_key, normalize_key_casefold(name))

        exact_nfc.setdefault(k_exact, file_id)
        clean_nfc.setdefault(k_clean, file_id)
        casefold_clean.setdefault(k_fold, file_id)

    return {
        "exact_nfc": exact_nfc,
        "clean_nfc": clean_nfc,
        "casefold_clean": casefold_clean,
    }


def match_item_to_drive_id(
    era: str | None,
    candidate_filenames: list[str | None],
    index: dict[str, dict[tuple[str, str], str]],
) -> tuple[str | None, str | None]:
    """Match an item's `(era, filename)` against the Drive index supporting `\\xa0` and NFC/NFD.

    Returns `(drive_file_id, match_tier)` where `match_tier` is one of
    `'exact_nfc' | 'clean_nfc' | 'casefold_clean'` or `None`.
    """
    era_key = normalize_key_casefold(era)
    if not era_key:
        return None, None

    cleaned_candidates: list[str] = []
    seen: set[str] = set()
    for raw in candidate_filenames:
        if raw and raw.strip() and raw.strip() != "." and raw not in seen:
            cleaned_candidates.append(raw)
            seen.add(raw)

    if not cleaned_candidates:
        return None, None

    # Tier 1: Exact Unicode NFC match
    for fname in cleaned_candidates:
        fid = index["exact_nfc"].get((era_key, normalize_unicode_nfc(fname)))
        if fid:
            return fid, "exact_nfc"

    # Tier 2: Normalized NFC + `\xa0`/invisible spaces -> normal space
    for fname in cleaned_candidates:
        fid = index["clean_nfc"].get((era_key, normalize_filename_clean(fname)))
        if fid:
            return fid, "clean_nfc"

    # Tier 3: Case-insensitive normalized NFC + `\xa0` cleaned
    for fname in cleaned_candidates:
        fid = index["casefold_clean"].get((era_key, normalize_key_casefold(fname)))
        if fid:
            return fid, "casefold_clean"

    return None, None


def get_drive_sync_status(config: AppConfig) -> dict[str, Any]:
    """Return current OAuth readiness and SQLite `drive_file_id` coverage."""
    init_db(config.db_path)
    credentials_path = get_credentials_path(config)
    token_path = get_token_path(config)

    with get_connection(config.db_path) as conn:
        accessible_total = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE is_accessible = 1"
        ).fetchone()[0]
        linked_count = conn.execute(
            """
            SELECT COUNT(*) FROM catalog_items
            WHERE is_accessible = 1
              AND drive_file_id IS NOT NULL
              AND TRIM(drive_file_id) != ''
            """
        ).fetchone()[0]
        pending_rows = conn.execute(
            """
            SELECT id, order_code, era, title, current_filename, raw_current_filename
            FROM catalog_items
            WHERE is_accessible = 1
              AND (drive_file_id IS NULL OR TRIM(drive_file_id) = '')
            ORDER BY timeline_pos ASC, id ASC
            LIMIT 25
            """
        ).fetchall()

    return {
        "credentials_exists": credentials_path.exists(),
        "token_exists": token_path.exists(),
        "credentials_path": str(credentials_path),
        "token_path": str(token_path),
        "scope": SCOPES[0],
        "accessible_total": accessible_total,
        "linked_count": linked_count,
        "pending_count": max(0, accessible_total - linked_count),
        "pending_sample": [
            {
                "id": r["id"],
                "order_code": r["order_code"],
                "era": r["era"],
                "title": r["title"],
                "filename": r["current_filename"] or r["raw_current_filename"],
            }
            for r in pending_rows
        ],
    }


def sync_drive_file_ids(
    config: AppConfig,
    *,
    interactive: bool = True,
    progress_cb: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Scan Google Drive `Star Wars -> Canon` Eras (Zero-Download) and fill `drive_file_id` in SQLite."""
    init_db(config.db_path)

    if progress_cb:
        progress_cb(0, 4, "Conectando con Google Drive API (ámbito drive.readonly)…")

    service = build_drive_service(config, interactive=interactive, progress_cb=progress_cb)

    if progress_cb:
        progress_cb(1, 4, "Localizando carpetas Star Wars → Canon y las 4 Eras en Google Drive…")

    canon_info, era_folders, missing_eras = locate_canon_and_era_folders(service, config)

    if progress_cb:
        progress_cb(
            2,
            4,
            f"Listando archivos de {len(era_folders)} carpetas de Era en una sola pasada…",
        )

    drive_files = list_files_in_era_folders(service, era_folders, progress_cb=progress_cb)
    index = build_drive_file_index(drive_files)

    if progress_cb:
        progress_cb(
            3,
            4,
            f"Cruzando {len(drive_files)} archivos de Drive con catalog_items en SQLite…",
        )

    now = _now_utc_iso()
    accessible_total = 0
    matched_total = 0
    newly_linked = 0
    updated_ids = 0
    unchanged_linked = 0
    tier_counts = {"exact_nfc": 0, "clean_nfc": 0, "casefold_clean": 0}
    matched_drive_ids: set[str] = set()
    pending_items: list[dict[str, Any]] = []
    era_stats: dict[str, dict[str, int]] = {
        era: {"drive_files": 0, "accessible": 0, "linked": 0, "pending": 0}
        for era in config.eras
    }
    for entry in drive_files:
        if entry["era"] in era_stats:
            era_stats[entry["era"]]["drive_files"] += 1

    with get_connection(config.db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, order_code, era, title, current_filename, raw_current_filename,
                   disk_filename, drive_file_id
            FROM catalog_items
            WHERE is_accessible = 1
            ORDER BY timeline_pos ASC, id ASC
            """
        ).fetchall()

        accessible_total = len(rows)
        updates: list[tuple[str, str, int]] = []

        for row in rows:
            era = row["era"]
            if era not in era_stats:
                era_stats[era] = {"drive_files": 0, "accessible": 0, "linked": 0, "pending": 0}
            era_stats[era]["accessible"] += 1

            candidates = [
                row["current_filename"],
                row["raw_current_filename"],
                row["disk_filename"],
            ]
            file_id, tier = match_item_to_drive_id(era, candidates, index)

            if file_id:
                matched_total += 1
                matched_drive_ids.add(file_id)
                era_stats[era]["linked"] += 1
                if tier:
                    tier_counts[tier] += 1

                existing_id = (row["drive_file_id"] or "").strip()
                if not existing_id:
                    newly_linked += 1
                    updates.append((file_id, now, row["id"]))
                elif existing_id != file_id:
                    updated_ids += 1
                    updates.append((file_id, now, row["id"]))
                else:
                    unchanged_linked += 1
            else:
                era_stats[era]["pending"] += 1
                pending_items.append(
                    {
                        "id": row["id"],
                        "order_code": row["order_code"],
                        "era": era,
                        "title": row["title"],
                        "filename": row["current_filename"] or row["raw_current_filename"] or "",
                    }
                )

        if updates:
            conn.executemany(
                "UPDATE catalog_items SET drive_file_id = ?, updated_at = ? WHERE id = ?",
                updates,
            )
            conn.commit()

    backup_path: str | None = None
    if updates or newly_linked > 0 or updated_ids > 0:
        try:
            saved = create_json_backup(
                config, reason=f"drive_ids_sync:linked={matched_total}:pending={len(pending_items)}"
            )
            backup_path = str(saved) if saved else None
        except OSError:
            backup_path = None

    pending_count = len(pending_items)
    unmatched_drive_files = max(0, len(drive_files) - len(matched_drive_ids))

    if pending_count == 0:
        summary_msg = (
            f"Sincronización completada: {matched_total} / {accessible_total} materiales accesibles "
            f"vinculados con Google Drive (0 pendientes)."
        )
    else:
        summary_msg = (
            f"Sincronización completada: {matched_total} / {accessible_total} vinculados "
            f"({pending_count} pendiente(s) sin coincidencia en Drive)."
        )

    if progress_cb:
        progress_cb(4, 4, summary_msg)

    return {
        "ok": True,
        "message": summary_msg,
        "canon_folder": f"{canon_info['root_name']} / {canon_info['canon_name']}",
        "eras_found": list(era_folders.keys()),
        "missing_eras": missing_eras,
        "drive_files_scanned": len(drive_files),
        "accessible_total": accessible_total,
        "linked_total": matched_total,
        "newly_linked": newly_linked,
        "updated_ids": updated_ids,
        "unchanged_linked": unchanged_linked,
        "pending_count": pending_count,
        "pending_items": pending_items[:50],
        "unmatched_drive_files": unmatched_drive_files,
        "match_tiers": tier_counts,
        "by_era": era_stats,
        "backup_path": backup_path,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Autoriza Google Drive (drive.readonly) y sincroniza drive_file_id en catalog.db."
    )
    parser.add_argument(
        "--auth-only",
        action="store_true",
        help="Solo realiza la autorización OAuth en el navegador y guarda token_drive.json.",
    )
    args = parser.parse_args(argv)

    config = load_config()
    try:
        if args.auth_only:
            get_drive_credentials(config, interactive=True)
            print(f"[OK] Token guardado correctamente en: {get_token_path(config)}")
            return 0

        def _cli_progress(current: int, total: int, message: str) -> None:
            print(f"[{current}/{total}] {message}")

        result = sync_drive_file_ids(config, interactive=True, progress_cb=_cli_progress)
        print(f"\n[OK] {result['message']}")
        print(
            f"     Escaneados en Drive: {result['drive_files_scanned']} | "
            f"Nuevos: {result['newly_linked']} | Actualizados: {result['updated_ids']} | "
            f"Sin cambios: {result['unchanged_linked']} | Pendientes: {result['pending_count']}"
        )
        if result["pending_items"]:
            print("\nPrimeros materiales pendientes:")
            for item in result["pending_items"][:15]:
                print(f"  - [{item['order_code']}] ({item['era']}) {item['filename'] or item['title']}")
        return 0
    except DriveSyncError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
