from __future__ import annotations

import json
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    from .settings import deepseek_config
except ImportError:
    from settings import deepseek_config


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
