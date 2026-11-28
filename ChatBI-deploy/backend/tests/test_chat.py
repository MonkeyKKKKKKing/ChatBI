"""T4/T8 用例代码化（mock 模式，不依赖真实模型）。"""
import pytest
from backend.ai.client import (
    validate_board_json, generate_board, is_real_mode, _redact,
    VALID_COMPONENTS, VALID_METRICS,
)
from backend.db import get_conn
from datetime import date

DAY = date(2014, 7, 31)


class TestSchema:
    def test_t4_valid_json(self):
        ok, _ = validate_board_json({
            "board_title": "t", "matched_metrics": ["M01"],
            "cards": [{"component": "kpi", "metric_id": "M01", "time_window": "day",
                       "baseline": "pre_launch_7d", "dimension": None}],
        })
        assert ok

    def test_t4_05_bad_component(self):
        ok, reason = validate_board_json({
            "cards": [{"component": "pie_chart", "metric_id": "M01"}]
        })
        assert not ok and "component" in reason

    def test_t4_03_bad_metric(self):
        ok, reason = validate_board_json({
            "cards": [{"component": "kpi", "metric_id": "M999"}]
        })
        assert not ok and "metric_id" in reason

    def test_over_6_cards(self):
        ok, _ = validate_board_json({"cards": [{"component": "kpi", "metric_id": "M01"}] * 7})
        assert not ok


class TestMockGenerate:
    @pytest.fixture(autouse=True)
    def force_mock(self, monkeypatch):
        """单测强制 mock：模拟无 Key，保持快速且不消耗 token。"""
        import backend.ai.client as cli
        import backend.ai.llm as llm
        # V2 运行时设置：清空环境变量并直接打桩，忽略 app_settings 覆盖
        for env in ("LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL"):
            monkeypatch.setenv(env, "")
        monkeypatch.setattr(cli, "get_runtime_setting", lambda key: "")
        monkeypatch.setattr(llm, "get_runtime_setting", lambda key: "")

    def test_t4_01_generate(self):
        r = generate_board("看看功能上线的效果", snapshot_version=DAY)
        assert r["validated"] is True
        assert r["board_json"]["cards"]
        for c in r["board_json"]["cards"]:
            assert c["component"] in VALID_COMPONENTS
            assert c["metric_id"] in VALID_METRICS

    def test_t4_trace_written(self):
        r = generate_board("大盘核心指标", snapshot_version=DAY)
        with get_conn() as con:
            row = con.execute("SELECT scene,status,model FROM trace_log WHERE trace_id=?",
                              [r["trace_id"]]).fetchone()
        assert row and row[0] == "generate"

    def test_t8_05_redact(self):
        fake_key = "sk-abcdefghijklmnop1234"
        assert fake_key not in _redact("key=" + fake_key)
        assert "***" in _redact("key=" + fake_key)

    def test_mock_mode(self):
        assert is_real_mode() is False  # fixture 已清空 Key
