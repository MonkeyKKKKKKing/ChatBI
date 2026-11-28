"""FastAPI 后端：Step 0-3 仅需数据导入、指标查询、主看板数据接口。
Step 4+ 的 AI 接口（BYOK/对话/解读/反馈）在拿到 API Key 后实现。
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from datetime import date, timedelta
from .db import init_db, get_conn
from .metrics.calculator import compute_all
from .data_pipeline.importer import import_day, import_all, ValidationError
from .board.chat import router as chat_router
from .board.board_ops import router as board_ops_router
from .board.feedback import router as feedback_router
from .config import CORS_ORIGINS

app = FastAPI(title="AI 数据看板", version="0.1.0")
app.include_router(chat_router)
app.include_router(board_ops_router)
app.include_router(feedback_router)
# 云部署：允许来源来自环境变量；本地开发默认 localhost。生产禁用通配符。
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS,
                   allow_methods=["*"], allow_headers=["*"])


def _ensure_data():
    """启动自愈：无有效快照时自动全量回放。

    云主机（如 Render 免费层）文件系统临时，重启后 DuckDB 可能为空；
    Dockerfile 已把预构建库与日文件打进镜像，正常启动秒级完成。
    只有镜像内数据意外丢失时才触发重建（约 15s），保证 /ready 始终可用。
    """
    init_db()
    with get_conn() as con:
        n = con.execute("SELECT COUNT(*) FROM snapshots WHERE is_valid=TRUE").fetchone()[0]
    if n == 0:
        import_all(progress_every=0)


@app.on_event("startup")
def startup():
    _ensure_data()

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/ready")
def ready():
    with get_conn() as con:
        n = con.execute("SELECT COUNT(*) FROM snapshots WHERE is_valid=TRUE").fetchone()[0]
    return {"ready": n > 0, "snapshots": n}

@app.get("/api/data/latest")
def latest_snapshot():
    with get_conn() as con:
        row = con.execute("SELECT version, row_count FROM snapshots WHERE is_valid=TRUE ORDER BY version DESC LIMIT 1").fetchone()
    if not row:
        raise HTTPException(404, "暂无有效数据快照")
    return {"version": str(row[0])[:10], "row_count": row[1]}

@app.post("/api/data/import")
def import_data(day: str):
    try:
        return import_day(day)
    except ValidationError as e:
        raise HTTPException(400, str(e))

@app.get("/api/metrics")
def metrics(day: str = None):
    if day is None:
        with get_conn() as con:
            row = con.execute("SELECT version FROM snapshots WHERE is_valid=TRUE ORDER BY version DESC LIMIT 1").fetchone()
            if not row:
                raise HTTPException(404, "暂无数据")
            day = str(row[0])[:10]
    return {"date": day, "metrics": compute_all(day)}

@app.get("/api/metrics/distribution")
def metrics_distribution(metric: str = "M11", day: str = None):
    """分布类指标（M11 子功能采纳分布）取数。"""
    from .metrics.calculator import compute_metric
    if day is None:
        with get_conn() as con:
            row = con.execute("SELECT version FROM snapshots WHERE is_valid=TRUE ORDER BY version DESC LIMIT 1").fetchone()
            day = str(row[0])[:10]
    with get_conn() as con:
        r = compute_metric(con, metric, date.fromisoformat(day))
    v = r["value"]
    return {"metric": metric, "day": day,
            "distribution": v if isinstance(v, dict) else {}, "caliber_tag": r["caliber_tag"]}

@app.get("/api/board/main")
def main_board():
    """主看板数据：3 区布局所需的全部指标 + 快照信息"""
    with get_conn() as con:
        row = con.execute("SELECT version FROM snapshots WHERE is_valid=TRUE ORDER BY version DESC LIMIT 1").fetchone()
        if not row:
            return JSONResponse({"error": "empty", "message": "暂无数据，请先导入"}, status_code=404)
        day = str(row[0])[:10]
    all_metrics = compute_all(day)
    return {
        "snapshot": day,
        "launch_date": "2014-05-15",
        "sections": {
            "order": [m for m in all_metrics if m["metric_id"] in ("M01","M02","M03","M04")],
            "user": [m for m in all_metrics if m["metric_id"] in ("M05","M06","M07","M08","M09","M10","M11","M12","M13")],
        },
        "ai_area": {"status": "idle", "hint": "点击生成解读（Step 6 实现）"},
    }
