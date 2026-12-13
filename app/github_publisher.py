"""One-click GitHub Pages publisher and conflict-free Tablet <-> PC read_status synchronizer.

Locates `git.exe` automatically from system PATH or GitHub Desktop's bundled Git installation
(`%LOCALAPPDATA%\\GitHubDesktop\\app-*\\resources\\app\\git\\cmd\\git.exe`), pulls and merges
tablet read-status updates from `origin/<branch>:docs/read_status.json` into SQLite before
exporting `docs/`, and pushes changes cleanly to GitHub Pages.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.backup import create_json_backup
from app.config import AppConfig
from app.database import get_connection, init_db
from app.drive_ids import DriveSyncError, get_token_path, sync_drive_file_ids
from app.tablet_export import _parse_iso_timestamp, export_tablet_bundle

ProgressCallback = Callable[[int, int, str], None]

_VERSION_RE = re.compile(r"app-(\d+(?:\.\d+)*)", re.IGNORECASE)
_GITHUB_REMOTE_RE = re.compile(
    r"github\.com[:/](?P<owner>[^/\s]+)/(?P<repo>[^/\s]+?)(?:\.git)?$",
    re.IGNORECASE,
)

# Extra hard-stop guard so secrets/DBs can never be pushed even if force-tracked
_FORBIDDEN_STAGE_EXACT = frozenset(
    {
        "credentials.json",
        "token_drive.json",
        "server.log",
    }
)
_FORBIDDEN_STAGE_PREFIXES = (".venv/", "venv/", "_backups/")
_FORBIDDEN_STAGE_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")


class GitHubPublishError(Exception):
    """Raised when Git discovery, fetch/rebase, or push fails."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_app_version_key(folder: Path) -> tuple[tuple[int, ...], float]:
    match = _VERSION_RE.match(folder.name)
    if match:
        nums = tuple(int(part) for part in match.group(1).split("."))
    else:
        nums = ()
    try:
        mtime = folder.stat().st_mtime
    except OSError:
        mtime = 0.0
    return (nums, mtime)


def find_git_executable() -> str | None:
    """Locate `git.exe`: first in system PATH, then inside GitHub Desktop's latest `app-*` folder."""
    for candidate_name in ("git", "git.exe"):
        found = shutil.which(candidate_name)
        if found:
            return found

    local_app_data = os.environ.get("LOCALAPPDATA")
    base_local = (
        Path(local_app_data)
        if local_app_data
        else (Path.home() / "AppData" / "Local")
    )

    gh_desktop_root = base_local / "GitHubDesktop"
    if gh_desktop_root.is_dir():
        app_dirs = [
            p
            for p in gh_desktop_root.glob("app-*")
            if p.is_dir()
        ]
        app_dirs.sort(key=_parse_app_version_key, reverse=True)
        for app_dir in app_dirs:
            git_cmd = app_dir / "resources" / "app" / "git" / "cmd" / "git.exe"
            if git_cmd.is_file():
                return str(git_cmd)

    # Standard Git for Windows fallbacks
    for fallback in (
        Path(r"C:\Program Files\Git\cmd\git.exe"),
        Path(r"C:\Program Files (x86)\Git\cmd\git.exe"),
    ):
        if fallback.is_file():
            return str(fallback)

    return None


def _run_git(
    git_exe: str,
    cwd: Path,
    args: list[str],
    *,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        [git_exe, *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        creationflags=creationflags,
    )


def derive_pages_url(github_repo: str, origin_url: str | None = None) -> str:
    """Derive the GitHub Pages URL (e.g. `https://rpavia1.github.io/catalogo-star-wars/`)."""
    owner = ""
    repo = ""

    if origin_url:
        m = _GITHUB_REMOTE_RE.search(origin_url.strip())
        if m:
            owner = m.group("owner")
            repo = m.group("repo")

    if not owner or not repo:
        parts = [p for p in (github_repo or "").strip().split("/") if p]
        if len(parts) >= 2:
            owner, repo = parts[0], parts[1]

    if not owner or not repo:
        return "https://rpavia1.github.io/catalogo-star-wars/"

    if repo.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner}.github.io/"
    return f"https://{owner}.github.io/{repo}/"


def _parse_porcelain_changes(stdout: str) -> tuple[int, int]:
    """Return `(docs_changes_count, other_changes_count)` from `git status --porcelain`."""
    docs_count = 0
    other_count = 0
    for line in stdout.splitlines():
        if not line.strip():
            continue
        # Porcelain format: XY <path> (or XY <old> -> <new>)
        path_part = line[3:].strip().strip('"')
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip().strip('"')
        norm = path_part.replace("\\", "/")
        if norm == "docs" or norm.startswith("docs/"):
            docs_count += 1
        else:
            other_count += 1
    return docs_count, other_count


def _is_forbidden_staged_path(rel_path: str) -> bool:
    norm = rel_path.strip().strip('"').replace("\\", "/").lstrip("./")
    low = norm.lower()
    if low in _FORBIDDEN_STAGE_EXACT:
        return True
    if any(low.startswith(pref) for pref in _FORBIDDEN_STAGE_PREFIXES):
        return True
    if any(low.endswith(suf) for suf in _FORBIDDEN_STAGE_SUFFIXES):
        return True
    if low.startswith("token") and low.endswith(".json"):
        return True
    return False


def _normalize_read_status_json(raw_obj: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw_obj, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for key, val in raw_obj.items():
        if not isinstance(val, dict):
            continue
        if not isinstance(val.get("read"), bool):
            continue
        out[str(key)] = {
            "read": val["read"],
            "updated_at": str(val.get("updated_at") or "").strip(),
        }
    return out


def merge_read_status_map_into_db(
    config: AppConfig,
    incoming_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Import newer tablet `read_status` entries into SQLite and save a JSON backup if changed."""
    if not incoming_map:
        return {"imported_count": 0, "imported_items": [], "backup_path": None}

    init_db(config.db_path)
    now = _now_utc_iso()
    imported_items: list[dict[str, Any]] = []

    with get_connection(config.db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, order_code, title, read_status, read_status_updated_at,
                   created_at, updated_at
            FROM catalog_items
            """
        ).fetchall()
        rows_by_id = {int(r["id"]): r for r in rows}

        updates: list[tuple[str, str, str, int]] = []
        for id_str, entry in incoming_map.items():
            if not id_str.isdigit():
                continue
            item_id = int(id_str)
            row = rows_by_id.get(item_id)
            if row is None:
                continue

            remote_read = bool(entry["read"])
            remote_iso = (entry.get("updated_at") or "").strip()
            remote_ts = _parse_iso_timestamp(remote_iso)
            if remote_ts <= 0.0:
                continue

            local_status = (row["read_status"] or "unread").strip().lower()
            local_iso = (row["read_status_updated_at"] or "").strip()
            if not local_iso and local_status == "read":
                local_iso = (row["updated_at"] or row["created_at"] or "").strip()
            local_ts = _parse_iso_timestamp(local_iso)

            if remote_ts > local_ts:
                target_status = "read" if remote_read else "unread"
                updates.append((target_status, remote_iso, now, item_id))
                imported_items.append(
                    {
                        "id": item_id,
                        "order_code": row["order_code"],
                        "title": row["title"],
                        "old_status": local_status,
                        "new_status": target_status,
                        "updated_at": remote_iso,
                    }
                )

        if updates:
            conn.executemany(
                """
                UPDATE catalog_items
                SET read_status = ?, read_status_updated_at = ?, updated_at = ?
                WHERE id = ?
                """,
                updates,
            )
            conn.commit()

    backup_path: str | None = None
    if imported_items:
        try:
            saved = create_json_backup(
                config, reason=f"tablet_read_sync:{len(imported_items)}"
            )
            backup_path = str(saved) if saved else None
        except OSError:
            backup_path = None

    return {
        "imported_count": len(imported_items),
        "imported_items": imported_items[:30],
        "backup_path": backup_path,
    }


def _count_missing_drive_ids(config: AppConfig) -> tuple[int, int]:
    """Return `(accessible_total, missing_drive_ids)` from SQLite."""
    init_db(config.db_path)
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
    return accessible_total, max(0, accessible_total - linked_count)


def get_github_publish_status(config: AppConfig) -> dict[str, Any]:
    """Inspect Git binary, repository state, `origin` remote, pending changes, and Drive ID status."""
    git_exe = find_git_executable()
    accessible_total, missing_drive_ids = _count_missing_drive_ids(config)
    drive_token_exists = get_token_path(config).exists()

    base: dict[str, Any] = {
        "git_found": git_exe is not None,
        "git_path": git_exe,
        "git_version": None,
        "is_git_repo": False,
        "branch": None,
        "has_origin": False,
        "origin_url": None,
        "github_repo": config.github_repo,
        "pages_url": derive_pages_url(config.github_repo),
        "has_changes": False,
        "docs_changes_count": 0,
        "other_changes_count": 0,
        "accessible_total": accessible_total,
        "missing_drive_ids": missing_drive_ids,
        "drive_token_exists": drive_token_exists,
        "ready_to_publish": False,
    }

    if not git_exe:
        return base

    ver_res = _run_git(git_exe, config.project_root, ["--version"], timeout=15)
    if ver_res.returncode == 0:
        base["git_version"] = ver_res.stdout.strip()

    repo_res = _run_git(
        git_exe, config.project_root, ["rev-parse", "--is-inside-work-tree"], timeout=15
    )
    if repo_res.returncode != 0 or repo_res.stdout.strip().lower() != "true":
        return base
    base["is_git_repo"] = True

    branch_res = _run_git(
        git_exe, config.project_root, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=15
    )
    branch = branch_res.stdout.strip() if branch_res.returncode == 0 else ""
    if not branch or branch == "HEAD":
        # Fallback for freshly initialized repo with no commits yet
        sym_res = _run_git(
            git_exe, config.project_root, ["symbolic-ref", "--short", "HEAD"], timeout=15
        )
        branch = sym_res.stdout.strip() if sym_res.returncode == 0 else "main"
    base["branch"] = branch

    origin_res = _run_git(
        git_exe, config.project_root, ["remote", "get-url", "origin"], timeout=15
    )
    if origin_res.returncode == 0 and origin_res.stdout.strip():
        origin_url = origin_res.stdout.strip()
        base["has_origin"] = True
        base["origin_url"] = origin_url
        base["pages_url"] = derive_pages_url(config.github_repo, origin_url)

    status_res = _run_git(
        git_exe, config.project_root, ["status", "--porcelain"], timeout=30
    )
    if status_res.returncode == 0:
        docs_cnt, other_cnt = _parse_porcelain_changes(status_res.stdout)
        base["docs_changes_count"] = docs_cnt
        base["other_changes_count"] = other_cnt
        base["has_changes"] = (docs_cnt + other_cnt) > 0

    base["ready_to_publish"] = bool(
        base["git_found"] and base["is_git_repo"] and base["has_origin"]
    )
    return base


def _resolve_remote_ref(git_exe: str, cwd: Path, branch: str) -> str | None:
    """Return `origin/<branch>` if it exists after fetch, falling back to `origin/main`."""
    candidates = [f"origin/{branch}"]
    if branch != "main":
        candidates.append("origin/main")
    for ref in candidates:
        res = _run_git(git_exe, cwd, ["rev-parse", "--verify", "--quiet", ref], timeout=15)
        if res.returncode == 0:
            return ref
    return None


def _get_ahead_behind(git_exe: str, cwd: Path, remote_ref: str) -> tuple[int, int]:
    """Return `(ahead, behind)` relative to `remote_ref`."""
    res = _run_git(
        git_exe,
        cwd,
        ["rev-list", "--left-right", "--count", f"HEAD...{remote_ref}"],
        timeout=15,
    )
    if res.returncode != 0:
        return (0, 0)
    parts = res.stdout.strip().split()
    if len(parts) != 2:
        return (0, 0)
    try:
        return (int(parts[0]), int(parts[1]))
    except ValueError:
        return (0, 0)


def _is_file_tracked(git_exe: str, cwd: Path, rel_path: str) -> bool:
    res = _run_git(
        git_exe, cwd, ["ls-files", "--error-unmatch", "--", rel_path], timeout=15
    )
    return res.returncode == 0


def publish_to_github(
    config: AppConfig,
    *,
    include_source_backup: bool = False,
    progress_cb: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Execute the 4-stage conflict-free publish pipeline from PC to GitHub Pages."""
    total_steps = 5
    warnings: list[str] = []

    if progress_cb:
        progress_cb(0, total_steps, "Comprobando Git y configuración del repositorio…")

    status = get_github_publish_status(config)
    if not status["git_found"]:
        raise GitHubPublishError(
            "No se encontró git.exe ni en el PATH del sistema ni en GitHub Desktop "
            "(%LOCALAPPDATA%\\GitHubDesktop\\app-*\\resources\\app\\git\\cmd\\git.exe).",
            status_code=400,
        )
    if not status["is_git_repo"]:
        raise GitHubPublishError(
            f"La carpeta del proyecto ({config.project_root}) todavía no es un repositorio Git. "
            "Inicialízala y publícala primero con GitHub Desktop.",
            status_code=400,
        )
    if not status["has_origin"]:
        raise GitHubPublishError(
            "El repositorio Git local no tiene un remoto 'origin' configurado. "
            "Publícalo primero en GitHub con GitHub Desktop.",
            status_code=400,
        )

    git_exe = str(status["git_path"])
    cwd = config.project_root
    branch = status["branch"] or "main"
    pages_url = status["pages_url"]

    # ------------------------------------------------------------------
    # Stage 1: Sync missing Google Drive IDs (if pending and authorized)
    # ------------------------------------------------------------------
    drive_sync_summary: dict[str, Any] | None = None
    if status["missing_drive_ids"] > 0 and status["drive_token_exists"]:
        if progress_cb:
            progress_cb(
                1,
                total_steps,
                f"Sincronizando {status['missing_drive_ids']} ID(s) pendientes desde Google Drive…",
            )
        try:
            drive_sync_summary = sync_drive_file_ids(
                config,
                interactive=False,
                progress_cb=None,
            )
        except DriveSyncError as exc:
            warnings.append(f"Sincronización automática de Drive omitida: {exc}")
    else:
        if progress_cb:
            progress_cb(
                1,
                total_steps,
                "IDs de Google Drive al día (o sin token_drive.json).",
            )

    # ------------------------------------------------------------------
    # Stage 2: Fetch origin & merge tablet `docs/read_status.json` into SQLite
    #          BEFORE modifying `docs/`, then align branch cleanly.
    # ------------------------------------------------------------------
    if progress_cb:
        progress_cb(
            2,
            total_steps,
            "Descargando estado remoto (git fetch origin) y fusionando lecturas de la tablet…",
        )

    fetch_res = _run_git(git_exe, cwd, ["fetch", "origin"], timeout=120)
    if fetch_res.returncode != 0:
        detail = (fetch_res.stderr or fetch_res.stdout or "").strip()
        raise GitHubPublishError(
            f"Error en `git fetch origin`: {detail or 'no se pudo conectar con GitHub.'}",
            status_code=502,
        )

    remote_ref = _resolve_remote_ref(git_exe, cwd, branch)
    combined_incoming_reads: dict[str, dict[str, Any]] = {}

    # Also inspect local docs/read_status.json if present on disk so no timestamp is lost
    local_rs_path = cwd / "docs" / "read_status.json"
    if local_rs_path.is_file():
        try:
            local_rs_data = _normalize_read_status_json(
                json.loads(local_rs_path.read_text(encoding="utf-8"))
            )
            combined_incoming_reads.update(local_rs_data)
        except (OSError, ValueError):
            pass

    if remote_ref:
        show_res = _run_git(
            git_exe, cwd, ["show", f"{remote_ref}:docs/read_status.json"], timeout=30
        )
        if show_res.returncode == 0 and show_res.stdout.strip():
            try:
                remote_rs_data = _normalize_read_status_json(json.loads(show_res.stdout))
                for item_id_str, entry in remote_rs_data.items():
                    cur = combined_incoming_reads.get(item_id_str)
                    if cur is None or _parse_iso_timestamp(entry["updated_at"]) >= _parse_iso_timestamp(
                        cur["updated_at"]
                    ):
                        combined_incoming_reads[item_id_str] = entry
            except ValueError:
                warnings.append(
                    f"No se pudo interpretar {remote_ref}:docs/read_status.json como JSON válido."
                )

    tablet_merge = merge_read_status_map_into_db(config, combined_incoming_reads)

    # Align remote history BEFORE exporting fresh `docs/` so `git pull --rebase --autostash`
    # can NEVER hit a merge conflict on generated `docs/read_status.json` or `docs/catalog_data.json`.
    rebased = False
    if remote_ref:
        _, behind = _get_ahead_behind(git_exe, cwd, remote_ref)
        if behind > 0:
            # Cleanly reset tracked generated JSON files (already merged into SQLite above)
            # before autostashing & rebasing onto origin.
            for gen_rel in ("docs/read_status.json", "docs/catalog_data.json"):
                if _is_file_tracked(git_exe, cwd, gen_rel):
                    _run_git(git_exe, cwd, ["checkout", "HEAD", "--", gen_rel], timeout=30)

            remote_branch_name = remote_ref.split("/", 1)[1]
            pull_res = _run_git(
                git_exe,
                cwd,
                ["pull", "--rebase", "--autostash", "origin", remote_branch_name],
                timeout=120,
            )
            if pull_res.returncode != 0:
                _run_git(git_exe, cwd, ["rebase", "--abort"], timeout=30)
                detail = (pull_res.stderr or pull_res.stdout or "").strip()
                raise GitHubPublishError(
                    "No se pudo alinear el historial con `git pull --rebase --autostash` "
                    f"(rebase abortado de forma segura): {detail}",
                    status_code=409,
                )
            rebased = True

    # ------------------------------------------------------------------
    # Stage 3: Export unified `docs/catalog_data.json`, `docs/read_status.json` & `docs/covers/`
    # ------------------------------------------------------------------
    if progress_cb:
        progress_cb(
            3,
            total_steps,
            "Exportando docs/catalog_data.json, docs/read_status.json y portadas…",
        )

    export_summary = export_tablet_bundle(
        config,
        sync_covers=True,
        clean_orphan_covers=True,
        merge_existing_read_status=False,
        progress_cb=None,
    )

    # ------------------------------------------------------------------
    # Stage 4: Stage, verify no secrets, commit & push to GitHub
    # ------------------------------------------------------------------
    if progress_cb:
        progress_cb(
            4,
            total_steps,
            "Preparando commit y subiendo cambios a GitHub Pages…",
        )

    if include_source_backup:
        add_res = _run_git(git_exe, cwd, ["add", "-A"], timeout=60)
    else:
        add_res = _run_git(git_exe, cwd, ["add", "-A", "--", "docs/"], timeout=60)

    if add_res.returncode != 0:
        detail = (add_res.stderr or add_res.stdout or "").strip()
        raise GitHubPublishError(f"Error en `git add`: {detail}", status_code=500)

    staged_res = _run_git(
        git_exe, cwd, ["diff", "--cached", "--name-status"], timeout=30
    )
    if staged_res.returncode != 0:
        raise GitHubPublishError(
            f"No se pudo inspeccionar los archivos preparados para commit: {staged_res.stderr.strip()}",
            status_code=500,
        )

    staged_entries: list[str] = []
    forbidden_detected: list[str] = []
    for line in staged_res.stdout.splitlines():
        if not line.strip():
            continue
        staged_entries.append(line.strip())
        parts = line.split("\t")
        for p in parts[1:]:
            if _is_forbidden_staged_path(p):
                forbidden_detected.append(p)

    if forbidden_detected:
        _run_git(git_exe, cwd, ["reset", "HEAD", "--", *forbidden_detected], timeout=30)
        raise GitHubPublishError(
            "Publicación cancelada por seguridad: se detectaron archivos sensibles preparados para commit "
            f"({', '.join(forbidden_detected)}). Revisa .gitignore antes de reintentar.",
            status_code=400,
        )

    commit_sha: str | None = None
    commit_message: str | None = None

    if staged_entries:
        commit_message = f"Actualización catálogo tablet {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        commit_res = _run_git(
            git_exe, cwd, ["commit", "-m", commit_message], timeout=60
        )
        if commit_res.returncode != 0:
            detail = (commit_res.stderr or commit_res.stdout or "").strip()
            raise GitHubPublishError(
                f"Error en `git commit`: {detail}",
                status_code=500,
            )
        sha_res = _run_git(git_exe, cwd, ["rev-parse", "--short", "HEAD"], timeout=15)
        if sha_res.returncode == 0:
            commit_sha = sha_res.stdout.strip()

    ahead_now = 0
    if remote_ref:
        ahead_now, _ = _get_ahead_behind(git_exe, cwd, remote_ref)
    needs_push = bool(commit_sha) or (remote_ref is None) or (ahead_now > 0)

    pushed = False
    if needs_push:
        push_res = _run_git(
            git_exe, cwd, ["push", "-u", "origin", branch], timeout=120
        )
        if push_res.returncode != 0:
            detail = (push_res.stderr or push_res.stdout or "").strip()
            raise GitHubPublishError(
                f"Error en `git push origin {branch}`: {detail}",
                status_code=502,
            )
        pushed = True

    if commit_sha and pushed:
        summary_msg = (
            f"Publicado en GitHub Pages ({len(staged_entries)} archivo(s) en commit {commit_sha})."
        )
    elif pushed:
        summary_msg = "Commits locales pendientes subidos correctamente a GitHub Pages."
    else:
        summary_msg = "Catálogo ya al día en GitHub Pages (no hubo archivos nuevos que subir)."

    if progress_cb:
        progress_cb(total_steps, total_steps, summary_msg)

    return {
        "ok": True,
        "message": summary_msg,
        "branch": branch,
        "pages_url": pages_url,
        "include_source_backup": include_source_backup,
        "rebased": rebased,
        "commit_sha": commit_sha,
        "commit_message": commit_message,
        "committed_files_count": len(staged_entries),
        "committed_files_sample": staged_entries[:25],
        "pushed": pushed,
        "tablet_reads_imported": tablet_merge["imported_count"],
        "tablet_reads_sample": tablet_merge["imported_items"][:10],
        "tablet_backup_path": tablet_merge["backup_path"],
        "drive_sync": (
            {
                "ran": True,
                "newly_linked": drive_sync_summary["newly_linked"],
                "linked_total": drive_sync_summary["linked_total"],
                "pending_count": drive_sync_summary["pending_count"],
            }
            if drive_sync_summary
            else {
                "ran": False,
                "missing_drive_ids": status["missing_drive_ids"],
            }
        ),
        "export": {
            "total_items": export_summary["total_items"],
            "accessible_items": export_summary["accessible_items"],
            "with_drive_file_id": export_summary["with_drive_file_id"],
            "read_entries": export_summary["read_entries"],
            "read_true_count": export_summary["read_true_count"],
            "covers_total": export_summary["covers_total"],
            "covers_copied": export_summary["covers_copied"],
            "covers_removed": export_summary["covers_removed"],
        },
        "warnings": warnings,
    }
