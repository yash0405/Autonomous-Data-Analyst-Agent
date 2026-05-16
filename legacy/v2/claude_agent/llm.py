"""Thin OpenAI-compatible client. No LangChain.

Works with the IndiaMart LLM Gateway (https://imllm.intermesh.net/v1) and
any other OpenAI-compatible endpoint. Qwen3 emits <think>...</think> reasoning
that we strip so downstream parsers see clean output.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

from openai import OpenAI

_THINK_BLOCK = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)


@lru_cache(maxsize=1)
def _client() -> OpenAI:
    return OpenAI(
        api_key=os.getenv("OPENAI_API_KEY"),
        base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        timeout=60.0,
    )


def chat(messages: list[dict], temperature: float = 0.0, max_tokens: int = 1024) -> str:
    """One-shot chat completion. Returns the stripped assistant text.

    Qwen3 on the gateway occasionally returns content=None when its <think>
    block consumes the whole token budget. We retry once with a bigger budget
    and a stricter user nudge before giving up.
    """
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    client = _client()

    def _call(mt: int, msgs: list[dict]) -> str:
        resp = client.chat.completions.create(
            model=model, messages=msgs, temperature=temperature, max_tokens=mt,
        )
        raw = resp.choices[0].message.content or ""
        return _THINK_BLOCK.sub("", raw).strip()

    out = _call(max_tokens, messages)
    if out:
        return out
    # Retry with more headroom + a final-answer prefix nudge.
    retry_msgs = messages + [{
        "role": "user",
        "content": "Your previous response was empty. Reply with ONLY the final SQL or final answer — no thinking, no commentary.",
    }]
    return _call(max(max_tokens * 2, 2048), retry_msgs)
