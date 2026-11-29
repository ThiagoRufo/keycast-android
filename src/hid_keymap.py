"""Mapeamento completo Windows (PS/2 Set 1 / VK) -> USB HID (ABNT2) e Android KeyEvent."""

from __future__ import annotations

import unicodedata
from typing import Dict, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# USB HID Keyboard Report Descriptor (Page 0x07, estendido até 0xA4 para ABNT2)
# ---------------------------------------------------------------------------
# Inclui:
#   - 0x64 (Non-US \ | entre Shift Esq e Z no ABNT2)
#   - 0x7F..0x81 (Mute / Volume Up / Volume Down)
#   - 0x85 (Keypad Comma — ponto do teclado numérico ABNT2)
#   - 0x87 (International 1 — tecla / ? ° do ABNT2)
#
# IMPORTANTE (USB HID 1.11 §6.2.2.7):
#   Logical Maximum >= 128 precisa usar item de 2 bytes (0x26, lo, hi),
#   pois 0x25 interpreta o operando como signed int8!

HID_MAX_KEY_USAGE = 0xA4
HID_MAX_KEYS_SIMULTANEOUS = 6
HID_ERROR_ROLLOVER = 0x01
HID_KEYBOARD_ID = 1

HID_KEYBOARD_REPORT_DESC = bytes(
    [
        # Usage Page (Generic Desktop)
        0x05, 0x01,
        # Usage (Keyboard)
        0x09, 0x06,
        # Collection (Application)
        0xA1, 0x01,
        # --- Modifier Byte (8 bits: 0xE0..0xE7) ---
        0x05, 0x07,  # Usage Page (Key Codes)
        0x19, 0xE0,  # Usage Minimum (224 = Left Control)
        0x29, 0xE7,  # Usage Maximum (231 = Right GUI)
        0x15, 0x00,  # Logical Minimum (0)
        0x25, 0x01,  # Logical Maximum (1)
        0x75, 0x01,  # Report Size (1 bit)
        0x95, 0x08,  # Report Count (8)
        0x81, 0x02,  # Input (Data, Variable, Absolute)
        # --- Reserved Byte ---
        0x75, 0x08,  # Report Size (8 bits)
        0x95, 0x01,  # Report Count (1)
        0x81, 0x01,  # Input (Constant)
        # --- LED Output Report (5 LEDs + 3 bits padding) ---
        0x05, 0x08,  # Usage Page (LEDs)
        0x19, 0x01,  # Usage Minimum (1 = Num Lock)
        0x29, 0x05,  # Usage Maximum (5 = Kana)
        0x75, 0x01,  # Report Size (1 bit)
        0x95, 0x05,  # Report Count (5)
        0x91, 0x02,  # Output (Data, Variable, Absolute)
        0x75, 0x03,  # Report Size (3 bits)
        0x95, 0x01,  # Report Count (1)
        0x91, 0x01,  # Output (Constant)
        # --- Key Array (6 teclas simultâneas, 0x00..0xA4) ---
        0x05, 0x07,  # Usage Page (Key Codes)
        0x19, 0x00,  # Usage Minimum (0)
        0x29, HID_MAX_KEY_USAGE,  # Usage Maximum (164 = 0xA4)
        0x15, 0x00,  # Logical Minimum (0)
        0x26, HID_MAX_KEY_USAGE, 0x00,  # Logical Maximum (+164, 2 bytes signed LE)
        0x75, 0x08,  # Report Size (8 bits)
        0x95, HID_MAX_KEYS_SIMULTANEOUS,  # Report Count (6)
        0x81, 0x00,  # Input (Data, Array)
        # End Collection
        0xC0,
    ]
)

# Bits de modificadores no byte 0 do relatório HID
HID_MOD_LCTRL = 1 << 0
HID_MOD_LSHIFT = 1 << 1
HID_MOD_LALT = 1 << 2
HID_MOD_LGUI = 1 << 3
HID_MOD_RCTRL = 1 << 4
HID_MOD_RSHIFT = 1 << 5
HID_MOD_RALT = 1 << 6
HID_MOD_RGUI = 1 << 7

# Códigos Virtual-Key (Win32) importantes
VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_PAUSE = 0x13
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_SNAPSHOT = 0x2C
VK_INSERT = 0x2D
VK_DELETE = 0x2E
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_APPS = 0x5D
VK_NUMLOCK = 0x90
VK_SCROLL = 0x91
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF

# Mapeamento direto VK -> bit de modificador HID
VK_TO_HID_MOD: Dict[int, int] = {
    VK_LCONTROL: HID_MOD_LCTRL,
    VK_LSHIFT: HID_MOD_LSHIFT,
    VK_LMENU: HID_MOD_LALT,
    VK_LWIN: HID_MOD_LGUI,
    VK_RCONTROL: HID_MOD_RCTRL,
    VK_RSHIFT: HID_MOD_RSHIFT,
    VK_RMENU: HID_MOD_RALT,
    VK_RWIN: HID_MOD_RGUI,
}

# Overrides de VK que possuem peculiaridades de scanCode/extended no Windows
VK_TO_HID_OVERRIDE: Dict[int, int] = {
    VK_NUMLOCK: 0x53,
    VK_PAUSE: 0x48,
    VK_SNAPSHOT: 0x46,
    VK_APPS: 0x65,
    VK_SCROLL: 0x47,
    VK_VOLUME_MUTE: 0x7F,
    VK_VOLUME_UP: 0x80,
    VK_VOLUME_DOWN: 0x81,
}

# Mapeamento (PS/2 Set 1 scanCode, is_extended) -> USB HID Usage ID (Page 0x07)
SCANCODE_TO_HID: Dict[Tuple[int, bool], int] = {
    # Linha de funções
    (0x01, False): 0x29,  # Escape
    (0x3B, False): 0x3A,  # F1
    (0x3C, False): 0x3B,  # F2
    (0x3D, False): 0x3C,  # F3
    (0x3E, False): 0x3D,  # F4
    (0x3F, False): 0x3E,  # F5
    (0x40, False): 0x3F,  # F6
    (0x41, False): 0x40,  # F7
    (0x42, False): 0x41,  # F8
    (0x43, False): 0x42,  # F9
    (0x44, False): 0x43,  # F10
    (0x57, False): 0x44,  # F11
    (0x58, False): 0x45,  # F12
    # Linha numérica
    (0x29, False): 0x35,  # ' " (ABNT2) / ` ~ (US)
    (0x02, False): 0x1E,  # 1
    (0x03, False): 0x1F,  # 2
    (0x04, False): 0x20,  # 3
    (0x05, False): 0x21,  # 4
    (0x06, False): 0x22,  # 5
    (0x07, False): 0x23,  # 6
    (0x08, False): 0x24,  # 7
    (0x09, False): 0x25,  # 8
    (0x0A, False): 0x26,  # 9
    (0x0B, False): 0x27,  # 0
    (0x0C, False): 0x2D,  # - _
    (0x0D, False): 0x2E,  # = +
    (0x0E, False): 0x2A,  # Backspace
    # Linha QWERTY
    (0x0F, False): 0x2B,  # Tab
    (0x10, False): 0x14,  # Q
    (0x11, False): 0x1A,  # W
    (0x12, False): 0x08,  # E
    (0x13, False): 0x15,  # R
    (0x14, False): 0x17,  # T
    (0x15, False): 0x1C,  # Y
    (0x16, False): 0x18,  # U
    (0x17, False): 0x0C,  # I
    (0x18, False): 0x12,  # O
    (0x19, False): 0x13,  # P
    (0x1A, False): 0x2F,  # ´ ` (ABNT2) / [ { (US)
    (0x1B, False): 0x30,  # [ { (ABNT2) / ] } (US)
    (0x1C, False): 0x28,  # Enter
    # Linha ASDFGH
    (0x3A, False): 0x39,  # Caps Lock
    (0x1E, False): 0x04,  # A
    (0x1F, False): 0x16,  # S
    (0x20, False): 0x07,  # D
    (0x21, False): 0x09,  # F
    (0x22, False): 0x0A,  # G
    (0x23, False): 0x0B,  # H
    (0x24, False): 0x0D,  # J
    (0x25, False): 0x0E,  # K
    (0x26, False): 0x0F,  # L
    (0x27, False): 0x33,  # ç (ABNT2) / ; : (US)
    (0x28, False): 0x34,  # ~ ^ (ABNT2) / ' " (US)
    (0x2B, False): 0x31,  # ] } (ABNT2) / \ | (US)
    # Linha ZXCVBN + teclas exclusivas ABNT2
    (0x56, False): 0x64,  # \ | (Non-US Backslash, ABNT2/ISO)
    (0x2C, False): 0x1D,  # Z
    (0x2D, False): 0x1B,  # X
    (0x2E, False): 0x06,  # C
    (0x2F, False): 0x19,  # V
    (0x30, False): 0x05,  # B
    (0x31, False): 0x11,  # N
    (0x32, False): 0x10,  # M
    (0x33, False): 0x36,  # , <
    (0x34, False): 0x37,  # . >
    (0x35, False): 0x38,  # ; : (ABNT2) / / ? (US)
    (0x73, False): 0x87,  # / ? ° (ABNT2 C1 / International 1)
    # Barra de espaço e sistema
    (0x39, False): 0x2C,  # Space
    (0x46, False): 0x47,  # Scroll Lock
    # Teclado numérico (não estendido)
    (0x37, False): 0x55,  # KP *
    (0x4A, False): 0x56,  # KP -
    (0x4E, False): 0x57,  # KP +
    (0x47, False): 0x5F,  # KP 7
    (0x48, False): 0x60,  # KP 8
    (0x49, False): 0x61,  # KP 9
    (0x4B, False): 0x5C,  # KP 4
    (0x4C, False): 0x5D,  # KP 5
    (0x4D, False): 0x5E,  # KP 6
    (0x4F, False): 0x59,  # KP 1
    (0x50, False): 0x5A,  # KP 2
    (0x51, False): 0x5B,  # KP 3
    (0x52, False): 0x62,  # KP 0
    (0x53, False): 0x63,  # KP , / Del
    (0x7E, False): 0x85,  # ABNT2 KP . (Keypad Comma / C2)
    # Teclas estendidas (E0)
    (0x1C, True): 0x58,  # KP Enter
    (0x35, True): 0x54,  # KP /
    (0x37, True): 0x46,  # Print Screen
    (0x47, True): 0x4A,  # Home
    (0x48, True): 0x52,  # Up Arrow
    (0x49, True): 0x4B,  # Page Up
    (0x4B, True): 0x50,  # Left Arrow
    (0x4D, True): 0x4F,  # Right Arrow
    (0x4F, True): 0x4D,  # End
    (0x50, True): 0x51,  # Down Arrow
    (0x51, True): 0x4E,  # Page Down
    (0x52, True): 0x49,  # Insert
    (0x53, True): 0x4C,  # Delete
    (0x5D, True): 0x65,  # Context Menu / Apps
}


def windows_key_to_hid(
    vk_code: int, scan_code: int, is_extended: bool
) -> Tuple[Optional[int], Optional[int]]:
    """Converte uma tecla Windows para (hid_mod_bit, hid_usage).

    Retorna (mod_bit, None) para teclas modificadoras,
    (None, usage_id) para teclas normais, ou (None, None) se não mapeada.
    """
    mod = VK_TO_HID_MOD.get(vk_code)
    if mod is not None:
        return (mod, None)

    override = VK_TO_HID_OVERRIDE.get(vk_code)
    if override is not None:
        return (None, override)

    usage = SCANCODE_TO_HID.get((scan_code & 0xFF, is_extended))
    if usage is not None:
        return (None, usage)

    # Fallback sem flag extended caso algum teclado envie flag incomum
    usage = SCANCODE_TO_HID.get((scan_code & 0xFF, False))
    if usage is not None:
        return (None, usage)

    return (None, None)


def is_synthetic_altgr_lctrl(vk_code: int, scan_code: int) -> bool:
    """Detecta o Left Ctrl sintético (scanCode 0x21D) emitido pelo Windows ao pressionar AltGr."""
    return vk_code == VK_LCONTROL and (scan_code & 0x200) != 0


class HidKeyboardState:
    """Mantém o estado das teclas pressionadas e gera relatórios HID de 8 bytes."""

    def __init__(self) -> None:
        self._modifiers: int = 0
        self._pressed_keys: list[int] = []

    @property
    def modifiers(self) -> int:
        return self._modifiers

    @property
    def pressed_keys(self) -> Tuple[int, ...]:
        return tuple(self._pressed_keys)

    def update(
        self,
        vk_code: int,
        scan_code: int,
        is_extended: bool,
        pressed: bool,
    ) -> Optional[bytes]:
        """Atualiza estado interno e retorna o novo relatório HID de 8 bytes (ou None se sem mudança)."""
        mod_bit, usage = windows_key_to_hid(vk_code, scan_code, is_extended)
        if mod_bit is None and usage is None:
            return None

        changed = False
        if mod_bit is not None:
            new_mods = (
                (self._modifiers | mod_bit)
                if pressed
                else (self._modifiers & ~mod_bit)
            )
            if new_mods != self._modifiers:
                self._modifiers = new_mods
                changed = True
        elif usage is not None and 0 < usage <= HID_MAX_KEY_USAGE:
            if pressed:
                if usage not in self._pressed_keys:
                    self._pressed_keys.append(usage)
                    changed = True
            else:
                if usage in self._pressed_keys:
                    self._pressed_keys.remove(usage)
                    changed = True

        if not changed:
            return None

        return self.build_report()

    def build_report(self) -> bytes:
        """Constrói o relatório HID padrão de 8 bytes."""
        report = bytearray(8)
        report[0] = self._modifiers & 0xFF
        report[1] = 0x00
        if len(self._pressed_keys) > HID_MAX_KEYS_SIMULTANEOUS:
            # Estado fantasma (ErrorRollOver) conforme especificação USB HID
            for idx in range(HID_MAX_KEYS_SIMULTANEOUS):
                report[2 + idx] = HID_ERROR_ROLLOVER
        else:
            for idx, key in enumerate(self._pressed_keys):
                report[2 + idx] = key
        return bytes(report)

    def reset(self) -> bytes:
        """Solta todas as teclas e retorna o relatório vazio (tudo zero)."""
        self._modifiers = 0
        self._pressed_keys.clear()
        return b"\x00" * 8


# ---------------------------------------------------------------------------
# Constantes Android KeyEvent (para Modo Compatibilidade SDK e botões rápidos)
# ---------------------------------------------------------------------------
AKEY_EVENT_ACTION_DOWN = 0
AKEY_EVENT_ACTION_UP = 1

AKEYCODE_HOME = 3
AKEYCODE_BACK = 4
AKEYCODE_DPAD_UP = 19
AKEYCODE_DPAD_DOWN = 20
AKEYCODE_DPAD_LEFT = 21
AKEYCODE_DPAD_RIGHT = 22
AKEYCODE_VOLUME_UP = 24
AKEYCODE_VOLUME_DOWN = 25
AKEYCODE_POWER = 26
AKEYCODE_TAB = 61
AKEYCODE_SPACE = 62
AKEYCODE_ENTER = 66
AKEYCODE_DEL = 67  # Backspace
AKEYCODE_PAGE_UP = 92
AKEYCODE_PAGE_DOWN = 93
AKEYCODE_ESCAPE = 111
AKEYCODE_FORWARD_DEL = 112  # Delete
AKEYCODE_CAPS_LOCK = 115
AKEYCODE_MOVE_HOME = 122
AKEYCODE_MOVE_END = 123
AKEYCODE_INSERT = 124
AKEYCODE_VOLUME_MUTE = 164
AKEYCODE_APP_SWITCH = 187
AKEYCODE_CUT = 277
AKEYCODE_COPY = 278
AKEYCODE_PASTE = 279

AMETA_SHIFT_ON = 0x00000001
AMETA_ALT_ON = 0x00000002
AMETA_ALT_LEFT_ON = 0x00000010
AMETA_ALT_RIGHT_ON = 0x00000020
AMETA_SHIFT_LEFT_ON = 0x00000040
AMETA_SHIFT_RIGHT_ON = 0x00000080
AMETA_CTRL_ON = 0x00001000
AMETA_CTRL_LEFT_ON = 0x00002000
AMETA_CTRL_RIGHT_ON = 0x00004000
AMETA_META_ON = 0x00010000
AMETA_META_LEFT_ON = 0x00020000
AMETA_META_RIGHT_ON = 0x00040000

# Teclas de navegação/controle que devem ir como KeyEvent no Modo SDK
SDK_SPECIAL_VK_TO_ANDROID: Dict[int, int] = {
    VK_BACK: AKEYCODE_DEL,
    VK_TAB: AKEYCODE_TAB,
    VK_RETURN: AKEYCODE_ENTER,
    VK_ESCAPE: AKEYCODE_ESCAPE,
    VK_PRIOR: AKEYCODE_PAGE_UP,
    VK_NEXT: AKEYCODE_PAGE_DOWN,
    VK_END: AKEYCODE_MOVE_END,
    VK_HOME: AKEYCODE_MOVE_HOME,
    VK_LEFT: AKEYCODE_DPAD_LEFT,
    VK_UP: AKEYCODE_DPAD_UP,
    VK_RIGHT: AKEYCODE_DPAD_RIGHT,
    VK_DOWN: AKEYCODE_DPAD_DOWN,
    VK_INSERT: AKEYCODE_INSERT,
    VK_DELETE: AKEYCODE_FORWARD_DEL,
    VK_VOLUME_MUTE: AKEYCODE_VOLUME_MUTE,
    VK_VOLUME_DOWN: AKEYCODE_VOLUME_DOWN,
    VK_VOLUME_UP: AKEYCODE_VOLUME_UP,
    **{0x70 + i: 131 + i for i in range(12)},  # F1..F12
}

# Teclas alfanuméricas usadas em atalhos com Ctrl/Alt (ex: Ctrl+C, Ctrl+V, Ctrl+A, Ctrl+Z)
SDK_SHORTCUT_VK_TO_ANDROID: Dict[int, int] = {
    **SDK_SPECIAL_VK_TO_ANDROID,
    VK_SPACE: AKEYCODE_SPACE,
    **{ord("0") + i: 7 + i for i in range(10)},
    **{ord("A") + i: 29 + i for i in range(26)},
}


def hid_mods_to_android_meta(hid_mods: int) -> int:
    """Converte bitmask de modificadores HID para Android KeyEvent META_*."""
    meta = 0
    if hid_mods & HID_MOD_LSHIFT:
        meta |= AMETA_SHIFT_ON | AMETA_SHIFT_LEFT_ON
    if hid_mods & HID_MOD_RSHIFT:
        meta |= AMETA_SHIFT_ON | AMETA_SHIFT_RIGHT_ON
    if hid_mods & HID_MOD_LCTRL:
        meta |= AMETA_CTRL_ON | AMETA_CTRL_LEFT_ON
    if hid_mods & HID_MOD_RCTRL:
        meta |= AMETA_CTRL_ON | AMETA_CTRL_RIGHT_ON
    if hid_mods & HID_MOD_LALT:
        meta |= AMETA_ALT_ON | AMETA_ALT_LEFT_ON
    if hid_mods & HID_MOD_RALT:
        meta |= AMETA_ALT_ON | AMETA_ALT_RIGHT_ON
    if hid_mods & HID_MOD_LGUI:
        meta |= AMETA_META_ON | AMETA_META_LEFT_ON
    if hid_mods & HID_MOD_RGUI:
        meta |= AMETA_META_ON | AMETA_META_RIGHT_ON
    return meta


# ---------------------------------------------------------------------------
# Composição de Dead Keys (acentos do português) para Modo Compatibilidade SDK
# ---------------------------------------------------------------------------
_DEAD_TO_COMBINING: Dict[str, str] = {
    "´": "\u0301",  # agudo
    "'": "\u0301",
    "`": "\u0300",  # crase/grave
    "^": "\u0302",  # circunflexo
    "~": "\u0303",  # til
    "¨": "\u0308",  # trema
    '"': "\u0308",
}

_DIRECT_DEAD_COMBO: Dict[Tuple[str, str], str] = {
    ("´", "c"): "ç",
    ("´", "C"): "Ç",
    ("'", "c"): "ç",
    ("'", "C"): "Ç",
}

# Caracteres suportados diretamente por TYPE_INJECT_TEXT (ASCII + KeyComposition.java)
SDK_INJECT_TEXT_EXTRA_SAFE: Set[str] = set(
    "çÇãÃõÕáÁéÉíÍóÓúÚâÂêÊîÎôÔûÛàÀèÈìÌòÒùÙäÄëËïÏöÖüÜñÑýÝÿ"
)


def can_inject_text_directly(text: str) -> bool:
    """Retorna True se o scrcpy-server consegue injetar todos os chars via TYPE_INJECT_TEXT."""
    for ch in text:
        code = ord(ch)
        if 0x20 <= code <= 0x7E:
            continue
        if ch in SDK_INJECT_TEXT_EXTRA_SAFE:
            continue
        return False
    return True


class DeadKeyComposer:
    """Compõe acentos (dead keys) do teclado Windows de forma determinística e isolada."""

    def __init__(self) -> None:
        self._pending: Optional[str] = None

    def reset(self) -> None:
        self._pending = None

    @property
    def pending(self) -> Optional[str]:
        return self._pending

    def feed_dead_key(self, accent: str) -> Optional[str]:
        """Registra uma tecla morta (ex: ´, ~, ^, `). Se já havia uma pendente, emite texto."""
        if not accent:
            return None
        ch = accent[0]
        if self._pending is None:
            self._pending = ch
            return None
        # Tecla morta pressionada duas vezes (ex: ~ + ~ -> ~~ ou ^ + ^ -> ^^)
        if self._pending == ch:
            out = self._pending + ch
            self._pending = None
            return out
        out = self._pending
        self._pending = ch
        return out

    def feed_char(self, text: str) -> str:
        """Combina o caractere recebido com eventual acento pendente."""
        if not text:
            return ""
        if self._pending is None:
            return text

        dead = self._pending
        self._pending = None

        if text == " ":
            return dead

        if len(text) == 1:
            direct = _DIRECT_DEAD_COMBO.get((dead, text))
            if direct is not None:
                return direct
            combining = _DEAD_TO_COMBINING.get(dead)
            if combining is not None:
                composed = unicodedata.normalize("NFC", text + combining)
                if len(composed) == 1:
                    return composed

        return dead + text


# Nomes legíveis para feedback visual na interface
VK_DISPLAY_NAMES: Dict[int, str] = {
    VK_BACK: "Backspace",
    VK_TAB: "Tab",
    VK_RETURN: "Enter",
    VK_ESCAPE: "Esc",
    VK_SPACE: "Espaço",
    VK_PRIOR: "Page Up",
    VK_NEXT: "Page Down",
    VK_END: "End",
    VK_HOME: "Home",
    VK_LEFT: "←",
    VK_UP: "↑",
    VK_RIGHT: "→",
    VK_DOWN: "↓",
    VK_INSERT: "Insert",
    VK_DELETE: "Delete",
    VK_CAPITAL: "Caps Lock",
    VK_NUMLOCK: "Num Lock",
    VK_SCROLL: "Scroll Lock",
    VK_PAUSE: "Pause",
    VK_SNAPSHOT: "Print Screen",
    VK_LCONTROL: "Ctrl",
    VK_RCONTROL: "Ctrl Dir",
    VK_LSHIFT: "Shift",
    VK_RSHIFT: "Shift Dir",
    VK_LMENU: "Alt",
    VK_RMENU: "AltGr",
    VK_LWIN: "Win",
    VK_RWIN: "Win Dir",
    VK_VOLUME_UP: "Vol +",
    VK_VOLUME_DOWN: "Vol -",
    VK_VOLUME_MUTE: "Mudo",
    **{0x70 + i: f"F{i + 1}" for i in range(12)},
}


def friendly_key_name(vk_code: int, scan_code: int) -> str:
    """Retorna um nome amigável da tecla para exibição no painel."""
    if vk_code in VK_DISPLAY_NAMES:
        return VK_DISPLAY_NAMES[vk_code]
    if 0x30 <= vk_code <= 0x39 or 0x41 <= vk_code <= 0x5A:
        return chr(vk_code)
    abnt_scans = {
        0x27: "Ç",
        0x28: "~ / ^",
        0x1A: "´ / `",
        0x1B: "[ / {",
        0x2B: "] / }",
        0x29: "' / \"",
        0x35: "; / :",
        0x56: "\\ / |",
        0x73: "/ / ?",
        0x33: ",",
        0x34: ".",
        0x0C: "-",
        0x0D: "=",
    }
    if (scan_code & 0xFF) in abnt_scans:
        return abnt_scans[scan_code & 0xFF]
    return f"Tecla 0x{vk_code:02X}"
