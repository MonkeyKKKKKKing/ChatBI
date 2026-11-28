"""指标计算层：按 DRD 口径从 DuckDB 计算，写入 metric_results。
AI 不参与计算——这是代码层职责（决策 D5）。
"""
from datetime import date, timedelta
from ..db import get_conn
from .definitions import METRIC_DEFS, LAUNCH_DATE


def _run_sql(con, sql, day):
    """根据 SQL 中占位符数量绑定参数"""
    n = sql.count("?")
    params = [day] * n
    return con.execute(sql, params).fetchall()


def _data_last_day(con):
    """数据集最后一天。不做进程级缓存：不同连接可能指向不同库
    （如黄金数据集临时库），缓存会跨库污染（对账测试曾抓到此 bug）。"""
    row = con.execute("SELECT MAX(event_date) FROM events").fetchone()
    return row[0] if row and row[0] else None


def compute_metric(con, metric_id: str, day: date) -> dict:
    d = METRIC_DEFS[metric_id]
    rows = _run_sql(con, d["sql"], day)
    if d.get("type") == "distribution":
        value = {str(r[0]): int(r[1]) for r in rows}
        total = sum(value.values()) or 1
        value = {k: round(v / total, 4) for k, v in value.items()}
    elif d.get("type") == "rolling":
        value = float(rows[0][0]) if rows else 0.0
    else:
        value = float(rows[0][0]) if rows and rows[0][0] is not None else 0.0

    # 基线：上线前 7 日均值（对上线后日期）；否则前 7 日均值
    launch = date.fromisoformat(LAUNCH_DATE)
    base_end = launch - timedelta(days=1) if day >= launch else day - timedelta(days=1)
    base_start = base_end - timedelta(days=6)
    base_vals = []
    for i in range(7):
        bday = base_start + timedelta(days=i)
        if d.get("type") == "distribution":
            continue
        try:
            b = _run_sql(con, d["sql"], bday)
            if b and b[0][0] is not None:
                base_vals.append(float(b[0][0]))
        except Exception:
            pass
    baseline = sum(base_vals) / len(base_vals) if base_vals else None
    # T+1 依赖型指标（M12 次日复用率）：数据最后一天次日数据未生成，
    # 显式返回 None（前端显示"—"），绝不能算成 0 误显 "-100%"
    if metric_id == "M12" and day >= _data_last_day(con):
        value = None

    change_rate = None
    if value is not None and baseline and baseline != 0:
        change_rate = (value - baseline) / baseline

    return {
        "metric_id": metric_id,
        "name": d["name"],
        "value": round(value, 4) if isinstance(value, float) else value,
        "baseline": round(baseline, 4) if baseline is not None else None,
        "change_rate": round(change_rate, 4) if change_rate is not None else None,
        "caliber_tag": d["caliber"],
        "note": d.get("note"),
    }


def compute_all(day_str: str, persist: bool = True) -> list:
    day = date.fromisoformat(day_str)
    results = []
    with get_conn() as con:
        for mid in METRIC_DEFS:
            r = compute_metric(con, mid, day)
            results.append(r)
            if persist:
                if isinstance(r["value"], dict):
                    r["value"] = 0  # M11 分布值另存，主表存占比最大值占位
                con.execute("""INSERT INTO metric_results
                    (snapshot_version,metric_id,value,baseline,change_rate,caliber_tag)
                    VALUES (?,?,?,?,?,?) ON CONFLICT (snapshot_version,metric_id)
                    DO UPDATE SET value=excluded.value, baseline=excluded.baseline,
                    change_rate=excluded.change_rate, caliber_tag=excluded.caliber_tag""",
                    [day, mid, r["value"], r["baseline"], r["change_rate"], r["caliber_tag"]])
    return results


if __name__ == "__main__":
    import sys
    day = sys.argv[1] if len(sys.argv) > 1 else "2014-06-20"
    for r in compute_all(day, persist=False):
        print(f"{r['metric_id']} {r['name']:12s} 值={r['value']} 基线={r['baseline']} 变化={r['change_rate']} 口径={r['caliber_tag']}")
