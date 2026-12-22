"""Unit tests for SkyDesk core modules."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from PIL import Image

from skydesk.agent import describe_action
from skydesk.config import (
    Config,
    load_config,
    normalize_base_url,
    provider_for_url,
    save_config,
    url_requires_key,
)
from skydesk.history import format_age, load_history, record_run
from skydesk.hypr import Monitor, compress_jpeg, norm_to_screen, parse_key_chord, parse_monitor
from skydesk.limiter import RateLimiter
from skydesk.nim import NIMClient, NIMError, parse_step_response, validate_action


class FakeClock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class FakeResponse:
    def __init__(self, status_code: int, payload: Any = None, text: str = "", headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text or (json.dumps(payload) if payload is not None else "")
        self.headers = headers or {}

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self) -> Any:
        return self._payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, headers: dict[str, str], json: dict[str, Any], timeout: float) -> FakeResponse:
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return self.responses.pop(0)

    def get(self, url: str, headers: dict[str, str], timeout: float) -> FakeResponse:
        return self.responses.pop(0)


class SkyDeskTests(unittest.TestCase):
    def test_new_config_defaults_to_ask_first(self) -> None:
        self.assertEqual(Config().mode, "ask_first")

    def test_config_normalize_url(self) -> None:
        self.assertEqual(
            normalize_base_url("https://integrate.api.nvidia.com/v1/chat/completions"),
            "https://integrate.api.nvidia.com/v1",
        )
        self.assertEqual(normalize_base_url("http://localhost:8080/v1/models"), "http://localhost:8080/v1")
        self.assertEqual(normalize_base_url("http://192.168.1.10:1234/v1"), "http://192.168.1.10:1234/v1")
        self.assertEqual(provider_for_url("https://openrouter.ai/api/v1"), "openrouter")
        self.assertFalse(url_requires_key("http://127.0.0.1:3001/v1", "freellmapi"))
        self.assertTrue(url_requires_key("https://openrouter.ai/api/v1", "openrouter"))
        with self.assertRaises(ValueError):
            normalize_base_url("http://example.com/v1")
        self.assertTrue(url_requires_key("http://[", "nvidia"))

    def test_openrouter_and_ollama_model_discovery(self) -> None:
        lim = RateLimiter(rpm_limit=60)
        sess = FakeSession(
            [
                FakeResponse(
                    200,
                    {
                        "data": [
                            {"id": "openai/gpt-4o", "architecture": {"input_modalities": ["text", "image"]}},
                            {"id": "meta-llama/llama-3.1-8b:free", "architecture": {"input_modalities": ["text"]}},
                            {"id": "google/gemma-3-27b-it:free", "architecture": {"input_modalities": ["text", "image"]}},
                        ]
                    },
                ),
                FakeResponse(200, {"models": [{"name": "qwen2.5-vl:7b"}, {"name": "llama3:8b"}]}),
            ]
        )
        cli = NIMClient("https://openrouter.ai/api/v1", "sk-or-test", lim, session=sess)  # type: ignore[arg-type]
        self.assertEqual(
            cli.list_models(),
            ["google/gemma-3-27b-it:free", "openai/gpt-4o", "meta-llama/llama-3.1-8b:free"],
        )
        cli_ollama = NIMClient("http://127.0.0.1:11434/v1", "", lim, session=sess)  # type: ignore[arg-type]
        self.assertEqual(cli_ollama.list_models(), ["qwen2.5-vl:7b", "llama3:8b"])

    def test_probe_model_reports_ok_and_error(self) -> None:
        lim = RateLimiter(rpm_limit=60)
        sess = FakeSession(
            [
                FakeResponse(200, {"choices": [{"message": {"content": "Red blue"}}]}),
                FakeResponse(503, {"error": {"message": "content safety screening is temporarily unavailable"}}),
            ]
        )
        cli = NIMClient("https://integrate.api.nvidia.com/v1", "nvapi-test", lim, session=sess)  # type: ignore[arg-type]
        ok_res = cli.probe_model("demo/vl")
        self.assertTrue(ok_res.ok)
        self.assertIn("Vision OK", ok_res.detail)
        err_res = cli.probe_model("demo/vl")
        self.assertFalse(err_res.ok)
        self.assertEqual(err_res.status, 503)

    def test_rate_limiter_enforces_40_rpm_and_cancel(self) -> None:
        clock = FakeClock()
        lim = RateLimiter(rpm_limit=40, window_s=60.0, clock=clock)
        self.assertAlmostEqual(lim.min_interval_s, 1.5)
        self.assertTrue(lim.acquire())
        self.assertEqual(lim.used(), 1)
        # Immediate second request must wait and abort immediately on cancel.
        cancel = threading.Event()
        cancel.set()
        self.assertFalse(lim.acquire(cancel_event=cancel))
        # Advancing 1.5s allows next slot.
        clock.advance(1.5)
        self.assertTrue(lim.acquire())
        self.assertEqual(lim.used(), 2)

    def test_monitor_scale_and_rotation(self) -> None:
        mon = parse_monitor({"name": "eDP-1", "width": 2880, "height": 1800, "scale": 1.5, "x": 100, "y": 50, "transform": 1})
        self.assertEqual(mon, Monitor("eDP-1", 100, 50, 1200, 1920))
        self.assertEqual(norm_to_screen(0, 0, mon), (100, 50))
        self.assertEqual(norm_to_screen(1000, 1000, mon), (1299, 1969))
        self.assertEqual(norm_to_screen(1500, -10, mon), (1299, 50))

    def test_parse_key_chord(self) -> None:
        self.assertEqual(
            parse_key_chord("ctrl+shift+t"),
            ["-M", "ctrl", "-M", "shift", "-k", "t", "-m", "shift", "-m", "ctrl"],
        )
        self.assertEqual(
            parse_key_chord("super+enter"),
            ["-M", "logo", "-k", "Return", "-m", "logo"],
        )
        with self.assertRaises(ValueError):
            parse_key_chord("bogus+a")

    def test_compress_jpeg_resizes_and_strips_alpha(self) -> None:
        buf = io.BytesIO()
        Image.new("RGBA", (1920, 1080), (255, 0, 0, 128)).save(buf, format="PNG")
        data_url = compress_jpeg(buf.getvalue(), max_width=1280, quality=75)
        self.assertTrue(data_url.startswith("data:image/jpeg;base64,"))
        self.assertLess(len(data_url), 40000)

    def test_parse_step_response_variants(self) -> None:
        tool_resp = {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "desktop_action",
                                    "arguments": json.dumps({"action": "click", "x": 500, "y": 250, "thought": "Press Search"}),
                                }
                            }
                        ]
                    }
                }
            ]
        }
        self.assertEqual(parse_step_response(tool_resp)["action"], "click")
        think_resp = {
            "choices": [
                {
                    "message": {
                        "content": '<think>Look for submit</think>\n```json\n{"thought":"scroll","action":"scroll","dy":400}\n```'
                    }
                }
            ]
        }
        self.assertEqual(parse_step_response(think_resp), {"action": "scroll", "thought": "scroll", "dy": 400, "dx": 0})
        with self.assertRaises(ValueError):
            validate_action({"action": "rm_rf"})

    def test_nim_400_falls_back_to_json_mode_and_caches(self) -> None:
        lim = RateLimiter(rpm_limit=120, window_s=0.05)
        sess = FakeSession(
            [
                FakeResponse(400, {"error": {"message": "tools parameter unsupported"}}),
                FakeResponse(200, {"choices": [{"message": {"content": '{"action":"done","message":"All set"}'}}]}),
                FakeResponse(200, {"choices": [{"message": {"content": '{"action":"wait","seconds":1}'}}]}),
            ]
        )
        client = NIMClient("https://integrate.api.nvidia.com/v1", "nvapi-test", lim, session=sess)  # type: ignore[arg-type]
        reply1 = client.next_action("test/model", "goal", "data:image/jpeg;base64,AA==", {"class": "foot", "title": ""}, [])
        self.assertTrue(reply1.used_json_fallback)
        self.assertEqual(reply1.action["action"], "done")
        self.assertIn("tools", sess.calls[0]["json"])
        self.assertNotIn("tools", sess.calls[1]["json"])
        reply2 = client.next_action("test/model", "goal2", "data:image/jpeg;base64,AA==", {"class": "foot", "title": ""}, [])
        self.assertTrue(reply2.used_json_fallback)
        self.assertNotIn("tools", sess.calls[2]["json"])

    def test_nim_400_degraded_fails_fast_without_fallback(self) -> None:
        lim = RateLimiter(rpm_limit=120, window_s=0.05)
        sess = FakeSession([FakeResponse(400, {"detail": "Function id 'abc': DEGRADED function cannot be invoked"})])
        client = NIMClient("https://integrate.api.nvidia.com/v1", "nvapi-test", lim, session=sess)  # type: ignore[arg-type]
        with self.assertRaises(NIMError) as ctx:
            client.next_action("nvidia/nemotron-3-ultra-550b-a55b", "goal", "data:image/jpeg;base64,AA==", {}, [])
        self.assertEqual(ctx.exception.status, 400)
        self.assertEqual(len(sess.calls), 1)
        self.assertIn("DEGRADED", str(ctx.exception))

    def test_nim_503_surfaces_clear_error(self) -> None:
        lim = RateLimiter(rpm_limit=120, window_s=0.05)
        err_body = {"error": {"message": "content safety screening is temporarily unavailable"}}
        sess = FakeSession([FakeResponse(503, err_body), FakeResponse(503, err_body)])
        client = NIMClient("https://integrate.api.nvidia.com/v1", "nvapi-test", lim, session=sess)  # type: ignore[arg-type]
        client._sleep = lambda _s, _e: None  # type: ignore[method-assign]
        with self.assertRaises(NIMError) as ctx:
            client.next_action("nvidia/nemotron-3.5-super-vl-120b-a12b", "goal", "data:image/jpeg;base64,AA==", {}, [])
        self.assertEqual(ctx.exception.status, 503)
        self.assertIn("content safety screening", str(ctx.exception))

    def test_nim_list_models_filters_and_prioritizes(self) -> None:
        lim = RateLimiter(rpm_limit=40)
        sess = FakeSession(
            [
                FakeResponse(
                    200,
                    {
                        "data": [
                            {"id": "nvidia/embed-qa-4"},
                            {"id": "nvidia/llama-3.1-nemotron-safety-guard-8b-v3"},
                            {"id": "bigcode/starcoder2-15b"},
                            {"id": "qwen/qwen4-35b-a3b"},
                            {"id": "nvidia/nemotron-3.5-super-vl-120b-a12b"},
                        ]
                    },
                )
            ]
        )
        client = NIMClient("https://integrate.api.nvidia.com/v1", "nvapi-test", lim, session=sess)  # type: ignore[arg-type]
        models = client.list_models()
        self.assertEqual(
            models,
            ["nvidia/nemotron-3.5-super-vl-120b-a12b", "qwen/qwen4-35b-a3b"],
        )

    def test_describe_action(self) -> None:
        self.assertEqual(describe_action({"action": "click", "x": 100, "y": 200}), "Click (100, 200)")
        self.assertEqual(describe_action({"action": "open", "target": "brave"}), "Open brave")

    def test_history_roundtrip_dedupes_and_caps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "history.json"
            self.assertEqual(load_history(p), [])
            for i in range(25):
                record_run(f"goal {i}", "done", i, started_at=100.0 + i, finished_at=100.0 + i, path=p)
            entries = load_history(p)
            self.assertEqual(len(entries), 20)
            self.assertEqual(entries[0].goal, "goal 24")
            # Running the same goal again replaces the older entry instead of duplicating it.
            record_run("goal 24", "stopped", 2, started_at=200.0, finished_at=200.0, path=p)
            entries = load_history(p)
            self.assertEqual(len(entries), 20)
            self.assertEqual(entries[0].status, "stopped")
            self.assertEqual(sum(1 for e in entries if e.goal == "goal 24"), 1)
            p.write_text("not-json", encoding="utf-8")
            self.assertEqual(load_history(p), [])

    def test_history_format_age(self) -> None:
        self.assertEqual(format_age(1000.0, now=1030.0), "just now")
        self.assertEqual(format_age(1000.0, now=1300.0), "5m ago")
        self.assertEqual(format_age(1000.0, now=8200.0), "2h ago")
        self.assertEqual(format_age(1000.0, now=1000.0 + 3 * 86400 + 10), "3d ago")

    def test_config_bar_layout_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.json"
            cfg = Config(bar_width=400, bar_x=120, bar_y=40)
            save_config(cfg, p)
            loaded = load_config(p)
            self.assertEqual(loaded.bar_width, 560)
            self.assertEqual(loaded.bar_x, 120)
            self.assertEqual(loaded.bar_y, 40)


if __name__ == "__main__":
    unittest.main()
