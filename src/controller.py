"""Orquestrador principal: USB ADB, Sessão Android, Hook de Teclado, Espelhamento e Keymapper."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import threading
import time
import winsound
from dataclasses import dataclass
from enum import Enum
from typing import Callable, List, Optional, Set, Tuple

from .adb_manager import AdbDeviceMonitor, DeviceInfo
from .binaries import ensure_binaries
from .config import AppConfig
from .hid_keymap import (
    AKEYCODE_APP_SWITCH,
    AKEYCODE_BACK,
    AKEYCODE_HOME,
    AKEYCODE_POWER,
    AKEYCODE_VOLUME_DOWN,
    AKEYCODE_VOLUME_MUTE,
    AKEYCODE_VOLUME_UP,
    AKEY_EVENT_ACTION_DOWN,
    AKEY_EVENT_ACTION_UP,
    DeadKeyComposer,
    HID_MOD_LALT,
    HID_MOD_LCTRL,
    HID_MOD_LGUI,
    HID_MOD_RCTRL,
    HID_MOD_RGUI,
    HidKeyboardState,
    SDK_SHORTCUT_VK_TO_ANDROID,
    SDK_SPECIAL_VK_TO_ANDROID,
    VK_CAPITAL,
    VK_TO_HID_MOD,
    VK_VOLUME_DOWN,
    VK_VOLUME_MUTE,
    VK_VOLUME_UP,
    can_inject_text_directly,
    friendly_key_name,
    hid_mods_to_android_meta,
)
from .keyboard_hook import RawKeyEvent, WindowsKeyboardHook, translate_vk_to_unicode, user32
from .keymapper import GameProfile, ProfileStore, TouchKeyMapperEngine
from .screen_mirror import ScreenMirrorManager
from .scrcpy_protocol import ScrcpyControlSession


class ConnectionStatus(str, Enum):
    WAITING_USB = "waiting_usb"
    UNAUTHORIZED = "unauthorized"
    OFFLINE = "offline"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"


@dataclass(frozen=True)
class AppStateSnapshot:
    """Fotografia imutável do estado atual para atualização da UI, Tray, HUD e Overlay."""

    status: ConnectionStatus
    device: Optional[DeviceInfo]
    active_mode: str  # "uhid" | "sdk" | ""
    fallback_notice: str
    global_capture: bool
    direct_box_focused: bool
    mirror_focused: bool
    is_capturing: bool
    keys_sent: int
    last_key: str
    error_message: str
    hotkey_label: str
    mode_switch_short: str
    caps_lock_led: bool
    mirror_running: bool
    mirror_audio_active: bool
    gaming_mode: bool
    active_profile_name: str
    overlay_editing: bool


# ---------------------------------------------------------------------------
# Utilitários Win32 para Área de Transferência (UTF-16 / CF_UNICODETEXT)
# ---------------------------------------------------------------------------
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32_clip = ctypes.WinDLL("user32", use_last_error=True)

_user32_clip.OpenClipboard.argtypes = [wintypes.HWND]
_user32_clip.OpenClipboard.restype = wintypes.BOOL
_user32_clip.CloseClipboard.argtypes = []
_user32_clip.CloseClipboard.restype = wintypes.BOOL
_user32_clip.EmptyClipboard.argtypes = []
_user32_clip.EmptyClipboard.restype = wintypes.BOOL
_user32_clip.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
_user32_clip.IsClipboardFormatAvailable.restype = wintypes.BOOL
_user32_clip.GetClipboardData.argtypes = [wintypes.UINT]
_user32_clip.GetClipboardData.restype = wintypes.HANDLE
_user32_clip.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32_clip.SetClipboardData.restype = wintypes.HANDLE

_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL
_kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalFree.restype = wintypes.HGLOBAL


def get_windows_clipboard() -> Optional[str]:
    """Lê texto Unicode da área de transferência do Windows."""
    if not _user32_clip.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    if not _user32_clip.OpenClipboard(None):
        return None
    try:
        handle = _user32_clip.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = _kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            _kernel32.GlobalUnlock(handle)
    except Exception:
        return None
    finally:
        _user32_clip.CloseClipboard()


def set_windows_clipboard(text: str) -> bool:
    """Escreve texto Unicode na área de transferência do Windows."""
    if not _user32_clip.OpenClipboard(None):
        return False
    hmem = None
    try:
        _user32_clip.EmptyClipboard()
        encoded = (text + "\x00").encode("utf-16-le")
        hmem = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hmem:
            return False
        ptr = _kernel32.GlobalLock(hmem)
        if not ptr:
            _kernel32.GlobalFree(hmem)
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            _kernel32.GlobalUnlock(hmem)
        if not _user32_clip.SetClipboardData(CF_UNICODETEXT, hmem):
            _kernel32.GlobalFree(hmem)
            return False
        hmem = None
        return True
    except Exception:
        if hmem:
            _kernel32.GlobalFree(hmem)
        return False
    finally:
        _user32_clip.CloseClipboard()


def _play_beep_async(freq: int, duration_ms: int) -> None:
    def _run() -> None:
        try:
            winsound.Beep(freq, duration_ms)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


class KeyboardBridgeController:
    """Controlador central da ponte de teclado, espelhamento de tela e keymapper."""

    def __init__(
        self,
        config: AppConfig,
        on_state_change: Optional[Callable[[AppStateSnapshot], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.config = config
        self._on_state_change = on_state_change
        self._on_log = on_log

        self._lock = threading.RLock()
        self._status = ConnectionStatus.WAITING_USB
        self._device: Optional[DeviceInfo] = None
        self._session: Optional[ScrcpyControlSession] = None
        self._session_connected_at: float = 0.0
        self._active_mode: str = ""
        self._fallback_notice: str = ""
        self._error_message: str = ""

        self._global_capture: bool = False
        self._direct_box_focused: bool = False
        self._mirror_focused: bool = False
        self._overlay_editing: bool = False
        self._keys_sent: int = 0
        self._last_key: str = ""
        self._caps_lock_led: bool = False
        self._sdk_caps_lock: bool = False
        self._last_synced_clipboard: str = ""
        self._connect_generation: int = 0
        self._stopped = False

        self._hid_state = HidKeyboardState()
        self._dead_composer = DeadKeyComposer()

        self.profile_store = ProfileStore()
        initial_profile = self.profile_store.get(config.active_game_profile)
        self.config.active_game_profile = initial_profile.name
        self.keymapper = TouchKeyMapperEngine(initial_profile)

        self.mirror = ScreenMirrorManager(
            on_status_change=self._handle_mirror_status_change,
            on_log=self._log,
        )

        self._hook = WindowsKeyboardHook(
            on_key_event=self._handle_key_event,
            on_toggle_hotkey=self._handle_toggle_hotkey,
            hotkey=config.hotkey,
            on_mode_switch_hotkey=self._handle_mode_switch_hotkey,
            mode_switch_hotkey=config.mode_switch_hotkey,
            on_log=self._log,
        )
        self._adb_monitor = AdbDeviceMonitor(
            on_device_change=self._handle_device_change,
            on_log=self._log,
        )

    def start(self) -> None:
        """Inicializa binários, hook de teclado e monitoramento USB."""
        self._stopped = False
        try:
            ensure_binaries(self._log)
        except Exception as exc:
            self._log(f"Erro ao preparar binários ADB/scrcpy: {exc}")
            with self._lock:
                self._status = ConnectionStatus.ERROR
                self._error_message = str(exc)
            self._emit_state()
            return

        self._hook.start()
        self._log(
            f"Hook de teclado pronto. Atalho global: {self.config.hotkey_label()}."
        )
        self._adb_monitor.start()
        self._log("Aguardando conexão do celular Android via cabo USB...")
        self._emit_state()

    def stop(self) -> None:
        """Encerra tudo com segurança garantindo teclado e toques devolvidos."""
        self._stopped = True
        self._release_capture_internal(play_sound=False)
        self.mirror.stop()
        self._hook.stop()
        self._adb_monitor.stop()
        self._close_session()

    def get_snapshot(self) -> AppStateSnapshot:
        with self._lock:
            capturing = self._is_effectively_capturing()
            return AppStateSnapshot(
                status=self._status,
                device=self._device,
                active_mode=self._active_mode,
                fallback_notice=self._fallback_notice,
                global_capture=self._global_capture,
                direct_box_focused=self._direct_box_focused,
                mirror_focused=self._mirror_focused,
                is_capturing=capturing,
                keys_sent=self._keys_sent,
                last_key=self._last_key,
                error_message=self._error_message,
                hotkey_label=self.config.hotkey_label(),
                mode_switch_short=self.config.mode_switch_short(),
                caps_lock_led=self._caps_lock_led,
                mirror_running=self.mirror.is_running,
                mirror_audio_active=self.mirror.audio_active,
                gaming_mode=self.config.gaming_mode,
                active_profile_name=self.keymapper.profile.name,
                overlay_editing=self._overlay_editing,
            )

    def _is_effectively_capturing(self) -> bool:
        return (
            self._status == ConnectionStatus.CONNECTED
            and self._session is not None
            and self._session.is_connected
            and not self._overlay_editing
            and (
                self._global_capture
                or self._direct_box_focused
                or (self._mirror_focused and self.config.auto_capture_in_mirror)
            )
        )

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def _emit_state(self) -> None:
        if self._on_state_change:
            self._on_state_change(self.get_snapshot())

    # ------------------------------------------------------------------
    # Atualização de configurações em tempo real
    # ------------------------------------------------------------------
    def update_config(
        self,
        *,
        input_mode: Optional[str] = None,
        hotkey: Optional[str] = None,
        mode_switch_hotkey: Optional[str] = None,
        auto_capture_on_connect: Optional[bool] = None,
        auto_capture_in_mirror: Optional[bool] = None,
        wake_screen_on_capture: Optional[bool] = None,
        clipboard_sync: Optional[bool] = None,
        sound_feedback: Optional[bool] = None,
        show_hud: Optional[bool] = None,
        minimize_to_tray_on_close: Optional[bool] = None,
        mirror_audio: Optional[bool] = None,
        mirror_max_size: Optional[int] = None,
        mirror_max_fps: Optional[int] = None,
        mirror_bitrate: Optional[str] = None,
        mirror_stay_awake: Optional[bool] = None,
        mirror_turn_screen_off: Optional[bool] = None,
        mirror_always_on_top: Optional[bool] = None,
        mirror_auto_open: Optional[bool] = None,
        show_keymapper_overlay: Optional[bool] = None,
    ) -> None:
        need_reconnect = False
        need_mirror_restart = False
        with self._lock:
            was_capturing = self._is_effectively_capturing()

            if input_mode is not None and input_mode != self.config.input_mode:
                self.config.input_mode = input_mode
                need_reconnect = True
            if hotkey is not None and hotkey != self.config.hotkey:
                self.config.hotkey = hotkey
                self._hook.set_hotkey(hotkey)
                self._log(f"Atalho global alterado para: {self.config.hotkey_label()}")
            if (
                mode_switch_hotkey is not None
                and mode_switch_hotkey != self.config.mode_switch_hotkey
            ):
                self.config.mode_switch_hotkey = mode_switch_hotkey
                self._hook.set_mode_switch_hotkey(mode_switch_hotkey)
                self._log(
                    f"Atalho Jogo ↔ Chat alterado para: {self.config.mode_switch_label()}"
                )
            if auto_capture_on_connect is not None:
                self.config.auto_capture_on_connect = auto_capture_on_connect
            if auto_capture_in_mirror is not None:
                self.config.auto_capture_in_mirror = auto_capture_in_mirror
            if wake_screen_on_capture is not None:
                self.config.wake_screen_on_capture = wake_screen_on_capture
            if clipboard_sync is not None:
                self.config.clipboard_sync = clipboard_sync
            if sound_feedback is not None:
                self.config.sound_feedback = sound_feedback
            if show_hud is not None:
                self.config.show_hud = show_hud
            if minimize_to_tray_on_close is not None:
                self.config.minimize_to_tray_on_close = minimize_to_tray_on_close
            if show_keymapper_overlay is not None:
                self.config.show_keymapper_overlay = show_keymapper_overlay
            if mirror_auto_open is not None:
                self.config.mirror_auto_open = mirror_auto_open

            for attr, val in (
                ("mirror_audio", mirror_audio),
                ("mirror_max_size", mirror_max_size),
                ("mirror_max_fps", mirror_max_fps),
                ("mirror_bitrate", mirror_bitrate),
                ("mirror_stay_awake", mirror_stay_awake),
                ("mirror_turn_screen_off", mirror_turn_screen_off),
                ("mirror_always_on_top", mirror_always_on_top),
            ):
                if val is not None and getattr(self.config, attr) != val:
                    setattr(self.config, attr, val)
                    need_mirror_restart = True

            self.config.save()
            current_dev = self._device
            now_capturing = self._is_effectively_capturing()
            self._sync_hook_capture_locked(was_capturing, now_capturing, play_sound=False)

        self._emit_state()

        if need_reconnect and current_dev and current_dev.state == "device":
            self._log(
                f"Alternando modo de entrada para: {self.config.input_mode_label()}..."
            )
            self._start_connect_worker(
                current_dev, force_sdk=(self.config.input_mode == "sdk")
            )

        if need_mirror_restart and self.mirror.is_running:
            self._log("Aplicando novas configurações de vídeo/áudio na janela do jogo...")
            self.start_mirror()

    def reconnect_adb(self) -> None:
        """Reinicia o daemon ADB e tenta reconectar o celular."""
        self._log("Reiniciando conexão ADB USB...")
        self._release_capture_internal(play_sound=False)
        self.mirror.stop()
        self._close_session()
        with self._lock:
            self._status = ConnectionStatus.WAITING_USB
            self._device = None
            self._error_message = ""
        self._emit_state()
        self._adb_monitor.force_reconnect()

    # ------------------------------------------------------------------
    # Espelhamento de Tela + Áudio (scrcpy.exe)
    # ------------------------------------------------------------------
    def start_mirror(self) -> bool:
        with self._lock:
            if self._status != ConnectionStatus.CONNECTED or self._device is None:
                self._log("Conecte um celular Android via USB antes de espelhar a tela.")
                return False
            dev = self._device
        try:
            self.mirror.start(
                serial=dev.serial,
                config=self.config,
                phys_w=dev.screen_width,
                phys_h=dev.screen_height,
                sdk_int=dev.sdk_int,
            )
            self._emit_state()
            return True
        except Exception as exc:
            self._log(f"Erro ao iniciar espelhamento: {exc}")
            return False

    def stop_mirror(self) -> None:
        self.mirror.stop()
        self.set_mirror_window_focused(False)
        self._emit_state()

    def toggle_mirror(self) -> None:
        if self.mirror.is_running:
            self.stop_mirror()
        else:
            self.start_mirror()

    def _handle_mirror_status_change(self, running: bool) -> None:
        if not running:
            with self._lock:
                was = self._is_effectively_capturing()
                self._mirror_focused = False
                self._overlay_editing = False
                now = self._is_effectively_capturing()
                self._sync_hook_capture_locked(was, now, play_sound=False)
        self._emit_state()

    def set_mirror_window_focused(self, focused: bool) -> None:
        with self._lock:
            if focused == self._mirror_focused:
                return
            was = self._is_effectively_capturing()
            self._mirror_focused = focused and self.mirror.is_running
            now = self._is_effectively_capturing()
            self._sync_hook_capture_locked(was, now, play_sound=False)
        self._emit_state()

    def set_overlay_editing(self, editing: bool) -> None:
        with self._lock:
            if editing == self._overlay_editing:
                return
            was = self._is_effectively_capturing()
            self._overlay_editing = editing
            now = self._is_effectively_capturing()
            self._sync_hook_capture_locked(was, now, play_sound=False)
        self._emit_state()

    # ------------------------------------------------------------------
    # Modo Jogo (Keymapper WASD -> Toques) e Perfis
    # ------------------------------------------------------------------
    def set_gaming_mode(self, enabled: bool, play_sound: bool = True) -> None:
        with self._lock:
            if self.config.gaming_mode == enabled:
                return
            session = self._session
            # Solta todas as teclas HID e todos os toques ativos antes de alternar
            release_report = self._hid_state.reset()
            self._dead_composer.reset()
            if session and session.uhid_active:
                session.send_uhid_report(release_report)
            self.keymapper.release_all(session)

            self.config.gaming_mode = enabled
            self.config.save()

        if enabled:
            self._log(
                f"Modo JOGO ativado (WASD + botões → toques na tela | Perfil: {self.keymapper.profile.name})."
            )
            if play_sound and self.config.sound_feedback:
                _play_beep_async(1240, 70)
        else:
            self._log("Modo TECLADO NORMAL ativado (digitação / jogos com suporte nativo).")
            if play_sound and self.config.sound_feedback:
                _play_beep_async(740, 70)
        self._emit_state()

    def toggle_gaming_mode(self) -> None:
        self.set_gaming_mode(not self.config.gaming_mode, play_sound=True)

    def _handle_mode_switch_hotkey(self) -> None:
        self.toggle_gaming_mode()

    def list_game_profiles(self) -> List[str]:
        return self.profile_store.list_names()

    def get_active_profile(self) -> GameProfile:
        return self.keymapper.profile

    def select_game_profile(self, name: str) -> None:
        profile = self.profile_store.get(name)
        with self._lock:
            self.keymapper.set_profile(profile, self._session)
            self.config.active_game_profile = profile.name
            self.config.save()
        self._log(f"Perfil de jogo selecionado: {profile.name}")
        self._emit_state()

    def save_game_profile(self, profile: GameProfile) -> None:
        self.profile_store.save_profile(profile)
        with self._lock:
            self.keymapper.set_profile(profile, self._session)
            self.config.active_game_profile = profile.name
            self.config.save()
        self._log(
            f"Controles salvos no perfil '{profile.name}' ({len(profile.buttons)} botões)."
        )
        self._emit_state()

    def create_game_profile(self, name: str) -> GameProfile:
        prof = self.profile_store.create_profile(
            name, clone_from=self.keymapper.profile.name
        )
        self.select_game_profile(prof.name)
        return prof

    def delete_game_profile(self, name: str) -> bool:
        ok = self.profile_store.delete_profile(name)
        if ok:
            first = self.profile_store.list_names()[0]
            self.select_game_profile(first)
        return ok

    def get_keymapper_visual_state(self) -> Tuple[Set[int], Tuple[float, float]]:
        return self.keymapper.get_visual_state()

    # ------------------------------------------------------------------
    # Controle de Captura (Atalho Global + Área Direta + Janela do Jogo)
    # ------------------------------------------------------------------
    def toggle_global_capture(self) -> None:
        with self._lock:
            if self._status != ConnectionStatus.CONNECTED:
                if self.config.sound_feedback:
                    _play_beep_async(320, 110)
                self._log("Conecte um celular Android via USB antes de ativar a captura.")
                return
            target = not self._global_capture
        self.set_global_capture(target)

    def set_global_capture(self, enabled: bool) -> None:
        with self._lock:
            if enabled and self._status != ConnectionStatus.CONNECTED:
                return
            was_capturing = self._is_effectively_capturing()
            self._global_capture = enabled
            if not enabled:
                self._direct_box_focused = False
            now_capturing = self._is_effectively_capturing()
            self._sync_hook_capture_locked(was_capturing, now_capturing, play_sound=True)
        self._emit_state()

    def set_direct_box_focused(self, focused: bool) -> None:
        with self._lock:
            if focused and self._status != ConnectionStatus.CONNECTED:
                self._direct_box_focused = False
                return
            was_capturing = self._is_effectively_capturing()
            self._direct_box_focused = focused
            now_capturing = self._is_effectively_capturing()
            self._sync_hook_capture_locked(was_capturing, now_capturing, play_sound=False)
        self._emit_state()

    def _sync_hook_capture_locked(
        self,
        was_capturing: bool,
        now_capturing: bool,
        play_sound: bool,
    ) -> None:
        if now_capturing:
            if not was_capturing:
                self._hid_state.reset()
                self._dead_composer.reset()
                self.keymapper.release_all(self._session)
                self._sdk_caps_lock = bool(user32.GetKeyState(VK_CAPITAL) & 0x01)
                if self.config.wake_screen_on_capture and self._session:
                    self._session.set_display_power(True)
                self._log("Teclado redirecionado para o CELULAR.")
                if play_sound and self.config.sound_feedback:
                    _play_beep_async(980, 75)
            # Permite Alt+Tab quando capturando via janela do jogo ou área direta
            allow_alt_tab = not self._global_capture
            self._hook.set_capturing(True, allow_alt_tab_passthrough=allow_alt_tab)
        else:
            self._hook.set_capturing(False)
            if was_capturing:
                release_report = self._hid_state.reset()
                self._dead_composer.reset()
                if self._session and self._session.uhid_active:
                    self._session.send_uhid_report(release_report)
                self.keymapper.release_all(self._session)
                self._log("Teclado devolvido para o NOTEBOOK.")
                if play_sound and self.config.sound_feedback:
                    _play_beep_async(520, 75)

    def _release_capture_internal(self, play_sound: bool = False) -> None:
        with self._lock:
            was = self._is_effectively_capturing()
            self._global_capture = False
            self._direct_box_focused = False
            self._mirror_focused = False
            self._sync_hook_capture_locked(was, False, play_sound=play_sound)

    def _handle_toggle_hotkey(self) -> None:
        self.toggle_global_capture()

    # ------------------------------------------------------------------
    # Eventos USB / ADB e ciclo de vida da sessão scrcpy-server
    # ------------------------------------------------------------------
    def _handle_device_change(self, device: Optional[DeviceInfo]) -> None:
        if self._stopped:
            return
        if device is None:
            self._release_capture_internal(play_sound=True)
            self.mirror.stop()
            self._close_session()
            with self._lock:
                if self._device is not None:
                    self._log("Celular desconectado do USB. Teclado devolvido ao notebook.")
                self._device = None
                self._status = ConnectionStatus.WAITING_USB
                self._active_mode = ""
                self._fallback_notice = ""
                self._error_message = ""
            self._emit_state()
            return

        if device.state == "unauthorized":
            self._release_capture_internal(play_sound=False)
            self.mirror.stop()
            self._close_session()
            with self._lock:
                self._device = device
                self._status = ConnectionStatus.UNAUTHORIZED
                self._error_message = ""
            self._log(
                f"Celular {device.serial} detectado! Toque em 'Permitir depuração USB' na tela do celular."
            )
            self._emit_state()
            return

        if device.state != "device":
            self._release_capture_internal(play_sound=False)
            self.mirror.stop()
            self._close_session()
            with self._lock:
                self._device = device
                self._status = ConnectionStatus.OFFLINE
                self._error_message = f"Estado ADB: {device.state}"
            self._log(f"Dispositivo {device.serial} está {device.state}.")
            self._emit_state()
            return

        with self._lock:
            already_same = (
                self._device is not None
                and self._device.serial == device.serial
                and self._status == ConnectionStatus.CONNECTED
                and self._session is not None
                and self._session.is_connected
            )
            self._device = device
        self.mirror.set_physical_size(device.screen_width, device.screen_height)
        if already_same:
            self._emit_state()
            return

        self._log(f"Celular conectado via USB: {device.display_name}")
        force_sdk = self.config.input_mode == "sdk"
        self._start_connect_worker(device, force_sdk=force_sdk)

    def _start_connect_worker(self, device: DeviceInfo, force_sdk: bool) -> None:
        with self._lock:
            self._connect_generation += 1
            gen = self._connect_generation
            self._status = ConnectionStatus.CONNECTING
            self._error_message = ""
            self._fallback_notice = ""
        self._release_capture_internal(play_sound=False)
        self._close_session()
        self._emit_state()

        threading.Thread(
            target=self._connect_worker,
            args=(device, gen, force_sdk),
            name="AndroidConnectWorker",
            daemon=True,
        ).start()

    def _connect_worker(
        self,
        device: DeviceInfo,
        gen: int,
        force_sdk: bool,
    ) -> None:
        use_uhid = not force_sdk
        fallback_note = ""
        if use_uhid and 0 < device.sdk_int < 28:
            use_uhid = False
            fallback_note = (
                f"Android {device.android_version or device.sdk_int} não suporta UHID; "
                "usando modo Compatibilidade automaticamente."
            )
            self._log(fallback_note)

        session = ScrcpyControlSession(
            serial=device.serial,
            enable_uhid=use_uhid,
            clipboard_autosync=self.config.clipboard_sync,
            on_clipboard=self._handle_android_clipboard,
            on_uhid_leds=self._handle_uhid_leds,
            on_disconnect=lambda reason: self._handle_session_lost(
                gen, device, use_uhid, reason
            ),
            on_log=self._log,
        )

        try:
            session.start(connect_timeout=8.0)
        except Exception as exc:
            with self._lock:
                if gen != self._connect_generation or self._stopped:
                    session.close()
                    return
                self._status = ConnectionStatus.ERROR
                self._error_message = str(exc)
            self._log(f"Falha ao conectar no celular: {exc}")
            self._emit_state()
            return

        with self._lock:
            if gen != self._connect_generation or self._stopped:
                session.close()
                return
            self._session = session
            self._session_connected_at = time.monotonic()
            self._status = ConnectionStatus.CONNECTED
            self._active_mode = "uhid" if use_uhid else "sdk"
            self._fallback_notice = fallback_note
            self._error_message = ""
            auto_cap = self.config.auto_capture_on_connect
            auto_mirror = self.config.mirror_auto_open

        self._log(
            f"Pronto! Use {self.config.hotkey_label()} ou clique em 'Espelhar Tela do Jogo'."
        )
        if auto_mirror:
            self.start_mirror()
        if auto_cap:
            self.set_global_capture(True)
        else:
            self._emit_state()

    def _handle_session_lost(
        self,
        gen: int,
        device: DeviceInfo,
        was_uhid: bool,
        reason: str,
    ) -> None:
        if self._stopped:
            return
        with self._lock:
            if gen != self._connect_generation:
                return
            elapsed = time.monotonic() - self._session_connected_at
            session = self._session
            uhid_err = session.uhid_failed_reason if session else None

        self._release_capture_internal(play_sound=True)

        if was_uhid and (uhid_err or elapsed < 1.8):
            self._log(
                "O celular recusou o teclado UHID (/dev/uhid). Reconectando automaticamente em modo Compatibilidade..."
            )
            self._start_connect_worker(device, force_sdk=True)
            with self._lock:
                self._fallback_notice = (
                    "UHID indisponível neste aparelho; usando modo Compatibilidade."
                )
            self._emit_state()
            return

        with self._lock:
            if gen != self._connect_generation:
                return
            if self._status == ConnectionStatus.CONNECTED:
                self._status = ConnectionStatus.ERROR
                self._error_message = f"Sessão interrompida: {reason}"
                self._log(f"Sessão USB encerrada: {reason}")
        self._emit_state()

    def _close_session(self) -> None:
        with self._lock:
            session = self._session
            self._session = None
            self._caps_lock_led = False
        if session is not None:
            self.keymapper.release_all(session)
            session.close()

    # ------------------------------------------------------------------
    # Processamento das teclas capturadas (Modo Jogo OU Modo Teclado)
    # ------------------------------------------------------------------
    def _sync_pc_clipboard_before_paste(self, session: ScrcpyControlSession) -> None:
        if not self.config.clipboard_sync:
            return
        text = get_windows_clipboard()
        if text and text != self._last_synced_clipboard:
            self._last_synced_clipboard = text
            session.set_clipboard(text, paste=False)

    def _handle_key_event(self, ev: RawKeyEvent) -> None:
        with self._lock:
            session = self._session
            mode = self._active_mode
            gaming = self.config.gaming_mode
            if session is None or not session.is_connected:
                return

        if gaming:
            # Permite teclas de volume do notebook mesmo no modo jogo
            if ev.vk_code in (VK_VOLUME_UP, VK_VOLUME_DOWN, VK_VOLUME_MUTE):
                kc = {
                    VK_VOLUME_UP: AKEYCODE_VOLUME_UP,
                    VK_VOLUME_DOWN: AKEYCODE_VOLUME_DOWN,
                    VK_VOLUME_MUTE: AKEYCODE_VOLUME_MUTE,
                }[ev.vk_code]
                action = AKEY_EVENT_ACTION_DOWN if ev.is_down else AKEY_EVENT_ACTION_UP
                session.send_keycode(action, kc, 0, 0)
                return

            sw, sh = self.mirror.get_touch_screen_size()
            handled = self.keymapper.handle_key(ev.vk_code, ev.is_down, session, sw, sh)
            if handled and ev.is_down:
                with self._lock:
                    self._keys_sent += 1
                    self._last_key = f"Toque [{friendly_key_name(ev.vk_code, ev.scan_code)}]"
                self._emit_state()
            return

        # Modo Teclado Normal (UHID físico ou Compatibilidade SDK)
        if mode == "uhid" and session.uhid_active:
            self._process_key_uhid(session, ev)
        else:
            self._process_key_sdk(session, ev)

        if ev.is_down:
            with self._lock:
                self._keys_sent += 1
                self._last_key = friendly_key_name(ev.vk_code, ev.scan_code)
            self._emit_state()

    def _process_key_uhid(
        self, session: ScrcpyControlSession, ev: RawKeyEvent
    ) -> None:
        if (
            ev.is_down
            and ev.vk_code == ord("V")
            and (self._hid_state.modifiers & (HID_MOD_LCTRL | HID_MOD_RCTRL))
        ):
            self._sync_pc_clipboard_before_paste(session)

        report = self._hid_state.update(
            ev.vk_code, ev.scan_code, ev.is_extended, ev.is_down
        )
        if report is not None:
            session.send_uhid_report(report)

    def _process_key_sdk(
        self, session: ScrcpyControlSession, ev: RawKeyEvent
    ) -> None:
        if ev.vk_code in VK_TO_HID_MOD:
            self._hid_state.update(
                ev.vk_code, ev.scan_code, ev.is_extended, ev.is_down
            )
            return

        if ev.vk_code == VK_CAPITAL and ev.is_down:
            self._sdk_caps_lock = not self._sdk_caps_lock
            return

        mods = self._hid_state.modifiers
        meta = hid_mods_to_android_meta(mods)
        action = AKEY_EVENT_ACTION_DOWN if ev.is_down else AKEY_EVENT_ACTION_UP

        if ev.vk_code in SDK_SPECIAL_VK_TO_ANDROID:
            if ev.is_down:
                self._dead_composer.reset()
            session.send_keycode(action, SDK_SPECIAL_VK_TO_ANDROID[ev.vk_code], 0, meta)
            return

        has_shortcut_mod = bool(
            mods
            & (HID_MOD_LCTRL | HID_MOD_RCTRL | HID_MOD_LALT | HID_MOD_LGUI | HID_MOD_RGUI)
        )
        if has_shortcut_mod:
            if (
                ev.is_down
                and ev.vk_code == ord("V")
                and (mods & (HID_MOD_LCTRL | HID_MOD_RCTRL))
            ):
                self._sync_pc_clipboard_before_paste(session)
            keycode = SDK_SHORTCUT_VK_TO_ANDROID.get(ev.vk_code)
            if keycode is not None:
                if ev.is_down:
                    self._dead_composer.reset()
                session.send_keycode(action, keycode, 0, meta)
            return

        if not ev.is_down:
            return

        text = translate_vk_to_unicode(
            ev.vk_code,
            ev.scan_code,
            mods,
            self._sdk_caps_lock,
            self._dead_composer,
        )
        if not text:
            return

        if can_inject_text_directly(text):
            session.send_text(text)
        else:
            session.set_clipboard(text, paste=True)

    # ------------------------------------------------------------------
    # Callbacks recebidos do Android (Clipboard & LEDs UHID)
    # ------------------------------------------------------------------
    def _handle_android_clipboard(self, text: str) -> None:
        if not self.config.clipboard_sync or not text:
            return
        if text == self._last_synced_clipboard:
            return
        self._last_synced_clipboard = text
        set_windows_clipboard(text)

    def _handle_uhid_leds(self, led_mask: int) -> None:
        caps = bool(led_mask & 0x02)
        with self._lock:
            changed = caps != self._caps_lock_led
            self._caps_lock_led = caps
        if changed:
            self._emit_state()

    # ------------------------------------------------------------------
    # Botões de Ação Rápida para o Celular
    # ------------------------------------------------------------------
    def _get_session(self) -> Optional[ScrcpyControlSession]:
        with self._lock:
            if self._session and self._session.is_connected:
                return self._session
        return None

    def send_back(self) -> None:
        s = self._get_session()
        if s:
            s.send_back_or_screen_on()

    def send_home(self) -> None:
        s = self._get_session()
        if s:
            s.press_keycode(AKEYCODE_HOME)

    def send_recents(self) -> None:
        s = self._get_session()
        if s:
            s.press_keycode(AKEYCODE_APP_SWITCH)

    def send_power_toggle(self) -> None:
        s = self._get_session()
        if s:
            s.press_keycode(AKEYCODE_POWER)

    def send_volume_up(self) -> None:
        s = self._get_session()
        if s:
            s.press_keycode(AKEYCODE_VOLUME_UP)

    def send_volume_down(self) -> None:
        s = self._get_session()
        if s:
            s.press_keycode(AKEYCODE_VOLUME_DOWN)

    def paste_pc_clipboard_to_phone(self) -> bool:
        s = self._get_session()
        if not s:
            return False
        text = get_windows_clipboard()
        if not text:
            self._log("Área de transferência do notebook está vazia.")
            return False
        self._last_synced_clipboard = text
        s.set_clipboard(text, paste=True)
        self._log(f"Texto colado no celular ({len(text)} caracteres).")
        return True

    def open_android_keyboard_settings(self) -> None:
        s = self._get_session()
        if s:
            s.open_hard_keyboard_settings()
            self._log(
                "Abrindo configurações de Teclado Físico no celular (selecione Português - Brasil)."
            )
