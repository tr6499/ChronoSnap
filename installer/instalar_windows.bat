@echo off
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"

if not defined PY (
    echo Python nao encontrado. Instalando Python 3.12 via winget...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo Falha ao instalar o Python. Instale-o manualmente em https://www.python.org/downloads/ e execute novamente.
        pause
        exit /b 1
    )
    echo Python instalado. Feche esta janela e execute o instalador novamente.
    pause
    exit /b 0
)

start "" %PY% "%~dp0installer.py"
