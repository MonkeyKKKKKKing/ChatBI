"""V3 新功能用例：主看板异常检测、AI 提问、看板追问调整（mock 模式，不依赖真实模型）。"""
import json
import pytest
from fastapi.testclient import TestClient
from backend.main import app, _detect_anomalies
from backend.db import get_conn

client = TestClient(app)


class TestAnomalies:
    def test_rules_up_down(self):
        ms = [{"metric_id": "M01", "name": "GMV", "value": 100, "baseline": 80, "change_rate": 0.25,
               "caliber_tag": "exact"},
              {"metric_id": "M02", "name": "客单价", "value": 50, "baseline": 70, "change_rate": -0.3,
               "caliber_tag": "exact"},
              {"metric_id": "M09", "name": "稳定指标", "value": 10, "baseline": 10, "change_rate": 0.0,
               "caliber_tag": "exact"}]
        out = {a["metric_id"]: a for a in _detect_anomalies(ms)}
        assert out["M01"]["direction"] == "up" and out["M01"]["level"] == "warn"
        assert out["M02"]["direction"] == "down"
        assert "M09" not in out  # 波动 0% 不报

    def test_rules_zero_and_no_baseline(self):
        ms = [{"metric_id": "M07", "name": "新客数", "value": 0, "baseline": 5, "change_rate": None,
               "caliber_tag": "proxy"},
              {"metric_id": "M13", "name": "7日留存", "value": 0.4, "baseline": None, "change_rate": None,
               "caliber_tag": "proxy"}]
        out = {a["metric_id"]: a for a in _detect_anomalies(ms)}
        assert out["M07"]["level"] == "warn" and "为 0" in out["M07"]["message"]
        assert out["M13"]["level"] == "info" and "基线" in out["M13"]["message"]

    def test_main_board_has_anomalies(self):
        r = client.get("/api/board/main")
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body.get("anomalies"), list)
        for a in body["anomalies"]:
            assert a["level"] in ("warn", "info")


class TestBoardAsk:
    @pytest.fixture(autouse=True)
    def force_mock(self, monkeypatch):
        """强制无 Key：mock 流式回复。"""
        import backend.ai.chat_service as cs
        monkeypatch.setattr(cs, "get_runtime_setting", lambda k: "")

    def test_ask_streams_reply(self):
        resp = client.post("/api/chat/ask", json={"question": "今天GMV为什么涨了？", "session_id": "ask-t1"})
        assert resp.status_code == 200
        events = [line[7:].strip() for line in resp.text.split("\n") if line.startswith("event: ")]
        assert "ask_start" in events and "text_delta" in events and "ask_done" in events
        # done 事件带全文
        data_lines = [line[6:] for line in resp.text.split("\n") if line.startswith("data: ")]
        done_data = next(json.loads(d) for d in data_lines if '"ask_done"' not in d and json.loads(d).get("text"))
        assert done_data["text"]

    def test_ask_saves_history(self):
        client.post("/api/chat/ask", json={"question": "订单数怎么样", "session_id": "ask-t2"})
        r = client.get("/api/chat/history/ask-t2")
        roles = [m["role"] for m in r.json()["messages"]]
        assert "user" in roles and "assistant" in roles


class TestBoardFollowUpContext:
    def test_generate_injects_prev_board(self, monkeypatch):
        """会话中已有看板时，第二次生成应把上一轮卡片注入输入文本。"""
        import backend.board.chat as ch
        captured = {}

        def fake_generate_board(text, session_id=None, snapshot_version=None):
            captured["text"] = text
            return {"trace_id": "t", "degraded": False, "model": "mock", "prompt_version": "v1.0.0",
                    "prompt_tokens": 0, "completion_tokens": 0, "validated": True,
                    "board_json": {"board_title": "调整后", "matched_metrics": ["M02"],
                                   "cards": [{"component": "kpi", "metric_id": "M02",
                                              "time_window": "day", "baseline": "pre_launch_7d",
                                              "dimension": None}]},
                    "retries": 0}

        monkeypatch.setattr(ch, "generate_board", fake_generate_board)
        with get_conn() as con:
            con.execute("DELETE FROM chat_messages WHERE session_id='fu-t1'")
            con.execute("INSERT INTO chat_messages (session_id,role,content,msg_type) VALUES ('fu-t1','assistant',?, 'board')",
                        [json.dumps({"board_title": "昨日核心", "cards": [{"metric_id": "M01", "name": "GMV"}]},
                                    ensure_ascii=False)])
        resp = client.post("/api/chat/generate", json={"question": "把客单价换成漏斗", "session_id": "fu-t1"})
        assert resp.status_code == 200
        assert "上一轮看板" in captured["text"] and "昨日核心" in captured["text"] and "GMV" in captured["text"]
