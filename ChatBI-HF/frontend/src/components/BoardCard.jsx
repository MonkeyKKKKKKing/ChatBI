import React, { useMemo } from 'react'
import ReactECharts from 'echarts-for-react'

// V5: 6 种组件全部真图表化（echarts）：kpi / trend(折线) / funnel(漏斗) / compare_bar(柱状) / distribution(环形饼图) / table
// 主题：黑白灰 + 涨红跌绿（中国习惯），轴与分隔线用淡灰，与 ChatGPT 化设计系统一致。
const UP = '#d54941'    // 涨=红
const DOWN = '#2e9e6b'  // 跌=绿
const INK = '#1f2329'
const GRID = '#e6e8eb'
const AXIS_LABEL = { color: '#8a9099', fontSize: 10 }
const BASE_OPT = {
  textStyle: { fontFamily: 'inherit' },
  tooltip: { trigger: 'axis', textStyle: { fontSize: 11 } },
  grid: { left: 8, right: 12, top: 18, bottom: 4, containLabel: true },
}

const fmt = (v) => v == null ? '—' : (typeof v === 'number' ? (v < 10 && v !== 0 ? v.toFixed(4) : v.toLocaleString('zh-CN', { maximumFractionDigits: 2 })) : String(v))

export default function BoardCard({ card }) {
  const { component, name, caliber_tag } = card

  // trend：平滑折线 + 渐变面积
  const trendOpt = useMemo(() => ({
    ...BASE_OPT,
    xAxis: {
      type: 'category', data: (card.series || []).map(s => s.date.slice(5)),
      axisLine: { lineStyle: { color: GRID } }, axisTick: { show: false }, axisLabel: AXIS_LABEL,
    },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: GRID, type: 'dashed' } }, axisLabel: { ...AXIS_LABEL, formatter: (v) => v >= 1000 ? (v / 1000).toFixed(0) + 'k' : v } },
    series: [{
      type: 'line', data: (card.series || []).map(s => s.value), smooth: 0.35,
      symbol: 'circle', symbolSize: 5, lineStyle: { width: 2, color: INK },
      itemStyle: { color: INK },
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [
        { offset: 0, color: 'rgba(31,35,41,0.14)' }, { offset: 1, color: 'rgba(31,35,41,0.01)' } ] } },
    }],
  }), [card.series])

  // distribution：环形饼图
  const pieOpt = useMemo(() => {
    const items = (card.items || []).filter(it => (it.ratio || 0) > 0)
    const palette = ['#1f2329', '#4b5563', '#6b7280', '#98a2b3', '#c2c7d0', '#d9dde3', '#e7eaf0', '#b8bec9']
    return {
      ...BASE_OPT,
      tooltip: { trigger: 'item', textStyle: { fontSize: 11 }, formatter: (p) => `${p.name}：${(p.value * 100).toFixed(1)}%` },
      legend: { bottom: 0, left: 'center', icon: 'circle', itemWidth: 7, itemHeight: 7, textStyle: { color: '#6b7280', fontSize: 10 } },
      series: [{
        type: 'pie', radius: ['42%', '68%'], center: ['50%', '44%'],
        avoidLabelOverlap: true, padAngle: 2,
        itemStyle: { borderRadius: 4, borderColor: '#fff', borderWidth: 2 },
        label: { show: false },
        data: items.map((it, i) => ({ name: it.label, value: it.ratio, itemStyle: { color: palette[i % palette.length] } })),
      }],
    }
  }, [card.items])

  // funnel：真漏斗图
  const funnelOpt = useMemo(() => ({
    ...BASE_OPT,
    tooltip: { trigger: 'item', textStyle: { fontSize: 11 }, formatter: (p) => {
      const s = (card.steps || [])[p.dataIndex]
      return `${p.name}：${fmt(s?.value)}${s?.rate != null ? `（转化 ${(s.rate * 100).toFixed(1)}%）` : ''}`
    } },
    series: [{
      type: 'funnel', left: '8%', right: '8%', top: 8, bottom: 8, minSize: '28%', gap: 3,
      sort: 'descending', label: { position: 'inside', color: '#fff', fontSize: 11, formatter: (p) => `${p.name} ${fmt(p.value)}` },
      itemStyle: { borderColor: '#fff', borderWidth: 1.5 },
      data: (card.steps || []).map((s, i) => ({
        name: s.name, value: s.value,
        itemStyle: { color: ['#1f2329', '#545c6b', '#9aa2b1'][i % 3] },
      })),
    }],
  }), [card.steps])

  // compare_bar：基线 vs 当前 对比柱状图（涨红跌绿）
  const barOpt = useMemo(() => {
    const groups = card.groups || []
    const cur = groups.find(g => g.label !== '基线')?.value ?? 0
    const base = groups.find(g => g.label === '基线')?.value ?? 0
    const rise = cur >= base
    return {
      ...BASE_OPT,
      xAxis: { type: 'category', data: groups.map(g => g.label), axisLine: { lineStyle: { color: GRID } }, axisTick: { show: false }, axisLabel: AXIS_LABEL },
      yAxis: { type: 'value', splitLine: { lineStyle: { color: GRID, type: 'dashed' } }, axisLabel: AXIS_LABEL },
      series: [{
        type: 'bar', data: groups.map(g => ({ value: g.value,
          itemStyle: { color: g.label === '基线' ? '#c2c7d0' : (rise ? UP : DOWN), borderRadius: [5, 5, 0, 0] } })),
        barWidth: '34%',
      }],
    }
  }, [card.groups])

  const changeCls = (v) => v == null ? 'flat' : v > 0 ? 'red' : v < 0 ? 'green' : 'flat'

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
    return (
      <div className="board-card chart-card">
        <div className="card-title">{name} · 7日趋势</div>
        <ReactECharts option={trendOpt} style={{ height: 150 }} notMerge lazyUpdate />
      </div>
    )
  }
  if (component === 'funnel') {
    return (
      <div className="board-card chart-card">
        <div className="card-title">转化漏斗</div>
        <ReactECharts option={funnelOpt} style={{ height: 170 }} notMerge lazyUpdate />
      </div>
    )
  }
  if (component === 'compare_bar') {
    return (
      <div className="board-card chart-card">
        <div className="card-title">{name} · 上线前后对比</div>
        <ReactECharts option={barOpt} style={{ height: 150 }} notMerge lazyUpdate />
      </div>
    )
  }
  if (component === 'distribution') {
    return (
      <div className="board-card chart-card">
        <div className="card-title">子功能采纳分布</div>
        <ReactECharts option={pieOpt} style={{ height: 210 }} notMerge lazyUpdate />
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
