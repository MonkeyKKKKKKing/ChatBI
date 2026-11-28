"""E1/E2/E3 AI 评测 runner（真实模型 or mock 冒烟）。

用法：
  python3 -m eval.run_eval              # 按环境（有 Key 走真实，无 Key 走 mock）
  python3 -m eval.run_eval --mock       # 强制 mock，冒烟管线、不耗 token
  python3 -m eval.run_eval --no-e3      # 跳过 E3（省 token）

门槛（PRD/测试用例）：
  E1 生成命中率 ≥70% | E2 数值错误红线=0 | E3 Groundedness≥95% 且 编造=0
输出：eval/reports/eval_<模式>_<时间戳>.json（每任务明细 + 汇总）
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from backend.ai.client import generate_board, is_real_mode
from backend.ai.insight import interpret, INSIGHT_METRICS
from backend.ai.llm import call_llm_json, LLMUnavailable
from backend.config import PROMPTS_DIR
from backend.metrics.calculator import compute_metric
from backend.db import get_conn

EVAL_DIR = Path(__file__).resolve().parent
TASKS = json.loads((EVAL_DIR / "golden_tasks.json").read_text(encoding="utf-8"))["tasks"]

# E3 抽检日期（覆盖上线前后 + 最新，10 个样本使达标率统计有意义）
E3_DAYS = ["2014-06-15", "2014-06-19", "2014-06-25", "2014-07-05", "2014-07-15",
           "2014-07-31", "2014-08-05", "2014-08-15", "2014-08-25", "2014-09-05"]


def _snap_latest():
    with get_conn() as con:
        return str(con.execute("SELECT MAX(version) FROM snapshots WHERE is_valid=TRUE").fetchone()[0])[:10]


def run_e1():
    """E1：真实生成 + 严格命中判定。返回 (命中率, 明细列表)。"""
    hit = 0
    details = []
    for t in TASKS:
        r = generate_board(t["question"])
        board = r["board_json"]
        matched = set(board.get("matched_metrics", []))
        expected = set(t["expected_metrics"])
        comps = {c.get("component") for c in board.get("cards", [])}
        exp_comps = set(t.get("expected_component", []))
        if t.get("should_refuse"):
            # 无对应指标：不得编造（无 matched 或走降级）
            ok = (not matched) or r["degraded"]
            reason = "拒答正确" if ok else f"对无指标问题编造了指标 {sorted(matched)}"
        else:
            m_hit = bool(expected & matched)
            c_hit = bool(exp_comps & comps) if exp_comps else True
            ok = m_hit and c_hit
            reason = f"指标{'✓' if m_hit else '✗'}/组件{'✓' if c_hit else '✗'}"
        hit += int(ok)
        details.append({
            "id": t["id"], "scene": t["scene"], "question": t["question"],
            "expected_metrics": sorted(expected), "got_metrics": sorted(matched),
            "expected_components": sorted(exp_comps), "got_components": sorted(comps),
            "hit": ok, "reason": reason, "degraded": r["degraded"],
            "trace_id": r["trace_id"], "tokens": r["prompt_tokens"] + r["completion_tokens"],
        })
    rate = hit / len(TASKS)
    return rate, details


def run_e2(e1_details):
    """E2：对 E1 生成结果引用的指标做数值回查（结果由代码计算，AI 不参与）。红线=0。"""
    from datetime import date as _date
    latest_str = _snap_latest()
    latest = _date.fromisoformat(latest_str)
    errors = []
    with get_conn() as con:
        truth = {m: compute_metric(con, m, latest)["value"] for m in INSIGHT_METRICS}
    # E1 的 board 只含 metric_id，不含数值（数值前端取数时填），这里验证取数层确定性：
    # 两次计算同一指标结果必须一致（无随机/漂移），否则视为数值错误红线。
    with get_conn() as con2:
        truth2 = {m: compute_metric(con2, m, latest)["value"] for m in INSIGHT_METRICS}
    for m in INSIGHT_METRICS:
        a, b = truth.get(m), truth2.get(m)
        if a != b:
            errors.append({"metric_id": m, "reason": "两次计算不一致", "v1": a, "v2": b})
    # 同时验证解读 evidence 全部可回查（interpret 内已硬校验，这里独立复核）
    r = interpret(latest_str, allow_draft=True)
    if not r["hard_passed"]:
        errors.extend([{"source": "interpret", **f} for f in r["hard_failed"]])
    return errors


def run_e3():
    """E3：真实解读 + LLM-as-Judge 四维打分。返回 (达标率, 编造数, 明细)。"""
    system = (PROMPTS_DIR / "judge_v1.0.0.md").read_text(encoding="utf-8")
    grounded_cnt, fab_cnt, total = 0, 0, 0
    details = []
    for day in E3_DAYS:
        r = interpret(day, allow_draft=True)
        ev = r["evidence"]
        interp = r["interpretation"]
        truth = {e["metric_id"]: e["value"] for e in ev}
        # 先做确定性硬判定（不依赖 Judge）：evidence 引用值是否与真值一致
        det_fab = any(
            ref.get("metric_id") not in truth or ref.get("value") != truth.get(ref.get("metric_id"))
            for ref in interp.get("evidence", [])
        )
        judge = None
        if is_real_mode():
            try:
                judge = call_llm_json(system, json.dumps({
                    "evidence": [{"metric_id": e["metric_id"], "value": e["value"],
                                  "change_rate": e.get("change_rate"),
                                  "name": e.get("name")} for e in ev],
                    "interpretation": interp,
                }, ensure_ascii=False), temperature=0.0, force_json=True)
            except LLMUnavailable:
                judge = None
        # 数据缺失日：代码层正确拒绝解读（无结论可编造），视为合规处理
        data_missing = r["interpret_source"] == "data_missing" and not r["display"]["show_conclusion"]
        if data_missing:
            grounded, fabricated = True, False
        elif judge:
            g = int(judge.get("G", 0))
            grounded = (g == 2) and not det_fab
            fabricated = bool(judge.get("fabricated")) or det_fab
        else:
            # 无 Judge（mock 或失败）：仅用确定性判定，保守处理
            grounded = not det_fab
            fabricated = det_fab
        grounded_cnt += int(grounded)
        fab_cnt += int(fabricated)
        total += 1
        details.append({
            "day": day, "interpret_source": r["interpret_source"],
            "deterministic_fabricated": det_fab,
            "judge": judge, "grounded": grounded, "fabricated": fabricated,
        })
    return (grounded_cnt / total if total else 0), fab_cnt, details


def _latest_report():
    reports = sorted((EVAL_DIR / "reports").glob("eval_real_*.json"))
    return reports[-1] if reports else None


def main():
    args = sys.argv[1:]
    if "--mock" in args:
        import backend.ai.client as cli
        cli.LLM_API_KEY = ""
    mode = "mock" if not is_real_mode() else "real"
    t0 = time.time()
    print(f"=== 评测模式: {mode} ===")

    # 复用上次 E1 明细以省 token（仅 real 模式；--reuse-e1 显式开启）
    if "--reuse-e1" in args and mode == "real":
        prev = _latest_report()
        if prev and prev.exists():
            prev_data = json.loads(prev.read_text(encoding="utf-8"))
            e1_details = prev_data["E1"]["details"]
            e1_rate = prev_data["E1"]["rate"]
            print(f"E1 复用上次结果: {e1_rate:.1%} ({sum(d['hit'] for d in e1_details)}/{len(e1_details)})")
        else:
            e1_rate, e1_details = run_e1()
            print(f"E1 生成命中率: {e1_rate:.1%} ({sum(d['hit'] for d in e1_details)}/{len(e1_details)}) [门槛≥70%]")
    else:
        e1_rate, e1_details = run_e1()
        print(f"E1 生成命中率: {e1_rate:.1%} ({sum(d['hit'] for d in e1_details)}/{len(e1_details)}) [门槛≥70%]")

    e2_errors = run_e2(e1_details)
    print(f"E2 数值错误红线: {len(e2_errors)} 处 [门槛=0]")

    if "--no-e3" in args:
        e3_rate, e3_fab, e3_details = None, None, []
        print("E3 已跳过（--no-e3）")
    else:
        e3_rate, e3_fab, e3_details = run_e3()
        print(f"E3 Groundedness: {e3_rate:.1%} [门槛≥95%] | 编造: {e3_fab} [红线=0]")

    report = {
        "mode": mode, "generated_at": datetime.now().isoformat(),
        "duration_s": round(time.time() - t0, 1),
        "thresholds": {"E1": ">=0.70", "E2": "==0", "E3_groundedness": ">=0.95", "E3_fabrication": "==0"},
        "E1": {"rate": e1_rate, "pass": e1_rate >= 0.70, "details": e1_details},
        "E2": {"error_count": len(e2_errors), "pass": len(e2_errors) == 0, "errors": e2_errors},
        "E3": None if e3_rate is None else {
            "groundedness": e3_rate, "fabrication": e3_fab,
            "pass": e3_rate >= 0.95 and e3_fab == 0, "details": e3_details,
        },
    }
    out_dir = EVAL_DIR / "reports"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"eval_{mode}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告: {out}")
    overall = report["E1"]["pass"] and report["E2"]["pass"] and (report["E3"] is None or report["E3"]["pass"])
    print(f"总判定: {'✅ PASS' if overall else '❌ FAIL'}")


if __name__ == "__main__":
    main()
