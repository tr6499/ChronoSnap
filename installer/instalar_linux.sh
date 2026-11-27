#!/bin/sh
# Instalador visual do ChronoSnap para Linux.
cd "$(dirname "$0")" || exit 1

if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi

need_pkgs=0
command -v python3 >/dev/null 2>&1 || need_pkgs=1
python3 -c "import tkinter" >/dev/null 2>&1 || need_pkgs=1
python3 -c "import venv, ensurepip" >/dev/null 2>&1 || need_pkgs=1

if [ "$need_pkgs" -eq 1 ]; then
    echo "Instalando dependências do sistema (python3, venv, tkinter)..."
    if command -v apt-get >/dev/null 2>&1; then
        $SUDO apt-get update && $SUDO apt-get install -y python3 python3-venv python3-pip python3-tk
    elif command -v dnf >/dev/null 2>&1; then
        $SUDO dnf install -y python3 python3-pip python3-tkinter
    elif command -v yum >/dev/null 2>&1; then
        $SUDO yum install -y python3 python3-pip python3-tkinter
    elif command -v pacman >/dev/null 2>&1; then
        $SUDO pacman -S --noconfirm python python-pip tk
    elif command -v zypper >/dev/null 2>&1; then
        $SUDO zypper install -y python3 python3-pip python3-tk
    else
        echo "Gerenciador de pacotes não suportado. Instale python3, venv e tkinter manualmente."
        exit 1
    fi
fi

exec python3 installer.py
