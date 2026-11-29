"""Motor Multi-Touch Keymapper (WASD -> Analógico Virtual + Teclas -> Botões na Tela) e Perfis."""

from __future__ import annotations

import json
import math
import threading
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .paths import DATA_DIR
from .hid_keymap import (
    VK_DOWN,
    VK_LEFT,
    VK_LSHIFT,
    VK_RIGHT,
    VK_RSHIFT,
    VK_SPACE,
    VK_UP,
    friendly_key_name,
)
from .scrcpy_protocol import (
    AMOTION_EVENT_ACTION_DOWN,
    AMOTION_EVENT_ACTION_MOVE,
    AMOTION_EVENT_ACTION_UP,
)

PROFILES_PATH = DATA_DIR / "game_profiles.json"

JOYSTICK_POINTER_ID = 100
BUTTON_POINTER_BASE = 200


@dataclass
class JoystickBinding:
    """Configuração do analógico virtual (WASD) em coordenadas normalizadas [0..1]."""

    enabled: bool = True
    x: float = 0.16
    y: float = 0.74
    radius: float = 0.11  # Fração de min(screen_w, screen_h)
    up_vk: int = ord("W")
    down_vk: int = ord("S")
    left_vk: int = ord("A")
    right_vk: int = ord("D")

    def direction_vks(self) -> Set[int]:
        return {self.up_vk, self.down_vk, self.left_vk, self.right_vk}


@dataclass
class TouchButtonBinding:
    """Botão de toque mapeado para uma tecla do teclado."""

    id: str
    vk_code: int
    label: str
    x: float
    y: float


@dataclass
class GameProfile:
    """Perfil completo de controles de toque para um jogo."""

    name: str
    joystick: JoystickBinding = field(default_factory=JoystickBinding)
    buttons: List[TouchButtonBinding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "joystick": asdict(self.joystick),
            "buttons": [asdict(b) for b in self.buttons],
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "GameProfile":
        joy_raw = raw.get("joystick") or {}
        joy = JoystickBinding(
            enabled=bool(joy_raw.get("enabled", True)),
            x=float(joy_raw.get("x", 0.16)),
            y=float(joy_raw.get("y", 0.74)),
            radius=max(0.04, min(0.28, float(joy_raw.get("radius", 0.11)))),
            up_vk=int(joy_raw.get("up_vk", ord("W"))),
            down_vk=int(joy_raw.get("down_vk", ord("S"))),
            left_vk=int(joy_raw.get("left_vk", ord("A"))),
            right_vk=int(joy_raw.get("right_vk", ord("D"))),
        )
        btns: List[TouchButtonBinding] = []
        for b in raw.get("buttons") or []:
            try:
                btns.append(
                    TouchButtonBinding(
                        id=str(b.get("id") or uuid.uuid4().hex[:8]),
                        vk_code=int(b["vk_code"]),
                        label=str(b.get("label") or key_label_from_vk(int(b["vk_code"]))),
                        x=max(0.01, min(0.99, float(b["x"]))),
                        y=max(0.01, min(0.99, float(b["y"]))),
                    )
                )
            except Exception:
                continue
        return cls(name=str(raw.get("name") or "Perfil"), joystick=joy, buttons=btns)


def key_label_from_vk(vk_code: int) -> str:
    """Retorna rótulo curto e legível para exibir dentro do círculo do botão na tela."""
    special = {
        VK_SPACE: "ESPAÇO",
        VK_LSHIFT: "SHIFT",
        VK_RSHIFT: "SHIFT",
        VK_UP: "↑",
        VK_DOWN: "↓",
        VK_LEFT: "←",
        VK_RIGHT: "→",
    }
    if vk_code in special:
        return special[vk_code]
    return friendly_key_name(vk_code, 0).upper()[:7]


def default_profiles() -> List[GameProfile]:
    """Perfis prontos para começar a jogar imediatamente."""
    return [
        GameProfile(
            name="Padrão — Ação / MOBA",
            joystick=JoystickBinding(enabled=True, x=0.16, y=0.73, radius=0.12),
            buttons=[
                TouchButtonBinding("atk", VK_SPACE, "ESPAÇO", 0.86, 0.78),
                TouchButtonBinding("sk1", ord("Q"), "Q", 0.74, 0.82),
                TouchButtonBinding("sk2", ord("E"), "E", 0.77, 0.64),
                TouchButtonBinding("sk3", ord("R"), "R", 0.87, 0.54),
                TouchButtonBinding("aux", ord("F"), "F", 0.66, 0.84),
            ],
        ),
        GameProfile(
            name="FPS / Battle Royale",
            joystick=JoystickBinding(enabled=True, x=0.16, y=0.72, radius=0.12),
            buttons=[
                TouchButtonBinding("jump", VK_SPACE, "ESPAÇO", 0.91, 0.68),
                TouchButtonBinding("fire", ord("J"), "J", 0.82, 0.74),
                TouchButtonBinding("aim", ord("E"), "E", 0.91, 0.45),
                TouchButtonBinding("reload", ord("R"), "R", 0.75, 0.86),
                TouchButtonBinding("crouch", ord("C"), "C", 0.83, 0.88),
                TouchButtonBinding("prone", ord("Z"), "Z", 0.91, 0.88),
                TouchButtonBinding("use", ord("F"), "F", 0.68, 0.56),
                TouchButtonBinding("sprint", VK_LSHIFT, "SHIFT", 0.16, 0.42),
                TouchButtonBinding("w1", ord("1"), "1", 0.44, 0.88),
                TouchButtonBinding("w2", ord("2"), "2", 0.55, 0.88),
            ],
        ),
        GameProfile(
            name="Plataforma / Corrida",
            joystick=JoystickBinding(enabled=True, x=0.17, y=0.76, radius=0.12),
            buttons=[
                TouchButtonBinding("jump", VK_SPACE, "ESPAÇO", 0.86, 0.76),
                TouchButtonBinding("dash", VK_LSHIFT, "SHIFT", 0.75, 0.80),
                TouchButtonBinding("act", ord("E"), "E", 0.85, 0.58),
            ],
        ),
        GameProfile(
            name="Em Branco (Personalizar)",
            joystick=JoystickBinding(enabled=True, x=0.16, y=0.74, radius=0.11),
            buttons=[],
        ),
    ]


class ProfileStore:
    """Persistência de perfis de jogo em game_profiles.json."""

    def __init__(self, path: Path = PROFILES_PATH) -> None:
        self._path = path
        self._profiles: Dict[str, GameProfile] = {}
        self.load()

    def load(self) -> None:
        self._profiles.clear()
        if self._path.exists():
            try:
                raw_list = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw_list, list):
                    for item in raw_list:
                        if isinstance(item, dict):
                            p = GameProfile.from_dict(item)
                            self._profiles[p.name] = p
            except Exception:
                self._profiles.clear()

        if not self._profiles:
            for p in default_profiles():
                self._profiles[p.name] = p
            self.save()

    def save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = [p.to_dict() for p in self._profiles.values()]
            self._path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    def list_names(self) -> List[str]:
        return list(self._profiles.keys())

    def get(self, name: str) -> GameProfile:
        if name in self._profiles:
            return self._profiles[name]
        first = next(iter(self._profiles.values()))
        return first

    def save_profile(self, profile: GameProfile) -> None:
        self._profiles[profile.name] = profile
        self.save()

    def create_profile(
        self, name: str, clone_from: Optional[str] = None
    ) -> GameProfile:
        clean = name.strip()
        if not clean:
            raise ValueError("Nome do perfil não pode ficar vazio.")
        if clone_from and clone_from in self._profiles:
            base = GameProfile.from_dict(self._profiles[clone_from].to_dict())
            base.name = clean
            prof = base
        else:
            prof = GameProfile(name=clean)
        self._profiles[clean] = prof
        self.save()
        return prof

    def delete_profile(self, name: str) -> bool:
        if len(self._profiles) <= 1 or name not in self._profiles:
            return False
        del self._profiles[name]
        self.save()
        return True


class TouchKeyMapperEngine:
    """Converte eventos de teclado em eventos multi-touch Android (analógico + botões)."""

    def __init__(self, profile: GameProfile) -> None:
        self._lock = threading.RLock()
        self._profile = profile

        # Estado do analógico virtual
        self._joy_held: Set[str] = set()  # subconjunto de {"up", "down", "left", "right"}
        self._joy_active: bool = False
        self._joy_last_pos: Tuple[int, int, int, int] = (0, 0, 1080, 1920)
        self._joy_vector: Tuple[float, float] = (0.0, 0.0)

        # Estado dos botões: vk_code -> (pointer_id, x, y, sw, sh)
        self._active_buttons: Dict[int, Tuple[int, int, int, int, int]] = {}
        self._vk_to_slot: Dict[int, int] = {}
        self._rebuild_slots_locked()

    def _rebuild_slots_locked(self) -> None:
        self._vk_to_slot = {
            b.vk_code: BUTTON_POINTER_BASE + idx
            for idx, b in enumerate(self._profile.buttons)
        }

    @property
    def profile(self) -> GameProfile:
        with self._lock:
            return self._profile

    def set_profile(self, profile: GameProfile, session=None) -> None:
        with self._lock:
            if session is not None:
                self._release_all_locked(session)
            self._profile = profile
            self._rebuild_slots_locked()

    def get_visual_state(self) -> Tuple[Set[int], Tuple[float, float]]:
        """Retorna (teclas ativas, vetor normalizado (dx, dy) do analógico) para o overlay."""
        with self._lock:
            vks = set(self._active_buttons.keys())
            joy = self._profile.joystick
            if "up" in self._joy_held:
                vks.add(joy.up_vk)
            if "down" in self._joy_held:
                vks.add(joy.down_vk)
            if "left" in self._joy_held:
                vks.add(joy.left_vk)
            if "right" in self._joy_held:
                vks.add(joy.right_vk)
            return vks, self._joy_vector

    def _norm_to_px(
        self, nx: float, ny: float, screen_w: int, screen_h: int
    ) -> Tuple[int, int]:
        px = max(0, min(screen_w - 1, int(round(nx * screen_w))))
        py = max(0, min(screen_h - 1, int(round(ny * screen_h))))
        return px, py

    def handle_key(
        self,
        vk_code: int,
        is_down: bool,
        session,
        screen_w: int,
        screen_h: int,
    ) -> bool:
        """Processa uma tecla no modo jogo. Retorna True se a tecla estava mapeada."""
        if screen_w <= 0 or screen_h <= 0:
            return False

        with self._lock:
            joy = self._profile.joystick

            # 1. Analógico Virtual (WASD)
            if joy.enabled:
                dir_name: Optional[str] = None
                if vk_code == joy.up_vk:
                    dir_name = "up"
                elif vk_code == joy.down_vk:
                    dir_name = "down"
                elif vk_code == joy.left_vk:
                    dir_name = "left"
                elif vk_code == joy.right_vk:
                    dir_name = "right"

                if dir_name is not None:
                    self._update_joystick_locked(
                        dir_name, is_down, session, screen_w, screen_h
                    )
                    return True

            # 2. Botões mapeados (suporta Shift esquerdo/direito equivalentes se mapeado)
            target_btn = self._find_button_locked(vk_code)
            if target_btn is None:
                return False

            btn_vk = target_btn.vk_code
            ptr_id = self._vk_to_slot.get(btn_vk, BUTTON_POINTER_BASE)

            if is_down:
                if btn_vk in self._active_buttons:
                    # Ignora auto-repeat do Windows enquanto botão já está pressionado
                    return True
                px, py = self._norm_to_px(target_btn.x, target_btn.y, screen_w, screen_h)
                self._active_buttons[btn_vk] = (ptr_id, px, py, screen_w, screen_h)
                session.send_touch_event(
                    AMOTION_EVENT_ACTION_DOWN,
                    ptr_id,
                    px,
                    py,
                    screen_w,
                    screen_h,
                    pressure=1.0,
                )
            else:
                active = self._active_buttons.pop(btn_vk, None)
                if active is not None:
                    p_id, ax, ay, asw, ash = active
                    session.send_touch_event(
                        AMOTION_EVENT_ACTION_UP,
                        p_id,
                        ax,
                        ay,
                        asw,
                        ash,
                        pressure=0.0,
                    )
            return True

    def _find_button_locked(self, vk_code: int) -> Optional[TouchButtonBinding]:
        for btn in self._profile.buttons:
            if btn.vk_code == vk_code:
                return btn
            if btn.vk_code in (VK_LSHIFT, VK_RSHIFT) and vk_code in (
                VK_LSHIFT,
                VK_RSHIFT,
            ):
                return btn
        return None

    def _update_joystick_locked(
        self,
        direction: str,
        is_down: bool,
        session,
        screen_w: int,
        screen_h: int,
    ) -> None:
        if is_down:
            if direction in self._joy_held:
                return
            self._joy_held.add(direction)
        else:
            if direction not in self._joy_held:
                return
            self._joy_held.discard(direction)

        dx = (1.0 if "right" in self._joy_held else 0.0) - (
            1.0 if "left" in self._joy_held else 0.0
        )
        dy = (1.0 if "down" in self._joy_held else 0.0) - (
            1.0 if "up" in self._joy_held else 0.0
        )

        # Se todas as teclas soltas (ou opostas canceladas sem movimento)
        if not self._joy_held:
            self._joy_vector = (0.0, 0.0)
            if self._joy_active:
                lx, ly, lsw, lsh = self._joy_last_pos
                session.send_touch_event(
                    AMOTION_EVENT_ACTION_UP,
                    JOYSTICK_POINTER_ID,
                    lx,
                    ly,
                    lsw,
                    lsh,
                    pressure=0.0,
                )
                self._joy_active = False
            return

        mag = math.hypot(dx, dy)
        if mag > 0:
            ndx, ndy = dx / mag, dy / mag
        else:
            ndx, ndy = 0.0, 0.0

        self._joy_vector = (ndx, ndy)
        joy = self._profile.joystick
        cx, cy = self._norm_to_px(joy.x, joy.y, screen_w, screen_h)
        radius_px = max(12.0, joy.radius * min(screen_w, screen_h))
        tx = max(0, min(screen_w - 1, int(round(cx + ndx * radius_px))))
        ty = max(0, min(screen_h - 1, int(round(cy + ndy * radius_px))))

        if not self._joy_active:
            # Ancora no centro e arrasta suavemente para a borda (compatível com joysticks fixos e flutuantes!)
            session.send_touch_event(
                AMOTION_EVENT_ACTION_DOWN,
                JOYSTICK_POINTER_ID,
                cx,
                cy,
                screen_w,
                screen_h,
                pressure=1.0,
            )
            if (tx, ty) != (cx, cy):
                session.send_delay(0.008)
                session.send_touch_event(
                    AMOTION_EVENT_ACTION_MOVE,
                    JOYSTICK_POINTER_ID,
                    tx,
                    ty,
                    screen_w,
                    screen_h,
                    pressure=1.0,
                )
            self._joy_active = True
            self._joy_last_pos = (tx, ty, screen_w, screen_h)
        else:
            session.send_touch_event(
                AMOTION_EVENT_ACTION_MOVE,
                JOYSTICK_POINTER_ID,
                tx,
                ty,
                screen_w,
                screen_h,
                pressure=1.0,
            )
            self._joy_last_pos = (tx, ty, screen_w, screen_h)

    def release_all(self, session=None) -> None:
        """Solta todos os toques ativos (analógico + botões) com segurança."""
        with self._lock:
            self._release_all_locked(session)

    def _release_all_locked(self, session) -> None:
        if self._joy_active and session is not None:
            lx, ly, lsw, lsh = self._joy_last_pos
            try:
                session.send_touch_event(
                    AMOTION_EVENT_ACTION_UP,
                    JOYSTICK_POINTER_ID,
                    lx,
                    ly,
                    lsw,
                    lsh,
                    pressure=0.0,
                )
            except Exception:
                pass
        self._joy_held.clear()
        self._joy_active = False
        self._joy_vector = (0.0, 0.0)

        for _vk, (p_id, ax, ay, asw, ash) in list(self._active_buttons.items()):
            if session is not None:
                try:
                    session.send_touch_event(
                        AMOTION_EVENT_ACTION_UP,
                        p_id,
                        ax,
                        ay,
                        asw,
                        ash,
                        pressure=0.0,
                    )
                except Exception:
                    pass
        self._active_buttons.clear()
