"""Testes de integração do controlador (config, segurança de captura, desconexão e fallback UHID->SDK)."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import patch

from src.adb_manager import DeviceInfo
from src.config import AppConfig
from src.controller import ConnectionStatus, KeyboardBridgeController
from src.hid_keymap import VK_LCONTROL
from src.keyboard_hook import RawKeyEvent


class FakeSession:
    """Sessão simulada para testar o controlador sem aparelho físico conectado."""

    def __init__(self, serial: str, enable_uhid: bool = True, **kwargs) -> None:
        self.serial = serial
        self.enable_uhid = enable_uhid
        self.on_disconnect = kwargs.get("on_disconnect")
        self.is_connected = False
        self.uhid_active = False
        self.uhid_failed_reason = None
        self.uhid_reports: list[bytes] = []
        self.keycodes: list[tuple[int, int, int, int]] = []
        self.texts: list[str] = []
        self.clipboards: list[tuple[str, bool]] = []
        self.display_powers: list[bool] = []
        self.closed = False

    def start(self, connect_timeout: float = 8.0) -> None:
        self.is_connected = True
        self.uhid_active = self.enable_uhid

    def send_uhid_report(self, report: bytes) -> None:
        self.uhid_reports.append(report)

    def send_keycode(self, action: int, keycode: int, repeat: int = 0, metastate: int = 0) -> None:
        self.keycodes.append((action, keycode, repeat, metastate))

    def press_keycode(self, keycode: int, metastate: int = 0) -> None:
        self.send_keycode(0, keycode, 0, metastate)
        self.send_keycode(1, keycode, 0, metastate)

    def send_text(self, text: str) -> None:
        self.texts.append(text)

    def set_clipboard(self, text: str, paste: bool = False) -> None:
        self.clipboards.append((text, paste))

    def set_display_power(self, on: bool) -> None:
        self.display_powers.append(on)

    def close(self) -> None:
        self.closed = True
        self.is_connected = False
        self.uhid_active = False


class FakeHook:
    def __init__(self, **kwargs) -> None:
        self.capturing = False
        self.allow_alt_tab = False
        self.hotkey = kwargs.get("hotkey", "ctrl+alt+k")

    def start(self) -> None:
        pass

    def stop(self) -> None:
        self.capturing = False

    def set_hotkey(self, hotkey: str) -> None:
        self.hotkey = hotkey

    def set_capturing(self, enabled: bool, allow_alt_tab_passthrough: bool = False) -> None:
        self.capturing = enabled
        self.allow_alt_tab = allow_alt_tab_passthrough


def test_config_roundtrip_and_sanitization(tmp_path: Path):
    cfg_file = tmp_path / "config.json"
    cfg = AppConfig(
        input_mode="sdk",
        hotkey="scroll_lock",
        auto_capture_on_connect=True,
        sound_feedback=False,
    )
    cfg.save(cfg_file)
    loaded = AppConfig.load(cfg_file)
    assert loaded.input_mode == "sdk"
    assert loaded.hotkey == "scroll_lock"
    assert loaded.auto_capture_on_connect is True
    assert loaded.sound_feedback is False

    # Valores inválidos devem voltar para o padrão seguro
    cfg_file.write_text('{"input_mode": "invalido", "hotkey": "foo"}', encoding="utf-8")
    sanitized = AppConfig.load(cfg_file)
    assert sanitized.input_mode == "uhid"
    assert sanitized.hotkey == "ctrl+alt+k"


def test_controller_capture_toggle_usb_disconnect_and_ctrl_v_sync():
    sessions: list[FakeSession] = []

    def make_session(*args, **kwargs):
        s = FakeSession(*args, **kwargs)
        sessions.append(s)
        return s

    cfg = AppConfig(sound_feedback=False, wake_screen_on_capture=True, clipboard_sync=True)
    with patch("src.controller.ScrcpyControlSession", side_effect=make_session), patch(
        "src.controller.WindowsKeyboardHook", side_effect=lambda **kw: FakeHook(**kw)
    ), patch("src.controller.get_windows_clipboard", return_value="Texto do Notebook"):
        ctrl = KeyboardBridgeController(cfg)
        dev = DeviceInfo(
            serial="R9XR0001",
            state="device",
            manufacturer="Samsung",
            model="Galaxy S24",
            android_version="15",
            sdk_int=35,
        )
        ctrl._handle_device_change(dev)

        # Aguarda worker conectar
        deadline = time.monotonic() + 2.0
        while ctrl.get_snapshot().status != ConnectionStatus.CONNECTED and time.monotonic() < deadline:
            time.sleep(0.02)

        snap = ctrl.get_snapshot()
        assert snap.status == ConnectionStatus.CONNECTED
        assert snap.active_mode == "uhid"
        assert snap.is_capturing is False
        assert len(sessions) == 1

        # Ativa captura global
        ctrl.toggle_global_capture()
        assert ctrl.get_snapshot().is_capturing is True
        assert ctrl._hook.capturing is True
        assert ctrl._hook.allow_alt_tab is False
        assert sessions[0].display_powers == [True]

        # Envia Ctrl+V -> deve sincronizar clipboard do PC antes do V
        ctrl._handle_key_event(RawKeyEvent(VK_LCONTROL, 0x1D, False, True))
        ctrl._handle_key_event(RawKeyEvent(ord("V"), 0x2F, False, True))
        assert sessions[0].clipboards == [("Texto do Notebook", False)]
        assert len(sessions[0].uhid_reports) >= 2

        # Desconectar o USB libera a captura imediatamente e envia release all-zero
        ctrl._handle_device_change(None)
        assert ctrl.get_snapshot().status == ConnectionStatus.WAITING_USB
        assert ctrl.get_snapshot().is_capturing is False
        assert ctrl._hook.capturing is False
        assert sessions[0].uhid_reports[-1] == b"\x00" * 8
        assert sessions[0].closed is True


def test_controller_uhid_auto_fallback_to_sdk_and_direct_box():
    sessions: list[FakeSession] = []

    def make_session(*args, **kwargs):
        s = FakeSession(*args, **kwargs)
        sessions.append(s)
        return s

    cfg = AppConfig(sound_feedback=False, wake_screen_on_capture=False)
    with patch("src.controller.ScrcpyControlSession", side_effect=make_session), patch(
        "src.controller.WindowsKeyboardHook", side_effect=lambda **kw: FakeHook(**kw)
    ):
        ctrl = KeyboardBridgeController(cfg)
        dev = DeviceInfo(
            serial="OLDDEV01",
            state="device",
            manufacturer="Motorola",
            model="Moto G",
            android_version="10",
            sdk_int=29,
        )
        ctrl._handle_device_change(dev)

        deadline = time.monotonic() + 2.0
        while ctrl.get_snapshot().status != ConnectionStatus.CONNECTED and time.monotonic() < deadline:
            time.sleep(0.02)
        assert sessions[0].enable_uhid is True

        # Simula celular recusando /dev/uhid imediatamente após abrir
        sessions[0].uhid_failed_reason = "ErrnoException: open /dev/uhid EACCES"
        sessions[0].on_disconnect("uhid failed")

        deadline = time.monotonic() + 2.0
        while (
            len(sessions) < 2 or ctrl.get_snapshot().status != ConnectionStatus.CONNECTED
        ) and time.monotonic() < deadline:
            time.sleep(0.02)

        assert len(sessions) == 2
        assert sessions[1].enable_uhid is False
        assert ctrl.get_snapshot().active_mode == "sdk"

        # Testa Área de Digitação Direta (permite Alt+Tab)
        ctrl.set_direct_box_focused(True)
        assert ctrl.get_snapshot().is_capturing is True
        assert ctrl._hook.allow_alt_tab is True

        ctrl.set_direct_box_focused(False)
        assert ctrl.get_snapshot().is_capturing is False
        assert ctrl._hook.capturing is False


def test_paths_frozen_and_source_modes(tmp_path: Path, monkeypatch):
    import sys
    from src import paths

    assert paths.is_frozen() is False
    assert paths.get_app_dir() == paths.get_data_dir()

    fake_exe = tmp_path / "InstallDir" / "KeyCast.exe"
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_bytes(b"")
    fake_appdata = tmp_path / "AppData"

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setenv("APPDATA", str(fake_appdata))

    assert paths.is_frozen() is True
    assert paths.get_app_dir() == fake_exe.parent.resolve()
    data_dir = paths.get_data_dir()
    assert data_dir == fake_appdata / "KeyCast"
    assert data_dir.is_dir()
