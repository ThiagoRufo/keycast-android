"""Gerenciamento de configurações persistentes do KeyCast."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict

from .paths import DATA_DIR, PROJECT_ROOT

CONFIG_PATH = DATA_DIR / "config.json"

HOTKEY_LABELS: Dict[str, str] = {
    "ctrl+alt+k": "Ctrl + Alt + K",
    "scroll_lock": "Scroll Lock",
    "pause": "Pause / Break",
    "ctrl+alt+space": "Ctrl + Alt + Espaço",
    "f9": "F9",
    "f12": "F12",
}

MODE_SWITCH_HOTKEY_LABELS: Dict[str, str] = {
    "f8": "F8 (Recomendado — Alterna Jogo ↔ Chat)",
    "f7": "F7",
    "f10": "F10",
    "ctrl+alt+g": "Ctrl + Alt + G",
    "none": "Desativado",
}

INPUT_MODE_LABELS: Dict[str, str] = {
    "uhid": "Teclado Físico USB (UHID — Recomendado)",
    "sdk": "Compatibilidade (Layout Windows / Acentos diretos)",
}

MIRROR_RESOLUTION_LABELS: Dict[int, str] = {
    0: "Resolução Nativa do Celular",
    1920: "Full HD (1920px)",
    1280: "HD Fluido (1280px — Recomendado p/ Jogos)",
    960: "Leve / Baixa Latência (960px)",
}

MIRROR_FPS_OPTIONS = (30, 60, 90, 120)
MIRROR_BITRATE_OPTIONS = ("4M", "8M", "12M", "16M", "20M")


@dataclass
class AppConfig:
    """Configurações do aplicativo salvas em config.json."""

    # Teclado / Captura
    input_mode: str = "uhid"  # "uhid" ou "sdk"
    hotkey: str = "ctrl+alt+k"
    mode_switch_hotkey: str = "f8"
    auto_capture_on_connect: bool = False
    auto_capture_in_mirror: bool = True
    wake_screen_on_capture: bool = True
    clipboard_sync: bool = True
    sound_feedback: bool = True
    show_hud: bool = True
    minimize_to_tray_on_close: bool = True
    start_minimized: bool = False

    # Espelhamento de Tela & Áudio
    mirror_audio: bool = True
    mirror_max_size: int = 1280
    mirror_max_fps: int = 60
    mirror_bitrate: str = "12M"
    mirror_stay_awake: bool = True
    mirror_turn_screen_off: bool = False
    mirror_always_on_top: bool = False
    mirror_auto_open: bool = False

    # Modo Jogo (Mapeador Teclado -> Toques na Tela)
    gaming_mode: bool = False
    show_keymapper_overlay: bool = True
    active_game_profile: str = "Padrão — Ação / MOBA"

    def hotkey_label(self) -> str:
        return HOTKEY_LABELS.get(self.hotkey, self.hotkey.upper())

    def mode_switch_label(self) -> str:
        return MODE_SWITCH_HOTKEY_LABELS.get(
            self.mode_switch_hotkey, self.mode_switch_hotkey.upper()
        )

    def mode_switch_short(self) -> str:
        short = {
            "f8": "F8",
            "f7": "F7",
            "f10": "F10",
            "ctrl+alt+g": "Ctrl+Alt+G",
            "none": "",
        }
        return short.get(self.mode_switch_hotkey, "F8")

    def input_mode_label(self) -> str:
        return INPUT_MODE_LABELS.get(self.input_mode, self.input_mode)

    def mirror_resolution_label(self) -> str:
        return MIRROR_RESOLUTION_LABELS.get(
            self.mirror_max_size, MIRROR_RESOLUTION_LABELS[1280]
        )

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "AppConfig":
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        defaults = asdict(cls())
        filtered = {k: raw[k] for k in defaults if k in raw}
        cfg = cls(**filtered)
        if cfg.input_mode not in INPUT_MODE_LABELS:
            cfg.input_mode = "uhid"
        if cfg.hotkey not in HOTKEY_LABELS:
            cfg.hotkey = "ctrl+alt+k"
        if cfg.mode_switch_hotkey not in MODE_SWITCH_HOTKEY_LABELS:
            cfg.mode_switch_hotkey = "f8"
        if cfg.mirror_max_size not in MIRROR_RESOLUTION_LABELS:
            cfg.mirror_max_size = 1280
        if cfg.mirror_max_fps not in MIRROR_FPS_OPTIONS:
            cfg.mirror_max_fps = 60
        if cfg.mirror_bitrate not in MIRROR_BITRATE_OPTIONS:
            cfg.mirror_bitrate = "12M"
        return cfg

    def save(self, path: Path = CONFIG_PATH) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(asdict(self), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
