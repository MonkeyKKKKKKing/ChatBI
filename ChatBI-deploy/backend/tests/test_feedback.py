"""T10 反馈机制用例代码化。"""
import pytest
from backend.board.feedback import submit, FeedbackRequest, _stats_from_db, summary
from backend.db import get_conn


class TestFeedback:
    def test_t10_01_up_optional_reason(self):
        r = submit(FeedbackRequest(target_type="board", target_id="b_test1", rating="up"))
        assert r["ok"] is True and r["badcase_id"] is None

    def test_t10_02_down_requires_reason(self):
        r = submit(FeedbackRequest(target_type="insight", target_id="i_test1", rating="down", reason=""))
        assert r["ok"] is False and "理由" in r["message"]

    def test_t10_03_down_adds_badcase(self):
        r = submit(FeedbackRequest(target_type="insight", target_id="i_test2", rating="down",
                                   reason="指标选错了", add_badcase=True))
        assert r["ok"] is True and r["badcase_id"] is not None

    def test_t10_04_summary_two_stage(self):
        s = summary()
        assert s["ok"] and "stats" in s
        stats = s["stats"]
        assert "total" in stats and "by_scene" in stats
        assert stats["total"] >= 2

    def test_t10_05_badcase_logged(self):
        with get_conn() as con:
            n = con.execute("SELECT COUNT(*) FROM bad_case_log").fetchone()[0]
        assert n >= 1
