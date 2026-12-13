# Catálogo Star Wars Canon

Aplicación web local en Python para gestionar la colección digital del canon de Star Wars almacenada en Google Drive (modo *Transmitir archivos* / *Stream files*).

## Arquitectura y seguridad (Modo Streaming)
- **Código local:** Este workspace (`C:\Users\Rubén\Documents\Proyectos\Catálogo Star Wars`), fuera de Google Drive para evitar sincronizar `.venv` y archivos temporales.
- **Datos remotos (Google Drive):** Configurados dinámicamente en `config.json` (`data_root`).
- **Base de datos local:** SQLite en `%LOCALAPPDATA%\StarWarsCatalog\catalog.db` para evitar bloqueos y conflictos de sincronización.
- **Regla estricta de Streaming:** Ningún módulo abre archivos multimedia dentro de `Canon/` en modo lectura, ni calcula hashes ni lee metadatos internos. Solo se inspeccionan nombres y existencia mediante `os.scandir()` y `Path.exists()`.

## Estructura del proyecto
```
├── config.json          # Ruta dinámica data_root y parámetros del índice
├── requirements.txt     # Dependencias Python (FastAPI, Uvicorn, openpyxl, Pydantic, Jinja2)
├── app/
│   ├── config.py        # Carga dinámica de rutas UTF-8 con pathlib.Path
│   ├── sanitizer.py     # Limpieza de texto (\xa0) y sanitización segura para nombres Windows
│   ├── excel_loader.py  # Lectura segura del índice Excel + normalización Order + hipervínculos
│   ├── fs_scanner.py    # Escáner de nombres/existencia en Google Drive (sin abrir archivos)
│   ├── database.py      # Esquema y operaciones SQLite local
│   └── main.py          # Backend FastAPI (listo para Bloque 2)
└── scripts/
    └── diagnostic.py    # Diagnóstico de solo lectura e importación inicial a SQLite
```

## Uso del diagnóstico inicial
```powershell
.\.venv\Scripts\python.exe scripts\diagnostic.py
```
