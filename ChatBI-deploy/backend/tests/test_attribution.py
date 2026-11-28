"""归因证据包单测（AI 解读 v2）：LMDI 分解正确性 + facts 结构 + 引用校验。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from datetime import date
from backend.ai.attribution import _decompose, collect_attribution
from backend.ai.insight import _collect_evidence, _validate_v2, _to_legacy_layers, _hard_verify
import pytest


def test_lmdi_shares_sum_to_one():
    g = _decompose(12900, 10000, 300, 250, 43.0, 40.0)
    assert abs(sum(g.values()) - 1.0) < 1e-9
    # 双因子同涨：份额均正
    assert 0 < g["share1"] < 1 and 0 < g["share2"] < 1


def test_lmdi_sign_correct_when_factor_pulls_down():
    # 自洽输入：T_d = F1_d×F2_d；T 上涨、F1 上涨、F2 下跌 → F2 贡献为负
    g = _decompose(10800, 10000, 300, 250, 36.0, 40.0)  # T 300×36, F1 +20%, F2 -10%
    assert abs(sum(g.values()) - 1.0) < 1e-9
    assert g["share1"] > 1.0   # 主引擎贡献超 100%
    assert g["share2"] < 0     # 拖累项负贡献


def test_lmdi_degenerate_returns_none():
    assert _decompose(10000, 10000, 100, 100, 1.0, 1.0)["share1"] is None  # 无变化
    assert _decompose(100, 100, -1, 10, 10, 10)["share1"] is None          # 非正因子


def test_collect_attribution_structure():
    ev = _collect_evidence(date(2014, 7, 30))
    attr = collect_attribution(date(2014, 7, 30), ev)
    assert attr["facts"], "证据包不应为空"
    ids = [f["id"] for f in attr["facts"]]
    assert len(ids) == len(set(ids)), "fact id 必须唯一"
    assert all(f["id"].startswith("attr-") and f["text"].strip() for f in attr["facts"])
    assert "attr-anom" in ids
    assert "【归因证据包】" in attr["text"]


def test_validate_v2_accepts_valid():
    attr = {"facts": [{"id": "attr-vp", "label": "量价分解", "text": "x"}]}
    obj = {
        "headline": "增长以量为主",
        "why": [{"claim": "订单量驱动", "evidence": "attr-vp 内容", "strength": "strong"}],
        "watch_risks": [],
        "actions": [{"action": "排查订单结构", "based_on": "attr-vp", "priority": "high"}],
        "evidence_refs": ["M01", "attr-vp"],
    }
    v2 = _validate_v2(obj, attr)
    assert v2["headline"] == "增长以量为主"
    assert len(v2["why"]) == 1
    assert v2["evidence_refs"] == ["M01", "attr-vp"]


def test_validate_v2_rejects_missing_parts():
    attr = {"facts": []}
    with pytest.raises(Exception):
        _validate_v2({"headline": "", "why": [], "actions": [], "evidence_refs": []}, attr)
    with pytest.raises(Exception):
        _validate_v2({"headline": "x", "why": [], "actions": [], "evidence_refs": ["M01"]}, attr)
    with pytest.raises(Exception):
        _validate_v2({"headline": "x", "why": [{"claim": "y"}], "actions": [], "evidence_refs": ["M01"]}, attr)


def test_bad_attr_ref_fails_hard_verify():
    ev = _collect_evidence(date(2014, 7, 30))
    interp = {"evidence": [{"metric_id": "M01", "value": ev[0]["value"]}],
              "_bad_refs": ["attr-nonexistent"]}
    ok, failed = _hard_verify(interp, ev)
    assert not ok and any("归因证据条目" in str(f.get("reason", "")) for f in failed)


def test_legacy_layers_compat():
    v2 = {"headline": "H", "why": [{"claim": "C", "evidence": "E"}],
          "watch_risks": [], "actions": [{"action": "A"}]}
    layers = _to_legacy_layers(v2)
    assert layers["overall"] == "H"
    assert "C" in layers["structure"]
    assert layers["hidden_risk"] == "未发现被大盘增长掩盖的局部恶化"
    assert layers["actions"] == "A"
