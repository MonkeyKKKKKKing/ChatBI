"""V2 新功能用例：意图分流、设置 API、提示词查看、会话历史。"""
import json
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.db import get_conn, init_db
from backend.ai import chat_service

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_db():
    init_db()
    yield
    # 清理测试写入的设置与会话，避免污染
    with get_conn() as con:
        con.execute("DELETE FROM app_settings")
        con.execute("DELETE FROM chat_messages")


class TestIntent:
    def test_classify_fallback_to_board_when_no_key(self, monkeypatch):
        """无真实模型时意图分类降级为 board（保持 V1 行为）。"""
        from backend.ai.llm import LLMUnavailable

        def _raise(*a, **kw):
            raise LLMUnavailable("未配置真实模型")
        monkeypatch.setattr(chat_service, "call_llm_json", _raise)
        r = chat_service.classify_intent("你好", [])
        assert r["intent"] == "board" and r["degraded"] is True

    def test_classify_valid_intent(self, monkeypatch):
        monkeypatch.setattr(
            chat_service, "call_llm_json",
            lambda system, user, temperature=0.2: {"intent": "chat", "reason": "问候"})
        r = chat_service.classify_intent("你好", [])
        assert r["intent"] == "chat" and r["degraded"] is False

    def test_classify_invalid_intent_coerced(self, monkeypatch):
        monkeypatch.setattr(
            chat_service, "call_llm_json",
            lambda system, user, temperature=0.2: {"intent": "nonsense"})
        assert chat_service.classify_intent("x", [])["intent"] == "board"


class TestChatEndpoint:
    def test_chat_intent_streams_text(self, monkeypatch):
        """闲聊意图：SSE 输出 chat_start → text_delta → chat_done，不出看板。"""
        # 注意 chat.py 是直接 import 绑定，patch 目标必须是 backend.board.chat 命名空间
        monkeypatch.setattr("backend.board.chat.classify_intent",
                            lambda q, h: {"intent": "chat", "degraded": False})
        monkeypatch.setattr("backend.board.chat.chat_stream_reply",
                            lambda q, h, extra_system="": iter(["你好，我是", "数据分析师小析"]))
        resp = client.post("/api/chat/generate", json={"question": "你好，你能干什么"})
        assert resp.status_code == 200
        events = {}
        for block in resp.text.split("\n\n"):
            if "event:" in block and "data:" in block:
                ev = block.split("event:")[1].split("\n")[0].strip()
                data = json.loads(block.split("data:")[1])
                events.setdefault(ev, []).append(data)
        assert "chat_start" in events and "text_delta" in events
        assert "metrics_ready" not in events  # 闲聊不应出看板
        done = events["chat_done"][0]
        assert done["text"] == "你好，我是数据分析师小析"
        # 历史已保存（用户+助手两条）
        with get_conn() as con:
            n = con.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0]
        assert n == 2

    def test_board_intent_keeps_v1_flow(self, monkeypatch):
        """看板意图：保持 V1 五阶段协议。"""
        monkeypatch.setattr("backend.board.chat.classify_intent",
                            lambda q, h: {"intent": "board", "degraded": False})
        resp = client.post("/api/chat/generate", json={"question": "看看昨天GMV"})
        assert resp.status_code == 200
        assert "metrics_ready" in resp.text and "chat_start" not in resp.text

    def test_history_endpoint(self):
        client.post("/api/chat/generate", json={"question": "看看昨天GMV"})
        sid_row = None
        with get_conn() as con:
            sid_row = con.execute(
                "SELECT session_id FROM chat_messages ORDER BY ts DESC LIMIT 1").fetchone()
        sid = sid_row[0]
        r = client.get(f"/api/chat/history/{sid}")
        assert r.status_code == 200
        body = r.json()
        assert body["messages"] and body["messages"][0]["role"] == "user"


class TestSettingsAPI:
    def test_get_settings_masks_key(self, monkeypatch):
        monkeypatch.setenv("LLM_API_KEY", "abcd1234efgh5678")
        r = client.get("/api/settings")
        assert r.status_code == 200
        body = r.json()
        assert body["available_models"] and body["available_models"][0]["id"] == "glm-4-flash"
        assert "abcd1234efgh5678" not in json.dumps(body)  # 明文绝不回显

    def test_put_settings_roundtrip(self):
        r = client.put("/api/settings", json={"llm_model": "glm-4-air"})
        assert r.status_code == 200
        assert client.get("/api/settings").json()["llm_model"] == "glm-4-air"

    def test_put_settings_masks_rejected(self):
        """前端回传掩码（含****）不落库。"""
        client.put("/api/settings", json={"llm_model": "glm-4-air"})
        r = client.put("/api/settings", json={"llm_api_key": "abcd****efgh"})
        assert r.json().get("updated", 0) == 0

    def test_runtime_override_takes_effect(self):
        """设置页改模型后，generate 链路读取到新值。"""
        client.put("/api/settings", json={"llm_model": "glm-4-air"})
        from backend.config import get_runtime_setting
        assert get_runtime_setting("llm_model") == "glm-4-air"
        r = client.get("/api/chat/model-status")
        assert r.json()["model"] == "glm-4-air"

    def test_prompts_endpoint(self):
        r = client.get("/api/settings/prompts")
        assert r.status_code == 200
        prompts = r.json()["prompts"]
        files = {p["file"] for p in prompts}
        assert {"generate_board_v1.0.0.md", "chat_v1.0.0.md", "intent_v1.0.0.md",
                "interpret_v1.0.0.md"} <= files
        for p in prompts:
            assert p["version"] and len(p["content"]) > 50
