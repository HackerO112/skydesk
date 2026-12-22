"""Universal provider presets, configuration, and GNOME Keyring secret storage."""

from __future__ import annotations

import ipaddress
import json
import os
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlparse

CONFIG_DIR = Path.home() / ".config" / "skydesk"
CONFIG_PATH = CONFIG_DIR / "config.json"
STATE_DIR = Path.home() / ".local" / "state" / "skydesk"
SOCKET_PATH = STATE_DIR / "skydesk.sock"


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    label: str
    base_url: str
    default_model: str
    default_rpm: int
    needs_key: bool
    env_var: str
    keyring_account: str
    hint: str = ""


PROVIDERS: dict[str, ProviderPreset] = {
    "nvidia": ProviderPreset(
        id="nvidia",
        label="NVIDIA NIM",
        base_url="https://integrate.api.nvidia.com/v1",
        default_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        default_rpm=40,
        needs_key=True,
        env_var="NVIDIA_API_KEY",
        keyring_account="nvidia-nim",
        hint="Free tier · 40 RPM · build.nvidia.com",
    ),
    "openrouter": ProviderPreset(
        id="openrouter",
        label="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        default_model="google/gemma-3-27b-it:free",
        default_rpm=20,
        needs_key=True,
        env_var="OPENROUTER_API_KEY",
        keyring_account="openrouter",
        hint="Free :free vision models · openrouter.ai/keys",
    ),
    "gemini": ProviderPreset(
        id="gemini",
        label="Gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        default_model="gemini-2.5-flash",
        default_rpm=15,
        needs_key=True,
        env_var="GEMINI_API_KEY",
        keyring_account="gemini",
        hint="Free tier · aistudio.google.com/apikey",
    ),
    "openai": ProviderPreset(
        id="openai",
        label="OpenAI",
        base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        default_rpm=60,
        needs_key=True,
        env_var="OPENAI_API_KEY",
        keyring_account="openai",
        hint="Paid API · platform.openai.com",
    ),
    "groq": ProviderPreset(
        id="groq",
        label="Groq",
        base_url="https://api.groq.com/openai/v1",
        default_model="meta-llama/llama-4-scout-17b-16e-instruct",
        default_rpm=30,
        needs_key=True,
        env_var="GROQ_API_KEY",
        keyring_account="groq",
        hint="Fast free tier · console.groq.com",
    ),
    "freellmapi": ProviderPreset(
        id="freellmapi",
        label="FreeLLMAPI",
        base_url="http://127.0.0.1:3001/v1",
        default_model="",
        default_rpm=60,
        needs_key=False,
        env_var="",
        keyring_account="freellmapi",
        hint="Local gateway on port 3001",
    ),
    "ollama": ProviderPreset(
        id="ollama",
        label="Ollama",
        base_url="http://127.0.0.1:11434/v1",
        default_model="",
        default_rpm=120,
        needs_key=False,
        env_var="",
        keyring_account="ollama",
        hint="Local Ollama on port 11434",
    ),
    "custom": ProviderPreset(
        id="custom",
        label="Custom",
        base_url="",
        default_model="",
        default_rpm=40,
        needs_key=False,
        env_var="SKYDESK_API_KEY",
        keyring_account="custom",
        hint="Any OpenAI-compatible /v1 endpoint",
    ),
}

DEFAULT_PROVIDER = "nvidia"
DEFAULT_BASE_URL = PROVIDERS[DEFAULT_PROVIDER].base_url
DEFAULT_MODEL = PROVIDERS[DEFAULT_PROVIDER].default_model


@dataclass
class Config:
    provider: str = DEFAULT_PROVIDER
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    mode: str = "ask_first"  # "hands_free" | "ask_first"
    rpm_limit: int = 40
    max_steps: int = 15
    image_max_width: int = 1280
    image_quality: int = 78
    settle_s: float = 0.6
    request_timeout_s: float = 45.0
    cached_models: list[str] = field(default_factory=list)
    provider_models: dict[str, str] = field(default_factory=dict)
    provider_caches: dict[str, list[str]] = field(default_factory=dict)
    custom_base_url: str = ""
    bar_width: int = 740
    bar_x: int | None = None
    bar_y: int = 4


def is_local_or_private_host(host: str) -> bool:
    h = (host or "").strip().lower().strip("[]")
    if h in ("localhost", "127.0.0.1", "::1") or h.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def normalize_base_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)].rstrip("/")
    if not clean:
        raise ValueError("Enter a provider base URL (e.g. https://openrouter.ai/api/v1).")
    parsed = urlparse(clean)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ValueError("Enter a valid URL starting with https:// or http://.")
    if parsed.username or parsed.password:
        raise ValueError("Do not include credentials inside the base URL.")
    if parsed.scheme == "http" and not is_local_or_private_host(parsed.hostname):
        raise ValueError("Use https:// for remote servers (http:// is allowed for local/LAN only).")
    return clean


def url_requires_key(base_url: str, provider_id: str = "custom") -> bool:
    preset = PROVIDERS.get(provider_id)
    if preset and not preset.needs_key:
        return False
    try:
        parsed = urlparse(base_url)
        if parsed.hostname and is_local_or_private_host(parsed.hostname):
            return False
    except ValueError:
        pass
    return True


def provider_for_url(base_url: str) -> str:
    norm = (base_url or "").strip().rstrip("/")
    for pid, preset in PROVIDERS.items():
        if preset.base_url and norm == preset.base_url.rstrip("/"):
            return pid
    return "custom"


def load_config(path: Path = CONFIG_PATH) -> Config:
    if not path.exists():
        return Config()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return Config()
        cfg = Config()
        if isinstance(raw.get("base_url"), str) and raw["base_url"].strip():
            cfg.base_url = normalize_base_url(raw["base_url"])
        pid = raw.get("provider")
        if isinstance(pid, str) and pid in PROVIDERS:
            cfg.provider = pid
        else:
            cfg.provider = provider_for_url(cfg.base_url)
        if isinstance(raw.get("model"), str) and raw["model"].strip():
            cfg.model = raw["model"].strip()
        if raw.get("mode") in ("hands_free", "ask_first"):
            cfg.mode = raw["mode"]
        if isinstance(raw.get("rpm_limit"), int):
            cfg.rpm_limit = max(1, min(300, raw["rpm_limit"]))
        if isinstance(raw.get("max_steps"), int):
            cfg.max_steps = max(1, min(60, raw["max_steps"]))
        if isinstance(raw.get("image_max_width"), int):
            cfg.image_max_width = max(640, min(1920, raw["image_max_width"]))
        if isinstance(raw.get("image_quality"), int):
            cfg.image_quality = max(40, min(95, raw["image_quality"]))
        if isinstance(raw.get("cached_models"), list):
            cfg.cached_models = [m for m in raw["cached_models"] if isinstance(m, str)][:300]
        if isinstance(raw.get("provider_models"), dict):
            cfg.provider_models = {
                str(k): str(v) for k, v in raw["provider_models"].items() if k in PROVIDERS and isinstance(v, str)
            }
        if isinstance(raw.get("provider_caches"), dict):
            cfg.provider_caches = {
                str(k): [str(m) for m in v if isinstance(m, str)][:300]
                for k, v in raw["provider_caches"].items()
                if k in PROVIDERS and isinstance(v, list)
            }
        if isinstance(raw.get("custom_base_url"), str):
            cfg.custom_base_url = raw["custom_base_url"].strip()
        if isinstance(raw.get("bar_width"), int):
            cfg.bar_width = max(560, min(1400, raw["bar_width"]))
        if isinstance(raw.get("bar_x"), int):
            cfg.bar_x = max(0, raw["bar_x"])
        if isinstance(raw.get("bar_y"), int):
            cfg.bar_y = max(0, raw["bar_y"])
        # Keep active model & cache synced into per-provider maps for older configs.
        if cfg.model and cfg.provider not in cfg.provider_models:
            cfg.provider_models[cfg.provider] = cfg.model
        if cfg.cached_models and cfg.provider not in cfg.provider_caches:
            cfg.provider_caches[cfg.provider] = list(cfg.cached_models)
        return cfg
    except (OSError, TypeError, ValueError):
        return Config()


def save_config(cfg: Config, path: Path = CONFIG_PATH) -> None:
    cfg.base_url = normalize_base_url(cfg.base_url)
    cfg.rpm_limit = max(1, min(300, int(cfg.rpm_limit)))
    cfg.max_steps = max(1, min(60, int(cfg.max_steps)))
    cfg.bar_width = max(560, min(1400, int(cfg.bar_width)))
    if cfg.bar_x is not None:
        cfg.bar_x = max(0, int(cfg.bar_x))
    cfg.bar_y = max(0, int(cfg.bar_y))
    if cfg.provider not in PROVIDERS:
        cfg.provider = provider_for_url(cfg.base_url)
    if cfg.model:
        cfg.provider_models[cfg.provider] = cfg.model
    if cfg.cached_models:
        cfg.provider_caches[cfg.provider] = list(cfg.cached_models)[:300]
    if cfg.provider == "custom":
        cfg.custom_base_url = cfg.base_url
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _keyring_attrs(provider_id: str) -> tuple[str, ...]:
    preset = PROVIDERS.get(provider_id, PROVIDERS["custom"])
    return ("service", "skydesk", "account", preset.keyring_account)


def get_api_key(provider_id: str = DEFAULT_PROVIDER) -> str:
    """Read key from GNOME Keyring (secret-tool), falling back to provider env var."""
    preset = PROVIDERS.get(provider_id, PROVIDERS["custom"])
    if preset.env_var:
        env_key = os.environ.get(preset.env_var, "").strip()
        if env_key:
            return env_key
    try:
        res = subprocess.run(
            ["secret-tool", "lookup", *_keyring_attrs(provider_id)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def set_api_key(key: str, provider_id: str = DEFAULT_PROVIDER) -> None:
    """Store key in GNOME Keyring via secret-tool stdin (never argv or plaintext JSON)."""
    preset = PROVIDERS.get(provider_id, PROVIDERS["custom"])
    clean = (key or "").strip()
    attrs = _keyring_attrs(provider_id)
    if not clean:
        subprocess.run(["secret-tool", "clear", *attrs], capture_output=True, timeout=5, check=False)
        return
    res = subprocess.run(
        ["secret-tool", "store", f"--label=SkyDesk {preset.label} API Key", *attrs],
        input=clean,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Could not save API key to keyring.")
