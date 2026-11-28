"""AI 解读 + 双层判定 + 置信度三档 + 终极溯源。

关键设计（PRD §9）：
- 置信度不采信模型自报，由代码可验证规则推导（硬校验 evidence 回查 + 软校验口径/快照/基线）
- 硬校验不过 → P0 → 数值标红拒显 → 低置信（不给结论，给解决方案）
- 四层结构：整体判断 / 结构拆解 / 被掩盖的风险 / 建议动作
- mock 模式生成基于真实指标值的解读结构（不编造数值：数值从 compute_metric 取）
"""
import json
import uuid
import time
from datetime import date
from ..db import get_conn
from ..config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, PROMPTS_DIR
from ..metrics.calculator import compute_metric
from ..metrics.definitions import METRIC_DEFS, LAUNCH_DATE
from .client import _write_trace, _redact, is_real_mode
from .llm import call_llm_json, LLMUnavailable

CONF_HIGH, CONF_MID, CONF_LOW = "high", "mid", "low"

# 参与解读的核心指标
INSIGHT_METRICS = ["M01", "M02", "M03", "M04", "M05", "M07", "M08", "M09", "M11"]


def _collect_evidence(day: date) -> list:
    """从指标层取真实数值，构造 evidence 数组（AI  interpretations 必须引用这些）。"""
    ev = []
    with get_conn() as con:
        for mid in INSIGHT_METRICS:
            r = compute_metric(con, mid, day)
            ev.append({
                "metric_id": mid,
                "name": r["name"],
                "value": r["value"],
                "baseline": r["baseline"],
                "change_rate": r["change_rate"],
                "caliber_tag": r["caliber_tag"],
                "note": r.get("note"),
            })
    return ev


def _check_data_missing(day: date) -> bool:
    """数据空洞检测：当天无任何 events/orders 数据 → 数据缺失（非业务下跌）。

    代码层防线：杜绝把"没导数据"误读为"业务暴跌100%"。
    """
    with get_conn() as con:
        ev = con.execute("SELECT COUNT(*) FROM events WHERE event_date=?", [day]).fetchone()[0]
        od = con.execute("SELECT COUNT(*) FROM orders WHERE order_date=?", [day]).fetchone()[0]
    return ev == 0 and od == 0


def _mock_interpret(day: date, evidence: list, question: str = None) -> dict:
    """mock 解读：基于真实 evidence 生成结构化结论，不编造数值。"""
    by_id = {e["metric_id"]: e for e in evidence}
    improving, worsening = [], []
    for e in evidence:
        cr = e["change_rate"]
        if cr is None or not isinstance(cr, (int, float)):
            continue
        # 坏指标语义反转（M04 支付完成率等越高越好，此处均越高越好；若有失败率类需反转）
        if cr > 0.01:
            improving.append(f"{e['name']}上升 {(cr*100):.1f}%")
        elif cr < -0.01:
            worsening.append(f"{e['name']}下降 {abs(cr)*100:.1f}%")

    # 被掩盖的风险：大盘涨但某局部指标跌
    gmv = by_id.get("M01", {})
    hidden = []
    gmv_cr = gmv.get("change_rate") or 0
    if isinstance(gmv_cr, (int, float)) and gmv_cr > 0:
        for mid in ("M08", "M09", "M07"):
            e = by_id.get(mid, {})
            cr = e.get("change_rate")
            if isinstance(cr, (int, float)) and cr < -0.01:
                hidden.append(f"GMV 整体上升，但{e['name']}下降 {abs(cr)*100:.1f}%，存在局部恶化")

    overall = f"大盘整体向好（GMV {('+' + format(gmv_cr*100, '.1f')) if isinstance(gmv_cr,(int,float)) else '—'}%）。" \
              + (f"改善项：{'、'.join(improving[:3])}。" if improving else "") \
              + (f"需关注：{'、'.join(worsening[:3])}。" if worsening else "")

    return {
        "question": question or "数据整体解读",
        "layers": {
            "overall": overall,
            "structure": f"订单维度：{'；'.join(improving[:2]) or '平稳'}；人维度：{'；'.join(worsening[:2]) or '平稳'}。",
            "hidden_risk": "；".join(hidden) if hidden else "未发现被大盘增长掩盖的局部恶化。",
            "actions": "建议持续跟踪功能使用率与漏斗转化率；若局部指标继续下滑，考虑回滚最近的功能改动或优化引导流程。",
        },
        "evidence": [{"metric_id": e["metric_id"], "value": e["value"]} for e in evidence],
    }


def _real_interpret(day: date, evidence: list, question: str) -> dict:
    """真实模型解读：把 evidence 交给模型生成四层结论，输出经结构校验；失败抛异常由上层降级。"""
    system = (PROMPTS_DIR / "interpret_v1.0.0.md").read_text(encoding="utf-8")
    ev_payload = [{
        "metric_id": e["metric_id"], "name": e["name"], "value": e["value"],
        "baseline": e["baseline"], "change_rate": e["change_rate"],
        "caliber_tag": e["caliber_tag"],
    } for e in evidence]
    user = json.dumps({
        "question": question or "数据整体解读",
        "day": str(day),
        "evidence": ev_payload,
    }, ensure_ascii=False)
    obj = call_llm_json(system, user, temperature=0.4, force_json=True)
    # 结构校验：四层齐全 + evidence 是数组；数值正确性交给 _hard_verify
    layers = obj.get("layers")
    if not isinstance(layers, dict) or not all(
        isinstance(layers.get(k), str) and layers[k].strip()
        for k in ("overall", "structure", "hidden_risk", "actions")
    ):
        raise LLMUnavailable("解读结构缺层")
    if not isinstance(obj.get("evidence"), list) or not obj["evidence"]:
        raise LLMUnavailable("解读缺少 evidence")
    return {
        "question": question or "数据整体解读",
        "layers": {k: layers[k].strip() for k in ("overall", "structure", "hidden_risk", "actions")},
        "evidence": obj["evidence"],
    }


def _hard_verify(interpretation: dict, evidence: list) -> tuple[bool, list]:
    """硬校验：每个 evidence 数值回查指标计算结果。返回 (是否全过, 失败明细)。"""
    truth = {e["metric_id"]: e["value"] for e in evidence}
    failed = []
    for ref in interpretation.get("evidence", []):
        mid = ref.get("metric_id")
        val = ref.get("value")
        if mid not in truth:
            failed.append({"metric_id": mid, "reason": "引用不存在指标", "value": val})
            continue
        actual = truth[mid]
        if val is None:
            failed.append({"metric_id": mid, "reason": "数值为空", "actual": actual})
        elif isinstance(actual, dict):
            # 分布类指标：整体字典相等（逐 key 容差比较）
            if not isinstance(val, dict) or set(val) != set(actual) or \
               any(abs(float(val[k]) - float(actual[k])) > 0.0001 for k in actual):
                failed.append({"metric_id": mid, "reason": "分布回查不一致", "claimed": val, "actual": actual})
        elif abs(float(val) - float(actual)) > 0.0001:
            failed.append({"metric_id": mid, "reason": "数值回查不一致", "claimed": val, "actual": actual})
    return len(failed) == 0, failed


def _soft_verify(day: date, evidence: list) -> tuple[str, list]:
    """软校验：代理口径 / 快照非最新 / 基线不足。返回 (软级别, 原因列表)。"""
    reasons = []
    with get_conn() as con:
        latest = con.execute("SELECT MAX(version) FROM snapshots WHERE is_valid=TRUE").fetchone()[0]
    latest_day = date.fromisoformat(str(latest)[:10]) if latest else day
    if day < latest_day:
        reasons.append(f"快照非最新（当前 {day}，最新 {latest_day}）")
    if any(e["caliber_tag"] == "proxy" for e in evidence):
        proxies = [e["name"] for e in evidence if e["caliber_tag"] == "proxy"]
        reasons.append(f"含代理口径指标：{'、'.join(proxies)}")
    if any(e["baseline"] is None for e in evidence):
        reasons.append("部分指标基线窗口不足 7 天")
    level = CONF_MID if reasons else CONF_HIGH
    return level, reasons


def _solutions(day: date, reasons: list) -> list:
    """低置信解决方案清单。"""
    return [
        f"① 确认数据快照：当前分析日为 {day}，可切换至最新快照重新解读",
        "② 检查数据质量：若存在 Q2 行数波动告警，补导对应日文件后重新回放",
        "③ 手动核算：导出指标明细，用 DRD 口径文档人工复核关键数值",
        "④ 缩短时间窗：代理口径指标可改用精确口径指标替代后再解读",
    ]


def interpret(day_str: str, question: str = None, session_id: str = None,
              allow_draft: bool = False) -> dict:
    """生成解读并定级。返回完整结构含 confidence / display 策略。"""
    day = date.fromisoformat(day_str)
    trace_id = str(uuid.uuid4())
    session_id = session_id or trace_id
    t0 = time.time()

    evidence = _collect_evidence(day)
    data_missing = _check_data_missing(day)
    interpret_source = "mock"
    if data_missing:
        # 数据空洞：不调模型（省 token），不产出结论，杜绝误读为业务暴跌
        interpretation = {
            "question": question or "数据整体解读",
            "layers": {"overall": "", "structure": "", "hidden_risk": "", "actions": ""},
            "evidence": [],
        }
        interpret_source = "data_missing"
    elif is_real_mode():
        try:
            interpretation = _real_interpret(day, evidence, question)
            interpret_source = "real"
        except (LLMUnavailable, Exception) as e:
            # 真实模型失败→降级 mock（不中断服务），硬校验仍会兜底
            interpretation = _mock_interpret(day, evidence, question)
            interpret_source = f"degraded:{type(e).__name__}"
    else:
        interpretation = _mock_interpret(day, evidence, question)
    output_text = json.dumps(interpretation, ensure_ascii=False)

    # 双层判定
    hard_ok, hard_failed = _hard_verify(interpretation, evidence)
    soft_level, soft_reasons = _soft_verify(day, evidence)

    if data_missing:
        confidence = CONF_LOW
        level_reasons = [f"数据缺失：{day} 无任何事件/订单数据，指标归零不代表业务下跌，已拒绝解读"]
    elif not hard_ok:
        confidence = CONF_LOW
        level_reasons = ["硬校验失败：evidence 数值无法回查"] + [str(f) for f in hard_failed]
    elif soft_level == CONF_MID:
        confidence = CONF_MID
        level_reasons = soft_reasons
    else:
        confidence = CONF_HIGH
        level_reasons = []

    # 展示策略：数据缺失强制拒答；低置信不给结论（除非 allow_draft）
    if data_missing:
        display = {
            "show_conclusion": False,
            "warning": "该日无数据（事件/订单均为0），已拒绝解读；归零是数据缺失，不是业务下跌",
            "solutions": [
                "① 检查数据导出：确认该日的埋点/订单数据是否正常产出",
                "② 重新回放：补导该日日文件后执行回放再解读",
                "③ 切换快照：改用最近一个有数据的日期解读",
            ],
            "allow_draft_option": False,
        }
    elif confidence == CONF_LOW and not allow_draft:
        display = {
            "show_conclusion": False,
            "warning": "数据可信度不足，已隐藏结论（存在无法回查的数值）",
            "solutions": _solutions(day, level_reasons),
            "allow_draft_option": True,
        }
    else:
        display = {
            "show_conclusion": True,
            "badge": {"high": "已核验", "mid": "部分代理", "low": "草稿·不可信"}[confidence],
            "badge_color": {"high": "green", "mid": "yellow", "low": "red"}[confidence],
            "notice": "；".join(level_reasons) if level_reasons else None,
            "trace_note": "含代理口径/快照非最新，请结合溯源判断" if confidence == CONF_MID else None,
        }

    duration_ms = int((time.time() - t0) * 1000)
    _write_trace(trace_id, session_id, "interpret", LLM_MODEL if is_real_mode() else "mock",
                 question or "数据整体解读", output_text, hard_ok, 0, 0, duration_ms,
                 confidence, 0, day, evidence_refs=interpretation["evidence"])

    with get_conn() as con:
        con.execute("INSERT INTO event_log (event_name,session_id,trace_id,payload_json) VALUES (?,?,?,?)",
                    ["interpret_done", session_id, trace_id,
                     json.dumps({"confidence": confidence, "evidence_count": len(evidence),
                                 "unverifiable_count": len(hard_failed),
                                 "interpret_source": interpret_source}, ensure_ascii=False)])

    return {
        "trace_id": trace_id, "day": day_str, "confidence": confidence,
        "reasons": level_reasons, "interpretation": interpretation,
        "evidence": evidence, "display": display,
        "hard_passed": hard_ok, "hard_failed": hard_failed,
        "interpret_source": interpret_source, "prompt_version": "v1.0.0",
    }


if __name__ == "__main__":
    r = interpret("2014-07-31")
    print(json.dumps({k: r[k] for k in ("confidence", "reasons", "display", "hard_passed")},
                     ensure_ascii=False, indent=2))
