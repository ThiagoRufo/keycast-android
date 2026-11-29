"""Ícone dinâmico na bandeja do sistema do Windows (System Tray)."""

from __future__ import annotations

import threading
from typing import Callable, Optional

from PIL import Image, ImageDraw
import pystray

from . import APP_NAME
from .controller import AppStateSnapshot, ConnectionStatus


def _render_tray_icon(accent_hex: str, badge_hex: Optional[str] = None) -> Image.Image:
    """Desenha um ícone nítido (64x64) representando teclado + status de conexão."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Fundo arredondado
    draw.rounded_rectangle(
        (2, 2, size - 3, size - 3),
        radius=14,
        fill=accent_hex,
    )

    # Corpo do teclado minimalista
    draw.rounded_rectangle(
        (10, 18, 54, 46),
        radius=6,
        fill="#FFFFFF",
    )

    # Teclas (3 fileiras limpas)
    key_color = accent_hex
    # Linha 1
    for x in (14, 22, 30, 38, 46):
        draw.rectangle((x, 22, x + 5, 27), fill=key_color)
    # Linha 2
    for x in (15, 23, 31, 39, 46):
        draw.rectangle((x, 30, x + 5, 35), fill=key_color)
    # Barra de espaço
    draw.rectangle((20, 38, 44, 42), fill=key_color)

    # Bolinha de status no canto superior direito
    if badge_hex:
        draw.ellipse((44, 4, 60, 20), fill="#0F172A")
        draw.ellipse((47, 7, 57, 17), fill=badge_hex)

    return img


class SystemTrayManager:
    """Gerencia o ícone e o menu da bandeja do sistema."""

    def __init__(
        self,
        on_open_window: Callable[[], None],
        on_toggle_capture: Callable[[], None],
        on_toggle_mirror: Callable[[], None],
        on_toggle_gaming_mode: Callable[[], None],
        on_paste_clipboard: Callable[[], None],
        on_open_abnt_settings: Callable[[], None],
        on_exit: Callable[[], None],
    ) -> None:
        self._on_open_window = on_open_window
        self._on_toggle_capture = on_toggle_capture
        self._on_toggle_mirror = on_toggle_mirror
        self._on_toggle_gaming_mode = on_toggle_gaming_mode
        self._on_paste_clipboard = on_paste_clipboard
        self._on_open_abnt_settings = on_open_abnt_settings
        self._on_exit = on_exit

        self._icons = {
            "waiting": _render_tray_icon("#475569"),
            "unauthorized": _render_tray_icon("#D97706", "#FDE047"),
            "connected_pc": _render_tray_icon("#2563EB", "#93C5FD"),
            "capturing_phone": _render_tray_icon("#059669", "#4ADE80"),
            "gaming": _render_tray_icon("#7C3AED", "#34D399"),
            "error": _render_tray_icon("#DC2626"),
        }

        self._last_icon_key = "waiting"
        self._last_tooltip = f"{APP_NAME} — Aguardando USB"
        self._icon: Optional[pystray.Icon] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._icon is not None:
            return
        menu = pystray.Menu(
            pystray.MenuItem(
                "Abrir Painel de Controle",
                lambda _icon, _item: self._on_open_window(),
                default=True,
            ),
            pystray.MenuItem(
                "Abrir / Fechar Tela do Jogo (Vídeo + Áudio)",
                lambda _icon, _item: self._on_toggle_mirror(),
            ),
            pystray.MenuItem(
                "Alternar Teclado (Notebook ↔ Celular)",
                lambda _icon, _item: self._on_toggle_capture(),
            ),
            pystray.MenuItem(
                "Alternar Modo Jogo (WASD) ↔ Digitação",
                lambda _icon, _item: self._on_toggle_gaming_mode(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Colar Área de Transferência no Celular",
                lambda _icon, _item: self._on_paste_clipboard(),
            ),
            pystray.MenuItem(
                "Abrir Config. Teclado ABNT2 no Celular",
                lambda _icon, _item: self._on_open_abnt_settings(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Sair",
                lambda _icon, _item: self._on_exit(),
            ),
        )

        self._icon = pystray.Icon(
            "KeyCastAndroid",
            self._icons["waiting"],
            self._last_tooltip,
            menu=menu,
        )
        self._thread = threading.Thread(
            target=self._icon.run,
            name="SystemTrayThread",
            daemon=True,
        )
        self._thread.start()

    def update(self, state: AppStateSnapshot) -> None:
        if self._icon is None:
            return

        if state.is_capturing and state.gaming_mode:
            icon_key = "gaming"
            tooltip = f"{APP_NAME} — MODO JOGO ({state.active_profile_name})"
        elif state.is_capturing:
            icon_key = "capturing_phone"
            dev = state.device.display_name if state.device else "Android"
            tooltip = f"{APP_NAME} — DIGITANDO NO CELULAR ({dev})"
        elif state.status == ConnectionStatus.CONNECTED:
            icon_key = "connected_pc"
            dev = state.device.display_name if state.device else "Android"
            tooltip = f"{APP_NAME} — Conectado: {dev} ({state.hotkey_label})"
        elif state.status == ConnectionStatus.UNAUTHORIZED:
            icon_key = "unauthorized"
            tooltip = f"{APP_NAME} — Autorize a Depuração USB no celular"
        elif state.status == ConnectionStatus.ERROR:
            icon_key = "error"
            tooltip = f"{APP_NAME} — Erro de conexão USB"
        else:
            icon_key = "waiting"
            tooltip = f"{APP_NAME} — Aguardando celular USB"

        # Tooltip do Windows suporta até 127 caracteres
        tooltip = tooltip[:120]

        if icon_key != self._last_icon_key:
            self._last_icon_key = icon_key
            try:
                self._icon.icon = self._icons[icon_key]
            except Exception:
                pass

        if tooltip != self._last_tooltip:
            self._last_tooltip = tooltip
            try:
                self._icon.title = tooltip
            except Exception:
                pass

    def stop(self) -> None:
        icon = self._icon
        self._icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
