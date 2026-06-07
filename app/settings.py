from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

try:
    from .db import DATA_DIR
except ImportError:
    from db import DATA_DIR


SETTINGS_PATH = DATA_DIR / "settings.json"

DEFAULT_SETTINGS: dict[str, Any] = {
    "llm_provider": "deepseek",
    "deepseek_base_url": "https://api.deepseek.com",
    "deepseek_model": "deepseek-v4-flash",
    "deepseek_api_key": "",
}


def _load_local_settings() -> dict[str, Any]:
    DATA_DIR.mkdir(exist_ok=True)
    data = DEFAULT_SETTINGS.copy()
    if SETTINGS_PATH.exists():
        try:
            stored = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                for key in DEFAULT_SETTINGS:
                    if key in stored:
                        data[key] = stored[key]
        except json.JSONDecodeError:
            pass
    return data


def load_settings(include_secret: bool = False) -> dict[str, Any]:
    data = _load_local_settings()
    local_key_configured = bool(str(data.get("deepseek_api_key") or "").strip())

    env_key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("LLM_API_KEY")
    if env_key:
        data["deepseek_api_key"] = env_key
    key_source = "environment" if env_key else ("local" if local_key_configured else "none")
    data["deepseek_base_url"] = os.environ.get("DEEPSEEK_BASE_URL") or os.environ.get("LLM_BASE_URL") or data["deepseek_base_url"]
    data["deepseek_model"] = os.environ.get("DEEPSEEK_MODEL") or os.environ.get("LLM_MODEL") or data["deepseek_model"]

    if include_secret:
        data["deepseek_api_key_source"] = key_source
        return data

    public = {key: value for key, value in data.items() if key != "deepseek_api_key"}
    public["deepseek_api_key_configured"] = bool(data.get("deepseek_api_key"))
    public["deepseek_api_key_source"] = key_source
    return public


def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    DATA_DIR.mkdir(exist_ok=True)
    current = _load_local_settings()
    for key in ("deepseek_base_url", "deepseek_model"):
        value = str(payload.get(key) or "").strip()
        if value:
            current[key] = value
    if current.get("deepseek_model") not in {"deepseek-v4-flash", "deepseek-v4-pro"}:
        current["deepseek_model"] = "deepseek-v4-flash"
    if "deepseek_api_key" in payload:
        value = str(payload.get("deepseek_api_key") or "").strip()
        if value:
            current["deepseek_api_key"] = value
    if payload.get("clear_deepseek_api_key"):
        current["deepseek_api_key"] = ""
    SETTINGS_PATH.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_settings(include_secret=False)


def deepseek_config() -> dict[str, str]:
    settings = load_settings(include_secret=True)
    api_key = str(settings.get("deepseek_api_key") or "").strip()
    if not api_key:
        raise RuntimeError("DeepSeek API Key 未配置，请先在页面右上角“DeepSeek设置”中填写 API Key。")
    return {
        "api_key": api_key,
        "base_url": str(settings.get("deepseek_base_url") or DEFAULT_SETTINGS["deepseek_base_url"]).rstrip("/"),
        "model": str(settings.get("deepseek_model") or DEFAULT_SETTINGS["deepseek_model"]),
    }
