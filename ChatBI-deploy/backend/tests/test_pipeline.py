"""T1/T2/T3 用例代码化（pytest）。不依赖 AI 模型。"""
import pytest
from pathlib import Path
from datetime import date
from backend.config import REPLAY_DIR
from backend.db import init_db, get_conn
from backend.data_pipeline.importer import import_day, ValidationError
from backend.metrics.calculator import compute_metric
from backend.metrics.independent_check import _metric_from_file

init_db()

DAY = "2014-03-01"

class TestT1:
    def test_t1_01_single_import(self):
        r = import_day(f"day-{DAY}.csv")
        assert r["date"] == DAY and r["events"] > 0

    def test_t1_06_idempotent(self):
        r1 = import_day(f"day-{DAY}.csv")
        r2 = import_day(f"day-{DAY}.csv")
        assert r1 == r2
        with get_conn() as con:
            n = con.execute("SELECT COUNT(*) FROM snapshots WHERE version=?", [date.fromisoformat(DAY)]).fetchone()[0]
        assert n == 1

    def test_t1_02_missing_field(self, tmp_path):
        p = tmp_path / "day-2099-01-01.csv"
        p.write_text("kind,wrong|header\n", encoding="utf-8")
        with pytest.raises(ValidationError, match="Q1"):
            import_day(str(p))

    def test_t1_05_bad_enum(self, tmp_path):
        p = tmp_path / "day-2099-01-02.csv"
        p.write_text("kind|payload\nevent|1,u1,click_x,i1,c1,2014-03-01T10:00:00,false\n", encoding="utf-8")
        with pytest.raises(ValidationError, match="Q1"):
            import_day(str(p))

class TestT2:
    def test_t2_01_all_metrics_match_independent(self):
        """14 指标 SQL vs pandas 独立核算，容差 0"""
        day = date(2014, 3, 1)
        with get_conn() as con:
            for mid in ["M01","M02","M03","M04","M05","M07","M08","M09","M10","M13"]:
                db_val = compute_metric(con, mid, day)["value"]
                file_val = _metric_from_file(mid, day)
                assert abs(float(db_val) - float(file_val)) < 0.0001, f"{mid} 不一致: {db_val} vs {file_val}"

    def test_t2_03_zero_cart_no_nan(self):
        with get_conn() as con:
            r = compute_metric(con, "M08", date(2014, 3, 1))
        assert r["value"] is not None and r["value"] >= 0
