import React, { useEffect, useMemo, useRef, useState } from 'react'
import ReactECharts from 'echarts-for-react'
import { getMainBoard, api, getSettings, getDistribution } from '../lib/api'
import KpiCard from '../components/KpiCard'
import InsightCard from '../components/InsightCard'
import {
  IconDanger, IconInfo, IconLogo, IconData, IconGrid,
} from '../components/Icons'

const BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000'

export default function MainBoard() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [insight, setInsight] = useState(null)
  const [insightLoading, setInsightLoading] = useState(false)
  // V3: 主看板 AI 提问（流式）
  const [askQ, setAskQ] = useState('')
  const [askA, setAskA] = useState('')
  const [asking, setAsking] = useState(false)
  const [model, setModel] = useState('')
  const [dist, setDist] = useState(null)   // V5: M11 子功能采纳分布饼图
  const askRef = useRef(null)

  useEffect(() => {
    getMainBoard()
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
    getSettings().then((s) => setModel(s.llm_model)).catch(() => {})
    getDistribution('M11').then((r) => setDist(r.distribution)).catch(() => {})
  }, [])

  const anomalyMap = useMemo(() => {
    const m = {}
    for (const a of data?.anomalies || []) m[a.metric_id] = a
    return m
  }, [data])
  const warnAnomalies = (data?.anomalies || []).filter((a) => a.level === 'warn')
  const infoAnomalies = (data?.anomalies || []).filter((a) => a.level === 'info')

  // V5: M11 环形饼图配置（黑白灰）
  const pieOpt = useMemo(() => {
    const items = Object.entries(dist || {}).filter(([, v]) => v > 0).map(([k, v]) => ({ name: k, value: v }))
    if (!items.length) return null
    const palette = ['#1f2329', '#4b5563', '#6b7280', '#98a2b3', '#c2c7d0', '#d9dde3', '#e7eaf0', '#b8bec9']
    return {
      tooltip: { trigger: 'item', textStyle: { fontSize: 11 }, formatter: (p) => `${p.name}：${(p.value * 100).toFixed(1)}%` },
      legend: { bottom: 0, left: 'center', icon: 'circle', itemWidth: 7, itemHeight: 7, textStyle: { color: '#6b7280', fontSize: 10 } },
      series: [{
        type: 'pie', radius: ['42%', '68%'], center: ['50%', '42%'], padAngle: 2,
        itemStyle: { borderRadius: 4, borderColor: '#fff', borderWidth: 2 },
        label: { show: false },
        data: items.map((it, i) => ({ ...it, itemStyle: { color: palette[i % palette.length] } })),
      }],
    }
  }, [dist])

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

  // V3: 主看板 AI 提问——SSE 流式读取，AI 只能引用看板真实值
  async function askBoard(q) {
    if (!q.trim() || asking) return
    setAsking(true); setAskA('')
    try {
      const res = await fetch(`${BASE}/api/chat/ask`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: q.trim() }),
      })
      if (!res.ok) throw new Error(`请求失败 ${res.status}`)
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buf = '', eventName = '', full = []
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop()
        for (const line of lines) {
          if (line.startsWith('event: ')) { eventName = line.slice(7).trim(); continue }
          if (line.startsWith('data: ') && eventName) {
            const d = JSON.parse(line.slice(6))
            if (eventName === 'text_delta') { full.push(d.delta); setAskA(full.join('')) }
            eventName = ''
          }
        }
      }
    } catch (e) {
      setAskA(`（提问失败：${e.message}。若线上刚部署，后端可能正在冷启动，请稍等后重试。）`)
    } finally { setAsking(false) }
  }

  if (loading) return <div className="state-box">加载中…</div>
  if (error) return (
    <div className="state-box">
      <h2>暂无数据</h2>
      <p>{error}</p>
      <p className="hint">请先执行数据导入：POST /api/data/import?day=day-YYYY-MM-DD.csv</p>
    </div>
  )

  const renderAskArea = (
    <div className="board-ask">
      <div className="ask-header">
        <span className="ask-avatar">析</span>
        <span className="ask-model">{model ? `模型：${model}` : ''}</span>
      </div>
      {askA && <div className="ask-reply">{askA}{asking && <span className="ask-cursor">▍</span>}</div>}
      <div className="ask-input-row">
        <input
          className="ask-input"
          value={askQ}
          onChange={(e) => setAskQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); askBoard(askQ) } }}
          placeholder="针对主看板提问，如：今天GMV为什么涨了？有没有需要关注的风险？"
          disabled={asking}
        />
        <button className="ask-btn" onClick={() => askBoard(askQ)} disabled={asking || !askQ.trim()}>
          {asking ? '回答中…' : '提问'}
        </button>
      </div>
      <p className="hint">AI 只能引用主看板上的真实数值回答，不会编造数据。</p>
    </div>
  )

  return (
    <div className="board">
      <header className="board-header">
        <div>
          <h1>核心指标主看板</h1>
          <p className="sub">功能上线效果评估 · 数据快照 {data.snapshot} · 模拟上线日 {data.launch_date}</p>
        </div>
        <span className="snapshot-badge">截至 {data.snapshot}</span>
      </header>

      {/* V3: 异常概览条 */}
      {(warnAnomalies.length > 0 || infoAnomalies.length > 0) && (
        <section className={`anomaly-strip ${warnAnomalies.length ? 'has-warn' : ''}`}>
          <span className="anomaly-strip-title">
            {warnAnomalies.length
              ? (<><IconDanger size={14} style={{ color: '#d93025' }} /> {warnAnomalies.length} 项异常波动</>)
              : (<><IconInfo size={14} /> 提示</>)}
          </span>
          <div className="anomaly-items">
            {warnAnomalies.map((a) => (
              <span key={a.metric_id} className={`anomaly-chip warn ${a.direction}`} title={a.message}>
                {a.direction === 'up' ? '↑' : '↓'} {a.name} {a.change_rate != null ? `${Math.abs(a.change_rate * 100).toFixed(1)}%` : ''}
              </span>
            ))}
            {infoAnomalies.slice(0, 3).map((a) => (
              <span key={a.metric_id} className="anomaly-chip info" title={a.message}>{a.name} 无基线</span>
            ))}
          </div>
        </section>
      )}

      <section className="board-section">
        <h2>大指标（订单维度）</h2>
        <div className="kpi-grid">
          {data.sections.order.map(m => <KpiCard key={m.metric_id} metric={m} anomaly={anomalyMap[m.metric_id]} />)}
        </div>
      </section>

      <section className="board-section">
        <h2>人维度（使用与漏斗）</h2>
        <div className="kpi-grid">
          {data.sections.user.filter(m => m.metric_id !== 'M11').map(m => <KpiCard key={m.metric_id} metric={m} anomaly={anomalyMap[m.metric_id]} />)}
        </div>
      </section>

      {/* V5: M11 子功能采纳分布——真饼图 */}
      <section className="board-section">
        <h2><IconData size={15} /> 子功能采纳分布（M11）</h2>
        <div className="distribution-chart">
          {pieOpt
            ? <ReactECharts option={pieOpt} style={{ height: 240 }} notMerge lazyUpdate />
            : <p className="hint">分布数据加载中…</p>}
          <p className="hint">专抓「只有一个子功能被买单」——交互式图表见对话看板，解读见下方 AI 解读区</p>
        </div>
      </section>

      <section className="board-section ai-area">
        <div className="ai-header">
          <h2><IconLogo size={16} /> AI 解读</h2>
          {insight && !insight.error && (
            <span className={`confidence-badge ${insight.display.badge_color}`}>{insight.display.badge}</span>
          )}
        </div>
        {insight?.error && <p className="hint">解读失败: {insight.error}</p>}
        {insight?.display?.show_conclusion === false && (
          <div className="insight-low">
            <p><b><IconDanger size={14} style={{ color: '#d93025' }} /> {insight.display.warning}</b></p>
            <ul>{insight.display.solutions.map((s, i) => <li key={i}>{s}</li>)}</ul>
          </div>
        )}
        {insight?.display?.show_conclusion && (
          <div className="insight-result">
            {insight.display.notice && <p className="insight-notice"><IconInfo size={13} /> {insight.display.notice}</p>}
            <InsightCard insight={insight} />
          </div>
        )}
        {!insight && <p className="hint">主看板解读为用户点击触发——避免每次刷新自动调用浪费 token。</p>}
        <button className="btn" onClick={runInsight} disabled={insightLoading}>
          {insightLoading ? '解读中…' : (insight ? '重新解读' : '生成解读')}
        </button>
        {renderAskArea}
      </section>
    </div>
  )
}
