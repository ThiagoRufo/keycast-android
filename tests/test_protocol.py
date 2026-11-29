"""Testes unitários do protocolo binário scrcpy v5.0.1 e parser ADB track-devices."""

from __future__ import annotations

import struct

from src.adb_manager import parse_track_devices_payload, pick_primary_device
from src.scrcpy_protocol import (
    MSG_BACK_OR_SCREEN_ON,
    MSG_INJECT_KEYCODE,
    MSG_INJECT_TEXT,
    MSG_OPEN_HARD_KEYBOARD_SETTINGS,
    MSG_SET_CLIPBOARD,
    MSG_SET_DISPLAY_POWER,
    MSG_UHID_CREATE,
    MSG_UHID_DESTROY,
    MSG_UHID_INPUT,
    encode_back_or_screen_on,
    encode_empty_command,
    encode_inject_keycode,
    encode_inject_text,
    encode_set_clipboard,
    encode_set_display_power,
    encode_uhid_create,
    encode_uhid_destroy,
    encode_uhid_input,
    truncate_utf8,
)


def test_encode_inject_keycode_matches_scrcpy_v5():
    pkt = encode_inject_keycode(action=0, keycode=66, repeat=0, metastate=0x1000)
    assert len(pkt) == 14
    t, act, kc, rep, meta = struct.unpack("!BBiii", pkt)
    assert (t, act, kc, rep, meta) == (MSG_INJECT_KEYCODE, 0, 66, 0, 0x1000)


def test_encode_inject_text_utf8():
    pkt = encode_inject_text("Ação")
    raw = "Ação".encode("utf-8")
    assert pkt[0] == MSG_INJECT_TEXT
    length = struct.unpack("!I", pkt[1:5])[0]
    assert length == len(raw)
    assert pkt[5:] == raw


def test_encode_uhid_create_matches_control_message_reader():
    desc = b"\x05\x01\x09\x06\xC0"
    pkt = encode_uhid_create(
        hid_id=1,
        vendor_id=0x18D1,
        product_id=0x4EE7,
        name="TecladoBR",
        report_desc=desc,
    )
    msg_type, hid_id, vid, pid, name_len = struct.unpack("!BHHHB", pkt[:8])
    assert (msg_type, hid_id, vid, pid) == (MSG_UHID_CREATE, 1, 0x18D1, 0x4EE7)
    name = pkt[8 : 8 + name_len].decode("utf-8")
    assert name == "TecladoBR"
    idx = 8 + name_len
    desc_len = struct.unpack("!H", pkt[idx : idx + 2])[0]
    assert desc_len == len(desc)
    assert pkt[idx + 2 :] == desc


def test_encode_uhid_input_and_destroy():
    report = bytes([0x02, 0x00, 0x04, 0, 0, 0, 0, 0])
    pkt_in = encode_uhid_input(report, hid_id=1)
    assert len(pkt_in) == 5 + 8
    t, hid_id, size = struct.unpack("!BHH", pkt_in[:5])
    assert (t, hid_id, size) == (MSG_UHID_INPUT, 1, 8)
    assert pkt_in[5:] == report

    pkt_destroy = encode_uhid_destroy(hid_id=1)
    assert pkt_destroy == struct.pack("!BH", MSG_UHID_DESTROY, 1)


def test_encode_clipboard_and_device_controls():
    pkt = encode_set_clipboard("Olá", paste=True, sequence=42)
    t, seq, paste, length = struct.unpack("!BQBI", pkt[:14])
    assert (t, seq, paste) == (MSG_SET_CLIPBOARD, 42, 1)
    assert pkt[14 : 14 + length].decode("utf-8") == "Olá"

    assert encode_back_or_screen_on(0) == bytes([MSG_BACK_OR_SCREEN_ON, 0])
    assert encode_set_display_power(True) == bytes([MSG_SET_DISPLAY_POWER, 1])
    assert encode_empty_command(MSG_OPEN_HARD_KEYBOARD_SETTINGS) == bytes([15])


def test_truncate_utf8_preserves_multibyte_boundaries():
    text = "çãé"  # 6 bytes em UTF-8 (2 bytes cada)
    assert truncate_utf8(text, 5) == "çã".encode("utf-8")
    assert truncate_utf8(text, 6) == text.encode("utf-8")


def test_adb_track_devices_parsing_and_usb_priority():
    payload = "192.168.0.10:5555\tdevice\nR9XR12345\tdevice\nABC999\tunauthorized\n"
    entries = parse_track_devices_payload(payload)
    assert len(entries) == 3
    # Deve priorizar USB autorizado (R9XR12345) acima de Wi-Fi (192.168.0.10:5555)
    assert pick_primary_device(entries) == ("R9XR12345", "device")

    # Se só houver unauthorized, ainda retorna para orientar o usuário
    assert pick_primary_device([("ABC999", "unauthorized")]) == (
        "ABC999",
        "unauthorized",
    )
    assert pick_primary_device([]) is None
