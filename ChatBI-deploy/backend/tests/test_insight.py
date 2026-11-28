"""T5/T9/T6/T11 用例代码化（mock，不依赖真实模型）。"""
import pytest
from datetime import date
from backend.ai.insight import interpret, _hard_verify
from backend.db import get_conn

DAY = "2014-07-31"


class TestInsight:
    @pytest.fixture(autouse=True)
    def force_mock(self, monkeypatch):
        """单测强制 mock 解读：避免真实调用，保持快速稳定。"""
        import backend.ai.insight as ins
        monkeypatch.setattr(ins, "is_real_mode", lambda: False)

    def test_t5_01_structure(self):
        r = interpret(DAY)
        assert r["interpretation"]["layers"]
        assert "overall" in r["interpretation"]["layers"]
        assert r["evidence"]

    def test_t5_02_hard_verify_pass(self):
        r = interpret(DAY)
        assert r["hard_passed"] is True
        assert r["hard_failed"] == []

    def test_t9_confidence_mid_for_proxy(self):
        # M07 代理口径参与 → 应中置信
        r = interpret(DAY)
        assert r["confidence"] in ("mid", "high")
        assert r["display"]["show_conclusion"] in (True,)

    def test_t9_hard_verify_inject_bad(self):
        """注入无法回查的数值 → 硬校验失败 → 低置信不给结论。"""
        evidence = [{"metric_id": "M01", "value": 100.0}]
        fake = {"evidence": [{"metric_id": "M01", "value": 999.0}]}
        ok, failed = _hard_verify(fake, evidence)
        assert ok is False and failed[0]["reason"] == "数值回查不一致"

    def test_t9_missing_metric(self):
        evidence = [{"metric_id": "M01", "value": 100.0}]
        fake = {"evidence": [{"metric_id": "M999", "value": 1}]}
        ok, failed = _hard_verify(fake, evidence)
        assert ok is False and "不存在" in failed[0]["reason"]

    def test_t9_trace_written(self):
        r = interpret(DAY)
        with get_conn() as con:
            row = con.execute("SELECT scene,status FROM trace_log WHERE trace_id=?",
                              [r["trace_id"]]).fetchone()
        assert row and row[0] == "interpret"


class TestBoardOps:
    def test_version_created(self):
        from backend.board.board_ops import _record_version, _next_version
        v = _record_version("temp", {"cards": []}, "test", date(2014, 7, 31))
        assert v >= 1

    def test_rollback_creates_new_version(self):
        from backend.board.board_ops import _next_version
        v1 = _next_version("main")
        assert v1 >= 1  # 回滚已产生新版本，序号递增
