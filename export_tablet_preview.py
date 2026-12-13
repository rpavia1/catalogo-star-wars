"""Generate a local preview export in `docs/` from SQLite and `<data_root>\\Portadas`.

Usage:
    .\\.venv\\Scripts\\python.exe export_tablet_preview.py

Then test locally:
    .\\.venv\\Scripts\\python.exe -m http.server 8080 -d docs
"""

from __future__ import annotations

from app.tablet_export import main

if __name__ == "__main__":
    raise SystemExit(main())
