@echo off
setlocal
title Detener Catalogo Star Wars Canon

echo Buscando servidor local en http://127.0.0.1:8000 ...
set "FOUND=0"

for /f "tokens=1-5" %%a in ('netstat -ano -p TCP') do (
    if /i "%%b"=="127.0.0.1:8000" (
        if /i "%%d"=="LISTENING" (
            if not "%%e"=="0" (
                echo Deteniendo proceso PID %%e ...
                taskkill /PID %%e /F /T >nul 2>&1
                set "FOUND=1"
            )
        )
    )
)

if "%FOUND%"=="1" (
    echo Servidor del Catalogo Star Wars detenido correctamente.
) else (
    echo No se encontro ningun servidor activo escuchando en el puerto 8000.
)

timeout /t 3 >nul 2>&1
endlocal
