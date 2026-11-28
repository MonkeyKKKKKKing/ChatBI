import React, { useEffect, useState } from 'react'
import { getMainBoard, api } from '../lib/api'
import KpiCard from '../components/KpiCard'

export default function MainBoard() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [insight, setInsight] = useState(null)
  const [insightLoading, setInsightLoading] = useState(false)

  useEffect(() => {
    getMainBoard()
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [])

  async function runInsight() {
    if (!data || insightLoading) return
    setInsightLoading(true)
    try {
      const r = await api('/api/chat/interpret', {
        method: 'POST', body: JSON.stringify({ day: data.snapshot }),
      })
      setInsight(r)
    } catch (e) { setInsight({ error: e.message }) }
    finally { setInsightLoading(false) }
  }

  if (loading) return <div className="state-box">加载中…</div>
  if (error) return (
    <div className="state-box">
      <h2>暂无数据</h2>
      <p>{error}</p>
      <p className="hint">请先执行数据导入：POST /api/data/import?day=day-YYYY-MM-DD.csv</p>
    </div>
  )

  return (
    <div className="board">
      <header className="board-header">
        <div>
          <h1>核心指标主看板</h1>
          <p className="sub">功能上线效果评估 · 数据快照 {data.snapshot} · 模拟上线日 {data.launch_date}</p>
        </div>
        <span className="snapshot-badge">📅 截至 {data.snapshot}</span>
      </header>

      <section className="board-section">
        <h2>大指标（订单维度）</h2>
        <div className="kpi-grid">
          {data.sections.order.map(m => <KpiCard key={m.metric_id} metric={m} />)}
        </div>
      </section>

      <section className="board-section">
        <h2>人维度（使用与漏斗）</h2>
        <div className="kpi-grid">
          {data.sections.user.filter(m => m.metric_id !== 'M11').map(m => <KpiCard key={m.metric_id} metric={m} />)}
        </div>
        <div className="distribution">
          <h3>子功能采纳分布（M11）</h3>
          <p className="hint">专抓"只有一个子功能被买单"——完整图表见对话看板，解读见下方 AI 解读区</p>
        </div>
      </section>

      <section className="board-section ai-area">
        <div className="ai-header">
          <h2>🤖 AI 解读</h2>
          {insight && !insight.error && (
            <span className={`confidence-badge ${insight.display.badge_color}`}>{insight.display.badge}</span>
          )}
        </div>
        {insight?.error && <p className="hint">解读失败: {insight.error}</p>}
        {insight?.display?.show_conclusion === false && (
          <div className="insight-low">
            <p><b>⚠️ {insight.display.warning}</b></p>
            <ul>{insight.display.solutions.map((s, i) => <li key={i}>{s}</li>)}</ul>
          </div>
        )}
        {insight?.display?.show_conclusion && (
          <div className="insight-result">
            {insight.display.notice && <p className="insight-notice">ℹ️ {insight.display.notice}</p>}
            <p><b>整体：</b>{insight.interpretation.layers.overall}</p>
            <p><b>结构拆解：</b>{insight.interpretation.layers.structure}</p>
            <p><b>被掩盖的风险：</b>{insight.interpretation.layers.hidden_risk}</p>
            <p><b>建议：</b>{insight.interpretation.layers.actions}</p>
            <details className="trace-panel">
              <summary>溯源面板（{insight.evidence.length} 条证据）</summary>
              <ul>{insight.evidence.map(e => <li key={e.metric_id}>{e.name}: {typeof e.value === 'object' ? '分布' : e.value}（口径 {e.caliber_tag}）</li>)}</ul>
            </details>
          </div>
        )}
        {!insight && <p className="hint">主看板解读为用户点击触发——避免每次刷新自动调用浪费 token。</p>}
        <button className="btn" onClick={runInsight} disabled={insightLoading}>
          {insightLoading ? '解读中…' : (insight ? '重新解读' : '生成解读')}
        </button>
      </section>
    </div>
  )
}
