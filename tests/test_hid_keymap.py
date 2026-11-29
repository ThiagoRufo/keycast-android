"""Testes unitários para o mapeamento HID/ABNT2, filtros Windows e compositor de acentos."""

from __future__ import annotations

from src.hid_keymap import (
    DeadKeyComposer,
    HID_ERROR_ROLLOVER,
    HID_KEYBOARD_REPORT_DESC,
    HID_MAX_KEY_USAGE,
    HID_MOD_LCTRL,
    HID_MOD_LSHIFT,
    HID_MOD_RALT,
    HidKeyboardState,
    VK_LCONTROL,
    VK_LSHIFT,
    VK_NUMLOCK,
    VK_PAUSE,
    VK_RMENU,
    VK_SCROLL,
    VK_SPACE,
    can_inject_text_directly,
    is_synthetic_altgr_lctrl,
    windows_key_to_hid,
)
from src.keyboard_hook import matches_hotkey


def test_hid_report_descriptor_uses_2byte_logical_max_for_abnt2():
    # Confirma presença de Usage Maximum (0xA4) e Logical Maximum de 2 bytes (0x26, 0xA4, 0x00)
    assert bytes([0x29, HID_MAX_KEY_USAGE]) in HID_KEYBOARD_REPORT_DESC
    assert bytes([0x26, HID_MAX_KEY_USAGE, 0x00]) in HID_KEYBOARD_REPORT_DESC
    assert HID_KEYBOARD_REPORT_DESC[-1] == 0xC0  # End Collection


def test_abnt2_specific_keys_map_correctly():
    # ç (scan 0x27) -> HID 0x33
    assert windows_key_to_hid(0xBA, 0x27, False) == (None, 0x33)
    # ~ ^ (scan 0x28) -> HID 0x34
    assert windows_key_to_hid(0xDE, 0x28, False) == (None, 0x34)
    # ´ ` (scan 0x1A) -> HID 0x2F
    assert windows_key_to_hid(0xDB, 0x1A, False) == (None, 0x2F)
    # \ | entre Shift Esq e Z (scan 0x56) -> HID 0x64
    assert windows_key_to_hid(0xE2, 0x56, False) == (None, 0x64)
    # / ? ° ABNT2 C1 (scan 0x73) -> HID 0x87
    assert windows_key_to_hid(0xC1, 0x73, False) == (None, 0x87)
    # Numpad . ABNT2 C2 (scan 0x7E) -> HID 0x85
    assert windows_key_to_hid(0xC2, 0x7E, False) == (None, 0x85)
    # ] } (scan 0x2B) -> HID 0x31
    assert windows_key_to_hid(0xDC, 0x2B, False) == (None, 0x31)


def test_numlock_and_pause_windows_quirk():
    assert windows_key_to_hid(VK_NUMLOCK, 0x45, True) == (None, 0x53)
    assert windows_key_to_hid(VK_PAUSE, 0x45, False) == (None, 0x48)


def test_altgr_synthetic_lctrl_detection():
    # Windows envia LCtrl com scanCode 0x21D ao pressionar AltGr
    assert is_synthetic_altgr_lctrl(VK_LCONTROL, 0x21D) is True
    # LCtrl físico real tem scanCode 0x1D
    assert is_synthetic_altgr_lctrl(VK_LCONTROL, 0x1D) is False
    # AltGr real (VK_RMENU) não é LCtrl sintético
    assert is_synthetic_altgr_lctrl(VK_RMENU, 0x38) is False


def test_hid_keyboard_state_rollover_and_reset():
    state = HidKeyboardState()

    # Pressiona Shift + A
    r1 = state.update(VK_LSHIFT, 0x2A, False, True)
    assert r1 == bytes([HID_MOD_LSHIFT, 0, 0, 0, 0, 0, 0, 0])

    r2 = state.update(ord("A"), 0x1E, False, True)
    assert r2 == bytes([HID_MOD_LSHIFT, 0, 0x04, 0, 0, 0, 0, 0])

    # Tecla repetida já pressionada não gera pacote redundante
    assert state.update(ord("A"), 0x1E, False, True) is None

    # Pressiona ABNT2 / ? (HID 0x87) junto com AltGr (RALT)
    state.update(VK_RMENU, 0x38, True, True)
    r3 = state.update(0xC1, 0x73, False, True)
    assert r3 is not None
    assert r3[0] == (HID_MOD_LSHIFT | HID_MOD_RALT)
    assert 0x04 in r3[2:] and 0x87 in r3[2:]

    # 7 teclas simultâneas -> estado fantasma (ErrorRollOver = 0x01)
    for vk, sc in [
        (ord("S"), 0x1F),
        (ord("D"), 0x20),
        (ord("F"), 0x21),
        (ord("G"), 0x22),
        (ord("H"), 0x23),
    ]:
        r_phantom = state.update(vk, sc, False, True)
    assert r_phantom is not None
    assert r_phantom[2:] == bytes([HID_ERROR_ROLLOVER] * 6)

    # Reset solta absolutamente tudo
    assert state.reset() == b"\x00" * 8
    assert state.modifiers == 0
    assert state.pressed_keys == ()


def test_dead_key_composer_portuguese():
    comp = DeadKeyComposer()

    assert comp.feed_dead_key("´") is None
    assert comp.feed_char("a") == "á"

    assert comp.feed_dead_key("~") is None
    assert comp.feed_char("a") == "ã"

    assert comp.feed_dead_key("~") is None
    assert comp.feed_char("o") == "õ"

    assert comp.feed_dead_key("^") is None
    assert comp.feed_char("e") == "ê"

    assert comp.feed_dead_key("`") is None
    assert comp.feed_char("a") == "à"

    assert comp.feed_dead_key("´") is None
    assert comp.feed_char("c") == "ç"

    # Acento + espaço emite o próprio acento
    assert comp.feed_dead_key("~") is None
    assert comp.feed_char(" ") == "~"

    # Acento + consoante incompatível emite ambos
    assert comp.feed_dead_key("~") is None
    assert comp.feed_char("b") == "~b"

    # Acento repetido emite duplo
    assert comp.feed_dead_key("^") is None
    assert comp.feed_dead_key("^") == "^^"


def test_can_inject_text_directly():
    assert can_inject_text_directly("Olá, coração! 123?") is True
    assert can_inject_text_directly("ÁÉÍÓÚÂÊÔÃÕÀÜçÇ") is True
    assert can_inject_text_directly("1º") is False
    assert can_inject_text_directly("25°C") is False


def test_matches_hotkey():
    assert matches_hotkey("ctrl+alt+k", ord("K"), True, True, False) is True
    assert matches_hotkey("ctrl+alt+k", ord("K"), True, False, False) is False
    assert matches_hotkey("ctrl+alt+space", VK_SPACE, True, True, False) is True
    assert matches_hotkey("scroll_lock", VK_SCROLL, False, False, False) is True
    assert matches_hotkey("pause", VK_PAUSE, False, False, False) is True
    assert matches_hotkey("f9", 0x78, False, False, False) is True
    assert matches_hotkey("f12", 0x7B, False, False, False) is True
