"""通用文本助手。

normalize_space / first_match / snippet / ai_context 同时被地质分析、公告分析、坐标抽取
和规则兜底复用。集中在这里作为底层模块，避免各业务模块互相依赖（保持单向 import 关系）。
"""

from __future__ import annotations

import re


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("　", " ")).strip()


def first_match(text: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.S)
        if match:
            value = normalize_space(match.group(1))
            return value[:500] if value else None
    return None


def snippet(text: str, keyword: str, size: int = 180) -> str | None:
    idx = text.find(keyword)
    if idx < 0:
        return None
    start = max(0, idx - size)
    end = min(len(text), idx + size)
    return normalize_space(text[start:end])


def ai_context(text: str, max_chars: int = 90000) -> str:
    compact = normalize_space(text)
    if len(compact) <= max_chars:
        return compact
    keywords = [
        "报告名称", "编制单位", "矿权", "采矿许可证", "探矿权", "矿种", "资源量",
        "勘查程度", "勘查阶段", "预查", "普查", "详查", "勘探", "有效期", "有效期限",
        "拐点", "坐标", "矿区范围", "范围坐标", "2000国家大地坐标系", "CGCS2000",
        "探明资源量", "控制资源量", "推断资源量", "保有资源量", "矿体", "品位",
        "开采方式", "开采标高", "采高范围", "生产规模", "服务年限", "水文地质", "工程地质", "环境地质",
        "选矿", "加工技术性能",
        "风险", "结论", "建议",
    ]
    parts = [compact[:18000]]
    used: list[tuple[int, int]] = [(0, 18000)]
    for keyword in keywords:
        for match in re.finditer(re.escape(keyword), compact):
            start = max(0, match.start() - 1800)
            end = min(len(compact), match.end() + 3200)
            if any(abs(start - old_start) < 1200 for old_start, _ in used):
                continue
            parts.append(compact[start:end])
            used.append((start, end))
            if sum(len(item) for item in parts) >= max_chars:
                return "\n\n--- 资料片段 ---\n\n".join(parts)[:max_chars]
    return "\n\n--- 资料片段 ---\n\n".join(parts)[:max_chars]
