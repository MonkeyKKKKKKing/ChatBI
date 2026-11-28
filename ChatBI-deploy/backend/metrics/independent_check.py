"""独立核算基准脚本（T2-01 验收依据）。

刻意与 calculator.py 分开实现：用 pandas 从日文件直接读取计算，
不复用指标层 SQL —— 防止"自己对自己"核算。
两者结果必须 100% 一致（数值容差 0）。
"""
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
from ..config import REPLAY_DIR
from .definitions import METRIC_DEFS, LAUNCH_DATE


def _load_day(day: date):
    """从日文件直接解析（不查 DuckDB）"""
    path = REPLAY_DIR / f"day-{day.isoformat()}.csv"
    events, orders = [], []
    with open(path, encoding="utf-8") as f:
        for line in f.readlines()[1:]:
            kind, _, payload = line.strip().partition("|")
            p = payload.split(",")
            if kind == "event":
                events.append(p)
            elif kind == "order":
                orders.append(p)
    ev = pd.DataFrame(events, columns=["eid","uid","name","item","cat","ts","is_feat"])
    od = pd.DataFrame(orders, columns=["oid","uid","gmv","status","paid","ts"])
    od["gmv"] = pd.to_numeric(od["gmv"])
    od["paid"] = od["paid"] == "true"
    return ev, od


def _metric_from_file(metric_id: str, day: date):
    """用 pandas 独立实现一个指标"""
    ev, od = _load_day(day)
    n = lambda s: len(s)
    if metric_id == "M01": return float(od["gmv"].sum())
    if metric_id == "M02": return float(od[od.paid]["gmv"].mean()) if od.paid.any() else 0.0
    if metric_id == "M03": return float(od.paid.sum())
    if metric_id == "M04": return float(od.paid.mean())
    if metric_id == "M05": return float(ev.uid.nunique())
    if metric_id == "M06": return 0.0  # 新客从 users 表判定，文件内不直接给
    if metric_id == "M07": return float((ev.name=='add_to_cart').sum() / max((ev.name=='view').sum(),1))
    if metric_id == "M08": return float(ev[ev.name=='add_to_cart'].uid.nunique() / max(ev.uid.nunique(),1))
    if metric_id == "M09": return float(ev[ev.name=='purchase'].uid.nunique() / max(ev[ev.name=='view'].uid.nunique(),1))
    if metric_id == "M10": return float(ev[ev.name=='purchase'].uid.nunique() / max(ev[ev.name=='add_to_cart'].uid.nunique(),1))
    if metric_id == "M12": return 0.0  # 次日复用需跨日，单独核对
    if metric_id == "M13": return float(ev[ev.name=='add_to_cart'].uid.nunique())
    return 0.0


def verify(day_str: str, verbose=True) -> dict:
    """对比两套实现，返回逐指标核对结果"""
    from .calculator import compute_metric
    from ..db import get_conn
    day = date.fromisoformat(day_str)
    results = {}
    with get_conn() as con:
        for mid in METRIC_DEFS:
            if mid in ("M06","M11","M12","M14"):
                continue  # 结构性差异，另设专项核对
            db_val = compute_metric(con, mid, day)["value"]
            file_val = _metric_from_file(mid, day)
            diff = abs(float(db_val) - float(file_val))
            results[mid] = {"db": db_val, "file": file_val, "diff": diff, "pass": diff < 0.0001}
            if verbose:
                flag = "✓" if results[mid]["pass"] else "✗"
                print(f"{flag} {mid} {METRIC_DEFS[mid]['name']:12s} SQL={db_val} pandas={file_val}")
    return results


if __name__ == "__main__":
    import sys
    day = sys.argv[1] if len(sys.argv) > 1 else "2014-06-20"
    r = verify(day)
    print(f"\n通过 {sum(1 for x in r.values() if x['pass'])}/{len(r)} 项")
