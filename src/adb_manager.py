"""Monitoramento instantâneo de dispositivos Android via USB (ADB track-devices)."""

from __future__ import annotations

import re
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from .binaries import ADB_EXE, BIN_DIR, subprocess_no_window_kwargs


@dataclass(frozen=True)
class DeviceInfo:
    """Informações de um dispositivo Android detectado pelo ADB."""

    serial: str
    state: str  # "device", "unauthorized", "offline", etc.
    manufacturer: str = ""
    model: str = ""
    android_version: str = ""
    sdk_int: int = 0
    screen_width: int = 0
    screen_height: int = 0

    @property
    def display_name(self) -> str:
        parts = []
        if self.manufacturer and self.model:
            if self.model.lower().startswith(self.manufacturer.lower()):
                parts.append(self.model)
            else:
                parts.append(f"{self.manufacturer} {self.model}")
        elif self.model:
            parts.append(self.model)
        else:
            parts.append(self.serial)
        if self.android_version:
            parts.append(f"(Android {self.android_version})")
        return " ".join(parts)

    @property
    def is_usb(self) -> bool:
        return ":" not in self.serial


def run_adb(
    args: List[str],
    serial: Optional[str] = None,
    timeout: float = 10.0,
    cwd: Optional[str] = None,
) -> subprocess.CompletedProcess:
    """Executa adb.exe sem exibir janela de console."""
    cmd = [str(ADB_EXE)]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        cwd=cwd or str(BIN_DIR),
        **subprocess_no_window_kwargs(),
    )


def ensure_adb_server(log_cb: Optional[Callable[[str], None]] = None) -> bool:
    """Garante que o daemon ADB esteja rodando na porta local 5037."""
    try:
        res = run_adb(["start-server"], timeout=15.0)
        if res.returncode == 0:
            return True
        if log_cb:
            err = (res.stderr or res.stdout or "").strip()
            log_cb(f"Aviso ao iniciar ADB: {err}")
        return False
    except Exception as exc:
        if log_cb:
            log_cb(f"Erro ao iniciar servidor ADB: {exc}")
        return False


def parse_wm_size(output: str) -> Tuple[int, int]:
    """Interpreta a saída de `wm size` (priorizando Override size quando presente)."""
    override = re.search(r"Override size:\s*(\d+)x(\d+)", output)
    if override:
        return int(override.group(1)), int(override.group(2))
    physical = re.search(r"Physical size:\s*(\d+)x(\d+)", output)
    if physical:
        return int(physical.group(1)), int(physical.group(2))
    fallback = re.search(r"(\d+)x(\d+)", output)
    if fallback:
        return int(fallback.group(1)), int(fallback.group(2))
    return 0, 0


def query_device_info(serial: str, state: str) -> DeviceInfo:
    """Consulta modelo, fabricante, versão do Android e resolução em uma única chamada ADB."""
    if state != "device":
        return DeviceInfo(serial=serial, state=state)
    try:
        res = run_adb(
            [
                "shell",
                "getprop ro.product.manufacturer;"
                "echo ---;"
                "getprop ro.product.model;"
                "echo ---;"
                "getprop ro.build.version.release;"
                "echo ---;"
                "getprop ro.build.version.sdk;"
                "echo ---;"
                "wm size",
            ],
            serial=serial,
            timeout=5.0,
        )
        if res.returncode == 0:
            parts = [p.strip() for p in res.stdout.split("---")]
            manufacturer = parts[0] if len(parts) > 0 else ""
            model = parts[1] if len(parts) > 1 else ""
            android_ver = parts[2] if len(parts) > 2 else ""
            sdk_raw = parts[3] if len(parts) > 3 else "0"
            wm_raw = parts[4] if len(parts) > 4 else ""
            try:
                sdk_int = int(sdk_raw)
            except ValueError:
                sdk_int = 0
            screen_w, screen_h = parse_wm_size(wm_raw)
            return DeviceInfo(
                serial=serial,
                state=state,
                manufacturer=manufacturer.capitalize()
                if manufacturer.islower()
                else manufacturer,
                model=model,
                android_version=android_ver,
                sdk_int=sdk_int,
                screen_width=screen_w,
                screen_height=screen_h,
            )
    except Exception:
        pass
    return DeviceInfo(serial=serial, state=state)


def parse_track_devices_payload(payload: str) -> List[tuple[str, str]]:
    """Interpreta a lista retornada por host:track-devices."""
    devices: List[tuple[str, str]] = []
    for line in payload.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) >= 2:
            devices.append((parts[0].strip(), parts[1].strip()))
        else:
            tokens = line.split()
            if len(tokens) >= 2:
                devices.append((tokens[0], tokens[1]))
    return devices


def pick_primary_device(
    entries: List[tuple[str, str]]
) -> Optional[tuple[str, str]]:
    """Seleciona o dispositivo principal, priorizando USB autorizado."""
    if not entries:
        return None
    # Prioridade: USB device > qualquer device > USB unauthorized > qualquer outro
    def score(item: tuple[str, str]) -> tuple[int, int]:
        serial, state = item
        is_usb = 0 if ":" not in serial else 1
        if state == "device":
            state_rank = 0
        elif state == "unauthorized":
            state_rank = 1
        elif state == "offline":
            state_rank = 2
        else:
            state_rank = 3
        return (state_rank, is_usb)

    return min(entries, key=score)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Conexão ADB encerrada")
        buf.extend(chunk)
    return bytes(buf)


class AdbDeviceMonitor:
    """Escuta eventos de conexão/desconexão USB em tempo real via ADB track-devices."""

    def __init__(
        self,
        on_device_change: Callable[[Optional[DeviceInfo]], None],
        on_log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_device_change = on_device_change
        self._on_log = on_log
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sock_lock = threading.Lock()
        self._sock: Optional[socket.socket] = None
        self._last_emitted: Optional[tuple[str, str]] = None
        self._info_cache: dict[str, DeviceInfo] = {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="AdbDeviceMonitor",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._close_socket()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def force_reconnect(self) -> None:
        """Reinicia o daemon ADB e força uma nova detecção imediata."""
        self._last_emitted = None
        self._info_cache.clear()
        self._close_socket()

        def _restart() -> None:
            try:
                run_adb(["kill-server"], timeout=5.0)
            except Exception:
                pass
            ensure_adb_server(self._on_log)

        threading.Thread(target=_restart, daemon=True).start()

    def _close_socket(self) -> None:
        with self._sock_lock:
            sock = self._sock
            self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def _emit(self, entry: Optional[tuple[str, str]]) -> None:
        if entry == self._last_emitted:
            return
        self._last_emitted = entry
        if entry is None:
            self._on_device_change(None)
            return

        serial, state = entry
        if state == "device":
            info = self._info_cache.get(serial)
            if info is None or info.state != "device":
                info = query_device_info(serial, state)
                self._info_cache[serial] = info
        else:
            info = DeviceInfo(serial=serial, state=state)
        self._on_device_change(info)

    def _run_loop(self) -> None:
        ensure_adb_server(self._on_log)
        while not self._stop_event.is_set():
            sock: Optional[socket.socket] = None
            try:
                sock = socket.create_connection(("127.0.0.1", 5037), timeout=5.0)
                sock.settimeout(None)
                with self._sock_lock:
                    if self._stop_event.is_set():
                        sock.close()
                        return
                    self._sock = sock

                cmd = b"host:track-devices"
                sock.sendall(f"{len(cmd):04x}".encode("ascii") + cmd)

                status = _recv_exact(sock, 4)
                if status != b"OKAY":
                    raise ConnectionError(f"ADB recusou track-devices: {status!r}")

                while not self._stop_event.is_set():
                    len_hex = _recv_exact(sock, 4)
                    length = int(len_hex.decode("ascii"), 16)
                    payload = (
                        _recv_exact(sock, length).decode("utf-8", errors="replace")
                        if length > 0
                        else ""
                    )
                    entries = parse_track_devices_payload(payload)
                    primary = pick_primary_device(entries)
                    self._emit(primary)

            except Exception:
                if self._stop_event.is_set():
                    return
                self._close_socket()
                self._emit(None)
                ensure_adb_server(self._on_log)
                self._stop_event.wait(1.5)
            finally:
                self._close_socket()
