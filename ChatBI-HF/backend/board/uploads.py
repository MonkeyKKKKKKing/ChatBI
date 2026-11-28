"""文件上传（V8.2）：对话输入框附件上传 + 用户数据接入入口。

- 支持 csv/tsv/json/txt/xlsx/xls，默认上限 100MB（UPLOAD_MAX_MB 环境变量可调）
- 流式分块写盘 + 实时计数，避免大文件一次性读入内存（Railway 512MB 内存友好）
- 超限即中断并删除残片，不留垃圾文件
- CSV/TSV/Excel 解析列名、行列数与前 5 行预览，供前端展示与 AI 感知
- 文件存 BASE_DIR/uploads/，记录 event_log
"""
import json
import os
import time
import uuid
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, HTTPException
from ..config import UPLOAD_DIR
from ..db import get_conn

router = APIRouter(prefix="/api/upload", tags=["upload"])
ALLOWED_EXT = {".csv", ".tsv", ".json", ".txt", ".xlsx", ".xls"}
MAX_SIZE = int(os.getenv("UPLOAD_MAX_MB", "100")) * 1024 * 1024
CHUNK = 1024 * 1024  # 1MB 分块


def _size_limit_text() -> str:
    return f"{MAX_SIZE // (1024 * 1024)}MB"


@router.post("")
async def upload_file(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXT:
        raise HTTPException(400, f"暂不支持 {suffix or '无后缀'} 文件，当前支持：{'、'.join(sorted(ALLOWED_EXT))}")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    fid = f"{int(time.time())}-{uuid.uuid4().hex[:8]}{suffix}"
    path = UPLOAD_DIR / fid

    # 流式写盘：分块读取，边写边计数，超限立即中断并清理残片
    size = 0
    try:
        with path.open("wb") as f:
            while True:
                chunk = await file.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_SIZE:
                    f.close()
                    path.unlink(missing_ok=True)
                    raise HTTPException(413, f"文件超过 {_size_limit_text()} 上限，请拆分后再上传")
                f.write(chunk)
    except HTTPException:
        raise
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(500, f"文件写入失败：{exc}")

    preview = None
    if suffix in (".csv", ".tsv", ".xlsx", ".xls"):
        import pandas as pd
        try:
            if suffix in (".xlsx", ".xls"):
                df = pd.read_excel(path, nrows=6)
                full = pd.read_excel(path)
            else:
                sep = "\t" if suffix == ".tsv" else ","
                try:
                    df = pd.read_csv(path, sep=sep, nrows=6, encoding="utf-8", encoding_errors="replace")
                    full = pd.read_csv(path, sep=sep, encoding="utf-8", encoding_errors="replace")
                except Exception:
                    df = pd.read_csv(path, sep=sep, nrows=6, encoding="gbk", encoding_errors="replace")
                    full = pd.read_csv(path, sep=sep, encoding="gbk", encoding_errors="replace")
            shape = [int(full.shape[0]), int(full.shape[1])]
            columns = [str(c) for c in full.columns][:50]
            preview = {
                "columns": columns,
                "rows_head": df.head(5).fillna("").astype(str).values.tolist(),
                "shape": shape,
            }
            del full
        except Exception as exc:
            preview = {"parse_error": f"解析失败：{exc}"}
    elif suffix == ".json":
        try:
            with path.open("r", encoding="utf-8", errors="replace") as f:
                obj = json.load(f)
            preview = {"type": "json", "keys": list(obj.keys())[:50] if isinstance(obj, dict) else None}
        except Exception:
            preview = {"type": "json", "parse_error": True}

    info = {
        "file_id": fid,
        "name": file.filename,
        "size": size,
        "preview": preview,
    }
    with get_conn() as con:
        con.execute("INSERT INTO event_log (event_name, payload_json) VALUES (?, ?)",
                    ["file_upload", json.dumps({"file_id": fid, "name": file.filename,
                                                "size": size}, ensure_ascii=False)])
    return info
