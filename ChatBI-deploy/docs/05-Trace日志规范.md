# Trace 日志规范（Eval 与 bad case 定位基础）

> 用途：AI 每次调用的输入/输出/模型/耗时/token 全量留痕，是 E1-E3 评测、bad case 根因定位、
> 反馈汇总回查的数据基础。**必须开发期就落，事后补不了。**
> 存储：DuckDB 表 `trace_log`（见下）+ 可选的本地 JSONL 文件（便于人工 grep）。

## 一、Trace 记录结构（表 `trace_log`）

| 字段 | 类型 | 说明 |
|---|---|---|
| trace_id | VARCHAR PK | 单次 AI 调用唯一 ID（uuid4） |
| session_id | VARCHAR | 所属对话会话 |
| scene | VARCHAR | 场景：intent（意图识别）/ generate（看板生成）/ interpret（解读）/ feedback_summary（反馈汇总） |
| model | VARCHAR | 模型名（如 glm-4-flash），不含 Key |
| prompt_version | VARCHAR | 系统提示词版本号（如 v1.0.0），不存提示词全文 |
| input_summary | TEXT | 脱敏后的输入摘要（指标 ID 列表或问题摘要，非明细数据） |
| output_json | TEXT | 模型原始输出（JSON，Schema 校验前） |
| validated | BOOLEAN | 是否通过 Schema 校验 |
| evidence_refs | TEXT | 解读场景：引用的指标 ID/数值列表，供回查 |
| prompt_tokens | INTEGER | 输入 token |
| completion_tokens | INTEGER | 输出 token |
| duration_ms | INTEGER | 调用耗时 |
| status | VARCHAR | success / json_invalid / timeout / error |
| retry_no | INTEGER | 第几次重试（0=首次） |
| snapshot_version | DATE | 关联的数据快照版本 |
| created_at | TIMESTAMP | 时间 |

## 二、脱敏红线

- **禁止记录**：API Key、Base URL 中的凭据、完整用户提问原文（只记摘要）、任何明细数据行
- 模型输出若意外包含类似 Key 的串，写入前正则替换为 `***`
- `input_summary` 只记结构化摘要（如"M01,M02 时间窗=近7日"），不记自然语言全文

## 三、Trace 与评测的关联

| 评测/机制 | 依赖的 Trace 字段 |
|---|---|
| E1 生成命中率 | scene=generate, output_json, validated |
| E2 数值红线（数值错误=0） | scene=interpret, evidence_refs + 回查结果 |
| E3 Groundedness ≥95% | scene=interpret, evidence_refs, input_summary |
| bad case 根因定位（§9.2 流程） | trace_id 串联 input_summary → output_json → status/retry_no → prompt_version |
| 反馈汇总引用完整性回查 | scene=feedback_summary, evidence_refs（反馈 ID 列表） |
| 单任务成本 | prompt_tokens + completion_tokens + model |

## 四、bad case → Trace → 修复 → 回归 闭环

1. 用户 👎 勾选入库 → bad_case_log 记录 trace_id
2. 用 trace_id 查 trace_log，还原当时的输入摘要、模型输出、提示词版本、重试情况
3. 判根因：意图错（scene=intent）/ 映射错（generate 选错指标）/ 解读错（interpret evidence 错误）/ 交互问题
4. 定点修改对应 prompt 或代码（不改其他部分）
5. 把该 case 加入评测集，回归验证 E1-E3 仍达标
6. 更新 prompt_version，Trace 中体现版本变化

## 五、接入计划

- B5：trace_log 建表 + generate/intent 场景埋点
- B6：interpret 场景 + evidence_refs 记录
- B7：feedback_summary 场景
- B8：用 Trace 跑 E1-E3 与根因定位

## 六、落地约定

- 提示词集中在 `prompts/`，每个文件头部注释含版本号；Trace 只记版本号便于追溯
- temperature：生成类 0.2（保 JSON 稳定），解读类 0.4
- JSON 严格校验失败 → 自动重试 1 次 → 仍失败降级（记 status=json_invalid + retry_no，供 E1 统计弱模型稳定性）
