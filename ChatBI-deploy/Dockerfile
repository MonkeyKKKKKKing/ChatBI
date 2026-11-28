# 云部署后端镜像：FastAPI + DuckDB（兼容 Render / Hugging Face Spaces）
# 数据在构建期自动生成（固定随机种子，结果与本地完全一致），无需把 153 个日文件打进 zip。
# 启动时 main.py 还有自愈兜底：万一数据缺失会自动重建，保证 /ready 始终可用。
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 系统依赖：slim 下补 libgomp1 供 numpy/pandas 运行
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# 先装依赖（利用 Docker 层缓存）
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install -r /app/backend/requirements.txt

# 复制后端代码与内置提示词（提示词是 AI 功能核心，必须打入）
COPY backend /app/backend
COPY prompts /app/prompts

# 构建期生成 153 天数据并导入 DuckDB（约 15s，确定性，hash 与本地一致）
# chmod 开放 data 写权限：HF Spaces 容器可能以 uid 1000 运行，自愈写入需要
RUN python -m backend.data_pipeline.generate \
    && python -c "from backend.data_pipeline.importer import import_all; import_all()" \
    && chmod -R 777 /app/data

# 默认对外端口 7860；云平台（Railway/Render/HF）会注入自己的 PORT 覆盖
EXPOSE 7860

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
