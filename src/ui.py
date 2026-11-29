"""Interface gráfica moderna (CustomTkinter) do KeyCast — Teclado + Tela & Jogos."""

from __future__ import annotations

import datetime
import os
import queue
import tkinter as tk
from typing import Optional

import customtkinter as ctk
from PIL import ImageTk

from . import APP_NAME, APP_VERSION
from .config import (
    AppConfig,
    HOTKEY_LABELS,
    INPUT_MODE_LABELS,
    MIRROR_BITRATE_OPTIONS,
    MIRROR_FPS_OPTIONS,
    MIRROR_RESOLUTION_LABELS,
    MODE_SWITCH_HOTKEY_LABELS,
)
from .controller import AppStateSnapshot, ConnectionStatus, KeyboardBridgeController
from .game_overlay import GameKeymapperOverlay
from .hud import FloatingHudPill
from .paths import DATA_DIR, ICON_PATH, MANUAL_PDF_PATH
from .screen_mirror import MIRROR_WINDOW_TITLE
from .tray import SystemTrayManager, _render_tray_icon

# Paleta moderna Dark Slate + Emerald / Blue / Purple
BG_DARK = "#0B1120"
CARD_BG = "#111827"
CARD_BORDER = "#1F2937"
SURFACE_BG = "#1E293B"
TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#94A3B8"
ACCENT_BLUE = "#2563EB"
ACCENT_BLUE_HOVER = "#1D4ED8"
ACCENT_GREEN = "#059669"
ACCENT_GREEN_HOVER = "#047857"
ACCENT_GREEN_BRIGHT = "#10B981"
ACCENT_PURPLE = "#7C3AED"
ACCENT_PURPLE_HOVER = "#6D28D9"
ACCENT_AMBER = "#D97706"
ACCENT_RED = "#DC2626"

SEG_MODE_NATIVE = "Teclado Físico (Nativo)"
SEG_MODE_GAMING = "Modo Jogo (WASD → Toques)"

BRAND_USB_GUIDES = {
    "Samsung Galaxy": (
        "1. Abra a tela inicial de Configurações do celular e role até o final.\n"
        "2. Toque em Sobre o telefone → Informações do software.\n"
        "3. Toque 7 vezes seguidas em Número de compilação (digite seu PIN/senha quando pedir).\n"
        "4. Volte à tela inicial de Configurações e role até o final de tudo (abaixo de Sobre o telefone): abra o menu novo Opções do desenvolvedor.\n"
        "5. Role até a seção Depuração e ative Depuração USB.\n"
        "6. Conecte o cabo USB (em Transferência de arquivos) e toque em Permitir no aviso 'Permitir depuração USB?'."
    ),
    "Motorola / Padrão": (
        "1. Abra Configurações → Sobre o telefone.\n"
        "2. Role até o final e toque 7 vezes seguidas em Número da versão.\n"
        "3. Volte em Configurações → Sistema → Opções do desenvolvedor.\n"
        "4. Ative a opção Depuração USB.\n"
        "5. Conecte o cabo USB (em Transferência de arquivos) e toque em Permitir no aviso 'Permitir depuração USB?'."
    ),
    "Xiaomi / Redmi / Poco": (
        "1. Abra Configurações → Sobre o telefone.\n"
        "2. Toque 7 vezes seguidas em Versão do SO / MIUI.\n"
        "3. Volte em Configurações → Configurações adicionais → Opções do desenvolvedor.\n"
        "4. Ative Depuração USB E também a segunda opção: Depuração USB (Configurações de segurança).\n"
        "5. Conecte o cabo USB (em Transferência de arquivos) e toque em Permitir no aviso 'Permitir depuração USB?'."
    ),
}


class KeyCastApp(ctk.CTk):
    """Janela principal e loop de eventos da aplicação."""

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.config_obj = config
        self._ui_queue: queue.SimpleQueue[tuple[str, object]] = queue.SimpleQueue()
        self._quitting = False
        self._current_state: Optional[AppStateSnapshot] = None
        self._icon_photo: Optional[ImageTk.PhotoImage] = None
        self._pending_edit_after_mirror = False

        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("680x740")
        self.minsize(600, 640)
        self.configure(fg_color=BG_DARK)

        # Ícone da janela
        try:
            if ICON_PATH.is_file():
                self.iconbitmap(str(ICON_PATH))
            pil_icon = _render_tray_icon("#2563EB", "#34D399")
            self._icon_photo = ImageTk.PhotoImage(pil_icon)
            self.iconphoto(True, self._icon_photo)
        except Exception:
            pass

        # Centraliza a janela na tela
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(0, (sw - 680) // 2)
        y = max(0, (sh - 740) // 2 - 15)
        self.geometry(f"680x740+{x}+{y}")

        self.controller = KeyboardBridgeController(
            config=self.config_obj,
            on_state_change=self._enqueue_state,
            on_log=self._enqueue_log,
        )

        self.hud = FloatingHudPill(
            root=self,
            on_release_click=self._on_hud_release_click,
        )

        self.game_overlay = GameKeymapperOverlay(
            root=self,
            on_profile_saved=self._on_overlay_profile_saved,
            on_edit_mode_change=self._on_overlay_edit_mode_change,
        )

        self.tray = SystemTrayManager(
            on_open_window=lambda: self._ui_queue.put(("SHOW_WINDOW", None)),
            on_toggle_capture=self.controller.toggle_global_capture,
            on_toggle_mirror=self.controller.toggle_mirror,
            on_toggle_gaming_mode=self.controller.toggle_gaming_mode,
            on_paste_clipboard=self.controller.paste_pc_clipboard_to_phone,
            on_open_abnt_settings=self.controller.open_android_keyboard_settings,
            on_exit=lambda: self._ui_queue.put(("QUIT", None)),
        )

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close_button)
        self.bind("<FocusOut>", self._on_window_focus_out)

        self.tray.start()
        self.controller.start()

        if self.config_obj.start_minimized:
            self.withdraw()

        self.after(40, self._drain_ui_queue)

    # ------------------------------------------------------------------
    # Construção da Interface
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(14, 6))

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            title_col,
            text="KeyCast",
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="Teclado ABNT2 + Espelhamento de Tela 60 FPS (Vídeo/Áudio) + Mapeador para Jogos",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w")

        self.mode_badge = ctk.CTkLabel(
            header,
            text="AGUARDANDO USB",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color="#CBD5E1",
            fg_color=SURFACE_BG,
            corner_radius=12,
            padx=12,
            pady=5,
        )
        self.mode_badge.pack(side="right", anchor="center")

        self.tabs = ctk.CTkTabview(
            self,
            fg_color=BG_DARK,
            segmented_button_fg_color=CARD_BG,
            segmented_button_selected_color=ACCENT_BLUE,
            segmented_button_selected_hover_color=ACCENT_BLUE_HOVER,
            segmented_button_unselected_color=CARD_BG,
            segmented_button_unselected_hover_color=SURFACE_BG,
        )
        self.tabs.pack(fill="both", expand=True, padx=16, pady=(4, 14))

        self.tab_control = self.tabs.add("Controle")
        self.tab_gaming = self.tabs.add("Tela & Jogos")
        self.tab_settings = self.tabs.add("Configurações")
        self.tab_manual = self.tabs.add("Manual")
        self.tab_logs = self.tabs.add("Logs")

        self._build_control_tab()
        self._build_gaming_tab()
        self._build_settings_tab()
        self._build_manual_tab()
        self._build_logs_tab()

    def _build_control_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self.tab_control, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=2, pady=2)

        # --- Card 1: Status USB ---
        self.status_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        self.status_card.pack(fill="x", pady=(4, 10))

        status_row = ctk.CTkFrame(self.status_card, fg_color="transparent")
        status_row.pack(fill="x", padx=16, pady=14)

        self.status_dot = ctk.CTkLabel(
            status_row,
            text="●",
            font=ctk.CTkFont(size=22),
            text_color="#64748B",
            width=26,
        )
        self.status_dot.pack(side="left", padx=(0, 10))

        info_col = ctk.CTkFrame(status_row, fg_color="transparent")
        info_col.pack(side="left", fill="x", expand=True)

        self.status_title = ctk.CTkLabel(
            info_col,
            text="Aguardando celular via USB...",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        )
        self.status_title.pack(anchor="w")

        self.status_subtitle = ctk.CTkLabel(
            info_col,
            text="Conecte o cabo USB com a Depuração USB ativada no Android",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            anchor="w",
            wraplength=440,
            justify="left",
        )
        self.status_subtitle.pack(anchor="w", pady=(2, 0))

        self.reconnect_btn = ctk.CTkButton(
            status_row,
            text="Reconectar",
            width=96,
            height=32,
            fg_color=SURFACE_BG,
            hover_color="#334155",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self.controller.reconnect_adb,
        )
        self.reconnect_btn.pack(side="right", padx=(8, 0))

        # --- Card 2: Hero (Atalho Global + Botão Rápido Espelhar Tela do Jogo) ---
        self.hero_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=2,
            corner_radius=14,
        )
        self.hero_card.pack(fill="x", pady=(0, 10))

        hero_inner = ctk.CTkFrame(self.hero_card, fg_color="transparent")
        hero_inner.pack(fill="x", padx=18, pady=16)

        top_hero = ctk.CTkFrame(hero_inner, fg_color="transparent")
        top_hero.pack(fill="x")

        self.target_label = ctk.CTkLabel(
            top_hero,
            text="DESTINO ATUAL: NOTEBOOK",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#93C5FD",
        )
        self.target_label.pack(side="left")

        self.caps_badge = ctk.CTkLabel(
            top_hero,
            text="CAPS LOCK",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#FDE047",
            fg_color="#422006",
            corner_radius=8,
            padx=8,
            pady=2,
        )

        btn_pair = ctk.CTkFrame(hero_inner, fg_color="transparent")
        btn_pair.pack(fill="x", pady=(12, 10))

        self.toggle_btn = ctk.CTkButton(
            btn_pair,
            text=f"Ativar Teclado  ({self.config_obj.hotkey_label()})",
            height=46,
            corner_radius=12,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            command=self.controller.toggle_global_capture,
        )
        self.toggle_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.quick_mirror_btn = ctk.CTkButton(
            btn_pair,
            text="Espelhar Tela do Jogo",
            height=46,
            width=210,
            corner_radius=12,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            fg_color=ACCENT_PURPLE,
            hover_color=ACCENT_PURPLE_HOVER,
            command=self.controller.toggle_mirror,
        )
        self.quick_mirror_btn.pack(side="right")

        metrics_row = ctk.CTkFrame(hero_inner, fg_color="transparent")
        metrics_row.pack(fill="x")

        self.last_key_label = ctk.CTkLabel(
            metrics_row,
            text="Último comando enviado: —",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
        )
        self.last_key_label.pack(side="left")

        self.keys_count_label = ctk.CTkLabel(
            metrics_row,
            text="Comandos enviados: 0",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
        )
        self.keys_count_label.pack(side="right")

        # --- Card 3: Área de Digitação Direta ---
        self.direct_card = ctk.CTkFrame(
            scroll,
            fg_color="#0F172A",
            border_color="#334155",
            border_width=2,
            corner_radius=14,
            cursor="hand2",
        )
        self.direct_card.pack(fill="x", pady=(0, 10))

        self.direct_focus_target = tk.Frame(
            self.direct_card,
            bg="#0F172A",
            takefocus=1,
            highlightthickness=0,
        )
        self.direct_focus_target.pack(fill="x", padx=16, pady=12)

        self.direct_title = tk.Label(
            self.direct_focus_target,
            text="Área de Digitação Direta (Modo Janela)",
            bg="#0F172A",
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 11, "bold"),
            cursor="hand2",
        )
        self.direct_title.pack(anchor="center")

        self.direct_hint = tk.Label(
            self.direct_focus_target,
            text="Clique AQUI para digitar/jogar direto no celular. Clique fora para voltar ao notebook.",
            bg="#0F172A",
            fg=TEXT_SECONDARY,
            font=("Segoe UI", 9),
            wraplength=520,
            cursor="hand2",
        )
        self.direct_hint.pack(anchor="center", pady=(3, 0))

        for widget in (
            self.direct_card,
            self.direct_focus_target,
            self.direct_title,
            self.direct_hint,
        ):
            widget.bind("<Button-1>", self._on_direct_box_click)
        self.direct_focus_target.bind("<FocusOut>", self._on_direct_box_focus_out)

        # --- Card 4: Ações Rápidas ---
        actions_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        actions_card.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            actions_card,
            text="Ações Rápidas no Celular",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(10, 6))

        row1 = ctk.CTkFrame(actions_card, fg_color="transparent")
        row1.pack(fill="x", padx=14, pady=(0, 6))
        row2 = ctk.CTkFrame(actions_card, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=(0, 12))

        self._action_buttons: list[ctk.CTkButton] = []

        def add_action(parent: ctk.CTkFrame, text: str, cmd) -> None:
            btn = ctk.CTkButton(
                parent,
                text=text,
                height=34,
                corner_radius=8,
                fg_color=SURFACE_BG,
                hover_color="#334155",
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                command=cmd,
            )
            btn.pack(side="left", fill="x", expand=True, padx=3)
            self._action_buttons.append(btn)

        add_action(row1, "← Voltar", self.controller.send_back)
        add_action(row1, "⌂ Início", self.controller.send_home)
        add_action(row1, "▢ Recentes", self.controller.send_recents)
        add_action(row1, "⏻ Tela", self.controller.send_power_toggle)

        add_action(row2, "Vol +", self.controller.send_volume_up)
        add_action(row2, "Vol -", self.controller.send_volume_down)
        add_action(row2, "Colar do PC", self.controller.paste_pc_clipboard_to_phone)
        add_action(
            row2,
            "Layout ABNT2",
            self.controller.open_android_keyboard_settings,
        )

        # --- Card 5: Guia USB Rápido ---
        self.guide_card = ctk.CTkFrame(
            scroll,
            fg_color="#172554",
            border_color="#1D4ED8",
            border_width=1,
            corner_radius=14,
        )
        self.guide_card.pack(fill="x", pady=(0, 6))

        self.guide_title = ctk.CTkLabel(
            self.guide_card,
            text="Primeira vez conectando? Ative a Depuração USB no Android:",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#DBEAFE",
            anchor="w",
        )
        self.guide_title.pack(fill="x", padx=16, pady=(12, 4))

        self.guide_body = ctk.CTkLabel(
            self.guide_card,
            text=(
                "• Samsung Galaxy: Configurações → Sobre o telefone → Informações do software → "
                "toque 7x em 'Número de compilação' → volte e abra 'Opções do desenvolvedor' (final da lista) → ative 'Depuração USB'.\n"
                "• Outras marcas: Configurações → Sobre o telefone → 7x em 'Número da versão' → Opções do desenvolvedor → 'Depuração USB'.\n"
                "• Atenção: NÃO use 'Configurações do desenvolvedor' dentro do TalkBack (Acessibilidade)!"
            ),
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#BFDBFE",
            justify="left",
            anchor="w",
            wraplength=560,
        )
        self.guide_body.pack(fill="x", padx=16, pady=(0, 8))

        guide_btns = ctk.CTkFrame(self.guide_card, fg_color="transparent")
        guide_btns.pack(fill="x", padx=16, pady=(0, 12))

        ctk.CTkButton(
            guide_btns,
            text="Ver Manual Passo a Passo",
            height=30,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=lambda: self.tabs.set("Manual"),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            guide_btns,
            text="Abrir Manual em PDF",
            height=30,
            fg_color=SURFACE_BG,
            hover_color="#334155",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._open_manual_pdf,
        ).pack(side="left")

    # ------------------------------------------------------------------
    # Aba Tela & Jogos (Espelhamento 60 FPS + Áudio + Keymapper Visual)
    # ------------------------------------------------------------------
    def _build_gaming_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self.tab_gaming, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=4, pady=4)

        # --- Card 1: Espelhamento de Tela & Áudio ---
        mirror_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        mirror_card.pack(fill="x", pady=(4, 10))

        m_head = ctk.CTkFrame(mirror_card, fg_color="transparent")
        m_head.pack(fill="x", padx=16, pady=(14, 6))

        ctk.CTkLabel(
            m_head,
            text="Compartilhamento de Tela do Jogo (Vídeo + Áudio)",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(side="left")

        self.mirror_status_pill = ctk.CTkLabel(
            m_head,
            text="PARADO",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#94A3B8",
            fg_color=SURFACE_BG,
            corner_radius=10,
            padx=10,
            pady=3,
        )
        self.mirror_status_pill.pack(side="right")

        m_btns = ctk.CTkFrame(mirror_card, fg_color="transparent")
        m_btns.pack(fill="x", padx=16, pady=(4, 8))

        self.mirror_main_btn = ctk.CTkButton(
            m_btns,
            text="Abrir Tela do Jogo (60 FPS + Áudio)",
            height=44,
            corner_radius=10,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            fg_color=ACCENT_PURPLE,
            hover_color=ACCENT_PURPLE_HOVER,
            command=self.controller.toggle_mirror,
        )
        self.mirror_main_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.focus_mirror_btn = ctk.CTkButton(
            m_btns,
            text="Focar Janela",
            height=44,
            width=118,
            corner_radius=10,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=SURFACE_BG,
            hover_color="#334155",
            command=self._focus_mirror_window,
        )
        self.focus_mirror_btn.pack(side="right")

        ctk.CTkLabel(
            mirror_card,
            text=(
                f"Dica p/ Live/Discord/OBS/Meet: ao compartilhar tela, escolha a janela "
                f"'{MIRROR_WINDOW_TITLE}' — o vídeo vai limpo em alta fluidez com áudio do jogo, "
                "e os marcadores de teclas ficam visíveis só para você."
            ),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#A5B4FC",
            justify="left",
            anchor="w",
            wraplength=560,
        ).pack(fill="x", padx=16, pady=(0, 12))

        # --- Card 2: Modo de Controle (Teclado Físico vs Keymapper WASD -> Toques) ---
        km_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        km_card.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            km_card,
            text="Modo de Controle do Teclado no Jogo",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 6))

        self.gaming_seg_var = ctk.StringVar(
            value=SEG_MODE_GAMING if self.config_obj.gaming_mode else SEG_MODE_NATIVE
        )
        self.gaming_seg = ctk.CTkSegmentedButton(
            km_card,
            values=[SEG_MODE_NATIVE, SEG_MODE_GAMING],
            variable=self.gaming_seg_var,
            command=self._on_gaming_seg_changed,
            selected_color=ACCENT_GREEN,
            selected_hover_color=ACCENT_GREEN_HOVER,
            unselected_color=SURFACE_BG,
            unselected_hover_color="#334155",
            height=36,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        )
        self.gaming_seg.pack(fill="x", padx=16, pady=(0, 6))

        self.gaming_mode_hint = ctk.CTkLabel(
            km_card,
            text=(
                f"Use {self.config_obj.mode_switch_short() or 'F8'} durante a partida para alternar "
                "na hora entre Modo Jogo (WASD → toque) e Chat/Digitação normal!"
            ),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
            anchor="w",
            wraplength=560,
            justify="left",
        )
        self.gaming_mode_hint.pack(fill="x", padx=16, pady=(0, 10))

        # Perfis & Botão do Editor Visual
        prof_row = ctk.CTkFrame(km_card, fg_color="transparent")
        prof_row.pack(fill="x", padx=16, pady=(0, 8))

        ctk.CTkLabel(
            prof_row,
            text="Perfil:",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=TEXT_SECONDARY,
        ).pack(side="left", padx=(0, 8))

        self.profile_var = ctk.StringVar(value=self.controller.get_active_profile().name)
        self.profile_menu = ctk.CTkOptionMenu(
            prof_row,
            values=self.controller.list_game_profiles(),
            variable=self.profile_var,
            command=self._on_profile_selected,
            height=34,
            fg_color=SURFACE_BG,
            button_color=ACCENT_BLUE,
            button_hover_color=ACCENT_BLUE_HOVER,
        )
        self.profile_menu.pack(side="left", fill="x", expand=True, padx=(0, 6))

        ctk.CTkButton(
            prof_row,
            text="+ Novo",
            width=74,
            height=34,
            fg_color=SURFACE_BG,
            hover_color="#334155",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._on_new_profile,
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            prof_row,
            text="Excluir",
            width=70,
            height=34,
            fg_color="#7F1D1D",
            hover_color=ACCENT_RED,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._on_delete_profile,
        ).pack(side="left")

        self.edit_overlay_btn = ctk.CTkButton(
            km_card,
            text="Editar Controles Visualmente na Tela do Jogo (Arrastar e Soltar)",
            height=40,
            corner_radius=10,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            command=self._on_edit_overlay_clicked,
        )
        self.edit_overlay_btn.pack(fill="x", padx=16, pady=(2, 8))

        self.show_overlay_var = ctk.BooleanVar(
            value=self.config_obj.show_keymapper_overlay
        )
        ctk.CTkSwitch(
            km_card,
            text="Mostrar marcadores de teclas (WASD + botões) sobre a tela do jogo",
            variable=self.show_overlay_var,
            progress_color=ACCENT_GREEN,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=lambda: self.controller.update_config(
                show_keymapper_overlay=bool(self.show_overlay_var.get())
            ),
        ).pack(fill="x", padx=16, pady=(2, 14))

        # --- Card 3: Qualidade de Vídeo, Áudio e Comportamento da Janela ---
        qual_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        qual_card.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            qual_card,
            text="Qualidade de Vídeo, Áudio e Comportamento",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 8))

        grid_row = ctk.CTkFrame(qual_card, fg_color="transparent")
        grid_row.pack(fill="x", padx=16, pady=(0, 10))

        # Resolução
        res_col = ctk.CTkFrame(grid_row, fg_color="transparent")
        res_col.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkLabel(
            res_col,
            text="Resolução Máxima",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w")
        self.res_var = ctk.StringVar(value=self.config_obj.mirror_resolution_label())
        ctk.CTkOptionMenu(
            res_col,
            values=list(MIRROR_RESOLUTION_LABELS.values()),
            variable=self.res_var,
            command=self._on_resolution_changed,
            height=34,
            fg_color=SURFACE_BG,
            button_color=ACCENT_BLUE,
        ).pack(fill="x", pady=(3, 0))

        # FPS
        fps_col = ctk.CTkFrame(grid_row, fg_color="transparent", width=110)
        fps_col.pack(side="left", padx=(0, 6))
        ctk.CTkLabel(
            fps_col,
            text="FPS",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w")
        self.fps_var = ctk.StringVar(value=f"{self.config_obj.mirror_max_fps} FPS")
        ctk.CTkOptionMenu(
            fps_col,
            values=[f"{f} FPS" for f in MIRROR_FPS_OPTIONS],
            variable=self.fps_var,
            command=lambda v: self.controller.update_config(
                mirror_max_fps=int(v.split()[0])
            ),
            height=34,
            width=105,
            fg_color=SURFACE_BG,
            button_color=ACCENT_BLUE,
        ).pack(fill="x", pady=(3, 0))

        # Bitrate
        br_col = ctk.CTkFrame(grid_row, fg_color="transparent", width=110)
        br_col.pack(side="left")
        ctk.CTkLabel(
            br_col,
            text="Bitrate",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w")
        self.br_var = ctk.StringVar(value=self.config_obj.mirror_bitrate)
        ctk.CTkOptionMenu(
            br_col,
            values=list(MIRROR_BITRATE_OPTIONS),
            variable=self.br_var,
            command=lambda v: self.controller.update_config(mirror_bitrate=v),
            height=34,
            width=105,
            fg_color=SURFACE_BG,
            button_color=ACCENT_BLUE,
        ).pack(fill="x", pady=(3, 0))

        def add_mirror_switch(text: str, initial: bool, key: str) -> None:
            var = ctk.BooleanVar(value=initial)
            ctk.CTkSwitch(
                qual_card,
                text=text,
                variable=var,
                progress_color=ACCENT_PURPLE,
                font=ctk.CTkFont(family="Segoe UI", size=12),
                command=lambda: self.controller.update_config(**{key: bool(var.get())}),
            ).pack(fill="x", padx=16, pady=6)

        add_mirror_switch(
            "Enviar áudio do jogo para o notebook (Android 11+, baixa latência)",
            self.config_obj.mirror_audio,
            "mirror_audio",
        )
        add_mirror_switch(
            "Capturar teclado automaticamente ao clicar na janela do jogo (Alt+Tab volta ao PC)",
            self.config_obj.auto_capture_in_mirror,
            "auto_capture_in_mirror",
        )
        add_mirror_switch(
            "Manter tela do celular acordada durante a partida",
            self.config_obj.mirror_stay_awake,
            "mirror_stay_awake",
        )
        add_mirror_switch(
            "Apagar tela física do celular enquanto espelha (economiza bateria e aquece menos)",
            self.config_obj.mirror_turn_screen_off,
            "mirror_turn_screen_off",
        )
        add_mirror_switch(
            "Manter janela do jogo sempre no topo",
            self.config_obj.mirror_always_on_top,
            "mirror_always_on_top",
        )
        add_mirror_switch(
            "Abrir janela espelhada automaticamente ao plugar o cabo USB",
            self.config_obj.mirror_auto_open,
            "mirror_auto_open",
        )
        ctk.CTkLabel(qual_card, text="", height=4).pack()

    # ------------------------------------------------------------------
    # Aba Configurações
    # ------------------------------------------------------------------
    def _build_settings_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self.tab_settings, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=4, pady=4)

        mode_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        mode_card.pack(fill="x", pady=(4, 10))

        ctk.CTkLabel(
            mode_card,
            text="Modo do Teclado Físico (Digitação / Jogos Nativos)",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 4))

        self.mode_var = ctk.StringVar(value=self.config_obj.input_mode_label())
        ctk.CTkOptionMenu(
            mode_card,
            values=list(INPUT_MODE_LABELS.values()),
            variable=self.mode_var,
            command=self._on_mode_changed,
            height=36,
            fg_color=SURFACE_BG,
            button_color=ACCENT_BLUE,
            button_hover_color=ACCENT_BLUE_HOVER,
        ).pack(fill="x", padx=16, pady=(4, 6))

        ctk.CTkLabel(
            mode_card,
            text=(
                "• Teclado Físico USB (UHID): latência ~1 ms, suporta segurar teclas, jogos nativos (Minecraft, emuladores), "
                "Ctrl+C/V e ABNT2 completo.\n"
                "• Compatibilidade: usa o layout exato do Windows (ç, ã, é, /?) sem precisar configurar nada no Android."
            ),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
            justify="left",
            anchor="w",
            wraplength=560,
        ).pack(fill="x", padx=16, pady=(0, 14))

        hk_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        hk_card.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            hk_card,
            text="Atalhos de Teclado",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 6))

        ctk.CTkLabel(
            hk_card,
            text="Alternar teclado entre Notebook ↔ Celular (global):",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(2, 3))

        self.hotkey_var = ctk.StringVar(value=self.config_obj.hotkey_label())
        ctk.CTkOptionMenu(
            hk_card,
            values=list(HOTKEY_LABELS.values()),
            variable=self.hotkey_var,
            command=self._on_hotkey_changed,
            height=34,
            fg_color=SURFACE_BG,
            button_color=ACCENT_BLUE,
            button_hover_color=ACCENT_BLUE_HOVER,
        ).pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkLabel(
            hk_card,
            text="Alternar Modo Jogo (WASD → Toque) ↔ Chat/Digitação durante a partida:",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(2, 3))

        self.mode_switch_var = ctk.StringVar(value=self.config_obj.mode_switch_label())
        ctk.CTkOptionMenu(
            hk_card,
            values=list(MODE_SWITCH_HOTKEY_LABELS.values()),
            variable=self.mode_switch_var,
            command=self._on_mode_switch_hotkey_changed,
            height=34,
            fg_color=SURFACE_BG,
            button_color=ACCENT_PURPLE,
            button_hover_color=ACCENT_PURPLE_HOVER,
        ).pack(fill="x", padx=16, pady=(0, 14))

        prefs_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        prefs_card.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            prefs_card,
            text="Comportamento & Comodidade",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 8))

        def add_switch(text: str, initial: bool, key: str) -> None:
            var = ctk.BooleanVar(value=initial)
            ctk.CTkSwitch(
                prefs_card,
                text=text,
                variable=var,
                progress_color=ACCENT_GREEN,
                font=ctk.CTkFont(family="Segoe UI", size=12),
                command=lambda: self.controller.update_config(**{key: bool(var.get())}),
            ).pack(fill="x", padx=16, pady=6)

        add_switch(
            "Ativar captura global automaticamente ao plugar o USB",
            self.config_obj.auto_capture_on_connect,
            "auto_capture_on_connect",
        )
        add_switch(
            "Acordar tela do celular ao iniciar digitação/jogo",
            self.config_obj.wake_screen_on_capture,
            "wake_screen_on_capture",
        )
        add_switch(
            "Sincronizar área de transferência (Ctrl+C / Ctrl+V entre PC e Celular)",
            self.config_obj.clipboard_sync,
            "clipboard_sync",
        )
        add_switch(
            "Mostrar barra flutuante (HUD) no topo da tela quando ativo",
            self.config_obj.show_hud,
            "show_hud",
        )
        add_switch(
            "Tocar aviso sonoro discreto ao alternar modos",
            self.config_obj.sound_feedback,
            "sound_feedback",
        )
        add_switch(
            "Minimizar para a bandeja do sistema ao fechar a janela (X)",
            self.config_obj.minimize_to_tray_on_close,
            "minimize_to_tray_on_close",
        )
        ctk.CTkLabel(prefs_card, text="", height=4).pack()

    # ------------------------------------------------------------------
    # Aba Manual (Passo a Passo Integrado + Botão para PDF)
    # ------------------------------------------------------------------
    def _build_manual_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self.tab_manual, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=4, pady=4)

        # Topo com botão de abrir PDF
        top_card = ctk.CTkFrame(
            scroll,
            fg_color="#172554",
            border_color="#1D4ED8",
            border_width=1,
            corner_radius=14,
        )
        top_card.pack(fill="x", pady=(4, 10))

        top_row = ctk.CTkFrame(top_card, fg_color="transparent")
        top_row.pack(fill="x", padx=16, pady=12)

        top_text = ctk.CTkFrame(top_row, fg_color="transparent")
        top_text.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            top_text,
            text="Manual Completo — KeyCast",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color="#EFF6FF",
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            top_text,
            text="Guia completo de conexão USB, teclado ABNT2, espelhamento 60 FPS e jogos.",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#BFDBFE",
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkButton(
            top_row,
            text="Abrir Manual em PDF",
            height=36,
            width=164,
            fg_color=ACCENT_GREEN,
            hover_color=ACCENT_GREEN_HOVER,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self._open_manual_pdf,
        ).pack(side="right", padx=(10, 0))

        # Alerta TalkBack
        warn_card = ctk.CTkFrame(
            scroll,
            fg_color="#451A03",
            border_color=ACCENT_AMBER,
            border_width=1,
            corner_radius=12,
        )
        warn_card.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            warn_card,
            text="ATENÇÃO — Não confunda com o TalkBack!",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#FDE047",
            anchor="w",
        ).pack(fill="x", padx=14, pady=(10, 2))

        ctk.CTkLabel(
            warn_card,
            text=(
                "Se aparecer 'Configurações do desenvolvedor' com opções como 'Explorar por toque' e "
                "'Depuração da árvore de nós', você entrou no menu do TalkBack (Acessibilidade). "
                "NÃO é essa tela! Escolha abaixo a marca do seu celular para ver o caminho certo:"
            ),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#FEF3C7",
            justify="left",
            anchor="w",
            wraplength=560,
        ).pack(fill="x", padx=14, pady=(0, 10))

        # Seção 1: Depuração USB por marca
        usb_card = ctk.CTkFrame(
            scroll,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        usb_card.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            usb_card,
            text="1. Ativar Depuração USB (apenas na primeira vez)",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(12, 8))

        self.manual_brand_var = ctk.StringVar(value="Samsung Galaxy")
        ctk.CTkSegmentedButton(
            usb_card,
            values=list(BRAND_USB_GUIDES.keys()),
            variable=self.manual_brand_var,
            command=self._on_manual_brand_changed,
            selected_color=ACCENT_BLUE,
            selected_hover_color=ACCENT_BLUE_HOVER,
            unselected_color=SURFACE_BG,
            height=32,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        ).pack(fill="x", padx=16, pady=(0, 10))

        self.manual_usb_steps = ctk.CTkLabel(
            usb_card,
            text=BRAND_USB_GUIDES["Samsung Galaxy"],
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#E2E8F0",
            justify="left",
            anchor="w",
            wraplength=560,
        )
        self.manual_usb_steps.pack(fill="x", padx=16, pady=(0, 14))

        def add_manual_section(title: str, body: str) -> None:
            card = ctk.CTkFrame(
                scroll,
                fg_color=CARD_BG,
                border_color=CARD_BORDER,
                border_width=1,
                corner_radius=14,
            )
            card.pack(fill="x", pady=(0, 10))
            ctk.CTkLabel(
                card,
                text=title,
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                text_color=TEXT_PRIMARY,
                anchor="w",
            ).pack(fill="x", padx=16, pady=(12, 6))
            ctk.CTkLabel(
                card,
                text=body,
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=TEXT_SECONDARY,
                justify="left",
                anchor="w",
                wraplength=560,
            ).pack(fill="x", padx=16, pady=(0, 12))

        add_manual_section(
            "2. Espelhar a Tela do Jogo (60 FPS + Áudio) e Compartilhar",
            (
                "1. Com o celular conectado, clique em 'Espelhar Tela do Jogo' (na aba Controle ou Tela & Jogos).\n"
                f"2. Vai abrir a janela '{MIRROR_WINDOW_TITLE}' em alta fluidez com o som do jogo no notebook (Android 11+).\n"
                f"3. Para transmitir no Discord, Google Meet ou OBS, escolha compartilhar a janela '{MIRROR_WINDOW_TITLE}'. "
                "O vídeo vai 100% limpo — os marcadores de controle aparecem só para você!\n"
                "4. Basta clicar dentro da janela do jogo para controlar com o teclado; use Alt + Tab para voltar ao notebook."
            ),
        )

        add_manual_section(
            "3. Jogar com Botões na Tela (WASD → Toques) ou Teclado Nativo",
            (
                "• Jogos que aceitam teclado nativo (Minecraft, emuladores, Roblox): deixe em 'Teclado Físico (Nativo)'.\n"
                "• Jogos com botões na tela (Free Fire, Brawl Stars, PUBG, Mobile Legends): na aba 'Tela & Jogos', "
                "selecione 'Modo Jogo (WASD → Toques)' e clique em 'Editar Controles Visualmente na Tela do Jogo'.\n"
                "• No editor visual: arraste o círculo WASD e os botões sobre os comandos do jogo; "
                "botão direito em área vazia adiciona uma nova tecla; duplo clique troca a tecla; botão direito no botão (ou Delete) remove.\n"
                "• Quer falar no chat no meio da partida? Aperte F8 para trocar na hora entre Modo Jogo (WASD) e Chat/Digitação normal!"
            ),
        )

        add_manual_section(
            "4. Acentos Brasileiros (ABNT2) & Atalhos Principais",
            (
                "• Ctrl + Alt + K → Alterna captura global do teclado entre Notebook e Celular.\n"
                "• F8 → Alterna Modo Jogo (WASD → Toques) ↔ Teclado Normal (Chat) durante a partida.\n"
                "• Alt + Tab → Sai da janela do jogo / área direta devolvendo o teclado ao Windows.\n"
                "• Ctrl + C / Ctrl + V → Copia e cola texto entre o notebook e o celular automaticamente.\n"
                "• Acentos (ç, ã, é, /?): se saírem em inglês no modo UHID, clique no botão 'Layout ABNT2' (aba Controle) "
                "e selecione Português (Brasil) no Android — ou troque para 'Compatibilidade' em Configurações.\n"
                "• Segurança: puxar o cabo USB devolve o teclado ao notebook instantaneamente."
            ),
        )

    def _on_manual_brand_changed(self, brand: str) -> None:
        text = BRAND_USB_GUIDES.get(brand, BRAND_USB_GUIDES["Samsung Galaxy"])
        self.manual_usb_steps.configure(text=text)

    def _open_manual_pdf(self) -> None:
        if MANUAL_PDF_PATH.is_file():
            try:
                os.startfile(str(MANUAL_PDF_PATH))
                self._enqueue_log(f"Abrindo manual PDF: {MANUAL_PDF_PATH.name}")
                return
            except Exception as exc:
                self._enqueue_log(f"Erro ao abrir PDF: {exc}")
        else:
            self._enqueue_log(
                "Arquivo docs/Manual_KeyCast.pdf não encontrado na pasta do projeto."
            )

    # ------------------------------------------------------------------
    # Aba Logs & Ajuda
    # ------------------------------------------------------------------
    def _build_logs_tab(self) -> None:
        tips_card = ctk.CTkFrame(
            self.tab_logs,
            fg_color=CARD_BG,
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=14,
        )
        tips_card.pack(fill="x", padx=4, pady=(4, 8))

        ctk.CTkLabel(
            tips_card,
            text="Dicas Rápidas",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=14, pady=(10, 4))

        ctk.CTkLabel(
            tips_card,
            text=(
                "• Jogo com botões na tela (Free Fire, Brawl Stars, PUBG, Mobile Legends): abra a aba 'Tela & Jogos', "
                "ative 'Modo Jogo (WASD → Toques)' e clique em 'Editar Controles Visualmente' para arrastar WASD e teclas sobre os botões.\n"
                "• Jogo com teclado nativo (Minecraft, emuladores, Roblox): mantenha em 'Teclado Físico (Nativo)' e clique na janela do jogo.\n"
                f"• Compartilhar tela em chamada: compartilhe a janela '{MIRROR_WINDOW_TITLE}' no Discord, Meet ou OBS."
            ),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
            justify="left",
            anchor="w",
            wraplength=580,
        ).pack(fill="x", padx=14, pady=(0, 10))

        self.log_box = ctk.CTkTextbox(
            self.tab_logs,
            fg_color="#050914",
            text_color="#CBD5E1",
            border_color=CARD_BORDER,
            border_width=1,
            corner_radius=10,
            font=ctk.CTkFont(family="Consolas", size=11),
            state="disabled",
        )
        self.log_box.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        btn_row = ctk.CTkFrame(self.tab_logs, fg_color="transparent")
        btn_row.pack(fill="x", padx=4, pady=(0, 4))

        ctk.CTkButton(
            btn_row,
            text="Reconectar ADB USB",
            height=34,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            command=self.controller.reconnect_adb,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            btn_row,
            text="Limpar Logs",
            height=34,
            fg_color=SURFACE_BG,
            hover_color="#334155",
            command=self._clear_logs,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            btn_row,
            text="Abrir Pasta de Dados",
            height=34,
            fg_color=SURFACE_BG,
            hover_color="#334155",
            command=lambda: os.startfile(str(DATA_DIR)),
        ).pack(side="left")

        ctk.CTkButton(
            btn_row,
            text="Sair do Programa",
            height=34,
            fg_color="#7F1D1D",
            hover_color=ACCENT_RED,
            command=self._quit_app,
        ).pack(side="right")

    # ------------------------------------------------------------------
    # Handlers de Eventos da Interface
    # ------------------------------------------------------------------
    def _on_hud_release_click(self) -> None:
        self.controller.set_global_capture(False)
        self._show_window()

    def _on_direct_box_click(self, _event=None) -> None:
        if (
            self._current_state
            and self._current_state.status == ConnectionStatus.CONNECTED
        ):
            self.direct_focus_target.focus_set()
            self.controller.set_direct_box_focused(True)

    def _on_direct_box_focus_out(self, _event=None) -> None:
        self.controller.set_direct_box_focused(False)

    def _on_window_focus_out(self, _event=None) -> None:
        try:
            if self.focus_get() is None:
                self.controller.set_direct_box_focused(False)
        except Exception:
            pass

    def _on_mode_changed(self, selected_label: str) -> None:
        for key, label in INPUT_MODE_LABELS.items():
            if label == selected_label:
                self.controller.update_config(input_mode=key)
                return

    def _on_hotkey_changed(self, selected_label: str) -> None:
        for key, label in HOTKEY_LABELS.items():
            if label == selected_label:
                self.controller.update_config(hotkey=key)
                return

    def _on_mode_switch_hotkey_changed(self, selected_label: str) -> None:
        for key, label in MODE_SWITCH_HOTKEY_LABELS.items():
            if label == selected_label:
                self.controller.update_config(mode_switch_hotkey=key)
                return

    def _on_resolution_changed(self, selected_label: str) -> None:
        for size_val, label in MIRROR_RESOLUTION_LABELS.items():
            if label == selected_label:
                self.controller.update_config(mirror_max_size=size_val)
                return

    def _on_gaming_seg_changed(self, value: str) -> None:
        self.controller.set_gaming_mode(value == SEG_MODE_GAMING, play_sound=False)

    def _on_profile_selected(self, name: str) -> None:
        self.controller.select_game_profile(name)

    def _on_new_profile(self) -> None:
        dlg = ctk.CTkInputDialog(
            text="Digite o nome do novo perfil de jogo (ex: Free Fire, Brawl Stars):",
            title="Novo Perfil de Jogo",
        )
        name = dlg.get_input()
        if not name or not name.strip():
            return
        try:
            prof = self.controller.create_game_profile(name.strip())
            self._refresh_profile_menu(prof.name)
        except Exception as exc:
            self._enqueue_log(f"Não foi possível criar perfil: {exc}")

    def _on_delete_profile(self) -> None:
        current = self.controller.get_active_profile().name
        if self.controller.delete_game_profile(current):
            self._refresh_profile_menu(self.controller.get_active_profile().name)
            self._enqueue_log(f"Perfil '{current}' excluído.")
        else:
            self._enqueue_log("Mantenha pelo menos 1 perfil cadastrado.")

    def _refresh_profile_menu(self, selected_name: str) -> None:
        names = self.controller.list_game_profiles()
        self.profile_menu.configure(values=names)
        self.profile_var.set(selected_name)

    def _focus_mirror_window(self) -> None:
        if not self.controller.mirror.focus_window():
            self._enqueue_log("Abra a tela do jogo primeiro.")

    def _on_edit_overlay_clicked(self) -> None:
        if self.game_overlay.edit_mode:
            self.game_overlay.exit_edit_mode()
            return

        if (
            self._current_state is None
            or self._current_state.status != ConnectionStatus.CONNECTED
        ):
            self._enqueue_log("Conecte o celular via USB antes de editar controles.")
            return

        # Garante Modo Jogo ativado ao abrir o editor visual
        if not self.config_obj.gaming_mode:
            self.controller.set_gaming_mode(True, play_sound=False)

        if not self.controller.mirror.is_running:
            if self.controller.start_mirror():
                self._pending_edit_after_mirror = True
                self._enqueue_log("Abrindo tela do jogo para iniciar o editor visual...")
            return

        self.controller.mirror.focus_window()
        self.game_overlay.enter_edit_mode(self.controller.get_active_profile())

    def _on_overlay_profile_saved(self, profile) -> None:
        self.controller.save_game_profile(profile)
        self._refresh_profile_menu(profile.name)

    def _on_overlay_edit_mode_change(self, editing: bool) -> None:
        self.controller.set_overlay_editing(editing)
        if not editing:
            self.controller.mirror.focus_window()

    def _on_close_button(self) -> None:
        if self.config_obj.minimize_to_tray_on_close:
            self.controller.set_direct_box_focused(False)
            self.withdraw()
            self._append_log(
                f"Aplicativo minimizado na bandeja do sistema (use {self.config_obj.hotkey_label()} a qualquer momento)."
            )
        else:
            self._quit_app()

    def _show_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def _quit_app(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        try:
            self.game_overlay.destroy()
        except Exception:
            pass
        try:
            self.hud.destroy()
        except Exception:
            pass
        try:
            self.tray.stop()
        except Exception:
            pass
        try:
            self.controller.stop()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Fila Thread-Safe + Loop de Sincronia do Espelhamento e Overlay (25 Hz)
    # ------------------------------------------------------------------
    def _enqueue_state(self, state: AppStateSnapshot) -> None:
        if not self._quitting:
            self._ui_queue.put(("STATE", state))

    def _enqueue_log(self, message: str) -> None:
        if not self._quitting:
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            self._ui_queue.put(("LOG", f"[{ts}] {message}"))

    def _drain_ui_queue(self) -> None:
        if self._quitting:
            return

        latest_state: Optional[AppStateSnapshot] = None
        logs: list[str] = []
        show_window = False
        should_quit = False

        while True:
            try:
                kind, payload = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "STATE":
                latest_state = payload  # type: ignore[assignment]
            elif kind == "LOG":
                logs.append(str(payload))
            elif kind == "SHOW_WINDOW":
                show_window = True
            elif kind == "QUIT":
                should_quit = True

        if should_quit:
            self._quit_app()
            return

        if show_window:
            self._show_window()

        for line in logs:
            self._append_log(line)

        if latest_state is not None:
            self._apply_state(latest_state)

        self._tick_mirror_and_overlay()

        if not self._quitting:
            self.after(40, self._drain_ui_queue)

    def _tick_mirror_and_overlay(self) -> None:
        """Sincroniza foco da janela espelhada e posição/animação do overlay de jogo."""
        mirror = self.controller.mirror
        if not mirror.is_running:
            self._pending_edit_after_mirror = False
            if self.game_overlay.edit_mode:
                self.game_overlay.exit_edit_mode()
            self.game_overlay.hide()
            self.controller.set_mirror_window_focused(False)
            return

        video_rect = mirror.get_video_rect()
        if self._pending_edit_after_mirror and video_rect is not None:
            self._pending_edit_after_mirror = False
            mirror.focus_window()
            self.game_overlay.enter_edit_mode(self.controller.get_active_profile())

        is_fg = mirror.is_foreground()
        self.controller.set_mirror_window_focused(is_fg)

        active_vks, joy_vec = self.controller.get_keymapper_visual_state()
        self.game_overlay.update(
            video_rect=video_rect,
            mirror_is_foreground=is_fg,
            profile=self.controller.get_active_profile(),
            gaming_mode=self.config_obj.gaming_mode,
            show_overlay=self.config_obj.show_keymapper_overlay,
            active_vks=active_vks,
            joy_vec=joy_vec,
        )

    def _append_log(self, line: str) -> None:
        try:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        except Exception:
            pass

    def _clear_logs(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _apply_state(self, state: AppStateSnapshot) -> None:
        self._current_state = state

        self.tray.update(state)
        self.hud.update(state, enabled=self.config_obj.show_hud)

        connected = state.status == ConnectionStatus.CONNECTED

        # 1. Cabeçalho + Status USB
        if state.status == ConnectionStatus.WAITING_USB:
            self.status_dot.configure(text_color="#64748B")
            self.status_title.configure(text="Aguardando celular Android via USB...")
            self.status_subtitle.configure(
                text="Plugue o cabo USB no notebook com a Depuração USB ativada."
            )
            self.mode_badge.configure(
                text="DESCONECTADO", fg_color=SURFACE_BG, text_color="#94A3B8"
            )
            self._show_guide(
                "Primeira vez conectando? Ative a Depuração USB no Android:",
                (
                    "• Samsung Galaxy: Configurações → Sobre o telefone → Informações do software → "
                    "toque 7x em 'Número de compilação' → volte e abra 'Opções do desenvolvedor' (final da lista) → ative 'Depuração USB'.\n"
                    "• Outras marcas: Configurações → Sobre o telefone → 7x em 'Número da versão' → Opções do desenvolvedor → 'Depuração USB'.\n"
                    "• Atenção: NÃO use 'Configurações do desenvolvedor' dentro do TalkBack (Acessibilidade)!"
                ),
                border="#1D4ED8",
                bg="#172554",
            )
        elif state.status == ConnectionStatus.UNAUTHORIZED:
            self.status_dot.configure(text_color=ACCENT_AMBER)
            self.status_title.configure(text="Autorização pendente no celular!")
            self.status_subtitle.configure(
                text="Olhe a tela do celular e toque em 'Permitir depuração USB' (marque Sempre permitir)."
            )
            self.mode_badge.configure(
                text="AUTORIZAR NO CELULAR", fg_color="#78350F", text_color="#FEF08A"
            )
            self._show_guide(
                "Celular encontrado! Falta apenas autorizar na tela:",
                (
                    "Desbloqueie seu celular agora e toque em 'PERMITIR' no aviso 'Permitir depuração USB?'.\n"
                    "Dica: marque 'Sempre permitir a partir deste computador' para conectar automaticamente nas próximas vezes."
                ),
                border=ACCENT_AMBER,
                bg="#451A03",
            )
        elif state.status == ConnectionStatus.CONNECTING:
            dev_name = state.device.display_name if state.device else "Android"
            self.status_dot.configure(text_color="#38BDF8")
            self.status_title.configure(text=f"Conectando a {dev_name}...")
            self.status_subtitle.configure(
                text="Inicializando teclado virtual USB de baixa latência..."
            )
            self.mode_badge.configure(
                text="CONECTANDO...", fg_color="#0C4A6E", text_color="#BAE6FD"
            )
            self._hide_guide()
        elif state.status == ConnectionStatus.CONNECTED:
            dev_name = state.device.display_name if state.device else "Android"
            self.status_dot.configure(text_color=ACCENT_GREEN_BRIGHT)
            self.status_title.configure(text=f"Conectado: {dev_name}")
            if state.fallback_notice:
                self.status_subtitle.configure(text=state.fallback_notice)
            elif state.gaming_mode:
                self.status_subtitle.configure(
                    text=f"Modo JOGO ativo ({state.active_profile_name}) • Use {state.mode_switch_short or 'F8'} para alternar p/ chat"
                )
            elif state.active_mode == "uhid":
                self.status_subtitle.configure(
                    text="Teclado físico USB (UHID) pronto • ABNT2, Ctrl+C/V e jogos nativos"
                )
            else:
                self.status_subtitle.configure(
                    text="Modo Compatibilidade (Layout do Windows) pronto • Acentos diretos"
                )

            if state.gaming_mode:
                self.mode_badge.configure(
                    text="MODO JOGO (WASD)", fg_color="#4C1D95", text_color="#DDD6FE"
                )
            elif state.active_mode == "uhid":
                self.mode_badge.configure(
                    text="UHID FÍSICO (USB)", fg_color="#064E3B", text_color="#6EE7B7"
                )
            else:
                self.mode_badge.configure(
                    text="MODO COMPATIBILIDADE", fg_color="#064E3B", text_color="#6EE7B7"
                )
            self._hide_guide()
        else:
            self.status_dot.configure(text_color=ACCENT_RED)
            self.status_title.configure(text="Atenção na conexão USB")
            self.status_subtitle.configure(
                text=state.error_message or "Verifique o cabo USB e clique em Reconectar."
            )
            self.mode_badge.configure(
                text="ERRO USB", fg_color="#7F1D1D", text_color="#FECACA"
            )
            self._show_guide(
                "Não foi possível manter a conexão USB:",
                "Tente desconectar e reconectar o cabo USB, ou clique no botão 'Reconectar' acima.",
                border=ACCENT_RED,
                bg="#450A0A",
            )

        # 2. Hero Card
        if state.is_capturing:
            border_c = "#A78BFA" if state.gaming_mode else ACCENT_GREEN_BRIGHT
            bg_c = "#1E1038" if state.gaming_mode else "#052E23"
            self.hero_card.configure(border_color=border_c, fg_color=bg_c)
            if state.global_capture:
                src = "GLOBAL"
            elif state.mirror_focused:
                src = "JANELA DO JOGO"
            else:
                src = "ÁREA DIRETA"
            kind_txt = "JOGANDO (WASD → TOQUE)" if state.gaming_mode else "DIGITANDO NO CELULAR"
            self.target_label.configure(
                text=f"● {kind_txt} ({src})",
                text_color="#C4B5FD" if state.gaming_mode else "#34D399",
            )
            self.toggle_btn.configure(
                text=f"Voltar p/ Notebook  ({state.hotkey_label})",
                fg_color=ACCENT_GREEN,
                hover_color=ACCENT_GREEN_HOVER,
                state="normal",
            )
        elif connected:
            self.hero_card.configure(border_color=CARD_BORDER, fg_color=CARD_BG)
            self.target_label.configure(
                text="DESTINO ATUAL: NOTEBOOK (pronto para jogar/digitar)",
                text_color="#93C5FD",
            )
            self.toggle_btn.configure(
                text=f"Ativar Teclado  ({state.hotkey_label})",
                fg_color=ACCENT_BLUE,
                hover_color=ACCENT_BLUE_HOVER,
                state="normal",
            )
        else:
            self.hero_card.configure(border_color=CARD_BORDER, fg_color=CARD_BG)
            self.target_label.configure(
                text="DESTINO ATUAL: NOTEBOOK",
                text_color=TEXT_SECONDARY,
            )
            self.toggle_btn.configure(
                text=f"Conecte o USB  ({state.hotkey_label})",
                fg_color=SURFACE_BG,
                hover_color=SURFACE_BG,
                state="disabled",
            )

        # Botões de Espelhamento (Controle + Tela & Jogos)
        if not connected:
            self.quick_mirror_btn.configure(
                text="Espelhar Tela do Jogo",
                fg_color=SURFACE_BG,
                hover_color=SURFACE_BG,
                state="disabled",
            )
            self.mirror_main_btn.configure(
                text="Conecte o celular USB para espelhar a tela",
                fg_color=SURFACE_BG,
                hover_color=SURFACE_BG,
                state="disabled",
            )
            self.focus_mirror_btn.configure(state="disabled")
            self.edit_overlay_btn.configure(state="disabled")
            self.mirror_status_pill.configure(
                text="DESCONECTADO", fg_color=SURFACE_BG, text_color="#64748B"
            )
        elif state.mirror_running:
            audio_tag = "VÍDEO + ÁUDIO" if state.mirror_audio_active else "SOMENTE VÍDEO"
            self.quick_mirror_btn.configure(
                text="Fechar Tela do Jogo",
                fg_color="#991B1B",
                hover_color=ACCENT_RED,
                state="normal",
            )
            self.mirror_main_btn.configure(
                text=f"Fechar Espelhamento ({audio_tag})",
                fg_color="#991B1B",
                hover_color=ACCENT_RED,
                state="normal",
            )
            self.focus_mirror_btn.configure(state="normal")
            self.edit_overlay_btn.configure(
                state="normal",
                text=(
                    "Concluir Edição dos Controles"
                    if state.overlay_editing
                    else "Editar Controles Visualmente na Tela do Jogo (Arrastar e Soltar)"
                ),
                fg_color=ACCENT_GREEN if state.overlay_editing else ACCENT_BLUE,
            )
            self.mirror_status_pill.configure(
                text=f"AO VIVO • {audio_tag}", fg_color="#064E3B", text_color="#6EE7B7"
            )
        else:
            audio_hint = " + Áudio" if self.config_obj.mirror_audio else ""
            self.quick_mirror_btn.configure(
                text="Espelhar Tela do Jogo",
                fg_color=ACCENT_PURPLE,
                hover_color=ACCENT_PURPLE_HOVER,
                state="normal",
            )
            self.mirror_main_btn.configure(
                text=f"Abrir Tela do Jogo ({self.config_obj.mirror_max_fps} FPS{audio_hint})",
                fg_color=ACCENT_PURPLE,
                hover_color=ACCENT_PURPLE_HOVER,
                state="normal",
            )
            self.focus_mirror_btn.configure(state="disabled")
            self.edit_overlay_btn.configure(
                state="normal",
                text="Abrir Jogo e Editar Controles na Tela",
                fg_color=ACCENT_BLUE,
            )
            self.mirror_status_pill.configure(
                text="PRONTO", fg_color="#1E3A8A", text_color="#BFDBFE"
            )

        # Sincroniza segmented button Modo Jogo <-> Nativo (caso alterado via F8 ou bandeja)
        wanted_seg = SEG_MODE_GAMING if state.gaming_mode else SEG_MODE_NATIVE
        if self.gaming_seg_var.get() != wanted_seg:
            self.gaming_seg_var.set(wanted_seg)

        if self.profile_var.get() != state.active_profile_name:
            self.profile_var.set(state.active_profile_name)

        self.gaming_mode_hint.configure(
            text=(
                f"Pressione {state.mode_switch_short or 'F8'} durante a partida para alternar na hora "
                "entre Modo Jogo (WASD → toque) e Chat/Digitação normal!"
            )
        )

        # Caps Lock badge
        if state.caps_lock_led and connected and not state.gaming_mode:
            self.caps_badge.pack(side="right")
        else:
            self.caps_badge.pack_forget()

        last = state.last_key if state.last_key else "—"
        self.last_key_label.configure(text=f"Último comando enviado: {last}")
        self.keys_count_label.configure(text=f"Comandos enviados: {state.keys_sent}")

        # 3. Área de Digitação Direta
        if state.direct_box_focused and connected:
            self.direct_card.configure(border_color=ACCENT_GREEN_BRIGHT, fg_color="#064E3B")
            self.direct_focus_target.configure(bg="#064E3B")
            self.direct_title.configure(
                bg="#064E3B",
                fg="#ECFDF5",
                text="● Área Direta ATIVA — Pode digitar ou jogar agora!",
            )
            self.direct_hint.configure(
                bg="#064E3B",
                fg="#A7F3D0",
                text="Clique fora ou pressione Alt+Tab para devolver o teclado ao notebook.",
            )
        elif connected:
            self.direct_card.configure(border_color="#334155", fg_color="#0F172A")
            self.direct_focus_target.configure(bg="#0F172A")
            self.direct_title.configure(
                bg="#0F172A",
                fg=TEXT_PRIMARY,
                text="Área de Digitação Direta (Modo Janela)",
            )
            self.direct_hint.configure(
                bg="#0F172A",
                fg=TEXT_SECONDARY,
                text="Clique AQUI para enviar o teclado ao celular (ou clique direto na janela espelhada do jogo).",
            )
        else:
            self.direct_card.configure(border_color="#1E293B", fg_color="#0B1221")
            self.direct_focus_target.configure(bg="#0B1221")
            self.direct_title.configure(
                bg="#0B1221",
                fg="#64748B",
                text="Área de Digitação Direta (Aguardando USB)",
            )
            self.direct_hint.configure(
                bg="#0B1221",
                fg="#475569",
                text="Conecte o celular Android via USB para habilitar.",
            )

        btn_state = "normal" if connected else "disabled"
        for btn in self._action_buttons:
            btn.configure(state=btn_state)

    def _show_guide(self, title: str, body: str, border: str, bg: str) -> None:
        self.guide_card.configure(border_color=border, fg_color=bg)
        self.guide_title.configure(text=title)
        self.guide_body.configure(text=body)
        if not self.guide_card.winfo_ismapped():
            self.guide_card.pack(fill="x", pady=(0, 6))

    def _hide_guide(self) -> None:
        if self.guide_card.winfo_ismapped():
            self.guide_card.pack_forget()
