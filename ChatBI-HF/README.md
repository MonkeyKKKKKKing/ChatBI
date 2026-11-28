---
title: ChatBI AI 数据看板
sdk: docker
app_port: 7860
---

# AI 数据看板 V1

> 状态：**B1-B9 全部完成**。对话式 ChatBI + 主看板 + AI 解读（置信度三档/溯源）+ 反馈闭环 + E1-E3 评测。
> 数据：153 天模拟日文件（结构符合 DRD；Kaggle 直连沙箱 502，改用内置生成器）。
> 模型：**智谱 GLM-4-Flash（永久免费）**，唯一调用模型，走 `.env` 配置。

## 快速启动

```bash
cd /workspace/ai-dashboard
# 1. 配置模型（首次；.env 已被 gitignore，真实 Key 不入库）
cp .env.example .env && # 填入 LLM_API_KEY
# 沙箱代理 MITM 环境保留 LLM_VERIFY_SSL=false；生产改 true

# 2. 后端（8000）
python3 -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 &

# 3. 前端（5173）
cd frontend && npm run dev
```

打开 http://localhost:5173

## 常用命令

```bash
# 重建数据库 + 全量回放（153 天，约 15s）
rm -f data/dashboard.duckdb data/dashboard.duckdb.wal && python3 -m backend.db
python3 -c "from backend.data_pipeline.importer import import_all; import_all()"

# 单日导入 / 查看指标 / 独立核算
python3 -c "from backend.data_pipeline.importer import import_day; import_day('day-2014-06-20.csv')"
python3 -m backend.metrics.calculator 2014-06-20
python3 -m backend.metrics.independent_check 2014-06-20

# 跑测试（27 项，mock 模式，不耗 token）
python3 -m pytest backend/tests -q

# AI 评测（真实模型）
python3 -m eval.run_eval              # E1+E2+E3 全跑
python3 -m eval.run_eval --reuse-e1   # 复用上次 E1，只跑 E2/E3（省 token）
python3 -m eval.run_eval --mock       # mock 冒烟，不耗 token
```

门槛：E1 生成命中率 ≥70% ｜ E2 数值错误红线=0 ｜ E3 Groundedness ≥95% 且编造=0。

## 目录结构
```
ai-dashboard/
├── backend/
│   ├── data_pipeline/  # 数据生成、回放导入、Q1-Q6 校验
│   ├── metrics/        # 14 指标计算 + 独立核算基准
│   ├── ai/             # LLM 客户端(生成) / 解读 / 通用JSON调用
│   ├── board/          # 对话生成(SSE) / 沉淀版本回滚 / 反馈
│   ├── main.py         # API 路由注册
│   └── tests/          # T1-T11 用例（27 项）
├── frontend/           # React/Vite：对话工作台 + 主看板
├── data/replay/        # 153 个日文件
├── prompts/            # 内置版本化提示词（生成/解读/Judge）
├── eval/               # 评测集(25任务) + Rubric + runner + 报告
├── docs/               # 设计文档 + 埋点/Trace规范 + UI截图
└── .env / .env.example # 真实密钥 / 占位示例
```

## 接口清单
| 端点 | 说明 |
|---|---|
| GET /health, /ready | 健康/就绪 |
| GET /api/data/latest | 最新快照 |
| GET /api/metrics?day= | 14 指标 |
| GET /api/board/main | 主看板三区数据 |
| POST /api/chat/generate | 对话生成看板（SSE 五阶段） |
| POST /api/chat/interpret | AI 解读（置信度三档+溯源） |
| GET /api/chat/interpret/verify | 终极溯源（SQL/口径/快照） |
| GET /api/metrics/distribution | 分布类指标取数 |
| POST /api/board/pin, /rollback, /export | 沉淀/回滚/导出HTML |
| GET /api/board/versions, /archive/cleanup-plan | 版本列表/归档清理清单 |
| POST /api/feedback/submit, GET /api/feedback/summary | 反馈/两段式汇总 |

## 安全约定
- AI 输出永远是 JSON，前端 Schema 校验后渲染；解读数值逐个回查（防幻觉靠代码非提示词）
- 置信度由可验证规则推导，不采信模型自报；数据空洞日直接拒答
- API Key 只走环境变量，日志/Trace 强制脱敏；`.env` 不入库
- 生产环境证书校验保持 `LLM_VERIFY_SSL=true`；仅沙箱代理设 false
