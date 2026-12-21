"""English Wookieepedia (`starwars.fandom.com`) enricher & Drive cover storage.

CRITICAL RULES:
- ALWAYS queries the English Wookieepedia (`https://starwars.fandom.com/api.php`),
  NEVER Spanish (`es.starwars.fandom.com` or `/es/wiki/`).
- Stores downloaded/uploaded covers in `<data_root>\\Portadas\\<id>_<order_code>.<ext>`
  (outside `Canon\\`) and saves the relative path `Portadas/<filename>` in SQLite.
- NEVER reads, opens, or downloads any files inside `<data_root>\\Canon\\`.
"""

from __future__ import annotations

import base64
import gzip
import json
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from app.backup import create_json_backup
from app.config import AppConfig
from app.database import get_connection
from app.fs_scanner import ensure_covers_dir
from app.sanitizer import clean_text

WOOKIEEPEDIA_HOST = "starwars.fandom.com"
WOOKIEEPEDIA_BASE = "https://starwars.fandom.com"
WOOKIEEPEDIA_API = "https://starwars.fandom.com/api.php"
USER_AGENT = (
    "StarWarsCanonCatalog/1.0 (local personal catalog; "
    "https://starwars.fandom.com/api.php)"
)
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BROWSER_IMAGE_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,es;q=0.8",
}

MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB safety limit
TARGET_COVER_WIDTH = 600

_FOOTNOTE_RE = re.compile(r"\[\s*\d+\s*\]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_ISSUE_HASH_RE = re.compile(r"#\s*(\d+)")
_TRAILING_PAREN_YEAR_RE = re.compile(r"\s*\(\d{4}\)\s*$")
_FANDOM_SCALE_RE = re.compile(r"(/revision/latest)(?:/scale-to-width-down/\d+)?")
_SKIP_IMAGE_TOKENS = (
    "canon_icon",
    "legends_icon",
    "disambig",
    "stub_icon",
    "site-logo",
    "logo_small",
    "starwars_logo",
    "placeholder",
    "noimage",
    "no_image",
    "missing_image",
    "flag_of_",
    "audiobook_icon",
    "comic_icon",
    "book_icon",
    "tv_icon",
    "film_icon",
)


class EnricherError(Exception):
    """Domain error raised by Wookieepedia enrichment or cover management."""

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        *,
        http_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.http_status = http_status


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# 1. Cover Image Validation & `<data_root>\Portadas` Storage
# ---------------------------------------------------------------------------


def detect_image_format(data: bytes) -> tuple[str, str] | None:
    """Validate image magic bytes and return `(extension, mime_type)`."""
    if not data or len(data) < 12:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif", "image/gif"
    return None


def resolve_cover_file(config: AppConfig, cover_path: str | None) -> Path | None:
    """Resolve a stored relative `cover_path` strictly inside `<data_root>\\Portadas`."""
    if not cover_path or not cover_path.strip():
        return None

    rel = cover_path.strip().replace("\\", "/")
    covers_root = config.covers_dir.resolve()
    covers_folder_name = config.covers_dir.name

    # Support both "Portadas/<file>" (preferred relative to data_root) and bare "<file>"
    if rel.casefold().startswith(f"{covers_folder_name.casefold()}/"):
        candidate = (config.data_root / rel).resolve()
    else:
        candidate = (config.covers_dir / Path(rel).name).resolve()

    try:
        candidate.relative_to(covers_root)
    except ValueError:
        return None

    return candidate


def delete_cover_file(config: AppConfig, cover_path: str | None) -> bool:
    """Delete a cover image file inside `<data_root>\\Portadas` if it exists."""
    path = resolve_cover_file(config, cover_path)
    if path is None or not path.exists() or not path.is_file():
        return False
    try:
        path.unlink()
        return True
    except OSError:
        return False


def _sanitize_order_for_cover(order_code: str | None) -> str:
    raw = (order_code or "XXXX").strip()
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", raw)
    return cleaned or "XXXX"


def save_cover_bytes(
    config: AppConfig,
    item_id: int,
    order_code: str | None,
    image_bytes: bytes,
    *,
    old_cover_path: str | None = None,
) -> tuple[str, str]:
    """Validate and save cover bytes to `<data_root>\\Portadas\\<id>_<order_code>.<ext>`.

    Returns `(relative_cover_path, mime_type)`.
    """
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise EnricherError(
            f"La imagen supera el límite máximo permitido ({MAX_IMAGE_BYTES // (1024 * 1024)} MB).",
            400,
        )

    fmt = detect_image_format(image_bytes)
    if fmt is None:
        raise EnricherError(
            "El archivo no es una imagen válida (solo se admiten JPG, PNG, WebP o GIF).",
            400,
        )
    ext, mime_type = fmt

    if not config.data_root.exists():
        raise EnricherError(
            f"No se puede acceder a la carpeta raíz de Drive: {config.data_root}", 500
        )

    covers_dir = ensure_covers_dir(config)
    safe_order = _sanitize_order_for_cover(order_code)
    filename = f"{item_id}_{safe_order}.{ext}"
    dst_path = (covers_dir / filename).resolve()

    # Safety check: must stay within Portadas
    try:
        dst_path.relative_to(covers_dir.resolve())
    except ValueError as exc:
        raise EnricherError("Ruta de portada fuera de la carpeta Portadas.", 400) from exc

    tmp_path = covers_dir / f".tmp_{filename}"
    try:
        with tmp_path.open("wb") as fh:
            fh.write(image_bytes)
        tmp_path.replace(dst_path)
    except OSError as exc:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise EnricherError(f"No se pudo guardar la portada en Drive: {exc}", 500) from exc

    rel_path = f"{config.covers_dir.name}/{filename}"

    # Remove previous cover file if its filename changed (e.g., different extension or old order code)
    if old_cover_path:
        old_resolved = resolve_cover_file(config, old_cover_path)
        if old_resolved is not None and old_resolved != dst_path and old_resolved.exists():
            try:
                old_resolved.unlink()
            except OSError:
                pass

    return rel_path, mime_type


def decode_base64_image(raw_data: str) -> bytes:
    """Decode raw base64 or a `data:image/...;base64,...` URI."""
    if not raw_data or not raw_data.strip():
        raise EnricherError("Datos de imagen vacíos.", 400)
    payload = raw_data.strip()
    if payload.startswith("data:"):
        parts = payload.split(",", 1)
        if len(parts) != 2:
            raise EnricherError("Formato Data URL de imagen inválido.", 400)
        payload = parts[1]
    try:
        return base64.b64decode(payload, validate=True)
    except Exception as exc:
        raise EnricherError("No se pudo decodificar la imagen base64.", 400) from exc


# ---------------------------------------------------------------------------
# 2. English Wookieepedia URL & HTTP Helpers
# ---------------------------------------------------------------------------


def extract_english_wiki_title(url: str | None) -> str | None:
    """Return decoded wiki page title ONLY if URL points to English `starwars.fandom.com/wiki/...`."""
    if not url or not url.strip():
        return None
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return None

    host = (parsed.hostname or "").lower()
    if host != WOOKIEEPEDIA_HOST:
        return None

    path = parsed.path or ""
    if not path.startswith("/wiki/"):
        # Explicitly rejects `/es/wiki/...`, `/fr/wiki/...`, etc.
        return None

    slug = path[len("/wiki/") :].strip("/")
    if not slug:
        return None
    title = urllib.parse.unquote(slug).replace("_", " ").strip()
    if not title or ":" in title.split("/", 1)[0] and title.lower().startswith(
        ("category:", "file:", "template:", "special:", "talk:", "user:")
    ):
        return None
    return title


def build_english_wiki_url(page_title: str) -> str:
    """Build canonical English Wookieepedia URL for `page_title`."""
    slug = page_title.strip().replace(" ", "_")
    encoded = urllib.parse.quote(slug, safe="/:()!,'-&")
    return f"{WOOKIEEPEDIA_BASE}/wiki/{encoded}"


def _is_fandom_image_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return host.endswith("wikia.nocookie.net") or host.endswith("fandom.com")


def _optimize_fandom_image_url(url: str, width: int = TARGET_COVER_WIDTH) -> str:
    """Normalize Fandom `static.wikia.nocookie.net` image URL to a clean scaled cover width."""
    if not _is_fandom_image_url(url):
        return url
    if "/revision/latest" in url:
        return _FANDOM_SCALE_RE.sub(f"/revision/latest/scale-to-width-down/{width}", url, count=1)
    return url


def _http_get_bytes(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
    max_retries: int = 2,
    max_bytes: int = MAX_IMAGE_BYTES,
) -> tuple[bytes, str]:
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept-Encoding": "gzip",
    }
    if headers:
        req_headers.update(headers)

    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            req = urllib.request.Request(url, headers=req_headers, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise EnricherError("La respuesta remota supera el tamaño máximo permitido.", 400)
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                content_type = resp.headers.get("Content-Type", "")
                return raw, content_type
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (429, 502, 503, 504) and attempt < max_retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise EnricherError(
                f"Error HTTP {exc.code} al consultar Wookieepedia/imagen remota.",
                502,
                http_status=exc.code,
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt < max_retries:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise EnricherError(
                f"No se pudo conectar con starwars.fandom.com: {exc}", 502
            ) from exc

    assert last_exc is not None
    raise EnricherError(f"Error de red al consultar Wookieepedia: {last_exc}", 502)


def _api_request(
    params: dict[str, Any], *, timeout: float = 15.0, max_bytes: int = MAX_IMAGE_BYTES
) -> dict[str, Any]:
    query = {
        "format": "json",
        "formatversion": "2",
        **params,
    }
    url = f"{WOOKIEEPEDIA_API}?{urllib.parse.urlencode(query)}"
    raw, _ = _http_get_bytes(
        url,
        headers={"Accept": "application/json"},
        timeout=timeout,
        max_bytes=max_bytes,
    )
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise EnricherError("Respuesta JSON inválida desde la API de Wookieepedia.", 502) from exc
    if isinstance(data, dict) and "error" in data:
        err_info = data["error"].get("info") or data["error"].get("code") or "Error MediaWiki"
        raise EnricherError(f"API de Wookieepedia: {err_info}", 404)
    return data


def _image_referer_for_url(url: str) -> str | None:
    """Return the appropriate Referer header for an image URL."""
    if _is_fandom_image_url(url):
        return f"{WOOKIEEPEDIA_BASE}/"
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return None
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}/"
    return None


def _find_windows_curl() -> str | None:
    found = shutil.which("curl.exe")
    if found:
        return found
    sys_curl = Path(r"C:\Windows\System32\curl.exe")
    if sys_curl.exists():
        return str(sys_curl)
    return None


def _curl_get_image_bytes(
    url: str,
    *,
    referer: str | None = None,
    timeout: float = 20.0,
    max_bytes: int = MAX_IMAGE_BYTES,
) -> bytes:
    """Fallback image download using native Windows `curl.exe` (Schannel TLS)."""
    curl_exe = _find_windows_curl()
    if not curl_exe:
        raise EnricherError("No se encontró curl.exe en Windows para el reintento.", 502)

    marker = b"\n__SW_HTTP_CODE__:"
    cmd = [
        curl_exe,
        "-sS",
        "-L",
        "--max-time",
        str(max(5, int(timeout))),
        "--max-filesize",
        str(max_bytes),
        "-A",
        BROWSER_USER_AGENT,
        "-H",
        f"Accept: {BROWSER_IMAGE_HEADERS['Accept']}",
        "-H",
        f"Accept-Language: {BROWSER_IMAGE_HEADERS['Accept-Language']}",
    ]
    if referer:
        cmd.extend(["-H", f"Referer: {referer}"])
    cmd.extend(["-w", "\n__SW_HTTP_CODE__:%{http_code}", "--", url])

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout + 5.0,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired as exc:
        raise EnricherError(
            "Tiempo de espera agotado (timeout) al descargar la imagen remota.", 502
        ) from exc
    except OSError as exc:
        raise EnricherError(f"No se pudo ejecutar curl.exe: {exc}", 502) from exc

    stdout = proc.stdout or b""
    idx = stdout.rfind(marker)
    if idx != -1:
        body = stdout[:idx]
        code_raw = stdout[idx + len(marker) :].decode("ascii", errors="ignore").strip()
        http_code = int(code_raw) if code_raw.isdigit() else 0
    else:
        body = stdout
        http_code = 0

    if len(body) > max_bytes or proc.returncode == 63:
        raise EnricherError(
            f"La imagen remota supera el límite máximo permitido ({max_bytes // (1024 * 1024)} MB).",
            400,
        )

    if http_code == 403:
        raise EnricherError(
            "Error HTTP 403 al descargar la imagen remota.",
            502,
            http_status=403,
        )

    if proc.returncode != 0 or not (200 <= http_code < 300):
        if http_code >= 400:
            raise EnricherError(
                f"Error HTTP {http_code} al descargar la imagen remota.",
                502,
                http_status=http_code,
            )
        err_msg = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        detail = err_msg.splitlines()[0] if err_msg else f"código {proc.returncode}"
        raise EnricherError(
            f"No se pudo descargar la imagen remota con curl.exe ({detail}).", 502
        )

    if detect_image_format(body) is None:
        raise EnricherError(
            "La URL descargada no devolvió una imagen válida (JPG/PNG/WebP/GIF).", 400
        )
    return body


def _download_image_candidate(url: str, *, timeout: float) -> bytes:
    """Download a single candidate URL: urllib (+Referer) -> urllib (no Referer) -> curl.exe."""
    referer = _image_referer_for_url(url)
    headers_with_ref = dict(BROWSER_IMAGE_HEADERS)
    if referer:
        headers_with_ref["Referer"] = referer

    last_err: EnricherError | None = None

    # 1. urllib with browser headers + Referer
    try:
        raw, _ = _http_get_bytes(url, headers=headers_with_ref, timeout=timeout, max_retries=1)
        if detect_image_format(raw) is not None:
            return raw
        last_err = EnricherError(
            "La URL descargada no devolvió una imagen válida (JPG/PNG/WebP/GIF).", 400
        )
    except EnricherError as exc:
        last_err = exc

    if last_err is not None and last_err.http_status == 403:
        # 2. Retry urllib without Referer
        if referer:
            try:
                raw, _ = _http_get_bytes(
                    url,
                    headers=dict(BROWSER_IMAGE_HEADERS),
                    timeout=timeout,
                    max_retries=0,
                )
                if detect_image_format(raw) is not None:
                    return raw
                last_err = EnricherError(
                    "La URL descargada no devolvió una imagen válida (JPG/PNG/WebP/GIF).", 400
                )
            except EnricherError as exc:
                last_err = exc

        # 3. If still 403, fallback to native Windows curl.exe (Schannel TLS)
        if last_err is not None and last_err.http_status == 403:
            try:
                return _curl_get_image_bytes(
                    url, referer=referer, timeout=timeout, max_bytes=MAX_IMAGE_BYTES
                )
            except EnricherError as exc:
                last_err = exc
                if exc.http_status == 403 and referer:
                    try:
                        return _curl_get_image_bytes(
                            url, referer=None, timeout=timeout, max_bytes=MAX_IMAGE_BYTES
                        )
                    except EnricherError as exc2:
                        last_err = exc2

    assert last_err is not None
    raise last_err


def download_remote_image(image_url: str, *, timeout: float = 20.0) -> bytes:
    """Download an image from a remote URL (Fandom or user-provided) and verify magic bytes."""
    cleaned_url = image_url.strip()
    if not (cleaned_url.startswith("http://") or cleaned_url.startswith("https://")):
        raise EnricherError("La URL de la imagen debe empezar por http:// o https://.", 400)

    candidates: list[str] = []
    if _is_fandom_image_url(cleaned_url):
        optimized = _optimize_fandom_image_url(cleaned_url, width=TARGET_COVER_WIDTH)
        unscaled = _FANDOM_SCALE_RE.sub(r"\1", cleaned_url, count=1)
        for cand in (optimized, cleaned_url, unscaled):
            if cand and cand not in candidates:
                candidates.append(cand)
    else:
        candidates.append(cleaned_url)

    last_err: EnricherError | None = None
    for url in candidates:
        try:
            return _download_image_candidate(url, timeout=timeout)
        except EnricherError as exc:
            last_err = exc
            continue

    if last_err is not None:
        if last_err.http_status == 403:
            raise EnricherError(
                "El servidor remoto bloquea descargas automáticas de imágenes (HTTP 403). "
                "Usa Copiar imagen → Ctrl+V en el modal o sube un archivo local.",
                502,
                http_status=403,
            ) from last_err
        raise last_err
    raise EnricherError("No se pudo descargar la imagen de portada.", 502)


# ---------------------------------------------------------------------------
# 3. MediaWiki Portable Infobox HTML + Wikitext Parser (Zero External Deps)
# ---------------------------------------------------------------------------


def _normalize_compare(text: str | None) -> str:
    if not text:
        return ""
    s = _FOOTNOTE_RE.sub("", text).lower()
    s = _NON_ALNUM_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _is_valid_cover_image_url(url: str | None) -> bool:
    if not url:
        return False
    low = url.strip().lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        return False
    if low.startswith("data:"):
        return False
    if ".svg" in low:
        return False
    for tok in _SKIP_IMAGE_TOKENS:
        if tok in low:
            return False
    return True


class _PortableInfoboxParser(HTMLParser):
    """Extract fields and primary cover image from Fandom's `<aside class="portable-infobox">`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_infobox = False
        self._infobox_depth = 0
        self._infobox_done = False

        # Current pi-data block
        self._current_source: str | None = None
        self._data_depth = 0

        self._in_label = False
        self._label_depth = 0
        self._label_buf: list[str] = []

        self._in_value = False
        self._value_depth = 0
        self._value_parts: list[str] = []
        self._skip_text_depth = 0  # skip <sup> footnotes and <style>/<script>

        # Image capture inside infobox
        self._in_pi_image = False
        self._pi_image_depth = 0

        self.fields_by_source: dict[str, list[str]] = {}
        self.fields_by_label: dict[str, list[str]] = {}
        self.image_urls: list[str] = []
        self.image_names: list[str] = []

    def _add_image_url(self, url: str | None) -> None:
        if url and _is_valid_cover_image_url(url) and url not in self.image_urls:
            self.image_urls.append(url)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())

        if not self._in_infobox:
            if not self._infobox_done and tag == "aside" and "portable-infobox" in classes:
                self._in_infobox = True
                self._infobox_depth = 1
            return

        # Track nesting inside infobox (void tags don't push depth)
        is_void = tag in ("img", "br", "hr", "meta", "link", "input", "source")
        if not is_void:
            self._infobox_depth += 1

        if tag in ("sup", "style", "script"):
            if not is_void:
                self._skip_text_depth += 1
            return

        # Image container inside infobox
        if tag == "figure" and "pi-image" in classes:
            self._in_pi_image = True
            self._pi_image_depth = 1
            return
        if self._in_pi_image:
            if not is_void:
                self._pi_image_depth += 1
            if tag == "a":
                href = attr_map.get("href")
                if href and ("wikia.nocookie.net" in href or "fandom.com" in href):
                    self._add_image_url(href)
            elif tag == "img":
                img_name = attr_map.get("data-image-name") or attr_map.get("data-image-key")
                if img_name and img_name not in self.image_names:
                    self.image_names.append(img_name)
                self._add_image_url(attr_map.get("data-src"))
                self._add_image_url(attr_map.get("src"))
            return

        # Data field container
        if "pi-data" in classes and attr_map.get("data-source"):
            self._current_source = (attr_map.get("data-source") or "").strip().lower()
            self._data_depth = 1
            self._label_buf = []
            self._value_parts = []
            return

        if self._current_source is not None:
            if not is_void:
                self._data_depth += 1

            if "pi-data-label" in classes and not self._in_label:
                self._in_label = True
                self._label_depth = 1
                return
            if self._in_label and not is_void:
                self._label_depth += 1

            if "pi-data-value" in classes and not self._in_value:
                self._in_value = True
                self._value_depth = 1
                return
            if self._in_value:
                if not is_void:
                    self._value_depth += 1
                if tag in ("br", "li", "p", "div"):
                    self._value_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if not self._in_infobox:
            return
        if tag in ("img", "br", "hr", "meta", "link", "input", "source"):
            return

        if tag in ("sup", "style", "script") and self._skip_text_depth > 0:
            self._skip_text_depth -= 1

        if self._in_pi_image:
            self._pi_image_depth -= 1
            if self._pi_image_depth <= 0:
                self._in_pi_image = False

        if self._current_source is not None:
            if self._in_label:
                self._label_depth -= 1
                if self._label_depth <= 0:
                    self._in_label = False
            if self._in_value:
                if tag in ("li", "p", "div"):
                    self._value_parts.append("\n")
                self._value_depth -= 1
                if self._value_depth <= 0:
                    self._in_value = False

            self._data_depth -= 1
            if self._data_depth <= 0:
                self._commit_current_field()
                self._current_source = None

        self._infobox_depth -= 1
        if self._infobox_depth <= 0:
            self._in_infobox = False
            self._infobox_done = True

    def handle_data(self, data: str) -> None:
        if not self._in_infobox or self._skip_text_depth > 0:
            return
        if self._in_label:
            self._label_buf.append(data)
        elif self._in_value:
            self._value_parts.append(data)

    def _commit_current_field(self) -> None:
        raw_val = "".join(self._value_parts)
        entries = _split_clean_infobox_values(raw_val)
        if not entries:
            return
        src_key = self._current_source or ""
        if src_key:
            self.fields_by_source.setdefault(src_key, []).extend(entries)
        lbl_key = clean_text("".join(self._label_buf)).lower()
        if lbl_key:
            self.fields_by_label.setdefault(lbl_key, []).extend(entries)


def _split_clean_infobox_values(raw_text: str) -> list[str]:
    """Split multi-line infobox cell text into clean deduplicated values."""
    results: list[str] = []
    seen: set[str] = set()
    for line in raw_text.splitlines():
        cleaned = _FOOTNOTE_RE.sub("", line)
        cleaned = clean_text(cleaned).strip(" ,;•·-")
        # Drop stray role-only lines or parenthetical artifacts
        if not cleaned or cleaned in (".", "N/A", "TBA", "Unknown"):
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            results.append(cleaned)
    return results


def _clean_wikitext_value(raw: str) -> list[str]:
    """Clean MediaWiki template value (`[[Name|Display]]`, `<ref>...</ref>`, `<br />`)."""
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", raw, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<ref[^/>]*/\s*>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    # [[Target|Label]] -> Label ; [[Target]] -> Target
    text = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    # Remove remaining simple templates {{...}}
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = text.replace("'''", "").replace("''", "")
    # Split bullet lists `* Name`
    lines: list[str] = []
    for part in text.splitlines():
        part = re.sub(r"^\s*\*+\s*", "", part)
        lines.append(part)
    return _split_clean_infobox_values("\n".join(lines))


def _extract_from_wikitext(wikitext: str) -> tuple[dict[str, list[str]], str | None]:
    """Fallback parser extracting infobox key/values and image filename from raw wikitext."""
    fields: dict[str, list[str]] = {}
    image_file: str | None = None
    if not wikitext:
        return fields, None

    # Look at the first ~6000 chars where the primary infobox lives
    head = wikitext[:6000]
    param_re = re.compile(
        r"^\|\s*([a-zA-Z0-9_ -]+?)\s*=\s*(.+?)(?=\n\s*\||\n\s*\}\}|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    for m in param_re.finditer(head):
        key = m.group(1).strip().lower()
        val = m.group(2).strip()
        if not val:
            continue
        if key in ("image", "cover", "poster") and image_file is None:
            # Extract filename from [[File:Name.jpg|...]] or bare Name.jpg
            file_m = re.search(
                r"(?:File:|Image:)?([^\|\[\]\n<>]+?\.(?:jpg|jpeg|png|webp|gif))",
                val,
                re.IGNORECASE,
            )
            if file_m:
                candidate_name = file_m.group(1).strip()
                if not any(tok in candidate_name.lower() for tok in _SKIP_IMAGE_TOKENS):
                    image_file = candidate_name
        elif key in (
            "author",
            "authors",
            "writer",
            "writers",
            "director",
            "directors",
            "story",
            "creator",
            "creators",
            "developer",
            "developers",
            "narrator",
            "narrators",
        ):
            vals = _clean_wikitext_value(val)
            if vals:
                fields.setdefault(key, []).extend(vals)
    return fields, image_file


def _dedupe_names(names: list[str], limit: int = 5) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for n in names:
        # Remove trailing citation or minor brackets
        cleaned = _FOOTNOTE_RE.sub("", n)
        cleaned = clean_text(cleaned)
        if not cleaned or len(cleaned) > 100:
            continue
        k = cleaned.casefold()
        if k not in seen:
            seen.add(k)
            out.append(cleaned)
            if len(out) >= limit:
                break
    return out


def _collect_field(
    by_source: dict[str, list[str]],
    by_label: dict[str, list[str]],
    wiki_fields: dict[str, list[str]],
    source_keys: tuple[str, ...],
    label_substrings: tuple[str, ...],
) -> list[str]:
    vals: list[str] = []
    for k in source_keys:
        if k in by_source:
            vals.extend(by_source[k])
    if not vals:
        for lbl, lvals in by_label.items():
            if any(sub in lbl for sub in label_substrings):
                vals.extend(lvals)
    if not vals:
        for k in source_keys:
            if k in wiki_fields:
                vals.extend(wiki_fields[k])
    return _dedupe_names(vals)


def _extract_author(
    by_source: dict[str, list[str]],
    by_label: dict[str, list[str]],
    wiki_fields: dict[str, list[str]],
    item_type: str | None,
) -> str | None:
    """Select the cleanest Author / Writer / Director string tailored to `item_type`."""
    t = (item_type or "").strip().lower()

    authors = _collect_field(
        by_source,
        by_label,
        wiki_fields,
        ("author", "authors"),
        ("author",),
    )
    writers = _collect_field(
        by_source,
        by_label,
        wiki_fields,
        ("writer", "writers", "story", "script", "teleplay"),
        ("writer", "written by", "story by", "teleplay"),
    )
    directors = _collect_field(
        by_source,
        by_label,
        wiki_fields,
        ("director", "directors"),
        ("director", "directed by"),
    )
    creators = _collect_field(
        by_source,
        by_label,
        wiki_fields,
        ("creator", "creators", "showrunner"),
        ("creator", "created by"),
    )
    developers = _collect_field(
        by_source,
        by_label,
        wiki_fields,
        ("developer", "developers"),
        ("developer",),
    )
    narrators = _collect_field(
        by_source,
        by_label,
        wiki_fields,
        ("narrator", "narrators", "performed by"),
        ("narrator", "read by"),
    )

    if t in ("film", "television", "tv", "movie"):
        if directors and writers:
            dir_set = {d.casefold() for d in directors}
            extra_writers = [w for w in writers if w.casefold() not in dir_set]
            if not extra_writers:
                return ", ".join(directors)
            return f"{', '.join(directors[:3])} (dir.); {', '.join(extra_writers[:3])}"
        if directors:
            return ", ".join(directors[:4])
        if writers:
            return ", ".join(writers[:4])
        if creators:
            return ", ".join(creators[:4])
        if authors:
            return ", ".join(authors[:4])
        return None

    if t in ("videogame", "video game", "game"):
        primary = writers or directors or authors or developers
        return ", ".join(primary[:4]) if primary else None

    if t == "comic":
        primary = writers or authors or creators
        return ", ".join(primary[:4]) if primary else None

    if t == "audiobook":
        primary = authors or writers or narrators
        return ", ".join(primary[:4]) if primary else None

    # Default: Novel, Junior Novel, Short Story, Reference, etc.
    primary = authors or writers or directors or creators
    return ", ".join(primary[:4]) if primary else None


def _resolve_file_url_via_api(file_name: str) -> str | None:
    """Resolve `File:<file_name>` to a 600px image URL using MediaWiki `imageinfo`."""
    clean_name = file_name.strip()
    if not clean_name:
        return None
    if not clean_name.lower().startswith("file:"):
        clean_name = f"File:{clean_name}"
    try:
        data = _api_request(
            {
                "action": "query",
                "titles": clean_name,
                "prop": "imageinfo",
                "iiprop": "url|mime|size",
                "iiurlwidth": str(TARGET_COVER_WIDTH),
            }
        )
    except EnricherError:
        return None

    pages = data.get("query", {}).get("pages") or []
    for page in pages:
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        url = info.get("thumburl") or info.get("url")
        if _is_valid_cover_image_url(url):
            return url
    return None


def fetch_wookieepedia_page_details(
    page_title: str, *, item_type: str | None = None
) -> dict[str, Any]:
    """Fetch and parse an English Wookieepedia page via `api.php?action=parse`."""
    data = _api_request(
        {
            "action": "parse",
            "page": page_title,
            "prop": "text|wikitext|images|categories|displaytitle",
            "redirects": "1",
        }
    )
    parsed = data.get("parse")
    if not parsed:
        raise EnricherError(f"Página no encontrada en Wookieepedia (EN): {page_title}", 404)

    canonical_title = str(parsed.get("title") or page_title)
    html_text = str(parsed.get("text") or "")
    wikitext = str(parsed.get("wikitext") or "")
    categories = [str(c.get("category") or "") for c in (parsed.get("categories") or [])]

    parser = _PortableInfoboxParser()
    parser.feed(html_text)
    parser.close()

    wiki_fields, wiki_image_name = _extract_from_wikitext(wikitext)
    author = _extract_author(
        parser.fields_by_source,
        parser.fields_by_label,
        wiki_fields,
        item_type,
    )

    cover_image_url: str | None = None
    if parser.image_urls:
        cover_image_url = _optimize_fandom_image_url(parser.image_urls[0], width=TARGET_COVER_WIDTH)
    elif parser.image_names:
        cover_image_url = _resolve_file_url_via_api(parser.image_names[0])
    elif wiki_image_name:
        cover_image_url = _resolve_file_url_via_api(wiki_image_name)
    else:
        # Final fallback: try `pageimages` MediaWiki prop
        try:
            pi_data = _api_request(
                {
                    "action": "query",
                    "titles": canonical_title,
                    "prop": "pageimages",
                    "pithumbsize": str(TARGET_COVER_WIDTH),
                    "redirects": "1",
                }
            )
            for pg in pi_data.get("query", {}).get("pages") or []:
                thumb = (pg.get("thumbnail") or {}).get("source")
                if _is_valid_cover_image_url(thumb):
                    cover_image_url = _optimize_fandom_image_url(thumb, width=TARGET_COVER_WIDTH)
                    break
        except EnricherError:
            pass

    is_legends = canonical_title.endswith("/Legends") or any(
        c.lower().startswith("legends_") for c in categories
    )

    # Compact summary of detected infobox fields for UI transparency
    infobox_summary: dict[str, str] = {}
    for k in ("author", "writer", "writers", "director", "directors", "publisher", "release date", "published"):
        if k in parser.fields_by_source:
            infobox_summary[k] = ", ".join(parser.fields_by_source[k][:4])

    return {
        "page_title": canonical_title,
        "page_url": build_english_wiki_url(canonical_title),
        "author": author,
        "cover_image_url": cover_image_url,
        "is_legends": is_legends,
        "infobox_summary": infobox_summary,
    }


# ---------------------------------------------------------------------------
# 4. Smart Page Discovery & Series-URL Detection
# ---------------------------------------------------------------------------


def _is_series_level_url(
    item: dict[str, Any],
    url_usage_count: int,
) -> bool:
    """Detect whether `item['wookieepedia_url']` is missing, non-English, or points only to the series."""
    url = item.get("wookieepedia_url")
    wiki_title = extract_english_wiki_title(url)
    if not wiki_title:
        return True

    # If multiple distinct catalog titles share this exact URL (classic Excel Col J series hyperlink)
    if url_usage_count > 1:
        return True

    source = clean_text(item.get("source"))
    title = clean_text(item.get("title"))
    if source and source != "." and title:
        norm_wiki = _normalize_compare(wiki_title)
        norm_source = _normalize_compare(source)
        norm_title = _normalize_compare(title)
        if norm_source and norm_source != norm_title:
            if norm_wiki == norm_source or norm_wiki == f"star wars {norm_source}":
                return True
    return False


def _clean_title_for_search(title: str) -> str:
    s = clean_text(title)
    # Remove common format annotations like (Audiobook), (Unabridged), [Comic]
    s = re.sub(r"\s*[\(\[]\s*(?:audiobook|unabridged|abridged|ebook|comic)\s*[\)\]]\s*", " ", s, flags=re.IGNORECASE)
    # Convert `#1` -> `1` (Wookieepedia comic pages use `Series 1`, not `#1`)
    s = _ISSUE_HASH_RE.sub(r"\1", s)
    return clean_text(s)


def build_search_queries(item: dict[str, Any], custom_query: str | None = None) -> list[str]:
    """Build ordered English Wookieepedia search queries from an item's metadata."""
    if custom_query and custom_query.strip():
        return [custom_query.strip()]

    title = _clean_title_for_search(item.get("title") or "")
    source = clean_text(item.get("source") or "")
    if source == ".":
        source = ""
    item_type = (item.get("item_type") or "").strip().lower()

    queries: list[str] = []

    def add_q(q: str) -> None:
        cleaned = clean_text(q)
        if cleaned and cleaned not in queries:
            queries.append(cleaned)

    if item_type == "comic":
        # If source has a year like "Darth Vader (2017)" and title is "Darth Vader 1",
        # combine into "Darth Vader (2017) 1" which is Wookieepedia's exact naming convention!
        if source:
            source_no_year = _TRAILING_PAREN_YEAR_RE.sub("", source).strip()
            if source.lower() in title.lower():
                add_q(title)
            elif source_no_year and title.lower().startswith(source_no_year.lower()):
                rest = title[len(source_no_year) :].strip(" :-#")
                if rest:
                    add_q(f"{source} {rest}")
                add_q(title)
            else:
                add_q(f"{source} {title}")
                add_q(title)
        else:
            add_q(title)
    elif item_type in ("television", "tv"):
        if source and source.lower() not in title.lower():
            add_q(f'"{title}" {source}')
        add_q(f"{title} (episode)")
        add_q(title)
    elif item_type == "novel":
        add_q(f"{title} (novel)")
        add_q(title)
    elif item_type == "junior novel":
        add_q(title)
        add_q(f"{title} (novel)")
    elif item_type == "short story":
        add_q(f"{title} (short story)")
        add_q(title)
    elif item_type == "audiobook":
        add_q(f"{title} (audiobook)")
        add_q(title)
    elif item_type == "film":
        add_q(f"{title} (film)")
        add_q(title)
    elif item_type in ("videogame", "video game"):
        add_q(f"{title} (video game)")
        add_q(title)
    else:
        add_q(title)
        if source and source.lower() not in title.lower():
            add_q(f"{source} {title}")

    return queries[:3]


def _score_candidate(
    candidate_title: str,
    snippet: str,
    item: dict[str, Any],
    *,
    series_wiki_title: str | None = None,
) -> float:
    score = 0.0
    cand_low = candidate_title.lower()
    cand_norm = _normalize_compare(candidate_title)
    title_clean = _clean_title_for_search(item.get("title") or "")
    title_norm = _normalize_compare(title_clean)
    source = clean_text(item.get("source") or "")
    source_norm = _normalize_compare(source) if source and source != "." else ""
    item_type = (item.get("item_type") or "").strip().lower()
    pub_year = (item.get("publication_date") or "")[:4]
    snippet_plain = _HTML_TAG_RE.sub(" ", snippet or "").lower()

    # Heavy penalties for Legends / meta pages
    if "/legends" in cand_low or cand_low.endswith("(legends)"):
        score -= 100.0
    if "(disambiguation)" in cand_low or cand_low.startswith("list of ") or "/gallery" in cand_low:
        score -= 70.0
    if any(cand_low.endswith(suf) for suf in ("/cover", "/covers", "/appearances")):
        score -= 60.0

    # Exact or near-exact title match
    if title_norm:
        if cand_norm == title_norm:
            score += 110.0
        elif cand_norm == f"star wars {title_norm}":
            score += 105.0
        elif source_norm and cand_norm == f"{source_norm} {title_norm}":
            score += 105.0
        elif title_norm in cand_norm:
            score += 55.0
        else:
            title_tokens = set(title_norm.split())
            cand_tokens = set(cand_norm.split())
            if title_tokens:
                overlap = len(title_tokens & cand_tokens) / len(title_tokens)
                score += overlap * 55.0
                # Check issue number preservation for comics (crucial: don't match issue 10 when looking for issue 1)
                title_nums = re.findall(r"\b\d+\b", title_norm)
                cand_nums = re.findall(r"\b\d+\b", cand_norm)
                if title_nums and title_nums[-1] in cand_nums:
                    score += 20.0
                elif title_nums and cand_nums and title_nums[-1] not in cand_nums:
                    score -= 25.0

    # Disambiguator alignment with item_type
    type_hints: dict[str, tuple[str, ...]] = {
        "novel": ("(novel)", "novel"),
        "junior novel": ("(novel)", "junior novel", "young reader"),
        "short story": ("(short story)", "short story"),
        "audiobook": ("(audiobook)", "audiobook", "(novel)"),
        "comic": ("(comic)", "comic book", "issue"),
        "television": ("(episode)", "episode"),
        "film": ("(film)", "film"),
        "videogame": ("(video game)", "video game"),
    }
    hints = type_hints.get(item_type, ())
    if hints:
        if hints[0].startswith("(") and hints[0] in cand_low:
            score += 32.0
        elif any(h in snippet_plain for h in hints):
            score += 14.0

    # Source alignment
    if source_norm and source_norm != title_norm:
        if source_norm in cand_norm or source_norm in _normalize_compare(snippet_plain):
            score += 18.0
        # Penalize returning ONLY the series page when the item itself has a different title
        if cand_norm == source_norm or cand_norm == f"star wars {source_norm}":
            score -= 35.0
    if series_wiki_title and candidate_title.casefold() == series_wiki_title.casefold():
        if _normalize_compare(series_wiki_title) != title_norm:
            score -= 35.0

    # Publication year match in snippet
    if len(pub_year) == 4 and pub_year.isdigit() and pub_year in snippet_plain:
        score += 15.0

    # Slight preference for concise titles over long subpages
    score -= min(len(candidate_title), 120) * 0.05
    return round(score, 2)


def search_wookieepedia_candidates(
    item: dict[str, Any],
    *,
    custom_query: str | None = None,
    series_wiki_title: str | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Search English Wookieepedia and return scored candidate pages."""
    queries = build_search_queries(item, custom_query=custom_query)
    seen: dict[str, dict[str, Any]] = {}

    # 1. If a direct English URL was passed as custom_query, return it directly
    if custom_query:
        direct_title = extract_english_wiki_title(custom_query)
        if direct_title:
            return [
                {
                    "page_title": direct_title,
                    "page_url": build_english_wiki_url(direct_title),
                    "snippet": "URL directa de Wookieepedia (EN)",
                    "score": 200.0,
                }
            ]

    # 2. Query MediaWiki search API across up to 2 queries (stop early if we have a high-confidence hit)
    for idx, q in enumerate(queries):
        data = _api_request(
            {
                "action": "query",
                "list": "search",
                "srsearch": q,
                "srnamespace": "0",
                "srlimit": str(limit),
            }
        )
        hits = data.get("query", {}).get("search") or []
        for hit in hits:
            ptitle = str(hit.get("title") or "").strip()
            if not ptitle:
                continue
            snippet_raw = str(hit.get("snippet") or "")
            snippet_clean = clean_text(_HTML_TAG_RE.sub("", snippet_raw))
            score = _score_candidate(
                ptitle,
                snippet_raw,
                item,
                series_wiki_title=series_wiki_title,
            )
            key = ptitle.casefold()
            if key not in seen or score > seen[key]["score"]:
                seen[key] = {
                    "page_title": ptitle,
                    "page_url": build_english_wiki_url(ptitle),
                    "snippet": snippet_clean,
                    "score": score,
                }

        # If first query already yielded an unambiguous strong match, avoid extra API roundtrips
        if idx == 0 and seen and max(c["score"] for c in seen.values()) >= 95.0:
            break

    ranked = sorted(seen.values(), key=lambda c: c["score"], reverse=True)
    return ranked[:limit]


# ---------------------------------------------------------------------------
# 5. Item-Level Preview, Apply & Auto-Enrich Services
# ---------------------------------------------------------------------------


def _load_item_and_url_usage(config: AppConfig, item_id: int) -> tuple[dict[str, Any], int]:
    with get_connection(config.db_path) as conn:
        row = conn.execute("SELECT * FROM catalog_items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise EnricherError("Registro no encontrado en el catálogo.", 404)
        item = dict(row)
        url_usage = 0
        if item.get("wookieepedia_url"):
            url_usage = conn.execute(
                """
                SELECT COUNT(DISTINCT LOWER(TRIM(title)))
                FROM catalog_items
                WHERE wookieepedia_url = ?
                """,
                (item["wookieepedia_url"],),
            ).fetchone()[0]
    return item, int(url_usage)


def preview_wookieepedia_for_item(
    config: AppConfig,
    item_id: int,
    *,
    custom_query: str | None = None,
    page_title: str | None = None,
    page_url: str | None = None,
) -> dict[str, Any]:
    """Search English Wookieepedia and preview extracted Author, Cover URL and Page URL without writing."""
    item, url_usage = _load_item_and_url_usage(config, item_id)
    existing_is_series = _is_series_level_url(item, url_usage)
    existing_wiki_title = extract_english_wiki_title(item.get("wookieepedia_url"))

    candidates: list[dict[str, Any]] = []
    chosen_title: str | None = None

    # Explicit page URL or page title requested by user (e.g. picking another candidate)
    if page_url and page_url.strip():
        extracted = extract_english_wiki_title(page_url)
        if not extracted:
            raise EnricherError(
                "La URL debe pertenecer a Wookieepedia en inglés (https://starwars.fandom.com/wiki/...).",
                400,
            )
        chosen_title = extracted
    elif page_title and page_title.strip():
        chosen_title = page_title.strip()
    elif not custom_query and existing_wiki_title and not existing_is_series:
        # Existing URL is already an individual English Wookieepedia page
        chosen_title = existing_wiki_title
        candidates = [
            {
                "page_title": existing_wiki_title,
                "page_url": build_english_wiki_url(existing_wiki_title),
                "snippet": "Ficha individual ya vinculada en SQLite",
                "score": 150.0,
            }
        ]
    else:
        candidates = search_wookieepedia_candidates(
            item,
            custom_query=custom_query,
            series_wiki_title=existing_wiki_title if existing_is_series else None,
            limit=6,
        )
        if candidates:
            chosen_title = candidates[0]["page_title"]

    if not chosen_title:
        return {
            "found": False,
            "item_id": item_id,
            "message": "No se encontraron coincidencias en Wookieepedia (EN). Prueba con una búsqueda manual o pega la URL de starwars.fandom.com.",
            "existing_url_is_series": existing_is_series,
            "candidates": [],
        }

    details = fetch_wookieepedia_page_details(chosen_title, item_type=item.get("item_type"))

    # Also populate candidates list if we went directly to a known page so user can still switch if needed
    if not candidates:
        candidates = [
            {
                "page_title": details["page_title"],
                "page_url": details["page_url"],
                "snippet": "Página consultada directamente",
                "score": 150.0,
            }
        ]

    should_update_url = (
        existing_is_series
        or not item.get("wookieepedia_url")
        or (item.get("wookieepedia_url") or "").strip() != details["page_url"]
    )

    return {
        "found": True,
        "item_id": item_id,
        "page_title": details["page_title"],
        "page_url": details["page_url"],
        "author": details["author"],
        "cover_image_url": details["cover_image_url"],
        "is_legends": details["is_legends"],
        "infobox_summary": details["infobox_summary"],
        "existing_url_is_series": existing_is_series,
        "should_update_url": should_update_url,
        "candidates": candidates,
    }


def _format_cover_failure_note(
    *,
    author_saved: bool,
    url_saved: bool,
    cover_error: str,
    http_status: int | None = None,
) -> str:
    """Build a concise human-readable note combining saved metadata and cover failure reason."""
    if author_saved and url_saved:
        saved_prefix = "Autor y URL guardados"
    elif author_saved:
        saved_prefix = "Autor guardado"
    elif url_saved:
        saved_prefix = "URL guardada"
    else:
        saved_prefix = ""

    err_low = (cover_error or "").lower()
    if http_status == 403 or "403" in err_low:
        cover_reason = "portada bloqueada por HTTP 403"
    elif http_status is not None:
        cover_reason = f"portada fallida por HTTP {http_status}"
    elif "timeout" in err_low or "timed out" in err_low or "tiempo de espera" in err_low:
        cover_reason = "portada fallida por timeout"
    else:
        cover_reason = f"portada no descargada ({cover_error})"

    if saved_prefix:
        return f"{saved_prefix}; {cover_reason}"
    return cover_reason[0].upper() + cover_reason[1:]


def apply_item_metadata_and_cover(
    config: AppConfig,
    item_id: int,
    *,
    author: str | None = None,
    update_author: bool = False,
    wookieepedia_url: str | None = None,
    update_url: bool = False,
    cover_image_url: str | None = None,
    cover_base64: str | None = None,
    remove_cover: bool = False,
    create_backup: bool = True,
    allow_partial_cover_error: bool = False,
) -> dict[str, Any]:
    """Persist author, English Wookieepedia URL and/or cover image into Drive (`Portadas\\`) + SQLite.

    If remote cover download fails while author and/or URL are being updated, those metadata
    fields are still persisted to SQLite and the cover error is returned in the response payload.
    """
    with get_connection(config.db_path) as conn:
        row = conn.execute("SELECT * FROM catalog_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise EnricherError("Registro no encontrado en el catálogo.", 404)

    item = dict(row)
    new_author = item.get("author")
    new_url = item.get("wookieepedia_url")
    new_cover_path = item.get("cover_path")
    cover_saved = False
    cover_removed = False
    cover_error: str | None = None
    cover_http_status: int | None = None

    if update_author:
        cleaned_author = clean_text(author) if author is not None else ""
        new_author = cleaned_author or None

    if update_url:
        cleaned_url = clean_text(wookieepedia_url) if wookieepedia_url is not None else ""
        if cleaned_url:
            if not (cleaned_url.startswith("http://") or cleaned_url.startswith("https://")):
                raise EnricherError(
                    "El enlace de Wookieepedia debe empezar por http:// o https://.", 400
                )
            new_url = cleaned_url
        else:
            new_url = None

    author_changed = update_author and (new_author != item.get("author"))
    url_changed = update_url and (new_url != item.get("wookieepedia_url"))

    if remove_cover:
        cover_removed = delete_cover_file(config, item.get("cover_path"))
        new_cover_path = None
    elif cover_base64:
        img_bytes = decode_base64_image(cover_base64)
        new_cover_path, _ = save_cover_bytes(
            config,
            item_id=item_id,
            order_code=item.get("order_code"),
            image_bytes=img_bytes,
            old_cover_path=item.get("cover_path"),
        )
        cover_saved = True
    elif cover_image_url and cover_image_url.strip():
        try:
            img_bytes = download_remote_image(cover_image_url)
            new_cover_path, _ = save_cover_bytes(
                config,
                item_id=item_id,
                order_code=item.get("order_code"),
                image_bytes=img_bytes,
                old_cover_path=item.get("cover_path"),
            )
            cover_saved = True
        except EnricherError as exc:
            cover_error = str(exc)
            cover_http_status = exc.http_status
            if not (author_changed or url_changed or allow_partial_cover_error):
                raise

    did_db_write = author_changed or url_changed or cover_saved or cover_removed or (
        not cover_error and (update_author or update_url or remove_cover)
    )
    now = item.get("updated_at") or _now_utc_iso()
    backup_path: str | None = None

    if did_db_write:
        now = _now_utc_iso()
        with get_connection(config.db_path) as conn:
            conn.execute(
                """
                UPDATE catalog_items
                SET author = ?,
                    wookieepedia_url = ?,
                    cover_path = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_author, new_url, new_cover_path, now, item_id),
            )
            conn.commit()

        if create_backup:
            try:
                bp = create_json_backup(config, reason=f"enrich:{item_id}")
                backup_path = str(bp) if bp else None
            except OSError:
                backup_path = None

    partial = bool(cover_error and (author_changed or url_changed))
    warning = (
        _format_cover_failure_note(
            author_saved=author_changed,
            url_saved=url_changed,
            cover_error=cover_error,
            http_status=cover_http_status,
        )
        if cover_error
        else None
    )

    return {
        "ok": True if (not cover_error or partial) else False,
        "partial": partial,
        "id": item_id,
        "author": new_author,
        "wookieepedia_url": new_url,
        "cover_path": new_cover_path,
        "has_cover": bool(new_cover_path),
        "author_saved": author_changed,
        "url_saved": url_changed,
        "cover_saved": cover_saved,
        "cover_removed": cover_removed,
        "cover_error": cover_error,
        "cover_http_status": cover_http_status,
        "warning": warning,
        "updated_at": now,
        "backup_path": backup_path,
    }


def _enrich_item_auto(
    config: AppConfig,
    item: dict[str, Any],
    url_usage: int,
    *,
    fetch_cover: bool = True,
    fetch_author: bool = True,
    update_url: bool = True,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Auto-enrich one item from English Wookieepedia (used by batch processor)."""
    item_id = int(item["id"])
    has_cover = bool((item.get("cover_path") or "").strip())
    has_author = bool((item.get("author") or "").strip())
    existing_is_series = _is_series_level_url(item, url_usage)

    need_cover = fetch_cover and (overwrite or not has_cover)
    need_author = fetch_author and (overwrite or not has_author)
    need_url = update_url and (overwrite or existing_is_series or not item.get("wookieepedia_url"))

    if not (need_cover or need_author or need_url):
        return {"status": "skipped", "reason": "Ya completo"}

    existing_wiki_title = extract_english_wiki_title(item.get("wookieepedia_url"))
    chosen_title: str | None = None

    if existing_wiki_title and not existing_is_series:
        chosen_title = existing_wiki_title
    else:
        candidates = search_wookieepedia_candidates(
            item,
            series_wiki_title=existing_wiki_title if existing_is_series else None,
            limit=6,
        )
        if not candidates or candidates[0]["score"] < 15.0:
            return {"status": "not_found", "reason": "Sin coincidencia fiable en Wookieepedia (EN)"}
        chosen_title = candidates[0]["page_title"]

    details = fetch_wookieepedia_page_details(chosen_title, item_type=item.get("item_type"))

    do_author = need_author and bool(details.get("author"))
    do_cover = need_cover and bool(details.get("cover_image_url"))
    do_url = need_url and bool(details.get("page_url")) and (
        existing_is_series or not item.get("wookieepedia_url")
    )

    if not (do_author or do_cover or do_url):
        return {
            "status": "no_new_data",
            "page_title": details["page_title"],
            "reason": "Página encontrada sin portada ni autor nuevos",
        }

    res = apply_item_metadata_and_cover(
        config,
        item_id,
        author=details["author"] if do_author else None,
        update_author=do_author,
        wookieepedia_url=details["page_url"] if do_url else None,
        update_url=do_url,
        cover_image_url=details["cover_image_url"] if do_cover else None,
        create_backup=False,  # Consolidated backup at batch end
        allow_partial_cover_error=True,
    )

    author_updated = bool(res.get("author_saved"))
    url_updated = bool(res.get("url_saved"))
    cover_updated = bool(res.get("cover_saved"))
    cover_error = res.get("cover_error")

    if author_updated or url_updated or cover_updated:
        status = "enriched"
    elif cover_error:
        status = "cover_failed"
    else:
        status = "no_new_data"

    return {
        "status": status,
        "page_title": details["page_title"],
        "page_url": details["page_url"],
        "author_updated": author_updated,
        "cover_updated": cover_updated,
        "url_updated": url_updated,
        "author": res["author"],
        "cover_path": res["cover_path"],
        "cover_error": cover_error,
        "cover_http_status": res.get("cover_http_status"),
        "cover_warning": res.get("warning"),
    }


def query_batch_enrichment_targets(
    config: AppConfig,
    *,
    scope: str,
    era: str | None = None,
    source: str | None = None,
    item_ids: list[int] | None = None,
    only_accessible: bool = True,
    only_missing: bool = True,
    fetch_cover: bool = True,
    fetch_author: bool = True,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Select target items for controlled batch enrichment."""
    clauses: list[str] = []
    params: list[Any] = []

    if scope == "selected":
        ids = [int(i) for i in (item_ids or []) if isinstance(i, int) or str(i).isdigit()]
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        clauses.append(f"id IN ({placeholders})")
        params.extend(ids)
    elif scope == "era":
        if not era or not era.strip():
            raise EnricherError("Debes seleccionar una Era para el lote.", 400)
        clauses.append("era = ?")
        params.append(era.strip())
    elif scope == "source":
        if not source or not source.strip():
            raise EnricherError("Debes seleccionar una Serie para el lote.", 400)
        if source == "__NONE__":
            clauses.append("(source IS NULL OR TRIM(source) = '' OR TRIM(source) = '.')")
        else:
            clauses.append("source = ?")
            params.append(source.strip())
    elif scope == "all":
        pass
    else:
        raise EnricherError("Ámbito de lote inválido (usa era, source, selected o all).", 400)

    if only_accessible and scope != "selected":
        clauses.append("is_accessible = 1")

    if only_missing:
        missing_parts: list[str] = []
        if fetch_cover:
            missing_parts.append("(cover_path IS NULL OR TRIM(cover_path) = '')")
        if fetch_author:
            missing_parts.append("(author IS NULL OR TRIM(author) = '')")
        if missing_parts:
            clauses.append(f"({' OR '.join(missing_parts)})")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit_sql = f"LIMIT {int(limit)}" if (limit and limit > 0) else ""

    with get_connection(config.db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM catalog_items {where_sql} ORDER BY timeline_pos ASC, id ASC {limit_sql}",
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def _interruptible_sleep(seconds: float, cancel_event: threading.Event | None) -> None:
    if seconds <= 0:
        return
    if cancel_event is None:
        time.sleep(seconds)
        return
    cancel_event.wait(timeout=seconds)


def execute_batch_enrichment(
    config: AppConfig,
    *,
    scope: str,
    era: str | None = None,
    source: str | None = None,
    item_ids: list[int] | None = None,
    only_accessible: bool = True,
    only_missing: bool = True,
    fetch_cover: bool = True,
    fetch_author: bool = True,
    update_url: bool = True,
    limit: int | None = None,
    pause_seconds: float = 1.0,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Run controlled English Wookieepedia enrichment batch with courtesy pauses & live progress."""
    targets = query_batch_enrichment_targets(
        config,
        scope=scope,
        era=era,
        source=source,
        item_ids=item_ids,
        only_accessible=only_accessible,
        only_missing=only_missing,
        fetch_cover=fetch_cover,
        fetch_author=fetch_author,
        limit=limit,
    )

    pause = max(0.3, min(float(pause_seconds), 5.0))
    total = len(targets)

    if total == 0:
        return {
            "ok": True,
            "cancelled": False,
            "message": "No hay elementos pendientes que coincidan con los criterios del lote.",
            "total": 0,
            "processed": 0,
            "enriched": 0,
            "covers_downloaded": 0,
            "covers_failed": 0,
            "authors_updated": 0,
            "urls_updated": 0,
            "skipped": 0,
            "not_found": 0,
            "errors_count": 0,
            "errors": [],
            "cover_errors": [],
            "backup_path": None,
        }

    # Pre-compute URL sharing counts once so series URLs are detected accurately in O(1)
    url_counts: dict[str, int] = {}
    with get_connection(config.db_path) as conn:
        for r in conn.execute(
            """
            SELECT wookieepedia_url, COUNT(DISTINCT LOWER(TRIM(title))) AS cnt
            FROM catalog_items
            WHERE wookieepedia_url IS NOT NULL AND TRIM(wookieepedia_url) != ''
            GROUP BY wookieepedia_url
            """
        ).fetchall():
            url_counts[str(r[0])] = int(r[1])

    if progress_cb:
        progress_cb(0, total, f"Iniciando enriquecimiento desde Wookieepedia (EN) para {total} material(es)…")

    processed = 0
    enriched = 0
    covers_downloaded = 0
    covers_failed = 0
    authors_updated = 0
    urls_updated = 0
    skipped = 0
    not_found = 0
    errors: list[dict[str, Any]] = []
    cover_errors: list[dict[str, Any]] = []
    samples: list[dict[str, Any]] = []
    cancelled = False

    overwrite = not only_missing

    for idx, item in enumerate(targets, start=1):
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            break

        title = item.get("title") or f"#{item['id']}"
        order_code = item.get("order_code") or "XXXX"
        if progress_cb:
            progress_cb(
                idx - 1,
                total,
                f"[{idx}/{total}] Consultando Wookieepedia (EN): [{order_code}] {title}…",
            )

        url_usage = url_counts.get(item.get("wookieepedia_url") or "", 0)
        try:
            outcome = _enrich_item_auto(
                config,
                item,
                url_usage,
                fetch_cover=fetch_cover,
                fetch_author=fetch_author,
                update_url=update_url,
                overwrite=overwrite,
            )
            processed += 1
            st = outcome["status"]
            if st == "enriched":
                enriched += 1
                if outcome.get("cover_updated"):
                    covers_downloaded += 1
                if outcome.get("author_updated"):
                    authors_updated += 1
                if outcome.get("url_updated"):
                    urls_updated += 1
                if outcome.get("cover_error"):
                    covers_failed += 1
                    cover_errors.append(
                        {
                            "id": item["id"],
                            "order_code": order_code,
                            "title": title,
                            "reason": outcome.get("cover_warning") or outcome["cover_error"],
                            "detail": outcome["cover_error"],
                            "http_status": outcome.get("cover_http_status"),
                            "author_updated": bool(outcome.get("author_updated")),
                            "url_updated": bool(outcome.get("url_updated")),
                        }
                    )
                if len(samples) < 15:
                    samples.append(
                        {
                            "id": item["id"],
                            "order_code": order_code,
                            "title": title,
                            "author": outcome.get("author"),
                            "cover_updated": outcome.get("cover_updated", False),
                            "cover_warning": outcome.get("cover_warning"),
                            "page_url": outcome.get("page_url"),
                        }
                    )
            elif st == "cover_failed":
                covers_failed += 1
                cover_errors.append(
                    {
                        "id": item["id"],
                        "order_code": order_code,
                        "title": title,
                        "reason": outcome.get("cover_warning") or outcome.get("cover_error") or "Error al descargar portada",
                        "detail": outcome.get("cover_error"),
                        "http_status": outcome.get("cover_http_status"),
                        "author_updated": False,
                        "url_updated": False,
                    }
                )
            elif st == "skipped":
                skipped += 1
            else:
                not_found += 1
        except Exception as exc:
            processed += 1
            errors.append(
                {
                    "id": item["id"],
                    "order_code": order_code,
                    "title": title,
                    "error": str(exc),
                }
            )

        if progress_cb:
            cover_fail_part = f" · Portadas fallidas: {covers_failed}" if covers_failed else ""
            progress_cb(
                idx,
                total,
                f"Procesados {idx}/{total} · Portadas: {covers_downloaded}{cover_fail_part} · Autores: {authors_updated} · URLs: {urls_updated} · Sin coincidencia: {not_found}",
            )

        if idx < total:
            _interruptible_sleep(pause, cancel_event)

    backup_path: str | None = None
    if enriched > 0:
        try:
            bp = create_json_backup(config, reason=f"batch_enrich:{scope}:{enriched}")
            backup_path = str(bp) if bp else None
        except OSError:
            backup_path = None

    summary_prefix = "Lote cancelado por el usuario." if cancelled else "Enriquecimiento completado."
    cover_fail_summary = f", portadas fallidas: {covers_failed}" if covers_failed else ""
    return {
        "ok": len(errors) == 0 and covers_failed == 0,
        "cancelled": cancelled,
        "message": (
            f"{summary_prefix} Enriquecidos: {enriched}/{processed} "
            f"(portadas: {covers_downloaded}, autores: {authors_updated}, URLs: {urls_updated}{cover_fail_summary})."
        ),
        "total": total,
        "processed": processed,
        "enriched": enriched,
        "covers_downloaded": covers_downloaded,
        "covers_failed": covers_failed,
        "authors_updated": authors_updated,
        "urls_updated": urls_updated,
        "skipped": skipped,
        "not_found": not_found,
        "errors_count": len(errors),
        "errors": errors[:25],
        "cover_errors": cover_errors[:25],
        "samples": samples,
        "backup_path": backup_path,
    }
