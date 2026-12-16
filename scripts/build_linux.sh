#!/bin/sh
set -eu
python3 -m pip install -e . pyinstaller
python3 -m PyInstaller --noconfirm --clean --windowed --name DXF_QET_Converter --collect-all ezdxf --collect-all PySide6 run.py
