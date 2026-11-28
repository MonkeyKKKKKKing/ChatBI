"""V8 契约测试（T13 可自动化部分）：意图分流四类、trace_id 去重字段、置信度三色映射。

这些用例定义 V8.1 的行为契约；当前实现已满足的部分直接通过，
V8.1 改造后必须继续通过（防止回归）。
"""
import pytest
from backend.ai import chat_service
from backend.ai.llm import LLMUnavailable


class TestIntentRoutingContract:
    """T13-07~11：四类意图路由的契约（模型返回什么，系统就走什么）。"""

    @pytest.mark.parametrize("raw,expected", [
        ({"intent": "chat", "reason": "问候"}, "chat"),
        ({"intent": "board", "reason": "查数据"}, "board"),
        ({"intent": "followup", "reason": "追问"}, "followup"),
    ])
    def test_valid_intents_passthrough(self, monkeypatch, raw, expected):
        monkeypatch.setattr(chat_service, "call_llm_json",
                            lambda system, user, temperature=0.2: dict(raw))
        r = chat_service.classify_intent("任意问题", [])
        assert r["intent"] == expected
        assert r["degraded"] is False

    def test_invalid_intent_falls_back_to_board(self, monkeypatch):
        """非法意图一律降级 board——但 V8.1 后低置信应改为追问，见 E4。"""
        monkeypatch.setattr(chat_service, "call_llm_json",
                            lambda system, user, temperature=0.2: {"intent": "unknown"})
        assert chat_service.classify_intent("x", [])["intent"] == "board"

    def test_history_is_passed_to_classifier(self, monkeypatch):
        """T13-10：追问判定依赖上下文，历史必须进入分类 prompt。"""
        seen = {}

        def _capture(system, user, temperature=0.2):
            seen["user"] = user
            return {"intent": "followup"}

        monkeypatch.setattr(chat_service, "call_llm_json", _capture)
        chat_service.classify_intent("为什么涨了", [{"role": "user", "content": "看昨天GMV看板"}])
        assert "为什么涨了" in seen["user"] and "看昨天GMV看板" in seen["user"]

    def test_llm_unavailable_marks_degraded(self, monkeypatch):
        def _raise(*a, **kw):
            raise LLMUnavailable("no key")
        monkeypatch.setattr(chat_service, "call_llm_json", _raise)
        r = chat_service.classify_intent("你好", [])
        assert r["degraded"] is True


class TestSSEDedupContract:
    """T13-01：本地占位与 SSE intent 事件需可按 trace_id 合并——事件必须携带 trace_id。"""

    def test_intent_event_carries_trace_id(self):
        from backend.board.chat import _sse
        payload = _sse("intent", {"message": "正在理解您的分析意图…", "session_id": "s1",
                                  "trace_id": "trace-001"})
        assert "event: intent" in payload
        assert '"trace_id": "trace-001"' in payload

    def test_chat_start_event_carries_trace_id(self):
        from backend.board.chat import _sse
        payload = _sse("chat_start", {"message": "", "session_id": "s1",
                                      "trace_id": "trace-002", "intent": "chat"})
        assert "event: chat_start" in payload
        assert '"trace_id": "trace-002"' in payload
