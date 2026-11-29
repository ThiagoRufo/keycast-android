"""Testes do espelhamento de tela, protocolo multi-touch, keymapper WASD e perfis de jogo."""

from __future__ import annotations

import math
import struct
import time
from pathlib import Path
from unittest.mock import patch

from src.adb_manager import DeviceInfo, parse_wm_size
from src.config import AppConfig
from src.controller import ConnectionStatus, KeyboardBridgeController
from src.hid_keymap import VK_SPACE
from src.keyboard_hook import RawKeyEvent, matches_hotkey
from src.keymapper import (
    GameProfile,
    JOYSTICK_POINTER_ID,
    JoystickBinding,
    ProfileStore,
    TouchButtonBinding,
    TouchKeyMapperEngine,
)
from src.screen_mirror import compute_android_touch_size, compute_fitted_video_rect
from src.scrcpy_protocol import (
    AMOTION_EVENT_ACTION_DOWN,
    AMOTION_EVENT_ACTION_MOVE,
    AMOTION_EVENT_ACTION_UP,
    MSG_INJECT_TOUCH_EVENT,
    encode_inject_touch_event,
)


class FakeTouchSession:
    def __init__(self, *args, **kwargs) -> None:
        self.events: list[tuple] = []
        self.delays: list[float] = []
        self.uhid_reports: list[bytes] = []
        self.is_connected = False
        self.uhid_active = False
        self.uhid_failed_reason = None

    def start(self, connect_timeout: float = 8.0) -> None:
        self.is_connected = True
        self.uhid_active = True

    def send_uhid_report(self, report: bytes) -> None:
        self.uhid_reports.append(report)

    def send_touch_event(
        self, action, pointer_id, x, y, screen_width, screen_height, pressure=1.0
    ) -> None:
        self.events.append((action, pointer_id, x, y, screen_width, screen_height, pressure))

    def send_delay(self, seconds: float) -> None:
        self.delays.append(seconds)

    def set_display_power(self, on: bool) -> None:
        pass

    def close(self) -> None:
        self.is_connected = False
        self.uhid_active = False


class FakeHook:
    def __init__(self, **kwargs) -> None:
        self.capturing = False
        self.allow_alt_tab = False
        self.hotkey = kwargs.get("hotkey", "ctrl+alt+k")
        self.mode_switch_hotkey = kwargs.get("mode_switch_hotkey", "f8")

    def start(self) -> None:
        pass

    def stop(self) -> None:
        self.capturing = False

    def set_hotkey(self, hk: str) -> None:
        self.hotkey = hk

    def set_mode_switch_hotkey(self, hk: str) -> None:
        self.mode_switch_hotkey = hk

    def set_capturing(self, enabled: bool, allow_alt_tab_passthrough: bool = False) -> None:
        self.capturing = enabled
        self.allow_alt_tab = allow_alt_tab_passthrough


def test_encode_inject_touch_event_32_bytes_exact():
    pkt = encode_inject_touch_event(
        action=AMOTION_EVENT_ACTION_DOWN,
        pointer_id=100,
        x=320,
        y=840,
        screen_width=2400,
        screen_height=1080,
        pressure=1.0,
    )
    assert len(pkt) == 32
    t, act, pid, x, y, sw, sh, pres, abtn, btns = struct.unpack("!BBqiiHHHII", pkt)
    assert (t, act, pid, x, y, sw, sh, pres, abtn, btns) == (
        MSG_INJECT_TOUCH_EVENT,
        AMOTION_EVENT_ACTION_DOWN,
        100,
        320,
        840,
        2400,
        1080,
        0xFFFF,
        0,
        0,
    )

    pkt_up = encode_inject_touch_event(
        AMOTION_EVENT_ACTION_UP, 100, 320, 840, 2400, 1080, pressure=0.0
    )
    assert struct.unpack("!BBqiiHHHII", pkt_up)[7] == 0


def test_parse_wm_size_and_orientation_math():
    assert parse_wm_size("Physical size: 1080x2400\n") == (1080, 2400)
    assert (
        parse_wm_size("Physical size: 1080x2400\nOverride size: 720x1600\n")
        == (720, 1600)
    )

    # Paisagem (Texture 1280x576) sobre físico 1080x2400 -> espaço de toque 2400x1080
    assert compute_android_touch_size(1080, 2400, 1280, 576) == (2400, 1080)
    # Retrato (Texture 576x1280) sobre físico 1080x2400 -> espaço de toque 1080x2400
    assert compute_android_touch_size(1080, 2400, 576, 1280) == (1080, 2400)

    # Letterbox: vídeo 1000x500 (2:1) dentro de janela 1000x1000 -> centrado em y=250
    assert compute_fitted_video_rect(0, 0, 1000, 1000, 1000, 500) == (0, 250, 1000, 500)


def test_touch_keymapper_multitouch_wasd_and_buttons():
    prof = GameProfile(
        name="Teste",
        joystick=JoystickBinding(enabled=True, x=0.2, y=0.7, radius=0.1),
        buttons=[TouchButtonBinding("jump", VK_SPACE, "ESPAÇO", 0.85, 0.75)],
    )
    engine = TouchKeyMapperEngine(prof)
    sess = FakeTouchSession()
    sw, sh = 2000, 1000  # Landscape (min=1000 -> radius_px=100)

    # 1. Pressiona W -> ancora no centro (400, 700), pausa 8ms, arrasta p/ cima (400, 600)
    assert engine.handle_key(ord("W"), True, sess, sw, sh) is True
    assert len(sess.events) == 2
    assert sess.events[0][:4] == (AMOTION_EVENT_ACTION_DOWN, JOYSTICK_POINTER_ID, 400, 700)
    assert sess.events[1][:4] == (AMOTION_EVENT_ACTION_MOVE, JOYSTICK_POINTER_ID, 400, 600)
    assert len(sess.delays) == 1

    # 2. Pressiona D junto -> diagonal normalizada (cos45, -sin45)
    assert engine.handle_key(ord("D"), True, sess, sw, sh) is True
    last_move = sess.events[-1]
    assert last_move[0] == AMOTION_EVENT_ACTION_MOVE
    assert last_move[1] == JOYSTICK_POINTER_ID
    expected_dx = int(round(100 / math.sqrt(2)))
    assert abs(last_move[2] - (400 + expected_dx)) <= 1
    assert abs(last_move[3] - (700 - expected_dx)) <= 1

    # 3. Simultaneamente pressiona Espaço (multi-touch independente!)
    assert engine.handle_key(VK_SPACE, True, sess, sw, sh) is True
    btn_down = sess.events[-1]
    assert btn_down[0] == AMOTION_EVENT_ACTION_DOWN
    assert btn_down[1] != JOYSTICK_POINTER_ID
    assert btn_down[2:4] == (1700, 750)

    # Auto-repeat do Espaço não deve gerar novo ACTION_DOWN
    count_before = len(sess.events)
    assert engine.handle_key(VK_SPACE, True, sess, sw, sh) is True
    assert len(sess.events) == count_before

    # 4. release_all solta analógico e botão simultaneamente
    engine.release_all(sess)
    up_events = [e for e in sess.events if e[0] == AMOTION_EVENT_ACTION_UP]
    assert len(up_events) == 2
    assert {e[1] for e in up_events} == {JOYSTICK_POINTER_ID, btn_down[1]}
    assert all(e[6] == 0.0 for e in up_events)


def test_profile_store_crud(tmp_path: Path):
    store = ProfileStore(tmp_path / "profiles.json")
    names = store.list_names()
    assert len(names) >= 3

    created = store.create_profile("Brawl Stars Custom", clone_from=names[0])
    assert created.name == "Brawl Stars Custom"

    reloaded = ProfileStore(tmp_path / "profiles.json")
    assert "Brawl Stars Custom" in reloaded.list_names()
    assert reloaded.delete_profile("Brawl Stars Custom") is True
    assert "Brawl Stars Custom" not in reloaded.list_names()


def test_mode_switch_hotkeys():
    assert matches_hotkey("f8", 0x77, False, False, False) is True
    assert matches_hotkey("f7", 0x76, False, False, False) is True
    assert matches_hotkey("f10", 0x79, False, False, False) is True
    assert matches_hotkey("ctrl+alt+g", ord("G"), True, True, False) is True
    assert matches_hotkey("none", 0x77, False, False, False) is False


def test_controller_gaming_mode_mirror_focus_and_overlay_editing():
    sessions: list[FakeTouchSession] = []

    def make_session(*args, **kwargs):
        s = FakeTouchSession(*args, **kwargs)
        sessions.append(s)
        return s

    cfg = AppConfig(
        sound_feedback=False,
        wake_screen_on_capture=False,
        gaming_mode=True,
        auto_capture_in_mirror=True,
    )
    with patch("src.controller.ScrcpyControlSession", side_effect=make_session), patch(
        "src.controller.WindowsKeyboardHook", side_effect=lambda **kw: FakeHook(**kw)
    ):
        ctrl = KeyboardBridgeController(cfg)
        dev = DeviceInfo(
            serial="GAME001",
            state="device",
            manufacturer="Xiaomi",
            model="Poco X6",
            android_version="14",
            sdk_int=34,
            screen_width=1080,
            screen_height=2400,
        )
        ctrl._handle_device_change(dev)
        deadline = time.monotonic() + 2.0
        while ctrl.get_snapshot().status != ConnectionStatus.CONNECTED and time.monotonic() < deadline:
            time.sleep(0.02)

        # Simula janela espelhada aberta e em foco
        ctrl.mirror._running = True
        ctrl.mirror._proc = type("P", (), {"poll": lambda self: None})()
        ctrl.mirror._texture_size = (1280, 576)  # Paisagem!
        ctrl.set_mirror_window_focused(True)

        snap = ctrl.get_snapshot()
        assert snap.is_capturing is True
        assert ctrl._hook.capturing is True
        assert ctrl._hook.allow_alt_tab is True

        # Envia W -> deve disparar toque multi-touch em espaço Paisagem 2400x1080
        ctrl._handle_key_event(RawKeyEvent(ord("W"), 0x11, False, True))
        assert len(sessions[0].events) == 2
        assert sessions[0].events[0][4:6] == (2400, 1080)

        # Entrar no editor visual pausa captura e solta toques!
        ctrl.set_overlay_editing(True)
        assert ctrl.get_snapshot().is_capturing is False
        assert ctrl._hook.capturing is False
        assert sessions[0].events[-1][0] == AMOTION_EVENT_ACTION_UP

        # Sair do editor retoma captura
        ctrl.set_overlay_editing(False)
        assert ctrl.get_snapshot().is_capturing is True

        # Alternar via F8 (Modo Jogo -> Chat/Teclado normal)
        ctrl._handle_mode_switch_hotkey()
        assert ctrl.get_snapshot().gaming_mode is False
        ctrl._handle_key_event(RawKeyEvent(ord("A"), 0x1E, False, True))
        assert len(sessions[0].uhid_reports) >= 1
