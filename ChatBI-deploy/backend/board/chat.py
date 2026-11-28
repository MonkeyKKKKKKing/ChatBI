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
from ..config import LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, get_runtime_setting
from ..metrics.calculator import compute_all, compute_metric
from ..metrics.definitions import METRIC_DEFS
from ..ai.client import generate_board
from ..ai.chat_service import (
    classify_intent, load_history, save_message, chat_stream_reply,
    board_metrics_context,
)
from ..board.conversations import ensure_conversation, generate_title
from ..board.memory import active_memory_text

router = APIRouter(prefix="/api/chat", tags=["chat"])

METRIC_NAMES = {mid: d["name"] for mid, d in METRIC_DEFS.items()}


class ChatRequest(BaseModel):
    question: str
    session_id: str | None = None
    snapshot: str | None = None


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
        return {"component": comp, "metric_id": mid, "items": items[:8]}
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
        ensure_conversation(session_id)  # V4: 会话元数据（历史列表/标题）
        save_message(session_id, "user", req.question, msg_type="text")
        history = load_history(session_id)
        memory_ctx = active_memory_text()  # V4: 长期记忆注入
        yield _sse("intent", {"message": "正在理解您的分析意图…", "session_id": session_id})

        # ===== 意图分流（V2）：board 走看板链路；chat/followup 走自然对话 =====
        cls = classify_intent(req.question, history[:-1] if history else [])

        if cls["intent"] in ("chat", "followup"):
            # --- 自然对话分支：流式文字，不生成看板 ---
            trace_id = str(uuid.uuid4())
            yield _sse("chat_start", {"message": "", "session_id": session_id,
                                      "trace_id": trace_id, "intent": cls["intent"]})
            full = []
            try:
                for piece in chat_stream_reply(req.question, history, extra_system=memory_ctx):
                    full.append(piece)
                    yield _sse("text_delta", {"delta": piece, "session_id": session_id})
            except Exception as e:  # 模型故障降级为文字提示
                piece = f"（模型暂时不可用：{str(e)[:80]}。你可以直接输入数据问题，例如\"看看昨天GMV\"。）"
                full.append(piece)
                yield _sse("text_delta", {"delta": piece, "session_id": session_id})
            reply_text = "".join(full)
            duration_ms = int((time.time() - t0) * 1000)
            save_message(session_id, "assistant", reply_text, msg_type="text", trace_id=trace_id)
            with get_conn() as con:
                con.execute("INSERT INTO event_log (event_name,session_id,trace_id,payload_json) VALUES (?,?,?,?)",
                            ["model_call", session_id, trace_id,
                             json.dumps({"scene": "chat", "status": "success"}, ensure_ascii=False)])
            yield _sse("chat_done", {
                "session_id": session_id, "trace_id": trace_id, "intent": cls["intent"],
                "text": reply_text, "duration_ms": duration_ms,
            })
            _post_turn(session_id, req.question, reply_text)  # V4: 标题生成+记忆提炼
            return

        # --- 看板分支（原 V1 链路） ---
        # V3 追问调整：会话中已有看板时注入上下文，支持"把客单价换成漏斗"类调整指令
        with get_conn() as con:
            row = con.execute(
                "SELECT content FROM (SELECT content, ts FROM chat_messages"
                " WHERE session_id=? AND msg_type='board' ORDER BY ts DESC LIMIT 1)",
                [session_id]).fetchone()
        prev_ctx = ""
        if row:
            try:
                prev = json.loads(row[0])
                names = [c.get("name") or c.get("metric_id", "") for c in prev.get("cards", [])]
                prev_ctx = (f"\n\n【上一轮看板】「{prev.get('board_title', '')}」，"
                            f"包含：{'、'.join(n for n in names if n)}。"
                            "若用户要求调整（替换指标/增删卡片/换组件/换维度），请基于上一轮结果生成新看板；"
                            "若用户只是问新问题，忽略上一轮。")
            except Exception:
                prev_ctx = ""
        # Step 2: AI 生成 JSON（整体返回）
        result = generate_board(req.question + prev_ctx, session_id=session_id, snapshot_version=day)
        board = result["board_json"]

        # 拒答场景：无对应指标 → 转为自然对话解释可用指标，不硬出空看板
        if not board["cards"]:
            trace_id = result["trace_id"]
            metric_names = "、".join(f"{k} {v['name']}" for k, v in METRIC_DEFS.items() if k != "M14")
            guide = (f"用户问：{req.question}。系统没有该数据对应的注册指标。"
                     f"请礼貌解释，并列出目前支持的指标：{metric_names}。建议用户选其一。")
            yield _sse("chat_start", {"message": "", "session_id": session_id,
                                      "trace_id": trace_id, "intent": "chat"})
            full = []
            try:
                for piece in chat_stream_reply(guide, history):
                    full.append(piece)
                    yield _sse("text_delta", {"delta": piece, "session_id": session_id})
            except Exception:
                piece = f"抱歉，暂无\"{req.question}\"对应的指标看板。目前支持：{metric_names}。"
                full.append(piece)
                yield _sse("text_delta", {"delta": piece, "session_id": session_id})
            reply_text = "".join(full)
            duration_ms = int((time.time() - t0) * 1000)
            save_message(session_id, "assistant", reply_text, msg_type="text", trace_id=trace_id)
            yield _sse("chat_done", {
                "session_id": session_id, "trace_id": trace_id, "intent": "chat",
                "text": reply_text, "duration_ms": duration_ms,
            })
            _post_turn(session_id, req.question, reply_text)  # V4
            return

        # 漏斗组件去重：漏斗固定 浏览→加购→下单 口径，多张漏斗卡只保留第一张
        seen_funnel = False
        uniq = []
        for c in board["cards"]:
            if c["component"] == "funnel":
                if seen_funnel:
                    continue
                seen_funnel = True
            uniq.append(c)
        board["cards"] = uniq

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
        save_message(session_id, "assistant",
                     json.dumps({"board_title": board["board_title"], "cards": rendered}, ensure_ascii=False),
                     msg_type="board", trace_id=result["trace_id"])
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
        _post_turn(session_id, req.question, board["board_title"])  # V4
        return

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _post_turn(session_id: str, question: str, reply_brief: str):
    """每轮结束后的后台收尾（V4）：AI 自动生成标题 + 提炼长期记忆。任何失败不影响主链路。"""
    try:
        generate_title(session_id, question, reply_brief)
    except Exception:
        pass
    try:
        from .memory import extract_memory
        extract_memory(session_id=session_id)
    except Exception:
        pass


@router.post("/ask")
def ask_main_board(req: ChatRequest):
    """主看板 AI 直接提问（V3）：以主看板 14 指标真实值为上下文流式回答。

    AI 只能引用上下文中的数值，不得编造；流式 text_delta 输出。
    """
    day = req.snapshot or str(_latest_snapshot())
    session_id = req.session_id or str(uuid.uuid4())

    def stream():
        t0 = time.time()
        ensure_conversation(session_id)  # V4
        save_message(session_id, "user", req.question, msg_type="text")
        history = load_history(session_id)
        yield _sse("ask_start", {"session_id": session_id, "day": day})

        context = ("【主看板数据上下文】快照 " + day + " 的指标真实值：\n"
                   + board_metrics_context(day)
                   + "\n\n【回答要求】1) 分析原因时必须引用上下文中的具体数值和变化率"
                     "（如\"GMV 8649.88，较基线 +35.7%\"）作为证据；2) 禁止编造上下文以外的数字；"
                     "3) 上下文没有的数据要如实说明并建议用户在对话工作台生成看板查看。")
        mem = active_memory_text()
        if mem:
            context = mem + "\n\n" + context
        full = []
        try:
            for piece in chat_stream_reply(req.question, history, extra_system=context):
                full.append(piece)
                yield _sse("text_delta", {"delta": piece, "session_id": session_id})
        except Exception as e:
            piece = f"（模型暂时不可用：{str(e)[:80]}）"
            full.append(piece)
            yield _sse("text_delta", {"delta": piece, "session_id": session_id})
        reply_text = "".join(full)
        duration_ms = int((time.time() - t0) * 1000)
        trace_id = str(uuid.uuid4())
        save_message(session_id, "assistant", reply_text, msg_type="text", trace_id=trace_id)
        with get_conn() as con:
            con.execute("INSERT INTO event_log (event_name,session_id,trace_id,payload_json) VALUES (?,?,?,?)",
                        ["board_ask", session_id, trace_id,
                         json.dumps({"duration_ms": duration_ms, "day": day}, ensure_ascii=False)])
        yield _sse("ask_done", {"session_id": session_id, "trace_id": trace_id,
                                "text": reply_text, "duration_ms": duration_ms})
        _post_turn(session_id, req.question, reply_text)  # V4
        return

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


@router.get("/history/{session_id}")
def history(session_id: str, limit: int = 50):
    """会话消息历史（前端刷新恢复用）。"""
    with get_conn() as con:
        rows = con.execute(
            "SELECT role, content, msg_type, trace_id, ts FROM ("
            "  SELECT role, content, msg_type, trace_id, ts FROM chat_messages"
            "  WHERE session_id=? ORDER BY ts DESC LIMIT ?"
            ") ORDER BY ts ASC", [session_id, limit]).fetchall()
    return {"session_id": session_id,
            "messages": [{"role": r[0], "content": r[1], "type": r[2],
                          "trace_id": r[3], "ts": str(r[4])} for r in rows]}


@router.get("/model-status")
def model_status():
    model = get_runtime_setting("llm_model")
    base_url = get_runtime_setting("llm_base_url")
    api_key = get_runtime_setting("llm_api_key")
    return {"mode": "real" if (api_key and base_url and model) else "mock",
            "model": model or "mock", "base_url_set": bool(base_url)}
