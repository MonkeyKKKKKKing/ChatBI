"""V4 新功能测试：会话管理（标题/归档/删除）、长期记忆、文件上传、MCP 配置。"""
import io
import json
import pytest
from fastapi.testclient import TestClient
from backend.main import app
from backend.db import get_conn, init_db

init_db()  # 测试环境确保新表已建（生产由 startup 事件负责）

client = TestClient(app)


class TestConversations:
    def test_create_list_archive_delete(self):
        r = client.post("/api/conversations")
        assert r.status_code == 200
        cid = r.json()["id"]
        # 消息若干
        with get_conn() as con:
            con.execute("INSERT INTO chat_messages (session_id, role, content) VALUES (?,?,?)",
                        [cid, "user", "看看昨天GMV"])
        lst = client.get("/api/conversations").json()["conversations"]
        assert any(c["id"] == cid for c in lst)
        # 归档
        r = client.patch(f"/api/conversations/{cid}", json={"archived": True})
        assert r.json()["ok"]
        ids = [c["id"] for c in client.get("/api/conversations").json()["conversations"]]
        assert cid not in ids
        ids_arch = [c["id"] for c in client.get("/api/conversations?archived=true").json()["conversations"]]
        assert cid in ids_arch
        # 重命名
        client.patch(f"/api/conversations/{cid}", json={"title": "GMV分析"})
        arch = client.get("/api/conversations?archived=true").json()["conversations"]
        assert next(c for c in arch if c["id"] == cid)["title"] == "GMV分析"
        # 删除
        r = client.delete(f"/api/conversations/{cid}")
        assert r.json()["ok"]
        with get_conn() as con:
            n = con.execute("SELECT COUNT(*) FROM chat_messages WHERE session_id=?", [cid]).fetchone()[0]
        assert n == 0

    def test_ensure_conversation_on_generate(self, monkeypatch):
        """generate 端点自动创建会话元数据。"""
        import backend.board.chat as ch
        monkeypatch.setattr(ch, "classify_intent", lambda q, h: {"intent": "chat", "degraded": True})
        monkeypatch.setattr(ch, "chat_stream_reply", lambda q, h, extra_system="": iter(["好的。"]))
        sid = "conv-auto-1"
        with get_conn() as con:
            con.execute("DELETE FROM conversations WHERE id=?", [sid])
        client.post("/api/chat/generate", json={"question": "你好", "session_id": sid})
        with get_conn() as con:
            row = con.execute("SELECT id FROM conversations WHERE id=?", [sid]).fetchone()
        assert row


class TestMemory:
    CONTENT = "测试专用-重点关注GMV与新客转化-xyz"

    def _find(self, mid=None, content=None):
        ms = client.get("/api/memory").json()["memories"]
        if mid is not None:
            return next((m for m in ms if m["id"] == mid), None)
        return next((m for m in ms if m["content"] == content), None)

    def test_crud_and_active_text(self):
        r = client.post("/api/memory", json={"content": self.CONTENT})
        assert r.json()["ok"]
        m = self._find(content=self.CONTENT)
        assert m
        mid = m["id"]
        # 去重
        r2 = client.post("/api/memory", json={"content": self.CONTENT})
        assert not r2.json()["ok"]
        # 编辑与停用
        client.put(f"/api/memory/{mid}", json={"active": False})
        assert self._find(mid=mid)["active"] is False
        client.put(f"/api/memory/{mid}", json={"active": True})
        assert self._find(mid=mid)["active"] is True
        # 删除
        client.delete(f"/api/memory/{mid}")
        assert self._find(content=self.CONTENT) is None

    def test_extract_requires_key_or_degrades(self, monkeypatch):
        import backend.board.memory as mem_mod
        monkeypatch.setattr(mem_mod, "is_ready", lambda: False)
        r = client.post("/api/memory/extract", params={"session_id": "none"})
        assert r.json()["ok"] is False


class TestUpload:
    def test_csv_upload_preview(self):
        content = "date,order_id,amount\n2024-01-01,A001,100\n2024-01-01,A002,200\n"
        r = client.post("/api/upload", files={"file": ("orders.csv", io.BytesIO(content.encode()), "text/csv")})
        assert r.status_code == 200
        body = r.json()
        assert body["preview"]["shape"] == [2, 3]
        assert body["preview"]["columns"] == ["date", "order_id", "amount"]
        assert len(body["preview"]["rows_head"]) == 2

    def test_reject_bad_ext(self):
        r = client.post("/api/upload", files={"file": ("evil.exe", io.BytesIO(b"MZ"), "application/octet-stream")})
        assert r.status_code == 400


class TestMcp:
    def test_mcp_crud(self):
        r = client.post("/api/mcp/servers", json={"name": "MCP测试-xyz", "url": "http://127.0.0.1:19999/mcp"})
        assert r.json()["ok"]
        servers = client.get("/api/mcp/servers").json()["servers"]
        mid = next(x["id"] for x in servers if x["name"] == "MCP测试-xyz")
        client.put(f"/api/mcp/servers/{mid}", json={"name": "MCP测试-xyz", "url": "http://127.0.0.1:19999/mcp", "enabled": False})
        s = next(x for x in client.get("/api/mcp/servers").json()["servers"] if x["id"] == mid)
        assert s["enabled"] is False
        client.delete(f"/api/mcp/servers/{mid}")
        assert all(x["id"] != mid for x in client.get("/api/mcp/servers").json()["servers"])

    def test_bad_url_rejected(self):
        r = client.post("/api/mcp/servers", json={"name": "x", "url": "ftp://bad"})
        assert r.json()["ok"] is False

    def test_connection_error_handled(self):
        """连不上的地址 → ok=False 且不抛 500。"""
        r = client.post("/api/mcp/servers", json={"name": "MCP失败测试-xyz", "url": "http://127.0.0.1:1/mcp"})
        mid = next(x["id"] for x in client.get("/api/mcp/servers").json()["servers"]
                   if x["name"] == "MCP失败测试-xyz")
        r = client.post(f"/api/mcp/servers/{mid}/test")
        assert r.status_code == 200 and r.json()["ok"] is False
        client.delete(f"/api/mcp/servers/{mid}")
