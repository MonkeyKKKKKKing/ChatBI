"""会话管理（V4）：历史对话列表、AI 自动标题、归档、删除。

- 标题在首轮 AI 回复后由 LLM 自动生成（失败回退为提问前 14 字）
- 归档为软删除，可在设置里恢复或彻底删除
"""
import json
import uuid
from fastapi import APIRouter
from pydantic import BaseModel
from ..db import get_conn
from ..config import PROMPTS_DIR
from ..ai.llm import call_llm_json, is_ready

router = APIRouter(prefix="/api/conversations", tags=["conversations"])

TITLE_PROMPT_FILE = PROMPTS_DIR / "title_v1.0.0.md"


def ensure_conversation(session_id: str) -> bool:
    """确保会话元数据存在；新建返回 True。"""
    with get_conn() as con:
        row = con.execute("SELECT id FROM conversations WHERE id=?", [session_id]).fetchone()
        if row:
            con.execute("UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?", [session_id])
            return False
        con.execute("INSERT INTO conversations (id) VALUES (?)", [session_id])
    return True


def generate_title(session_id: str, question: str, reply_brief: str = ""):
    """首轮回复后生成标题（LLM 失败回退截断）。幂等：已有标题不覆盖。"""
    with get_conn() as con:
        row = con.execute("SELECT title FROM conversations WHERE id=?", [session_id]).fetchone()
        if not row or row[0]:
            return
    title = None
    if is_ready():
        try:
            system = TITLE_PROMPT_FILE.read_text(encoding="utf-8")
            user = f"用户提问：{question[:200]}\nAI回复摘要：{reply_brief[:200] or '（无）'}"
            resp = call_llm_json(system, user, temperature=0.3)
            t = str(resp.get("title") or resp.get("text") or "").strip()
            if isinstance(resp, dict) and not t:
                # 兼容模型直接返回字符串的场景
                t = str(resp).strip()
            if t and len(t) <= 30:
                title = t[:20]
        except Exception:
            title = None
    if not title:
        title = question.strip()[:14] or "新对话"
    with get_conn() as con:
        con.execute("UPDATE conversations SET title=?, updated_at=CURRENT_TIMESTAMP WHERE id=? AND (title IS NULL OR title='')",
                    [title, session_id])


class ConvUpdate(BaseModel):
    title: str = None
    archived: bool = None


@router.get("")
def list_conversations(archived: bool = False, limit: int = 500):
    with get_conn() as con:
        rows = con.execute(
            "SELECT c.id, COALESCE(c.title,'新对话'), c.archived, c.created_at, c.updated_at,"
            " (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id=c.id) AS msg_cnt"
            " FROM conversations c WHERE c.archived=? ORDER BY c.updated_at DESC LIMIT ?",
            [archived, limit]).fetchall()
    return {"conversations": [
        {"id": r[0], "title": r[1], "archived": r[2], "messages": r[5],
         "created_at": str(r[3]), "updated_at": str(r[4])} for r in rows]}


@router.post("")
def create_conversation():
    sid = str(uuid.uuid4())
    with get_conn() as con:
        con.execute("INSERT INTO conversations (id) VALUES (?)", [sid])  # title 留 NULL，首轮后 AI 自动生成
    return {"id": sid, "title": "新对话"}


@router.patch("/{conv_id}")
def update_conversation(conv_id: str, req: ConvUpdate):
    with get_conn() as con:
        row = con.execute("SELECT id FROM conversations WHERE id=?", [conv_id]).fetchone()
        if not row:
            return {"ok": False, "message": "会话不存在"}
        if req.title is not None:
            con.execute("UPDATE conversations SET title=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                        [req.title[:30], conv_id])
        if req.archived is not None:
            con.execute("UPDATE conversations SET archived=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                        [req.archived, conv_id])
    return {"ok": True}


@router.delete("/{conv_id}")
def delete_conversation(conv_id: str):
    with get_conn() as con:
        con.execute("DELETE FROM chat_messages WHERE session_id=?", [conv_id])
        con.execute("DELETE FROM conversations WHERE id=?", [conv_id])
        con.execute("DELETE FROM sessions WHERE id=?", [conv_id])
    return {"ok": True}


@router.post("/delete-all")
def delete_all():
    """危险区：彻底删除所有会话与消息。"""
    with get_conn() as con:
        con.execute("DELETE FROM chat_messages")
        con.execute("DELETE FROM conversations")
        con.execute("DELETE FROM sessions")
    return {"ok": True}


@router.post("/archive-all")
def archive_all():
    with get_conn() as con:
        con.execute("UPDATE conversations SET archived=TRUE, updated_at=CURRENT_TIMESTAMP")
    return {"ok": True}
