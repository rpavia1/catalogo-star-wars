"""Zero-Download Windows CreationTime utilities using native Win32 API via `ctypes`.

CRITICAL INVARIANT (Google Drive Stream Files / 279 GB):
- NEVER opens files with read access (`GENERIC_READ` / `FILE_READ_DATA` / `open()`).
- Opens handles exclusively with `FILE_WRITE_ATTRIBUTES = 0x0100`, `OPEN_EXISTING`,
  and `FILE_FLAG_BACKUP_SEMANTICS`, then calls `SetFileTime` for `CreationTime` ONLY.
- Reads timestamps strictly via `GetFileAttributesExW` (metadata-only, no data handle).
- Includes automatic retries for Google Drive sync locks (`WinError 32` / `PermissionError`).
"""

from __future__ import annotations

import ctypes
import os
import re
import time
import uuid
from ctypes import wintypes
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# Win32 constants
FILE_WRITE_ATTRIBUTES = 0x0100
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
FILE_SHARE_ALL = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
GET_FILEEX_INFO_STANDARD = 0

# Retryable Win32 error codes when Google Drive temporarily holds a lock
ERROR_ACCESS_DENIED = 5
ERROR_SHARING_VIOLATION = 32
ERROR_LOCK_VIOLATION = 33
RETRYABLE_WINERRORS = frozenset(
    {ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION}
)

# File attribute bitmasks (for informational verification only)
_ATTR_FLAGS = (
    (0x00000001, "READONLY"),
    (0x00000020, "ARCHIVE"),
    (0x00000400, "REPARSE_POINT"),
    (0x00001000, "OFFLINE"),
    (0x00080000, "PINNED"),
    (0x00100000, "UNPINNED"),
    (0x00040000, "RECALL_ON_OPEN"),
    (0x00400000, "RECALL_ON_DATA_ACCESS"),
)

_WINDOWS_EPOCH_UTC = datetime(1601, 1, 1, tzinfo=timezone.utc)
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class WIN32_FILE_ATTRIBUTE_DATA(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", FILETIME),
        ("ftLastAccessTime", FILETIME),
        ("ftLastWriteTime", FILETIME),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
    ]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,  # lpFileName
    wintypes.DWORD,    # dwDesiredAccess
    wintypes.DWORD,    # dwShareMode
    wintypes.LPVOID,   # lpSecurityAttributes
    wintypes.DWORD,    # dwCreationDisposition
    wintypes.DWORD,    # dwFlagsAndAttributes
    wintypes.HANDLE,   # hTemplateFile
]
_kernel32.CreateFileW.restype = wintypes.HANDLE

_kernel32.SetFileTime.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(FILETIME),
    ctypes.POINTER(FILETIME),
    ctypes.POINTER(FILETIME),
]
_kernel32.SetFileTime.restype = wintypes.BOOL

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL

_kernel32.GetFileAttributesExW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.LPVOID,
]
_kernel32.GetFileAttributesExW.restype = wintypes.BOOL


@dataclass(frozen=True)
class FileMetadataSnapshot:
    path: str
    creation_time_local: str
    creation_time_utc: str
    attributes_hex: str
    attribute_flags: list[str]
    size_bytes: int


def parse_publication_date(date_str: str | None) -> date | None:
    """Parse strict `YYYY-MM-DD` publication dates; returns None for TBA/empty/partial."""
    if not date_str:
        return None
    match = _ISO_DATE_RE.match(date_str.strip())
    if not match:
        return None
    year, month, day = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _win32_path(path: Path) -> str:
    raw = str(path)
    if len(raw) >= 248 and not raw.startswith("\\\\?\\"):
        return f"\\\\?\\{raw}"
    return raw


def _date_midnight_to_filetime(pub_date: date) -> FILETIME:
    """Convert `<pub_date> 00:00:00` local time into a UTC Win32 `FILETIME`."""
    local_midnight = datetime(pub_date.year, pub_date.month, pub_date.day, 0, 0, 0)
    utc_dt = local_midnight.astimezone(timezone.utc)
    delta = utc_dt - _WINDOWS_EPOCH_UTC
    ticks_100ns = (delta.days * 86_400 + delta.seconds) * 10_000_000 + delta.microseconds * 10
    return FILETIME(
        dwLowDateTime=ticks_100ns & 0xFFFFFFFF,
        dwHighDateTime=(ticks_100ns >> 32) & 0xFFFFFFFF,
    )


def _filetime_to_datetimes(ft: FILETIME) -> tuple[datetime, datetime]:
    """Convert Win32 `FILETIME` to `(local_dt, utc_dt)`."""
    ticks_100ns = (ft.dwHighDateTime << 32) | ft.dwLowDateTime
    utc_dt = _WINDOWS_EPOCH_UTC + timedelta(microseconds=ticks_100ns // 10)
    local_dt = utc_dt.astimezone()
    return local_dt, utc_dt


def _decode_attributes(dw_attrs: int) -> list[str]:
    return [name for mask, name in _ATTR_FLAGS if dw_attrs & mask]


def get_file_metadata_zero_download(path: Path) -> FileMetadataSnapshot:
    """Read CreationTime and attributes via `GetFileAttributesExW` without opening data."""
    data = WIN32_FILE_ATTRIBUTE_DATA()
    ok = _kernel32.GetFileAttributesExW(
        _win32_path(path),
        GET_FILEEX_INFO_STANDARD,
        ctypes.byref(data),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise ctypes.WinError(err)

    local_dt, utc_dt = _filetime_to_datetimes(data.ftCreationTime)
    size_bytes = (data.nFileSizeHigh << 32) | data.nFileSizeLow
    return FileMetadataSnapshot(
        path=str(path),
        creation_time_local=local_dt.strftime("%Y-%m-%d %H:%M:%S"),
        creation_time_utc=utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        attributes_hex=f"0x{data.dwFileAttributes:08X}",
        attribute_flags=_decode_attributes(data.dwFileAttributes),
        size_bytes=size_bytes,
    )


def set_creation_time_zero_download(
    path: Path,
    pub_date: date,
    *,
    max_retries: int = 5,
    retry_delay: float = 0.3,
) -> int:
    """Set Windows `CreationTime` to `<pub_date> 00:00:00` without downloading cloud data.

    Uses exclusively `FILE_WRITE_ATTRIBUTES (0x0100)` + `OPEN_EXISTING` +
    `FILE_FLAG_BACKUP_SEMANTICS`, followed by `SetFileTime(hFile, &ft, NULL, NULL)`.

    Returns the number of attempts used (1 = succeeded on first try).
    """
    target_ft = _date_midnight_to_filetime(pub_date)
    wpath = _win32_path(path)
    last_exc: Exception | None = None

    for attempt in range(1, max_retries + 1):
        handle = INVALID_HANDLE_VALUE
        try:
            handle = _kernel32.CreateFileW(
                wpath,
                FILE_WRITE_ATTRIBUTES,
                FILE_SHARE_ALL,
                None,
                OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS,
                None,
            )
            if handle == INVALID_HANDLE_VALUE or handle is None:
                err = ctypes.get_last_error()
                raise ctypes.WinError(err)

            ok = _kernel32.SetFileTime(handle, ctypes.byref(target_ft), None, None)
            if not ok:
                err = ctypes.get_last_error()
                raise ctypes.WinError(err)

            return attempt
        except (PermissionError, OSError) as exc:
            last_exc = exc
            winerr = getattr(exc, "winerror", None)
            is_retryable = isinstance(exc, PermissionError) or (winerr in RETRYABLE_WINERRORS)
            if is_retryable and attempt < max_retries:
                time.sleep(retry_delay)
                continue
            raise
        finally:
            if handle != INVALID_HANDLE_VALUE and handle is not None:
                _kernel32.CloseHandle(handle)

    assert last_exc is not None
    raise last_exc


def _os_rename_with_retries(
    src: Path,
    dst: Path,
    *,
    max_retries: int = 5,
    retry_delay: float = 0.3,
) -> int:
    """Metadata-only `os.rename` with automatic retries on Google Drive lock errors."""
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            os.rename(str(src), str(dst))
            return attempt
        except (PermissionError, OSError) as exc:
            last_exc = exc
            winerr = getattr(exc, "winerror", None)
            is_retryable = isinstance(exc, PermissionError) or (winerr in RETRYABLE_WINERRORS)
            if is_retryable and attempt < max_retries:
                time.sleep(retry_delay)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def rename_file_safe(
    src: Path,
    dst: Path,
    *,
    max_retries: int = 5,
    retry_delay: float = 0.3,
) -> int:
    """Safely rename/move a file on disk (metadata-only, zero-download).

    Handles Windows case-only renames in the same folder via a temporary intermediate
    name so Google Drive / NTFS reliably applies the new casing.
    """
    if str(src) == str(dst):
        return 0

    same_parent = src.parent.resolve() == dst.parent.resolve()
    case_only = same_parent and (src.name.casefold() == dst.name.casefold())

    if case_only:
        tmp = src.parent / f".__sw_case_{uuid.uuid4().hex[:8]}_{dst.name}"
        attempts1 = _os_rename_with_retries(
            src, tmp, max_retries=max_retries, retry_delay=retry_delay
        )
        attempts2 = _os_rename_with_retries(
            tmp, dst, max_retries=max_retries, retry_delay=retry_delay
        )
        return max(attempts1, attempts2)

    return _os_rename_with_retries(
        src, dst, max_retries=max_retries, retry_delay=retry_delay
    )

