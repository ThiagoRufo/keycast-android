"""Resolução centralizada de diretórios (modo código-fonte e modo executável congelado)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Retorna True quando executado a partir do executável compilado (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def get_app_dir() -> Path:
    """Diretório base onde ficam o executável (ou raiz do projeto), bin/, docs/ e assets/."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """Diretório gravável para configurações e perfis do usuário (config.json, game_profiles.json)."""
    if is_frozen():
        base = Path(os.environ.get("APPDATA") or Path.home())
        data_dir = base / "KeyCast"
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return data_dir
    return get_app_dir()


APP_DIR = get_app_dir()
PROJECT_ROOT = APP_DIR
DATA_DIR = get_data_dir()
BIN_DIR = APP_DIR / "bin"
DOCS_DIR = APP_DIR / "docs"
ASSETS_DIR = APP_DIR / "assets"
MANUAL_PDF_PATH = DOCS_DIR / "Manual_KeyCast.pdf"
ICON_PATH = ASSETS_DIR / "keycast.ico"
