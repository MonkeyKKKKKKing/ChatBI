"""LLM 客户端：OpenAI Chat Completions 兼容 + 内置提示词 + Schema 校验重试降级 + Trace 落库。

双模式：
- MOCK（默认，无 Key 时）：用规则生成合法 JSON，供 B5-B7 开发验证，不消耗任何 token
- REAL（配置 LLM_API_KEY 后）：走真实 OpenAI 兼容端点

安全：Key 只从环境变量读，任何输出中的疑似 Key 串写 Trace 前替换为 ***。
"""
import os
import re
import json
import uuid
import time
import httpx
from pathlib import Path
from datetime import date
from ..config import (
    LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, LLM_TIMEOUT, LLM_VERIFY_SSL, PROMPTS_DIR,
    get_runtime_setting,
)
from ..db import get_conn

PROMPT_VERSION = "v2.0.0"
GENERATE_PROMPT_FILE = PROMPTS_DIR / f"generate_board_{PROMPT_VERSION}.md"
VALID_COMPONENTS = {"kpi", "trend", "funnel", "compare_bar", "distribution", "table"}
VALID_METRICS = {"M01","M02","M03","M04","M05","M06","M07","M08","M09","M10","M11","M12","M13","M14"}
VALID_WINDOWS = {"day", "7d", "30d"}
VALID_BASELINES = {"pre_launch_7d", "previous_7d", "mom", "none"}
VALID_DIMS = {None, "platform", "category_id", "user_type"}


def _rt(key):
    return get_runtime_setting(key)


def is_real_mode() -> bool:
    return bool(_rt("llm_api_key") and _rt("llm_base_url") and _rt("llm_model"))


def _load_prompt() -> str:
    return GENERATE_PROMPT_FILE.read_text(encoding="utf-8")


def _redact(text: str) -> str:
    """脱敏：把疑似 Key / sk- 串替换为 ***"""
    if not text:
        return text
    text = re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "***", text)
    for key in (LLM_API_KEY, _rt("llm_api_key")):
        if key:
            text = text.replace(key, "***")
    return text


def validate_board_json(obj) -> tuple[bool, str]:
    """Schema 校验：AI 输出的看板 JSON 是否合法（R2 防御）。"""
    if not isinstance(obj, dict):
        return False, "顶层不是对象"
    if "cards" not in obj or not isinstance(obj["cards"], list):
        return False, "缺少 cards 数组"
    # 拒答场景：cards 与 matched_metrics 均为空是合法的（无对应指标时不编造）
    if not obj["cards"]:
        mm = obj.get("matched_metrics", ["<missing>"])
        if isinstance(mm, list) and not mm:
            return True, "ok_empty(拒答)"
        return False, "cards 为空但 matched_metrics 非空"
    if len(obj["cards"]) > 6:
        return False, "cards 超过 6 张"
    for i, c in enumerate(obj["cards"]):
        if c.get("component") not in VALID_COMPONENTS:
            return False, f"card[{i}] component 非法: {c.get('component')}"
        if c.get("metric_id") not in VALID_METRICS:
            return False, f"card[{i}] metric_id 非法: {c.get('metric_id')}"
        tw = c.get("time_window", "day")
        if tw not in VALID_WINDOWS and not str(tw).startswith("custom:"):
            return False, f"card[{i}] time_window 非法: {tw}"
        if c.get("baseline", "none") not in VALID_BASELINES:
            return False, f"card[{i}] baseline 非法: {c.get('baseline')}"
        if c.get("dimension") not in VALID_DIMS:
            return False, f"card[{i}] dimension 非法: {c.get('dimension')}"
    return True, "ok"


def _mock_generate(input_text: str) -> dict:
    """MOCK 模式：根据关键词规则返回合法看板 JSON，用于无 Key 开发验证。"""
    text = input_text.lower()
    # 按关键词映射指标，都是合法组合
    if any(k in text for k in ("功能", "使用率", "上线", "渗透")):
        metrics = ["M08", "M07", "M09", "M11"]
        components = ["kpi", "kpi", "funnel", "distribution"]
        title = "功能上线效果分析"
    elif "漏斗" in text or any(k in text for k in ("浏览到下单", "转化漏斗")):
        metrics = ["M09", "M10"]
        components = ["funnel", "kpi"]
        title = "转化漏斗分析"
    elif any(k in text for k in ("客单价", "gmv", "转化", "订单", "大盘")):
        metrics = ["M01", "M02", "M04", "M03"]
        components = ["kpi", "kpi", "kpi", "trend"]
        title = "核心交易指标概览"
    elif any(k in text for k in ("用户", "日活", "新客", "人维度")):
        metrics = ["M05", "M06", "M08", "M09"]
        components = ["kpi", "kpi", "kpi", "trend"]
        title = "用户维度分析"
    else:
        metrics = ["M01", "M02", "M08", "M09"]
        components = ["kpi", "kpi", "kpi", "funnel"]
        title = "综合数据概览"
    cards = []
    for comp, mid in zip(components, metrics):
        baseline = "pre_launch_7d" if mid in ("M08","M07","M11") else "previous_7d"
        cards.append({
            "component": comp, "metric_id": mid, "time_window": "day",
            "dimension": None, "baseline": baseline,
        })
    return {"board_title": title, "matched_metrics": metrics, "cards": cards}


def _real_generate(input_text: str) -> tuple[str, int, int]:
    """REAL 模式：调用 OpenAI 兼容端点。返回 (content, prompt_tokens, completion_tokens)。"""
    system = _load_prompt()
    payload = {
        "model": _rt("llm_model"),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": input_text},
        ],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }
    with httpx.Client(timeout=LLM_TIMEOUT, verify=LLM_VERIFY_SSL) as client:
        resp = client.post(
            f"{_rt('llm_base_url').rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {_rt('llm_api_key')}", "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})
    return content, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)


def _write_trace(trace_id, session_id, scene, model, input_summary, output_text,
                 validated, prompt_tokens, completion_tokens, duration_ms, status,
                 retry_no, snapshot_version, evidence_refs=None):
    with get_conn() as con:
        con.execute("""INSERT OR REPLACE INTO trace_log
            (trace_id,session_id,scene,model,prompt_version,input_summary,output_json,validated,
             evidence_refs,prompt_tokens,completion_tokens,duration_ms,status,retry_no,snapshot_version)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", [
            trace_id, session_id, scene, model, PROMPT_VERSION,
            _redact(input_summary), _redact(output_text), validated,
            json.dumps(evidence_refs, ensure_ascii=False) if evidence_refs else None,
            prompt_tokens, completion_tokens, duration_ms, status, retry_no, snapshot_version,
        ])


def generate_board(input_text: str, session_id: str = None, snapshot_version: date = None) -> dict:
    """生成看板 JSON：含校验→重试1次→降级，全程写 Trace 与埋点。

    返回 {trace_id, board_json, validated, degraded, model, retries, prompt_tokens, completion_tokens}
    """
    trace_id = str(uuid.uuid4())
    session_id = session_id or trace_id
    real = is_real_mode()
    model = _rt("llm_model") if real else "mock"
    output_text = ""
    prompt_tokens = completion_tokens = 0
    status = "success"
    retries = 0
    validated = False
    board = None
    t0 = time.time()

    for attempt in range(2):  # 首次 + 重试1次
        try:
            if real:
                content, pt, ct = _real_generate(input_text)
                output_text = content
                prompt_tokens += pt
                completion_tokens += ct
                obj = json.loads(content)
            else:
                obj = _mock_generate(input_text)
                output_text = json.dumps(obj, ensure_ascii=False)
            ok, reason = validate_board_json(obj)
            if ok:
                validated = True
                board = obj
                break
            else:
                status = f"json_invalid:{reason}"
        except json.JSONDecodeError as e:
            status = f"json_parse_error:{str(e)[:80]}"
        except Exception as e:
            status = f"error:{type(e).__name__}:{str(e)[:80]}"
        retries = attempt + 1

    if not validated:
        # 降级：返回内置默认看板，保证功能可用（R2 降级策略）
        board = _mock_generate(input_text)
        status = "degraded"

    duration_ms = int((time.time() - t0) * 1000)
    _write_trace(trace_id, session_id, "generate", model, input_text, output_text,
                 validated, prompt_tokens, completion_tokens, duration_ms, status,
                 retries, snapshot_version)

    # 埋点
    with get_conn() as con:
        con.execute("INSERT INTO event_log (event_name,session_id,trace_id,payload_json) VALUES (?,?,?,?)",
                    ["model_call", session_id, trace_id,
                     json.dumps({"model": model, "status": status, "retries": retries}, ensure_ascii=False)])

    return {
        "trace_id": trace_id, "board_json": board, "validated": validated,
        "degraded": status == "degraded", "model": model, "retries": retries,
        "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
        "status": status, "prompt_version": PROMPT_VERSION,
    }


if __name__ == "__main__":
    print("real mode:", is_real_mode())
    r = generate_board("看看功能上线的效果", snapshot_version=date(2014, 7, 31))
    print(json.dumps(r, ensure_ascii=False, indent=2))
