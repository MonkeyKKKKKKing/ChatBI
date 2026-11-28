"""用户长期记忆（V4）：AI 自动提炼用户习惯/偏好，对话时注入 system，设置里可管理。

- 提炼：memory_extract_v1.0.0 提示词，从最近对话提炼，与已有记忆去重
- 注入：chat/ask 的 system 追加【用户长期记忆】段
- 管理：查看/手动添加/编辑/停用/删除/清空
"""
import json
from fastapi import APIRouter
from pydantic import BaseModel
from ..db import get_conn
from ..config import PROMPTS_DIR
from ..ai.llm import call_llm_json, is_ready

router = APIRouter(prefix="/api/memory", tags=["memory"])

MEMORY_PROMPT_FILE = PROMPTS_DIR / "memory_extract_v1.0.0.md"


# V5: 由 10 放宽到 20——每条记忆 ≤200 字，注入 token 极小，无需苛刻限制
def active_memory_text(limit: int = 20) -> str:
    """构造注入 system 的记忆文本；无记忆返回空串。"""
    with get_conn() as con:
        rows = con.execute(
            "SELECT content FROM user_memory WHERE active=TRUE ORDER BY updated_at DESC LIMIT ?",
            [limit]).fetchall()
    if not rows:
        return ""
    items = "\n".join(f"- {r[0]}" for r in rows)
    return f"【用户长期记忆】（了解这些用户习惯，回答时自然贴合，不必逐条复述）\n{items}"


@router.get("")
def list_memory():
    with get_conn() as con:
        rows = con.execute(
            "SELECT id, content, source, active, created_at, updated_at FROM user_memory"
            " ORDER BY active DESC, updated_at DESC").fetchall()
    return {"memories": [
        {"id": r[0], "content": r[1], "source": r[2], "active": r[3],
         "created_at": str(r[4]), "updated_at": str(r[5])} for r in rows]}


class MemoryIn(BaseModel):
    content: str


@router.post("")
def add_memory(req: MemoryIn):
    content = req.content.strip()[:200]
    if not content:
        return {"ok": False, "message": "内容不能为空"}
    with get_conn() as con:
        dup = con.execute("SELECT id FROM user_memory WHERE content=?", [content]).fetchone()
        if dup:
            return {"ok": False, "message": "已存在相同记忆"}
        con.execute("INSERT INTO user_memory (content, source) VALUES (?, 'user')", [content])
    return {"ok": True}


class MemoryUpdate(BaseModel):
    content: str = None
    active: bool = None


@router.put("/{memory_id}")
def update_memory(memory_id: int, req: MemoryUpdate):
    with get_conn() as con:
        if req.content is not None:
            con.execute("UPDATE user_memory SET content=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                        [req.content.strip()[:200], memory_id])
        if req.active is not None:
            con.execute("UPDATE user_memory SET active=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                        [req.active, memory_id])
    return {"ok": True}


@router.delete("/{memory_id}")
def delete_memory(memory_id: int):
    with get_conn() as con:
        con.execute("DELETE FROM user_memory WHERE id=?", [memory_id])
    return {"ok": True}


@router.post("/clear")
def clear_memory():
    with get_conn() as con:
        con.execute("DELETE FROM user_memory")
    return {"ok": True}


@router.post("/extract")
def extract_memory(session_id: str = None):
    """AI 自动提炼：从指定会话（或全局最近对话）提炼新习惯并入库存重。"""
    if not is_ready():
        return {"ok": False, "message": "未配置模型 Key，无法自动提炼", "added": 0}
    with get_conn() as con:
        if session_id:
            rows = con.execute(
                "SELECT role, content FROM (SELECT role, content, ts FROM chat_messages"
                " WHERE session_id=? ORDER BY ts DESC LIMIT 10) ORDER BY ts ASC",
                [session_id]).fetchall()
        else:
            rows = con.execute(
                "SELECT role, content FROM (SELECT role, content, ts FROM chat_messages"
                " ORDER BY ts DESC LIMIT 10) ORDER BY ts ASC").fetchall()
        existing = [r[0] for r in con.execute(
            "SELECT content FROM user_memory WHERE active=TRUE").fetchall()]
    if len(rows) < 2:
        return {"ok": True, "added": 0, "message": "对话轮次不足，暂不提炼"}
    convo = "\n".join(f"[{r}] {c[:150]}" for r, c in rows)
    system = MEMORY_PROMPT_FILE.read_text(encoding="utf-8")
    user = f"已有记忆（不要重复提炼）：\n{json.dumps(existing, ensure_ascii=False)}\n\n最近对话：\n{convo}"
    try:
        obj = call_llm_json(system, user, temperature=0)
    except Exception as e:
        return {"ok": False, "message": f"提炼失败：{str(e)[:80]}", "added": 0}
    memories = obj.get("memories") if isinstance(obj, dict) else None
    if not isinstance(memories, list):
        return {"ok": True, "added": 0}
    added = 0
    with get_conn() as con:
        for m in memories[:5]:
            m = str(m).strip()[:200]
            if not m or m in existing:
                continue
            dup = con.execute("SELECT id FROM user_memory WHERE content=?", [m]).fetchone()
            if dup:
                continue
            con.execute("INSERT INTO user_memory (content, source) VALUES (?, 'ai')", [m])
            added += 1
    return {"ok": True, "added": added, "memories": [str(m) for m in memories[:5]]}
