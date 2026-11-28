"""对话服务（V2）：意图分流 + 自然对话 + 多轮记忆。

三类意图：
- board：需要查数据 → 走原看板生成链路（chat.py）
- chat / followup：闲聊/追问 → 流式文字回答（分析师人设），不编造数值
意图分类失败一律降级为 board，保持 V1 行为不变。
"""
import json
import uuid
import time
from ..db import get_conn
from ..config import PROMPTS_DIR, get_runtime_setting
from .llm import call_llm_json, call_llm_stream_text, LLMUnavailable

INTENT_PROMPT_FILE = PROMPTS_DIR / "intent_v1.0.0.md"
CHAT_PROMPT_FILE = PROMPTS_DIR / "chat_v1.0.0.md"
CHAT_PROMPT_VERSION = "v1.0.0"
# V5: 由 8 放宽到 16——GLM-4-Flash 上下文 128k，16 条历史足以支撑长对话不"失忆"
HISTORY_LIMIT = 16

VALID_INTENTS = {"board", "chat", "followup"}


def load_history(session_id: str, limit: int = HISTORY_LIMIT) -> list:
    """读取最近 N 条消息（时间正序），供多轮上下文。"""
    with get_conn() as con:
        rows = con.execute(
            "SELECT role, content FROM ("
            "  SELECT role, content, ts FROM chat_messages WHERE session_id=?"
            "  ORDER BY ts DESC LIMIT ?"
            ") ORDER BY ts ASC", [session_id, limit]).fetchall()
    return [{"role": r, "content": c} for r, c in rows]


def save_message(session_id: str, role: str, content: str,
                 msg_type: str = "text", trace_id: str = None):
    with get_conn() as con:
        con.execute("INSERT INTO chat_messages (session_id, role, content, msg_type, trace_id) VALUES (?,?,?,?,?)",
                    [session_id, role, content, msg_type, trace_id])


def classify_intent(question: str, history: list) -> dict:
    """意图分类。真实模型失败时降级为 board（保持 V1 行为）。"""
    system = INTENT_PROMPT_FILE.read_text(encoding="utf-8")
    hist_text = "\n".join(f"[{m['role']}] {m['content'][:120]}" for m in history) or "（无）"
    user = f"最近对话：\n{hist_text}\n\n当前输入：{question}"
    t0 = time.time()
    try:
        obj = call_llm_json(system, user, temperature=0)
        intent = obj.get("intent")
        if intent not in VALID_INTENTS:
            intent = "board"
        return {"intent": intent, "degraded": False}
    except LLMUnavailable:
        return {"intent": "board", "degraded": True}


def _mock_chat_reply(question: str, history: list) -> str:
    """无 Key 时的兜底回复：说明能力，不编造。"""
    return ("你好，我是本系统的数据分析师助手。当前未配置大模型 Key，"
            "暂无法自然对话；你可以直接输入数据问题（如\"看看昨天GMV\"），"
            "系统会用内置规则生成看板。配置 Key 后我就能像同事一样和你聊天了。")


def board_metrics_context(day: str) -> str:
    """构造主看板指标上下文文本：14 指标当日真实值，供 AI 引用（防编造）。"""
    from ..metrics.calculator import compute_all
    rows = compute_all(day)
    lines = []
    for m in rows:
        if m["metric_id"] == "M14":
            continue
        v = m["value"]
        v_str = "分布：" + "、".join(f"{k}={vv:.2%}" for k, vv in v.items()) if isinstance(v, dict) \
            else ("暂无数据（数据尚未生成）" if v is None else str(v))
        cr = m.get("change_rate")
        cr_str = f"较基线{cr:+.1%}" if isinstance(cr, (int, float)) else ("无涨跌参考" if v is None else "无基线")
        lines.append(f"{m['metric_id']} {m['name']}={v_str}（{cr_str}，口径 {m['caliber_tag']}）")
    return "\n".join(lines)


def chat_stream_reply(question: str, history: list, extra_system: str = ""):
    """流式生成闲聊/追问回复。yield 文本增量；extra_system 追加数据上下文（主看板提问用）。"""
    system = CHAT_PROMPT_FILE.read_text(encoding="utf-8")
    if extra_system:
        system = system + "\n\n" + extra_system
    if not get_runtime_setting("llm_api_key"):
        yield _mock_chat_reply(question, history)
        return
    messages = history + [{"role": "user", "content": question}]
    collected = []
    for piece in call_llm_stream_text(system, messages, temperature=0.6):
        collected.append(piece)
        yield piece
    if not collected:  # 空响应兜底
        yield "抱歉，我这边没有生成出回复，请再问一次。"
