"""Local Unix socket IPC for instant toggle/stop/run without duplicate processes."""

from __future__ import annotations

import os
import socket
import threading
from pathlib import Path
from typing import Callable

from .config import SOCKET_PATH, STATE_DIR


def send_command(command: str, sock_path: Path = SOCKET_PATH) -> tuple[bool, str]:
    if not sock_path.exists():
        return False, ""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.5)
            s.connect(str(sock_path))
            s.sendall((command.strip() + "\n").encode("utf-8"))
            reply = s.recv(4096).decode("utf-8", "ignore").strip()
            return True, reply
    except OSError:
        return False, ""


class IPCServer:
    def __init__(self, handler: Callable[[str], str], sock_path: Path = SOCKET_PATH) -> None:
        self._handler = handler
        self._sock_path = sock_path
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(STATE_DIR, 0o700)
        if self._sock_path.exists():
            self._sock_path.unlink()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self._sock_path))
        os.chmod(self._sock_path, 0o600)
        srv.listen(4)
        srv.settimeout(0.5)
        self._sock = srv
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                with conn:
                    conn.settimeout(1.5)
                    raw = conn.recv(8192).decode("utf-8", "ignore").strip()
                    reply = self._handler(raw) if raw else "ok"
                    conn.sendall((reply + "\n").encode("utf-8"))
            except Exception as exc:
                try:
                    conn.sendall((f"err:{exc}\n").encode("utf-8"))
                except OSError:
                    pass

    def close(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._sock_path.exists():
            try:
                self._sock_path.unlink()
            except OSError:
                pass
