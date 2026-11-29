"""Hook global de teclado Windows (WH_KEYBOARD_LL) em thread dedicada e não-bloqueante."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import queue
import threading
from dataclasses import dataclass
from typing import Callable, Optional, Set

from .hid_keymap import (
    DeadKeyComposer,
    HID_MOD_LALT,
    HID_MOD_LCTRL,
    HID_MOD_LSHIFT,
    HID_MOD_RALT,
    HID_MOD_RCTRL,
    HID_MOD_RSHIFT,
    VK_CAPITAL,
    VK_CONTROL,
    VK_LCONTROL,
    VK_LMENU,
    VK_LSHIFT,
    VK_LWIN,
    VK_MENU,
    VK_PAUSE,
    VK_RCONTROL,
    VK_RMENU,
    VK_RSHIFT,
    VK_RWIN,
    VK_SCROLL,
    VK_SHIFT,
    VK_SPACE,
    VK_TAB,
    is_synthetic_altgr_lctrl,
)

# Constantes Win32 para WH_KEYBOARD_LL
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10

# Tipos seguros para Windows 64-bit
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HHOOK = ctypes.c_void_p
HINSTANCE = ctypes.c_void_p
HKL = ctypes.c_void_p
HWND = ctypes.c_void_p
ULONG_PTR = ctypes.c_size_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = HHOOK

user32.CallNextHookEx.argtypes = [HHOOK, ctypes.c_int, WPARAM, LPARAM]
user32.CallNextHookEx.restype = LRESULT

user32.UnhookWindowsHookEx.argtypes = [HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL

user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    HWND,
    wintypes.UINT,
    wintypes.UINT,
]
user32.GetMessageW.restype = wintypes.BOOL

user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL

user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT

user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    WPARAM,
    LPARAM,
]
user32.PostThreadMessageW.restype = wintypes.BOOL

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = HWND

user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

user32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
user32.GetKeyboardLayout.restype = HKL

user32.GetKeyState.argtypes = [ctypes.c_int]
user32.GetKeyState.restype = ctypes.c_short

user32.ToUnicodeEx.argtypes = [
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_ubyte),
    wintypes.LPWSTR,
    ctypes.c_int,
    wintypes.UINT,
    HKL,
]
user32.ToUnicodeEx.restype = ctypes.c_int

kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


@dataclass(frozen=True)
class RawKeyEvent:
    """Evento bruto de teclado capturado pelo hook."""

    vk_code: int
    scan_code: int
    is_extended: bool
    is_down: bool


def translate_vk_to_unicode(
    vk_code: int,
    scan_code: int,
    hid_mods: int,
    caps_lock_on: bool,
    composer: DeadKeyComposer,
) -> Optional[str]:
    """Traduz uma tecla Windows usando o layout ativo do Windows sem alterar estado global."""
    key_state = (ctypes.c_ubyte * 256)()

    shift_down = bool(hid_mods & (HID_MOD_LSHIFT | HID_MOD_RSHIFT))
    ctrl_down = bool(hid_mods & (HID_MOD_LCTRL | HID_MOD_RCTRL))
    lalt_down = bool(hid_mods & HID_MOD_LALT)
    altgr_down = bool(hid_mods & HID_MOD_RALT)

    if shift_down:
        key_state[VK_SHIFT] = 0x80
        if hid_mods & HID_MOD_LSHIFT:
            key_state[VK_LSHIFT] = 0x80
        if hid_mods & HID_MOD_RSHIFT:
            key_state[VK_RSHIFT] = 0x80

    if altgr_down:
        # No Windows, AltGr é representado na tabela de layout como Ctrl + Alt
        key_state[VK_CONTROL] = 0x80
        key_state[VK_LCONTROL] = 0x80
        key_state[VK_MENU] = 0x80
        key_state[VK_RMENU] = 0x80
    else:
        if ctrl_down:
            key_state[VK_CONTROL] = 0x80
        if lalt_down:
            key_state[VK_MENU] = 0x80

    if caps_lock_on:
        key_state[VK_CAPITAL] = 0x01

    fg_hwnd = user32.GetForegroundWindow()
    tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
    hkl = user32.GetKeyboardLayout(tid)
    if not hkl:
        hkl = user32.GetKeyboardLayout(0)

    buf = ctypes.create_unicode_buffer(8)
    # wFlags = 0x04 (Windows 10 1607+): não altera o estado de dead keys do kernel
    res = user32.ToUnicodeEx(vk_code, scan_code & 0xFF, key_state, buf, 8, 4, hkl)
    if res == -1:
        # Dead key (ex: ´, ~, ^, `)
        return composer.feed_dead_key(buf.value)
    if res > 0:
        text = buf.value[:res]
        # Ignora caracteres de controle (Ctrl+letra gera 0x01..0x1F)
        if any(ord(c) < 0x20 for c in text):
            return None
        return composer.feed_char(text)
    return None


def matches_hotkey(
    hotkey: str,
    vk_code: int,
    ctrl_down: bool,
    alt_down: bool,
    shift_down: bool,
) -> bool:
    """Verifica se o evento de tecla corresponde ao atalho configurado."""
    if not hotkey or hotkey == "none":
        return False
    if hotkey == "ctrl+alt+k":
        return ctrl_down and alt_down and not shift_down and vk_code == ord("K")
    if hotkey == "ctrl+alt+g":
        return ctrl_down and alt_down and not shift_down and vk_code == ord("G")
    if hotkey == "ctrl+alt+space":
        return ctrl_down and alt_down and not shift_down and vk_code == VK_SPACE
    if hotkey == "scroll_lock":
        return vk_code == VK_SCROLL and not ctrl_down and not alt_down
    if hotkey == "pause":
        return vk_code == VK_PAUSE and not ctrl_down and not alt_down
    if hotkey == "f7":
        return vk_code == 0x76 and not ctrl_down and not alt_down and not shift_down
    if hotkey == "f8":
        return vk_code == 0x77 and not ctrl_down and not alt_down and not shift_down
    if hotkey == "f9":
        return vk_code == 0x78 and not ctrl_down and not alt_down and not shift_down
    if hotkey == "f10":
        return vk_code == 0x79 and not ctrl_down and not alt_down and not shift_down
    if hotkey == "f12":
        return vk_code == 0x7B and not ctrl_down and not alt_down and not shift_down
    return False


class WindowsKeyboardHook:
    """Captura teclado global no Windows sem congelar o sistema operacional."""

    def __init__(
        self,
        on_key_event: Callable[[RawKeyEvent], None],
        on_toggle_hotkey: Callable[[], None],
        hotkey: str = "ctrl+alt+k",
        on_mode_switch_hotkey: Optional[Callable[[], None]] = None,
        mode_switch_hotkey: str = "f8",
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_key_event = on_key_event
        self._on_toggle_hotkey = on_toggle_hotkey
        self._hotkey = hotkey
        self._on_mode_switch_hotkey = on_mode_switch_hotkey
        self._mode_switch_hotkey = mode_switch_hotkey
        self._on_log = on_log

        self._capturing = False
        self._allow_alt_tab_passthrough = False
        self._state_lock = threading.Lock()

        # Estado de teclas fisicamente pressionadas (acessado apenas na thread do hook)
        self._held_vks: Set[int] = set()
        self._passthrough_up_vks: Set[int] = set()
        self._swallowed_hotkey_vks: Set[int] = set()
        self._needs_passthrough_snapshot = False

        self._event_queue: queue.SimpleQueue[Optional[object]] = queue.SimpleQueue()
        self._hook_handle: Optional[int] = None
        self._hook_thread_id: Optional[int] = None
        self._hook_proc: Optional[HOOKPROC] = None

        self._started_event = threading.Event()
        self._start_error: Optional[Exception] = None
        self._stop_event = threading.Event()

        self._hook_thread: Optional[threading.Thread] = None
        self._dispatch_thread: Optional[threading.Thread] = None

    @property
    def capturing(self) -> bool:
        return self._capturing

    def set_hotkey(self, hotkey: str) -> None:
        with self._state_lock:
            self._hotkey = hotkey

    def set_mode_switch_hotkey(self, hotkey: str) -> None:
        with self._state_lock:
            self._mode_switch_hotkey = hotkey

    def set_capturing(
        self,
        enabled: bool,
        allow_alt_tab_passthrough: bool = False,
    ) -> None:
        with self._state_lock:
            was = self._capturing
            self._capturing = enabled
            self._allow_alt_tab_passthrough = allow_alt_tab_passthrough
            if enabled and not was:
                self._needs_passthrough_snapshot = True

    def start(self) -> None:
        if self._hook_thread and self._hook_thread.is_alive():
            return
        self._stop_event.clear()
        self._started_event.clear()
        self._start_error = None

        self._dispatch_thread = threading.Thread(
            target=self._dispatch_loop,
            name="KeyboardEventDispatcher",
            daemon=True,
        )
        self._dispatch_thread.start()

        self._hook_thread = threading.Thread(
            target=self._hook_loop,
            name="Win32KeyboardHook",
            daemon=True,
        )
        self._hook_thread.start()
        self._started_event.wait(timeout=3.0)
        if self._start_error is not None:
            raise self._start_error

    def stop(self) -> None:
        self._stop_event.set()
        self.set_capturing(False)
        tid = self._hook_thread_id
        if tid:
            try:
                user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        self._event_queue.put(None)
        if self._hook_thread and self._hook_thread.is_alive():
            self._hook_thread.join(timeout=2.0)
        if self._dispatch_thread and self._dispatch_thread.is_alive():
            self._dispatch_thread.join(timeout=2.0)

    def _dispatch_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._event_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            try:
                if item == "TOGGLE":
                    self._on_toggle_hotkey()
                elif item == "MODE_SWITCH":
                    if self._on_mode_switch_hotkey:
                        self._on_mode_switch_hotkey()
                elif isinstance(item, RawKeyEvent):
                    self._on_key_event(item)
            except Exception as exc:
                if self._on_log:
                    self._on_log(f"Erro ao processar tecla: {exc}")

    def _hook_loop(self) -> None:
        self._hook_thread_id = kernel32.GetCurrentThreadId()
        self._hook_proc = HOOKPROC(self._low_level_proc)

        handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        if not handle:
            err = ctypes.get_last_error()
            self._start_error = OSError(
                f"Falha ao instalar hook global de teclado (erro Win32 {err})."
            )
            self._started_event.set()
            return

        self._hook_handle = handle
        self._started_event.set()

        msg = wintypes.MSG()
        try:
            while not self._stop_event.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hook_handle:
                user32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = None

    def _low_level_proc(self, nCode: int, wParam: int, lParam: int) -> int:
        if nCode < 0:
            return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

        kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        flags = int(kb.flags)

        # Ignora eventos sintéticos injetados por software
        if flags & LLKHF_INJECTED:
            return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

        is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)
        is_up = wParam in (WM_KEYUP, WM_SYSKEYUP)
        if not (is_down or is_up):
            return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

        vk_code = int(kb.vkCode)
        scan_code = int(kb.scanCode)
        is_extended = bool(flags & LLKHF_EXTENDED)

        # Snapshot de teclas que já estavam pressionadas no PC antes de iniciar captura
        if self._needs_passthrough_snapshot:
            self._passthrough_up_vks = set(self._held_vks)
            self._needs_passthrough_snapshot = False

        capturing = self._capturing
        hotkey = self._hotkey
        mode_switch_hotkey = self._mode_switch_hotkey
        allow_alt_tab = self._allow_alt_tab_passthrough

        # Filtro essencial para ABNT2: Windows envia Left Ctrl sintético (0x21D) antes do AltGr
        if is_synthetic_altgr_lctrl(vk_code, scan_code):
            if capturing:
                return 1
            return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

        # Estado atual de modificadores para detecção do atalho global
        ctrl_down = (VK_LCONTROL in self._held_vks) or (VK_RCONTROL in self._held_vks)
        alt_down = (VK_LMENU in self._held_vks) or (VK_RMENU in self._held_vks)
        shift_down = (VK_LSHIFT in self._held_vks) or (VK_RSHIFT in self._held_vks)

        # Verifica atalho global (funciona tanto capturando quanto livre!)
        if is_down and matches_hotkey(hotkey, vk_code, ctrl_down, alt_down, shift_down):
            if vk_code not in self._swallowed_hotkey_vks:
                self._swallowed_hotkey_vks.add(vk_code)
                self._event_queue.put("TOGGLE")
            return 1

        # Atalho rápido Jogo ↔ Chat (ativo apenas enquanto teclado está no celular)
        if (
            capturing
            and is_down
            and matches_hotkey(
                mode_switch_hotkey, vk_code, ctrl_down, alt_down, shift_down
            )
        ):
            if vk_code not in self._swallowed_hotkey_vks:
                self._swallowed_hotkey_vks.add(vk_code)
                self._event_queue.put("MODE_SWITCH")
            return 1

        if is_up and vk_code in self._swallowed_hotkey_vks:
            self._swallowed_hotkey_vks.discard(vk_code)
            self._held_vks.discard(vk_code)
            return 1

        # Atualiza rastreamento físico de teclas pressionadas
        if is_down:
            self._held_vks.add(vk_code)
        else:
            self._held_vks.discard(vk_code)

        if not capturing:
            return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

        # Deixa KEY UP de teclas pré-pressionadas (ex: Ctrl/Alt do atalho) chegar ao Windows
        # para evitar teclas travadas no notebook!
        if is_up and vk_code in self._passthrough_up_vks:
            self._passthrough_up_vks.discard(vk_code)
            return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

        # No modo "Área de Digitação Direta", permite Alt+Tab para sair da janela facilmente
        if allow_alt_tab and alt_down and vk_code == VK_TAB:
            return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

        # Encaminha para o worker de envio ao Android e bloqueia no Windows
        self._event_queue.put(
            RawKeyEvent(
                vk_code=vk_code,
                scan_code=scan_code,
                is_extended=is_extended,
                is_down=is_down,
            )
        )
        return 1
