"""Universal OpenAI-compatible client with auto model discovery and zero-400 fallback."""

from __future__ import annotations

import base64
import io
import json
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

import requests
from PIL import Image

from .limiter import RateLimiter

VALID_ACTIONS = {
    "click",
    "double_click",
    "right_click",
    "middle_click",
    "move",
    "scroll",
    "type",
    "press",
    "open",
    "wait",
    "copy",
    "done",
    "ask_user",
}

_EXCLUDED_MODEL_RE = re.compile(
    r"embed|rerank|guard|safety|detector|nvclip|translate|topic-control|calibration|decider|decision-8b|gliner|starcoder|whisper|tts|dall-e|moderation|speech|realtime|audio-preview|:batch$",
    re.IGNORECASE,
)
_VISION_HINT_RE = re.compile(
    r"vl|vision|omni|gemma-3|gemma-4|llama-4|pixtral|qwen4|qwen3\.5|qwen2\.5-vl|minicpm|llava|moondream|internvl|gemini|gpt-4o|gpt-4\.1|gpt-5|claude-3|claude-4|claude-haiku|claude-sonnet|minimax|kimi|glm-5|glm-4\.5v|step-5|inkling",
    re.IGNORECASE,
)

# Single flat schema avoids strict JSON-schema / oneOf 400 errors across providers.
DESKTOP_TOOL = {
    "type": "function",
    "function": {
        "name": "desktop_action",
        "description": "Perform one desktop action on Linux Hyprland using normalized 0-1000 coordinates.",
        "parameters": {
            "type": "object",
            "properties": {
                "thought": {"type": "string", "description": "Short reason for this single step."},
                "action": {
                    "type": "string",
                    "description": "One of: click, double_click, right_click, middle_click, move, scroll, type, press, open, wait, copy, done, ask_user",
                },
                "x": {"type": "integer", "description": "Normalized horizontal coordinate 0..1000."},
                "y": {"type": "integer", "description": "Normalized vertical coordinate 0..1000."},
                "dy": {"type": "integer", "description": "Vertical scroll pixels (positive down, negative up)."},
                "dx": {"type": "integer", "description": "Horizontal scroll pixels."},
                "text": {"type": "string", "description": "Text to type or copy."},
                "keys": {"type": "string", "description": "Key chord like ctrl+l, super+enter, Return, Escape."},
                "target": {"type": "string", "description": "App binary name or https:// URL for open."},
                "seconds": {"type": "number", "description": "Seconds to wait (0.2..5.0)."},
                "message": {"type": "string", "description": "Summary for done, or question for ask_user."},
            },
            "required": ["action"],
        },
    },
}

SYSTEM_PROMPT = """You are SkyDesk, a careful Linux/Hyprland desktop operator.
You receive a screenshot of the screen (normalized coordinates: x=0..1000 left to right, y=0..1000 top to bottom), the active window, the user's goal, and compact history of previous steps.
Perform ONLY ONE clear action per turn to make progress toward the goal.
Rules:
- Click accurately at the center of buttons/inputs using x and y in [0, 1000].
- If the previous click did not change the screen, do NOT repeat the same coordinates; adjust the coordinates or use a keyboard shortcut instead.
- Use `open` with a binary name (e.g. `brave`, `foot`, `nautilus`) or `https://` URL when launching an app or website.
- Use `press` with chords like `ctrl+l`, `Return`, `Escape`, `ctrl+t`, `super+Return`.
- Use `scroll` with `dy` (e.g. 400 down, -400 up).
- Never guess destructive actions (deleting files, paying, sending irreversible messages); use `ask_user` if uncertain.
- Call `done` with a concise `message` once the goal is visibly complete on screen.
- Respond in plain concise English (or match the user's language in `message`)."""

JSON_MODE_SUFFIX = """
Return ONLY a single JSON object (no markdown prose around it), e.g.:
{"thought":"...","action":"click","x":500,"y":300}
Valid actions: click, double_click, right_click, middle_click, move, scroll, type, press, open, wait, copy, done, ask_user."""


class NIMError(RuntimeError):
    """Structured error carrying HTTP status so the UI shows actionable advice."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class StepReply:
    action: dict[str, Any]
    used_json_fallback: bool = False


@dataclass
class ProbeResult:
    ok: bool
    model: str
    latency_ms: int
    detail: str
    status: int | None = None


def _tiny_test_image() -> str:
    img = Image.new("RGB", (64, 32), (255, 0, 0))
    img.paste((0, 0, 255), (32, 0, 64, 32))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def extract_error_message(status: int, text: str, host: str = "") -> str:
    detail = ""
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or "")
            elif isinstance(err, str):
                detail = err
            if not detail:
                detail = str(data.get("detail") or data.get("title") or data.get("message") or "")
    except Exception:
        detail = (text or "").strip()
    detail = re.sub(r"\s+", " ", detail)[:220]
    where = host or "Provider"
    if status == 401:
        return f"Invalid API key (401). {detail}".strip()
    if status == 402:
        return f"Insufficient credits (402). {detail}".strip()
    if status == 404:
        return f"Model not available on {where} (404). {detail}".strip()
    if status == 429:
        return f"Rate limit reached (429). {detail}".strip()
    if status == 503:
        return f"{where} temporarily unavailable (503). {detail}".strip()
    return f"HTTP {status}: {detail or 'Request rejected by upstream model.'}"


def validate_action(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Model returned a non-object action.")
    kind = str(raw.get("action") or "").strip().lower()
    if kind not in VALID_ACTIONS:
        raise ValueError(f"Unsupported action '{kind}' from model.")
    out: dict[str, Any] = {"action": kind}
    if raw.get("thought") is not None:
        out["thought"] = str(raw["thought"]).strip()[:200]
    if kind in ("click", "double_click", "right_click", "middle_click", "move"):
        if raw.get("x") is None or raw.get("y") is None:
            raise ValueError(f"Action '{kind}' requires x and y coordinates.")
        out["x"] = max(0, min(1000, int(round(float(raw["x"])))))
        out["y"] = max(0, min(1000, int(round(float(raw["y"])))))
    elif kind == "scroll":
        if raw.get("x") is not None and raw.get("y") is not None:
            out["x"] = max(0, min(1000, int(round(float(raw["x"])))))
            out["y"] = max(0, min(1000, int(round(float(raw["y"])))))
        out["dy"] = int(round(float(raw.get("dy") or 400)))
        out["dx"] = int(round(float(raw.get("dx") or 0)))
    elif kind in ("type", "copy"):
        out["text"] = str(raw.get("text") or "")
    elif kind == "press":
        out["keys"] = str(raw.get("keys") or "").strip()
        if not out["keys"]:
            raise ValueError("Action 'press' requires keys.")
    elif kind == "open":
        out["target"] = str(raw.get("target") or "").strip()
        if not out["target"]:
            raise ValueError("Action 'open' requires target.")
    elif kind == "wait":
        out["seconds"] = max(0.2, min(5.0, float(raw.get("seconds") or 1.0)))
    elif kind in ("done", "ask_user"):
        out["message"] = str(raw.get("message") or "").strip() or ("Done." if kind == "done" else "Need your input.")
    return out


def parse_json_object(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text or "", flags=re.IGNORECASE).strip()
    if not cleaned:
        raise ValueError("Model returned an empty response.")
    fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", cleaned, flags=re.IGNORECASE)
    if fenced:
        return json.loads(fenced.group(1))
    decoder = json.JSONDecoder()
    for i, ch in enumerate(cleaned):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(cleaned, i)
            if isinstance(obj, dict) and "action" in obj:
                return obj
        except json.JSONDecodeError:
            continue
    return json.loads(cleaned)


def parse_step_response(payload: dict[str, Any]) -> dict[str, Any]:
    choices = payload.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        raise ValueError("No choices returned by model.")
    msg = choices[0].get("message") or {}
    tool_calls = msg.get("tool_calls") or []
    if tool_calls and isinstance(tool_calls, list):
        fn = tool_calls[0].get("function") or {}
        args = fn.get("arguments")
        parsed = args if isinstance(args, dict) else json.loads(args or "{}")
        return validate_action(parsed)
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return validate_action(parse_json_object(str(content or "")))


class NIMClient:
    """Universal OpenAI-compatible client (NVIDIA NIM, OpenRouter, Gemini, OpenAI, Groq, Ollama, Custom)."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        limiter: RateLimiter,
        timeout_s: float = 45.0,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.host = urlparse(self.base_url).hostname or ""
        self.api_key = api_key
        self.limiter = limiter
        self.timeout_s = timeout_s
        self._session = session or requests.Session()
        self._json_only_models: set[str] = set()

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        if "openrouter.ai" in self.host:
            h["X-Title"] = "SkyDesk"
        return h

    def list_models(self) -> list[str]:
        res = self._session.get(
            f"{self.base_url}/models",
            headers=self._headers(),
            timeout=12.0,
        )
        if not res.ok:
            raise NIMError(extract_error_message(res.status_code, res.text, self.host), res.status_code)
        body = res.json()
        raw_items = body.get("data") if isinstance(body, dict) else None
        if not isinstance(raw_items, list) and isinstance(body, dict) and isinstance(body.get("models"), list):
            raw_items = [{"id": m.get("name") or m.get("id")} for m in body["models"] if isinstance(m, dict)]
        entries: list[tuple[str, bool, bool]] = []
        for m in raw_items or []:
            if not isinstance(m, dict):
                continue
            mid = m.get("id")
            if not isinstance(mid, str) or not mid.strip() or _EXCLUDED_MODEL_RE.search(mid):
                continue
            # Prefer OpenRouter / providers that advertise image input modality explicitly.
            mods = (m.get("architecture") or {}).get("input_modalities") if isinstance(m.get("architecture"), dict) else None
            is_vision = (isinstance(mods, list) and "image" in mods) or bool(_VISION_HINT_RE.search(mid))
            is_free = mid.endswith(":free") or "free" in mid.lower()
            entries.append((mid, is_vision, is_free))

        entries.sort(
            key=lambda item: (
                0 if item[0] == "nvidia/nemotron-3.5-super-vl-120b-a12b" else 1,
                0 if (item[1] and item[2]) else (1 if item[1] else (2 if item[2] else 3)),
                item[0].lower(),
            )
        )
        return [mid for mid, _, _ in entries]

    def probe_model(self, model: str) -> ProbeResult:
        """Send a tiny 64x32 red/blue JPEG to verify vision support and backend health."""
        t0 = time.monotonic()
        try:
            res = self._session.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                timeout=20.0,
                json={
                    "model": model,
                    "max_tokens": 32,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": "Name left color then right color in two words."},
                                {"type": "image_url", "image_url": {"url": _tiny_test_image()}},
                            ],
                        }
                    ],
                },
            )
            dt = int((time.monotonic() - t0) * 1000)
            if not res.ok:
                return ProbeResult(False, model, dt, extract_error_message(res.status_code, res.text, self.host), res.status_code)
            data = res.json()
            txt = str((data.get("choices") or [{}])[0].get("message", {}).get("content") or "").strip().replace("\n", " ")
            sees = bool(re.search(r"\bred\b[\s\S]*\bblue\b", txt, re.IGNORECASE))
            if sees:
                return ProbeResult(True, model, dt, f"Vision OK · {dt}ms", 200)
            return ProbeResult(True, model, dt, f"Responded ({dt}ms): {txt[:50] or 'ok'}", 200)
        except requests.RequestException as exc:
            dt = int((time.monotonic() - t0) * 1000)
            return ProbeResult(False, model, dt, f"Connection error: {exc}", None)

    def build_payload(
        self,
        model: str,
        goal: str,
        image_data_url: str,
        active_window: dict[str, str],
        history: list[str],
        use_tools: bool,
    ) -> dict[str, Any]:
        hist_text = "\n".join(history[-10:]) if history else "(none yet)"
        win_text = f"{active_window.get('class') or 'unknown'} — {active_window.get('title') or ''}".strip()
        user_text = (
            f"Goal: {goal}\n"
            f"Active window: {win_text}\n"
            f"Previous steps:\n{hist_text}\n\n"
            "Choose the single next action."
        )
        sys_prompt = SYSTEM_PROMPT if use_tools else SYSTEM_PROMPT + "\n" + JSON_MODE_SUFFIX
        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.1,
            "max_tokens": 512,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_text},
                        {"type": "image_url", "image_url": {"url": image_data_url}},
                    ],
                },
            ],
        }
        if use_tools:
            payload["tools"] = [DESKTOP_TOOL]
        return payload

    def next_action(
        self,
        model: str,
        goal: str,
        image_data_url: str,
        active_window: dict[str, str],
        history: list[str],
        cancel_event: threading.Event | None = None,
        on_wait: Callable[[float], None] | None = None,
    ) -> StepReply:
        use_tools = model not in self._json_only_models
        last_error: NIMError | None = None
        for attempt in range(4):
            if cancel_event and cancel_event.is_set():
                raise NIMError("Cancelled.")
            if not self.limiter.acquire(cancel_event=cancel_event, on_wait=on_wait):
                raise NIMError("Cancelled.")
            payload = self.build_payload(model, goal, image_data_url, active_window, history, use_tools)
            try:
                res = self._session.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                    timeout=self.timeout_s,
                )
            except requests.RequestException as exc:
                last_error = NIMError(f"Network error: {exc}")
                if attempt < 2:
                    self._sleep(1.5 * (attempt + 1), cancel_event)
                    continue
                raise last_error from exc

            if res.status_code == 400:
                msg = extract_error_message(400, res.text, self.host)
                if use_tools and not re.search(r"degraded|multimodal|not found|not enabled", msg, re.IGNORECASE):
                    self._json_only_models.add(model)
                    use_tools = False
                    last_error = NIMError(msg, 400)
                    continue
                raise NIMError(msg, 400)

            if res.status_code == 429 and attempt < 3:
                retry_after = res.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else 2.5 * (attempt + 1)
                if on_wait:
                    on_wait(delay)
                self._sleep(min(delay, 20.0), cancel_event)
                continue

            if res.status_code == 503 and attempt < 1:
                self._sleep(1.5, cancel_event)
                continue

            if not res.ok:
                raise NIMError(extract_error_message(res.status_code, res.text, self.host), res.status_code)

            try:
                data = res.json()
                action = parse_step_response(data)
                return StepReply(action=action, used_json_fallback=not use_tools)
            except (ValueError, json.JSONDecodeError) as exc:
                if use_tools:
                    self._json_only_models.add(model)
                    use_tools = False
                    last_error = NIMError(f"Model returned invalid tool output ({exc}); retrying in JSON mode.")
                    continue
                raise NIMError(f"Could not parse model action: {exc}") from exc

        raise last_error or NIMError("Failed after retries.")

    @staticmethod
    def _sleep(seconds: float, cancel_event: threading.Event | None) -> None:
        if cancel_event:
            cancel_event.wait(seconds)
        else:
            time.sleep(seconds)
