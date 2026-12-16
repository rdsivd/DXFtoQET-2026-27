"""Windows desktop shortcut helper for DXF-to-QET Converter."""
from pathlib import Path
import base64
import os
import subprocess
import sys


def resource_path(name):
    """Locate bundled resources in source, PyInstaller onedir, or onefile."""
    candidates = [Path(__file__).resolve().parent / name]
    if getattr(sys, '_MEIPASS', None):
        candidates.insert(0, Path(sys._MEIPASS) / 'dxfqet' / name)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[-1]


def create_desktop_shortcut():
    if sys.platform != 'win32':
        raise RuntimeError('Desktop shortcut creation is currently supported on Windows only.')
    frozen = getattr(sys, 'frozen', False)
    if frozen:
        executable = Path(sys.executable).resolve()
        arguments = ''
        workdir = executable.parent
        icon = str(executable) + ',0'  # EXE icon remains valid when onefile unpacks
    else:
        project = Path(__file__).resolve().parent.parent
        executable = Path(sys.executable).resolve()
        pythonw = executable.with_name('pythonw.exe')
        if pythonw.is_file():
            executable = pythonw
        arguments = '"' + str(project / 'run.py') + '"'
        workdir = project
        iconfile = project / 'DXF_QET_Converter.ico'
        icon = str(iconfile) + ',0' if iconfile.is_file() else str(executable) + ',0'
    def ps_quote(value):
        return "'" + str(value).replace("'", "''") + "'"
    # Windows Shell COM creates a real .lnk shortcut in the user's Desktop folder.
    ps = (
        "$ErrorActionPreference='Stop';"
        "$desktop=[Environment]::GetFolderPath('Desktop');"
        "$shell=New-Object -ComObject WScript.Shell;"
        "$link=$shell.CreateShortcut((Join-Path $desktop 'DXF to QET Converter.lnk'));"
        f"$link.TargetPath={ps_quote(executable)};"
        f"$link.Arguments={ps_quote(arguments)};"
        f"$link.WorkingDirectory={ps_quote(workdir)};"
        f"$link.IconLocation={ps_quote(icon)};"
        "$link.Description='DXF to QElectroTech Converter - Ronny Desmedt';"
        "$link.Save();"
        "Write-Output $link.FullName"
    )
    encoded = base64.b64encode(ps.encode('utf-16le')).decode('ascii')
    proc = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                           '-EncodedCommand', encoded], capture_output=True,
                          text=True, timeout=30, check=False)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or 'Windows could not create the shortcut.')
    return proc.stdout.strip()
