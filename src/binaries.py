"""Localização e verificação dos binários oficiais (ADB, scrcpy-server e scrcpy.exe)."""

from __future__ import annotations

import io
import os
import subprocess
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from . import SCRCPY_SERVER_VERSION
from .paths import BIN_DIR, PROJECT_ROOT

ADB_EXE = BIN_DIR / "adb.exe"
SCRCPY_EXE = BIN_DIR / "scrcpy.exe"
SCRCPY_SERVER = BIN_DIR / "scrcpy-server"

REQUIRED_FILES = (
    "adb.exe",
    "AdbWinApi.dll",
    "AdbWinUsbApi.dll",
    "scrcpy-server",
)

MIRROR_REQUIRED_FILES = (
    "scrcpy.exe",
    "SDL3.dll",
    "avcodec-63.dll",
    "avformat-63.dll",
    "avutil-61.dll",
    "swresample-7.dll",
)

SCRCPY_DOWNLOAD_URL = (
    f"https://github.com/Genymobile/scrcpy/releases/download/"
    f"v{SCRCPY_SERVER_VERSION}/scrcpy-win64-v{SCRCPY_SERVER_VERSION}.zip"
)


def subprocess_no_window_kwargs() -> dict:
    """Retorna kwargs para subprocess sem abrir janela preta de console no Windows."""
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return {
            "creationflags": subprocess.CREATE_NO_WINDOW,
            "startupinfo": si,
        }
    return {}


def binaries_ready() -> bool:
    """Verifica se os binários básicos (ADB + scrcpy-server) estão presentes em bin/."""
    return all((BIN_DIR / name).is_file() for name in REQUIRED_FILES)


def mirror_binaries_ready() -> bool:
    """Verifica se o motor completo de espelhamento de tela/áudio (scrcpy.exe) está em bin/."""
    return binaries_ready() and all(
        (BIN_DIR / name).is_file() for name in MIRROR_REQUIRED_FILES
    )


def missing_binaries() -> list[str]:
    """Retorna a lista de arquivos ausentes em bin/."""
    all_req = REQUIRED_FILES + MIRROR_REQUIRED_FILES
    return [name for name in all_req if not (BIN_DIR / name).is_file()]


def ensure_binaries(log_cb: Optional[Callable[[str], None]] = None) -> bool:
    """Garante que ADB, scrcpy-server e scrcpy.exe existam em bin/, baixando se necessário."""
    if mirror_binaries_ready():
        return True

    if log_cb:
        log_cb(
            f"Baixando componentes ADB + scrcpy v{SCRCPY_SERVER_VERSION} (vídeo/áudio/controle)..."
        )

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        SCRCPY_DOWNLOAD_URL,
        headers={"User-Agent": "KeyCast/1.1"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = resp.read()

    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            filename = Path(info.filename).name
            (BIN_DIR / filename).write_bytes(zf.read(info))

    missing = missing_binaries()
    if missing:
        raise RuntimeError(f"Falha ao extrair componentes: {', '.join(missing)}")

    if log_cb:
        log_cb("Componentes ADB e espelhamento de tela prontos.")
    return True
