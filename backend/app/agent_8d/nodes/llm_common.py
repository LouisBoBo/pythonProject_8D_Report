"""DeepAgents / ChatOpenAI 公共装配。"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings

logger = logging.getLogger(__name__)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def llm_configured() -> bool:
    settings = get_settings()
    return bool((settings.llm_api_key or "").strip())


def build_chat_model(*, model_name: str | None = None) -> ChatOpenAI:
    settings = get_settings()
    kwargs: dict[str, Any] = {
        "model": model_name or settings.llm_model_writer,
        "api_key": settings.llm_api_key or "sk-placeholder",
        "temperature": 0.2,
        "timeout": settings.llm_timeout_seconds,
        "max_retries": settings.llm_max_retries,
    }
    base = (settings.llm_api_base or "").strip()
    if base:
        kwargs["base_url"] = base.rstrip("/")
    return ChatOpenAI(**kwargs)


@lru_cache
def _register_constrained_profile() -> None:
    try:
        from deepagents import (
            GeneralPurposeSubagentProfile,
            HarnessProfile,
            register_harness_profile,
        )

        profile = HarnessProfile(
            excluded_tools=frozenset(
                {
                    "execute",
                    "write_file",
                    "edit_file",
                    "write_todos",
                    "task",
                }
            ),
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
            system_prompt_suffix=(
                "你是企业级 8D 流水线中的约束智能体。"
                "禁止执行 shell；禁止写宿主机文件；最终只输出合法 JSON，无 Markdown 说明。"
                "JSON 要求：标准双引号、禁止尾逗号、字符串内禁止未转义换行与中文弯引号。"
            ),
        )
        for key in ("openai", "openai:gpt-4o", "openai:gpt-4o-mini", "openai:gpt-5"):
            register_harness_profile(key, profile)
    except Exception:
        logger.exception("register deepagents harness profile failed")


def extract_text_from_messages(messages: list[Any]) -> str:
    for msg in reversed(messages or []):
        if isinstance(msg, AIMessage):
            content = msg.content
            if isinstance(content, str) and content.strip():
                return content.strip()
            if isinstance(content, list):
                parts: list[str] = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        parts.append(str(block.get("text") or ""))
                    elif isinstance(block, str):
                        parts.append(block)
                text = "\n".join(p for p in parts if p).strip()
                if text:
                    return text
        if isinstance(msg, BaseMessage) and getattr(msg, "type", "") == "ai":
            content = getattr(msg, "content", "")
            if isinstance(content, str) and content.strip():
                return content.strip()
        if isinstance(msg, dict) and msg.get("role") in ("assistant", "ai"):
            content = msg.get("content") or ""
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def strip_json_fences(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    m = _JSON_FENCE_RE.search(raw)
    if m:
        return m.group(1).strip()
    # 截取首尾花括号
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        return raw[start : end + 1]
    return raw


def invoke_deep_agent(
    *,
    system_prompt: str,
    user_prompt: str,
    tools: list[Any],
    model_name: str,
    name: str,
) -> str:
    """约束型 DeepAgent：只读工具 + 排除 execute/写文件，返回最终文本。"""
    _register_constrained_profile()
    from deepagents import create_deep_agent
    from deepagents.middleware.filesystem import FilesystemPermission

    model = build_chat_model(model_name=model_name)
    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        permissions=[
            FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
            FilesystemPermission(operations=["read"], paths=["/**"], mode="allow"),
        ],
        name=name,
    )
    result = agent.invoke({"messages": [HumanMessage(content=user_prompt)]})
    messages = result.get("messages") if isinstance(result, dict) else None
    text = extract_text_from_messages(list(messages or []))
    return strip_json_fences(text)
