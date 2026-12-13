"""FastAPI backend for the local Star Wars Canon Catalog web application.

Architecture:
- SQLite (`%LOCALAPPDATA%\\StarWarsCatalog\\catalog.db`) is the single source of truth.
- `--- ÍNDICE.xlsx` is NEVER modified or overwritten.
- Every write saves a lightweight JSON backup in `<data_root>\\_backups\\` (latest 15 kept).
- All disk operations on `<data_root>\\Canon` are strictly metadata-only (Zero-Download).
"""

from __future__ import annotations

import math
import mimetypes
import os
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.backup import export_catalog_to_excel_bytes, list_backups
from app.catalog_ops import (
    CatalogOpError,
    bulk_rename_series,
    edit_item_chronological_year,
    edit_item_publication_date,
    edit_item_read_status,
    edit_item_title,
    execute_block_cascade_reorder,
    execute_cascade_reorder,
    execute_empty_txt_cleanup,
    execute_inbox_ingest,
    execute_reapply_all_dates,
    plan_block_cascade_reorder,
    plan_cascade_reorder,
    plan_inbox_ingest,
    scan_empty_txt_files,
)
from app.config import AppConfig, load_config, save_data_root
from app.database import get_connection, init_db, query_stats
from app.drive_ids import (
    DriveSyncError,
    get_credentials_path,
    get_drive_sync_status,
    sync_drive_file_ids,
)
from app.github_publisher import (
    GitHubPublishError,
    get_github_publish_status,
    publish_to_github,
)
from app.fs_scanner import (
    check_directory_permissions,
    ensure_covers_dir,
    ensure_entrada_dir,
    scan_entrada_directory,
)
from app.jobs import job_manager
from app.timeline_sync import (
    TimelineSyncError,
    bulk_update_timeline_entries,
    check_wookieepedia_updates,
    get_timeline_summary,
    get_timeline_updates_report,
    list_timeline_entries,
    search_catalog_for_timeline_link,
    sync_timeline_from_wookieepedia,
    update_timeline_entry,
)
from app.wookieepedia_enricher import (
    EnricherError,
    apply_item_metadata_and_cover,
    execute_batch_enrichment,
    preview_wookieepedia_for_item,
    query_batch_enrichment_targets,
    resolve_cover_file,
)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EXACT_DATE_SQL_GLOB = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"

_initial_config = load_config()
init_db(_initial_config.db_path)
try:
    ensure_covers_dir(_initial_config)
except OSError:
    pass

app = FastAPI(
    title="Catálogo Star Wars Canon",
    version="0.4.0",
    description="Gestor web local con SQLite como fuente única de verdad y operaciones Zero-Download sobre Google Drive.",
)

app.mount(
    "/static",
    StaticFiles(directory=str(_initial_config.project_root / "static")),
    name="static",
)
templates = Jinja2Templates(directory=str(_initial_config.project_root / "templates"))


# --- Request Schemas ---


class UpdateConfigRequest(BaseModel):
    data_root: str = Field(..., min_length=1, description="Ruta raíz de datos en Google Drive")


class UpdateTitleRequest(BaseModel):
    title: str = Field(..., min_length=1, description="Nuevo título limpio del material")


class UpdatePublicationDateRequest(BaseModel):
    publication_date: str | None = Field(
        default=None,
        description="Fecha YYYY-MM-DD, valor parcial (ej. TBA, 2026-XX-XX) o vacío/null",
    )


class UpdateChronologicalYearRequest(BaseModel):
    mode: Literal["BBY", "ABY", "UNKNOWN"] = Field(
        ..., description="BBY (negativo), ABY (positivo) o UNKNOWN (desconocido)"
    )
    year: int | None = Field(
        default=None,
        ge=0,
        description="Año entero sin signo (requerido para BBY/ABY; ignorado en UNKNOWN)",
    )


class RenameSeriesRequest(BaseModel):
    old_source: str = Field(..., min_length=1)
    new_source: str = Field(..., min_length=1)
    wookieepedia_url: str | None = Field(
        default=None,
        description="URL de Wookieepedia a asignar a todos los registros de la serie (vacío/null la limpia)",
    )


class ReorderRequest(BaseModel):
    after_item_id: int | None = Field(
        default=None,
        description="ID del material detrás del cual se moverá (null = principio del catálogo)",
    )
    share_order_with_target: bool = Field(
        default=False,
        description="Si es true, comparte el mismo número de orden (Order) con el material destino",
    )


class InboxFileActionRequest(BaseModel):
    filename: str = Field(..., min_length=1)


class InboxIngestRequest(BaseModel):
    source_filename: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    item_type: str = Field(..., min_length=1)
    era: str = Field(..., min_length=1)
    source: str | None = None
    wookieepedia_url: str | None = None
    publication_date: str | None = None
    year_mode: Literal["BBY", "ABY", "UNKNOWN"] = "UNKNOWN"
    year: int | None = Field(default=None, ge=0)
    after_item_id: int | None = None
    share_order_with_target: bool = False


class UpdateReadStatusRequest(BaseModel):
    read_status: Literal["read", "unread"]


class WookieepediaPreviewRequest(BaseModel):
    query: str | None = None
    page_title: str | None = None
    page_url: str | None = None


class UpdateItemMetadataRequest(BaseModel):
    author: str | None = None
    update_author: bool = False
    wookieepedia_url: str | None = None
    update_url: bool = False
    cover_image_url: str | None = None
    cover_base64: str | None = None
    remove_cover: bool = False


class BatchEnrichRequest(BaseModel):
    scope: Literal["era", "source", "selected", "all"]
    era: str | None = None
    source: str | None = None
    item_ids: list[int] | None = None
    only_accessible: bool = True
    only_missing: bool = True
    fetch_cover: bool = True
    fetch_author: bool = True
    update_url: bool = True
    limit: int | None = Field(default=None, ge=1, le=5000)
    pause_seconds: float = Field(default=1.0, ge=0.3, le=5.0)


class EmptyTxtCleanupRequest(BaseModel):
    rel_paths: list[str] = Field(default_factory=list)
    remove_db_item_ids: list[int] = Field(default_factory=list)


class TimelineSyncRequest(BaseModel):
    preserve_reviewed: bool = True


class TimelineUpdateEntryRequest(BaseModel):
    status: Literal["matched", "probable", "ignored", "missing", "unreviewed"] | None = None
    matched_item_ids: list[int] | None = None
    confirm_probable: bool = False


class TimelineBulkActionRequest(BaseModel):
    action: Literal["confirm_probable", "ignore", "missing", "unreviewed"]
    entry_ids: list[int] | None = None
    apply_to_filter: bool = False
    q: str | None = None
    status: str | None = None
    code: str | None = None
    has_date: str | None = None
    uncertain_only: bool = False


class TimelineBlockReorderRequest(BaseModel):
    item_ids: list[int] = Field(..., min_length=1)
    after_item_id: int | None = None


class GitHubPublishRequest(BaseModel):
    include_source_backup: bool = False


# --- Helpers ---


def _get_config() -> AppConfig:
    """Always resolve paths dynamically from config.json."""
    return load_config()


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


def _serialize_item(row: dict[str, Any]) -> dict[str, Any]:
    pub_date = row.get("publication_date")
    is_exact_date = bool(pub_date and _ISO_DATE_RE.match(pub_date))
    source = _normalize_source(row.get("source"))
    cover_path = (row.get("cover_path") or "").strip() or None
    updated_at = row.get("updated_at") or ""
    cover_url = (
        f"/api/covers/{row['id']}?v={urllib.parse.quote(updated_at, safe='')}"
        if cover_path
        else None
    )
    author = (row.get("author") or "").strip() or None
    drive_file_id = (row.get("drive_file_id") or "").strip() or None
    drive_url = (
        f"https://drive.google.com/file/d/{drive_file_id}/view"
        if drive_file_id
        else None
    )
    return {
        "id": row["id"],
        "excel_row": row["excel_row"],
        "timeline_pos": row.get("timeline_pos"),
        "order_code": row["order_code"],
        "order_num": row["order_num"],
        "is_accessible": bool(row["is_accessible"]),
        "title": row["title"],
        "item_type": row["item_type"] or "",
        "era": row["era"],
        "chronological_year": row["chronological_year"],
        "chronological_year_num": row["chronological_year_num"],
        "year_display": _format_chronological_year(
            row["chronological_year"], row["chronological_year_num"]
        ),
        "source": source,
        "author": author,
        "cover_path": cover_path,
        "has_cover": cover_path is not None,
        "cover_url": cover_url,
        "wookieepedia_url": row["wookieepedia_url"],
        "extension": row["extension"],
        "current_filename": row.get("raw_current_filename") or row.get("current_filename"),
        "publication_date": pub_date,
        "is_exact_date": is_exact_date,
        "read_status": row["read_status"],
        "read_status_updated_at": row.get("read_status_updated_at"),
        "drive_file_id": drive_file_id,
        "drive_url": drive_url,
        "comments": row["comments"],
        "updated_at": updated_at,
    }


def _resolve_item_file_path(item_id: int, config: AppConfig) -> tuple[dict[str, Any], Path]:
    with get_connection(config.db_path) as conn:
        row = conn.execute(
            """
            SELECT id, title, era, order_code, is_accessible, raw_current_filename, current_filename
            FROM catalog_items
            WHERE id = ?
            """,
            (item_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Registro no encontrado en el catálogo.")

    item = dict(row)
    filename = item.get("raw_current_filename") or item.get("current_filename")
    if not item["is_accessible"] or not filename:
        raise HTTPException(
            status_code=400,
            detail="Este material no tiene un archivo digital accesible (Order = XXXX).",
        )

    canon_root = config.canon_dir.resolve()
    file_path = (config.canon_dir / item["era"] / filename).resolve()

    try:
        file_path.relative_to(canon_root)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Ruta de archivo fuera de la carpeta Canon permitida.",
        ) from exc

    if not file_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"No se encontró el archivo en disco: {file_path}",
        )

    return item, file_path


def _build_config_payload(config: AppConfig) -> dict[str, Any]:
    root_perm = check_directory_permissions(config.data_root, check_write=False)
    canon_perm = check_directory_permissions(config.canon_dir, check_write=False)
    covers_perm = check_directory_permissions(config.covers_dir, check_write=False)
    backups = list_backups(config)
    return {
        "data_root": str(config.data_root),
        "canon_dir": str(config.canon_dir),
        "covers_dir": str(config.covers_dir),
        "index_path": str(config.index_path),
        "db_path": str(config.db_path),
        "backups_dir": str(config.data_root / "_backups"),
        "backups_count": len(backups),
        "latest_backup": backups[0]["name"] if backups else None,
        "data_root_exists": root_perm.exists and root_perm.readable,
        "canon_exists": canon_perm.exists and canon_perm.readable,
        "covers_exists": covers_perm.exists and covers_perm.readable,
        "index_exists": config.index_path.exists(),
    }


def _acquire_sync_write_lock() -> None:
    if not job_manager.write_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="Hay una operación en lote en curso. Espera a que finalice antes de guardar cambios.",
        )


# --- Routes: UI & Read ---


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


@app.get("/api/health")
def health():
    config = _get_config()
    payload = _build_config_payload(config)
    return {
        "status": "ok",
        **payload,
        "db_exists": config.db_path.exists(),
    }


@app.get("/api/config")
def get_config():
    return _build_config_payload(_get_config())


@app.put("/api/config")
def update_config(body: UpdateConfigRequest):
    try:
        updated = save_data_root(body.data_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _build_config_payload(updated)


@app.get("/api/stats")
def stats():
    return query_stats(_get_config().db_path)


@app.get("/api/meta")
def get_filter_metadata():
    """Return combinable filter dropdown lists and global counters from SQLite."""
    config = _get_config()
    with get_connection(config.db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM catalog_items").fetchone()[0]
        accessible = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE is_accessible = 1"
        ).fetchone()[0]
        inaccessible = total - accessible
        missing_date_accessible = conn.execute(
            f"""
            SELECT COUNT(*) FROM catalog_items
            WHERE is_accessible = 1
              AND (publication_date IS NULL OR publication_date = '' OR publication_date NOT GLOB '{_EXACT_DATE_SQL_GLOB}')
            """
        ).fetchone()[0]
        missing_date_all = conn.execute(
            f"""
            SELECT COUNT(*) FROM catalog_items
            WHERE publication_date IS NULL OR publication_date = '' OR publication_date NOT GLOB '{_EXACT_DATE_SQL_GLOB}'
            """
        ).fetchone()[0]
        read_accessible = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE is_accessible = 1 AND read_status = 'read'"
        ).fetchone()[0]
        read_all = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE read_status = 'read'"
        ).fetchone()[0]
        with_cover = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE cover_path IS NOT NULL AND TRIM(cover_path) != ''"
        ).fetchone()[0]
        with_author = conn.execute(
            "SELECT COUNT(*) FROM catalog_items WHERE author IS NOT NULL AND TRIM(author) != ''"
        ).fetchone()[0]
        with_drive_file_id = conn.execute(
            """
            SELECT COUNT(*) FROM catalog_items
            WHERE is_accessible = 1
              AND drive_file_id IS NOT NULL
              AND TRIM(drive_file_id) != ''
            """
        ).fetchone()[0]

        era_rows = conn.execute(
            "SELECT era, COUNT(*) AS count FROM catalog_items GROUP BY era"
        ).fetchall()
        era_counts = {r["era"]: r["count"] for r in era_rows}
        eras = [
            {"value": era, "label": era, "count": era_counts.get(era, 0)}
            for era in config.eras
            if era in era_counts
        ]
        for era_name, count in sorted(era_counts.items()):
            if era_name not in config.eras:
                if not era_name or not era_name.strip():
                    eras.append({"value": "__EMPTY__", "label": "Sin era", "count": count})
                else:
                    eras.append({"value": era_name, "label": era_name, "count": count})

        type_rows = conn.execute(
            """
            SELECT COALESCE(NULLIF(TRIM(item_type), ''), '__EMPTY__') AS value, COUNT(*) AS count
            FROM catalog_items
            GROUP BY value
            ORDER BY count DESC, value ASC
            """
        ).fetchall()
        types = [
            {
                "value": r["value"],
                "label": "Sin tipo" if r["value"] == "__EMPTY__" else r["value"],
                "count": r["count"],
            }
            for r in type_rows
        ]

        source_rows = conn.execute(
            """
            SELECT source AS value,
                   COUNT(*) AS count,
                   MAX(NULLIF(TRIM(wookieepedia_url), '')) AS wookieepedia_url
            FROM catalog_items
            WHERE source IS NOT NULL AND TRIM(source) != '' AND TRIM(source) != '.'
            GROUP BY source
            ORDER BY source COLLATE NOCASE ASC
            """
        ).fetchall()
        no_source_count = conn.execute(
            """
            SELECT COUNT(*) FROM catalog_items
            WHERE source IS NULL OR TRIM(source) = '' OR TRIM(source) = '.'
            """
        ).fetchone()[0]

        sources = [
            {
                "value": r["value"],
                "count": r["count"],
                "wookieepedia_url": r["wookieepedia_url"],
            }
            for r in source_rows
        ]

    return {
        "totals": {
            "all": total,
            "accessible": accessible,
            "inaccessible": inaccessible,
            "missing_date_accessible": missing_date_accessible,
            "missing_date_all": missing_date_all,
            "no_source": no_source_count,
            "read_accessible": read_accessible,
            "unread_accessible": accessible - read_accessible,
            "read_all": read_all,
            "unread_all": total - read_all,
            "with_cover": with_cover,
            "with_author": with_author,
            "with_drive_file_id": with_drive_file_id,
            "missing_drive_file_id": max(0, accessible - with_drive_file_id),
        },
        "eras": eras,
        "types": types,
        "sources": sources,
    }


@app.get("/api/items/search-targets")
def search_reorder_targets(
    q: str = Query(default="", description="Buscar por número de orden, título o serie"),
    exclude_id: int | None = Query(default=None),
    limit: int = Query(default=30, ge=5, le=100),
):
    """Lightweight target search for the «Mover detrás de...» reorder modal."""
    config = _get_config()
    clauses: list[str] = []
    params: list[object] = []

    if exclude_id is not None:
        clauses.append("id != ?")
        params.append(exclude_id)

    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(order_code LIKE ? OR title LIKE ? OR source LIKE ?)")
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_connection(config.db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT id, timeline_pos, order_code, is_accessible, title, item_type, era, source,
                   chronological_year, chronological_year_num
            FROM catalog_items
            {where_sql}
            ORDER BY timeline_pos ASC, id ASC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

    return {
        "items": [
            {
                "id": r["id"],
                "timeline_pos": r["timeline_pos"],
                "order_code": r["order_code"],
                "is_accessible": bool(r["is_accessible"]),
                "title": r["title"],
                "item_type": r["item_type"] or "",
                "era": r["era"] or "",
                "source": _normalize_source(r["source"]),
                "chronological_year_num": r["chronological_year_num"],
                "year_display": _format_chronological_year(
                    r["chronological_year"], r["chronological_year_num"]
                ),
            }
            for r in rows
        ]
    }


@app.get("/api/items")
def list_items(
    q: str | None = Query(default=None, description="Búsqueda instantánea por título, autor o código de orden"),
    era: str | None = Query(default=None),
    item_type: str | None = Query(default=None),
    source: str | None = Query(default=None),
    read_status: Literal["all", "read", "unread"] = Query(default="all"),
    include_inaccessible: bool = Query(default=False),
    missing_date_only: bool = Query(default=False),
    sort: Literal["chronology", "pub_date_asc", "pub_date_desc"] = Query(default="chronology"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=10, le=500),
):
    config = _get_config()
    clauses: list[str] = []
    params: list[object] = []

    if not include_inaccessible:
        clauses.append("is_accessible = 1")

    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(title LIKE ? OR order_code LIKE ? OR author LIKE ?)")
        params.extend([like, like, like])

    if era and era.strip():
        if era == "__EMPTY__":
            clauses.append("(era IS NULL OR TRIM(era) = '')")
        else:
            clauses.append("era = ?")
            params.append(era.strip())

    if item_type and item_type.strip():
        if item_type == "__EMPTY__":
            clauses.append("(item_type IS NULL OR TRIM(item_type) = '')")
        else:
            clauses.append("item_type = ?")
            params.append(item_type.strip())

    if source and source.strip():
        if source == "__NONE__":
            clauses.append("(source IS NULL OR TRIM(source) = '' OR TRIM(source) = '.')")
        else:
            clauses.append("source = ?")
            params.append(source.strip())

    if read_status == "read":
        clauses.append("read_status = 'read'")
    elif read_status == "unread":
        clauses.append("(read_status IS NULL OR read_status != 'read')")

    if missing_date_only:
        clauses.append(
            f"(publication_date IS NULL OR publication_date = '' OR publication_date NOT GLOB '{_EXACT_DATE_SQL_GLOB}')"
        )

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    if sort == "pub_date_asc":
        order_sql = (
            f"ORDER BY CASE WHEN publication_date GLOB '{_EXACT_DATE_SQL_GLOB}' THEN 0 ELSE 1 END ASC, "
            "publication_date ASC, timeline_pos ASC, id ASC"
        )
    elif sort == "pub_date_desc":
        order_sql = (
            f"ORDER BY CASE WHEN publication_date GLOB '{_EXACT_DATE_SQL_GLOB}' THEN 0 ELSE 1 END ASC, "
            "publication_date DESC, timeline_pos ASC, id ASC"
        )
    else:
        order_sql = "ORDER BY timeline_pos ASC, id ASC"

    with get_connection(config.db_path) as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM catalog_items {where_sql}",
            params,
        ).fetchone()[0]

        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        effective_page = min(page, total_pages)
        offset = (effective_page - 1) * page_size

        rows = conn.execute(
            f"SELECT * FROM catalog_items {where_sql} {order_sql} LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()

    items = [_serialize_item(dict(r)) for r in rows]
    return {
        "total": total,
        "page": effective_page,
        "page_size": page_size,
        "total_pages": total_pages,
        "items": items,
    }


# --- Routes: Direct Open & Reveal ---


@app.post("/api/items/{item_id}/open")
def open_item_file(item_id: int):
    """Open the catalog item directly in its default Windows application via os.startfile."""
    config = _get_config()
    item, file_path = _resolve_item_file_path(item_id, config)

    try:
        os.startfile(str(file_path))
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Windows no pudo abrir el archivo: {exc}",
        ) from exc

    return {
        "ok": True,
        "id": item["id"],
        "title": item["title"],
        "path": str(file_path),
    }


@app.post("/api/items/{item_id}/reveal")
def reveal_item_in_explorer(item_id: int):
    """Open Windows Explorer highlighting the file (`explorer /select,`)."""
    config = _get_config()
    item, file_path = _resolve_item_file_path(item_id, config)

    try:
        subprocess.Popen(f'explorer.exe /select,"{file_path}"', shell=False)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"No se pudo abrir el Explorador de Windows: {exc}",
        ) from exc

    return {
        "ok": True,
        "id": item["id"],
        "title": item["title"],
        "path": str(file_path),
    }


# --- Routes: Write Operations (SQLite Source of Truth + Drive JSON Backups) ---


@app.patch("/api/items/{item_id}/title")
def api_edit_item_title(item_id: int, body: UpdateTitleRequest):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return edit_item_title(config, item_id, body.title)
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.patch("/api/items/{item_id}/publication-date")
def api_edit_item_publication_date(item_id: int, body: UpdatePublicationDateRequest):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return edit_item_publication_date(config, item_id, body.publication_date)
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.patch("/api/items/{item_id}/chronological-year")
def api_edit_item_chronological_year(item_id: int, body: UpdateChronologicalYearRequest):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return edit_item_chronological_year(config, item_id, body.mode, body.year)
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.put("/api/series/rename")
def api_rename_series(body: RenameSeriesRequest):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return bulk_rename_series(
            config,
            body.old_source,
            body.new_source,
            body.wookieepedia_url,
            update_url=True,
        )
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.post("/api/items/{item_id}/reorder/preview")
def api_preview_reorder(item_id: int, body: ReorderRequest):
    config = _get_config()
    try:
        plan = plan_cascade_reorder(
            config,
            item_id=item_id,
            after_item_id=body.after_item_id,
            share_order_with_target=body.share_order_with_target,
        )
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return {k: v for k, v in plan.items() if not k.startswith("_")}


@app.post("/api/items/{item_id}/reorder")
def api_execute_reorder(item_id: int, body: ReorderRequest):
    config = _get_config()
    try:
        # Validate upfront before spawning background job so validation errors return HTTP 4xx directly
        plan = plan_cascade_reorder(
            config,
            item_id=item_id,
            after_item_id=body.after_item_id,
            share_order_with_target=body.share_order_with_target,
        )
        if not plan["can_execute"]:
            if plan["missing_sources"]:
                raise CatalogOpError(
                    f"Faltan {len(plan['missing_sources'])} archivo(s) en disco "
                    f"(ej. {plan['missing_sources'][0]}). Operación cancelada.",
                    409,
                )
            raise CatalogOpError(
                f"Colisión con archivo existente en disco "
                f"(ej. {plan['orphan_collisions'][0]}). Operación cancelada.",
                409,
            )
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    try:
        return job_manager.start_job(
            kind="reorder",
            initial_message="Iniciando reordenación en cascada…",
            worker=lambda cb: execute_cascade_reorder(
                config,
                item_id=item_id,
                after_item_id=body.after_item_id,
                share_order_with_target=body.share_order_with_target,
                progress_cb=cb,
            ),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/maintenance/reapply-dates")
def api_reapply_all_dates():
    config = _get_config()
    try:
        return job_manager.start_job(
            kind="reapply_dates",
            initial_message="Escaneando registros con fecha válida en SQLite…",
            worker=lambda cb: execute_reapply_all_dates(config, progress_cb=cb),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# --- Routes: Google Drive File ID Sync (Zero-Download, drive.readonly) ---


@app.get("/api/drive/status")
def api_drive_sync_status():
    """Inspect Google Drive OAuth readiness (`credentials.json` / `token_drive.json`) and ID coverage."""
    return get_drive_sync_status(_get_config())


@app.post("/api/drive/sync-ids")
def api_sync_drive_ids():
    """Start a background Zero-Download Drive API scan to populate `drive_file_id` in SQLite."""
    config = _get_config()
    credentials_path = get_credentials_path(config)
    if not credentials_path.exists():
        raise HTTPException(
            status_code=400,
            detail=(
                f"No se encontró credentials.json en la raíz del proyecto ({credentials_path}). "
                "Descarga tus credenciales OAuth de Aplicación de escritorio desde Google Cloud Console."
            ),
        )
    try:
        return job_manager.start_job(
            kind="drive_sync_ids",
            initial_message="Conectando con Google Drive API (ámbito drive.readonly)…",
            worker=lambda cb: sync_drive_file_ids(
                config, interactive=True, progress_cb=cb
            ),
        )
    except DriveSyncError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# --- Routes: One-Click Tablet Publisher to GitHub Pages (Paso 11) ---


@app.get("/api/github/status")
def api_github_publish_status():
    """Inspect `git.exe`, Git repo state, `origin` remote, pending changes & Drive ID coverage."""
    return get_github_publish_status(_get_config())


@app.post("/api/github/publish")
def api_github_publish(body: GitHubPublishRequest):
    """Run conflict-free Tablet <-> PC read_status merge, export `docs/`, commit & push to GitHub Pages."""
    config = _get_config()
    status = get_github_publish_status(config)
    if not status["git_found"]:
        raise HTTPException(
            status_code=400,
            detail=(
                "No se encontró git.exe ni en el PATH ni en GitHub Desktop "
                "(%LOCALAPPDATA%\\GitHubDesktop\\app-*\\resources\\app\\git\\cmd\\git.exe)."
            ),
        )
    if not status["is_git_repo"]:
        raise HTTPException(
            status_code=400,
            detail=(
                f"La carpeta {config.project_root} todavía no es un repositorio Git. "
                "Inicialízala y publícala primero con GitHub Desktop."
            ),
        )
    if not status["has_origin"]:
        raise HTTPException(
            status_code=400,
            detail=(
                "El repositorio local no tiene remoto 'origin'. "
                "Publícalo primero en GitHub con GitHub Desktop."
            ),
        )

    try:
        return job_manager.start_job(
            kind="github_publish",
            initial_message="Preparando publicación para Tablet en GitHub Pages…",
            worker=lambda cb: publish_to_github(
                config,
                include_source_backup=body.include_source_backup,
                progress_cb=cb,
            ),
        )
    except GitHubPublishError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/jobs/{job_id}")
def api_get_job_status(job_id: str):
    state = job_manager.get_job(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    return state


@app.post("/api/jobs/{job_id}/cancel")
def api_cancel_job(job_id: str):
    state = job_manager.cancel_job(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    return state


# --- Routes: Covers, Read Status & English Wookieepedia Enrichment (Bloque 2 / Fase 5) ---


_COVER_MIME_MAP = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


@app.get("/api/covers/{item_id}")
def api_get_cover(item_id: int):
    """Serve stored cover image from `<data_root>\\Portadas\\` (outside `Canon\\`)."""
    config = _get_config()
    with get_connection(config.db_path) as conn:
        row = conn.execute(
            "SELECT cover_path FROM catalog_items WHERE id = ?", (item_id,)
        ).fetchone()
    if row is None or not row["cover_path"]:
        raise HTTPException(status_code=404, detail="Este material no tiene portada asignada.")

    cover_file = resolve_cover_file(config, row["cover_path"])
    if cover_file is None or not cover_file.exists() or not cover_file.is_file():
        raise HTTPException(status_code=404, detail="No se encontró la imagen de portada en Portadas.")

    mime_type = (
        _COVER_MIME_MAP.get(cover_file.suffix.lower())
        or mimetypes.guess_type(str(cover_file))[0]
        or "image/jpeg"
    )
    return FileResponse(
        path=str(cover_file),
        media_type=mime_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.patch("/api/items/{item_id}/read-status")
def api_update_read_status(item_id: int, body: UpdateReadStatusRequest):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return edit_item_read_status(config, item_id, body.read_status)
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.patch("/api/items/{item_id}/metadata")
def api_update_item_metadata(item_id: int, body: UpdateItemMetadataRequest):
    """Update author, English Wookieepedia URL and/or cover image (manual upload, paste, or remote URL)."""
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return apply_item_metadata_and_cover(
            config,
            item_id,
            author=body.author,
            update_author=body.update_author,
            wookieepedia_url=body.wookieepedia_url,
            update_url=body.update_url,
            cover_image_url=body.cover_image_url,
            cover_base64=body.cover_base64,
            remove_cover=body.remove_cover,
            create_backup=True,
        )
    except EnricherError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.delete("/api/items/{item_id}/cover")
def api_delete_item_cover(item_id: int):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return apply_item_metadata_and_cover(
            config,
            item_id,
            remove_cover=True,
            create_backup=True,
        )
    except EnricherError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.post("/api/items/{item_id}/wookieepedia/preview")
def api_preview_wookieepedia_item(item_id: int, body: WookieepediaPreviewRequest):
    """Search English Wookieepedia (`starwars.fandom.com`) and return cover/author/URL preview."""
    config = _get_config()
    try:
        return preview_wookieepedia_for_item(
            config,
            item_id,
            custom_query=body.query,
            page_title=body.page_title,
            page_url=body.page_url,
        )
    except EnricherError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.get("/api/wookieepedia/image-proxy")
def api_wookieepedia_image_proxy(url: str = Query(..., min_length=10)):
    """Proxy Fandom CDN cover previews to avoid browser Referer issues (strictly Fandom hosts only)."""
    from app.wookieepedia_enricher import detect_image_format, download_remote_image

    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="URL de imagen inválida.") from exc
    if not (host.endswith("wikia.nocookie.net") or host.endswith("fandom.com")):
        raise HTTPException(
            status_code=400,
            detail="Solo se permite previsualizar imágenes procedentes de Fandom / Wookieepedia.",
        )
    try:
        img_bytes = download_remote_image(url)
    except EnricherError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    fmt = detect_image_format(img_bytes)
    mime = fmt[1] if fmt else "image/jpeg"
    return Response(
        content=img_bytes,
        media_type=mime,
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.post("/api/enrichment/batch/preview")
def api_preview_batch_enrichment(body: BatchEnrichRequest):
    config = _get_config()
    try:
        targets = query_batch_enrichment_targets(
            config,
            scope=body.scope,
            era=body.era,
            source=body.source,
            item_ids=body.item_ids,
            only_accessible=body.only_accessible,
            only_missing=body.only_missing,
            fetch_cover=body.fetch_cover,
            fetch_author=body.fetch_author,
            limit=body.limit,
        )
    except EnricherError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    est_seconds = round(len(targets) * (body.pause_seconds + 0.8))
    return {
        "count": len(targets),
        "estimated_seconds": est_seconds,
        "sample": [
            {
                "id": t["id"],
                "order_code": t["order_code"],
                "title": t["title"],
                "source": _normalize_source(t.get("source")),
                "has_cover": bool((t.get("cover_path") or "").strip()),
                "has_author": bool((t.get("author") or "").strip()),
            }
            for t in targets[:10]
        ],
    }


@app.post("/api/enrichment/batch")
def api_start_batch_enrichment(body: BatchEnrichRequest):
    config = _get_config()
    if not (body.fetch_cover or body.fetch_author or body.update_url):
        raise HTTPException(
            status_code=400,
            detail="Debes seleccionar al menos un campo a enriquecer (portada, autor o URL).",
        )
    try:
        # Quick validation before starting background job
        targets = query_batch_enrichment_targets(
            config,
            scope=body.scope,
            era=body.era,
            source=body.source,
            item_ids=body.item_ids,
            only_accessible=body.only_accessible,
            only_missing=body.only_missing,
            fetch_cover=body.fetch_cover,
            fetch_author=body.fetch_author,
            limit=body.limit,
        )
    except EnricherError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    if not targets:
        raise HTTPException(
            status_code=400,
            detail="No hay elementos que coincidan con los criterios seleccionados.",
        )

    try:
        return job_manager.start_job(
            kind="enrich_batch",
            initial_message=f"Preparando enriquecimiento de {len(targets)} material(es) desde Wookieepedia (EN)…",
            supports_cancel=True,
            worker=lambda cb, cancel_ev: execute_batch_enrichment(
                config,
                scope=body.scope,
                era=body.era,
                source=body.source,
                item_ids=body.item_ids,
                only_accessible=body.only_accessible,
                only_missing=body.only_missing,
                fetch_cover=body.fetch_cover,
                fetch_author=body.fetch_author,
                update_url=body.update_url,
                limit=body.limit,
                pause_seconds=body.pause_seconds,
                progress_cb=cb,
                cancel_event=cancel_ev,
            ),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# --- Routes: Maintenance Empty `.txt` Cleanup ---


@app.get("/api/maintenance/empty-txt/preview")
def api_preview_empty_txt():
    config = _get_config()
    return scan_empty_txt_files(config)


@app.post("/api/maintenance/empty-txt/cleanup")
def api_cleanup_empty_txt(body: EmptyTxtCleanupRequest):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return execute_empty_txt_cleanup(
            config,
            rel_paths=body.rel_paths,
            remove_db_item_ids=body.remove_db_item_ids,
        )
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


# --- Routes: Timeline Wookieepedia Calibration (Fase 6 / Paso 1) ---


@app.post("/api/timeline/sync")
def api_sync_timeline(body: TimelineSyncRequest):
    """Download English `Timeline_of_canon_media`, parse, cross-match against SQLite & backup."""
    config = _get_config()
    try:
        return job_manager.start_job(
            kind="timeline_sync",
            initial_message="Conectando con Wookieepedia (EN) para descargar Timeline_of_canon_media…",
            worker=lambda cb: sync_timeline_from_wookieepedia(
                config,
                preserve_reviewed=body.preserve_reviewed,
                progress_cb=cb,
            ),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/timeline/summary")
def api_timeline_summary():
    return get_timeline_summary(_get_config())


@app.get("/api/timeline/entries")
def api_list_timeline_entries(
    q: str | None = Query(default=None),
    status: Literal["all", "matched", "probable", "unreviewed", "ignored", "missing"] = Query(
        default="all"
    ),
    code: str | None = Query(default=None),
    has_date: Literal["all", "yes", "no"] = Query(default="all"),
    uncertain_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=10, le=500),
):
    return list_timeline_entries(
        _get_config(),
        q=q,
        status=status,
        code=code,
        has_date=has_date,
        uncertain_only=uncertain_only,
        page=page,
        page_size=page_size,
    )


@app.patch("/api/timeline/entries/{entry_id}")
def api_update_timeline_entry(entry_id: int, body: TimelineUpdateEntryRequest):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return update_timeline_entry(
            config,
            entry_id,
            status=body.status,
            matched_item_ids=body.matched_item_ids,
            confirm_probable=body.confirm_probable,
        )
    except TimelineSyncError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.post("/api/timeline/entries/bulk-action")
def api_bulk_timeline_action(body: TimelineBulkActionRequest):
    config = _get_config()
    _acquire_sync_write_lock()
    try:
        return bulk_update_timeline_entries(
            config,
            action=body.action,
            entry_ids=body.entry_ids,
            apply_to_filter=body.apply_to_filter,
            q=body.q,
            status=body.status,
            code=body.code,
            has_date=body.has_date,
            uncertain_only=body.uncertain_only,
        )
    except TimelineSyncError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        job_manager.write_lock.release()


@app.get("/api/timeline/search-catalog")
def api_search_catalog_for_timeline(
    q: str = Query(default=""),
    release_date: str | None = Query(default=None),
    mapped_type: str | None = Query(default=None),
    limit: int = Query(default=40, ge=5, le=100),
):
    return {
        "items": search_catalog_for_timeline_link(
            _get_config(),
            q=q,
            release_date=release_date,
            mapped_type=mapped_type,
            limit=limit,
        )
    }


@app.post("/api/timeline/check-updates")
def api_check_timeline_updates():
    """On-demand incremental check against English Wookieepedia preserving all previous states."""
    config = _get_config()
    try:
        return job_manager.start_job(
            kind="timeline_check",
            initial_message="Comprobando actualizaciones en Wookieepedia (EN) sin modificar tu catálogo…",
            worker=lambda cb: check_wookieepedia_updates(config, progress_cb=cb),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/timeline/updates")
def api_get_timeline_updates():
    """Return live Bloque A (new), Bloque B (order changes via LIS), and Bloque C (confirmed dates)."""
    return get_timeline_updates_report(_get_config())


@app.post("/api/timeline/reorder/preview")
def api_preview_timeline_block_reorder(body: TimelineBlockReorderRequest):
    """Dry-run preview for applying a Bloque B order change on a consolidated work block."""
    config = _get_config()
    try:
        plan = plan_block_cascade_reorder(
            config,
            item_ids=body.item_ids,
            after_item_id=body.after_item_id,
        )
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {k: v for k, v in plan.items() if not k.startswith("_")}


@app.post("/api/timeline/reorder/apply")
def api_apply_timeline_block_reorder(body: TimelineBlockReorderRequest):
    """Execute confirmed cascade reorder (reverse order, retries, 0.03s pause, SQLite + JSON backup)."""
    config = _get_config()
    try:
        plan = plan_block_cascade_reorder(
            config,
            item_ids=body.item_ids,
            after_item_id=body.after_item_id,
        )
        if not plan["can_execute"]:
            if plan["missing_sources"]:
                raise CatalogOpError(
                    f"Faltan {len(plan['missing_sources'])} archivo(s) en disco "
                    f"(ej. {plan['missing_sources'][0]}). Operación cancelada.",
                    409,
                )
            raise CatalogOpError(
                f"Colisión con archivo existente en disco "
                f"(ej. {plan['orphan_collisions'][0]}). Operación cancelada.",
                409,
            )
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    try:
        return job_manager.start_job(
            kind="timeline_block_reorder",
            initial_message="Aplicando reordenación cronológica en cascada (orden inverso)…",
            worker=lambda cb: execute_block_cascade_reorder(
                config,
                item_ids=body.item_ids,
                after_item_id=body.after_item_id,
                progress_cb=cb,
            ),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# --- Routes: Inbox (`Canon\Entrada`) ---


@app.get("/api/inbox")
def api_list_inbox():
    """Ensure `<data_root>\\Canon\\Entrada` exists and list pending files (names-only)."""
    config = _get_config()
    scan = scan_entrada_directory(config)
    return {
        **scan,
        "count": len(scan["files"]),
        "eras": list(config.eras),
        "types": [
            "Comic",
            "Novel",
            "Junior Novel",
            "Audiobook",
            "Short Story",
            "Film",
            "Television",
            "Videogame",
        ],
    }


@app.post("/api/inbox/open-folder")
def api_open_inbox_folder():
    config = _get_config()
    entrada_dir = ensure_entrada_dir(config)
    if not entrada_dir.exists():
        raise HTTPException(
            status_code=404,
            detail=f"No se pudo acceder a la carpeta de entrada: {entrada_dir}",
        )
    try:
        os.startfile(str(entrada_dir))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"ok": True, "path": str(entrada_dir)}


@app.post("/api/inbox/open-file")
def api_open_inbox_file(body: InboxFileActionRequest):
    config = _get_config()
    if Path(body.filename).name != body.filename:
        raise HTTPException(status_code=400, detail="Nombre de archivo inválido.")
    entrada_root = config.entrada_dir.resolve()
    file_path = (config.entrada_dir / body.filename).resolve()
    try:
        file_path.relative_to(entrada_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ruta fuera de Canon\\Entrada.") from exc
    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"Archivo no encontrado: {body.filename}")
    try:
        os.startfile(str(file_path))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Windows no pudo abrir el archivo: {exc}") from exc
    return {"ok": True, "path": str(file_path)}


@app.post("/api/inbox/ingest/preview")
def api_preview_inbox_ingest(body: InboxIngestRequest):
    config = _get_config()
    try:
        plan = plan_inbox_ingest(
            config,
            source_filename=body.source_filename,
            title=body.title,
            item_type=body.item_type,
            era=body.era,
            source=body.source,
            wookieepedia_url=body.wookieepedia_url,
            publication_date=body.publication_date,
            year_mode=body.year_mode,
            year_value=body.year,
            after_item_id=body.after_item_id,
            share_order_with_target=body.share_order_with_target,
        )
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {k: v for k, v in plan.items() if not k.startswith("_")}


@app.post("/api/inbox/ingest")
def api_execute_inbox_ingest(body: InboxIngestRequest):
    config = _get_config()
    try:
        plan = plan_inbox_ingest(
            config,
            source_filename=body.source_filename,
            title=body.title,
            item_type=body.item_type,
            era=body.era,
            source=body.source,
            wookieepedia_url=body.wookieepedia_url,
            publication_date=body.publication_date,
            year_mode=body.year_mode,
            year_value=body.year,
            after_item_id=body.after_item_id,
            share_order_with_target=body.share_order_with_target,
        )
        if not plan["can_execute"]:
            if plan["missing_sources"]:
                raise CatalogOpError(
                    f"Faltan {len(plan['missing_sources'])} archivo(s) en disco "
                    f"(ej. {plan['missing_sources'][0]}). Operación cancelada.",
                    409,
                )
            raise CatalogOpError(
                f"Colisión con archivo existente en disco "
                f"(ej. {plan['orphan_collisions'][0]}). Operación cancelada.",
                409,
            )
    except CatalogOpError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    try:
        return job_manager.start_job(
            kind="ingest",
            initial_message=f"Incorporando «{body.title}» al catálogo…",
            worker=lambda cb: execute_inbox_ingest(
                config,
                source_filename=body.source_filename,
                title=body.title,
                item_type=body.item_type,
                era=body.era,
                source=body.source,
                wookieepedia_url=body.wookieepedia_url,
                publication_date=body.publication_date,
                year_mode=body.year_mode,
                year_value=body.year,
                after_item_id=body.after_item_id,
                share_order_with_target=body.share_order_with_target,
                progress_cb=cb,
            ),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# --- Routes: On-Demand Excel Export & Backups ---


@app.get("/api/export/excel")
def api_export_excel():
    """Generate a brand-new `.xlsx` file from SQLite on demand (never modifies `--- ÍNDICE.xlsx`)."""
    config = _get_config()
    xlsx_bytes, filename = export_catalog_to_excel_bytes(config)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
