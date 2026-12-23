"""OpenAI 兼容的模型调用：只用 httpx，不引各家 SDK。

只做一件事：把 messages 发到 {base_url}/chat/completions，取回 JSON 对象。
各家（OpenAI / 通义 / 豆包 / DeepSeek / 本地 vLLM）都兼容这套接口。
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from ...errors import AppError
from .store import AIConfig, completions_url

logger = logging.getLogger("dango.ai")

MAX_TOKENS = 900
# 上游错误只留状态码与一小段原文给日志排查，不往响应里带（可能含额度与账号信息）
_LOG_SNIPPET = 300


def _extract_json(text: str) -> dict[str, Any]:
    """模型常把 JSON 包在代码块里，或前后带一句人话：取第一个 { 到最后一个 } 之间。"""

    body = (text or "").strip()
    start = body.find("{")
    end = body.rfind("}")
    if start >= 0 and end > start:
        body = body[start : end + 1]
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        raise AppError(
            "ai.bad_response",
            502,
            "模型返回的不是合法 JSON，换一个模型或再试一次",
        ) from exc
    if not isinstance(parsed, dict):
        raise AppError("ai.bad_response", 502, "模型返回结构不对，换一个模型或再试一次")
    return parsed


def _check_ready(cfg: AIConfig) -> None:
    if not cfg.enabled:
        raise AppError("ai.disabled", 403, "AI 记账已关闭，可在设置里重新开启")
    if not cfg.configured:
        raise AppError(
            "ai.not_configured",
            400,
            "还没配置 AI 模型，请先在设置里填写接口地址、模型名与密钥",
        )


async def complete_json(cfg: AIConfig, messages: list[dict[str, Any]]) -> dict[str, Any]:
    """发一次对话请求，返回解析后的 JSON 对象。"""

    _check_ready(cfg)
    url = completions_url(cfg.base_url)
    payload: dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        # 认 json_object 的服务会强制输出 JSON；不认的下面的 400 重试兜住
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {cfg.api_key}"}

    try:
        async with httpx.AsyncClient(timeout=cfg.timeout_seconds) as client:
            response = await client.post(url, json=payload, headers=headers)
            if response.status_code == 400:
                # 部分兼容服务不认 response_format，去掉再试一次
                payload.pop("response_format", None)
                response = await client.post(url, json=payload, headers=headers)
    except httpx.TimeoutException as exc:
        raise AppError(
            "ai.timeout",
            504,
            "模型响应超时，请稍后重试，或换一个更快的模型",
        ) from exc
    except httpx.HTTPError as exc:
        raise AppError(
            "ai.upstream_failed",
            502,
            "连不上模型服务，请检查接口地址与网络",
        ) from exc

    if response.status_code >= 400:
        logger.warning("ai upstream %s: %s", response.status_code, response.text[:_LOG_SNIPPET])
        raise AppError(
            "ai.upstream_failed",
            502,
            "模型服务返回错误，请检查接口地址、模型名与密钥",
            {"status": response.status_code},
        )

    try:
        body = response.json()
        content = body["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AppError("ai.bad_response", 502, "模型返回结构不对，换一个模型或再试一次") from exc
    return _extract_json(str(content or ""))


async def ping(cfg: AIConfig) -> None:
    """连通性检查：要一个最小的 JSON，能解析就算通。"""

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": '只输出 JSON：{"ok":true}'},
        {"role": "user", "content": "ping"},
    ]
    # 复用完整调用，避免两套超时与错误映射
    await complete_json(cfg, messages)
