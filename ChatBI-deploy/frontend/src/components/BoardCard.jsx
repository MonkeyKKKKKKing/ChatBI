import React from 'react'

// 6 种组件渲染：kpi / trend / funnel / compare_bar / distribution / table
export default function BoardCard({ card }) {
  const { component, name, caliber_tag } = card
  const changeCls = (v) => v == null ? 'flat' : v > 0 ? 'red' : v < 0 ? 'green' : 'flat'
  const fmt = (v) => typeof v === 'number' ? (v < 10 ? v.toFixed(4) : v.toLocaleString('zh-CN', { maximumFractionDigits: 2 })) : String(v)

  if (component === 'kpi') {
    return (
      <div className="board-card kpi">
        <div className="kpi-title">{name || card.metric_id}{caliber_tag === 'proxy' && <span className="tag-proxy">代理口径</span>}</div>
        <div className="kpi-value">{fmt(card.value)}</div>
        <div className="kpi-meta">
          <span>基线 {fmt(card.baseline)}</span>
          <span className={`kpi-change ${changeCls(card.change_rate)}`}>
            {card.change_rate == null ? '—' : (card.change_rate > 0 ? '+' : '') + (card.change_rate * 100).toFixed(1) + '%'}
          </span>
        </div>
      </div>
    )
  }
  if (component === 'trend') {
    const max = Math.max(...(card.series || []).map(s => s.value), 1)
    return (
      <div className="board-card">
        <div className="card-title">{name} · 7日趋势</div>
        <div className="bar-series">
          {(card.series || []).map((s, i) => (
            <div className="bar-col" key={i} title={`${s.date}: ${fmt(s.value)}`}>
              <div className="bar" style={{ height: `${Math.max(4, (s.value / max) * 100)}%` }} />
              <span className="bar-label">{s.date.slice(5)}</span>
            </div>
          ))}
        </div>
      </div>
    )
  }
  if (component === 'funnel') {
    return (
      <div className="board-card">
        <div className="card-title">转化漏斗</div>
        {(card.steps || []).map((s, i) => (
          <div className="funnel-step" key={i}>
            <span className="funnel-name">{s.name}</span>
            <div className="funnel-track"><div className="funnel-fill" style={{ width: `${Math.min(100, (s.value || 0) * 100)}%` }} /></div>
            <span className="funnel-val">{fmt(s.value)}{s.rate != null ? ` (${(s.rate * 100).toFixed(1)}%)` : ''}</span>
          </div>
        ))}
      </div>
    )
  }
  if (component === 'compare_bar') {
    return (
      <div className="board-card">
        <div className="card-title">{name} · 上线前后对比</div>
        {(card.groups || []).map((g, i) => (
          <div className="funnel-step" key={i}>
            <span className="funnel-name">{g.label}</span>
            <div className="funnel-track"><div className="funnel-fill" style={{ width: `${Math.min(100, (g.value || 0) * 100)}%` }} /></div>
            <span className="funnel-val">{fmt(g.value)}</span>
          </div>
        ))}
      </div>
    )
  }
  if (component === 'distribution') {
    return (
      <div className="board-card">
        <div className="card-title">子功能采纳分布</div>
        {(card.items || []).map((it, i) => (
          <div className="funnel-step" key={i}>
            <span className="funnel-name">{it.label}</span>
            <div className="funnel-track"><div className="funnel-fill" style={{ width: `${(it.ratio || 0) * 100}%` }} /></div>
            <span className="funnel-val">{(it.ratio * 100).toFixed(1)}%</span>
          </div>
        ))}
      </div>
    )
  }
  if (component === 'table') {
    return (
      <div className="board-card">
        <div className="card-title">明细表</div>
        <table className="data-table">
          <thead><tr>{(card.columns || []).map((c, i) => <th key={i}>{c}</th>)}</tr></thead>
          <tbody>{(card.rows || []).map((r, i) => <tr key={i}>{r.map((cell, j) => <td key={j}>{fmt(cell)}</td>)}</tr>)}</tbody>
        </table>
      </div>
    )
  }
  return <div className="board-card">未知组件: {component}</div>
}
