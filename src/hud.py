"""Barra flutuante (HUD) discreta no topo da tela quando o teclado está ativo no celular."""

from __future__ import annotations

import ctypes
import tkinter as tk
from typing import Callable, Optional

from .controller import AppStateSnapshot

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008


class FloatingHudPill:
    """Indicador flutuante sempre no topo que não rouba foco do Windows."""

    def __init__(
        self,
        root: tk.Misc,
        on_release_click: Callable[[], None],
    ) -> None:
        self._root = root
        self._on_release_click = on_release_click
        self._win: Optional[tk.Toplevel] = None
        self._label: Optional[tk.Label] = None
        self._visible = False
        self._style_applied = False

    def _ensure_window(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            return

        win = tk.Toplevel(self._root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.94)
        except Exception:
            pass
        win.configure(bg="#065F46")

        frame = tk.Frame(
            win,
            bg="#064E3B",
            highlightbackground="#10B981",
            highlightthickness=2,
            padx=14,
            pady=6,
        )
        frame.pack(fill="both", expand=True)

        dot = tk.Label(
            frame,
            text="●",
            fg="#34D399",
            bg="#064E3B",
            font=("Segoe UI", 11, "bold"),
        )
        dot.pack(side="left", padx=(0, 6))

        label = tk.Label(
            frame,
            text="DIGITANDO NO CELULAR",
            fg="#ECFDF5",
            bg="#064E3B",
            font=("Segoe UI", 10, "bold"),
        )
        label.pack(side="left", padx=(0, 12))

        btn = tk.Button(
            frame,
            text="Voltar p/ PC",
            command=self._on_release_click,
            bg="#10B981",
            fg="#022C22",
            activebackground="#34D399",
            activeforeground="#022C22",
            relief="flat",
            bd=0,
            padx=10,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        )
        btn.pack(side="left")

        self._win = win
        self._label = label
        self._style_applied = False

    def _apply_noactivate_style(self) -> None:
        if self._style_applied or self._win is None:
            return
        try:
            hwnd = self._win.winfo_id()
            user32 = ctypes.windll.user32
            get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
            set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            style = get_long(hwnd, GWL_EXSTYLE)
            set_long(
                hwnd,
                GWL_EXSTYLE,
                style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST,
            )
            self._style_applied = True
        except Exception:
            pass

    def update(self, state: AppStateSnapshot, enabled: bool) -> None:
        should_show = enabled and state.is_capturing
        if not should_show:
            self.hide()
            return

        self._ensure_window()
        assert self._win is not None and self._label is not None

        if state.global_capture:
            exit_hint = f"{state.hotkey_label} p/ voltar"
        elif state.mirror_focused:
            exit_hint = "Alt+Tab p/ PC"
        else:
            exit_hint = "Clique fora p/ voltar"

        switch_txt = ""
        if state.mode_switch_short:
            if state.gaming_mode:
                switch_txt = f"  •  {state.mode_switch_short}: Chat"
            elif state.mirror_running:
                switch_txt = f"  •  {state.mode_switch_short}: Jogo"

        if state.gaming_mode:
            prefix = f"MODO JOGO ({state.active_profile_name})"
        else:
            dev_short = (
                state.device.model
                if (state.device and state.device.model)
                else "Celular"
            )
            prefix = f"TECLADO NO CELULAR ({dev_short})"

        self._label.configure(
            text=f"{prefix}{switch_txt}  •  {exit_hint}"
        )

        self._win.update_idletasks()
        w = self._win.winfo_reqwidth()
        screen_w = self._win.winfo_screenwidth()
        x = max(0, (screen_w - w) // 2)
        y = 14
        self._win.geometry(f"+{x}+{y}")

        if not self._visible:
            self._win.deiconify()
            self._win.lift()
            self._apply_noactivate_style()
            self._visible = True

    def hide(self) -> None:
        if self._win is not None and self._visible:
            try:
                self._win.withdraw()
            except Exception:
                pass
            self._visible = False

    def destroy(self) -> None:
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None
            self._visible = False
