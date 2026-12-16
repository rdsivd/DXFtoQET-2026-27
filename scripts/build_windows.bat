@echo off
python -m pip install -e . pyinstaller
python -m PyInstaller --noconfirm --clean --windowed --name DXF_QET_Converter --collect-all ezdxf --collect-all PySide6 run.py
pause
