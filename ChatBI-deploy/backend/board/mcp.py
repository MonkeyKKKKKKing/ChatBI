"""MCP 服务接入（V4）：配置管理 + 连接测试 + 工具列表。

- 传输方式：http（JSON-RPC 2.0 over HTTP，兼容 streamable-http 端点）
- 测试连接：initialize → notifications/initialized → tools/list，保存工具清单
- stdio 类型暂只保存配置（云端容器内启动子进程有安全与生命周期问题，留待后续）
"""
import json
import uuid
from datetime import datetime
import httpx
from fastapi import APIRouter
from pydantic import BaseModel
from ..db import get_conn

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


class McpIn(BaseModel):
    name: str
    url: str
    transport: str = "http"
    enabled: bool = True


def _rpc_call(url: str, method: str, params: dict = None, rpc_id=None, timeout: float = 10):
    """单次 JSON-RPC 调用（streamable-http 规范）。"""
    payload = {"jsonrpc": "2.0", "method": method, "id": rpc_id}
    if params is not None:
        payload["params"] = params
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    with httpx.Client(timeout=timeout, verify=True) as client:
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        text = resp.text
        # 兼容 SSE 包裹的响应（data: {...}）
        if text.lstrip().startswith("event:") or "\ndata: " in text:
            for line in text.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[5:].strip())
        return resp.json()


def test_connection(url: str) -> dict:
    """initialize + tools/list。返回 {ok, tools, error}。"""
    session_id = uuid.uuid4().hex
    try:
        init = _rpc_call(url, "initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "ai-dashboard", "version": "1.0.0"},
        }, rpc_id=1)
        sid = init.get("id")
        if sid == 1 and "error" in init:
            return {"ok": False, "error": str(init["error"])[:120], "tools": []}
        # 通知（无需响应）
        try:
            with httpx.Client(timeout=5) as client:
                client.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                            headers={"Content-Type": "application/json",
                                     "Mcp-Session-Id": init.get("result", {}).get("sessionId", session_id)})
        except Exception:
            pass
        tools_resp = _rpc_call(url, "tools/list", {}, rpc_id=2)
        tools = []
        result = tools_resp.get("result", {}) if isinstance(tools_resp, dict) else {}
        for t in result.get("tools", [])[:30]:
            tools.append({"name": t.get("name"), "description": (t.get("description") or "")[:100]})
        return {"ok": True, "tools": tools, "server": (init.get("result", {}).get("serverInfo") or {})}
    except httpx.HTTPStatusError as e:
        return {"ok": False, "error": f"HTTP {e.response.status_code}", "tools": []}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:100]}", "tools": []}


@router.get("/servers")
def list_servers():
    with get_conn() as con:
        rows = con.execute(
            "SELECT id, name, transport, url, enabled, status, tools_json, last_checked"
            " FROM mcp_servers ORDER BY id DESC").fetchall()
    return {"servers": [
        {"id": r[0], "name": r[1], "transport": r[2], "url": r[3], "enabled": r[4],
         "status": r[5], "tools": json.loads(r[6]) if r[6] else [],
         "last_checked": str(r[7]) if r[7] else None} for r in rows]}


@router.post("/servers")
def add_server(req: McpIn):
    name = req.name.strip()[:40]
    url = req.url.strip()
    if not name or not url.startswith(("http://", "https://")):
        return {"ok": False, "message": "名称必填，URL 必须以 http(s):// 开头"}
    with get_conn() as con:
        con.execute("INSERT INTO mcp_servers (name, transport, url, enabled) VALUES (?,?,?,?)",
                    [name, req.transport, url, req.enabled])
        rid = con.execute("SELECT MAX(id) FROM mcp_servers").fetchone()[0]
    return {"ok": True, "id": rid}


@router.put("/servers/{server_id}")
def update_server(server_id: int, req: McpIn):
    with get_conn() as con:
        con.execute("UPDATE mcp_servers SET name=?, url=?, transport=?, enabled=? WHERE id=?",
                    [req.name.strip()[:40], req.url.strip(), req.transport, req.enabled, server_id])
    return {"ok": True}


@router.delete("/servers/{server_id}")
def delete_server(server_id: int):
    with get_conn() as con:
        con.execute("DELETE FROM mcp_servers WHERE id=?", [server_id])
    return {"ok": True}


@router.post("/servers/{server_id}/test")
def test_server(server_id: int):
    """真实连接测试：initialize + tools/list，结果落库。"""
    with get_conn() as con:
        row = con.execute("SELECT url FROM mcp_servers WHERE id=?", [server_id]).fetchone()
    if not row:
        return {"ok": False, "message": "服务不存在"}
    r = test_connection(row[0])
    with get_conn() as con:
        con.execute("UPDATE mcp_servers SET status=?, tools_json=?, last_checked=? WHERE id=?",
                    ["ok" if r["ok"] else "error",
                     json.dumps(r.get("tools", []), ensure_ascii=False) if r["ok"] else None,
                     datetime.now(), server_id])
    return r


@router.post("/test")
def test_url(req: McpIn):
    """添加前先测试 URL（不入库）。"""
    return test_connection(req.url.strip())
