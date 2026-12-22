"""Autonomous hands-free / ask-first desktop agent loop for SkyDesk."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from .config import Config, get_api_key, url_requires_key
from .history import record_run
from .hypr import capture_screen, execute_action, wait_layer_unmapped
from .limiter import RateLimiter
from .nim import NIMClient, NIMError


@dataclass
class StepEntry:
    index: int
    action: str
    summary: str
    status: str  # "running" | "pending" | "ok" | "skipped" | "error" | "done"
    thought: str = ""
    fallback_json: bool = False


def describe_action(action: dict[str, Any]) -> str:
    kind = action["action"]
    if kind in ("click", "double_click", "right_click", "middle_click", "move"):
        return f"{kind.replace('_', ' ').title()} ({action['x']}, {action['y']})"
    if kind == "scroll":
        return f"Scroll dy={action.get('dy', 0)} dx={action.get('dx', 0)}"
    if kind == "type":
        preview = action.get("text", "")
        return f"Type “{preview[:36]}{'…' if len(preview) > 36 else ''}”"
    if kind == "press":
        return f"Press {action['keys']}"
    if kind == "open":
        return f"Open {action['target']}"
    if kind == "copy":
        return f"Copy {len(action.get('text', ''))} chars"
    if kind == "wait":
        return f"Wait {action.get('seconds', 1)}s"
    if kind in ("done", "ask_user"):
        return action.get("message", kind)
    return kind


class AgentController:
    """Owns background worker thread, rate limiter, model discovery, and approval gates."""

    def __init__(
        self,
        config: Config,
        on_event: Callable[[dict[str, Any]], None],
        hide_bar: Callable[[], None] | None = None,
        show_bar: Callable[[], None] | None = None,
    ) -> None:
        self.config = config
        self.on_event = on_event
        self._hide_bar = hide_bar
        self._show_bar = show_bar
        self.limiter = RateLimiter(rpm_limit=config.rpm_limit)
        self._cancel = threading.Event()
        self._approval_event = threading.Event()
        self._approval_choice = "approve"
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.state = "idle"
        self.steps: list[StepEntry] = []
        self.last_goal = ""
        self._started_at = 0.0
        self._client_cache: tuple[str, str, NIMClient] | None = None
        self._fetch_seq = 0

    def update_config(self, cfg: Config) -> None:
        self.config = cfg
        self.limiter.set_limit(cfg.rpm_limit)
        self._client_cache = None

    def _client(self, base_url: str | None = None, api_key: str | None = None, provider_id: str | None = None) -> NIMClient:
        url = (base_url or self.config.base_url).rstrip("/")
        pid = provider_id or self.config.provider
        key = get_api_key(pid) if api_key is None else api_key
        if not key and url_requires_key(url, pid):
            raise NIMError(f"Add your API key in Providers first.")
        if (
            base_url is None
            and api_key is None
            and self._client_cache
            and self._client_cache[0] == url
            and self._client_cache[1] == key
        ):
            return self._client_cache[2]
        client = NIMClient(
            base_url=url,
            api_key=key,
            limiter=self.limiter,
            timeout_s=self.config.request_timeout_s,
        )
        if base_url is None and api_key is None:
            self._client_cache = (url, key, client)
        return client

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _emit(self, **payload: Any) -> None:
        payload.setdefault("rpm_used", self.limiter.used())
        payload.setdefault("rpm_limit", self.config.rpm_limit)
        self.on_event(payload)

    def fetch_models(self, provider_id: str, base_url: str, api_key: str | None = None) -> None:
        self._fetch_seq += 1
        seq = self._fetch_seq

        def worker() -> None:
            self._emit(type="models_loading", provider_id=provider_id, seq=seq)
            try:
                key = get_api_key(provider_id) if api_key is None else api_key
                client = NIMClient(base_url=base_url, api_key=key, limiter=self.limiter, timeout_s=12.0)
                models = client.list_models()
                self._emit(type="models_loaded", provider_id=provider_id, models=models, seq=seq)
            except Exception as exc:
                self._emit(type="models_error", provider_id=provider_id, message=str(exc), seq=seq)

        threading.Thread(target=worker, daemon=True).start()

    def probe_model(self, provider_id: str, base_url: str, model: str, api_key: str | None = None) -> None:
        def worker() -> None:
            self._emit(type="probe_loading", provider_id=provider_id, model=model)
            try:
                key = get_api_key(provider_id) if api_key is None else api_key
                if not key and url_requires_key(base_url, provider_id):
                    self._emit(type="probe_result", ok=False, model=model, detail="Add an API key for this provider first.", latency_ms=0)
                    return
                client = NIMClient(base_url=base_url, api_key=key, limiter=self.limiter, timeout_s=20.0)
                res = client.probe_model(model)
                self._emit(type="probe_result", ok=res.ok, model=res.model, detail=res.detail, latency_ms=res.latency_ms)
            except Exception as exc:
                self._emit(type="probe_result", ok=False, model=model, detail=str(exc), latency_ms=0)

        threading.Thread(target=worker, daemon=True).start()

    def start(self, goal: str) -> None:
        clean = (goal or "").strip()
        if not clean:
            return
        with self._lock:
            if self.is_running():
                return
            self.last_goal = clean
            self.steps = []
            self._started_at = time.time()
            self._cancel.clear()
            self._approval_event.clear()
            self.state = "running"
            self._thread = threading.Thread(target=self._run_loop, args=(clean,), daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._cancel.set()
        self._approval_choice = "stop"
        self._approval_event.set()
        if self.state in ("running", "waiting_approval"):
            self.state = "stopped"
            self._emit(type="state", state="stopped", message="Stopped.")

    def resolve_approval(self, choice: str) -> None:
        self._approval_choice = choice if choice in ("approve", "skip", "stop") else "stop"
        self._approval_event.set()

    def _hide_and_wait(self) -> bool:
        if self._hide_bar:
            self._hide_bar()
            wait_layer_unmapped("skydesk", timeout_s=0.6)
        return not self._cancel.wait(0.08)

    def _record_finish(self, status: str) -> None:
        """Persist the finished run without ever letting history errors break a task."""
        if not self.last_goal:
            return
        try:
            record_run(
                self.last_goal,
                status,
                len(self.steps),
                started_at=self._started_at or None,
            )
        except OSError:
            pass

    def _run_loop(self, goal: str) -> None:
        history: list[str] = []
        last_click: tuple[int, int] | None = None
        try:
            if not self.config.model:
                raise NIMError("Select or enter a model in Providers first.")
            client = self._client()
            self._emit(type="state", state="running", message=f"Starting: {goal}")
            for step_num in range(1, self.config.max_steps + 1):
                if self._cancel.is_set():
                    break

                if not self._hide_and_wait():
                    break

                self._emit(type="status", message=f"Step {step_num}/{self.config.max_steps} · Capturing screen…")
                image_url, mon, active = capture_screen(
                    max_width=self.config.image_max_width,
                    quality=self.config.image_quality,
                )
                if self._show_bar:
                    self._show_bar()

                model_short = self.config.model.split("/")[-1]
                self._emit(type="status", message=f"Step {step_num}/{self.config.max_steps} · Thinking ({model_short})…")
                active_ctx = {
                    **active,
                    "title": f"{active.get('title', '')} [{mon.width}x{mon.height}]".strip(),
                }
                reply = client.next_action(
                    model=self.config.model,
                    goal=goal,
                    image_data_url=image_url,
                    active_window=active_ctx,
                    history=history,
                    cancel_event=self._cancel,
                    on_wait=lambda s: self._emit(
                        type="status",
                        message=f"Rate limit ({self.config.rpm_limit} RPM) · waiting {s:.1f}s…",
                    ),
                )
                if self._cancel.is_set():
                    break

                action = reply.action
                summary = describe_action(action)
                entry = StepEntry(
                    index=step_num,
                    action=action["action"],
                    summary=summary,
                    status="pending",
                    thought=action.get("thought", ""),
                    fallback_json=reply.used_json_fallback,
                )
                self.steps.append(entry)

                if action["action"] == "done":
                    entry.status = "done"
                    self.state = "done"
                    self._record_finish("done")
                    self._emit(type="step", entry=entry)
                    self._emit(type="state", state="done", message=summary)
                    return

                if action["action"] == "ask_user":
                    entry.status = "pending"
                    self.state = "idle"
                    self._record_finish("done")
                    self._emit(type="step", entry=entry)
                    self._emit(type="state", state="done", message=f"Question: {summary}")
                    return

                if self.config.mode == "ask_first":
                    self.state = "waiting_approval"
                    self._approval_event.clear()
                    self._emit(type="approval", entry=entry, message=summary)
                    self._approval_event.wait()
                    if self._cancel.is_set() or self._approval_choice == "stop":
                        entry.status = "skipped"
                        self._emit(type="step", entry=entry)
                        break
                    if self._approval_choice == "skip":
                        entry.status = "skipped"
                        history.append(f"Step {step_num}: skipped ({summary})")
                        self._emit(type="step", entry=entry)
                        self.state = "running"
                        continue
                    self.state = "running"

                entry.status = "running"
                self._emit(type="step", entry=entry)

                if action["action"] == "wait":
                    self._cancel.wait(action.get("seconds", 1.0))
                    result_text = summary
                else:
                    if not self._hide_and_wait():
                        break
                    result_text = execute_action(action, mon)
                    # Let Hyprland/Chromium finish processing the pointer/key event before remapping the overlay.
                    if self._cancel.wait(0.14):
                        break
                    if self._show_bar:
                        self._show_bar()

                note = ""
                if action["action"] in ("click", "double_click", "right_click"):
                    cur_xy = (int(action["x"]), int(action["y"]))
                    if last_click and abs(cur_xy[0] - last_click[0]) <= 15 and abs(cur_xy[1] - last_click[1]) <= 15:
                        note = " (Repeated nearly identical click — shift target or try a keyboard shortcut if unchanged!)"
                    last_click = cur_xy
                else:
                    last_click = None

                entry.status = "ok"
                history.append(f"Step {step_num}: {result_text}{note}")
                self._emit(type="step", entry=entry)
                if self._cancel.wait(self.config.settle_s):
                    break

            if self._cancel.is_set():
                self.state = "stopped"
                self._record_finish("stopped")
                self._emit(type="state", state="stopped", message="Stopped.")
            else:
                self.state = "done"
                self._record_finish("done")
                self._emit(type="state", state="done", message=f"Paused after {self.config.max_steps} steps.")
        except NIMError as exc:
            if self._show_bar:
                self._show_bar()
            if str(exc) == "Cancelled." or self._cancel.is_set():
                self.state = "stopped"
                self._record_finish("stopped")
                self._emit(type="state", state="stopped", message="Stopped.")
            else:
                self.state = "error"
                self._record_finish("error")
                self._emit(type="error", message=str(exc), status=exc.status)
        except Exception as exc:
            if self._show_bar:
                self._show_bar()
            self.state = "error"
            self._record_finish("error")
            self._emit(type="error", message=str(exc), status=None)
