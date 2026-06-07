from __future__ import annotations

import json
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    from .settings import DEFAULT_SETTINGS, deepseek_config, load_settings
except ImportError:
    from settings import DEFAULT_SETTINGS, deepseek_config, load_settings


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            raise ValueError("DeepSeek 返回内容不是 JSON")
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("DeepSeek 返回 JSON 顶层必须是对象")
    return data


def call_deepseek_json(system_prompt: str, user_prompt: str, max_tokens: int = 16384) -> dict[str, Any]:
    config = deepseek_config()
    url = f"{config['base_url']}/chat/completions"
    payload = {
        "model": config["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": max_tokens,
        "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
    }
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {config['api_key']}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=120) as response:
            raw = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"DeepSeek 调用失败：HTTP {exc.code} {detail[:500]}") from exc
    except URLError as exc:
        raise RuntimeError(f"DeepSeek 连接失败：{exc.reason}") from exc

    result = json.loads(raw)
    content = result["choices"][0]["message"]["content"]
    return _extract_json(content)


def test_deepseek_connection(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = payload or {}
    settings = load_settings(include_secret=True)
    api_key = str(payload.get("deepseek_api_key") or settings.get("deepseek_api_key") or "").strip()
    base_url = str(payload.get("deepseek_base_url") or settings.get("deepseek_base_url") or DEFAULT_SETTINGS["deepseek_base_url"]).strip().rstrip("/")
    model = str(payload.get("deepseek_model") or settings.get("deepseek_model") or DEFAULT_SETTINGS["deepseek_model"]).strip()
    if not api_key:
        return {"ok": False, "message": "API Key 未配置"}
    if not base_url:
        return {"ok": False, "message": "API Base URL 不能为空"}
    if not model:
        return {"ok": False, "message": "模型不能为空"}

    request = Request(
        f"{base_url}/chat/completions",
        data=json.dumps(
            {
                "model": model,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 8,
            },
            ensure_ascii=False,
        ).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        return {"ok": False, "message": f"HTTP {exc.code} {detail[:260]}"}
    except URLError as exc:
        return {"ok": False, "message": f"连接失败：{exc.reason}"}
    except (json.JSONDecodeError, KeyError) as exc:
        return {"ok": False, "message": f"返回内容异常：{exc}"}
    return {"ok": True, "message": "连接正常", "model": model, "base_url": base_url}
