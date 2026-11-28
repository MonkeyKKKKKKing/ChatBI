import React from 'react'

// R6: 涨=红、跌=绿（中国习惯）。坏指标语义反转由配置指定。
const BAD_METRICS = new Set(['M04']) // 支付完成率等：下降为坏事

export default function KpiCard({ metric, compact = false }) {
  if (!metric) return null
  const { name, value, baseline, change_rate: cr, caliber_tag } = metric
  const isBad = BAD_METRICS.has(metric.metric_id)
  const up = cr != null && cr > 0
  const down = cr != null && cr < 0
  // 好指标：涨红跌绿；坏指标：涨绿跌红（R6 语义反转）
  const color = up ? (isBad ? 'green' : 'red') : down ? (isBad ? 'red' : 'green') : 'flat'
  const arrow = up ? '↑' : down ? '↓' : '—'
  const fmt = (v) => v == null ? '—' : (Math.abs(v) >= 1000 ? Number(v).toLocaleString('zh-CN', {maximumFractionDigits:0}) : Number(v).toFixed(v < 1 ? 4 : 2))

  return (
    <div className={`kpi-card ${compact ? 'compact' : ''}`}>
      <div className="kpi-title">
        {name}
        {caliber_tag === 'proxy' && <span className="tag-proxy" title="代理口径">代理</span>}
      </div>
      <div className="kpi-value">{typeof value === 'number' ? fmt(value) : '分布'}</div>
      <div className="kpi-meta">
        <span className={`kpi-change ${color}`}>{arrow} {cr != null ? (Math.abs(cr)*100).toFixed(1)+'%' : '—'}</span>
        <span className="kpi-baseline">基线 {fmt(baseline)}</span>
      </div>
    </div>
  )
}
