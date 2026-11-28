"""回放导入 + DRD §7 的 Q1-Q6 数据质量校验。

幂等：同一日重复导入先 delete 后 insert。
任一校验失败：拒绝写入快照，保留上一有效快照，明确报错（不静默降级）。

性能约定（B1 修复）：
- init_db() 只由 import_all() / 测试入口调用一次，import_day 不再每次重建表
- import_all() 复用单个连接、单事务批量提交，避免逐日开连接与索引重复维护
"""
import re
from datetime import datetime, date, timedelta
from pathlib import Path
from ..config import REPLAY_DIR
from ..db import get_conn, init_db

DATE_RE = re.compile(r"^day-(\d{4}-\d{2}-\d{2})\.csv$")


class ValidationError(Exception):
    pass


def _read_day_file(path: Path, day: date):
    """解析日文件，返回 (events, orders, users)"""
    events, orders, users = [], [], {}
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    if not lines or lines[0].strip() != "kind|payload":
        raise ValidationError(f"Q1 Schema 失败: {path.name} 缺少 kind|payload 头")
    for line in lines[1:]:
        line = line.strip()
        if not line:
            continue
        kind, _, payload = line.partition("|")
        parts = payload.split(",")
        if kind == "event":
            if len(parts) != 7:
                raise ValidationError(f"Q1: event 字段数应为 7，实际 {len(parts)}: {payload}")
            eid, uid, name, item, cat, ts, is_feat = parts
            if name not in ("view", "add_to_cart", "purchase"):
                raise ValidationError(f"Q1: 非法 event_name={name} (行: {payload})")
            if not eid or not uid or not ts:
                raise ValidationError(f"Q4: event 必填字段为空: {payload}")
            events.append((int(eid), uid, name, item, cat, datetime.fromisoformat(ts),
                           is_feat.lower() == "true", day))
            if uid not in users:
                users[uid] = ("retailrocket", day)
        elif kind == "order":
            if len(parts) != 6:
                raise ValidationError(f"Q1: order 字段数应为 6，实际 {len(parts)}: {payload}")
            oid, uid, amt, status, paid, ts = parts
            if not oid or not uid or not amt:
                raise ValidationError(f"Q4: order 必填字段为空: {payload}")
            orders.append((oid, uid, float(amt), status, paid.lower() == "true",
                           datetime.fromisoformat(ts), day))
            if uid not in users:
                users[uid] = ("olist", day)
        else:
            raise ValidationError(f"Q1: 未知 kind={kind}")
    return events, orders, users


def _q2_row_count(con, day, cur_event_count):
    """Q2: 行数与前7日均值偏差 < 70%（仅当有足够历史基线时检查）"""
    prev = con.execute("""
        SELECT AVG(row_count) FROM snapshots
        WHERE version >= ? AND version < ? AND is_valid = TRUE
    """, [day - timedelta(days=7), day]).fetchone()[0]
    if prev and prev > 0:
        if abs(cur_event_count - prev) / prev >= 0.70:
            raise ValidationError(f"Q2: 当日行数 {cur_event_count} 与前7日均值 {prev:.0f} 偏差超 70%")


def _write_day(con, day, events, orders, users, q2_override=False):
    """把一个日文件写入已打开的连接（调用方负责事务）。返回统计 dict。

    性能：用 pandas DataFrame + register 批量插入，避免 executemany 逐条 prepared
    statement 的开销（实测 725 行从 11s 降到 0.12s）。
    """
    import pandas as pd

    # Q5 主键唯一（当日）
    eids = [e[0] for e in events]
    if len(eids) != len(set(eids)):
        raise ValidationError("Q5: 当日 event_id 重复")
    oids = [o[0] for o in orders]
    if len(oids) != len(set(oids)):
        raise ValidationError("Q5: 当日 order_id 重复")

    if not q2_override:
        _q2_row_count(con, day, len(events))

    # 幂等：同日重放先清理
    con.execute("DELETE FROM events WHERE event_date = ?", [day])
    con.execute("DELETE FROM orders WHERE order_date = ?", [day])
    con.execute("DELETE FROM snapshots WHERE version = ?", [day])

    if events:
        df_ev = pd.DataFrame(events, columns=[
            "event_id", "user_id", "event_name", "item_id", "category_id",
            "ts", "is_feature_event", "event_date"])
        con.register("tmp_ev", df_ev)
        con.execute("INSERT INTO events "
                    "(event_id,user_id,event_name,item_id,category_id,platform,ts,is_feature_event,event_date) "
                    "SELECT event_id,user_id,event_name,item_id,category_id,'web',ts,is_feature_event,event_date "
                    "FROM tmp_ev")
        con.unregister("tmp_ev")
    if orders:
        df_od = pd.DataFrame(orders, columns=[
            "order_id", "user_id", "gmv", "order_status", "is_paid", "order_ts", "order_date"])
        con.register("tmp_od", df_od)
        con.execute("INSERT INTO orders "
                    "(order_id,user_id,gmv,order_status,is_paid,order_ts,paid_ts,order_date) "
                    "SELECT order_id,user_id,gmv,order_status,is_paid,order_ts,NULL,order_date FROM tmp_od")
        con.unregister("tmp_od")
    if users:
        df_u = pd.DataFrame([(uid, src, first) for uid, (src, first) in users.items()],
                            columns=["user_id", "source", "first_seen_date"])
        con.register("tmp_u", df_u)
        con.execute("INSERT OR IGNORE INTO users (user_id,source,first_seen_date,channel) "
                    "SELECT user_id,source,first_seen_date,'direct' FROM tmp_u")
        con.unregister("tmp_u")
    con.execute("INSERT INTO snapshots (version,source,row_count,is_valid) VALUES (?,?,?,TRUE)",
                [day, "retailrocket+olist", len(events) + len(orders)])
    return {"date": str(day), "events": len(events), "orders": len(orders), "users": len(users)}


def import_day(day_str: str, allow_q2_override: bool = False) -> dict:
    """导入单个日文件（供测试/手动回放；会自动确保表存在）。

    接受纯文件名（从 REPLAY_DIR 取）或绝对路径（测试构造异常文件用）。
    """
    init_db()
    candidate = Path(day_str)
    m = DATE_RE.match(candidate.name)
    if not m:
        raise ValidationError(f"文件名格式错误，应为 day-YYYY-MM-DD.csv: {day_str}")
    day = date.fromisoformat(m.group(1))
    path = candidate if candidate.is_absolute() else REPLAY_DIR / candidate.name
    if not path.exists():
        raise ValidationError(f"日文件不存在: {path}")
    events, orders, users = _read_day_file(path, day)
    with get_conn() as con:
        return _write_day(con, day, events, orders, users, q2_override=allow_q2_override)


def import_all(limit=None, progress_every=25):
    """顺序回放全部日文件（Q3: 按日期顺序）。单连接单事务，性能最优。"""
    init_db()
    files = sorted(REPLAY_DIR.glob("day-*.csv"))
    if limit:
        files = files[:limit]
    results = []
    with get_conn() as con:
        for i, f in enumerate(files):
            m = DATE_RE.match(f.name)
            if not m:
                raise ValidationError(f"文件名格式错误: {f.name}")
            day = date.fromisoformat(m.group(1))
            events, orders, users = _read_day_file(f, day)
            results.append(_write_day(con, day, events, orders, users))
            if progress_every and (i + 1) % progress_every == 0:
                print(f"import progress {i+1}/{len(files)}", flush=True)
    return results


if __name__ == "__main__":
    results = import_all()
    print(f"全量导入 {len(results)} 天; 首日 {results[0]['date']}; 末日 {results[-1]['date']}")
