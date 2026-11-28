"""对话生成临时看板 API：SSE 五阶段流式展示。

AI 整体返回 JSON（client.generate_board），服务端按五阶段推送事件给前端渐进渲染。
不需要真实 Key 时用 mock 模式，接口行为完全一致。
"""
import json
import uuid
import time
from datetime import date, timedelta
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from ..db import get_conn
from ..config import LLM_BASE_URL, LLM_API_KEY, LLM_MODEL
from ..metrics.calculator import compute_all, compute_metric
from ..metrics.definitions import METRIC_DEFS
from ..ai.client import generate_board

router = APIRouter(prefix="/api/chat", tags=["chat"])

METRIC_NAMES = {mid: d["name"] for mid, d in METRIC_DEFS.items()}


class ChatRequest(BaseModel):
    question: str
    session_id: str = None
    snapshot: str = None


def _latest_snapshot() -> date:
    with get_conn() as con:
        row = con.execute("SELECT version FROM snapshots WHERE is_valid=TRUE ORDER BY version DESC LIMIT 1").fetchone()
    return date.fromisoformat(str(row[0])[:10]) if row else date.today()


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _value_for_card(card: dict, day: date, con):
    """按卡片契约取数，返回组件 props。"""
    mid = card["metric_id"]
    comp = card["component"]
    if comp == "distribution":
        r = compute_metric(con, "M11", day)
        v = r["value"]
        items = [{"label": k, "ratio": vv} for k, vv in (v.items() if isinstance(v, dict) else [])]
        return {"component": comp, "metric_id": mid, "items": items[:6]}
    r = compute_metric(con, mid, day)
    base = {"component": comp, "metric_id": mid, "name": METRIC_NAMES.get(mid, mid),
            "value": r["value"], "baseline": r["baseline"], "change_rate": r["change_rate"],
            "caliber_tag": r["caliber_tag"]}
    if comp == "trend":
        series = []
        for i in range(6, -1, -1):
            d = day - timedelta(days=i)
            series.append({"date": str(d), "value": compute_metric(con, mid, d)["value"]})
        base["series"] = series
    if comp == "funnel":
        # 漏斗固定：view → add_to_cart → purchase，同一天同一口径直接按事件数计数
        # （不能混用 M05 日活/M13 7日滚动，否则口径不可比、出现加购>浏览的错误）
        counts = {}
        for ev_name in ("view", "add_to_cart", "purchase"):
            counts[ev_name] = con.execute(
                "SELECT COUNT(*) FROM events WHERE event_date=? AND event_name=?",
                [day, ev_name]).fetchone()[0]
        steps = []
        labels = [("浏览", "view"), ("加购", "add_to_cart"), ("下单", "purchase")]
        for i, (label, ev_name) in enumerate(labels):
            v = counts[ev_name]
            rate = None if i == 0 else round(v / counts[labels[i-1][1]], 4) if counts[labels[i-1][1]] else 0
            steps.append({"name": label, "value": v, "rate": rate})
        base["steps"] = steps
    if comp == "compare_bar":
        base["groups"] = [{"label": "基线", "value": r["baseline"] or 0},
                          {"label": "当前", "value": r["value"]}]
    if comp == "table":
        base["columns"] = ["指标", "当前值", "基线", "变化率"]
        base["rows"] = [[METRIC_NAMES.get(mid, mid), r["value"], r["baseline"], r["change_rate"]]]
    return base


@router.post("/generate")
def generate(req: ChatRequest):
    day = date.fromisoformat(req.snapshot) if req.snapshot else _latest_snapshot()
    session_id = req.session_id or str(uuid.uuid4())

    def stream():
        t0 = time.time()
        yield _sse("intent", {"message": "正在理解您的分析意图…", "session_id": session_id})

        # Step 2: AI 生成 JSON（整体返回）
        result = generate_board(req.question, session_id=session_id, snapshot_version=day)
        board = result["board_json"]
        cards_meta = [{"metric_id": c["metric_id"], "name": METRIC_NAMES.get(c["metric_id"]),
                       "component": c["component"], "time_window": c.get("time_window", "day")}
                      for c in board["cards"]]
        yield _sse("metrics_ready", {
            "message": "指标已确定，先给您看命中的指标",
            "board_title": board["board_title"], "cards": cards_meta,
            "trace_id": result["trace_id"], "degraded": result["degraded"],
        })

        # Step 3: 逐卡片取数渲染
        with get_conn() as con:
            rendered = []
            for idx, card in enumerate(board["cards"]):
                props = _value_for_card(card, day, con)
                rendered.append(props)
                yield _sse("data_loading", {
                    "message": f"取数渲染中 {idx+1}/{len(board['cards'])}",
                    "index": idx, "card": props,
                })

        # Step 4: 解读占位（B6 实现真正解读；此阶段先推事件保证五阶段协议完整）
        yield _sse("insight", {
            "message": "AI 正在解读…（解读功能 B6 接入）",
            "status": "pending", "trace_id": result["trace_id"],
        })

        # Step 5: 完成
        duration_ms = int((time.time() - t0) * 1000)
        with get_conn() as con:
            con.execute("INSERT INTO event_log (event_name,session_id,trace_id,payload_json) VALUES (?,?,?,?)",
                        ["board_generate_done", session_id, result["trace_id"],
                         json.dumps({"duration_ms": duration_ms, "success": True,
                                     "matched_metrics": board["matched_metrics"]}, ensure_ascii=False)])
            con.execute("INSERT OR REPLACE INTO sessions (id,input_text,output_json,snapshot_version,trace_id) VALUES (?,?,?,?,?)",
                        [session_id, req.question, json.dumps(board, ensure_ascii=False), day, result["trace_id"]])
        for stage in ("intent", "metrics_ready", "data_loading", "insight"):
            with get_conn() as con:
                con.execute("INSERT INTO event_log (event_name,session_id,trace_id,payload_json) VALUES (?,?,?,?)",
                            ["stream_stage", session_id, result["trace_id"],
                             json.dumps({"stage": stage}, ensure_ascii=False)])
        yield _sse("done", {
            "message": "完成", "session_id": session_id, "trace_id": result["trace_id"],
            "snapshot": str(day), "duration_ms": duration_ms,
            "model": result["model"], "prompt_version": result["prompt_version"],
            "board": {"title": board["board_title"], "cards": rendered},
        })

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/interpret")
def interpret_endpoint(body: dict):
    """AI 解读：临时看板自动触发 / 主看板点击触发，都走同一入口。"""
    from ..ai.insight import interpret
    day = body.get("day")
    if not day:
        day = str(_latest_snapshot())
    return interpret(day, question=body.get("question"),
                     session_id=body.get("session_id"),
                     allow_draft=bool(body.get("allow_draft", False)))


@router.get("/interpret/verify")
def verify_endpoint(day: str = None, metric_id: str = "M01"):
    """终极溯源：点任意数字，返回该指标的计算 SQL、口径、快照版本。"""
    from ..db import get_conn
    from ..metrics.definitions import METRIC_DEFS
    day = day or str(_latest_snapshot())
    with get_conn() as con:
        r = compute_metric(con, metric_id, date.fromisoformat(day))
        snap = con.execute("SELECT version,row_count,created_at FROM snapshots WHERE version=?",
                           [date.fromisoformat(day)]).fetchone()
    d = METRIC_DEFS.get(metric_id, {})
    return {
        "metric_id": metric_id, "name": r["name"], "day": day,
        "value": r["value"], "baseline": r["baseline"], "change_rate": r["change_rate"],
        "caliber": r["caliber_tag"], "note": d.get("note"), "sql": d.get("sql"),
        "snapshot": {"version": str(snap[0])[:10], "row_count": snap[1], "created_at": str(snap[2])} if snap else None,
    }


@router.get("/model-status")
def model_status():
    return {"mode": "real" if (LLM_API_KEY and LLM_BASE_URL and LLM_MODEL) else "mock",
            "model": LLM_MODEL or "mock", "base_url_set": bool(LLM_BASE_URL)}
