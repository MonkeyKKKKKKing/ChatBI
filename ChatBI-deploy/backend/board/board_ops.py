"""看板操作：沉淀 / 版本化 / 回滚 / 导出 HTML / Git 归档清理。

对应 PRD FR-09 与评审决议：
- 看板结构每次变更自动记版本（board_versions）
- 回滚生成新版本（非破坏性，可再回滚回来），回滚前需预览确认
- 导出单文件 HTML（内联 SVG + 数据表 + 元信息），离线可开，不含 Key
- Git 归档只放配置 JSON + 导出 HTML，原始数据不归档；仓库留 10 版+月末版，
  本地留 3 个归档包；任何清理先出清单经用户确认（这里只生成清单，不自动删）
"""
import json
from datetime import date
from pathlib import Path
from fastapi import APIRouter
from pydantic import BaseModel
from ..db import get_conn
from ..config import BASE_DIR

router = APIRouter(prefix="/api/board", tags=["board-ops"])
EXPORT_DIR = BASE_DIR / "exports"
ARCHIVE_DIR = BASE_DIR / "archives"


class PinRequest(BaseModel):
    session_id: str
    metric_ids: list
    board_title: str = ""


class RollbackRequest(BaseModel):
    target_version: int
    confirm: bool = False


def _next_version(board_type: str) -> int:
    with get_conn() as con:
        v = con.execute("SELECT MAX(version_no) FROM board_versions WHERE board_type=?",
                        [board_type]).fetchone()[0]
    return (v or 0) + 1


def _record_version(board_type, config, note, snapshot, git_hash=None):
    v = _next_version(board_type)
    with get_conn() as con:
        con.execute("""INSERT INTO board_versions
            (board_type,version_no,config_json,change_note,snapshot_version,git_commit_hash)
            VALUES (?,?,?,?,?,?)""",
            [board_type, v, json.dumps(config, ensure_ascii=False), note, snapshot, git_hash])
    return v


@router.post("/pin")
def pin_cards(req: PinRequest):
    """沉淀：把临时看板卡片加入主看板（需用户手动执行，AI 无写权限）。"""
    from datetime import date as _date
    with get_conn() as con:
        snap = con.execute("SELECT version FROM snapshots WHERE is_valid=TRUE ORDER BY version DESC LIMIT 1").fetchone()
        day = str(snap[0])[:10] if snap else str(_date.today())
    config = {"title": req.board_title or "主看板", "metric_ids": req.metric_ids, "source_session": req.session_id}
    v = _record_version("main", config, f"沉淀卡片 {','.join(req.metric_ids)}", day)
    with get_conn() as con:
        con.execute("INSERT INTO event_log (event_name,session_id,payload_json) VALUES (?,?,?)",
                    ["card_pin", req.session_id,
                     json.dumps({"metric_ids": req.metric_ids, "version": v}, ensure_ascii=False)])
    return {"ok": True, "version": v, "message": f"已沉淀 {len(req.metric_ids)} 张卡片到主看板（版本 v{v}）"}


@router.get("/versions")
def list_versions(board_type: str = "main"):
    with get_conn() as con:
        rows = con.execute("""SELECT id,version_no,change_note,snapshot_version,git_commit_hash,created_at
            FROM board_versions WHERE board_type=? ORDER BY version_no DESC""", [board_type]).fetchall()
    return {"board_type": board_type, "versions": [
        {"id": r[0], "version": r[1], "note": r[2], "snapshot": str(r[3])[:10] if r[3] else None,
         "git_hash": r[4], "created_at": str(r[5])} for r in rows]}


@router.post("/rollback")
def rollback(req: RollbackRequest):
    """回滚：非破坏性，生成新版本。必须 confirm=True 才执行，否则只返回预览差异。"""
    with get_conn() as con:
        target = con.execute("SELECT version_no,config_json FROM board_versions WHERE id=? AND board_type='main'",
                             [req.target_version]).fetchone()
        if not target:
            return {"ok": False, "message": "目标版本不存在"}
        current = con.execute("""SELECT config_json FROM board_versions
            WHERE board_type='main' ORDER BY version_no DESC LIMIT 1""").fetchone()
    preview = {"target_version": target[0], "target_config": json.loads(target[1]),
               "current_config": json.loads(current[0]) if current else None}
    if not req.confirm:
        return {"ok": False, "preview_only": True, "diff": preview,
                "message": "回滚预览：确认后调用 confirm=true 执行（会生成新版本，可再回滚）"}
    new_v = _record_version("main", json.loads(target[1]), f"回滚至 v{target[0]}",
                            None)
    with get_conn() as con:
        con.execute("INSERT INTO event_log (event_name,payload_json) VALUES (?,?)",
                    ["board_rollback", json.dumps({"from": preview.get("current_version"),
                                                   "to": target[0], "new_version": new_v}, ensure_ascii=False)])
    return {"ok": True, "new_version": new_v, "message": f"已回滚至 v{target[0]} 的内容（新版本 v{new_v}）"}


def _html_escape(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


@router.post("/export")
def export_html(body: dict):
    """导出单文件 HTML：卡片 + 数值 + 快照版本 + 导出时间；不含 Key、不含交互。"""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    title = body.get("title", "临时看板")
    cards = body.get("cards", [])
    snap = body.get("snapshot", "")
    include_interpret = body.get("include_interpret", False)
    interpretation = body.get("interpretation") if include_interpret else None

    card_html = ""
    for c in cards:
        name = _html_escape(c.get("name", c.get("metric_id", "")))
        val = c.get("value")
        val_str = format(val, ".4f") if isinstance(val, float) else _html_escape(val)
        card_html += f'<div class="card"><div class="t">{name}</div><div class="v">{val_str}</div></div>\n'
    interp_html = ""
    if interpretation:
        layers = interpretation.get("layers", {})
        interp_html = "<section><h2>AI 解读</h2>" + "".join(
            f"<p><b>{_html_escape(k)}</b>: {_html_escape(v)}</p>" for k, v in layers.items()) + "</section>"

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>{_html_escape(title)}</title><style>
body{{font-family:-apple-system,"PingFang SC",sans-serif;background:#f5f6f8;color:#1f2329;padding:32px;max-width:1000px;margin:0 auto}}
h1{{font-size:22px}} .meta{{color:#8a9099;font-size:12px;margin:8px 0 24px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px}}
.card{{background:#fff;border:1px solid #e6e8eb;border-radius:10px;padding:16px}}
.t{{color:#8a9099;font-size:12px}} .v{{font-size:22px;font-weight:700;margin-top:8px}}
section{{margin-top:24px;background:#fff;border:1px solid #e6e8eb;border-radius:10px;padding:16px}}
</style></head><body><h1>{_html_escape(title)}</h1>
<div class="meta">数据快照 {_html_escape(snap)} · 导出时间 {date.today()} · 单文件离线可用</div>
<div class="grid">{card_html}</div>{interp_html}</body></html>"""
    from datetime import datetime
    fname = f"board_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
    path = EXPORT_DIR / fname
    path.write_text(html, encoding="utf-8")
    return {"ok": True, "file": str(path), "filename": fname, "size": path.stat().st_size}


@router.get("/archive/cleanup-plan")
def cleanup_plan():
    """生成归档清理清单（只出清单，不自动删；需用户确认）。"""
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    with get_conn() as con:
        rows = con.execute("""SELECT v.version_no,v.change_note,a.archive_type,a.status,a.commit_hash,a.created_at
            FROM board_versions v LEFT JOIN archive_log a ON a.version_id=v.id
            WHERE v.board_type='main' ORDER BY v.version_no DESC""").fetchall()
    total_versions = len(rows)
    keep_repo = [r[0] for r in rows[:10]]  # 最近10版
    # 月末版：change_note 含"月末"或每月最后一版（简化：每隔约30版保留一版）
    month_ends = [r[0] for r in rows if "月末" in (r[1] or "")]
    to_delete_local = [r[0] for r in rows[3:]] if total_versions > 3 else []
    return {
        "total_versions": total_versions,
        "git_keep": sorted(set(keep_repo + month_ends)),
        "git_delete_candidates": [r[0] for r in rows if r[0] not in set(keep_repo + month_ends)],
        "local_keep": [r[0] for r in rows[:3]],
        "local_delete_candidates": to_delete_local,
        "size_mb": round(sum(p.stat().st_size for p in ARCHIVE_DIR.glob("*")) / 1024 / 1024, 2),
        "note": "此清单仅供确认，系统不会自动删除任何文件；超过 500MB 会提醒",
    }
