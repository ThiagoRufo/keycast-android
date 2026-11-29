"""Overlay transparente de controles na tela do jogo + Editor visual Drag-and-Drop."""

from __future__ import annotations

import ctypes
import math
import tkinter as tk
import uuid
from typing import Callable, Optional, Set, Tuple

from .hid_keymap import VK_CONTROL, VK_LCONTROL, VK_LMENU, VK_LSHIFT, VK_MENU, VK_SHIFT
from .keymapper import GameProfile, TouchButtonBinding, key_label_from_vk

TRANSPARENT_KEY = "#010203"

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

_user32 = ctypes.windll.user32
_get_long = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
_set_long = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)


def _normalize_tk_vk(keycode: int) -> int:
    if keycode == VK_SHIFT:
        return VK_LSHIFT
    if keycode == VK_CONTROL:
        return VK_LCONTROL
    if keycode == VK_MENU:
        return VK_LMENU
    return keycode


class GameKeymapperOverlay:
    """Overlay flutuante alinhado pixel-a-pixel com a janela do jogo (scrcpy.exe)."""

    def __init__(
        self,
        root: tk.Misc,
        on_profile_saved: Callable[[GameProfile], None],
        on_edit_mode_change: Callable[[bool], None],
    ) -> None:
        self._root = root
        self._on_profile_saved = on_profile_saved
        self._on_edit_mode_change = on_edit_mode_change

        self._win: Optional[tk.Toplevel] = None
        self._canvas: Optional[tk.Canvas] = None
        self._toolbar: Optional[tk.Frame] = None
        self._status_lbl: Optional[tk.Label] = None
        self._wasd_btn: Optional[tk.Button] = None

        self._visible = False
        self._edit_mode = False
        self._click_through_applied: Optional[bool] = None
        self._last_rect: Optional[Tuple[int, int, int, int]] = None
        self._last_visual_sig: Optional[object] = None

        self._profile: Optional[GameProfile] = None
        self._active_vks: Set[int] = set()
        self._joy_vec: Tuple[float, float] = (0.0, 0.0)

        # Estado do editor interativo
        self._drag_target: Optional[Tuple[str, Optional[str]]] = None  # ("joy", None) | ("btn", id)
        self._selected_btn_id: Optional[str] = None
        self._awaiting_key_for_pos: Optional[Tuple[float, float]] = None
        self._awaiting_rebind_btn_id: Optional[str] = None

    @property
    def edit_mode(self) -> bool:
        return self._edit_mode

    def _ensure_window(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            return

        win = tk.Toplevel(self._root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=TRANSPARENT_KEY)
        try:
            win.attributes("-transparentcolor", TRANSPARENT_KEY)
        except Exception:
            pass

        toolbar = tk.Frame(win, bg="#0F172A", padx=8, pady=5)
        self._toolbar = toolbar

        tk.Label(
            toolbar,
            text="EDITOR DE CONTROLES",
            bg="#0F172A",
            fg="#34D399",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(2, 8))

        def mk_btn(text: str, bg: str, fg: str, cmd) -> tk.Button:
            b = tk.Button(
                toolbar,
                text=text,
                command=cmd,
                bg=bg,
                fg=fg,
                activebackground="#334155",
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                padx=8,
                pady=3,
                cursor="hand2",
                font=("Segoe UI", 8, "bold"),
            )
            b.pack(side="left", padx=2)
            return b

        mk_btn("+ Tecla", "#2563EB", "#FFFFFF", self._start_add_button_center)
        self._wasd_btn = mk_btn("WASD: ON", "#1E293B", "#E2E8F0", self._toggle_wasd)
        mk_btn("Raio -", "#1E293B", "#E2E8F0", lambda: self._adjust_radius(-0.015))
        mk_btn("Raio +", "#1E293B", "#E2E8F0", lambda: self._adjust_radius(0.015))
        mk_btn("Excluir Sel.", "#7F1D1D", "#FECACA", self._delete_selected_button)

        status_lbl = tk.Label(
            toolbar,
            text="Arraste os círculos • Botão direito = adicionar/remover",
            bg="#0F172A",
            fg="#94A3B8",
            font=("Segoe UI", 8),
        )
        status_lbl.pack(side="left", padx=8)
        self._status_lbl = status_lbl

        tk.Button(
            toolbar,
            text="✓ Salvar e Jogar",
            command=self.exit_edit_mode,
            bg="#059669",
            fg="#FFFFFF",
            activebackground="#10B981",
            activeforeground="#022C22",
            relief="flat",
            bd=0,
            padx=10,
            pady=3,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right", padx=(4, 0))

        canvas = tk.Canvas(
            win,
            bg=TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(fill="both", expand=True)

        canvas.bind("<Button-1>", self._on_mouse_down)
        canvas.bind("<B1-Motion>", self._on_mouse_drag)
        canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        canvas.bind("<Double-Button-1>", self._on_double_click)
        canvas.bind("<Button-3>", self._on_right_click)
        win.bind("<KeyPress>", self._on_editor_key_press)

        self._win = win
        self._canvas = canvas
        self._click_through_applied = None

    def _apply_window_style(self, click_through: bool) -> None:
        if self._win is None or self._click_through_applied == click_through:
            return
        try:
            hwnd = self._win.winfo_id()
            style = _get_long(hwnd, GWL_EXSTYLE)
            if click_through:
                new_style = (
                    style
                    | WS_EX_LAYERED
                    | WS_EX_TRANSPARENT
                    | WS_EX_NOACTIVATE
                    | WS_EX_TOOLWINDOW
                    | WS_EX_TOPMOST
                )
                try:
                    self._win.attributes("-transparentcolor", TRANSPARENT_KEY)
                    self._win.attributes("-alpha", 0.88)
                except Exception:
                    pass
                if self._canvas:
                    self._canvas.configure(bg=TRANSPARENT_KEY)
                self._win.configure(bg=TRANSPARENT_KEY)
            else:
                new_style = (
                    (style & ~(WS_EX_TRANSPARENT | WS_EX_NOACTIVATE))
                    | WS_EX_LAYERED
                    | WS_EX_TOOLWINDOW
                    | WS_EX_TOPMOST
                )
                try:
                    self._win.attributes("-transparentcolor", "")
                    self._win.attributes("-alpha", 0.72)
                except Exception:
                    pass
                if self._canvas:
                    self._canvas.configure(bg="#020617")
                self._win.configure(bg="#020617")

            _set_long(hwnd, GWL_EXSTYLE, new_style)
            _user32.SetWindowPos(
                hwnd,
                0,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
            self._click_through_applied = click_through
        except Exception:
            pass

    def enter_edit_mode(self, profile: GameProfile) -> None:
        self._profile = GameProfile.from_dict(profile.to_dict())
        self._edit_mode = True
        self._selected_btn_id = None
        self._awaiting_key_for_pos = None
        self._awaiting_rebind_btn_id = None
        self._click_through_applied = None
        self._last_visual_sig = None

        self._ensure_window()
        if self._toolbar is not None and not self._toolbar.winfo_ismapped():
            self._toolbar.pack(side="top", fill="x", before=self._canvas)
        self._refresh_toolbar_labels()
        self._on_edit_mode_change(True)

    def exit_edit_mode(self) -> None:
        if not self._edit_mode:
            return
        self._edit_mode = False
        self._drag_target = None
        self._awaiting_key_for_pos = None
        self._awaiting_rebind_btn_id = None
        self._click_through_applied = None
        self._last_visual_sig = None

        if self._toolbar is not None and self._toolbar.winfo_ismapped():
            self._toolbar.pack_forget()

        if self._profile is not None:
            self._on_profile_saved(self._profile)

        self._on_edit_mode_change(False)

    def update(
        self,
        video_rect: Optional[Tuple[int, int, int, int]],
        mirror_is_foreground: bool,
        profile: GameProfile,
        gaming_mode: bool,
        show_overlay: bool,
        active_vks: Set[int],
        joy_vec: Tuple[float, float],
    ) -> None:
        """Sincroniza posição, visibilidade e desenho do overlay com a janela do jogo."""
        if not self._edit_mode:
            self._profile = profile

        should_show = video_rect is not None and (
            self._edit_mode
            or (gaming_mode and show_overlay and mirror_is_foreground)
        )

        if not should_show:
            self.hide()
            return

        self._ensure_window()
        assert self._win is not None and self._canvas is not None and video_rect is not None

        self._active_vks = active_vks
        self._joy_vec = joy_vec

        vx, vy, vw, vh = video_rect
        toolbar_h = 34 if self._edit_mode else 0
        win_y = max(0, vy - toolbar_h)
        win_h = vh + toolbar_h
        geom_rect = (vx, win_y, vw, win_h)

        if geom_rect != self._last_rect:
            self._win.geometry(f"{vw}x{win_h}+{vx}+{win_y}")
            self._last_rect = geom_rect
            self._last_visual_sig = None

        if not self._visible:
            self._win.deiconify()
            self._win.lift()
            self._visible = True
            self._click_through_applied = None
            if self._edit_mode:
                self._win.focus_force()

        self._apply_window_style(click_through=not self._edit_mode)

        sig = (
            self._edit_mode,
            vw,
            vh,
            tuple(sorted(active_vks)),
            (round(joy_vec[0], 2), round(joy_vec[1], 2)),
            self._selected_btn_id,
            self._awaiting_key_for_pos,
            self._awaiting_rebind_btn_id,
            self._profile.name if self._profile else "",
            self._profile.joystick.enabled if self._profile else False,
            round(self._profile.joystick.x, 3) if self._profile else 0,
            round(self._profile.joystick.y, 3) if self._profile else 0,
            round(self._profile.joystick.radius, 3) if self._profile else 0,
            tuple(
                (b.id, b.vk_code, b.label, round(b.x, 3), round(b.y, 3))
                for b in (self._profile.buttons if self._profile else [])
            ),
        )
        if sig != self._last_visual_sig:
            self._last_visual_sig = sig
            self._redraw(vw, vh)

    def _redraw(self, w: int, h: int) -> None:
        if self._canvas is None or self._profile is None:
            return
        c = self._canvas
        c.delete("all")

        # 1. Analógico Virtual (WASD)
        joy = self._profile.joystick
        if joy.enabled:
            cx = joy.x * w
            cy = joy.y * h
            rad = max(24.0, joy.radius * min(w, h))
            joy_moving = (abs(self._joy_vec[0]) > 0.01) or (abs(self._joy_vec[1]) > 0.01)

            outline = "#34D399" if joy_moving else ("#60A5FA" if self._edit_mode else "#94A3B8")
            fill = "#064E3B" if joy_moving else ("#1E293B" if self._edit_mode else "")

            c.create_oval(
                cx - rad,
                cy - rad,
                cx + rad,
                cy + rad,
                outline=outline,
                width=3 if joy_moving else 2,
                fill=fill,
            )

            # Marcadores W A S D
            offset = rad * 0.64
            for text, dx, dy, vk in (
                ("W", 0, -offset, joy.up_vk),
                ("S", 0, offset, joy.down_vk),
                ("A", -offset, 0, joy.left_vk),
                ("D", offset, 0, joy.right_vk),
            ):
                active = vk in self._active_vks
                c.create_text(
                    cx + dx,
                    cy + dy,
                    text=text,
                    fill="#34D399" if active else "#E2E8F0",
                    font=("Segoe UI", 10, "bold"),
                )

            # Pino central / direção atual do analógico
            knob_x = cx + self._joy_vec[0] * (rad * 0.58)
            knob_y = cy + self._joy_vec[1] * (rad * 0.58)
            kr = max(10.0, rad * 0.22)
            c.create_oval(
                knob_x - kr,
                knob_y - kr,
                knob_x + kr,
                knob_y + kr,
                fill="#10B981" if joy_moving else "#3B82F6",
                outline="#ECFDF5",
                width=2,
            )

        # 2. Botões mapeados
        btn_r = max(18.0, min(28.0, min(w, h) * 0.042))
        for btn in self._profile.buttons:
            bx = btn.x * w
            by = btn.y * h
            active = btn.vk_code in self._active_vks
            selected = self._edit_mode and (btn.id == self._selected_btn_id)
            rebinding = self._edit_mode and (btn.id == self._awaiting_rebind_btn_id)

            if rebinding:
                fill, outline, fg = "#B45309", "#FDE047", "#FEF08A"
            elif active:
                fill, outline, fg = "#059669", "#6EE7B7", "#ECFDF5"
            elif selected:
                fill, outline, fg = "#1D4ED8", "#93C5FD", "#FFFFFF"
            else:
                fill, outline, fg = "#0F172A", "#60A5FA" if self._edit_mode else "#CBD5E1", "#F8FAFC"

            c.create_oval(
                bx - btn_r,
                by - btn_r,
                bx + btn_r,
                by + btn_r,
                fill=fill,
                outline=outline,
                width=3 if (active or selected or rebinding) else 2,
            )
            c.create_text(
                bx,
                by,
                text="?" if rebinding else btn.label,
                fill=fg,
                font=("Segoe UI", 8 if len(btn.label) > 3 else 10, "bold"),
            )

        # 3. Marcador pendente de nova tecla (aguardando usuário pressionar tecla)
        if self._edit_mode and self._awaiting_key_for_pos is not None:
            nx, ny = self._awaiting_key_for_pos
            px, py = nx * w, ny * h
            c.create_oval(
                px - btn_r - 3,
                py - btn_r - 3,
                px + btn_r + 3,
                py + btn_r + 3,
                fill="#92400E",
                outline="#FDE047",
                width=3,
            )
            c.create_text(
                px,
                py,
                text="TECLA?",
                fill="#FEF08A",
                font=("Segoe UI", 8, "bold"),
            )

    # ------------------------------------------------------------------
    # Interação do Editor Visual Drag-and-Drop
    # ------------------------------------------------------------------
    def _canvas_size(self) -> Tuple[int, int]:
        if self._canvas is None:
            return (1, 1)
        return (
            max(1, self._canvas.winfo_width()),
            max(1, self._canvas.winfo_height()),
        )

    def _refresh_toolbar_labels(self) -> None:
        if self._profile is None:
            return
        if self._wasd_btn is not None:
            on = self._profile.joystick.enabled
            self._wasd_btn.configure(
                text="WASD: ON" if on else "WASD: OFF",
                bg="#065F46" if on else "#334155",
            )
        if self._status_lbl is not None:
            if self._awaiting_key_for_pos is not None:
                self._status_lbl.configure(
                    text="Pressione a tecla desejada no teclado (Esc cancela)...",
                    fg="#FDE047",
                )
            elif self._awaiting_rebind_btn_id is not None:
                self._status_lbl.configure(
                    text="Pressione a NOVA tecla para este botão (Esc cancela)...",
                    fg="#FDE047",
                )
            else:
                self._status_lbl.configure(
                    text="Arraste os controles • Botão direito = adicionar/remover • Duplo clique = trocar tecla",
                    fg="#94A3B8",
                )

    def _hit_test(self, px: float, py: float) -> Optional[Tuple[str, Optional[str]]]:
        if self._profile is None:
            return None
        w, h = self._canvas_size()
        btn_r = max(20.0, min(30.0, min(w, h) * 0.048))

        # Botões têm prioridade sobre o joystick
        for btn in reversed(self._profile.buttons):
            if math.hypot(px - btn.x * w, py - btn.y * h) <= btn_r:
                return ("btn", btn.id)

        joy = self._profile.joystick
        if joy.enabled:
            rad = max(24.0, joy.radius * min(w, h))
            if math.hypot(px - joy.x * w, py - joy.y * h) <= rad:
                return ("joy", None)
        return None

    def _on_mouse_down(self, event) -> None:
        if not self._edit_mode or self._profile is None:
            return
        hit = self._hit_test(event.x, event.y)
        self._drag_target = hit
        if hit and hit[0] == "btn":
            self._selected_btn_id = hit[1]
        else:
            self._selected_btn_id = None
        self._last_visual_sig = None

    def _on_mouse_drag(self, event) -> None:
        if not self._edit_mode or self._profile is None or self._drag_target is None:
            return
        w, h = self._canvas_size()
        nx = max(0.03, min(0.97, event.x / w))
        ny = max(0.03, min(0.97, event.y / h))

        kind, target_id = self._drag_target
        if kind == "joy":
            self._profile.joystick.x = nx
            self._profile.joystick.y = ny
        elif kind == "btn" and target_id is not None:
            for btn in self._profile.buttons:
                if btn.id == target_id:
                    btn.x = nx
                    btn.y = ny
                    break
        self._last_visual_sig = None
        self._redraw(w, h)

    def _on_mouse_up(self, _event) -> None:
        self._drag_target = None

    def _on_double_click(self, event) -> None:
        if not self._edit_mode or self._profile is None:
            return
        hit = self._hit_test(event.x, event.y)
        if hit and hit[0] == "btn" and hit[1]:
            self._awaiting_key_for_pos = None
            self._awaiting_rebind_btn_id = hit[1]
            self._selected_btn_id = hit[1]
            self._refresh_toolbar_labels()
            self._last_visual_sig = None

    def _on_right_click(self, event) -> None:
        if not self._edit_mode or self._profile is None:
            return
        hit = self._hit_test(event.x, event.y)
        if hit and hit[0] == "btn" and hit[1]:
            self._profile.buttons = [
                b for b in self._profile.buttons if b.id != hit[1]
            ]
            if self._selected_btn_id == hit[1]:
                self._selected_btn_id = None
            self._awaiting_key_for_pos = None
            self._awaiting_rebind_btn_id = None
            self._refresh_toolbar_labels()
            self._last_visual_sig = None
            return

        w, h = self._canvas_size()
        nx = max(0.04, min(0.96, event.x / w))
        ny = max(0.04, min(0.96, event.y / h))
        self._awaiting_rebind_btn_id = None
        self._awaiting_key_for_pos = (nx, ny)
        self._refresh_toolbar_labels()
        self._last_visual_sig = None

    def _start_add_button_center(self) -> None:
        if not self._edit_mode:
            return
        self._awaiting_rebind_btn_id = None
        self._awaiting_key_for_pos = (0.5, 0.5)
        self._refresh_toolbar_labels()
        self._last_visual_sig = None

    def _toggle_wasd(self) -> None:
        if not self._edit_mode or self._profile is None:
            return
        self._profile.joystick.enabled = not self._profile.joystick.enabled
        self._refresh_toolbar_labels()
        self._last_visual_sig = None

    def _adjust_radius(self, delta: float) -> None:
        if not self._edit_mode or self._profile is None:
            return
        self._profile.joystick.radius = max(
            0.05, min(0.24, self._profile.joystick.radius + delta)
        )
        self._last_visual_sig = None

    def _delete_selected_button(self) -> None:
        if not self._edit_mode or self._profile is None or not self._selected_btn_id:
            return
        self._profile.buttons = [
            b for b in self._profile.buttons if b.id != self._selected_btn_id
        ]
        self._selected_btn_id = None
        self._last_visual_sig = None

    def _on_editor_key_press(self, event) -> None:
        if not self._edit_mode or self._profile is None:
            return
        vk = _normalize_tk_vk(int(event.keycode))

        # Esc cancela seleção de tecla ou sai do editor
        if vk == 0x1B:
            if self._awaiting_key_for_pos or self._awaiting_rebind_btn_id:
                self._awaiting_key_for_pos = None
                self._awaiting_rebind_btn_id = None
                self._refresh_toolbar_labels()
                self._last_visual_sig = None
            else:
                self.exit_edit_mode()
            return

        # Delete remove botão selecionado
        if vk == 0x2E and not self._awaiting_key_for_pos and not self._awaiting_rebind_btn_id:
            self._delete_selected_button()
            return

        if self._awaiting_key_for_pos is not None:
            nx, ny = self._awaiting_key_for_pos
            self._awaiting_key_for_pos = None
            # Substitui caso já exista botão com a mesma tecla
            self._profile.buttons = [b for b in self._profile.buttons if b.vk_code != vk]
            new_btn = TouchButtonBinding(
                id=uuid.uuid4().hex[:8],
                vk_code=vk,
                label=key_label_from_vk(vk),
                x=nx,
                y=ny,
            )
            self._profile.buttons.append(new_btn)
            self._selected_btn_id = new_btn.id
            self._refresh_toolbar_labels()
            self._last_visual_sig = None
            return

        if self._awaiting_rebind_btn_id is not None:
            target_id = self._awaiting_rebind_btn_id
            self._awaiting_rebind_btn_id = None
            self._profile.buttons = [
                b for b in self._profile.buttons if b.id == target_id or b.vk_code != vk
            ]
            for btn in self._profile.buttons:
                if btn.id == target_id:
                    btn.vk_code = vk
                    btn.label = key_label_from_vk(vk)
                    break
            self._refresh_toolbar_labels()
            self._last_visual_sig = None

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
