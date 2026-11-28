"""集中配置：全部来自环境变量，启动时校验。"""
import os
from pathlib import Path


def _load_dotenv(path):
    """轻量 .env 加载器：只补充尚未设置的环境变量，真实值不打印、不入库。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


BASE_DIR = Path(__file__).resolve().parent.parent
_load_dotenv(BASE_DIR / ".env")  # 优先级：进程环境变量 > .env 文件
# V8.2 持久化：DATA_DIR 可由环境变量覆盖，指向挂载的持久化卷（如 Railway Volume /app/data）。
# 未配置时回退到镜像内 BASE_DIR/data（无持久化，重启会丢会话——本地开发可接受）。
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "dashboard.duckdb")))
REPLAY_DIR = DATA_DIR / "replay"
RAW_DIR = DATA_DIR / "raw"
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(DATA_DIR / "uploads")))  # V8.2 上传目录同卷持久化
PROMPTS_DIR = BASE_DIR / "prompts"  # 提示词随镜像，不入持久化卷

# 回放节奏：Step 1 用真实数据集，可用环境变量切换
REPLAY_SPEED = float(os.getenv("REPLAY_SPEED", "0"))  # 0=手动逐日，>0=每 N 秒一天（调试用）

# LLM 配置（Step 4 起需要；Step 0-3 完全不用）
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "30"))
# 证书校验：默认开启（生产安全）；仅沙箱代理 MITM 环境设为 false
LLM_VERIFY_SSL = os.getenv("LLM_VERIFY_SSL", "true").lower() not in ("false", "0", "no")

# CORS：逗号分隔的允许来源。云部署时填 Netlify 站点域名（含 https://）。
# 生产禁止通配符；本地开发保留默认 localhost。
CORS_ORIGINS = [o.strip() for o in os.getenv(
    "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",") if o.strip()]

# 设置页可写入 app_settings 的运行时覆盖项（V2）
RUNTIME_SETTING_KEYS = {"llm_model", "llm_api_key", "llm_base_url"}
_ENV_KEYS = {"llm_model": "LLM_MODEL", "llm_api_key": "LLM_API_KEY", "llm_base_url": "LLM_BASE_URL"}


def get_runtime_setting(key: str) -> str:
    """读取运行时设置：app_settings 表覆盖 > 进程环境变量（实时读取，测试可 monkeypatch）。
    表不存在时回退环境变量。"""
    if key not in RUNTIME_SETTING_KEYS:
        return ""
    try:
        from .db import get_conn
        with get_conn() as con:
            row = con.execute("SELECT value FROM app_settings WHERE key=?", [key]).fetchone()
        if row and row[0]:
            return str(row[0])
    except Exception:
        pass
    return os.environ.get(_ENV_KEYS[key], "")


def ensure_dirs():
    for d in (DATA_DIR, REPLAY_DIR, RAW_DIR, PROMPTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
