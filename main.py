"""Ponto de entrada do KeyCast."""

from __future__ import annotations

import ctypes
import sys

from src import APP_NAME
from src.config import AppConfig
from src.ui import KeyCastApp

ERROR_ALREADY_EXISTS = 183
MB_OK = 0x00000000
MB_ICONINFORMATION = 0x00000040


def _acquire_single_instance_mutex():
    """Impede duas instâncias simultâneas (evita conflito de hooks de teclado)."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p

    handle = kernel32.CreateMutexW(
        None, False, "Local\\KeyCastAndroid_SingleInstance_v1"
    )
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return None
    return handle


def main() -> int:
    mutex = _acquire_single_instance_mutex()
    if mutex is None:
        ctypes.windll.user32.MessageBoxW(
            None,
            f"O {APP_NAME} já está em execução.\n\n"
            "Procure o ícone na bandeja do sistema (canto inferior direito, perto do relógio).",
            APP_NAME,
            MB_OK | MB_ICONINFORMATION,
        )
        return 0

    config = AppConfig.load()
    if "--minimized" in sys.argv:
        config.start_minimized = True

    app = KeyCastApp(config)
    try:
        app.mainloop()
    finally:
        try:
            ctypes.windll.kernel32.CloseHandle(mutex)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
