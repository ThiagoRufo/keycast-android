"""Cliente Python puro para o protocolo de controle do scrcpy-server v5.0.1 (UHID + SDK)."""

from __future__ import annotations

import queue
import random
import socket
import struct
import subprocess
import threading
import time
from typing import Callable, Optional

from . import SCRCPY_SERVER_VERSION
from .adb_manager import run_adb
from .binaries import ADB_EXE, BIN_DIR, subprocess_no_window_kwargs
from .hid_keymap import (
    AKEY_EVENT_ACTION_DOWN,
    AKEY_EVENT_ACTION_UP,
    HID_KEYBOARD_ID,
    HID_KEYBOARD_REPORT_DESC,
)

# Tipos de ControlMessage (PC -> Android) — scrcpy v5.0.1
MSG_INJECT_KEYCODE = 0
MSG_INJECT_TEXT = 1
MSG_INJECT_TOUCH_EVENT = 2
MSG_BACK_OR_SCREEN_ON = 4

# Ações de MotionEvent para toque na tela
AMOTION_EVENT_ACTION_DOWN = 0
AMOTION_EVENT_ACTION_UP = 1
AMOTION_EVENT_ACTION_MOVE = 2
MSG_EXPAND_NOTIFICATION_PANEL = 5
MSG_EXPAND_SETTINGS_PANEL = 6
MSG_COLLAPSE_PANELS = 7
MSG_GET_CLIPBOARD = 8
MSG_SET_CLIPBOARD = 9
MSG_SET_DISPLAY_POWER = 10
MSG_ROTATE_DEVICE = 11
MSG_UHID_CREATE = 12
MSG_UHID_INPUT = 13
MSG_UHID_DESTROY = 14
MSG_OPEN_HARD_KEYBOARD_SETTINGS = 15

# Tipos de DeviceMessage (Android -> PC) — scrcpy v5.0.1
DEV_MSG_CLIPBOARD = 0
DEV_MSG_ACK_CLIPBOARD = 1
DEV_MSG_UHID_OUTPUT = 2

INJECT_TEXT_MAX_BYTES = 300
CLIPBOARD_TEXT_MAX_BYTES = (1 << 18) - 14
REMOTE_SERVER_PATH = "/data/local/tmp/keycast_server.jar"


def truncate_utf8(text: str, max_bytes: int) -> bytes:
    """Trunca uma string UTF-8 sem cortar caracteres multibyte ao meio."""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return raw
    end = max_bytes
    while end > 0 and (raw[end] & 0xC0) == 0x80:
        end -= 1
    return raw[:end]


def encode_inject_keycode(
    action: int,
    keycode: int,
    repeat: int = 0,
    metastate: int = 0,
) -> bytes:
    return struct.pack(
        "!BBiii",
        MSG_INJECT_KEYCODE,
        action & 0xFF,
        keycode,
        repeat,
        metastate,
    )


def encode_inject_text(text: str) -> bytes:
    data = truncate_utf8(text, INJECT_TEXT_MAX_BYTES)
    return struct.pack("!BI", MSG_INJECT_TEXT, len(data)) + data


def encode_inject_touch_event(
    action: int,
    pointer_id: int,
    x: int,
    y: int,
    screen_width: int,
    screen_height: int,
    pressure: float = 1.0,
    action_button: int = 0,
    buttons: int = 0,
) -> bytes:
    """Serializa TYPE_INJECT_TOUCH_EVENT (32 bytes exatos — scrcpy v5.0.1)."""
    clamped_p = max(0.0, min(1.0, pressure))
    pressure_u16 = 0xFFFF if clamped_p >= 1.0 else int(round(clamped_p * 0xFFFF))
    return struct.pack(
        "!BBqiiHHHII",
        MSG_INJECT_TOUCH_EVENT,
        action & 0xFF,
        pointer_id,
        int(x),
        int(y),
        int(screen_width) & 0xFFFF,
        int(screen_height) & 0xFFFF,
        pressure_u16 & 0xFFFF,
        action_button & 0xFFFFFFFF,
        buttons & 0xFFFFFFFF,
    )


def encode_back_or_screen_on(action: int) -> bytes:
    return struct.pack("!BB", MSG_BACK_OR_SCREEN_ON, action & 0xFF)


def encode_set_clipboard(
    text: str,
    paste: bool = False,
    sequence: int = 0,
) -> bytes:
    data = truncate_utf8(text, CLIPBOARD_TEXT_MAX_BYTES)
    return (
        struct.pack(
            "!BQBI",
            MSG_SET_CLIPBOARD,
            sequence & 0xFFFFFFFFFFFFFFFF,
            1 if paste else 0,
            len(data),
        )
        + data
    )


def encode_set_display_power(on: bool) -> bytes:
    return struct.pack("!BB", MSG_SET_DISPLAY_POWER, 1 if on else 0)


def encode_empty_command(msg_type: int) -> bytes:
    return struct.pack("!B", msg_type & 0xFF)


def encode_uhid_create(
    hid_id: int = HID_KEYBOARD_ID,
    vendor_id: int = 0x18D1,
    product_id: int = 0x4EE7,
    name: str = "KeyCast Notebook",
    report_desc: bytes = HID_KEYBOARD_REPORT_DESC,
) -> bytes:
    name_bytes = truncate_utf8(name, 127)
    return (
        struct.pack(
            "!BHHHB",
            MSG_UHID_CREATE,
            hid_id & 0xFFFF,
            vendor_id & 0xFFFF,
            product_id & 0xFFFF,
            len(name_bytes),
        )
        + name_bytes
        + struct.pack("!H", len(report_desc))
        + report_desc
    )


def encode_uhid_input(
    report: bytes,
    hid_id: int = HID_KEYBOARD_ID,
) -> bytes:
    return struct.pack("!BHH", MSG_UHID_INPUT, hid_id & 0xFFFF, len(report)) + report


def encode_uhid_destroy(hid_id: int = HID_KEYBOARD_ID) -> bytes:
    return struct.pack("!BH", MSG_UHID_DESTROY, hid_id & 0xFFFF)


def _find_free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Socket de controle encerrado pelo celular")
        buf.extend(chunk)
    return bytes(buf)


class ScrcpyControlSession:
    """Gerencia uma sessão de controle (sem vídeo/áudio) com scrcpy-server via ADB USB."""

    def __init__(
        self,
        serial: str,
        enable_uhid: bool = True,
        clipboard_autosync: bool = True,
        on_clipboard: Optional[Callable[[str], None]] = None,
        on_uhid_leds: Optional[Callable[[int], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.serial = serial
        self.enable_uhid = enable_uhid
        self.clipboard_autosync = clipboard_autosync
        self._on_clipboard = on_clipboard
        self._on_uhid_leds = on_uhid_leds
        self._on_disconnect = on_disconnect
        self._on_log = on_log

        self._scid = random.randint(1, 0x7FFFFFFF)
        self._socket_name = f"scrcpy_{self._scid:08x}"
        self._local_port: Optional[int] = None
        self._proc: Optional[subprocess.Popen] = None
        self._sock: Optional[socket.socket] = None

        self._closed = threading.Event()
        self._connected = False
        self._uhid_opened = False
        self._uhid_failed_reason: Optional[str] = None
        self._device_name = ""

        self._send_queue: queue.SimpleQueue[Optional[object]] = queue.SimpleQueue()
        self._sender_thread: Optional[threading.Thread] = None
        self._receiver_thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None
        self._close_lock = threading.Lock()
        self._seq_counter = 1

    @property
    def is_connected(self) -> bool:
        return self._connected and not self._closed.is_set()

    @property
    def uhid_active(self) -> bool:
        return self._uhid_opened and self.is_connected

    @property
    def uhid_failed_reason(self) -> Optional[str]:
        return self._uhid_failed_reason

    @property
    def device_name(self) -> str:
        return self._device_name

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def start(self, connect_timeout: float = 8.0) -> None:
        """Envia scrcpy-server ao celular, cria túnel ADB e estabelece sessão de controle."""
        self._log(f"Iniciando ponte de controle USB no dispositivo {self.serial}...")

        # 1. Push usando caminho relativo dentro de bin/ (evita problemas com acentos no caminho Windows)
        push_res = run_adb(
            ["push", "scrcpy-server", REMOTE_SERVER_PATH],
            serial=self.serial,
            timeout=15.0,
            cwd=str(BIN_DIR),
        )
        if push_res.returncode != 0:
            err = (push_res.stderr or push_res.stdout or "").strip()
            raise RuntimeError(f"Falha ao enviar agente ao celular: {err}")

        # 2. Forward TCP local -> socket abstrato do scrcpy-server
        self._local_port = _find_free_local_port()
        fwd_res = run_adb(
            [
                "forward",
                f"tcp:{self._local_port}",
                f"localabstract:{self._socket_name}",
            ],
            serial=self.serial,
            timeout=10.0,
        )
        if fwd_res.returncode != 0:
            err = (fwd_res.stderr or fwd_res.stdout or "").strip()
            raise RuntimeError(f"Falha ao criar túnel USB ADB: {err}")

        # 3. Inicia o processo servidor no Android (apenas controle, sem vídeo/áudio)
        server_cmd = (
            f"CLASSPATH={REMOTE_SERVER_PATH} "
            f"app_process / com.genymobile.scrcpy.Server "
            f"{SCRCPY_SERVER_VERSION} "
            f"scid={self._scid:08x} "
            f"log_level=info "
            f"video=false "
            f"audio=false "
            f"control=true "
            f"tunnel_forward=true "
            f"send_device_meta=true "
            f"send_dummy_byte=true "
            f"clipboard_autosync={'true' if self.clipboard_autosync else 'false'} "
            f"power_on=false "
            f"cleanup=true"
        )
        self._proc = subprocess.Popen(
            [str(ADB_EXE), "-s", self.serial, "shell", server_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(BIN_DIR),
            **subprocess_no_window_kwargs(),
        )

        self._stderr_thread = threading.Thread(
            target=self._read_server_output,
            name="ScrcpyServerLog",
            daemon=True,
        )
        self._stderr_thread.start()

        # 4. Conecta no túnel aguardando o dummy byte de confirmação
        deadline = time.monotonic() + connect_timeout
        sock: Optional[socket.socket] = None
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline and not self._closed.is_set():
            if self._proc.poll() is not None:
                raise RuntimeError(
                    f"Agente no celular encerrou inesperadamente (código {self._proc.returncode})."
                )
            try:
                candidate = socket.create_connection(
                    ("127.0.0.1", self._local_port), timeout=1.0
                )
                candidate.settimeout(2.0)
                dummy = candidate.recv(1)
                if len(dummy) == 1:
                    sock = candidate
                    break
                candidate.close()
            except Exception as exc:
                last_err = exc
            time.sleep(0.08)

        if sock is None:
            self.close()
            raise RuntimeError(
                f"Tempo esgotado ao conectar no celular via USB ({last_err or 'sem resposta'})."
            )

        try:
            sock.settimeout(3.0)
            meta_raw = _recv_exact(sock, 64)
            self._device_name = meta_raw.split(b"\x00", 1)[0].decode(
                "utf-8", errors="replace"
            )
            sock.settimeout(None)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception as exc:
            try:
                sock.close()
            except Exception:
                pass
            self.close()
            raise RuntimeError(f"Falha no handshake de controle USB: {exc}") from exc

        self._sock = sock
        self._connected = True

        # 5. Threads de envio (não-bloqueante) e recebimento (clipboard/LEDs)
        self._sender_thread = threading.Thread(
            target=self._sender_loop,
            name="ScrcpySender",
            daemon=True,
        )
        self._receiver_thread = threading.Thread(
            target=self._receiver_loop,
            name="ScrcpyReceiver",
            daemon=True,
        )
        self._sender_thread.start()
        self._receiver_thread.start()

        # 6. Cria o dispositivo de teclado físico virtual via /dev/uhid (se habilitado)
        if self.enable_uhid:
            self._send_raw(encode_uhid_create())
            self._uhid_opened = True
            self._log("Teclado físico virtual USB (UHID / ABNT2) registrado no celular.")
        else:
            self._log("Sessão iniciada em modo Compatibilidade (SDK / Texto).")

    def _read_server_output(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                text = line.strip()
                if not text:
                    continue
                lower = text.lower()
                if "uhid" in lower and (
                    "error" in lower
                    or "eacces" in lower
                    or "enoent" in lower
                    or "permission" in lower
                    or "errno" in lower
                ):
                    self._uhid_failed_reason = text
                if "error" in lower or "exception" in lower:
                    self._log(f"[Android] {text}")
        except Exception:
            pass

    def _sender_loop(self) -> None:
        while not self._closed.is_set():
            try:
                item = self._send_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            if isinstance(item, float):
                time.sleep(item)
                continue
            sock = self._sock
            if sock is None:
                break
            try:
                sock.sendall(item)  # type: ignore[arg-type]
            except Exception as exc:
                self._handle_disconnect(f"Erro ao enviar comando: {exc}")
                break

    def _receiver_loop(self) -> None:
        sock = self._sock
        if sock is None:
            return
        try:
            while not self._closed.is_set():
                msg_type = _recv_exact(sock, 1)[0]
                if msg_type == DEV_MSG_CLIPBOARD:
                    length = struct.unpack("!I", _recv_exact(sock, 4))[0]
                    raw_text = _recv_exact(sock, length) if length > 0 else b""
                    if self._on_clipboard:
                        self._on_clipboard(
                            raw_text.decode("utf-8", errors="replace")
                        )
                elif msg_type == DEV_MSG_ACK_CLIPBOARD:
                    _recv_exact(sock, 8)
                elif msg_type == DEV_MSG_UHID_OUTPUT:
                    _hid_id, length = struct.unpack("!HH", _recv_exact(sock, 4))
                    data = _recv_exact(sock, length) if length > 0 else b""
                    if data and self._on_uhid_leds:
                        self._on_uhid_leds(data[0])
                else:
                    raise ConnectionError(f"Tipo de mensagem desconhecido: {msg_type}")
        except Exception as exc:
            if not self._closed.is_set():
                self._handle_disconnect(str(exc))

    def _handle_disconnect(self, reason: str) -> None:
        was_connected = self._connected
        self.close()
        if was_connected and self._on_disconnect:
            self._on_disconnect(reason)

    def _send_raw(self, packet: bytes) -> None:
        if not self._connected or self._closed.is_set():
            return
        self._send_queue.put(packet)

    # --- API pública de comandos de teclado e dispositivo ---

    def send_uhid_report(self, report: bytes) -> None:
        if self._uhid_opened:
            self._send_raw(encode_uhid_input(report))

    def send_keycode(
        self,
        action: int,
        keycode: int,
        repeat: int = 0,
        metastate: int = 0,
    ) -> None:
        self._send_raw(encode_inject_keycode(action, keycode, repeat, metastate))

    def press_keycode(self, keycode: int, metastate: int = 0) -> None:
        self.send_keycode(AKEY_EVENT_ACTION_DOWN, keycode, 0, metastate)
        self.send_keycode(AKEY_EVENT_ACTION_UP, keycode, 0, metastate)

    def send_text(self, text: str) -> None:
        if text:
            self._send_raw(encode_inject_text(text))

    def send_touch_event(
        self,
        action: int,
        pointer_id: int,
        x: int,
        y: int,
        screen_width: int,
        screen_height: int,
        pressure: float = 1.0,
    ) -> None:
        self._send_raw(
            encode_inject_touch_event(
                action=action,
                pointer_id=pointer_id,
                x=x,
                y=y,
                screen_width=screen_width,
                screen_height=screen_height,
                pressure=pressure,
            )
        )

    def send_delay(self, seconds: float) -> None:
        """Insere uma pequena pausa não-bloqueante na fila de envio (útil para analógico virtual)."""
        if not self._connected or self._closed.is_set():
            return
        if seconds > 0:
            self._send_queue.put(float(seconds))

    def send_back_or_screen_on(self) -> None:
        self._send_raw(encode_back_or_screen_on(AKEY_EVENT_ACTION_DOWN))
        self._send_raw(encode_back_or_screen_on(AKEY_EVENT_ACTION_UP))

    def set_clipboard(self, text: str, paste: bool = False) -> None:
        seq = self._seq_counter
        self._seq_counter += 1
        self._send_raw(encode_set_clipboard(text, paste=paste, sequence=seq))

    def set_display_power(self, on: bool) -> None:
        self._send_raw(encode_set_display_power(on))

    def open_hard_keyboard_settings(self) -> None:
        self._send_raw(encode_empty_command(MSG_OPEN_HARD_KEYBOARD_SETTINGS))

    def expand_notifications(self) -> None:
        self._send_raw(encode_empty_command(MSG_EXPAND_NOTIFICATION_PANEL))

    def collapse_panels(self) -> None:
        self._send_raw(encode_empty_command(MSG_COLLAPSE_PANELS))

    def rotate_device(self) -> None:
        self._send_raw(encode_empty_command(MSG_ROTATE_DEVICE))

    def close(self) -> None:
        with self._close_lock:
            if self._closed.is_set():
                return
            self._closed.set()
            was_uhid = self._uhid_opened
            self._uhid_opened = False
            self._connected = False
            sock = self._sock
            self._sock = None
            proc = self._proc
            self._proc = None
            port = self._local_port
            self._local_port = None

        # Envia release + destroy do UHID de forma síncrona rápida antes de fechar o socket
        if sock is not None:
            if was_uhid:
                try:
                    sock.settimeout(0.3)
                    sock.sendall(encode_uhid_input(b"\x00" * 8))
                    sock.sendall(encode_uhid_destroy())
                except Exception:
                    pass
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass

        self._send_queue.put(None)

        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        if port is not None:
            try:
                run_adb(
                    ["forward", "--remove", f"tcp:{port}"],
                    serial=self.serial,
                    timeout=3.0,
                )
            except Exception:
                pass
