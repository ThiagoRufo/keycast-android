"""Gerenciador de espelhamento de tela + áudio (60 FPS GPU via scrcpy.exe) e rastreamento Win32."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import re
import subprocess
import threading
import time
from typing import Callable, Optional, Tuple

from .binaries import BIN_DIR, SCRCPY_EXE, mirror_binaries_ready, subprocess_no_window_kwargs
from .config import AppConfig

MIRROR_WINDOW_TITLE = "KeyCast — Tela do Jogo"
_TEXTURE_RE = re.compile(r"Texture:\s*(\d+)x(\d+)")

# APIs Win32 para localizar janela do scrcpy.exe e calcular área exata do vídeo
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL

_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.IsWindow.restype = wintypes.BOOL

_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL

_user32.IsIconic.argtypes = [wintypes.HWND]
_user32.IsIconic.restype = wintypes.BOOL

_user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD

_user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetClientRect.restype = wintypes.BOOL

_user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_user32.ClientToScreen.restype = wintypes.BOOL

_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND

_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.restype = wintypes.BOOL

_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.ShowWindow.restype = wintypes.BOOL

SW_RESTORE = 9


def compute_fitted_video_rect(
    client_x: int,
    client_y: int,
    client_w: int,
    client_h: int,
    tex_w: int,
    tex_h: int,
) -> Tuple[int, int, int, int]:
    """Calcula o retângulo interno real do vídeo (removendo eventuais tarjas pretas em tela cheia)."""
    if client_w <= 0 or client_h <= 0:
        return (client_x, client_y, max(1, client_w), max(1, client_h))
    if tex_w <= 0 or tex_h <= 0:
        return (client_x, client_y, client_w, client_h)

    scale = min(client_w / tex_w, client_h / tex_h)
    vid_w = max(1, int(round(tex_w * scale)))
    vid_h = max(1, int(round(tex_h * scale)))
    vid_x = client_x + (client_w - vid_w) // 2
    vid_y = client_y + (client_h - vid_h) // 2
    return (vid_x, vid_y, vid_w, vid_h)


def compute_android_touch_size(
    phys_w: int,
    phys_h: int,
    tex_w: int,
    tex_h: int,
) -> Tuple[int, int]:
    """Determina a resolução (largura, altura) do espaço de toque Android na orientação atual."""
    if phys_w > 0 and phys_h > 0:
        if tex_w > 0 and tex_h > 0:
            if tex_w > tex_h:
                return (max(phys_w, phys_h), min(phys_w, phys_h))
            return (min(phys_w, phys_h), max(phys_w, phys_h))
        return (phys_w, phys_h)
    if tex_w > 0 and tex_h > 0:
        return (tex_w, tex_h)
    return (1080, 1920)


def _find_visible_hwnd_for_pid(pid: int) -> Optional[int]:
    found: list[int] = []

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        proc_id = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
        if proc_id.value == pid:
            rect = wintypes.RECT()
            if _user32.GetClientRect(hwnd, ctypes.byref(rect)):
                if (rect.right - rect.left) >= 100 and (rect.bottom - rect.top) >= 100:
                    found.append(int(hwnd))
                    return False
        return True

    cb = _WNDENUMPROC(_callback)
    _user32.EnumWindows(cb, 0)
    return found[0] if found else None


class ScreenMirrorManager:
    """Inicia e monitora a janela de espelhamento GPU (vídeo + áudio) do scrcpy.exe."""

    def __init__(
        self,
        on_status_change: Optional[Callable[[bool], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_status_change = on_status_change
        self._on_log = on_log

        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen] = None
        self._serial: str = ""
        self._hwnd: Optional[int] = None
        self._texture_size: Tuple[int, int] = (0, 0)
        self._phys_size: Tuple[int, int] = (0, 0)
        self._running = False
        self._stopping = False
        self._audio_enabled_current = False
        self._audio_fallback_attempted = False
        self._last_config: Optional[AppConfig] = None
        self._started_at: float = 0.0

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running and self._proc is not None and self._proc.poll() is None

    @property
    def audio_active(self) -> bool:
        with self._lock:
            return self.is_running and self._audio_enabled_current

    @property
    def texture_size(self) -> Tuple[int, int]:
        with self._lock:
            return self._texture_size

    def get_touch_screen_size(self) -> Tuple[int, int]:
        """Retorna a resolução Android atual (Portrait ou Landscape) para injeção de toques."""
        with self._lock:
            pw, ph = self._phys_size
            tw, th = self._texture_size
        return compute_android_touch_size(pw, ph, tw, th)

    def set_physical_size(self, width: int, height: int) -> None:
        with self._lock:
            if width > 0 and height > 0:
                self._phys_size = (width, height)

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def start(
        self,
        serial: str,
        config: AppConfig,
        phys_w: int = 0,
        phys_h: int = 0,
        sdk_int: int = 0,
    ) -> None:
        """Abre a janela de espelhamento de tela (+ áudio opcional) para o celular."""
        if not mirror_binaries_ready():
            raise RuntimeError(
                "Motor de espelhamento (scrcpy.exe) não encontrado em bin/."
            )

        self.stop()

        with self._lock:
            self._serial = serial
            self._last_config = config
            if phys_w > 0 and phys_h > 0:
                self._phys_size = (phys_w, phys_h)
            self._audio_fallback_attempted = False
            want_audio = config.mirror_audio and (sdk_int == 0 or sdk_int >= 30)
            if config.mirror_audio and 0 < sdk_int < 30:
                self._log(
                    f"Android API {sdk_int} (< Android 11) não suporta áudio via USB; espelhando somente vídeo."
                )

        self._launch_process(serial, config, enable_audio=want_audio)

    def _launch_process(
        self,
        serial: str,
        config: AppConfig,
        enable_audio: bool,
    ) -> None:
        cmd = [
            str(SCRCPY_EXE),
            "-s",
            serial,
            "--keyboard=disabled",
            "--mouse=sdk",
            "--no-clipboard-autosync",
            f"--window-title={MIRROR_WINDOW_TITLE}",
            f"--max-fps={config.mirror_max_fps}",
            f"--video-bit-rate={config.mirror_bitrate}",
        ]

        if config.mirror_max_size > 0:
            cmd.append(f"--max-size={config.mirror_max_size}")

        if enable_audio:
            cmd.append("--audio-buffer=40")
        else:
            cmd.append("--no-audio")

        if config.mirror_stay_awake:
            cmd.append("--stay-awake")
        if config.mirror_turn_screen_off:
            cmd.append("--turn-screen-off")
        if config.mirror_always_on_top:
            cmd.append("--always-on-top")

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(BIN_DIR),
            **subprocess_no_window_kwargs(),
        )

        with self._lock:
            self._proc = proc
            self._hwnd = None
            self._texture_size = (0, 0)
            self._running = True
            self._stopping = False
            self._audio_enabled_current = enable_audio
            self._started_at = time.monotonic()

        audio_txt = "vídeo + áudio" if enable_audio else "somente vídeo"
        self._log(
            f"Espelhamento iniciado ({audio_txt}, {config.mirror_max_fps} FPS, {config.mirror_bitrate}). "
            f"Compartilhe a janela '{MIRROR_WINDOW_TITLE}' no Discord/OBS/Meet!"
        )

        if self._on_status_change:
            self._on_status_change(True)

        threading.Thread(
            target=self._watch_process,
            args=(proc,),
            name="ScreenMirrorWatcher",
            daemon=True,
        ).start()

    def _watch_process(self, proc: subprocess.Popen) -> None:
        audio_error_seen = False
        if proc.stdout is not None:
            try:
                for line in proc.stdout:
                    text = line.strip()
                    if not text:
                        continue
                    m = _TEXTURE_RE.search(text)
                    if m:
                        tw, th = int(m.group(1)), int(m.group(2))
                        with self._lock:
                            if self._proc is proc:
                                self._texture_size = (tw, th)
                        orient = "Horizontal (Paisagem)" if tw > th else "Vertical (Retrato)"
                        self._log(f"[Tela] Resolução do espelhamento: {tw}x{th} ({orient})")
                        continue

                    lower = text.lower()
                    if "audio" in lower and (
                        "error" in lower
                        or "could not" in lower
                        or "not supported" in lower
                        or "disabled" in lower
                        or "fail" in lower
                    ):
                        audio_error_seen = True
                    if "error:" in lower or "warn:" in lower:
                        self._log(f"[Tela] {text}")
            except Exception:
                pass

        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass

        should_retry_no_audio = False
        notify_stopped = False

        with self._lock:
            if self._proc is not proc:
                return
            elapsed = time.monotonic() - self._started_at
            was_stopping = self._stopping
            if (
                not was_stopping
                and self._audio_enabled_current
                and not self._audio_fallback_attempted
                and (audio_error_seen or (proc.returncode != 0 and elapsed < 4.0))
                and self._last_config is not None
            ):
                self._audio_fallback_attempted = True
                should_retry_no_audio = True
                serial = self._serial
                cfg = self._last_config
            else:
                self._proc = None
                self._hwnd = None
                self._running = False
                notify_stopped = True

        if should_retry_no_audio:
            self._log(
                "Áudio USB não suportado por este aparelho/app. Reabrindo espelhamento somente com vídeo..."
            )
            self._launch_process(serial, cfg, enable_audio=False)
            return

        if notify_stopped:
            self._log("Janela de espelhamento fechada.")
            if self._on_status_change:
                self._on_status_change(False)

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
            self._stopping = True
            self._proc = None
            self._hwnd = None
            was_running = self._running
            self._running = False

        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        if was_running and self._on_status_change:
            self._on_status_change(False)

    def get_hwnd(self) -> Optional[int]:
        """Retorna o HWND atual da janela do scrcpy.exe (com descoberta sob demanda)."""
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None:
                self._hwnd = None
                return None
            hwnd = self._hwnd
            pid = proc.pid

        if hwnd and _user32.IsWindow(hwnd) and _user32.IsWindowVisible(hwnd):
            return hwnd

        discovered = _find_visible_hwnd_for_pid(pid)
        if discovered:
            with self._lock:
                if self._proc is proc:
                    self._hwnd = discovered
        return discovered

    def is_minimized(self) -> bool:
        hwnd = self.get_hwnd()
        if not hwnd:
            return True
        return bool(_user32.IsIconic(hwnd))

    def is_foreground(self) -> bool:
        hwnd = self.get_hwnd()
        if not hwnd:
            return False
        return int(_user32.GetForegroundWindow() or 0) == hwnd

    def focus_window(self) -> bool:
        hwnd = self.get_hwnd()
        if not hwnd:
            return False
        try:
            if _user32.IsIconic(hwnd):
                _user32.ShowWindow(hwnd, SW_RESTORE)
            _user32.SetForegroundWindow(hwnd)
            return True
        except Exception:
            return False

    def get_video_rect(self) -> Optional[Tuple[int, int, int, int]]:
        """Retorna (x, y, w, h) em coordenadas de tela da área exata do vídeo do jogo."""
        hwnd = self.get_hwnd()
        if not hwnd or _user32.IsIconic(hwnd):
            return None

        rect = wintypes.RECT()
        if not _user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        client_w = rect.right - rect.left
        client_h = rect.bottom - rect.top
        if client_w < 50 or client_h < 50:
            return None

        pt = wintypes.POINT(0, 0)
        if not _user32.ClientToScreen(hwnd, ctypes.byref(pt)):
            return None

        with self._lock:
            tw, th = self._texture_size

        return compute_fitted_video_rect(pt.x, pt.y, client_w, client_h, tw, th)
