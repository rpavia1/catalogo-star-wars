"""Dynamic path configuration loader (UTF-8, pathlib-based, zero hardcoded paths)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ERAS = (
    "I) The High Republic",
    "II) Fall of the Republic",
    "III) Imperial Era",
    "IV) New Republic Era",
)
DEFAULT_GITHUB_REPO = "rpavia1/catalogo-star-wars"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = PROJECT_ROOT / "config.json"


@dataclass(frozen=True)
class AppConfig:
    project_root: Path
    data_root: Path
    canon_dir: Path
    entrada_dir: Path
    index_path: Path
    index_sheet: str
    eras: tuple[str, ...]
    db_dir: Path
    db_path: Path
    covers_dir: Path
    github_repo: str = DEFAULT_GITHUB_REPO


def _resolve_local_app_data() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "StarWarsCatalog"
    return Path.home() / "AppData" / "Local" / "StarWarsCatalog"


def _resolve_index_path(data_root: Path, configured_name: str | None) -> Path:
    candidates: list[str] = []
    if configured_name:
        candidates.append(configured_name)
    for fallback in ("ÍNDICE.xlsx", "--- ÍNDICE.xlsx"):
        if fallback not in candidates:
            candidates.append(fallback)

    for name in candidates:
        candidate_path = data_root / name
        if candidate_path.exists():
            return candidate_path

    # Return primary expected path even if missing so callers report it clearly.
    return data_root / candidates[0]


def load_config(config_path: Path | None = None) -> AppConfig:
    path = config_path or CONFIG_FILE
    if not path.exists():
        raise FileNotFoundError(f"Configuration file not found: {path}")

    with path.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)

    data_root_str = raw.get("data_root")
    if not data_root_str or not isinstance(data_root_str, str):
        raise ValueError("config.json must define a non-empty string 'data_root'.")

    data_root = Path(data_root_str)
    canon_dir = data_root / raw.get("canon_dir", "Canon")
    entrada_dir = canon_dir / raw.get("entrada_dir", "Entrada")
    index_path = _resolve_index_path(data_root, raw.get("index_filename"))
    index_sheet = str(raw.get("index_sheet", "ÍNDICE"))
    eras = tuple(raw.get("eras", DEFAULT_ERAS))

    db_dir = _resolve_local_app_data()
    db_path = db_dir / "catalog.db"
    covers_dir = data_root / raw.get("covers_dir", "Portadas")
    github_repo = str(raw.get("github_repo") or DEFAULT_GITHUB_REPO).strip() or DEFAULT_GITHUB_REPO

    return AppConfig(
        project_root=PROJECT_ROOT,
        data_root=data_root,
        canon_dir=canon_dir,
        entrada_dir=entrada_dir,
        index_path=index_path,
        index_sheet=index_sheet,
        eras=eras,
        db_dir=db_dir,
        db_path=db_path,
        covers_dir=covers_dir,
        github_repo=github_repo,
    )


def save_data_root(new_data_root: str, config_path: Path | None = None) -> AppConfig:
    """Update `data_root` in config.json (UTF-8) preserving all other keys."""
    cleaned = new_data_root.strip()
    if not cleaned:
        raise ValueError("La ruta data_root no puede estar vacía.")

    path = config_path or CONFIG_FILE
    raw: dict[str, object] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)

    raw["data_root"] = cleaned
    with path.open("w", encoding="utf-8") as fh:
        json.dump(raw, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    return load_config(path)

