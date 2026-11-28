"""文件上传（V4）：对话输入框附件上传。

- 支持 csv/tsv/json/txt，≤5MB
- CSV/TSV 解析行列数与前 5 行预览，供前端展示与 AI 感知
- 文件存 BASE_DIR/uploads/，记录 event_log
"""
import json
import time
import uuid
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, HTTPException
from ..config import BASE_DIR
from ..db import get_conn

router = APIRouter(prefix="/api/upload", tags=["upload"])

UPLOAD_DIR = BASE_DIR / "uploads"
ALLOWED_EXT = {".csv", ".tsv", ".json", ".txt"}
MAX_SIZE = 5 * 1024 * 1024


@router.post("")
async def upload_file(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXT:
        raise HTTPException(400, f"暂不支持 {suffix or '无后缀'} 文件，当前支持：{'、'.join(sorted(ALLOWED_EXT))}")
    data = await file.read()
    if len(data) > MAX_SIZE:
        raise HTTPException(400, "文件超过 5MB 上限")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    fid = f"{int(time.time())}-{uuid.uuid4().hex[:8]}{suffix}"
    path = UPLOAD_DIR / fid
    path.write_bytes(data)

    preview = None
    if suffix in (".csv", ".tsv"):
        import pandas as pd
        sep = "\t" if suffix == ".tsv" else ","
        try:
            df = pd.read_csv(path, sep=sep, nrows=6, encoding="utf-8", encoding_errors="replace")
        except Exception:
            df = pd.read_csv(path, sep=sep, nrows=6, encoding="gbk", encoding_errors="replace")
        # 行列数：再读一次全量统计（限制读取行数防止大文件）
        try:
            full = pd.read_csv(path, sep=sep, encoding="utf-8", encoding_errors="replace")
            shape = [int(full.shape[0]), int(full.shape[1])]
            columns = [str(c) for c in full.columns][:20]
        except Exception:
            shape = None
            columns = [str(c) for c in df.columns][:20]
        preview = {
            "columns": columns,
            "rows_head": df.head(5).fillna("").astype(str).values.tolist(),
            "shape": shape,
        }
    elif suffix == ".json":
        try:
            obj = json.loads(data.decode("utf-8", errors="replace"))
            preview = {"type": "json", "keys": list(obj.keys())[:20] if isinstance(obj, dict) else None}
        except Exception:
            preview = {"type": "json", "parse_error": True}

    info = {
        "file_id": fid,
        "name": file.filename,
        "size": len(data),
        "preview": preview,
    }
    with get_conn() as con:
        con.execute("INSERT INTO event_log (event_name, payload_json) VALUES (?, ?)",
                    ["file_upload", json.dumps({"file_id": fid, "name": file.filename,
                                                "size": len(data)}, ensure_ascii=False)])
    return info
