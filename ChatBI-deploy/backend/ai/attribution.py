"""归因证据包（AI 解读 v2，交接文档 §5）：代码算证据，AI 只做语言组织。

核心原则（决策 D5 延伸）：归因证据的计算归代码（确定性、可校验），语言组织归 AI。
本模块产出两类结果：
- facts: 结构化事实条目列表（每条有稳定 id，AI 必须在 evidence_refs 中引用，硬校验回查）
- text:  注入 system prompt 的文本证据包（与 facts 内容一致，便于模型阅读）

硬校验约定：AI 引用的归因条目 id 必须存在于 facts，杜绝引用不存在的"证据"。
"""
import json
from datetime import date, timedelta
from ..db import get_conn
from ..metrics.definitions import LAUNCH_DATE


def _baseline_window(day: date) -> tuple[date, date]:
    """基线窗口：上线后日期取上线前 7 日；否则取前 7 日（与 calculator 同口径）。"""
    launch = date.fromisoformat(LAUNCH_DATE)
    end = launch - timedelta(days=1) if day >= launch else day - timedelta(days=1)
    return end - timedelta(days=6), end


def _pct(x) -> str:
    return "—" if x is None else f"{x * 100:+.1f}%"


def _pp(x) -> str:
    return "—" if x is None else f"{x * 100:+.1f}pp"


def _decompose(total_d: float, base_d: float, factor1_d: float, factor1_b: float,
               factor2_d: float, factor2_b: float) -> dict:
    """乘法指标的贡献度分解（LMDI 对数分解）：
    T = F1 × F2 且输入自洽（T_d=F1_d×F2_d）时：
    share_F1 = ln(F1_d/F1_b)/ln(T_d/T_b)，share_F2 = ln(F2_d/F2_b)/ln(T_d/T_b)，恒和 1。
    任一因子非正（无法取对数）时退化为 None（归因不可用）。"""
    import math
    if any(v <= 0 for v in (total_d, base_d, factor1_d, factor1_b, factor2_d, factor2_b)) \
            or total_d == base_d:
        return {"share1": None, "share2": None}
    ln_t = math.log(total_d / base_d)
    return {
        "share1": math.log(factor1_d / factor1_b) / ln_t,
        "share2": math.log(factor2_d / factor2_b) / ln_t,
    }


def _factor_stats(con, day: date, base_start: date, base_end: date) -> dict:
    """D 日与基线日均的订单/流量因子。"""
    def _orders(d0, d1):
        row = con.execute(
            "SELECT SUM(gmv), SUM(CASE WHEN is_paid THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN is_paid THEN gmv ELSE 0 END)/NULLIF(SUM(CASE WHEN is_paid THEN 1 ELSE 0 END),0) "
            "FROM orders WHERE order_date BETWEEN ? AND ?", [d0, d1]).fetchone()
        n_days = (d1 - d0).days + 1
        gmv = float(row[0] or 0)
        paid_n = float(row[1] or 0)
        aov = float(row[2]) if row[2] is not None else None
        # 基线取"日均"口径，与 change_rate 的基线一致
        k = 1 if d0 == d1 else n_days
        return {"gmv": gmv / k, "paid_n": paid_n / k, "aov": aov}

    def _users(d0, d1):
        n_days = (d1 - d0).days + 1
        row = con.execute(
            "SELECT COUNT(DISTINCT CASE WHEN event_name='view' THEN user_id END)/?, "
            "COUNT(DISTINCT CASE WHEN event_name='purchase' THEN user_id END)/? "
            "FROM events WHERE event_date BETWEEN ? AND ?", [n_days, n_days, d0, d1]).fetchone()
        return {"view_uv": float(row[0] or 0), "buy_uv": float(row[1] or 0)}

    d_stats = _orders(day, day)
    b_stats = _orders(base_start, base_end)
    d_users = _users(day, day)
    b_users = _users(base_start, base_end)
    return (d_stats, b_stats), (d_users, b_users)


def _fact_volume_price(con, day: date, base_start: date, base_end: date) -> dict | None:
    """量价分解：
    行1（订单源自洽）：GMV = 订单数 × 客单价，全来自 orders 表。
    行2（事件源自洽）：购买用户数 = 浏览UV × 购买转化率，全来自 events 表——
    注意订单与事件两数据源 user_id 零交集，订单数与事件侧转化率不可混乘，
    故行2只解释事件侧购买行为，标注口径。"""
    (d, b), (du, bu) = _factor_stats(con, day, base_start, base_end)
    if not b["gmv"] or not du["view_uv"] or not bu["view_uv"]:
        return None
    conv_d = du["buy_uv"] / du["view_uv"] if du["view_uv"] else 0
    conv_b = bu["buy_uv"] / bu["view_uv"] if bu["view_uv"] else 0
    # 支付口径 GMV（= 订单数 × 客单价，数学恒等）：M01 的 GMV 含未支付订单，直接分解会口径不符
    pg_d = d["paid_n"] * (d["aov"] or 0)
    pg_b = b["paid_n"] * (b["aov"] or 0)
    if pg_d <= 0 or pg_b <= 0:
        return None
    g = _decompose(pg_d, pg_b, d["paid_n"], b["paid_n"], d["aov"] or 0, b["aov"] or 0)
    o = _decompose(du["buy_uv"], bu["buy_uv"], du["view_uv"], bu["view_uv"], conv_d, conv_b)
    conv_p = _pct((conv_d - conv_b) / conv_b) if conv_b else "—"
    lines = [
        f"量价分解：支付GMV {_pct((pg_d - pg_b) / pg_b)} = 订单数 {_pct((d['paid_n']-b['paid_n'])/b['paid_n'])}"
        f"（贡献{_pct(g['share1'])}）× 客单价 {_pct((d['aov']-b['aov'])/b['aov']) if (d['aov'] and b['aov']) else '—'}"
        f"（贡献{_pct(g['share2'])}）",
        f"事件侧流量分解（口径：行为事件源，与订单数不同源）：购买用户 {_pct((du['buy_uv']-bu['buy_uv'])/bu['buy_uv']) if bu['buy_uv'] else '—'}"
        f" = 浏览UV {_pct((du['view_uv']-bu['view_uv'])/bu['view_uv'])}（贡献{_pct(o['share1'])}）"
        f"× 购买转化率 {conv_p}（贡献{_pct(o['share2'])}）",
    ]
    return {"id": "attr-vp", "label": "量价分解", "text": "；".join(lines)}


def _fact_dimension(con, day: date, base_start: date, base_end: date) -> dict | None:
    """维度下钻（代理口径）：品类活跃度贡献——订单表无品类字段且订单/事件数据源
    user_id 零交集（DS-1 Olist × DS-2 RetailRocket 拼接），GMV 品类归因物理不可行，
    改用事件侧加购用户数 by category（D 日 vs 基线日均）的增量占比。诚实标注代理口径。"""
    def _cat_users(d0, d1):
        rows = con.execute(
            "SELECT category_id, COUNT(DISTINCT user_id) FROM events "
            "WHERE event_name='add_to_cart' AND event_date BETWEEN ? AND ? GROUP BY category_id", [d0, d1]).fetchall()
        k = 1 if d0 == d1 else (d1 - d0).days + 1
        return {r[0]: float(r[1] or 0) / k for r in rows}

    d_cat = _cat_users(day, day)
    b_cat = _cat_users(base_start, base_end)
    if not d_cat or not b_cat:
        return None
    deltas = {c: d_cat.get(c, 0) - b_cat.get(c, 0) for c in set(d_cat) | set(b_cat)}
    total_delta = sum(deltas.values())
    if total_delta == 0:
        return None
    ranked = sorted(deltas.items(), key=lambda kv: kv[1], reverse=True)
    top = ranked[:2]
    bottom = [kv for kv in ranked if kv[1] < 0]
    parts = [f"{c} {_pct(v / total_delta)}" for c, v in top + bottom[:2]]
    return {"id": "attr-dim", "label": "维度下钻",
            "text": f"品类活跃度增量贡献（代理口径：加购用户数，订单表无品类字段，GMV 品类归因不可用）：{' | '.join(parts)}"}


def _fact_funnel(con, day: date, base_start: date, base_end: date) -> dict | None:
    """漏斗环节对比：浏览→加购、加购→下单，D 日 vs 基线日均。"""
    def _stage(d0, d1):
        n_days = (d1 - d0).days + 1
        row = con.execute(
            "SELECT COUNT(DISTINCT CASE WHEN event_name='view' THEN user_id END), "
            "COUNT(DISTINCT CASE WHEN event_name='add_to_cart' THEN user_id END), "
            "COUNT(DISTINCT CASE WHEN event_name='purchase' THEN user_id END) "
            "FROM events WHERE event_date BETWEEN ? AND ?", [d0, d1]).fetchone()
        view, cart, buy = (float(r or 0) for r in row)
        k = 1 if d0 == d1 else n_days
        view, cart, buy = view / k, cart / k, buy / k
        return {
            "view_cart": (cart / view) if view else None,
            "cart_buy": (buy / cart) if cart else None,
        }

    d = _stage(day, day)
    b = _stage(base_start, base_end)
    if d["view_cart"] is None and d["cart_buy"] is None:
        return None

    def _fmt(base, cur):
        """漏斗环节：基线→当前（pp 变化 = 当前 - 基线）。"""
        if cur is None or base in (None, 0):
            return f"{_pp((cur or 0) - (base or 0))}（基线不足）"
        return f"{base:.0%}→{cur:.0%}（{_pp(cur - base)}）"

    lines = [
        f"浏览→加购 {_fmt(b['view_cart'], d['view_cart'])}",
        f"加购→下单 {_fmt(b['cart_buy'], d['cart_buy'])}",
    ]
    worst = None
    if d["view_cart"] is not None and b["view_cart"]:
        worst = ("浏览→加购", d["view_cart"] - b["view_cart"])
    if d["cart_buy"] is not None and b["cart_buy"]:
        if worst is None or abs(d["cart_buy"] - b["cart_buy"]) > abs(worst[1]):
            worst = ("加购→下单", d["cart_buy"] - b["cart_buy"])
    if worst and worst[1] < 0:
        lines.append(f"→ 流失最大环节：{worst[0]}（{_pp(worst[1])}）")
    return {"id": "attr-funnel", "label": "漏斗环节对比", "text": "；".join(lines)}


def _fact_shape(con, day: date) -> dict | None:
    """形态检测：近 7 日 GMV 序列一阶差分，定位突变日。"""
    rows = con.execute(
        "SELECT order_date, SUM(gmv) FROM orders WHERE order_date BETWEEN ? - INTERVAL 6 DAY AND ? "
        "GROUP BY order_date ORDER BY order_date", [day, day]).fetchall()
    vals = [(str(r[0])[:10], float(r[1] or 0)) for r in rows]
    if len(vals) < 4:
        return None
    diffs = [(vals[i][0], vals[i][1] - vals[i - 1][1]) for i in range(1, len(vals))]
    mean_abs = sum(abs(v) for _, v in diffs) / len(diffs) or 1.0
    spikes = [(d, v, (v / prev) if prev else None) for (d, v), (_, prev) in
              zip(diffs, vals[:-1]) if abs(v) > mean_abs * 2]
    if not spikes:
        return {"id": "attr-shape", "label": "形态检测", "text": f"近 7 日 GMV 无突变（日均波动 {mean_abs:.0f}）"}
    parts = [f"{d} {'突升' if v > 0 else '突降'} {abs(v):.0f}（较前日{_pct(p)}）" for d, v, p in spikes[:2]]
    return {"id": "attr-shape", "label": "形态检测", "text": f"近 7 日 GMV 序列突变：{'；'.join(parts)}"}


def _fact_m11(con, day: date, base_start: date, base_end: date) -> dict | None:
    """子功能采纳变化：M11 分布 D 日 vs 基线日均（pp 变化 Top2）。"""
    def _dist(d0, d1):
        rows = con.execute(
            "SELECT category_id, COUNT(DISTINCT user_id) FROM events "
            "WHERE event_name='add_to_cart' AND event_date BETWEEN ? AND ? GROUP BY category_id", [d0, d1]).fetchall()
        n_days = (d1 - d0).days + 1
        total = sum(r[1] for r in rows)
        if not total:
            return None
        k = 1 if d0 == d1 else n_days
        return {r[0]: (r[1] / total) for r in rows}

    d = _dist(day, day)
    b = _dist(base_start, base_end)
    if not d or not b:
        return None
    diffs = {c: d.get(c, 0) - b.get(c, 0) for c in set(d) | set(b)}
    ranked = sorted(diffs.items(), key=lambda kv: abs(kv[1]), reverse=True)[:2]
    parts = [f"{c} {_pp(v)}" for c, v in ranked]
    return {"id": "attr-m11", "label": "子功能采纳变化", "text": f"M11 分布变动最大：{' | '.join(parts)}（vs 基线7日）"}


def _fact_anomaly(evidence: list) -> dict:
    """异常联动：与看板异常阈值（|变化率|≥20% 为 warn）保持一致。"""
    warn = [f"{e['name']}({_pct(e['change_rate'])})" for e in evidence
            if isinstance(e.get("change_rate"), (int, float)) and abs(e["change_rate"]) >= 0.2]
    text = f"异常联动（看板 warn 级）：{'、'.join(warn)}" if warn else "异常联动：无 warn 级异常指标"
    return {"id": "attr-anom", "label": "异常联动", "text": text}


def collect_attribution(day: date, evidence: list) -> dict:
    """汇总归因证据包。返回 {"facts": [...], "text": "..."}。单类证据失败不阻塞其余。"""
    b_start, b_end = _baseline_window(day)
    facts = []
    try:
        with get_conn() as con:
            for fn in (_fact_volume_price, _fact_dimension, _fact_funnel):
                try:
                    r = fn(con, day, b_start, b_end)
                    if r:
                        facts.append(r)
                except Exception:
                    continue
            for fn in (_fact_shape, ):
                try:
                    r = fn(con, day)
                    if r:
                        facts.append(r)
                except Exception:
                    continue
            try:
                r = _fact_m11(con, day, b_start, b_end)
                if r:
                    facts.append(r)
            except Exception:
                pass
    except Exception:
        pass
    facts.append(_fact_anomaly(evidence))
    lines = [f"【归因证据包】快照日 {day}"]
    for f in facts:
        lines.append(f"{f['id']}({f['label']}): {f['text']}")
    missing = [f"{name}数据缺失：该维度无法归因" for name in ("品类维度", "漏斗环节", "子功能分布")
               if f"attr-{ {'品类维度':'dim','漏斗环节':'funnel','子功能分布':'m11'}[name] }" not in {x['id'] for x in facts}]
    for m in missing:
        lines.append(m)
    return {"facts": facts, "text": "\n".join(lines)}
