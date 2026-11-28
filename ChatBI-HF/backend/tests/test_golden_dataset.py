"""黄金数据集准确性验证：手工构造已知答案的小型数据集，逐指标对账。

设计（验证日 D=2014-06-01，D-1=2014-05-31，基线期=上线前7日 05-08~05-14）：

D 日事件：
  U1: view×2, add_to_cart(fashion), purchase
  U2: view, add_to_cart(beauty)
  U3: view
  U4: add_to_cart(electronics)×2   —— 未浏览直接加购（考察 M09/M10 分母独立性）
  U5: view, purchase               —— 无加购直接下单
  U6: view, add_to_cart(home)      —— 新客
  U7: view                          —— 新客
D 日汇总：view=7次/6人，cart=5次/4人(fashion1,beauty1,electronics2,home1)，purchase=2次/2人

D-1 事件：U1 cart, U2 cart, U8 cart, U8 view, U9 view
  → M12(D-1) = 次日仍加购的 U1,U2 / 3人 = 2/3

订单（D 日）：O1 U1 ¥200 paid；O2 U5 ¥100 paid；O3 U2 ¥50 unpaid；O4 U3 ¥75 unpaid
基线期（05-08~05-14 每天）：U9 1次view + 1笔 paid ¥100 订单

期望值全部手工推算，见各断言注释。
"""
import sys
import duckdb
import pytest
from pathlib import Path
from datetime import date

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.db import SCHEMA_SQL
from backend.metrics.calculator import compute_metric
from backend.metrics.definitions import METRIC_DEFS

D = date(2014, 6, 1)
D1 = date(2014, 5, 31)

EVENTS = []  # (user_id, event_name, category, ts, date)


def _ev(user, name, cat, d, hour=10):
    EVENTS.append((user, name, cat, f"{d} {hour:02d}:00:00", d))


def build_dataset():
    # 基线期 05-08 ~ 05-14：每天 U9 浏览 1 次
    from datetime import timedelta
    for i in range(7):
        _ev("U9", "view", "electronics", date(2014, 5, 8) + timedelta(days=i))
    # D-1
    _ev("U1", "add_to_cart", "fashion", D1)
    _ev("U2", "add_to_cart", "beauty", D1)
    _ev("U8", "add_to_cart", "electronics", D1)
    _ev("U8", "view", "electronics", D1)
    _ev("U9", "view", "electronics", D1)
    # D
    _ev("U1", "view", "fashion", D, 9)
    _ev("U1", "view", "fashion", D, 10)
    _ev("U1", "add_to_cart", "fashion", D, 11)
    _ev("U1", "purchase", "fashion", D, 12)
    _ev("U2", "view", "beauty", D)
    _ev("U2", "add_to_cart", "beauty", D)
    _ev("U3", "view", "books", D)
    _ev("U4", "add_to_cart", "electronics", D)
    _ev("U4", "add_to_cart", "electronics", D, 11)
    _ev("U5", "view", "home", D)
    _ev("U5", "purchase", "home", D)
    _ev("U6", "view", "home", D)
    _ev("U6", "add_to_cart", "home", D)
    _ev("U7", "view", "sports", D)

    ORDERS = [
        ("O1", "U1", 200.00, "paid", True, D),
        ("O2", "U5", 100.00, "paid", True, D),
        ("O3", "U2", 50.00, "canceled", False, D),
        ("O4", "U3", 75.00, "canceled", False, D),
    ]
    BASE_ORDERS = [(f"OB{i}", "U9", 100.00, "paid", True, date(2014, 5, 8 + i)) for i in range(7)]

    USERS = [(f"U{i}", "olist", date(2014, 5, 1)) for i in range(1, 10)]
    USERS += [("U6", "retailrocket", D), ("U7", "retailrocket", D)]
    return EVENTS.copy(), ORDERS + BASE_ORDERS, USERS


@pytest.fixture()
def golden_con(tmp_path):
    con = duckdb.connect(str(tmp_path / "golden.duckdb"))
    con.execute(SCHEMA_SQL)
    events, orders, users = build_dataset()
    for i, (u, n, c, ts, d) in enumerate(events, 1):
        con.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?,FALSE,?)",
            [i, u, n, f"item-{u}", c, "web", ts, d],
        )
    for oid, uid, gmv, status, paid, d in orders:
        con.execute(
            "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)",
            [oid, uid, gmv, status, paid, f"{d} 12:00:00", f"{d} 12:30:00" if paid else None, d],
        )
    seen = set()
    for uid, src, fs in users:
        if (uid, src) in seen:
            continue
        seen.add((uid, src))
        con.execute("INSERT INTO users VALUES (?,?,?,'direct')", [uid, src, fs])
    yield con
    con.close()


def _approx(a, b, tol=1e-4):
    return a is not None and b is not None and abs(a - b) < tol


def test_m01_gmv(golden_con):
    """GMV = 200+100+50+75 = 425（口径：全部订单金额，不筛 paid）；基线 100/天。"""
    r = compute_metric(golden_con, "M01", D)
    assert _approx(r["value"], 425.0), r
    assert _approx(r["baseline"], 100.0)
    assert _approx(r["change_rate"], 3.25)   # (425-100)/100


def test_m02_aov(golden_con):
    """客单价 = paid GMV 300 / paid 2笔 = 150；基线 100。"""
    r = compute_metric(golden_con, "M02", D)
    assert _approx(r["value"], 150.0), r
    assert _approx(r["baseline"], 100.0)
    assert _approx(r["change_rate"], 0.5)


def test_m03_paid_orders(golden_con):
    """订单数（paid）= 2；基线 1。"""
    r = compute_metric(golden_con, "M03", D)
    assert _approx(r["value"], 2.0), r
    assert _approx(r["baseline"], 1.0)
    assert _approx(r["change_rate"], 1.0)


def test_m04_pay_rate(golden_con):
    """支付完成率 = 2/4 = 0.5；基线 1.0 → 变化率 -0.5。"""
    r = compute_metric(golden_con, "M04", D)
    assert _approx(r["value"], 0.5), r
    assert _approx(r["baseline"], 1.0)
    assert _approx(r["change_rate"], -0.5)


def test_m05_dau(golden_con):
    """日活 UV = U1..U7 = 7；基线期每天 1。"""
    r = compute_metric(golden_con, "M05", D)
    assert _approx(r["value"], 7.0), r
    assert _approx(r["baseline"], 1.0)
    assert _approx(r["change_rate"], 6.0)


def test_m06_new_users(golden_con):
    """新客数 = retailrocket 首见于 D 的 U6,U7 = 2；基线期无 → 基线 0。"""
    r = compute_metric(golden_con, "M06", D)
    assert _approx(r["value"], 2.0), r
    assert _approx(r["baseline"], 0.0)
    assert r["change_rate"] is None  # 基线 0 不算变化率


def test_m07_ctr_proxy(golden_con):
    """功能曝光→点击率（代理：加购/浏览）= 5/7 = 0.7143；基线期 0/1 = 0。"""
    r = compute_metric(golden_con, "M07", D)
    assert _approx(r["value"], 0.7143), r
    assert _approx(r["baseline"], 0.0)
    assert r["change_rate"] is None
    assert r["caliber_tag"] == "proxy"


def test_m08_usage_rate(golden_con):
    """功能使用率 = 加购用户4 / 活跃用户7 = 0.5714。"""
    r = compute_metric(golden_con, "M08", D)
    assert _approx(r["value"], 0.5714), r


def test_m09_view_to_order(golden_con):
    """下单转化率 = 购买用户2 / 浏览用户6 = 0.3333（U4 未浏览不计分母、U5 无加购但下单计入分子）。"""
    r = compute_metric(golden_con, "M09", D)
    assert _approx(r["value"], 0.3333), r


def test_m10_cart_to_order(golden_con):
    """加购→下单转化率 = 购买用户2 / 加购用户4 = 0.5（U4 加购了但没买）。"""
    r = compute_metric(golden_con, "M10", D)
    assert _approx(r["value"], 0.5), r


def test_m11_distribution(golden_con):
    """子功能采纳分布按加购**用户数**占比（同一用户多次加购去重）：
    fashion/beauty/electronics/home 各 1 个用户 → 各 0.25。
    注意 U4 在 electronics 加购 2 次仍只算 1 人——系统口径正确，此断言曾因推算疏忽写错。"""
    r = compute_metric(golden_con, "M11", D)
    assert r["value"] == {"beauty": 0.25, "electronics": 0.25, "fashion": 0.25, "home": 0.25}, r
    assert r["baseline"] is None


def test_m12_reuse_and_boundary(golden_con):
    """次日复用率：D-1 加购 3 人（U1/U2/U8），其中 U1/U2 次日仍加购 → 2/3=0.6667；
    D 是数据最后一天 → None（不误算 0）。"""
    r_prev = compute_metric(golden_con, "M12", D1)
    assert _approx(r_prev["value"], 0.6667), r_prev
    r_last = compute_metric(golden_con, "M12", D)
    assert r_last["value"] is None, r_last


def test_m13_penetration_rolling(golden_con):
    """功能渗透趋势（7日滚动加购用户数）：D 窗口 05-26~06-01 的加购用户
    = U1,U2,U4,U6 (D) + U1,U2,U8 (D-1) = 去重 5 人。"""
    r = compute_metric(golden_con, "M13", D)
    assert _approx(r["value"], 5.0), r


def test_baseline_is_prelaunch_window(golden_con):
    """基线窗口必须是上线前 7 日（05-08~05-14），而非前 7 日：对上线后日期，
    M01 基线取 05-08~05-14 的 100，而非 05-25~05-31（那几天无订单，若取错基线会是 0/None）。"""
    r = compute_metric(golden_con, "M01", D)
    assert _approx(r["baseline"], 100.0), r


def test_all_14_metrics_computable(golden_con):
    """全部 14 个指标在该数据集上均可计算不抛异常（除 M12 边界为 None 属预期）。"""
    for mid in METRIC_DEFS:
        r = compute_metric(golden_con, mid, D)
        assert "value" in r, mid
