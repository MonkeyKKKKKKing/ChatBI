import React, { useMemo } from 'react'
import { IconDanger } from './Icons'

// R6: 涨=红、跌=绿（中国习惯）。坏指标语义反转由配置指定。
const BAD_METRICS = new Set(['M04']) // 支付完成率等：下降为坏事

/* V5: 纯 SVG 迷你趋势图（sparkline）——7 日走势线 + 渐变面积，不引 echarts，13 张卡零性能开销 */
function Sparkline({ series, color = '#1f2329' }) {
  const gid = useMemoSafeId()  // hook 须无条件调用
  const path = useMemo(() => {
    const vals = (series || []).map(s => s.value).filter(v => v != null)
    if (vals.length < 2) return null
    const w = 72, h = 26, min = Math.min(...vals), max = Math.max(...vals)
    const span = max - min || 1
    const pts = vals.map((v, i) => [
      (i / (vals.length - 1)) * (w - 2) + 1,
      h - 3 - ((v - min) / span) * (h - 7),
    ])
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ')
    const area = `${line} L${pts[pts.length - 1][0].toFixed(1)},${h} L${pts[0][0].toFixed(1)},${h} Z`
    return { line, area }
  }, [series])
  if (!path) return null
  return (
    <svg className="sparkline" width="72" height="26" viewBox="0 0 72 26" aria-hidden="true">
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.18" />
          <stop offset="100%" stopColor={color} stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <path d={path.area} fill={`url(#${gid})`} />
      <path d={path.line} fill="none" stroke={color} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

// 稳定生成渐变 id，避免多卡之间 id 冲突
let _sparkSeq = 0
function useMemoSafeId() {
  const ref = React.useRef(null)
  if (ref.current === null) ref.current = `spg-${++_sparkSeq}`
  return ref.current
}

export default function KpiCard({ metric, compact = false, anomaly = null }) {
  if (!metric) return null
  const { name, value, baseline, change_rate: cr, caliber_tag, series } = metric
  const isBad = BAD_METRICS.has(metric.metric_id)
  const up = cr != null && cr > 0
  const down = cr != null && cr < 0
  // 好指标：涨红跌绿；坏指标：涨绿跌红（R6 语义反转）
  const color = up ? (isBad ? 'green' : 'red') : down ? (isBad ? 'red' : 'green') : 'flat'
  const arrow = up ? '↑' : down ? (isBad ? '↓' : '↑') : (down ? '↓' : '—')
  const fmt = (v) => v == null ? '—' : (Math.abs(v) >= 1000 ? Number(v).toLocaleString('zh-CN', {maximumFractionDigits:0}) : Number(v).toFixed(v < 1 ? 4 : 2))
  const trendColor = color === 'red' ? '#d54941' : color === 'green' ? '#2e9e6b' : '#1f2329'

  return (
    <div className={`kpi-card ${compact ? 'compact' : ''}`}>
      <div className="kpi-top">
        <div className="kpi-title">
          {name}
          {caliber_tag === 'proxy' && <span className="tag-proxy" title="代理口径">代理</span>}
          {anomaly?.level === 'warn' && (
            <span className="anomaly-dot" title={anomaly.message}><IconDanger size={12} style={{ color: '#d93025' }} /></span>
          )}
        </div>
        {series && <Sparkline series={series} color={trendColor} />}
      </div>
      <div className="kpi-value">{value == null ? '—' : (typeof value === 'number' ? fmt(value) : '分布')}</div>
      <div className="kpi-meta">
        <span className={`kpi-change ${color}`}>{arrow} {cr != null ? (Math.abs(cr)*100).toFixed(1)+'%' : '—'}</span>
        <span className="kpi-baseline">基线 {fmt(baseline)}</span>
      </div>
    </div>
  )
}
