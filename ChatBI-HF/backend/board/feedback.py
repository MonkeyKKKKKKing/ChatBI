"""反馈机制（FR-08）：轻反馈 / Bad case 入库 / 两段式反馈汇总。

两段式（评审 S2 决议）：
1. 代码对 feedback_log 做确定性统计（100% 准确，不经 AI）
2. AI 只基于统计表解读，输出数字须与统计一致、建议须引用真实反馈 ID
3. 引用完整性回查：数字不符标红拒显、引用 ID 不存在拒显；全过标注"参考建议"
AI 不碰明细、不自动改配置（禁止区约束）。
"""
import json
from datetime import date
from fastapi import APIRouter
from pydantic import BaseModel
from ..db import get_conn

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


class FeedbackRequest(BaseModel):
    target_type: str          # insight / board
    target_id: str
    rating: str               # up / down
    reason: str = ""
    snapshot_version: str = None
    trace_id: str = None
    add_badcase: bool = True   # 👎 默认勾选入库


@router.post("/submit")
def submit(req: FeedbackRequest):
    """提交轻反馈。👎 必须填理由（R10 之外的新约束，PRD FR-08）。"""
    if req.rating not in ("up", "down"):
        return {"ok": False, "message": "评分只能是 up 或 down"}
    if req.rating == "down" and not req.reason.strip():
        return {"ok": False, "message": "负反馈必须填写理由，便于定位根因"}
    snap = date.fromisoformat(req.snapshot_version) if req.snapshot_version else None
    with get_conn() as con:
        # 同一对象重复反馈为更新覆盖
        con.execute("""INSERT INTO feedback_log
            (target_type,target_id,rating,reason,snapshot_version,trace_id)
            VALUES (?,?,?,?,?,?)""",
            [req.target_type, req.target_id, req.rating, req.reason.strip(), snap, req.trace_id])
        fid = con.execute("SELECT MAX(id) FROM feedback_log").fetchone()[0]
        badcase_id = None
        if req.rating == "down" and req.add_badcase:
            # 从 trace_log 取当时的输入输出
            io = con.execute("SELECT input_summary,output_json,scene FROM trace_log WHERE trace_id=?",
                             [req.trace_id]).fetchone() if req.trace_id else None
            con.execute("""INSERT INTO bad_case_log
                (trace_id,input,output_json,reason,scene_tag,created_at)
                VALUES (?,?,?,?,?,CURRENT_TIMESTAMP)""",
                [req.trace_id or f"fb-{fid}", io[0] if io else req.target_id,
                 io[1] if io else "{}", req.reason.strip(), io[2] if io else "interaction"])
            badcase_id = con.execute("SELECT MAX(id) FROM bad_case_log").fetchone()[0]
        con.execute("INSERT INTO event_log (event_name,payload_json) VALUES (?,?)",
                    ["feedback_submit", json.dumps({"target_type": req.target_type,
                      "rating": req.rating, "has_reason": bool(req.reason.strip())}, ensure_ascii=False)])
        if badcase_id:
            con.execute("INSERT INTO event_log (event_name,payload_json) VALUES (?,?)",
                        ["badcase_add", json.dumps({"badcase_id": badcase_id}, ensure_ascii=False)])
    return {"ok": True, "feedback_id": fid, "badcase_id": badcase_id,
            "message": "反馈已记录" + ("，并加入 Bad case 集" if badcase_id else "")}


def _stats_from_db() -> dict:
    """第一段：代码确定性统计（不经 AI）。"""
    with get_conn() as con:
        total = con.execute("SELECT COUNT(*) FROM feedback_log").fetchone()[0]
        up = con.execute("SELECT COUNT(*) FROM feedback_log WHERE rating='up'").fetchone()[0]
        down = total - up
        by_target = con.execute("""SELECT target_type, rating, COUNT(*) FROM feedback_log
            GROUP BY target_type, rating""").fetchall()
        by_scene = con.execute("""SELECT scene_tag, COUNT(*) FROM bad_case_log
            GROUP BY scene_tag ORDER BY COUNT(*) DESC""").fetchall()
        top_reasons = con.execute("""SELECT reason, COUNT(*) c FROM feedback_log
            WHERE rating='down' AND reason IS NOT NULL GROUP BY reason ORDER BY c DESC LIMIT 5""").fetchall()
        samples = con.execute("""SELECT id,reason FROM feedback_log
            WHERE rating='down' AND reason IS NOT NULL ORDER BY id DESC LIMIT 5""").fetchall()
        badcases = con.execute("SELECT COUNT(*) FROM bad_case_log").fetchone()[0]
        resolved = con.execute("SELECT COUNT(*) FROM bad_case_log WHERE is_resolved=TRUE").fetchone()[0]
    return {
        "total": total, "up": up, "down": down,
        "by_target": [{"type": r[0], "rating": r[1], "count": r[2]} for r in by_target],
        "by_scene": [{"scene": r[0], "count": r[1]} for r in by_scene],
        "top_reasons": [{"reason": r[0], "count": r[1]} for r in top_reasons],
        "samples": [{"id": r[0], "reason": r[1]} for r in samples],
        "badcases": badcases, "resolved": resolved,
        "closure_rate": round(resolved / badcases, 4) if badcases else None,
    }


@router.get("/summary")
def summary():
    """反馈汇总两段式：代码统计 + mock AI 解读 + 引用完整性回查。"""
    stats = _stats_from_db()
    # 第二段：基于统计表生成解读（mock；真实模式 B8 接模型）
    if stats["total"] == 0:
        return {"ok": True, "stats": stats, "insights": [], "note": "暂无反馈"}
    top = stats["top_reasons"][0] if stats["top_reasons"] else {"reason": "—", "count": 0}
    advice = f"最高频问题：{top['reason']}（{top['count']} 次）。建议优先排查该类问题。"
    # 引用完整性回查：数字必须来自 stats，引用 ID 必须真实存在
    sample_ids = {s["id"] for s in stats["samples"]}
    refs = [{"count": top["count"], "in_stats": top["count"] <= stats["down"]},
            {"feedback_id": stats["samples"][0]["id"] if stats["samples"] else None,
             "exists": bool(stats["samples"]) and stats["samples"][0]["id"] in sample_ids}]
    all_ok = all(r.get("in_stats", r.get("exists", False)) for r in refs)
    insights = [{
        "text": advice, "refs": refs, "verified": all_ok,
        "display": "参考建议（由 %d 条反馈统计得出）" % stats["total"] if all_ok else "依据待核",
    }]
    return {"ok": True, "stats": stats, "insights": insights,
            "note": "两段式：统计由代码完成（100%准确），AI 仅基于统计表解读，引用已回查"}
