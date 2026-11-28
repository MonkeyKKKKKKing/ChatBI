# 主看板解读输入 Schema（Step 0 先行设计）

支撑 FR-03 三类问题（盘点/风险/影响评估），特别是"被大指标掩盖的局部恶化"识别。

```json
{
  "snapshot": "2014-06-20",
  "launch_date": "2014-05-15",
  "metrics": [
    {"id":"M01","name":"GMV","value":...,"baseline":...,"change_rate":...,"caliber_tag":"exact"}
  ],
  "funnel_breakdown": {
    "steps": [
      {"name":"view","uv":..., "rate":1.0},
      {"name":"add_to_cart","uv":..., "rate":...},
      {"name":"purchase","uv":..., "rate":...}
    ],
    "by_category": {"electronics": ..., "fashion": ...},
    "by_platform": {"web": ...}
  },
  "hidden_risk_hint": [
    {"metric":"M01","overall":"up","detail":"M10 加购→下单转化下降 8%","source":"funnel_breakdown"}
  ],
  "constraints": {
    "no_raw_data": true,
    "evidence_required": true,
    "confidence_rule": "hard_check+soft_check→max"
  }
}
```

## 设计要点
- `funnel_breakdown` 是关键：解读 AI 必须拿到漏斗分层数据，才能识别"整体好转但某层恶化"
- `hidden_risk_hint` 由代码预计算（简单规则：整体涨但某子项跌超阈值），作为 AI 解读的提示线索，AI 仍需自己给证据和结论
- `no_raw_data: true` 硬约束（D5）：AI 永远只看聚合数值
