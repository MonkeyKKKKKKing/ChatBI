"""通用 LLM 调用（裸封装）：真实 OpenAI 兼容端点 + JSON 解析 + 流式文本。

供 AI 解读（insight）、LLM-as-Judge（eval）、闲聊对话（chat_service）复用；
不写 Trace、不做业务校验，业务层负责校验与降级。mock 模式下抛 RuntimeError。
模型/Key 支持运行时覆盖（设置页），每次调用实时读取。
"""
import json
import httpx
from ..config import LLM_TIMEOUT, LLM_VERIFY_SSL, get_runtime_setting


class LLMUnavailable(Exception):
    """未配置真实模型或调用失败。"""


def _model() -> str:
    return get_runtime_setting("llm_model")


def _api_key() -> str:
    return get_runtime_setting("llm_api_key")


def _base_url() -> str:
    return get_runtime_setting("llm_base_url")


def is_ready() -> bool:
    return bool(_api_key() and _base_url() and _model())


def call_llm_json(system: str, user: str, temperature: float = 0.2,
                  force_json: bool = True) -> dict:
    """调用 LLM 并解析为 JSON 对象。失败抛 LLMUnavailable。"""
    if not is_ready():
        raise LLMUnavailable("未配置真实模型（LLM_API_KEY/BASE_URL/MODEL）")
    payload = {
        "model": _model(),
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
                f"{_base_url().rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {_api_key()}",
                         "Content-Type": "application/json"},
                json=payload,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:
        raise LLMUnavailable(f"{type(e).__name__}: {str(e)[:160]}") from e


def call_llm_stream_text(system: str, messages: list, temperature: float = 0.6):
    """流式调用 LLM，yield 文本增量。失败抛 LLMUnavailable。

    messages: [{"role": "user"|"assistant", "content": ...}, ...]（不含 system）
    """
    if not is_ready():
        raise LLMUnavailable("未配置真实模型（LLM_API_KEY/BASE_URL/MODEL）")
    payload = {
        "model": _model(),
        "messages": [{"role": "system", "content": system}] + messages,
        "temperature": temperature,
        "stream": True,
    }
    try:
        with httpx.Client(timeout=LLM_TIMEOUT, verify=LLM_VERIFY_SSL) as client:
            with client.stream(
                "POST",
                f"{_base_url().rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {_api_key()}",
                         "Content-Type": "application/json"},
                json=payload,
            ) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                        delta = chunk["choices"][0].get("delta", {})
                        piece = delta.get("content")
                        if piece:
                            yield piece
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue
    except httpx.HTTPStatusError:
        raise
    except LLMUnavailable:
        raise
    except Exception as e:
        raise LLMUnavailable(f"{type(e).__name__}: {str(e)[:160]}") from e
