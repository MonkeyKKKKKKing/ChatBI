"""M12 快照边界回归：数据最后一天次日复用率必须返回 None，不得误算为 0/-100%。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient
from backend.main import app
from backend.db import get_conn
from backend.metrics.calculator import compute_metric

client = TestClient(app)


def test_m12_last_day_is_none_not_zero():
    with get_conn() as con:
        last = con.execute("SELECT MAX(event_date) FROM events").fetchone()[0]
        r = compute_metric(con, "M12", last)
    assert r["value"] is None, f"最后一天 M12 应为 None，实际 {r['value']}"
    assert r["change_rate"] is None


def test_m12_earlier_day_still_number():
    with get_conn() as con:
        last = con.execute("SELECT MAX(event_date) FROM events").fetchone()[0]
        from datetime import date, timedelta
        r = compute_metric(con, "M12", last - timedelta(days=3))
    assert isinstance(r["value"], (int, float))


def test_main_board_m12_null_renderable():
    """主看板 API 里 M12 value 为 null 时前端可渲染（不做 -100% 展示）。"""
    resp = client.get("/api/board/main")
    assert resp.status_code == 200
    data = resp.json()
    m12 = None
    for items in data["sections"].values():
        for m in items:
            if isinstance(m, dict) and m.get("metric_id") == "M12":
                m12 = m
    assert m12 is not None, "主看板应包含 M12 卡片"
    assert m12["value"] is None, f"快照最后一天 M12 应为 None，实际 {m12['value']}"
    assert m12["change_rate"] is None
