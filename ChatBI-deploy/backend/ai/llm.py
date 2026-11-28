"""通用 LLM JSON 调用（裸封装）：真实 OpenAI 兼容端点 + JSON 解析。

供 AI 解读（insight）与 LLM-as-Judge（eval）复用；不写 Trace、不做业务校验，
业务层负责校验与降级。mock 模式下抛 RuntimeError，由调用方降级。
"""
import json
import httpx
from ..config import (
    LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, LLM_TIMEOUT, LLM_VERIFY_SSL,
)


class LLMUnavailable(Exception):
    """未配置真实模型或调用失败。"""


def is_ready() -> bool:
    return bool(LLM_API_KEY and LLM_BASE_URL and LLM_MODEL)


def call_llm_json(system: str, user: str, temperature: float = 0.2,
                  force_json: bool = True) -> dict:
    """调用 LLM 并解析为 JSON 对象。失败抛 LLMUnavailable。"""
    if not is_ready():
        raise LLMUnavailable("未配置真实模型（LLM_API_KEY/BASE_URL/MODEL）")
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
    }
    if force_json:
        payload["response_format"] = {"type": "json_object"}
    try:
        with httpx.Client(timeout=LLM_TIMEOUT, verify=LLM_VERIFY_SSL) as client:
            resp = client.post(
                f"{LLM_BASE_URL.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {LLM_API_KEY}",
                         "Content-Type": "application/json"},
                json=payload,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:
        raise LLMUnavailable(f"{type(e).__name__}: {str(e)[:160]}") from e
