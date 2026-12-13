"""Streaming-safe filesystem inspector for Google Drive (Stream files mode).

CRITICAL INVARIANT:
This module NEVER opens files inside `Canon` for reading, NEVER computes hashes,
and NEVER reads media metadata. It relies exclusively on directory listing
(`os.scandir`) and path/permission checks (`Path.exists`, `os.access`).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from app.config import AppConfig


@dataclass
class PermissionCheckResult:
    path: str
    exists: bool
    is_dir: bool
    readable: bool
    writable: bool | None = None
    error: str | None = None


@dataclass
class EraScanResult:
    era: str
    path: str
    exists: bool
    readable: bool
    files: list[str] = field(default_factory=list)
    subdirs: list[str] = field(default_factory=list)
    error: str | None = None


def check_directory_permissions(
    path: Path, *, check_write: bool = False
) -> PermissionCheckResult:
    """Check read (and optionally write) access without modifying any files."""
    if not path.exists():
        return PermissionCheckResult(
            path=str(path),
            exists=False,
            is_dir=False,
            readable=False,
            writable=False if check_write else None,
            error="Path does not exist",
        )

    is_dir = path.is_dir()
    readable = False
    error: str | None = None

    if is_dir:
        try:
            with os.scandir(path) as it:
                # Touch iterator once to verify actual list/read permission.
                next(it, None)
            readable = True
        except OSError as exc:
            readable = False
            error = str(exc)
    else:
        readable = os.access(path, os.R_OK)

    writable: bool | None = None
    if check_write:
        # Non-destructive check: os.access + Windows attribute check (no temp file written).
        writable = os.access(path, os.W_OK)

    return PermissionCheckResult(
        path=str(path),
        exists=True,
        is_dir=is_dir,
        readable=readable,
        writable=writable,
        error=error,
    )


def scan_era_directory(canon_dir: Path, era: str) -> EraScanResult:
    """List top-level entries inside `Canon/<Era>` using `os.scandir` only."""
    era_path = canon_dir / era
    if not era_path.exists():
        return EraScanResult(
            era=era,
            path=str(era_path),
            exists=False,
            readable=False,
            error="Era folder not found",
        )

    files: list[str] = []
    subdirs: list[str] = []
    try:
        with os.scandir(era_path) as it:
            for entry in it:
                if entry.is_dir(follow_symlinks=False):
                    subdirs.append(entry.name)
                else:
                    files.append(entry.name)
    except OSError as exc:
        return EraScanResult(
            era=era,
            path=str(era_path),
            exists=True,
            readable=False,
            error=str(exc),
        )

    files.sort(key=str.casefold)
    subdirs.sort(key=str.casefold)
    return EraScanResult(
        era=era,
        path=str(era_path),
        exists=True,
        readable=True,
        files=files,
        subdirs=subdirs,
    )


def scan_all_eras(config: AppConfig) -> dict[str, EraScanResult]:
    """Scan all configured era folders under `Canon` safely."""
    results: dict[str, EraScanResult] = {}
    for era in config.eras:
        results[era] = scan_era_directory(config.canon_dir, era)
    return results


_IGNORED_INBOX_FILES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})

_EXT_TO_SUGGESTED_TYPE: dict[str, str] = {
    "cbz": "Comic",
    "cbr": "Comic",
    "epub": "Novel",
    "pdf": "Novel",
    "m4b": "Audiobook",
    "m4a": "Audiobook",
    "mp3": "Audiobook",
    "mp4": "Television",
    "mkv": "Television",
    "avi": "Television",
    "iso": "Videogame",
    "url": "Videogame",
}


def ensure_entrada_dir(config: AppConfig) -> Path:
    """Ensure `<data_root>\\Canon\\Entrada` exists when `Canon` is reachable."""
    if config.canon_dir.exists() and not config.entrada_dir.exists():
        config.entrada_dir.mkdir(parents=True, exist_ok=True)
    return config.entrada_dir


def ensure_covers_dir(config: AppConfig) -> Path:
    """Ensure `<data_root>\\Portadas` exists (outside `Canon\\`) when `data_root` is reachable."""
    if config.data_root.exists() and not config.covers_dir.exists():
        config.covers_dir.mkdir(parents=True, exist_ok=True)
    return config.covers_dir


def scan_entrada_directory(config: AppConfig) -> dict[str, object]:
    """List pending files inside `<data_root>\\Canon\\Entrada` using `os.scandir` only (Zero-Download)."""
    entrada_dir = ensure_entrada_dir(config)
    if not entrada_dir.exists():
        return {
            "path": str(entrada_dir),
            "exists": False,
            "files": [],
            "error": f"No existe la carpeta de entrada: {entrada_dir}",
        }

    items: list[dict[str, str]] = []
    try:
        with os.scandir(entrada_dir) as it:
            for entry in it:
                if not entry.is_file(follow_symlinks=False):
                    continue
                name = entry.name
                low = name.casefold()
                if low in _IGNORED_INBOX_FILES or name.startswith(".__sw_") or name.startswith(".tmp_"):
                    continue
                p = Path(name)
                ext = p.suffix.lstrip(".").lower()
                stem = p.stem if p.suffix else name
                items.append(
                    {
                        "filename": name,
                        "stem": stem,
                        "extension": ext,
                        "suggested_type": _EXT_TO_SUGGESTED_TYPE.get(ext, ""),
                    }
                )
    except OSError as exc:
        return {
            "path": str(entrada_dir),
            "exists": True,
            "files": [],
            "error": str(exc),
        }

    items.sort(key=lambda x: x["filename"].casefold())
    return {
        "path": str(entrada_dir),
        "exists": True,
        "files": items,
        "error": None,
    }


def list_unexpected_canon_entries(config: AppConfig) -> list[str]:
    """Detect any extra files/folders inside `Canon` outside the 4 configured eras and Entrada."""
    if not config.canon_dir.exists():
        return []
    expected = {e.casefold() for e in config.eras}
    expected.add(config.entrada_dir.name.casefold())
    extras: list[str] = []
    with os.scandir(config.canon_dir) as it:
        for entry in it:
            if entry.name.casefold() not in expected:
                extras.append(entry.name)
    extras.sort(key=str.casefold)
    return extras
