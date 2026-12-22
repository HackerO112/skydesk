"""Hyprland 0.57+ Wayland desktop capture and input backend."""

from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import time
from dataclasses import dataclass
from typing import Any

from PIL import Image

# Normalized 0..1000 coordinate system keeps prompts resolution-independent.
COORD_MAX = 1000

_KEY_MAP = {
    "enter": "Return",
    "return": "Return",
    "tab": "Tab",
    "backspace": "BackSpace",
    "bs": "BackSpace",
    "space": "space",
    "esc": "Escape",
    "escape": "Escape",
    "del": "Delete",
    "delete": "Delete",
    "home": "Home",
    "end": "End",
    "left": "Left",
    "right": "Right",
    "up": "Up",
    "down": "Down",
    "pageup": "Prior",
    "pgup": "Prior",
    "pagedown": "Next",
    "pgdn": "Next",
    "-": "minus",
    "=": "equal",
    ",": "comma",
    ".": "period",
    "/": "slash",
    "[": "bracketleft",
    "]": "bracketright",
    ";": "semicolon",
    "'": "apostrophe",
    "\\": "backslash",
    "`": "grave",
}

_MOD_MAP = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "primary": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "super": "logo",
    "meta": "logo",
    "win": "logo",
    "logo": "logo",
}

# Only allowlisted desktop apps may be launched directly by name or URL.
_SAFE_URL_RE = re.compile(r"^https?://[^\s<>'\"]{1,500}$", re.IGNORECASE)
_SAFE_APP_RE = re.compile(r"^[a-zA-Z0-9._+-]{1,64}$")


@dataclass(frozen=True)
class Monitor:
    name: str
    x: int
    y: int
    width: int
    height: int


def parse_monitor(data: dict[str, Any]) -> Monitor:
    scale = float(data.get("scale") or 1.0)
    raw_w = int(data["width"])
    raw_h = int(data["height"])
    transform = int(data.get("transform") or 0)
    rotated = transform % 2 == 1
    logical_w = round((raw_h if rotated else raw_w) / scale)
    logical_h = round((raw_w if rotated else raw_h) / scale)
    return Monitor(
        name=str(data["name"]),
        x=int(data.get("x") or 0),
        y=int(data.get("y") or 0),
        width=max(1, logical_w),
        height=max(1, logical_h),
    )


def norm_to_screen(nx: int | float, ny: int | float, mon: Monitor) -> tuple[int, int]:
    cx = max(0.0, min(float(COORD_MAX), float(nx)))
    cy = max(0.0, min(float(COORD_MAX), float(ny)))
    sx = mon.x + round((cx / COORD_MAX) * (mon.width - 1))
    sy = mon.y + round((cy / COORD_MAX) * (mon.height - 1))
    return sx, sy


def parse_key_chord(keys: str) -> list[str]:
    """Convert 'ctrl+shift+t' into wtype argv tokens."""
    parts = [p.strip().lower() for p in (keys or "").split("+") if p.strip()]
    if not parts or len(parts) > 5:
        raise ValueError(f"Unsupported key chord: {keys!r}")
    key = parts.pop()
    mods = []
    for p in parts:
        if p not in _MOD_MAP:
            raise ValueError(f"Unknown modifier: {p!r}")
        mods.append(_MOD_MAP[p])
    if key in _KEY_MAP:
        ksym = _KEY_MAP[key]
    elif re.fullmatch(r"[a-z0-9]|f([1-9]|1[0-2])", key):
        ksym = key.upper() if key.startswith("f") and len(key) > 1 else key
    else:
        raise ValueError(f"Unsupported key: {key!r}")
    argv: list[str] = []
    for m in mods:
        argv += ["-M", m]
    argv += ["-k", ksym]
    for m in reversed(mods):
        argv += ["-m", m]
    return argv


def compress_jpeg(raw_bytes: bytes, max_width: int = 1280, quality: int = 78) -> str:
    """Downscale and encode screenshot as compact base64 JPEG data URL."""
    with Image.open(io.BytesIO(raw_bytes)) as img:
        rgb = img.convert("RGB")
        if rgb.width > max_width:
            ratio = max_width / float(rgb.width)
            rgb = rgb.resize((max_width, max(1, round(rgb.height * ratio))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=max(40, min(95, quality)), optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _run(args: list[str], stdin_data: bytes | None = None, timeout: float = 8.0) -> bytes:
    res = subprocess.run(
        args,
        input=stdin_data,
        capture_output=True,
        timeout=timeout,
    )
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "ignore").strip()
        raise RuntimeError(f"{args[0]} failed: {err or res.returncode}")
    return res.stdout


def get_primary_monitor() -> Monitor:
    monitors = json.loads(_run(["hyprctl", "-j", "monitors"]))
    if not monitors:
        raise RuntimeError("No active Hyprland monitors found.")
    focused = next((m for m in monitors if m.get("focused")), monitors[0])
    return parse_monitor(focused)


def get_active_window() -> dict[str, str]:
    try:
        win = json.loads(_run(["hyprctl", "-j", "activewindow"], timeout=3.0))
        if isinstance(win, dict):
            return {
                "class": str(win.get("class") or ""),
                "title": str(win.get("title") or "")[:120],
            }
    except Exception:
        pass
    return {"class": "", "title": ""}


def capture_screen(max_width: int = 1280, quality: int = 78) -> tuple[str, Monitor, dict[str, str]]:
    mon = get_primary_monitor()
    active = get_active_window()
    raw = _run(["grim", "-o", mon.name, "-t", "jpeg", "-q", str(quality), "-"], timeout=8.0)
    data_url = compress_jpeg(raw, max_width=max_width, quality=quality)
    return data_url, mon, active


def wait_layer_unmapped(namespace: str = "skydesk", timeout_s: float = 0.6) -> bool:
    """Wait until Hyprland finishes unmapping an overlay layer surface."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            out = _run(["hyprctl", "layers", "-j"], timeout=2.0).decode("utf-8", "ignore")
            if f'"{namespace}"' not in out:
                return True
        except Exception:
            break
        time.sleep(0.02)
    return False


def _move_and_sync_pointer(x: int, y: int) -> None:
    # Warp to (x-1, y) then nudge +1 via wlrctl so Wayland/Chromium gets a real wl_pointer motion event.
    pre_x = x - 1 if x > 0 else 1
    dx = 1 if x > 0 else -1
    _run(["hyprctl", "dispatch", f"hl.dsp.cursor.move({{ x = {pre_x}, y = {y} }})"])
    _run(["wlrctl", "pointer", "move", str(dx), "0"])
    time.sleep(0.04)


def execute_action(action: dict[str, Any], mon: Monitor) -> str:
    """Execute one validated desktop action via Hyprland/Wayland tools (no shell=True)."""
    kind = action["action"]

    if kind == "move":
        x, y = norm_to_screen(action["x"], action["y"], mon)
        _move_and_sync_pointer(x, y)
        return f"Moved cursor to ({action['x']}, {action['y']}) [{x},{y}px]"

    if kind in ("click", "double_click", "right_click", "middle_click"):
        x, y = norm_to_screen(action["x"], action["y"], mon)
        _move_and_sync_pointer(x, y)
        button = "right" if kind == "right_click" else ("middle" if kind == "middle_click" else "left")
        count = 2 if kind == "double_click" else 1
        for i in range(count):
            _run(["wlrctl", "pointer", "click", button])
            if i + 1 < count:
                time.sleep(0.06)
        return f"{kind} at ({action['x']}, {action['y']}) [{x},{y}px]"

    if kind == "scroll":
        # Move pointer to target area if provided so scroll hits the right pane.
        if action.get("x") is not None and action.get("y") is not None:
            x, y = norm_to_screen(action["x"], action["y"], mon)
            _move_and_sync_pointer(x, y)
        dy = int(action.get("dy") or 0)
        dx = int(action.get("dx") or 0)
        if dy == 0 and dx == 0:
            return "Scroll delta was 0 (skipped)"
        # wlrctl pointer scroll takes <dy> <dx> in scroll units (positive dy = down).
        sy = int(max(-20, min(20, round(dy / 100.0) or (1 if dy > 0 else -1)))) if dy else 0
        sx = int(max(-20, min(20, round(dx / 100.0) or (1 if dx > 0 else -1)))) if dx else 0
        _run(["wlrctl", "pointer", "scroll", str(sy), str(sx)])
        return f"Scrolled dy={sy} dx={sx}"

    if kind == "type":
        text = str(action.get("text") or "")
        if not text:
            return "Empty text (skipped)"
        _run(["wtype", "-"], stdin_data=text.encode("utf-8"))
        return f"Typed {len(text)} chars"

    if kind == "press":
        argv = parse_key_chord(str(action.get("keys") or ""))
        _run(["wtype", *argv])
        return f"Pressed {action['keys']}"

    if kind == "open":
        target = str(action.get("target") or "").strip()
        if not target:
            raise ValueError("Missing target for open action.")
        if _SAFE_URL_RE.match(target):
            subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return f"Opened URL {target}"
        if _SAFE_APP_RE.match(target):
            subprocess.Popen(["uwsm-app", "--", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return f"Launched app {target}"
        raise ValueError(f"Refused unsafe open target: {target!r}")

    if kind == "wait":
        return f"Waited {action.get('seconds', 1)}s"

    if kind == "copy":
        text = str(action.get("text") or "")
        _run(["wl-copy"], stdin_data=text.encode("utf-8"))
        return f"Copied {len(text)} chars"

    raise ValueError(f"Unsupported action: {kind!r}")
