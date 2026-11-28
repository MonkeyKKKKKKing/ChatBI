"""DuckDB 初始化：DRD 定义的全部表结构 + 连接池封装。"""
import duckdb
from contextlib import contextmanager
from .config import DB_PATH, ensure_dirs


SCHEMA_SQL = """
-- 行为事件表（DS-2 RetailRocket）
CREATE TABLE IF NOT EXISTS events (
    event_id BIGINT PRIMARY KEY,
    user_id VARCHAR NOT NULL,
    event_name VARCHAR NOT NULL CHECK (event_name IN ('view','add_to_cart','purchase')),
    item_id VARCHAR NOT NULL,
    category_id VARCHAR NOT NULL,
    platform VARCHAR NOT NULL DEFAULT 'web',
    ts TIMESTAMP NOT NULL,
    is_feature_event BOOLEAN NOT NULL DEFAULT FALSE,
    event_date DATE NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(event_date);
CREATE INDEX IF NOT EXISTS idx_events_user ON events(user_id);

-- 订单表（DS-1 Olist）
CREATE TABLE IF NOT EXISTS orders (
    order_id VARCHAR PRIMARY KEY,
    user_id VARCHAR NOT NULL,
    gmv DECIMAL(18,2) NOT NULL,
    order_status VARCHAR NOT NULL,
    is_paid BOOLEAN NOT NULL,
    order_ts TIMESTAMP NOT NULL,
    paid_ts TIMESTAMP,
    order_date DATE NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_date ON orders(order_date);

-- 用户表
CREATE TABLE IF NOT EXISTS users (
    user_id VARCHAR NOT NULL,
    source VARCHAR NOT NULL CHECK (source IN ('olist','retailrocket')),
    first_seen_date DATE NOT NULL,
    channel VARCHAR NOT NULL DEFAULT 'direct',
    PRIMARY KEY (user_id, source)
);

-- 数据快照
CREATE TABLE IF NOT EXISTS snapshots (
    version DATE PRIMARY KEY,
    source VARCHAR NOT NULL,
    row_count INTEGER NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_valid BOOLEAN NOT NULL DEFAULT TRUE
);

-- 反馈日志（FR-08）
CREATE SEQUENCE IF NOT EXISTS seq_feedback_id START 1;
CREATE TABLE IF NOT EXISTS feedback_log (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_feedback_id'),
    target_type VARCHAR NOT NULL CHECK (target_type IN ('insight','board')),
    target_id VARCHAR NOT NULL,
    rating VARCHAR NOT NULL CHECK (rating IN ('up','down')),
    reason TEXT,
    snapshot_version DATE,
    trace_id VARCHAR,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Bad case（FR-08）
CREATE SEQUENCE IF NOT EXISTS seq_badcase_id START 1;
CREATE TABLE IF NOT EXISTS bad_case_log (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_badcase_id'),
    trace_id VARCHAR NOT NULL,
    input TEXT NOT NULL,
    output_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    scene_tag VARCHAR,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_resolved BOOLEAN NOT NULL DEFAULT FALSE
);

-- 看板版本（FR-09）
CREATE SEQUENCE IF NOT EXISTS seq_boardver_id START 1;
CREATE TABLE IF NOT EXISTS board_versions (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_boardver_id'),
    board_type VARCHAR NOT NULL CHECK (board_type IN ('temp','main')),
    version_no INTEGER NOT NULL,
    config_json TEXT NOT NULL,
    change_note TEXT,
    snapshot_version DATE,
    git_commit_hash VARCHAR,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 归档记录（FR-09）
CREATE SEQUENCE IF NOT EXISTS seq_archive_id START 1;
CREATE TABLE IF NOT EXISTS archive_log (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_archive_id'),
    version_id INTEGER NOT NULL,
    archive_type VARCHAR NOT NULL CHECK (archive_type IN ('local','git')),
    status VARCHAR NOT NULL DEFAULT 'success' CHECK (status IN ('success','pending_sync','failed')),
    commit_hash VARCHAR,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 对话 Session（FR-07）
CREATE TABLE IF NOT EXISTS sessions (
    id VARCHAR PRIMARY KEY,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    input_text TEXT,
    output_json TEXT,
    snapshot_version DATE,
    trace_id VARCHAR,
    redo_count INTEGER NOT NULL DEFAULT 0
);

-- 指标结果缓存（Step 2）
CREATE TABLE IF NOT EXISTS metric_results (
    snapshot_version DATE NOT NULL,
    metric_id VARCHAR NOT NULL,
    value DOUBLE,
    baseline DOUBLE,
    change_rate DOUBLE,
    caliber_tag VARCHAR NOT NULL DEFAULT 'exact',
    computed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (snapshot_version, metric_id)
);

-- 埋点事件（B4，见 docs/04-埋点方案.md）
CREATE SEQUENCE IF NOT EXISTS seq_event_log_id START 1;
CREATE TABLE IF NOT EXISTS event_log (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_event_log_id'),
    event_name VARCHAR NOT NULL,
    session_id VARCHAR,
    trace_id VARCHAR,
    payload_json TEXT,
    ts TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_event_log_name ON event_log(event_name);

-- AI 调用 Trace（B4，见 docs/05-Trace日志规范.md）
CREATE TABLE IF NOT EXISTS trace_log (
    trace_id VARCHAR PRIMARY KEY,
    session_id VARCHAR,
    scene VARCHAR NOT NULL CHECK (scene IN ('intent','generate','interpret','feedback_summary')),
    model VARCHAR,
    prompt_version VARCHAR,
    input_summary TEXT,
    output_json TEXT,
    validated BOOLEAN,
    evidence_refs TEXT,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    duration_ms INTEGER,
    status VARCHAR,
    retry_no INTEGER DEFAULT 0,
    snapshot_version DATE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_trace_scene ON trace_log(scene);

-- 对话消息历史（V2 多轮对话）
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_event_log_id'),
    session_id VARCHAR NOT NULL,
    role VARCHAR NOT NULL CHECK (role IN ('user','assistant')),
    content TEXT NOT NULL,
    msg_type VARCHAR NOT NULL DEFAULT 'text' CHECK (msg_type IN ('text','board')),
    trace_id VARCHAR,
    ts TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_chat_msg_session ON chat_messages(session_id);

-- 应用设置（V2 设置页：模型切换 / BYOK）
CREATE TABLE IF NOT EXISTS app_settings (
    key VARCHAR PRIMARY KEY,
    value VARCHAR,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 会话元数据（V4：历史列表 / AI 自动标题 / 归档）
CREATE TABLE IF NOT EXISTS conversations (
    id VARCHAR PRIMARY KEY,
    title VARCHAR,
    archived BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 用户长期记忆（V4：AI 自动提炼的用户习惯偏好，对话时注入）
CREATE SEQUENCE IF NOT EXISTS seq_memory_id START 1;
CREATE TABLE IF NOT EXISTS user_memory (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_memory_id'),
    content VARCHAR NOT NULL,
    source VARCHAR NOT NULL DEFAULT 'ai',  -- ai=自动提炼 / user=手动添加
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- MCP 服务配置（V4：外部工具接入）
CREATE TABLE IF NOT EXISTS mcp_servers (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_memory_id'),
    name VARCHAR NOT NULL,
    transport VARCHAR NOT NULL DEFAULT 'http',  -- http(JSON-RPC over HTTP)
    url VARCHAR NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    status VARCHAR DEFAULT 'unknown',  -- ok / error / unknown
    tools_json TEXT,
    last_checked TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def init_db():
    ensure_dirs()
    con = duckdb.connect(str(DB_PATH))
    try:
        con.execute(SCHEMA_SQL)
    finally:
        con.close()


@contextmanager
def get_conn():
    con = duckdb.connect(str(DB_PATH))
    try:
        yield con
    finally:
        con.close()


if __name__ == "__main__":
    init_db()
    with get_conn() as con:
        tables = con.execute("SHOW TABLES").fetchall()
    print(f"已初始化 {len(tables)} 张表: {[t[0] for t in tables]}")
